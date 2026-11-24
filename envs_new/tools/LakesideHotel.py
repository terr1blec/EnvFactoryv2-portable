"""LakesideHotel: the housekeeping desk for Lakeside Hotel Duluth in the 2026 NSL-2026 linen exchange."""

import math
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

SITE_ID = "SITE-LAKE-04"
SITE_NAME = "Lakeside Hotel Duluth"
TIME_ZONE = "America/Chicago"
PROGRAM_START = "2026-06-01"
PROGRAM_END = "2026-09-30"
CURRENCY = "USD"
PROGRAM_REFERENCE = "NSL-2026"
PLANT_SITE_ID = "PLANT-NSL-01"
OPENING_TIME = "2026-06-15T13:00:00+00:00"

HotelLinenCategory = Literal["BED_LINEN", "TERRY", "TABLE_LINEN"]
RequestStatus = Literal["REQUESTED", "CANCELLED"]
Leg = Literal["SOILED_TO_PLANT", "CLEAN_TO_SITE"]
Condition = Literal["OK", "DAMAGED", "SHORT", "OVER", "EXCEPTION"]
ConfirmationStatus = Literal["DELIVERED", "EXCEPTION"]
Disposition = Literal["ACCEPTED", "DISPUTED", "VOIDED"]

HOTEL_CATEGORIES = ("BED_LINEN", "TERRY", "TABLE_LINEN")
CONDITIONS = ("OK", "DAMAGED", "SHORT", "OVER", "EXCEPTION")
DISPOSITIONS = ("ACCEPTED", "DISPUTED")
REQUEST_STATUSES = ("REQUESTED", "CANCELLED")


class _Refusal(Exception):
    """Internal signal for a controlled refusal that leaves state unchanged."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        return _error(self.code, self.message, self.field)


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _validation_payload(exc: Exception) -> dict:
    return _error("VALIDATION_ERROR", str(exc), None)


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_EXCHANGE_ID_RE = re.compile(r"^EXC-LAKE-2026-(\d{4,})$")
_RECEIPT_ID_RE = re.compile(r"^RCPT-LAKE-2026-(\d{4,})$")


def _parse_date(value: str, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refusal(
            "INVALID_DATE",
            "%s must be a calendar date formatted YYYY-MM-DD; received %r" % (field, value),
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal(
            "INVALID_DATE",
            "%s is not a real calendar date: %r" % (field, value),
            field,
        )


def _parse_instant(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "INVALID_TIMESTAMP",
            "%s must be an ISO 8601 timestamp with a UTC offset; received %r" % (field, value),
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            "%s must be an ISO 8601 timestamp with a UTC offset; received %r" % (field, value),
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            "%s must include a UTC offset (for example 2026-06-17T14:00:00Z); received %r"
            % (field, value),
            field,
        )
    return parsed.astimezone(timezone.utc)


def _iso_z(moment: datetime) -> str:
    utc = moment.astimezone(timezone.utc)
    if utc.microsecond:
        return utc.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_date(moment: datetime) -> date:
    return moment.astimezone(ZoneInfo(TIME_ZONE)).date()


def _dec(value) -> Decimal:
    return Decimal(str(value))


def _req_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "INVALID_" + field.upper(),
            "%s must be a non-empty string; received %r" % (field, value),
            field,
        )
    return value


def _req_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal(
            "INVALID_" + field.upper(),
            "%s must be a boolean; received %r" % (field, value),
            field,
        )
    return value


def _req_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            "INVALID_" + field.upper(),
            "%s must be an integer; received %r" % (field, value),
            field,
        )
    if minimum is not None and value < minimum:
        raise _Refusal(
            "INVALID_" + field.upper(),
            "%s must be at least %d; received %r" % (field, minimum, value),
            field,
        )
    return value


def _req_number(value, field: str, minimum: Optional[float] = None, exclusive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(
            "INVALID_" + field.upper(),
            "%s must be a number; received %r" % (field, value),
            field,
        )
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal(
            "INVALID_" + field.upper(),
            "%s must be a finite number; received %r" % (field, value),
            field,
        )
    if minimum is not None:
        if exclusive and number <= minimum:
            raise _Refusal(
                "INVALID_" + field.upper(),
                "%s must be greater than %s; received %r" % (field, minimum, value),
                field,
            )
        if not exclusive and number < minimum:
            raise _Refusal(
                "INVALID_" + field.upper(),
                "%s must be at least %s; received %r" % (field, minimum, value),
                field,
            )
    return number


def _req_choice(value, allowed, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "INVALID_" + field.upper(),
            "%s must be one of %s; received %r" % (field, ", ".join(allowed), value),
            field,
        )
    return value


def _req_categories(value) -> List[str]:
    if not isinstance(value, list) or not value:
        raise _Refusal(
            "INVALID_LINEN_CATEGORIES",
            "linen_categories must be a non-empty list drawn from %s; received %r"
            % (", ".join(HOTEL_CATEGORIES), value),
            "linen_categories",
        )
    picked: List[str] = []
    for item in value:
        if not isinstance(item, str) or item not in HOTEL_CATEGORIES:
            raise _Refusal(
                "INVALID_LINEN_CATEGORIES",
                "linen_categories entries must be one of %s; received %r"
                % (", ".join(HOTEL_CATEGORIES), item),
                "linen_categories",
            )
        if item in picked:
            raise _Refusal(
                "INVALID_LINEN_CATEGORIES",
                "linen_categories must not repeat a category; %r appears more than once" % (item,),
                "linen_categories",
            )
        picked.append(item)
    return picked


# ---------------------------------------------------------------- state models


class SiteReference(BaseModel):
    """Fixed hotel reference data for SITE-LAKE-04 in the 2026 summer programme."""

    site_id: Literal["SITE-LAKE-04"] = Field(
        default="SITE-LAKE-04",
        description="Fixed SITE-LAKE-04 business identifier for Lakeside Hotel Duluth; never changes.",
    )
    site_name: Literal["Lakeside Hotel Duluth"] = Field(
        default="Lakeside Hotel Duluth",
        description="Fixed printed site name Lakeside Hotel Duluth; never changes.",
    )
    time_zone: Literal["America/Chicago"] = Field(
        default="America/Chicago",
        description="Fixed IANA zone America/Chicago used for service_date and local pickup-window validation.",
    )
    program_start: Literal["2026-06-01"] = Field(
        default="2026-06-01",
        description="First date of the 2026 summer programme, 2026-06-01; fixed.",
    )
    program_end: Literal["2026-09-30"] = Field(
        default="2026-09-30",
        description="Last date of the 2026 summer programme, 2026-09-30; fixed.",
    )
    linen_categories: List[HotelLinenCategory] = Field(
        default_factory=lambda: ["BED_LINEN", "TERRY", "TABLE_LINEN"],
        description="Hotel-usable closed subset BED_LINEN, TERRY, TABLE_LINEN of the shared linen-category enum.",
    )
    currency: Literal["USD"] = Field(
        default="USD",
        description="Fixed USD; no payment workflow is in scope.",
    )
    program_reference: Literal["NSL-2026"] = Field(
        default="NSL-2026",
        description="Fixed NSL-2026 programme label; not a wire key.",
    )


class ExchangeRequestDraft(BaseModel):
    """Local unsent staging row for a new or next version of a hotel exchange request."""

    exchange_id: str = Field(
        ...,
        min_length=1,
        description="Business id for the request; generated for a new request or copied from an exported request being corrected or cancelled.",
    )
    site_id: Literal["SITE-LAKE-04"] = Field(
        default="SITE-LAKE-04",
        description="Fixed SITE-LAKE-04 copied into the eventual wire.",
    )
    site_name: Literal["Lakeside Hotel Duluth"] = Field(
        default="Lakeside Hotel Duluth",
        description="Fixed Lakeside Hotel Duluth copied into the eventual wire.",
    )
    service_date: str = Field(
        ...,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Requested local service date YYYY-MM-DD in America/Chicago.",
    )
    pickup_window_start: str = Field(
        ...,
        description="Start of the local pickup window as ISO 8601 UTC; falls on service_date in America/Chicago.",
    )
    pickup_window_end: str = Field(
        ...,
        description="End of the local pickup window as ISO 8601 UTC; falls on service_date and is after the start.",
    )
    soiled_cart_count: int = Field(
        ...,
        ge=0,
        description="Integer count of soiled carts the hotel will release.",
    )
    soiled_estimated_weight_lb: float = Field(
        ...,
        ge=0.0,
        description="Hotel estimate in decimal pounds; not a scale weight.",
    )
    linen_categories: List[HotelLinenCategory] = Field(
        ...,
        min_length=1,
        description="Non-empty array from BED_LINEN, TERRY, TABLE_LINEN naming the categories in the exchange.",
    )
    clean_cart_count_requested: int = Field(
        ...,
        ge=0,
        description="Integer clean carts requested.",
    )
    status: RequestStatus = Field(
        ...,
        description="REQUESTED or CANCELLED; CANCELLED is allowed only for a draft targeting an already exported exchange_id.",
    )
    created_at: str = Field(
        ...,
        description="ISO 8601 UTC instant when the draft was staged; never later than its export requested_at.",
    )


class ExchangeRequestVersion(BaseModel):
    """Append-only hotel-owned exchange-request business record exported to NorthshoreLinen."""

    exchange_id: str = Field(
        ...,
        min_length=1,
        description="Business id of the request; one append-only version chain per id.",
    )
    version: int = Field(
        ...,
        ge=1,
        description="Integer version; the highest version for the exchange_id is current.",
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Null on version 1; otherwise the immediately previous version integer.",
    )
    site_id: Literal["SITE-LAKE-04"] = Field(
        default="SITE-LAKE-04",
        description="Fixed SITE-LAKE-04 emitted on every version.",
    )
    site_name: Literal["Lakeside Hotel Duluth"] = Field(
        default="Lakeside Hotel Duluth",
        description="Fixed Lakeside Hotel Duluth emitted on every version.",
    )
    service_date: str = Field(
        ...,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Caller-selected YYYY-MM-DD in America/Chicago; preserved through export.",
    )
    pickup_window_start: str = Field(
        ...,
        description="ISO 8601 UTC start of the local pickup window; used as the correction cutoff.",
    )
    pickup_window_end: str = Field(
        ...,
        description="ISO 8601 UTC end of the local pickup window; after the start.",
    )
    soiled_cart_count: int = Field(
        ...,
        ge=0,
        description="Integer soiled-cart count emitted to NorthshoreLinen.",
    )
    soiled_estimated_weight_lb: float = Field(
        ...,
        ge=0.0,
        description="Decimal-pound hotel estimate emitted to NorthshoreLinen; stored and compared without rounding.",
    )
    linen_categories: List[HotelLinenCategory] = Field(
        ...,
        min_length=1,
        description="Non-empty array from BED_LINEN, TERRY, TABLE_LINEN emitted to NorthshoreLinen.",
    )
    clean_cart_count_requested: int = Field(
        ...,
        ge=0,
        description="Integer clean carts requested.",
    )
    status: RequestStatus = Field(
        ...,
        description="REQUESTED or CANCELLED; CANCELLED is terminal for the exchange_id.",
    )
    requested_at: str = Field(
        ...,
        description="ISO 8601 UTC export instant; never before draft creation.",
    )


class DeliveryConfirmationVersion(BaseModel):
    """Immutable verbatim imported courier custody evidence for the CLEAN_TO_SITE leg."""

    confirmation_id: str = Field(
        ...,
        min_length=1,
        description="Courier business id; the version chain is per confirmation_id.",
    )
    version: int = Field(
        ...,
        ge=1,
        description="Integer version; the highest version is current; prior versions remain retired evidence.",
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Null on version 1; otherwise the immediately previous version integer.",
    )
    movement_id: str = Field(
        ...,
        min_length=1,
        description="Peer-generated transport movement id; preserved even though it need not exist locally.",
    )
    movement_version: int = Field(
        ...,
        ge=1,
        description="Peer transport version integer; preserved verbatim.",
    )
    exchange_id: str = Field(
        ...,
        min_length=1,
        description="Exchange id cited by the courier; matches an exported hotel request.",
    )
    exchange_version: int = Field(
        ...,
        ge=1,
        description="Exchange version cited by the courier; matches an exported hotel request version.",
    )
    leg: Leg = Field(
        ...,
        description="CLEAN_TO_SITE for this member; SOILED_TO_PLANT confirmations are refused.",
    )
    service_date: str = Field(
        ...,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Courier service date YYYY-MM-DD in America/Chicago; preserved verbatim.",
    )
    pickup_site_id: str = Field(
        ...,
        min_length=1,
        description="Courier pickup site id; PLANT-NSL-01 for accepted clean-leg records.",
    )
    pickup_site_name: str = Field(
        ...,
        min_length=1,
        description="Courier printed pickup site name; preserved verbatim.",
    )
    delivery_site_id: str = Field(
        ...,
        min_length=1,
        description="Courier delivery site id; SITE-LAKE-04 for accepted records.",
    )
    delivery_site_name: str = Field(
        ...,
        min_length=1,
        description="Courier printed delivery site name; preserved verbatim.",
    )
    cart_count: int = Field(
        ...,
        ge=0,
        description="Integer cart count in the courier confirmation.",
    )
    pickup_event_time: str = Field(
        ...,
        description="ISO 8601 UTC custody pickup instant; not after delivery_event_time.",
    )
    pickup_weight_lb: float = Field(
        ...,
        ge=0.0,
        description="Decimal-pound custody pickup weight; preserved verbatim.",
    )
    delivery_event_time: str = Field(
        ...,
        description="ISO 8601 UTC custody delivery instant; not after recorded_at.",
    )
    delivery_weight_lb: float = Field(
        ...,
        ge=0.0,
        description="Decimal-pound custody delivery weight; preserved verbatim.",
    )
    signed_by: str = Field(
        ...,
        min_length=1,
        description="Printed name of the site representative who released or received custody.",
    )
    condition: Condition = Field(
        ...,
        description="OK, DAMAGED, SHORT, OVER or EXCEPTION as reported by the courier.",
    )
    status: ConfirmationStatus = Field(
        ...,
        description="DELIVERED or EXCEPTION; either is stored as the courier's outcome.",
    )
    recorded_at: str = Field(
        ...,
        description="ISO 8601 UTC courier recording instant; between delivery_event_time and current_time.",
    )


class CleanLinenReceiptVersion(BaseModel):
    """Hotel-local clean-linen receipt acceptance or dispute evidence."""

    receipt_id: str = Field(
        ...,
        min_length=1,
        description="Hotel-generated receipt business id RCPT-LAKE-2026-####; one version chain per id.",
    )
    version: int = Field(
        ...,
        ge=1,
        description="Integer version; the highest version is current; prior versions remain retired evidence.",
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Null on version 1; otherwise the immediately previous version integer.",
    )
    confirmation_id: str = Field(
        ...,
        min_length=1,
        description="Courier confirmation id cited by this acceptance.",
    )
    confirmation_version: int = Field(
        ...,
        ge=1,
        description="Courier confirmation version cited; current when recorded or amended.",
    )
    exchange_id: str = Field(
        ...,
        min_length=1,
        description="Hotel exchange id served by the trip; matches the cited confirmation.",
    )
    exchange_version: int = Field(
        ...,
        ge=1,
        description="Exported exchange version served by the trip; matches the cited confirmation.",
    )
    received_at: str = Field(
        ...,
        description="ISO 8601 UTC hotel receipt instant; at or after the confirmation delivery_event_time and not after current_time.",
    )
    signed_by: str = Field(
        ...,
        min_length=1,
        description="Printed name of the hotel receiving representative.",
    )
    observed_cart_count: int = Field(
        ...,
        ge=0,
        description="Integer cart count observed by the hotel; non-negative.",
    )
    observed_weight_lb: float = Field(
        ...,
        ge=0.0,
        description="Decimal-pound clean weight observed by the hotel; compared without rounding.",
    )
    condition: Condition = Field(
        ...,
        description="OK, DAMAGED, SHORT, OVER or EXCEPTION as observed by the hotel.",
    )
    disposition: Disposition = Field(
        ...,
        description="ACCEPTED or DISPUTED on active versions; VOIDED on the terminal void version.",
    )


def _opening_drafts() -> Dict[str, ExchangeRequestDraft]:
    """The single unsent draft held at the shared opening instant."""

    draft = ExchangeRequestDraft(
        exchange_id="EXC-LAKE-2026-0017",
        site_id="SITE-LAKE-04",
        site_name="Lakeside Hotel Duluth",
        service_date="2026-06-17",
        pickup_window_start="2026-06-17T14:00:00Z",
        pickup_window_end="2026-06-17T16:00:00Z",
        soiled_cart_count=8,
        soiled_estimated_weight_lb=512.0,
        linen_categories=["BED_LINEN", "TERRY", "TABLE_LINEN"],
        clean_cart_count_requested=8,
        status="REQUESTED",
        created_at="2026-06-15T13:00:00Z",
    )
    return {draft.exchange_id: draft}


class LakesideHotelState(BaseModel):
    """Complete state of the Lakeside Hotel housekeeping desk."""

    current_time: str = Field(
        default=OPENING_TIME,
        description="ISO 8601 UTC instant owned by the runtime; tools read it and stamp new records with it.",
    )
    site_reference: SiteReference = Field(
        default_factory=SiteReference,
        description="Fixed SITE-LAKE-04 reference row for the 2026 summer programme.",
    )
    exchange_drafts: Dict[str, ExchangeRequestDraft] = Field(
        default_factory=_opening_drafts,
        description="Unsent staging rows keyed by exchange_id; at most one draft per exchange_id.",
    )
    exchange_versions: Dict[str, List[ExchangeRequestVersion]] = Field(
        default_factory=dict,
        description="Append-only exported exchange-request version chains keyed by exchange_id, ascending by version.",
    )
    delivery_confirmations: Dict[str, List[DeliveryConfirmationVersion]] = Field(
        default_factory=dict,
        description="Imported courier confirmation version chains keyed by confirmation_id, ascending by version.",
    )
    clean_linen_receipts: Dict[str, List[CleanLinenReceiptVersion]] = Field(
        default_factory=dict,
        description="Hotel receipt version chains keyed by receipt_id, ascending by version.",
    )


DATABASE_SCHEMA = [
    SiteReference,
    ExchangeRequestDraft,
    ExchangeRequestVersion,
    DeliveryConfirmationVersion,
    CleanLinenReceiptVersion,
    LakesideHotelState,
]


AUTHORING_POLICY = {
    "seed": [
        "/exchange_drafts",
        "/exchange_versions",
        "/delivery_confirmations",
        "/clean_linen_receipts",
    ],
    "advance": [
        "/delivery_confirmations",
    ],
    "protected": [
        "/site_reference",
    ],
    "collections": {
        "/exchange_drafts": {"key": "exchange_id"},
    },
}


def _check_append_only(name: str, before_map: dict, after_map: dict) -> None:
    for key in sorted(before_map or {}):
        rows = before_map[key] or []
        new_rows = (after_map or {}).get(key) or []
        for row in rows:
            if not any(candidate == row for candidate in new_rows):
                raise ValueError(
                    "%s[%s] version %r is committed history and must not be changed or removed"
                    % (name, key, row.get("version"))
                )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate links, identity copies and version chains for authored state."""

    reference = after.get("site_reference") or {}
    if (
        reference.get("site_id") != SITE_ID
        or reference.get("site_name") != SITE_NAME
        or reference.get("time_zone") != TIME_ZONE
    ):
        raise ValueError(
            "site_reference must remain %s / %s / %s" % (SITE_ID, SITE_NAME, TIME_ZONE)
        )

    drafts = after.get("exchange_drafts") or {}
    for key in sorted(drafts):
        draft = drafts[key]
        if draft.get("exchange_id") != key:
            raise ValueError(
                "exchange_drafts[%s].exchange_id is %r; a draft must be stored under its exchange_id"
                % (key, draft.get("exchange_id"))
            )
        if draft.get("site_id") != SITE_ID or draft.get("site_name") != SITE_NAME:
            raise ValueError(
                "exchange_drafts[%s] must carry site_id %s and site_name %s"
                % (key, SITE_ID, SITE_NAME)
            )

    versions = after.get("exchange_versions") or {}
    for exchange_id in sorted(versions):
        chain = versions[exchange_id] or []
        if not chain:
            raise ValueError("exchange_versions[%s] must hold at least one version" % (exchange_id,))
        for position, row in enumerate(chain):
            expected = position + 1
            if row.get("exchange_id") != exchange_id:
                raise ValueError(
                    "exchange_versions[%s] position %d carries exchange_id %r"
                    % (exchange_id, expected, row.get("exchange_id"))
                )
            if row.get("version") != expected:
                raise ValueError(
                    "exchange_versions[%s] position %d carries version %r; versions must run 1, 2, 3 in order"
                    % (exchange_id, expected, row.get("version"))
                )
            if expected == 1 and row.get("supersedes_version") is not None:
                raise ValueError(
                    "exchange_versions[%s] version 1 must have supersedes_version null" % (exchange_id,)
                )
            if expected > 1 and row.get("supersedes_version") != expected - 1:
                raise ValueError(
                    "exchange_versions[%s] version %d must have supersedes_version %d, not %r"
                    % (exchange_id, expected, expected - 1, row.get("supersedes_version"))
                )
            if row.get("site_id") != SITE_ID or row.get("site_name") != SITE_NAME:
                raise ValueError(
                    "exchange_versions[%s] version %d must carry site_id %s and site_name %s"
                    % (exchange_id, expected, SITE_ID, SITE_NAME)
                )
            if row.get("status") not in REQUEST_STATUSES:
                raise ValueError(
                    "exchange_versions[%s] version %d status %r must be REQUESTED or CANCELLED"
                    % (exchange_id, expected, row.get("status"))
                )
            if position > 0 and chain[position - 1].get("status") == "CANCELLED":
                raise ValueError(
                    "exchange_versions[%s] version %d follows a CANCELLED version; CANCELLED is terminal"
                    % (exchange_id, expected)
                )
        if chain[0].get("status") != "REQUESTED":
            raise ValueError(
                "exchange_versions[%s] version 1 must be REQUESTED; a CANCELLED version requires an exported request"
                % (exchange_id,)
            )

    confirmations = after.get("delivery_confirmations") or {}
    for confirmation_id in sorted(confirmations):
        chain = confirmations[confirmation_id] or []
        if not chain:
            raise ValueError(
                "delivery_confirmations[%s] must hold at least one version" % (confirmation_id,)
            )
        for position, row in enumerate(chain):
            expected = position + 1
            if row.get("confirmation_id") != confirmation_id:
                raise ValueError(
                    "delivery_confirmations[%s] position %d carries confirmation_id %r"
                    % (confirmation_id, expected, row.get("confirmation_id"))
                )
            if row.get("version") != expected:
                raise ValueError(
                    "delivery_confirmations[%s] position %d carries version %r; versions must run 1, 2, 3 in order"
                    % (confirmation_id, expected, row.get("version"))
                )
            if expected == 1 and row.get("supersedes_version") is not None:
                raise ValueError(
                    "delivery_confirmations[%s] version 1 must have supersedes_version null"
                    % (confirmation_id,)
                )
            if expected > 1 and row.get("supersedes_version") != expected - 1:
                raise ValueError(
                    "delivery_confirmations[%s] version %d must have supersedes_version %d, not %r"
                    % (confirmation_id, expected, expected - 1, row.get("supersedes_version"))
                )
            if row.get("leg") != "CLEAN_TO_SITE":
                raise ValueError(
                    "delivery_confirmations[%s] version %d leg %r must be CLEAN_TO_SITE; this member accepts only the clean leg"
                    % (confirmation_id, expected, row.get("leg"))
                )
            if row.get("delivery_site_id") != SITE_ID:
                raise ValueError(
                    "delivery_confirmations[%s] version %d delivery_site_id %r must be %s"
                    % (confirmation_id, expected, row.get("delivery_site_id"), SITE_ID)
                )
            cited_exchange = row.get("exchange_id")
            cited_version = row.get("exchange_version")
            exchange_chain = versions.get(cited_exchange) or []
            if not any(item.get("version") == cited_version for item in exchange_chain):
                raise ValueError(
                    "delivery_confirmations[%s] version %d cites exchange %r version %r, which is not an exported exchange-request version; export it first"
                    % (confirmation_id, expected, cited_exchange, cited_version)
                )

    receipts = after.get("clean_linen_receipts") or {}
    current_claims: Dict[tuple, str] = {}
    for receipt_id in sorted(receipts):
        chain = receipts[receipt_id] or []
        if not chain:
            raise ValueError("clean_linen_receipts[%s] must hold at least one version" % (receipt_id,))
        for position, row in enumerate(chain):
            expected = position + 1
            if row.get("receipt_id") != receipt_id:
                raise ValueError(
                    "clean_linen_receipts[%s] position %d carries receipt_id %r"
                    % (receipt_id, expected, row.get("receipt_id"))
                )
            if row.get("version") != expected:
                raise ValueError(
                    "clean_linen_receipts[%s] position %d carries version %r; versions must run 1, 2, 3 in order"
                    % (receipt_id, expected, row.get("version"))
                )
            if expected == 1 and row.get("supersedes_version") is not None:
                raise ValueError(
                    "clean_linen_receipts[%s] version 1 must have supersedes_version null" % (receipt_id,)
                )
            if expected > 1 and row.get("supersedes_version") != expected - 1:
                raise ValueError(
                    "clean_linen_receipts[%s] version %d must have supersedes_version %d, not %r"
                    % (receipt_id, expected, expected - 1, row.get("supersedes_version"))
                )
            if row.get("disposition") not in DISPOSITIONS + ("VOIDED",):
                raise ValueError(
                    "clean_linen_receipts[%s] version %d disposition %r must be ACCEPTED, DISPUTED or VOIDED"
                    % (receipt_id, expected, row.get("disposition"))
                )
            if position > 0 and chain[position - 1].get("disposition") == "VOIDED":
                raise ValueError(
                    "clean_linen_receipts[%s] version %d follows a VOIDED version; VOIDED is terminal"
                    % (receipt_id, expected)
                )
            cited = confirmations.get(row.get("confirmation_id")) or []
            if not any(item.get("version") == row.get("confirmation_version") for item in cited):
                raise ValueError(
                    "clean_linen_receipts[%s] version %d cites confirmation %r version %r, which is not held"
                    % (receipt_id, expected, row.get("confirmation_id"), row.get("confirmation_version"))
                )
            cited_exchange = versions.get(row.get("exchange_id")) or []
            if not any(item.get("version") == row.get("exchange_version") for item in cited_exchange):
                raise ValueError(
                    "clean_linen_receipts[%s] version %d cites exchange %r version %r, which is not an exported exchange-request version"
                    % (receipt_id, expected, row.get("exchange_id"), row.get("exchange_version"))
                )
        current = chain[-1]
        if current.get("disposition") != "VOIDED":
            claim = (current.get("confirmation_id"), current.get("confirmation_version"))
            if claim in current_claims:
                raise ValueError(
                    "clean_linen_receipts[%s] and clean_linen_receipts[%s] both hold a non-void current receipt for confirmation %r version %r; void one before recording another"
                    % (receipt_id, current_claims[claim], claim[0], claim[1])
                )
            current_claims[claim] = receipt_id

    _check_append_only("exchange_versions", before.get("exchange_versions") or {}, versions)
    _check_append_only(
        "delivery_confirmations", before.get("delivery_confirmations") or {}, confirmations
    )
    _check_append_only("clean_linen_receipts", before.get("clean_linen_receipts") or {}, receipts)


def advance(state: dict, new_time: str) -> dict:
    """Apply a runtime clock advance; this member has no time-driven domain effects."""

    current = _parse_instant(state.get("current_time", OPENING_TIME), "current_time")
    target = _parse_instant(new_time, "new_time")
    if target < current:
        raise ValueError(
            "new_time %s precedes the current time %s" % (new_time, state.get("current_time"))
        )
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


class LakesideHotel:
    """Housekeeping desk for Lakeside Hotel Duluth in the 2026 Northshore linen exchange."""

    def __init__(self, config: dict):
        self.config = LakesideHotelState(**config)

    # ------------------------------------------------------------- helpers

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _now_text(self) -> str:
        return _iso_z(self._now())

    def _exchange_chain(self, exchange_id: str) -> List[ExchangeRequestVersion]:
        return self.config.exchange_versions.get(exchange_id, [])

    def _confirmation_chain(self, confirmation_id: str) -> List[DeliveryConfirmationVersion]:
        return self.config.delivery_confirmations.get(confirmation_id, [])

    def _confirmation_at(self, confirmation_id: str, version: int) -> Optional[DeliveryConfirmationVersion]:
        for record in self._confirmation_chain(confirmation_id):
            if record.version == version:
                return record
        return None

    def _confirmation_is_current(self, confirmation_id: str, version: int) -> bool:
        chain = self._confirmation_chain(confirmation_id)
        return bool(chain) and chain[-1].version == version

    def _exchange_is_current(self, exchange_id: str, version: int) -> bool:
        chain = self._exchange_chain(exchange_id)
        return bool(chain) and chain[-1].version == version

    def _has_clean_confirmation(self, exchange_id: str) -> bool:
        for chain in self.config.delivery_confirmations.values():
            for record in chain:
                if record.leg == "CLEAN_TO_SITE" and record.exchange_id == exchange_id:
                    return True
        return False

    def _allocate_exchange_id(self) -> str:
        used = set(self.config.exchange_drafts) | set(self.config.exchange_versions)
        highest = 0
        for candidate in used:
            found = _EXCHANGE_ID_RE.match(candidate)
            if found:
                highest = max(highest, int(found.group(1)))
        number = highest + 1
        while ("EXC-LAKE-2026-%04d" % number) in used:
            number += 1
        return "EXC-LAKE-2026-%04d" % number

    def _allocate_receipt_id(self) -> str:
        used = set(self.config.clean_linen_receipts)
        highest = 0
        for candidate in used:
            found = _RECEIPT_ID_RE.match(candidate)
            if found:
                highest = max(highest, int(found.group(1)))
        number = highest + 1
        while ("RCPT-LAKE-2026-%04d" % number) in used:
            number += 1
        return "RCPT-LAKE-2026-%04d" % number

    def _draft_out(self, draft: ExchangeRequestDraft) -> dict:
        return {
            "exchange_id": draft.exchange_id,
            "site_id": draft.site_id,
            "site_name": draft.site_name,
            "service_date": draft.service_date,
            "pickup_window_start": draft.pickup_window_start,
            "pickup_window_end": draft.pickup_window_end,
            "soiled_cart_count": draft.soiled_cart_count,
            "soiled_estimated_weight_lb": draft.soiled_estimated_weight_lb,
            "linen_categories": list(draft.linen_categories),
            "clean_cart_count_requested": draft.clean_cart_count_requested,
            "status": draft.status,
            "created_at": draft.created_at,
        }

    def _version_out(self, record: ExchangeRequestVersion) -> dict:
        return {
            "exchange_id": record.exchange_id,
            "version": record.version,
            "supersedes_version": record.supersedes_version,
            "site_id": record.site_id,
            "site_name": record.site_name,
            "service_date": record.service_date,
            "pickup_window_start": record.pickup_window_start,
            "pickup_window_end": record.pickup_window_end,
            "soiled_cart_count": record.soiled_cart_count,
            "soiled_estimated_weight_lb": record.soiled_estimated_weight_lb,
            "linen_categories": list(record.linen_categories),
            "clean_cart_count_requested": record.clean_cart_count_requested,
            "status": record.status,
            "requested_at": record.requested_at,
        }

    def _confirmation_out(self, record: DeliveryConfirmationVersion) -> dict:
        return {
            "confirmation_id": record.confirmation_id,
            "version": record.version,
            "supersedes_version": record.supersedes_version,
            "movement_id": record.movement_id,
            "movement_version": record.movement_version,
            "exchange_id": record.exchange_id,
            "exchange_version": record.exchange_version,
            "leg": record.leg,
            "service_date": record.service_date,
            "pickup_site_id": record.pickup_site_id,
            "pickup_site_name": record.pickup_site_name,
            "delivery_site_id": record.delivery_site_id,
            "delivery_site_name": record.delivery_site_name,
            "cart_count": record.cart_count,
            "pickup_event_time": record.pickup_event_time,
            "pickup_weight_lb": record.pickup_weight_lb,
            "delivery_event_time": record.delivery_event_time,
            "delivery_weight_lb": record.delivery_weight_lb,
            "signed_by": record.signed_by,
            "condition": record.condition,
            "status": record.status,
            "recorded_at": record.recorded_at,
        }

    def _receipt_row(self, record: CleanLinenReceiptVersion, is_current: bool) -> dict:
        confirmation = self._confirmation_at(record.confirmation_id, record.confirmation_version)
        if confirmation is None:
            cart_variance = None
            weight_variance = None
        else:
            cart_variance = record.observed_cart_count - confirmation.cart_count
            weight_variance = float(
                _dec(record.observed_weight_lb) - _dec(confirmation.delivery_weight_lb)
            )
        stale = not self._confirmation_is_current(
            record.confirmation_id, record.confirmation_version
        ) or not self._exchange_is_current(record.exchange_id, record.exchange_version)
        return {
            "receipt_id": record.receipt_id,
            "version": record.version,
            "supersedes_version": record.supersedes_version,
            "confirmation_id": record.confirmation_id,
            "confirmation_version": record.confirmation_version,
            "exchange_id": record.exchange_id,
            "exchange_version": record.exchange_version,
            "received_at": record.received_at,
            "signed_by": record.signed_by,
            "observed_cart_count": record.observed_cart_count,
            "observed_weight_lb": record.observed_weight_lb,
            "condition": record.condition,
            "disposition": record.disposition,
            "cart_variance": cart_variance,
            "weight_variance_lb": weight_variance,
            "is_current": is_current,
            "is_stale": stale,
        }

    def _validate_request_fields(
        self,
        service_date,
        pickup_window_start,
        pickup_window_end,
        soiled_cart_count,
        soiled_estimated_weight_lb,
        linen_categories,
        clean_cart_count_requested,
        status,
    ) -> dict:
        reference = self.config.site_reference
        now = self._now()
        booked = _parse_date(service_date, "service_date")
        if booked < _parse_date(reference.program_start, "program_start") or booked > _parse_date(
            reference.program_end, "program_end"
        ):
            raise _Refusal(
                "SERVICE_DATE_OUT_OF_PROGRAM",
                "service_date %s is outside the 2026 summer programme %s to %s"
                % (service_date, reference.program_start, reference.program_end),
                "service_date",
            )
        start = _parse_instant(pickup_window_start, "pickup_window_start")
        end = _parse_instant(pickup_window_end, "pickup_window_end")
        if start >= end:
            raise _Refusal(
                "INVALID_PICKUP_WINDOW",
                "pickup_window_end %r must be later than pickup_window_start %r"
                % (pickup_window_end, pickup_window_start),
                "pickup_window_end",
            )
        if _local_date(start) != booked or _local_date(end) != booked:
            raise _Refusal(
                "PICKUP_WINDOW_NOT_ON_SERVICE_DATE",
                "pickup window %s to %s must fall on service_date %s in America/Chicago"
                % (pickup_window_start, pickup_window_end, service_date),
                "pickup_window_start",
            )
        if start < now:
            raise _Refusal(
                "PICKUP_WINDOW_IN_PAST",
                "pickup_window_start %s must be at or after the current time %s"
                % (pickup_window_start, self._now_text()),
                "pickup_window_start",
            )
        carts = _req_int(soiled_cart_count, "soiled_cart_count", minimum=1)
        weight = _req_number(
            soiled_estimated_weight_lb, "soiled_estimated_weight_lb", minimum=0.0, exclusive=True
        )
        categories = _req_categories(linen_categories)
        clean_carts = _req_int(clean_cart_count_requested, "clean_cart_count_requested", minimum=1)
        request_status = _req_choice(status, REQUEST_STATUSES, "status")
        return {
            "service_date": service_date,
            "pickup_window_start": _iso_z(start),
            "pickup_window_end": _iso_z(end),
            "soiled_cart_count": carts,
            "soiled_estimated_weight_lb": weight,
            "linen_categories": categories,
            "clean_cart_count_requested": clean_carts,
            "status": request_status,
        }

    def _assert_stageable(self, exchange_id: str, status: str) -> None:
        chain = self._exchange_chain(exchange_id)
        if not chain:
            if status != "REQUESTED":
                raise _Refusal(
                    "CANCELLED_REQUIRES_EXPORTED_REQUEST",
                    "exchange_id %r has no exported version; a new request must be staged with status REQUESTED"
                    % (exchange_id,),
                    "status",
                )
            return
        current = chain[-1]
        if current.status == "CANCELLED":
            raise _Refusal(
                "EXCHANGE_REQUEST_CANCELLED",
                "exchange_id %r version %d is CANCELLED and terminal; a new need requires a new exchange_id"
                % (exchange_id, current.version),
                "exchange_id",
            )
        if self._now() >= _parse_instant(current.pickup_window_start, "pickup_window_start"):
            raise _Refusal(
                "CORRECTION_WINDOW_CLOSED",
                "the pickup window for exchange_id %r version %d opened at %s, so no further version may be staged or exported; record a receipt dispute instead"
                % (exchange_id, current.version, current.pickup_window_start),
                "exchange_id",
            )
        if self._has_clean_confirmation(exchange_id):
            raise _Refusal(
                "PICKUP_EVIDENCE_PRESENT",
                "a CLEAN_TO_SITE delivery confirmation for exchange_id %r has already been imported, so the request may no longer be corrected"
                % (exchange_id,),
                "exchange_id",
            )

    def _validate_receipt_evidence(
        self,
        confirmation_id,
        confirmation_version,
        exchange_id,
        exchange_version,
        received_at,
        signed_by,
        observed_cart_count,
        observed_weight_lb,
        condition,
        disposition,
        ignore_receipt_id,
    ) -> dict:
        cited_id = _req_str(confirmation_id, "confirmation_id")
        cited_version = _req_int(confirmation_version, "confirmation_version", minimum=1)
        exchange_ref = _req_str(exchange_id, "exchange_id")
        exchange_ref_version = _req_int(exchange_version, "exchange_version", minimum=1)
        chain = self._confirmation_chain(cited_id)
        if not chain:
            raise _Refusal(
                "UNKNOWN_CONFIRMATION",
                "no imported delivery confirmation with confirmation_id %r; import it with import_delivery_confirmation first"
                % (cited_id,),
                "confirmation_id",
            )
        current = chain[-1]
        if current.version != cited_version:
            raise _Refusal(
                "CONFIRMATION_NOT_CURRENT",
                "confirmation %r version %d is not current; version %d is current, so cite that version"
                % (cited_id, cited_version, current.version),
                "confirmation_version",
            )
        if current.leg != "CLEAN_TO_SITE" or current.delivery_site_id != self.config.site_reference.site_id:
            raise _Refusal(
                "CONFIRMATION_NOT_ADDRESSED_HERE",
                "confirmation %r version %d is not a CLEAN_TO_SITE record addressed to %s"
                % (cited_id, cited_version, self.config.site_reference.site_id),
                "confirmation_id",
            )
        if current.exchange_id != exchange_ref or current.exchange_version != exchange_ref_version:
            raise _Refusal(
                "EXCHANGE_MISMATCH",
                "confirmation %r version %d cites exchange %r version %d; pass those values"
                % (cited_id, cited_version, current.exchange_id, current.exchange_version),
                "exchange_id",
            )
        if not any(
            record.version == exchange_ref_version for record in self._exchange_chain(exchange_ref)
        ):
            raise _Refusal(
                "UNKNOWN_EXCHANGE_VERSION",
                "exchange %r version %d was not exported by this hotel"
                % (exchange_ref, exchange_ref_version),
                "exchange_version",
            )
        received = _parse_instant(received_at, "received_at")
        delivered = _parse_instant(current.delivery_event_time, "delivery_event_time")
        if received < delivered:
            raise _Refusal(
                "RECEIVED_BEFORE_DELIVERY",
                "received_at %s is before the confirmation delivery event %s"
                % (received_at, current.delivery_event_time),
                "received_at",
            )
        if received > self._now():
            raise _Refusal(
                "RECEIVED_IN_FUTURE",
                "received_at %s is after the current time %s" % (received_at, self._now_text()),
                "received_at",
            )
        receiver = _req_str(signed_by, "signed_by")
        carts = _req_int(observed_cart_count, "observed_cart_count", minimum=0)
        weight = _req_number(observed_weight_lb, "observed_weight_lb", minimum=0.0)
        observed_condition = _req_choice(condition, CONDITIONS, "condition")
        outcome = _req_choice(disposition, DISPOSITIONS, "disposition")
        if outcome == "ACCEPTED":
            if observed_condition != "OK" or carts != current.cart_count:
                raise _Refusal(
                    "ACCEPTANCE_MISMATCH",
                    "ACCEPTED requires condition OK and observed_cart_count %d; received condition %r and observed_cart_count %d"
                    % (current.cart_count, observed_condition, carts),
                    "disposition",
                )
        else:
            same_weight = _dec(weight) == _dec(current.delivery_weight_lb)
            if observed_condition == "OK" and carts == current.cart_count and same_weight:
                raise _Refusal(
                    "DISPUTE_REQUIRES_DIFFERENCE",
                    "DISPUTED requires condition other than OK, a different cart count than %d or a different clean weight than %s; record ACCEPTED instead"
                    % (current.cart_count, current.delivery_weight_lb),
                    "disposition",
                )
        for other_id in sorted(self.config.clean_linen_receipts):
            if other_id == ignore_receipt_id:
                continue
            other_current = self.config.clean_linen_receipts[other_id][-1]
            if (
                other_current.disposition != "VOIDED"
                and other_current.confirmation_id == cited_id
                and other_current.confirmation_version == cited_version
            ):
                raise _Refusal(
                    "RECEIPT_ALREADY_RECORDED",
                    "receipt %r already holds a non-void acceptance for confirmation %r version %d; amend or void that receipt instead"
                    % (other_id, cited_id, cited_version),
                    "confirmation_id",
                )
        return {
            "confirmation_id": cited_id,
            "confirmation_version": cited_version,
            "exchange_id": exchange_ref,
            "exchange_version": exchange_ref_version,
            "received_at": received_at,
            "signed_by": receiver,
            "observed_cart_count": carts,
            "observed_weight_lb": weight,
            "condition": observed_condition,
            "disposition": outcome,
        }

    # --------------------------------------------------------------- tools

    @tool
    def get_site_reference(self) -> dict:
        """Read the hotel's fixed site identity, time zone, programme window and linen catalog.

        Returns:
            A dict with site_id, site_name, time_zone, program_start, program_end,
            linen_categories, currency and program_reference for SITE-LAKE-04.
        """
        reference = self.config.site_reference
        return {
            "site_id": reference.site_id,
            "site_name": reference.site_name,
            "time_zone": reference.time_zone,
            "program_start": reference.program_start,
            "program_end": reference.program_end,
            "linen_categories": list(reference.linen_categories),
            "currency": reference.currency,
            "program_reference": reference.program_reference,
        }

    @tool
    def create_exchange_request_draft(
        self,
        service_date: str,
        pickup_window_start: str,
        pickup_window_end: str,
        soiled_cart_count: int,
        soiled_estimated_weight_lb: float,
        linen_categories: List[str],
        clean_cart_count_requested: int,
        status: Literal["REQUESTED", "CANCELLED"],
        exchange_id: Optional[str] = None,
    ) -> dict:
        """Stage an unsent exchange-request version that is not yet visible to NorthshoreLinen.

        Args:
            service_date: Requested local service date YYYY-MM-DD in America/Chicago, inside
                2026-06-01 through 2026-09-30.
            pickup_window_start: ISO 8601 UTC start of the local pickup window; it must fall on
                service_date in America/Chicago and not precede the current time.
            pickup_window_end: ISO 8601 UTC end of the local pickup window; later than the start
                and on the same local service date.
            soiled_cart_count: Positive integer soiled-cart count.
            soiled_estimated_weight_lb: Positive estimated soiled weight in decimal pounds.
            linen_categories: Non-empty list drawn from BED_LINEN, TERRY, TABLE_LINEN, without repeats.
            clean_cart_count_requested: Positive integer clean-cart count requested.
            status: REQUESTED, or CANCELLED when staging a withdrawal of an exported request
                that is still before pickup.
            exchange_id: Exported exchange id to stage a corrective or CANCELLED version for;
                omit to allocate a new EXC-LAKE-2026-#### id.

        Returns:
            A dict with draft true plus exchange_id, site_id, site_name, service_date, both
            pickup window instants, soiled_cart_count, soiled_estimated_weight_lb,
            linen_categories, clean_cart_count_requested, status and created_at. Send it with
            export_exchange_request.
        """
        try:
            values = self._validate_request_fields(
                service_date,
                pickup_window_start,
                pickup_window_end,
                soiled_cart_count,
                soiled_estimated_weight_lb,
                linen_categories,
                clean_cart_count_requested,
                status,
            )
            if exchange_id is None:
                if values["status"] != "REQUESTED":
                    raise _Refusal(
                        "CANCELLED_REQUIRES_EXPORTED_REQUEST",
                        "a new exchange request must be staged with status REQUESTED; supply an exported exchange_id to withdraw one",
                        "status",
                    )
                target = self._allocate_exchange_id()
            else:
                target = _req_str(exchange_id, "exchange_id")
                if target not in self.config.exchange_versions:
                    raise _Refusal(
                        "UNKNOWN_EXCHANGE_ID",
                        "exchange_id %r has no exported version; omit exchange_id to allocate a new request"
                        % (target,),
                        "exchange_id",
                    )
                if target in self.config.exchange_drafts:
                    raise _Refusal(
                        "DRAFT_ALREADY_EXISTS",
                        "exchange_id %r already has an unsent draft; update it with update_exchange_request_draft"
                        % (target,),
                        "exchange_id",
                    )
                self._assert_stageable(target, values["status"])
            reference = self.config.site_reference
            draft = ExchangeRequestDraft(
                exchange_id=target,
                site_id=reference.site_id,
                site_name=reference.site_name,
                created_at=self._now_text(),
                **values,
            )
            self.config.exchange_drafts[target] = draft
            return {"draft": True, **self._draft_out(draft)}
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    @tool
    def update_exchange_request_draft(
        self,
        exchange_id: str,
        service_date: str,
        pickup_window_start: str,
        pickup_window_end: str,
        soiled_cart_count: int,
        soiled_estimated_weight_lb: float,
        linen_categories: List[str],
        clean_cart_count_requested: int,
        status: Literal["REQUESTED", "CANCELLED"],
    ) -> dict:
        """Replace every business value of an existing unsent exchange-request draft.

        Args:
            exchange_id: Draft exchange id from create_exchange_request_draft or
                list_exchange_requests.
            service_date: Requested local service date YYYY-MM-DD in America/Chicago, inside
                2026-06-01 through 2026-09-30.
            pickup_window_start: ISO 8601 UTC start of the local pickup window; on service_date
                in America/Chicago and not before the current time.
            pickup_window_end: ISO 8601 UTC end of the local pickup window; after the start and
                on the same local service date.
            soiled_cart_count: Positive integer soiled-cart count.
            soiled_estimated_weight_lb: Positive estimated soiled weight in decimal pounds.
            linen_categories: Non-empty list drawn from BED_LINEN, TERRY, TABLE_LINEN, without repeats.
            clean_cart_count_requested: Positive integer clean-cart count requested.
            status: REQUESTED, or CANCELLED when the exchange_id already has an exported version
                and is still before pickup.

        Returns:
            A dict with draft true and the same fields as create_exchange_request_draft, with the
            original exchange_id and created_at retained. A refusal leaves the draft unchanged.
        """
        try:
            target = _req_str(exchange_id, "exchange_id")
            draft = self.config.exchange_drafts.get(target)
            if draft is None:
                raise _Refusal(
                    "DRAFT_NOT_FOUND",
                    "no unsent draft exists for exchange_id %r; stage one with create_exchange_request_draft"
                    % (target,),
                    "exchange_id",
                )
            values = self._validate_request_fields(
                service_date,
                pickup_window_start,
                pickup_window_end,
                soiled_cart_count,
                soiled_estimated_weight_lb,
                linen_categories,
                clean_cart_count_requested,
                status,
            )
            self._assert_stageable(target, values["status"])
            reference = self.config.site_reference
            replacement = ExchangeRequestDraft(
                exchange_id=target,
                site_id=reference.site_id,
                site_name=reference.site_name,
                created_at=draft.created_at,
                **values,
            )
            self.config.exchange_drafts[target] = replacement
            return {"draft": True, **self._draft_out(replacement)}
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    @tool
    def discard_exchange_request_draft(self, exchange_id: str) -> dict:
        """Delete an unsent exchange-request draft so a known-wrong request never crosses the wire.

        Args:
            exchange_id: Draft exchange id from create_exchange_request_draft or
                list_exchange_requests.

        Returns:
            A dict with exchange_id and discarded true. Already exported versions of the same
            exchange_id are untouched.
        """
        try:
            target = _req_str(exchange_id, "exchange_id")
            if target not in self.config.exchange_drafts:
                raise _Refusal(
                    "DRAFT_NOT_FOUND",
                    "no unsent draft exists for exchange_id %r" % (target,),
                    "exchange_id",
                )
            del self.config.exchange_drafts[target]
            return {"exchange_id": target, "discarded": True}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def export_exchange_request(self, exchange_id: str) -> dict:
        """Export the staged draft to NorthshoreLinen as the next exchange-request version.

        Args:
            exchange_id: Draft exchange id from create_exchange_request_draft or
                list_exchange_requests.

        Returns:
            The flat exchange-request wire for NorthshoreLinen: exchange_id, version,
            supersedes_version, site_id, site_name, service_date, both pickup window instants,
            soiled_cart_count, soiled_estimated_weight_lb, linen_categories,
            clean_cart_count_requested, status and requested_at.
        """
        try:
            target = _req_str(exchange_id, "exchange_id")
            draft = self.config.exchange_drafts.get(target)
            if draft is None:
                raise _Refusal(
                    "DRAFT_NOT_FOUND",
                    "no unsent draft exists for exchange_id %r; stage one with create_exchange_request_draft"
                    % (target,),
                    "exchange_id",
                )
            values = self._validate_request_fields(
                draft.service_date,
                draft.pickup_window_start,
                draft.pickup_window_end,
                draft.soiled_cart_count,
                draft.soiled_estimated_weight_lb,
                list(draft.linen_categories),
                draft.clean_cart_count_requested,
                draft.status,
            )
            existing = list(self._exchange_chain(target))
            if existing:
                current = existing[-1]
                if current.status == "CANCELLED":
                    raise _Refusal(
                        "EXCHANGE_REQUEST_CANCELLED",
                        "exchange_id %r version %d is CANCELLED and terminal; a new need requires a new exchange_id"
                        % (target, current.version),
                        "exchange_id",
                    )
                if self._now() >= _parse_instant(current.pickup_window_start, "pickup_window_start"):
                    raise _Refusal(
                        "CORRECTION_WINDOW_CLOSED",
                        "the pickup window for exchange_id %r version %d opened at %s, so the request may no longer be corrected or cancelled"
                        % (target, current.version, current.pickup_window_start),
                        "exchange_id",
                    )
                if self._has_clean_confirmation(target):
                    raise _Refusal(
                        "PICKUP_EVIDENCE_PRESENT",
                        "a CLEAN_TO_SITE delivery confirmation for exchange_id %r has already been imported, so the request may no longer be corrected or cancelled"
                        % (target,),
                        "exchange_id",
                    )
                version = current.version + 1
                supersedes = current.version
            else:
                if values["status"] != "REQUESTED":
                    raise _Refusal(
                        "CANCELLED_REQUIRES_EXPORTED_REQUEST",
                        "exchange_id %r has no exported version; a first version must be REQUESTED"
                        % (target,),
                        "status",
                    )
                version = 1
                supersedes = None
            reference = self.config.site_reference
            record = ExchangeRequestVersion(
                exchange_id=target,
                version=version,
                supersedes_version=supersedes,
                site_id=reference.site_id,
                site_name=reference.site_name,
                requested_at=self._now_text(),
                **values,
            )
            self.config.exchange_versions[target] = existing + [record]
            del self.config.exchange_drafts[target]
            return self._version_out(record)
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    @tool
    def list_exchange_requests(
        self,
        exchange_id: Optional[str] = None,
        include_drafts: bool = True,
        include_retired: bool = False,
    ) -> dict:
        """List staged drafts and exported exchange-request versions with currentness flags.

        Args:
            exchange_id: Optional business id filter from create_exchange_request_draft,
                export_exchange_request or a received wire.
            include_drafts: Whether to include unsent draft rows; defaults to true.
            include_retired: Whether to include non-current exported versions as well as the
                current one; defaults to false.

        Returns:
            A dict with an items list. Draft rows carry record_type DRAFT and all draft fields;
            exported rows carry record_type VERSION, every wire field and is_current.
        """
        try:
            if exchange_id is not None:
                _req_str(exchange_id, "exchange_id")
            drafts_flag = True if include_drafts is None else _req_bool(include_drafts, "include_drafts")
            retired_flag = False if include_retired is None else _req_bool(include_retired, "include_retired")
            identifiers = set(self.config.exchange_drafts) | set(self.config.exchange_versions)
            if exchange_id is not None:
                identifiers = {identifier for identifier in identifiers if identifier == exchange_id}
            items: List[dict] = []
            for identifier in sorted(identifiers):
                draft = self.config.exchange_drafts.get(identifier)
                if drafts_flag and draft is not None:
                    items.append({"record_type": "DRAFT", **self._draft_out(draft)})
                chain = self.config.exchange_versions.get(identifier, [])
                if not chain:
                    continue
                current_version = chain[-1].version
                for record in chain:
                    if not retired_flag and record.version != current_version:
                        continue
                    items.append(
                        {
                            "record_type": "VERSION",
                            **self._version_out(record),
                            "is_current": record.version == current_version,
                        }
                    )
            return {"items": items}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def import_delivery_confirmation(
        self,
        confirmation_id: str,
        version: int,
        supersedes_version: Optional[int],
        movement_id: str,
        movement_version: int,
        exchange_id: str,
        exchange_version: int,
        leg: Literal["SOILED_TO_PLANT", "CLEAN_TO_SITE"],
        service_date: str,
        pickup_site_id: str,
        pickup_site_name: str,
        delivery_site_id: str,
        delivery_site_name: str,
        cart_count: int,
        pickup_event_time: str,
        pickup_weight_lb: float,
        delivery_event_time: str,
        delivery_weight_lb: float,
        signed_by: str,
        condition: Literal["OK", "DAMAGED", "SHORT", "OVER", "EXCEPTION"],
        status: Literal["DELIVERED", "EXCEPTION"],
        recorded_at: str,
    ) -> dict:
        """Receive a TwinPortsLinenCourier delivery confirmation verbatim for SITE-LAKE-04.

        Args:
            confirmation_id: Courier business id from the received wire; the version chain is
                per confirmation_id.
            version: Courier version integer; 1 for a first version, otherwise one more than the
                version already held.
            supersedes_version: Prior version integer from the wire; must be null on a first version.
            movement_id: Peer-generated transport movement id; it need not exist locally.
            movement_version: Peer transport version integer from the wire.
            exchange_id: Hotel exchange id cited by the courier; must be a request this hotel exported.
            exchange_version: Exchange version cited by the courier; must be a version this hotel exported.
            leg: CLEAN_TO_SITE or SOILED_TO_PLANT; only CLEAN_TO_SITE is accepted here.
            service_date: Courier service date YYYY-MM-DD in America/Chicago, preserved verbatim.
            pickup_site_id: Courier pickup site id; must be PLANT-NSL-01 for the clean leg.
            pickup_site_name: Courier printed pickup site name, preserved verbatim.
            delivery_site_id: Courier delivery site id; must be SITE-LAKE-04.
            delivery_site_name: Courier printed delivery site name, preserved verbatim.
            cart_count: Integer cart count in the confirmation.
            pickup_event_time: ISO 8601 UTC custody pickup instant, not after delivery_event_time.
            pickup_weight_lb: Decimal-pound custody pickup weight.
            delivery_event_time: ISO 8601 UTC custody delivery instant, not after recorded_at.
            delivery_weight_lb: Decimal-pound custody delivery weight.
            signed_by: Printed name of the representative who released or received custody.
            condition: OK, DAMAGED, SHORT, OVER or EXCEPTION as reported by the courier.
            status: DELIVERED or EXCEPTION; either is stored as the courier's outcome.
            recorded_at: ISO 8601 UTC courier recording instant, between delivery_event_time and
                the current time.

        Returns:
            A dict with confirmation_id, version, stored true and is_current true; read it back
            with list_delivery_confirmations and accept it with record_clean_linen_receipt.
        """
        try:
            cited_id = _req_str(confirmation_id, "confirmation_id")
            cited_version = _req_int(version, "version", minimum=1)
            if supersedes_version is None:
                supersedes = None
            else:
                supersedes = _req_int(supersedes_version, "supersedes_version", minimum=1)
            movement = _req_str(movement_id, "movement_id")
            movement_ver = _req_int(movement_version, "movement_version", minimum=1)
            exchange_ref = _req_str(exchange_id, "exchange_id")
            exchange_ref_version = _req_int(exchange_version, "exchange_version", minimum=1)
            leg_value = _req_choice(leg, ("SOILED_TO_PLANT", "CLEAN_TO_SITE"), "leg")
            if leg_value != "CLEAN_TO_SITE":
                raise _Refusal(
                    "WRONG_LEG",
                    "leg %r is addressed to the laundry plant; this member accepts only CLEAN_TO_SITE confirmations delivered to %s"
                    % (leg_value, self.config.site_reference.site_id),
                    "leg",
                )
            _parse_date(service_date, "service_date")
            pickup_site = _req_str(pickup_site_id, "pickup_site_id")
            if pickup_site != PLANT_SITE_ID:
                raise _Refusal(
                    "WRONG_PICKUP_SITE",
                    "pickup_site_id %r is not %s; a clean-leg confirmation is collected at the plant"
                    % (pickup_site, PLANT_SITE_ID),
                    "pickup_site_id",
                )
            pickup_site_label = _req_str(pickup_site_name, "pickup_site_name")
            delivery_site = _req_str(delivery_site_id, "delivery_site_id")
            if delivery_site != self.config.site_reference.site_id:
                raise _Refusal(
                    "WRONG_DELIVERY_SITE",
                    "delivery_site_id %r is not %s; this member holds only its own deliveries"
                    % (delivery_site, self.config.site_reference.site_id),
                    "delivery_site_id",
                )
            delivery_site_label = _req_str(delivery_site_name, "delivery_site_name")
            carts = _req_int(cart_count, "cart_count", minimum=0)
            pickup_event = _parse_instant(pickup_event_time, "pickup_event_time")
            delivery_event = _parse_instant(delivery_event_time, "delivery_event_time")
            recorded = _parse_instant(recorded_at, "recorded_at")
            if pickup_event > delivery_event:
                raise _Refusal(
                    "EVENT_ORDER",
                    "pickup_event_time %s is after delivery_event_time %s"
                    % (pickup_event_time, delivery_event_time),
                    "delivery_event_time",
                )
            if delivery_event > recorded:
                raise _Refusal(
                    "EVENT_ORDER",
                    "delivery_event_time %s is after recorded_at %s"
                    % (delivery_event_time, recorded_at),
                    "recorded_at",
                )
            if recorded > self._now():
                raise _Refusal(
                    "RECORDED_IN_FUTURE",
                    "recorded_at %s is after the current time %s" % (recorded_at, self._now_text()),
                    "recorded_at",
                )
            pickup_weight = _req_number(pickup_weight_lb, "pickup_weight_lb", minimum=0.0)
            delivery_weight = _req_number(delivery_weight_lb, "delivery_weight_lb", minimum=0.0)
            signer = _req_str(signed_by, "signed_by")
            reported_condition = _req_choice(condition, CONDITIONS, "condition")
            reported_status = _req_choice(status, ("DELIVERED", "EXCEPTION"), "status")
            if not any(
                record.version == exchange_ref_version
                for record in self._exchange_chain(exchange_ref)
            ):
                raise _Refusal(
                    "UNKNOWN_EXCHANGE_VERSION",
                    "exchange %r version %d is not an exported exchange request; export it before importing the courier confirmation"
                    % (exchange_ref, exchange_ref_version),
                    "exchange_version",
                )
            chain = list(self._confirmation_chain(cited_id))
            if any(record.version == cited_version for record in chain):
                raise _Refusal(
                    "DUPLICATE_CONFIRMATION",
                    "confirmation_id %r version %d is already held" % (cited_id, cited_version),
                    "version",
                )
            if chain:
                current = chain[-1]
                if cited_version != current.version + 1:
                    raise _Refusal(
                        "OUT_OF_ORDER_VERSION",
                        "confirmation %r version %d cannot follow version %d; the next acceptable version is %d"
                        % (cited_id, cited_version, current.version, current.version + 1),
                        "version",
                    )
                if supersedes != current.version:
                    raise _Refusal(
                        "INVALID_SUPERSEDES",
                        "confirmation %r version %d must carry supersedes_version %d, not %r"
                        % (cited_id, cited_version, current.version, supersedes_version),
                        "supersedes_version",
                    )
            else:
                if cited_version != 1:
                    raise _Refusal(
                        "OUT_OF_ORDER_VERSION",
                        "confirmation %r has no held version; the first imported version must be 1, not %d"
                        % (cited_id, cited_version),
                        "version",
                    )
                if supersedes is not None:
                    raise _Refusal(
                        "INVALID_SUPERSEDES",
                        "confirmation %r version 1 must carry supersedes_version null, not %r"
                        % (cited_id, supersedes_version),
                        "supersedes_version",
                    )
            record = DeliveryConfirmationVersion(
                confirmation_id=cited_id,
                version=cited_version,
                supersedes_version=supersedes,
                movement_id=movement,
                movement_version=movement_ver,
                exchange_id=exchange_ref,
                exchange_version=exchange_ref_version,
                leg="CLEAN_TO_SITE",
                service_date=service_date,
                pickup_site_id=pickup_site,
                pickup_site_name=pickup_site_label,
                delivery_site_id=delivery_site,
                delivery_site_name=delivery_site_label,
                cart_count=carts,
                pickup_event_time=pickup_event_time,
                pickup_weight_lb=pickup_weight,
                delivery_event_time=delivery_event_time,
                delivery_weight_lb=delivery_weight,
                signed_by=signer,
                condition=reported_condition,
                status=reported_status,
                recorded_at=recorded_at,
            )
            self.config.delivery_confirmations[cited_id] = chain + [record]
            return {
                "confirmation_id": cited_id,
                "version": cited_version,
                "stored": True,
                "is_current": True,
            }
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    @tool
    def list_delivery_confirmations(
        self,
        confirmation_id: Optional[str] = None,
        movement_id: Optional[str] = None,
        exchange_id: Optional[str] = None,
        include_retired: bool = False,
    ) -> dict:
        """List imported courier confirmations by confirmation, movement or exchange id.

        Args:
            confirmation_id: Optional courier confirmation id filter.
            movement_id: Optional peer movement id filter from an imported confirmation.
            exchange_id: Optional hotel exchange id filter from an imported confirmation.
            include_retired: Whether to include superseded confirmation versions; defaults to false.

        Returns:
            A dict with an items list in which every row preserves all wire fields plus
            is_current, so a caller can cite confirmation_id and version when recording a receipt.
        """
        try:
            if confirmation_id is not None:
                _req_str(confirmation_id, "confirmation_id")
            if movement_id is not None:
                _req_str(movement_id, "movement_id")
            if exchange_id is not None:
                _req_str(exchange_id, "exchange_id")
            retired_flag = False if include_retired is None else _req_bool(include_retired, "include_retired")
            items: List[dict] = []
            for identifier in sorted(self.config.delivery_confirmations):
                chain = self.config.delivery_confirmations[identifier]
                current_version = chain[-1].version
                for record in chain:
                    if confirmation_id is not None and record.confirmation_id != confirmation_id:
                        continue
                    if movement_id is not None and record.movement_id != movement_id:
                        continue
                    if exchange_id is not None and record.exchange_id != exchange_id:
                        continue
                    if not retired_flag and record.version != current_version:
                        continue
                    items.append(
                        {
                            **self._confirmation_out(record),
                            "is_current": record.version == current_version,
                        }
                    )
            return {"items": items}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def record_clean_linen_receipt(
        self,
        confirmation_id: str,
        confirmation_version: int,
        exchange_id: str,
        exchange_version: int,
        received_at: str,
        signed_by: str,
        observed_cart_count: int,
        observed_weight_lb: float,
        condition: Literal["OK", "DAMAGED", "SHORT", "OVER", "EXCEPTION"],
        disposition: Literal["ACCEPTED", "DISPUTED"],
    ) -> dict:
        """Record the hotel's acceptance or dispute of a current clean-linen delivery.

        Args:
            confirmation_id: Current courier confirmation id from list_delivery_confirmations.
            confirmation_version: Current courier confirmation version for that id.
            exchange_id: Hotel exchange id cited by the confirmation.
            exchange_version: Exported exchange version cited by the confirmation.
            received_at: Actual ISO 8601 UTC hotel receipt instant; at or after the confirmation
                delivery event and not after the current time.
            signed_by: Printed name of the hotel receiving representative.
            observed_cart_count: Non-negative integer cart count observed by the hotel.
            observed_weight_lb: Non-negative decimal-pound clean weight observed by the hotel.
            condition: OK, DAMAGED, SHORT, OVER or EXCEPTION as observed by the hotel.
            disposition: ACCEPTED only when condition is OK and the observed cart count matches
                the confirmation; DISPUTED requires at least one observed difference.

        Returns:
            The stored receipt with receipt_id, version, cited confirmation and exchange,
            received_at, evidence fields, cart_variance, weight_variance_lb, is_current and
            is_stale; amend it with amend_clean_linen_receipt or void it with
            void_clean_linen_receipt.
        """
        try:
            values = self._validate_receipt_evidence(
                confirmation_id,
                confirmation_version,
                exchange_id,
                exchange_version,
                received_at,
                signed_by,
                observed_cart_count,
                observed_weight_lb,
                condition,
                disposition,
                None,
            )
            receipt_id = self._allocate_receipt_id()
            record = CleanLinenReceiptVersion(
                receipt_id=receipt_id,
                version=1,
                supersedes_version=None,
                **values,
            )
            self.config.clean_linen_receipts[receipt_id] = [record]
            return self._receipt_row(record, True)
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    @tool
    def amend_clean_linen_receipt(
        self,
        receipt_id: str,
        confirmation_id: str,
        confirmation_version: int,
        exchange_id: str,
        exchange_version: int,
        received_at: str,
        signed_by: str,
        observed_cart_count: int,
        observed_weight_lb: float,
        condition: Literal["OK", "DAMAGED", "SHORT", "OVER", "EXCEPTION"],
        disposition: Literal["ACCEPTED", "DISPUTED"],
    ) -> dict:
        """Correct a hotel clean-linen receipt with a new local version, keeping prior versions.

        Args:
            receipt_id: Receipt id from record_clean_linen_receipt or list_clean_linen_receipts.
            confirmation_id: Current courier confirmation id to cite after the correction.
            confirmation_version: Current courier confirmation version to cite after the correction.
            exchange_id: Hotel exchange id cited by the corrected confirmation.
            exchange_version: Exported exchange version cited by the corrected confirmation.
            received_at: Corrected ISO 8601 UTC hotel receipt instant, at or after the
                confirmation delivery event and not after the current time.
            signed_by: Corrected printed name of the hotel receiving representative.
            observed_cart_count: Corrected non-negative integer cart count.
            observed_weight_lb: Corrected non-negative decimal-pound clean weight.
            condition: Corrected observation: OK, DAMAGED, SHORT, OVER or EXCEPTION.
            disposition: ACCEPTED only when condition is OK and the cart count matches the
                confirmation; DISPUTED requires at least one observed difference.

        Returns:
            The new current receipt version with version, supersedes_version, the corrected
            evidence, cart_variance, weight_variance_lb, is_current and is_stale; earlier
            versions stay readable through list_clean_linen_receipts.
        """
        try:
            target = _req_str(receipt_id, "receipt_id")
            chain = self.config.clean_linen_receipts.get(target)
            if not chain:
                raise _Refusal(
                    "UNKNOWN_RECEIPT",
                    "no receipt exists with receipt_id %r" % (target,),
                    "receipt_id",
                )
            current = chain[-1]
            if current.disposition == "VOIDED":
                raise _Refusal(
                    "RECEIPT_VOIDED",
                    "receipt %r version %d is VOIDED and terminal; record a new receipt for the confirmation if acceptance is still needed"
                    % (target, current.version),
                    "receipt_id",
                )
            values = self._validate_receipt_evidence(
                confirmation_id,
                confirmation_version,
                exchange_id,
                exchange_version,
                received_at,
                signed_by,
                observed_cart_count,
                observed_weight_lb,
                condition,
                disposition,
                target,
            )
            record = CleanLinenReceiptVersion(
                receipt_id=target,
                version=current.version + 1,
                supersedes_version=current.version,
                **values,
            )
            self.config.clean_linen_receipts[target] = list(chain) + [record]
            return self._receipt_row(record, True)
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    @tool
    def void_clean_linen_receipt(self, receipt_id: str) -> dict:
        """Void a hotel clean-linen receipt with a terminal version, keeping prior evidence.

        Args:
            receipt_id: Receipt id from record_clean_linen_receipt or list_clean_linen_receipts.

        Returns:
            A dict with receipt_id, version, supersedes_version, disposition VOIDED and
            is_current true. A new receipt_id may then be recorded for the same confirmation
            version, and every earlier version stays readable.
        """
        try:
            target = _req_str(receipt_id, "receipt_id")
            chain = self.config.clean_linen_receipts.get(target)
            if not chain:
                raise _Refusal(
                    "UNKNOWN_RECEIPT",
                    "no receipt exists with receipt_id %r" % (target,),
                    "receipt_id",
                )
            current = chain[-1]
            if current.disposition == "VOIDED":
                raise _Refusal(
                    "RECEIPT_VOIDED",
                    "receipt %r version %d is already VOIDED and terminal"
                    % (target, current.version),
                    "receipt_id",
                )
            record = CleanLinenReceiptVersion(
                receipt_id=target,
                version=current.version + 1,
                supersedes_version=current.version,
                confirmation_id=current.confirmation_id,
                confirmation_version=current.confirmation_version,
                exchange_id=current.exchange_id,
                exchange_version=current.exchange_version,
                received_at=current.received_at,
                signed_by=current.signed_by,
                observed_cart_count=current.observed_cart_count,
                observed_weight_lb=current.observed_weight_lb,
                condition=current.condition,
                disposition="VOIDED",
            )
            self.config.clean_linen_receipts[target] = list(chain) + [record]
            return {
                "receipt_id": target,
                "version": record.version,
                "supersedes_version": record.supersedes_version,
                "disposition": record.disposition,
                "is_current": True,
            }
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    @tool
    def list_clean_linen_receipts(
        self,
        receipt_id: Optional[str] = None,
        confirmation_id: Optional[str] = None,
        exchange_id: Optional[str] = None,
        include_retired: bool = False,
    ) -> dict:
        """List hotel clean-linen receipt versions by receipt, confirmation or exchange id.

        Args:
            receipt_id: Optional hotel receipt id filter.
            confirmation_id: Optional courier confirmation id filter.
            exchange_id: Optional hotel exchange id filter.
            include_retired: Whether to include superseded receipt versions; defaults to false.

        Returns:
            A dict with an items list in which each row keeps all receipt fields and adds
            cart_variance, weight_variance_lb, is_current and is_stale, where is_stale marks a
            citation of a superseded confirmation or exchange version.
        """
        try:
            if receipt_id is not None:
                _req_str(receipt_id, "receipt_id")
            if confirmation_id is not None:
                _req_str(confirmation_id, "confirmation_id")
            if exchange_id is not None:
                _req_str(exchange_id, "exchange_id")
            retired_flag = False if include_retired is None else _req_bool(include_retired, "include_retired")
            items: List[dict] = []
            for identifier in sorted(self.config.clean_linen_receipts):
                chain = self.config.clean_linen_receipts[identifier]
                current_version = chain[-1].version
                for record in chain:
                    if receipt_id is not None and record.receipt_id != receipt_id:
                        continue
                    if confirmation_id is not None and record.confirmation_id != confirmation_id:
                        continue
                    if exchange_id is not None and record.exchange_id != exchange_id:
                        continue
                    if not retired_flag and record.version != current_version:
                        continue
                    items.append(
                        self._receipt_row(record, record.version == current_version)
                    )
            return {"items": items}
        except _Refusal as exc:
            return exc.payload()


TOOL_CLASS = LakesideHotel

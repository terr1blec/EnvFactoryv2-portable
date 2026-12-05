"""CascadeSeedTrade — wholesale seed dealer console for the SkagitSeed 2026 program."""

import math
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Annotated, Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool


PROGRAM_ID = "SKAGIT-SEED-2026"
DEFAULT_CURRENT_TIME = "2026-07-01T15:00:00+00:00"
DEALER_NAME = "Cascade Seed Trade"

STATE_RE = re.compile(r"^[A-Z]{2}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

AVAILABILITY_STATUSES = ("AVAILABLE", "HOLD", "EXHAUSTED", "WITHDRAWN")
ORDER_STATUSES = ("SUBMITTED", "CONFIRMED", "CANCELLED")
SHIPMENT_STATUSES = ("SHIPPED", "CORRECTED", "VOID")
RECEIPT_STATUSES = ("RECEIVED", "DISCREPANCY", "VOID")


class _Refuse(Exception):
    """Internal refusal carrying a native error envelope payload."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _err(code: str, message: str, field: Optional[str] = None) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


def _need_str(value: Any, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _need_int(value: Any, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if isinstance(value, float):
        if not math.isfinite(value) or value != int(value):
            raise _Refuse("INVALID_ARGUMENT", f"{field} must be an integer.", field)
        value = int(value)
    if minimum is not None and value < minimum:
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be >= {minimum}.", field)
    return value


def _need_number(value: Any, field: str, minimum: Optional[float] = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be a number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be a finite number.", field)
    if minimum is not None and number < minimum:
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be >= {minimum}.", field)
    return number


def _need_instant(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or value.strip() == "":
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be a timezone-aware ISO 8601 instant.", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be a timezone-aware ISO 8601 instant.", field)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refuse("INVALID_ARGUMENT", f"{field} must include a timezone offset.", field)
    return parsed.astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _need_date(value: Any, field: str) -> date:
    if not isinstance(value, str) or not DATE_RE.match(value):
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be a calendar date formatted YYYY-MM-DD.", field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be a valid calendar date formatted YYYY-MM-DD.", field)


def _page_args(page: int, page_size: int) -> Tuple[int, int]:
    page_no = _need_int(page, "page", 1)
    size = _need_int(page_size, "page_size", 1)
    if size > 200:
        raise _Refuse("INVALID_ARGUMENT", "page_size must be <= 200.", "page_size")
    return page_no, size


def _paginate(items: List[Any], page: int, page_size: int) -> Tuple[List[Any], int]:
    total = len(items)
    start = (page - 1) * page_size
    return items[start:start + page_size], total


class DealerProfile(BaseModel):
    """Fixed dealer identity, supplier and packaging defaults."""

    dealer_name: str = Field(default=DEALER_NAME, description="Dealer trade name.")
    city: str = Field(default="Mount Vernon", description="Dealer city.")
    state: str = Field(default="WA", description="Dealer state.")
    program_id: str = Field(default=PROGRAM_ID, description="Shared program identifier.")
    time_zone: str = Field(default="America/Los_Angeles", description="Calendar time zone.")
    currency: str = Field(default="USD", description="Currency code.")
    package_size_lb: float = Field(default=50.0, description="Standard package weight in pounds.")
    supplier_name: str = Field(default="ValleySeedConditioning", description="Conditioning supplier.")
    supplier_city: str = Field(default="Mount Vernon", description="Supplier city.")
    supplier_state: str = Field(default="WA", description="Supplier state.")


class ReferenceRow(BaseModel):
    """Static lookup row for crop codes, varieties, certification classes and shared fields."""

    catalog: Literal["CROP", "VARIETY", "CERTIFICATION_CLASS", "FIELD"] = Field(
        description="Lookup type.")
    code: str = Field(description="Exact code or identifier.")
    label: str = Field(description="Human-readable label.")
    tag_color: Optional[str] = Field(default=None, description="Class-denominated tag colour, when defined.")
    field_name: Optional[str] = Field(default=None, description="Shared field name for FIELD rows.")
    acreage: Optional[float] = Field(default=None, description="Field acreage in acres for FIELD rows.")
    grower: Optional[str] = Field(default=None, description="Field grower for FIELD rows.")


class SeedAvailability(BaseModel):
    """Imported conditioning-plant stock statement; peer-owned and append-only."""

    availability_id: str = Field(description="Peer availability business identifier.")
    availability_version: int = Field(ge=1, description="Version number; higher is newer.")
    program_id: str = Field(description="Shared program identifier.")
    lot_id: str = Field(description="Seed lot identifier.")
    crop_code: Literal["SPINACH", "BEET", "CABBAGE"] = Field(description="Shared crop code.")
    variety: Literal["Olympia"] = Field(description="Shared variety.")
    quantity_lb: float = Field(ge=0.0, description="Available quantity in pounds.")
    package_size_lb: float = Field(gt=0.0, description="Package weight in pounds.")
    package_count: int = Field(ge=0, description="Packages stated by the plant.")
    certification_decision_id: str = Field(description="Certification decision cited by the plant.")
    certification_decision_version: int = Field(ge=1, description="Version of the cited decision.")
    certification_class: Literal["CERTIFIED", "BREEDER", "FOUNDATION", "REGISTERED"] = Field(
        description="Certification class cited by the plant.")
    tag_prefix: str = Field(description="Tag prefix of the certified range.")
    tag_start_number: int = Field(ge=0, description="Inclusive first tag number.")
    tag_end_number: int = Field(ge=0, description="Inclusive last tag number.")
    tag_count: int = Field(ge=0, description="Tag count stated by the plant.")
    status: Literal["AVAILABLE", "HOLD", "EXHAUSTED", "WITHDRAWN"] = Field(
        description="Stock statement status.")
    as_of: str = Field(description="Instant the stock statement was made.")
    supersedes_availability_version: Optional[int] = Field(
        description="Exact predecessor version; null only on the first version.")


class SeedOrderDraft(BaseModel):
    """Unsent, editable order proposal; invisible to the plant and reserving nothing."""

    draft_id: str = Field(description="Local draft identifier.")
    draft_kind: Literal["NEW", "REVISION"] = Field(description="NEW order chain or REVISION of an exported order.")
    order_id: str = Field(description="Order identifier to create, or existing chain to revise.")
    supersedes_order_version: Optional[int] = Field(
        description="For REVISION drafts the exact current order version; null for NEW.")
    availability_id: str = Field(description="Cited availability identifier.")
    availability_version: int = Field(ge=1, description="Cited availability version.")
    lot_id: str = Field(description="Derived lot identifier.")
    crop_code: Literal["SPINACH", "BEET", "CABBAGE"] = Field(description="Derived crop code.")
    variety: Literal["Olympia"] = Field(description="Derived variety.")
    quantity_lb: float = Field(gt=0.0, description="Requested quantity in pounds.")
    package_size_lb: float = Field(gt=0.0, description="Package weight in pounds.")
    package_count: int = Field(ge=1, description="Requested whole package count.")
    requested_ship_date: str = Field(description="Requested ship date, YYYY-MM-DD in America/Los_Angeles.")
    ship_to_name: str = Field(description="Ship-to party name.")
    ship_to_city: str = Field(description="Ship-to city.")
    ship_to_state: str = Field(description="Two-letter uppercase ship-to state code.")


class SeedOrder(BaseModel):
    """Dealer-owned exported order version; reserves no stock and transfers no custody."""

    order_id: str = Field(description="Business order identifier.")
    order_version: int = Field(ge=1, description="Version number; higher is newer.")
    program_id: str = Field(description="Shared program identifier.")
    lot_id: str = Field(description="Seed lot identifier.")
    availability_id: str = Field(description="Cited availability identifier.")
    availability_version: int = Field(ge=1, description="Exact cited availability version.")
    quantity_lb: float = Field(gt=0.0, description="Ordered quantity in pounds.")
    package_size_lb: float = Field(gt=0.0, description="Package weight in pounds.")
    package_count: int = Field(ge=1, description="Ordered package count.")
    requested_ship_date: str = Field(description="Requested ship date, YYYY-MM-DD.")
    ship_to_name: str = Field(description="Ship-to party name.")
    ship_to_city: str = Field(description="Ship-to city.")
    ship_to_state: str = Field(description="Two-letter uppercase ship-to state code.")
    status: Literal["SUBMITTED", "CONFIRMED", "CANCELLED"] = Field(description="Order version status.")
    submitted_at: str = Field(description="Instant this version was exported.")
    supersedes_order_version: Optional[int] = Field(
        description="Exact predecessor version; null only on version 1.")


class ShipmentConfirmation(BaseModel):
    """Imported custody-transferring carrier-acceptance evidence; peer-owned and append-only."""

    shipment_id: str = Field(description="Peer shipment business identifier.")
    shipment_version: int = Field(ge=1, description="Version number; higher is newer.")
    order_id: str = Field(description="Local order chain referenced by the shipment.")
    order_version: int = Field(ge=1, description="Exact local order version referenced.")
    program_id: str = Field(description="Shared program identifier.")
    lot_id: str = Field(description="Shipped lot identifier.")
    crop_code: Literal["SPINACH", "BEET", "CABBAGE"] = Field(description="Shipped crop code.")
    variety: Literal["Olympia"] = Field(description="Shipped variety.")
    certification_decision_id: str = Field(description="Certification decision cited for the shipment.")
    certification_decision_version: int = Field(ge=1, description="Version of the cited decision.")
    quantity_lb: float = Field(ge=0.0, description="Shipped quantity in pounds.")
    package_size_lb: float = Field(gt=0.0, description="Package weight in pounds.")
    package_count: int = Field(ge=0, description="Shipped package count.")
    carrier: str = Field(description="Carrier that accepted custody.")
    tracking_number: str = Field(description="Carrier tracking number.")
    tag_prefix: str = Field(description="Affixed tag prefix.")
    tag_start_number: int = Field(ge=0, description="Inclusive first affixed tag number.")
    tag_end_number: int = Field(ge=0, description="Inclusive last affixed tag number.")
    tag_count: int = Field(ge=0, description="Affixed tag count stated by the plant.")
    shipped_at: str = Field(description="Instant of carrier acceptance.")
    status: Literal["SHIPPED", "CORRECTED", "VOID"] = Field(description="Shipment version status.")
    supersedes_shipment_version: Optional[int] = Field(
        description="Exact predecessor version; null only on the first version.")


class SeedReceipt(BaseModel):
    """Dealer dock receipt and tag verification against one exact shipment version."""

    receipt_id: str = Field(description="Local receipt identifier.")
    receipt_version: int = Field(ge=1, description="Receipt version; higher is newer.")
    supersedes_receipt_version: Optional[int] = Field(
        description="Exact predecessor receipt version; null only on version 1.")
    shipment_id: str = Field(description="Verified shipment identifier.")
    shipment_version: int = Field(ge=1, description="Exact verified shipment version.")
    order_id: str = Field(description="Order identifier referenced by the shipment.")
    order_version: int = Field(ge=1, description="Order version referenced by the shipment.")
    received_at: str = Field(description="Instant of physical receipt.")
    packages_received: int = Field(ge=0, description="Whole packages physically received.")
    tag_prefix: str = Field(description="Observed tag prefix.")
    tag_start_number: int = Field(ge=0, description="Observed first tag number, 0 when no tags.")
    tag_end_number: int = Field(ge=0, description="Observed last tag number, 0 when no tags.")
    tag_count_received: int = Field(ge=0, description="Observed tag count.")
    carrier: str = Field(description="Carrier copied from the verified shipment version.")
    tracking_number: str = Field(description="Tracking number copied from the verified shipment version.")
    condition_code: Literal["INTACT", "DAMAGED"] = Field(description="Observed package condition.")
    condition_note: Optional[str] = Field(default=None, description="Condition note; required when DAMAGED.")
    discrepancy_code: Optional[Literal["PACKAGE_COUNT", "TAG_PREFIX", "TAG_RANGE", "TAG_COUNT",
                                       "PACKAGE_TAG_MISMATCH", "AVAILABILITY_TAG_RANGE", "CONDITION",
                                       "MULTIPLE"]] = Field(
        default=None, description="Derived discrepancy code; null when clean.")
    discrepancy_note: Optional[str] = Field(default=None, description="Derived discrepancy explanation.")
    status: Literal["RECEIVED", "DISCREPANCY", "VOID"] = Field(description="Receipt version status.")
    void_reason: Optional[str] = Field(default=None, description="Reason for a VOID receipt.")


def _default_reference_rows() -> Dict[str, ReferenceRow]:
    rows = [
        ReferenceRow(catalog="CROP", code="SPINACH", label="Spinach"),
        ReferenceRow(catalog="CROP", code="BEET", label="Beet"),
        ReferenceRow(catalog="CROP", code="CABBAGE", label="Cabbage"),
        ReferenceRow(catalog="VARIETY", code="Olympia", label="Olympia spinach"),
        ReferenceRow(catalog="CERTIFICATION_CLASS", code="CERTIFIED", label="Certified seed",
                     tag_color="blue"),
        ReferenceRow(catalog="CERTIFICATION_CLASS", code="BREEDER", label="Breeder seed"),
        ReferenceRow(catalog="CERTIFICATION_CLASS", code="FOUNDATION", label="Foundation seed",
                     tag_color="white"),
        ReferenceRow(catalog="CERTIFICATION_CLASS", code="REGISTERED", label="Registered seed",
                     tag_color="purple"),
        ReferenceRow(catalog="FIELD", code="FLD-SK-0142", label="Riverbend Spinach Block 7",
                     field_name="Riverbend Spinach Block 7", acreage=12.5,
                     grower="Skagit Growers Cooperative"),
    ]
    return {f"{row.catalog}:{row.code}": row for row in rows}


class CascadeSeedTradeState(BaseModel):
    """Complete console state for the Cascade Seed Trade dealer."""

    current_time: str = Field(default=DEFAULT_CURRENT_TIME,
                              description="Current instant of the simulated world.")
    profile: DealerProfile = Field(default_factory=DealerProfile, description="Fixed dealer profile.")
    reference_rows: Dict[str, ReferenceRow] = Field(default_factory=_default_reference_rows,
                                                    description="Static lookup rows.")
    seed_availabilities: Dict[str, SeedAvailability] = Field(
        default_factory=dict, description="Imported availability versions keyed by id@version.")
    seed_order_drafts: Dict[str, SeedOrderDraft] = Field(
        default_factory=dict, description="Unsent order drafts keyed by draft_id.")
    seed_orders: Dict[str, SeedOrder] = Field(
        default_factory=dict, description="Exported order versions keyed by id@version.")
    shipment_confirmations: Dict[str, ShipmentConfirmation] = Field(
        default_factory=dict, description="Imported shipment versions keyed by id@version.")
    seed_receipts: Dict[str, SeedReceipt] = Field(
        default_factory=dict, description="Receipt versions keyed by id@version.")
    draft_seq: int = Field(default=0, description="Last issued draft number.")
    receipt_seq: int = Field(default=0, description="Last issued receipt number.")


AUTHORING_POLICY = {
    "seed": [
        "/profile",
        "/reference_rows",
        "/seed_availabilities",
        "/seed_order_drafts",
        "/seed_orders",
        "/shipment_confirmations",
        "/seed_receipts",
    ],
    "advance": [],
    "protected": [
        "/profile/dealer_name",
        "/profile/program_id",
        "/profile/time_zone",
        "/profile/currency",
    ],
    "collections": {
        "/seed_order_drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DRF-2026-",
            "counter_offset": 0,
        },
    },
}


def _group_rows(rows: Dict[str, dict], id_field: str, version_field: str) -> Dict[str, List[dict]]:
    groups: Dict[str, List[dict]] = {}
    for row in rows.values():
        groups.setdefault(row[id_field], []).append(row)
    for chain in groups.values():
        chain.sort(key=lambda row: row[version_field])
    return groups


def _line(chain: List[dict], version_field: str) -> dict:
    return chain[-1]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the version chains and record links that Seed authoring could break."""

    for name in ("seed_availabilities", "seed_orders", "shipment_confirmations", "seed_receipts"):
        old = before.get(name) or {}
        new = after.get(name) or {}
        for key in sorted(old):
            if key not in new:
                raise ValueError(
                    f"{name}[{key}] was removed; versioned history is append-only and every "
                    f"superseded version must remain readable.")
            if new[key] != old[key]:
                raise ValueError(
                    f"{name}[{key}] was rewritten; an existing version is immutable. Add a new "
                    f"version that names the current one instead.")

    avails = after.get("seed_availabilities") or {}
    orders = after.get("seed_orders") or {}
    shipments = after.get("shipment_confirmations") or {}
    receipts = after.get("seed_receipts") or {}
    drafts = after.get("seed_order_drafts") or {}

    avail_index = {(row.get("availability_id"), row.get("availability_version")) for row in avails.values()}
    order_index = {(row.get("order_id"), row.get("order_version")) for row in orders.values()}
    ship_index = {(row.get("shipment_id"), row.get("shipment_version")) for row in shipments.values()}
    ship_by_key = {(row.get("shipment_id"), row.get("shipment_version")): row
                   for row in shipments.values()}

    for aid, chain in _group_rows(avails, "availability_id", "availability_version").items():
        first = chain[0]
        if first.get("supersedes_availability_version") is not None:
            raise ValueError(
                f"availability {aid} v{first.get('availability_version')} is the first held version, "
                f"so supersedes_availability_version must be null.")
        for prev, cur in zip(chain, chain[1:]):
            if cur.get("supersedes_availability_version") != prev.get("availability_version"):
                raise ValueError(
                    f"availability {aid} v{cur.get('availability_version')} must name predecessor "
                    f"v{prev.get('availability_version')} in supersedes_availability_version, got "
                    f"{cur.get('supersedes_availability_version')}.")
            for field in ("program_id", "lot_id", "crop_code", "variety"):
                if cur.get(field) != first.get(field):
                    raise ValueError(
                        f"availability {aid} v{cur.get('availability_version')} changes {field} to "
                        f"{cur.get(field)!r}; the chain identity is {first.get(field)!r}. Use a new "
                        f"availability_id instead.")
        for row in chain:
            if row.get("tag_end_number") is not None and row.get("tag_start_number") is not None:
                if row["tag_end_number"] < row["tag_start_number"]:
                    raise ValueError(
                        f"availability {aid} v{row.get('availability_version')} has tag_end_number "
                        f"{row['tag_end_number']} below tag_start_number {row['tag_start_number']}.")

    for oid, chain in _group_rows(orders, "order_id", "order_version").items():
        first = chain[0]
        if first.get("supersedes_order_version") is not None:
            raise ValueError(
                f"order {oid} v{first.get('order_version')} is the first held version, so "
                f"supersedes_order_version must be null.")
        for prev, cur in zip(chain, chain[1:]):
            if prev.get("status") == "CANCELLED":
                raise ValueError(
                    f"order {oid} v{prev.get('order_version')} is CANCELLED and ends the chain; "
                    f"v{cur.get('order_version')} cannot follow it. Use a new order_id.")
            if cur.get("supersedes_order_version") != prev.get("order_version"):
                raise ValueError(
                    f"order {oid} v{cur.get('order_version')} must name predecessor "
                    f"v{prev.get('order_version')} in supersedes_order_version, got "
                    f"{cur.get('supersedes_order_version')}.")
        for row in chain:
            expected = Decimal(str(row.get("package_size_lb"))) * Decimal(str(row.get("package_count")))
            actual = Decimal(str(row.get("quantity_lb")))
            if expected != actual:
                raise ValueError(
                    f"order {oid} v{row.get('order_version')} has quantity_lb {row.get('quantity_lb')} "
                    f"but package_count {row.get('package_count')} x package_size_lb "
                    f"{row.get('package_size_lb')} is {expected}.")
            if (row.get("availability_id"), row.get("availability_version")) not in avail_index:
                raise ValueError(
                    f"order {oid} v{row.get('order_version')} cites availability "
                    f"{row.get('availability_id')} v{row.get('availability_version')} which is not held "
                    f"locally; import that availability version first.")

    for sid, chain in _group_rows(shipments, "shipment_id", "shipment_version").items():
        first = chain[0]
        if first.get("supersedes_shipment_version") is not None:
            raise ValueError(
                f"shipment {sid} v{first.get('shipment_version')} is the first held version, so "
                f"supersedes_shipment_version must be null.")
        if first.get("status") != "SHIPPED":
            raise ValueError(
                f"shipment {sid} v{first.get('shipment_version')} must be status SHIPPED as the first "
                f"version, got {first.get('status')}.")
        for prev, cur in zip(chain, chain[1:]):
            if prev.get("status") == "VOID":
                raise ValueError(
                    f"shipment {sid} v{prev.get('shipment_version')} is VOID and closes the chain; "
                    f"v{cur.get('shipment_version')} cannot follow it. Use a new shipment_id.")
            if cur.get("supersedes_shipment_version") != prev.get("shipment_version"):
                raise ValueError(
                    f"shipment {sid} v{cur.get('shipment_version')} must name predecessor "
                    f"v{prev.get('shipment_version')} in supersedes_shipment_version, got "
                    f"{cur.get('supersedes_shipment_version')}.")
            if cur.get("status") not in ("CORRECTED", "VOID"):
                raise ValueError(
                    f"shipment {sid} v{cur.get('shipment_version')} must be status CORRECTED or VOID, "
                    f"got {cur.get('status')}.")
            for field in ("order_id", "order_version", "lot_id", "crop_code", "variety", "shipped_at"):
                if cur.get(field) != first.get(field):
                    raise ValueError(
                        f"shipment {sid} v{cur.get('shipment_version')} changes {field} to "
                        f"{cur.get(field)!r}; corrections preserve the shipped identity "
                        f"{first.get(field)!r}. Void and use a new shipment_id instead.")
        for row in chain:
            if (row.get("order_id"), row.get("order_version")) not in order_index:
                raise ValueError(
                    f"shipment {sid} v{row.get('shipment_version')} references order "
                    f"{row.get('order_id')} v{row.get('order_version')} which is not held locally; "
                    f"export that order version first.")

    for rid, chain in _group_rows(receipts, "receipt_id", "receipt_version").items():
        first = chain[0]
        if first.get("supersedes_receipt_version") is not None:
            raise ValueError(
                f"receipt {rid} v{first.get('receipt_version')} is the first held version, so "
                f"supersedes_receipt_version must be null.")
        for prev, cur in zip(chain, chain[1:]):
            if prev.get("status") == "VOID":
                raise ValueError(
                    f"receipt {rid} v{prev.get('receipt_version')} is VOID and ends the chain; "
                    f"v{cur.get('receipt_version')} cannot follow it.")
            if cur.get("supersedes_receipt_version") != prev.get("receipt_version"):
                raise ValueError(
                    f"receipt {rid} v{cur.get('receipt_version')} must name predecessor "
                    f"v{prev.get('receipt_version')} in supersedes_receipt_version, got "
                    f"{cur.get('supersedes_receipt_version')}.")
            if cur.get("shipment_id") != first.get("shipment_id") or cur.get("shipment_version") != first.get("shipment_version"):
                raise ValueError(
                    f"receipt {rid} v{cur.get('receipt_version')} must keep verifying shipment "
                    f"{first.get('shipment_id')} v{first.get('shipment_version')}; record a new receipt "
                    f"for other shipment evidence.")
        for row in chain:
            key = (row.get("shipment_id"), row.get("shipment_version"))
            if key not in ship_index:
                raise ValueError(
                    f"receipt {rid} v{row.get('receipt_version')} verifies shipment "
                    f"{row.get('shipment_id')} v{row.get('shipment_version')} which is not held locally.")
            ship = ship_by_key[key]
            if row.get("order_id") != ship.get("order_id") or row.get("order_version") != ship.get("order_version"):
                raise ValueError(
                    f"receipt {rid} v{row.get('receipt_version')} copies order {row.get('order_id')} "
                    f"v{row.get('order_version')} but shipment {ship.get('shipment_id')} "
                    f"v{ship.get('shipment_version')} references order {ship.get('order_id')} "
                    f"v{ship.get('order_version')}.")

    for did, draft in sorted(drafts.items()):
        if (draft.get("availability_id"), draft.get("availability_version")) not in avail_index:
            raise ValueError(
                f"draft {did} cites availability {draft.get('availability_id')} "
                f"v{draft.get('availability_version')} which is not held locally.")
        if draft.get("draft_kind") == "REVISION":
            if (draft.get("order_id"), draft.get("supersedes_order_version")) not in order_index:
                raise ValueError(
                    f"draft {did} targets order {draft.get('order_id')} "
                    f"v{draft.get('supersedes_order_version')} which is not held locally.")


class CascadeSeedTrade:
    """Mount Vernon wholesale seed dealer console for the SkagitSeed 2026 program."""

    def __init__(self, config: dict):
        self.config = CascadeSeedTradeState(**config)

    # ------------------------------------------------------------------ helpers

    def _now(self) -> datetime:
        return _need_instant(self.config.current_time, "current_time")

    def _now_iso(self) -> str:
        return _iso(self._now())

    def _require_program(self, program_id: Any) -> str:
        value = _need_str(program_id, "program_id")
        if value != self.config.profile.program_id:
            raise _Refuse("UNKNOWN_PROGRAM",
                          f"program_id {value!r} is not {self.config.profile.program_id!r}.",
                          "program_id")
        return value

    def _require_catalog(self, catalog: str, code: Any, field: str) -> str:
        value = _need_str(code, field)
        row = self.config.reference_rows.get(f"{catalog}:{value}")
        if row is None:
            known = sorted(r.code for r in self.config.reference_rows.values() if r.catalog == catalog)
            raise _Refuse("UNKNOWN_REFERENCE",
                          f"{field} {value!r} is not a known {catalog} row; known values are {known}.",
                          field)
        return value

    def _tag_color(self, certification_class: str) -> Optional[str]:
        row = self.config.reference_rows.get(f"CERTIFICATION_CLASS:{certification_class}")
        return row.tag_color if row is not None else None

    def _avail_chain(self, availability_id: str) -> List[SeedAvailability]:
        rows = [row for row in self.config.seed_availabilities.values()
                if row.availability_id == availability_id]
        rows.sort(key=lambda row: row.availability_version)
        return rows

    def _find_availability(self, availability_id: str, version: int) -> Optional[SeedAvailability]:
        return self.config.seed_availabilities.get(f"{availability_id}@{version}")

    def _require_current_available(self, availability_id: str) -> SeedAvailability:
        chain = self._avail_chain(availability_id)
        if not chain:
            raise _Refuse("UNKNOWN_AVAILABILITY",
                          f"No availability statement is held for availability_id {availability_id!r}.",
                          "availability_id")
        current = chain[-1]
        if current.status != "AVAILABLE":
            raise _Refuse("NOT_ORDERABLE",
                          f"Current availability {availability_id} v{current.availability_version} has "
                          f"status {current.status}; only an AVAILABLE current version can back a new order.",
                          "availability_id")
        return current

    def _order_chain(self, order_id: str) -> List[SeedOrder]:
        rows = [row for row in self.config.seed_orders.values() if row.order_id == order_id]
        rows.sort(key=lambda row: row.order_version)
        return rows

    def _find_order(self, order_id: str, version: int) -> Optional[SeedOrder]:
        return self.config.seed_orders.get(f"{order_id}@{version}")

    def _ship_chain(self, shipment_id: str) -> List[ShipmentConfirmation]:
        rows = [row for row in self.config.shipment_confirmations.values()
                if row.shipment_id == shipment_id]
        rows.sort(key=lambda row: row.shipment_version)
        return rows

    def _find_shipment(self, shipment_id: str, version: int) -> Optional[ShipmentConfirmation]:
        return self.config.shipment_confirmations.get(f"{shipment_id}@{version}")

    def _require_current_shipment(self, shipment_id: str, version: int) -> ShipmentConfirmation:
        chain = self._ship_chain(shipment_id)
        if not chain:
            raise _Refuse("UNKNOWN_SHIPMENT",
                          f"No shipment confirmation is held for shipment_id {shipment_id!r}.",
                          "shipment_id")
        row = self._find_shipment(shipment_id, version)
        if row is None:
            raise _Refuse("UNKNOWN_SHIPMENT_VERSION",
                          f"Shipment {shipment_id} has no held version {version}.", "shipment_version")
        current = chain[-1]
        if current.status == "VOID":
            raise _Refuse("SHIPMENT_VOID",
                          f"Shipment {shipment_id} v{current.shipment_version} is VOID; no receipt can be "
                          f"recorded against a voided shipment chain.", "shipment_id")
        if current.shipment_version != version:
            raise _Refuse("SHIPMENT_NOT_CURRENT",
                          f"Shipment {shipment_id} version {version} is superseded by "
                          f"v{current.shipment_version}; record the receipt against the current version.",
                          "shipment_version")
        return row

    def _receipt_chain(self, receipt_id: str) -> List[SeedReceipt]:
        rows = [row for row in self.config.seed_receipts.values() if row.receipt_id == receipt_id]
        rows.sort(key=lambda row: row.receipt_version)
        return rows

    def _receipt_stale(self, receipt: SeedReceipt) -> bool:
        chain = self._ship_chain(receipt.shipment_id)
        if not chain:
            return True
        current = chain[-1]
        if current.status == "VOID":
            return True
        return current.shipment_version != receipt.shipment_version

    def _alloc_draft_id(self) -> str:
        taken = set(self.config.seed_order_drafts.keys())
        seq = self.config.draft_seq
        while True:
            seq += 1
            candidate = f"DRF-2026-{seq:04d}"
            if candidate not in taken:
                break
        self.config.draft_seq = seq
        return candidate

    def _alloc_receipt_id(self) -> str:
        taken = {row.receipt_id for row in self.config.seed_receipts.values()}
        seq = self.config.receipt_seq
        while True:
            seq += 1
            candidate = f"RCP-2026-{seq:04d}"
            if candidate not in taken:
                break
        self.config.receipt_seq = seq
        return candidate

    def _draft_values(self, quantity_lb: Any, package_count: Any, package_size_lb: float,
                      availability_quantity_lb: Optional[float], requested_ship_date: Any,
                      ship_to_name: Any, ship_to_city: Any, ship_to_state: Any) -> Dict[str, Any]:
        size = Decimal(str(package_size_lb))
        if size <= 0:
            raise _Refuse("INVALID_AVAILABILITY",
                          "The cited availability package_size_lb must be greater than zero.",
                          "package_size_lb")
        count = _need_int(package_count, "package_count", 1)
        quantity = Decimal(str(_need_number(quantity_lb, "quantity_lb")))
        if quantity != size * count:
            raise _Refuse("QUANTITY_PACKAGE_MISMATCH",
                          f"quantity_lb {quantity} must equal package_count {count} times "
                          f"package_size_lb {size}, which is {size * count}.", "quantity_lb")
        if availability_quantity_lb is not None:
            available = Decimal(str(availability_quantity_lb))
            if quantity > available:
                raise _Refuse("QUANTITY_EXCEEDS_AVAILABILITY",
                              f"quantity_lb {quantity} exceeds the cited availability quantity_lb "
                              f"{available}.", "quantity_lb")
        ship_date = _need_date(requested_ship_date, "requested_ship_date")
        name = _need_str(ship_to_name, "ship_to_name")
        city = _need_str(ship_to_city, "ship_to_city")
        state = _need_str(ship_to_state, "ship_to_state")
        if not STATE_RE.match(state):
            raise _Refuse("INVALID_ARGUMENT",
                          f"ship_to_state {state!r} must be a two-letter uppercase state code such as WA.",
                          "ship_to_state")
        return {
            "quantity_lb": float(quantity),
            "package_size_lb": float(size),
            "package_count": count,
            "requested_ship_date": ship_date.isoformat(),
            "ship_to_name": name,
            "ship_to_city": city,
            "ship_to_state": state,
        }

    def _draft_export_status(self, draft: SeedOrderDraft) -> Tuple[bool, Optional[str]]:
        if draft.draft_kind == "NEW":
            chain = self._avail_chain(draft.availability_id)
            if not chain:
                return False, (f"Availability {draft.availability_id} is not held locally; import it first.")
            current = chain[-1]
            if current.availability_version != draft.availability_version:
                return False, (f"Draft cites availability version {draft.availability_version} but the "
                               f"current version is {current.availability_version}.")
            if current.status != "AVAILABLE":
                return False, (f"Current availability {draft.availability_id} v{current.availability_version} "
                               f"has status {current.status}; only AVAILABLE can back a new order.")
            if self._order_chain(draft.order_id):
                return False, (f"Order {draft.order_id} already has exported versions; cancel or revise it "
                               f"instead of submitting a new version 1.")
            return True, None
        chain = self._order_chain(draft.order_id)
        if not chain:
            return False, f"Order {draft.order_id} is not held locally; a revised order must exist."
        current = chain[-1]
        if current.status != "SUBMITTED":
            return False, f"Order {draft.order_id} v{current.order_version} is {current.status} and cannot be revised."
        if current.order_version != draft.supersedes_order_version:
            return False, (f"Draft targets order version {draft.supersedes_order_version} but the current "
                           f"version is {current.order_version}.")
        if current.availability_id != draft.availability_id or current.availability_version != draft.availability_version:
            return False, "Draft availability citation no longer matches the base order version."
        return True, None

    def _derive_discrepancy(self, packages_received: int, tag_prefix: str, tag_start: int, tag_end: int,
                            tag_count_received: int, condition_code: str, condition_note: Optional[str],
                            ship: ShipmentConfirmation,
                            avail: Optional[SeedAvailability]) -> Tuple[Optional[str], Optional[str]]:
        problems: List[Tuple[str, str]] = []
        if packages_received != ship.package_count:
            problems.append(("PACKAGE_COUNT",
                             f"Packages received {packages_received} differ from shipped package_count "
                             f"{ship.package_count}."))
        if tag_prefix != ship.tag_prefix:
            problems.append(("TAG_PREFIX",
                             f"Observed tag prefix {tag_prefix} differs from shipped tag_prefix "
                             f"{ship.tag_prefix}."))
        if (tag_start, tag_end) != (ship.tag_start_number, ship.tag_end_number):
            problems.append(("TAG_RANGE",
                             f"Observed tag range {tag_prefix}{tag_start}-{tag_end} differs from shipped "
                             f"range {ship.tag_prefix}{ship.tag_start_number}-{ship.tag_end_number}."))
        if tag_count_received != ship.tag_count:
            problems.append(("TAG_COUNT",
                             f"Observed tag count {tag_count_received} differs from shipped tag_count "
                             f"{ship.tag_count}."))
        width = tag_end - tag_start + 1 if tag_count_received > 0 else 0
        if tag_count_received != packages_received or (tag_count_received > 0 and width != tag_count_received):
            problems.append(("PACKAGE_TAG_MISMATCH",
                             f"Observed {tag_count_received} tags covering {width} numbers do not give one "
                             f"tag per package for {packages_received} packages."))
        if avail is not None and tag_count_received > 0:
            outside = (tag_prefix != avail.tag_prefix or tag_start < avail.tag_start_number
                       or tag_end > avail.tag_end_number)
            if outside:
                problems.append(("AVAILABILITY_TAG_RANGE",
                                 f"Observed tag range {tag_prefix}{tag_start}-{tag_end} lies outside the "
                                 f"availability tag range {avail.tag_prefix}{avail.tag_start_number}-"
                                 f"{avail.tag_end_number} cited by the order."))
        if condition_code == "DAMAGED":
            problems.append(("CONDITION", f"Packages arrived DAMAGED: {condition_note}."))
        if not problems:
            return None, None
        return problems[0][0], problems[0][1]

    def _availability_for_order(self, order: Optional[SeedOrder]) -> Optional[SeedAvailability]:
        if order is None:
            return None
        return self._find_availability(order.availability_id, order.availability_version)

    def _shipment_comparison(self, ship: ShipmentConfirmation) -> Dict[str, Any]:
        order = self._find_order(ship.order_id, ship.order_version)
        avail = self._availability_for_order(order)
        mismatches: List[str] = []

        lot_matches_order = order is not None and order.lot_id == ship.lot_id
        if order is not None and not lot_matches_order:
            mismatches.append("LOT")
        quantity_matches_order = (order is not None
                                  and Decimal(str(order.quantity_lb)) == Decimal(str(ship.quantity_lb)))
        if order is not None and not quantity_matches_order:
            mismatches.append("QUANTITY")
        package_count_matches_order = order is not None and order.package_count == ship.package_count
        if order is not None and not package_count_matches_order:
            mismatches.append("PACKAGE_COUNT")

        if avail is not None:
            decision_matches = (avail.certification_decision_id == ship.certification_decision_id
                                and avail.certification_decision_version == ship.certification_decision_version)
            prefix_matches = avail.tag_prefix == ship.tag_prefix
            range_within = (ship.tag_start_number >= avail.tag_start_number
                            and ship.tag_end_number <= avail.tag_end_number)
        else:
            decision_matches = True
            prefix_matches = True
            range_within = True
        if not decision_matches:
            mismatches.append("CERTIFICATION_DECISION")
        if not prefix_matches:
            mismatches.append("TAG_PREFIX")
        if not range_within:
            mismatches.append("TAG_RANGE")

        tag_count_matches_package = ship.tag_count == ship.package_count
        if not tag_count_matches_package:
            mismatches.append("TAG_COUNT")

        return {
            "mismatches": mismatches,
            "quantity_matches_order": quantity_matches_order,
            "package_count_matches_order": package_count_matches_order,
            "decision_matches_availability": decision_matches,
            "tag_prefix_matches_availability": prefix_matches,
            "tag_range_within_availability": range_within,
            "tag_count_matches_package_count": tag_count_matches_package,
            "lot_matches_order": lot_matches_order,
        }

    def _receipt_payload(self, receipt: SeedReceipt) -> Dict[str, Any]:
        payload = receipt.model_dump()
        payload["stale"] = self._receipt_stale(receipt)
        return payload

    def _receipt_blocker(self, shipment_id: str, shipment_version: int) -> Optional[Tuple[str, str]]:
        groups = _group_rows({key: row.model_dump() for key, row in self.config.seed_receipts.items()},
                             "receipt_id", "receipt_version")
        for receipt_id in sorted(groups):
            current = _line(groups[receipt_id], "receipt_version")
            if current.get("status") == "VOID":
                continue
            if current.get("shipment_id") != shipment_id:
                continue
            if current.get("shipment_version") == shipment_version:
                return ("RECEIPT_EXISTS",
                        f"Receipt {receipt_id} v{current.get('receipt_version')} already records shipment "
                        f"{shipment_id} v{shipment_version}; correct or void it instead.")
            return ("RECEIPT_ON_OTHER_VERSION",
                    f"Receipt {receipt_id} v{current.get('receipt_version')} records shipment {shipment_id} "
                    f"v{current.get('shipment_version')}; void it before recording version {shipment_version}.")
        return None

    def _validate_receipt_inputs(self, received_at: Any, packages_received: Any, tag_prefix: Any,
                                 tag_start_number: Any, tag_end_number: Any, tag_count_received: Any,
                                 condition_code: Any, condition_note: Any) -> Dict[str, Any]:
        moment = _need_instant(received_at, "received_at")
        packages = _need_int(packages_received, "packages_received", 0)
        prefix = _need_str(tag_prefix, "tag_prefix")
        start = _need_int(tag_start_number, "tag_start_number", 0)
        end = _need_int(tag_end_number, "tag_end_number", 0)
        count = _need_int(tag_count_received, "tag_count_received", 0)
        condition = _need_str(condition_code, "condition_code")
        if condition not in ("INTACT", "DAMAGED"):
            raise _Refuse("INVALID_ARGUMENT", "condition_code must be INTACT or DAMAGED.", "condition_code")
        note = None
        if condition_note is not None:
            note = _need_str(condition_note, "condition_note")
        if end < start:
            raise _Refuse("INVALID_ARGUMENT",
                          "tag_end_number must be greater than or equal to tag_start_number.",
                          "tag_end_number")
        if count == 0 and (start != 0 or end != 0):
            raise _Refuse("INVALID_ARGUMENT",
                          "Tag endpoints must be 0/0 when no tags are present.", "tag_start_number")
        if condition == "DAMAGED" and not note:
            raise _Refuse("INVALID_ARGUMENT",
                          "condition_note is required when condition_code is DAMAGED.", "condition_note")
        return {
            "received_at": _iso(moment),
            "packages_received": packages,
            "tag_prefix": prefix,
            "tag_start_number": start,
            "tag_end_number": end,
            "tag_count_received": count,
            "condition_code": condition,
            "condition_note": note,
        }

    def _check_received_at(self, moment: str, ship: ShipmentConfirmation) -> None:
        received = _need_instant(moment, "received_at")
        shipped = _need_instant(ship.shipped_at, "shipped_at")
        if received < shipped:
            raise _Refuse("INVALID_ARGUMENT",
                          f"received_at {moment} is before the shipment's shipped_at {ship.shipped_at}.",
                          "received_at")
        if received > self._now():
            raise _Refuse("INVALID_ARGUMENT",
                          f"received_at {moment} is after current_time "
                          f"{self._now_iso()} of the simulated world.", "received_at")

    # -------------------------------------------------------------------- tools

    @tool
    def list_reference_data(
        self,
        catalog: Optional[Literal["CROP", "VARIETY", "CERTIFICATION_CLASS", "FIELD"]] = None,
    ) -> Dict[str, Any]:
        """Return the dealer profile and the static lookup rows used to read imported wires.

        Read-only. These rows provide lookup and tag-colour context only; they never establish
        that a peer lot is eligible or certified.

        Args:
            catalog: Optional row catalog: CROP, VARIETY, CERTIFICATION_CLASS or FIELD. Omit to
                return every row.

        Returns:
            dealer profile plus the reference rows sorted by catalog and code, or an {"error": {...}}
            envelope for an unknown catalog.
        """
        try:
            selected_catalog = None
            if catalog is not None:
                selected_catalog = _need_str(catalog, "catalog")
                if selected_catalog not in ("CROP", "VARIETY", "CERTIFICATION_CLASS", "FIELD"):
                    raise _Refuse("UNKNOWN_CATALOG",
                                  f"catalog {selected_catalog!r} is not one of CROP, VARIETY, "
                                  f"CERTIFICATION_CLASS or FIELD.", "catalog")
            rows = sorted(
                (row for row in self.config.reference_rows.values()
                 if selected_catalog is None or row.catalog == selected_catalog),
                key=lambda row: (row.catalog, row.code),
            )
            return {
                "profile": self.config.profile.model_dump(),
                "rows": [row.model_dump() for row in rows],
            }
        except _Refuse as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def import_seed_availability(
        self,
        availability_id: str,
        availability_version: int,
        program_id: str,
        lot_id: str,
        crop_code: Literal["SPINACH", "BEET", "CABBAGE"],
        variety: Literal["Olympia"],
        quantity_lb: float,
        package_size_lb: float,
        package_count: int,
        certification_decision_id: str,
        certification_decision_version: int,
        certification_class: Literal["CERTIFIED", "BREEDER", "FOUNDATION", "REGISTERED"],
        tag_prefix: str,
        tag_start_number: int,
        tag_end_number: int,
        tag_count: int,
        status: Literal["AVAILABLE", "HOLD", "EXHAUSTED", "WITHDRAWN"],
        as_of: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        supersedes_availability_version: Optional[int],
    ) -> Dict[str, Any]:
        """Import one versioned seed-availability wire from ValleySeedConditioning.

        Every wire key is a separate parameter and every wire value is preserved. A first version
        needs a null supersedes_availability_version; a later version must name the highest held
        version of the same availability_id and keep program, lot, crop and variety identity. All
        four statuses are accepted; currentness is the highest version. An exact duplicate, a
        version conflict or a broken predecessor chain is refused without writing.

        Args:
            availability_id: Peer availability business identifier, preserved exactly.
            availability_version: Version number; higher is newer.
            program_id: Must be SKAGIT-SEED-2026.
            lot_id: Seed lot identifier.
            crop_code: Shared crop code SPINACH, BEET or CABBAGE.
            variety: Shared variety, Olympia.
            quantity_lb: Available quantity in pounds.
            package_size_lb: Package weight in pounds, normally 50.0.
            package_count: Packages stated by the plant.
            certification_decision_id: Certification decision identifier cited by the plant.
            certification_decision_version: Version of the cited decision.
            certification_class: CERTIFIED, BREEDER, FOUNDATION or REGISTERED.
            tag_prefix: Tag prefix of the cited tag range.
            tag_start_number: Inclusive first tag number.
            tag_end_number: Inclusive last tag number.
            tag_count: Tag count stated by the plant.
            status: AVAILABLE, HOLD, EXHAUSTED or WITHDRAWN.
            as_of: Timezone-aware ISO 8601 instant of the stock statement, not after current_time.
            supersedes_availability_version: Exact predecessor version, null only on a first version.

        Returns:
            The stored availability wire plus is_current, or an {"error": {...}} envelope on refusal.
        """
        try:
            aid = _need_str(availability_id, "availability_id")
            aver = _need_int(availability_version, "availability_version", 1)
            self._require_program(program_id)
            lot = _need_str(lot_id, "lot_id")
            crop = self._require_catalog("CROP", crop_code, "crop_code")
            var = self._require_catalog("VARIETY", variety, "variety")
            qty = _need_number(quantity_lb, "quantity_lb", 0.0)
            size = _need_number(package_size_lb, "package_size_lb", 0.0)
            if size <= 0:
                raise _Refuse("INVALID_ARGUMENT", "package_size_lb must be greater than zero.",
                              "package_size_lb")
            count = _need_int(package_count, "package_count", 0)
            decision_id = _need_str(certification_decision_id, "certification_decision_id")
            decision_version = _need_int(certification_decision_version,
                                         "certification_decision_version", 1)
            klass = self._require_catalog("CERTIFICATION_CLASS", certification_class, "certification_class")
            prefix = _need_str(tag_prefix, "tag_prefix")
            tag_start = _need_int(tag_start_number, "tag_start_number", 0)
            tag_end = _need_int(tag_end_number, "tag_end_number", 0)
            tags = _need_int(tag_count, "tag_count", 0)
            if tag_end < tag_start:
                raise _Refuse("INVALID_ARGUMENT",
                              "tag_end_number must be greater than or equal to tag_start_number.",
                              "tag_end_number")
            stat = _need_str(status, "status")
            if stat not in AVAILABILITY_STATUSES:
                raise _Refuse("INVALID_ARGUMENT",
                              f"status {stat!r} must be one of {list(AVAILABILITY_STATUSES)}.", "status")
            as_of_moment = _need_instant(as_of, "as_of")
            if as_of_moment > self._now():
                raise _Refuse("INVALID_ARGUMENT",
                              f"as_of {_iso(as_of_moment)} is after current_time {self._now_iso()}.",
                              "as_of")
            predecessor: Optional[int] = None
            if supersedes_availability_version is not None:
                predecessor = _need_int(supersedes_availability_version,
                                        "supersedes_availability_version", 1)

            record = SeedAvailability(
                availability_id=aid,
                availability_version=aver,
                program_id=program_id,
                lot_id=lot,
                crop_code=crop,
                variety=var,
                quantity_lb=qty,
                package_size_lb=size,
                package_count=count,
                certification_decision_id=decision_id,
                certification_decision_version=decision_version,
                certification_class=klass,
                tag_prefix=prefix,
                tag_start_number=tag_start,
                tag_end_number=tag_end,
                tag_count=tags,
                status=stat,
                as_of=_iso(as_of_moment),
                supersedes_availability_version=predecessor,
            )

            chain = self._avail_chain(aid)
            existing = self._find_availability(aid, aver)
            if existing is not None:
                if existing.model_dump() == record.model_dump():
                    raise _Refuse("DUPLICATE_IMPORT",
                                  f"Availability {aid} v{aver} is already imported with identical values.",
                                  "availability_version")
                raise _Refuse("VERSION_CONFLICT",
                              f"Availability {aid} v{aver} is already imported with different values; a "
                              f"correction needs a higher availability_version.",
                              "availability_version")
            if not chain:
                if aver != 1:
                    raise _Refuse("VERSION_CHAIN",
                                  f"Availability {aid} is new to this console, so the first held version "
                                  f"must be version 1, not {aver}.", "availability_version")
                if predecessor is not None:
                    raise _Refuse("VERSION_CHAIN",
                                  f"Availability {aid} v{aver} is a first version, so "
                                  f"supersedes_availability_version must be null.",
                                  "supersedes_availability_version")
            else:
                current = chain[-1]
                if predecessor is None:
                    raise _Refuse("VERSION_CHAIN",
                                  f"Availability {aid} already has version {current.availability_version}, "
                                  f"so supersedes_availability_version must be "
                                  f"{current.availability_version}.",
                                  "supersedes_availability_version")
                if predecessor != current.availability_version:
                    raise _Refuse("VERSION_CHAIN",
                                  f"Availability {aid} v{aver} must name the current version "
                                  f"{current.availability_version} in supersedes_availability_version, got "
                                  f"{predecessor}.", "supersedes_availability_version")
                if aver <= current.availability_version:
                    raise _Refuse("VERSION_CHAIN",
                                  f"Availability {aid} v{aver} must be higher than the current version "
                                  f"{current.availability_version}.", "availability_version")
                first = chain[0]
                if (first.program_id, first.lot_id, first.crop_code, first.variety) != \
                        (record.program_id, record.lot_id, record.crop_code, record.variety):
                    raise _Refuse("IDENTITY_CHANGE",
                                  f"Availability {aid} v{aver} changes program/lot/crop/variety identity; "
                                  f"the chain is {first.program_id}/{first.lot_id}/{first.crop_code}/"
                                  f"{first.variety}. A wrong lot, crop or variety needs a new "
                                  f"availability_id.", "lot_id")

            self.config.seed_availabilities[f"{aid}@{aver}"] = record
            payload = record.model_dump()
            payload["is_current"] = True
            return payload
        except _Refuse as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def list_seed_availabilities(
        self,
        availability_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        status: Optional[Literal["AVAILABLE", "HOLD", "EXHAUSTED", "WITHDRAWN"]] = None,
        version: Optional[int] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> Dict[str, Any]:
        """Read every held availability version, including superseded versions.

        Read-only. Rows carry is_current computed from the highest held version of their chain.

        Args:
            availability_id: Optional exact availability identifier filter.
            lot_id: Optional exact lot identifier filter.
            status: Optional status filter: AVAILABLE, HOLD, EXHAUSTED or WITHDRAWN.
            version: Optional exact availability_version filter.
            page: Page number, starting at 1.
            page_size: Rows per page, maximum 200.

        Returns:
            items, page, page_size and total; each item is the full availability wire plus is_current.
        """
        try:
            page_no, size = _page_args(page, page_size)
            wanted_id = None if availability_id is None else _need_str(availability_id, "availability_id")
            wanted_lot = None if lot_id is None else _need_str(lot_id, "lot_id")
            wanted_status = None
            if status is not None:
                wanted_status = _need_str(status, "status")
                if wanted_status not in AVAILABILITY_STATUSES:
                    raise _Refuse("INVALID_ARGUMENT",
                                  f"status {wanted_status!r} must be one of {list(AVAILABILITY_STATUSES)}.",
                                  "status")
            wanted_version = None
            if version is not None:
                wanted_version = _need_int(version, "version", 1)

            currents: Dict[str, int] = {}
            for row in self.config.seed_availabilities.values():
                best = currents.get(row.availability_id)
                if best is None or row.availability_version > best:
                    currents[row.availability_id] = row.availability_version

            rows = []
            for row in self.config.seed_availabilities.values():
                if wanted_id is not None and row.availability_id != wanted_id:
                    continue
                if wanted_lot is not None and row.lot_id != wanted_lot:
                    continue
                if wanted_status is not None and row.status != wanted_status:
                    continue
                if wanted_version is not None and row.availability_version != wanted_version:
                    continue
                rows.append(row)
            rows.sort(key=lambda row: (row.availability_id, row.availability_version))

            page_rows, total = _paginate(rows, page_no, size)
            items = []
            for row in page_rows:
                payload = row.model_dump()
                payload["is_current"] = currents.get(row.availability_id) == row.availability_version
                items.append(payload)
            return {"items": items, "page": page_no, "page_size": size, "total": total}
        except _Refuse as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def review_lot_position(
        self,
        availability_id: Optional[str] = None,
        lot_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Preflight a lot for ordering from its current availability plus held tag evidence.

        Read-only and reserving nothing. With only lot_id the console picks the availability chain
        whose current version has the latest as_of, then the highest version, then the lowest
        availability_id. orderable is true only when that current version is AVAILABLE.

        Args:
            availability_id: Optional availability chain to review.
            lot_id: Optional lot identifier, used when availability_id is omitted.

        Returns:
            The selected availability summary with orderable, refusal_reason, tag colour, package
            arithmetic and the shipment and receipt tag ranges held for the lot.
        """
        try:
            if availability_id is None and lot_id is None:
                raise _Refuse("INVALID_ARGUMENT",
                              "Supply availability_id or lot_id to review a lot position.",
                              "availability_id")
            selected: Optional[SeedAvailability] = None
            if availability_id is not None:
                aid = _need_str(availability_id, "availability_id")
                chain = self._avail_chain(aid)
                if not chain:
                    raise _Refuse("UNKNOWN_AVAILABILITY",
                                  f"No availability statement is held for availability_id {aid!r}.",
                                  "availability_id")
                selected = chain[-1]
            else:
                lot = _need_str(lot_id, "lot_id")
                chains: Dict[str, List[SeedAvailability]] = {}
                for row in self.config.seed_availabilities.values():
                    if row.lot_id == lot:
                        chains.setdefault(row.availability_id, []).append(row)
                candidates = []
                for chain_rows in chains.values():
                    chain_rows.sort(key=lambda row: row.availability_version)
                    candidates.append(chain_rows[-1])
                if candidates:
                    candidates.sort(key=lambda row: (
                        -_need_instant(row.as_of, "as_of").timestamp(),
                        -row.availability_version,
                        row.availability_id,
                    ))
                    selected = candidates[0]

            if selected is None:
                lot_name = _need_str(lot_id, "lot_id")
                return {
                    "lot_id": lot_name,
                    "availability_id": None,
                    "availability_version": None,
                    "status": None,
                    "orderable": False,
                    "refusal_reason": (f"No availability statement is held for lot {lot_name}; the "
                                       f"conditioning plant must send one before an order can be drafted."),
                    "certification_decision_id": None,
                    "certification_decision_version": None,
                    "certification_class": None,
                    "tag_color": None,
                    "tag_prefix": None,
                    "tag_start_number": None,
                    "tag_end_number": None,
                    "tag_count": None,
                    "quantity_lb": None,
                    "package_size_lb": None,
                    "package_count": None,
                    "max_whole_packages": 0,
                    "package_math_consistent": False,
                    "shipment_tag_ranges": [],
                    "receipt_tag_ranges": [],
                }

            size = Decimal(str(selected.package_size_lb))
            quantity = Decimal(str(selected.quantity_lb))
            expected = size * Decimal(selected.package_count)
            orderable = selected.status == "AVAILABLE"
            refusal = None
            if not orderable:
                refusal = (f"Current availability {selected.availability_id} "
                           f"v{selected.availability_version} has status {selected.status}; only an "
                           f"AVAILABLE version can back a new order.")

            lot_name = selected.lot_id
            ship_rows = sorted(
                (row for row in self.config.shipment_confirmations.values() if row.lot_id == lot_name),
                key=lambda row: (row.shipment_id, row.shipment_version),
            )
            ship_keys = {(row.shipment_id, row.shipment_version) for row in ship_rows}
            receipt_rows = sorted(
                (row for row in self.config.seed_receipts.values()
                 if (row.shipment_id, row.shipment_version) in ship_keys),
                key=lambda row: (row.receipt_id, row.receipt_version),
            )

            return {
                "lot_id": lot_name,
                "availability_id": selected.availability_id,
                "availability_version": selected.availability_version,
                "status": selected.status,
                "orderable": orderable,
                "refusal_reason": refusal,
                "certification_decision_id": selected.certification_decision_id,
                "certification_decision_version": selected.certification_decision_version,
                "certification_class": selected.certification_class,
                "tag_color": self._tag_color(selected.certification_class),
                "tag_prefix": selected.tag_prefix,
                "tag_start_number": selected.tag_start_number,
                "tag_end_number": selected.tag_end_number,
                "tag_count": selected.tag_count,
                "quantity_lb": selected.quantity_lb,
                "package_size_lb": selected.package_size_lb,
                "package_count": selected.package_count,
                "max_whole_packages": int(quantity // size),
                "package_math_consistent": expected == quantity,
                "shipment_tag_ranges": [
                    {
                        "shipment_id": row.shipment_id,
                        "shipment_version": row.shipment_version,
                        "status": row.status,
                        "tag_prefix": row.tag_prefix,
                        "tag_start_number": row.tag_start_number,
                        "tag_end_number": row.tag_end_number,
                        "tag_count": row.tag_count,
                    }
                    for row in ship_rows
                ],
                "receipt_tag_ranges": [
                    {
                        "receipt_id": row.receipt_id,
                        "receipt_version": row.receipt_version,
                        "shipment_id": row.shipment_id,
                        "shipment_version": row.shipment_version,
                        "status": row.status,
                        "tag_prefix": row.tag_prefix,
                        "tag_start_number": row.tag_start_number,
                        "tag_end_number": row.tag_end_number,
                        "tag_count_received": row.tag_count_received,
                    }
                    for row in receipt_rows
                ],
            }
        except _Refuse as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def create_seed_order_draft(
        self,
        order_id: str,
        quantity_lb: float,
        package_count: int,
        requested_ship_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        revision_of_version: Optional[int] = None,
        availability_id: Optional[str] = None,
        ship_to_name: str = DEALER_NAME,
        ship_to_city: str = "Mount Vernon",
        ship_to_state: str = "WA",
    ) -> Dict[str, Any]:
        """Create an unsent NEW order draft or a REVISION draft of an exported order.

        Nothing is sent and no order version is consumed. A NEW draft resolves the current
        availability version for availability_id, which must be AVAILABLE, and derives lot, crop,
        variety and package size. A REVISION draft targets the exact current SUBMITTED order
        version and keeps that order's availability citation.

        Args:
            order_id: New business order identifier, or existing order identifier for a revision.
            quantity_lb: Requested quantity in pounds; must equal package_count times package_size_lb.
            package_count: Requested whole package count, at least 1.
            requested_ship_date: Requested ship date as YYYY-MM-DD in America/Los_Angeles.
            revision_of_version: Omit for a NEW draft; the exact current order version to revise.
            availability_id: Required for a NEW draft; for a revision it may be omitted or repeated.
            ship_to_name: Ship-to party name, defaulting to Cascade Seed Trade.
            ship_to_city: Ship-to city, defaulting to Mount Vernon.
            ship_to_state: Two-letter uppercase ship-to state code, defaulting to WA.

        Returns:
            The stored draft record, or an {"error": {...}} envelope on refusal.
        """
        try:
            oid = _need_str(order_id, "order_id")
            if revision_of_version is None:
                if availability_id is None:
                    raise _Refuse("INVALID_ARGUMENT",
                                  "availability_id is required for a NEW order draft.", "availability_id")
                aid = _need_str(availability_id, "availability_id")
                current = self._require_current_available(aid)
                if self._order_chain(oid):
                    raise _Refuse("ORDER_ID_IN_USE",
                                  f"Order {oid} already has exported versions; use a new order_id or "
                                  f"revise it with revision_of_version.", "order_id")
                for draft in self.config.seed_order_drafts.values():
                    if draft.order_id == oid:
                        raise _Refuse("ORDER_ID_IN_USE",
                                      f"Draft {draft.draft_id} already proposes order {oid}; update or "
                                      f"discard that draft first.", "order_id")
                kind = "NEW"
                predecessor = None
                lot = current.lot_id
                crop = current.crop_code
                variety = current.variety
                size = current.package_size_lb
                available_quantity = current.quantity_lb
                cited_id = current.availability_id
                cited_version = current.availability_version
            else:
                revision = _need_int(revision_of_version, "revision_of_version", 1)
                chain = self._order_chain(oid)
                if not chain:
                    raise _Refuse("UNKNOWN_ORDER",
                                  f"No exported order {oid!r} is held locally to revise.", "order_id")
                current_order = chain[-1]
                if current_order.order_version != revision:
                    raise _Refuse("ORDER_VERSION_NOT_CURRENT",
                                  f"Order {oid} version {revision} is not current; the current version is "
                                  f"{current_order.order_version}.", "revision_of_version")
                if current_order.status != "SUBMITTED":
                    raise _Refuse("ORDER_NOT_REVISABLE",
                                  f"Order {oid} v{current_order.order_version} is "
                                  f"{current_order.status} and cannot be revised; a wrong lot or "
                                  f"availability needs a cancellation and a new order_id.", "order_id")
                if availability_id is not None and availability_id != current_order.availability_id:
                    raise _Refuse("AVAILABILITY_LOCKED",
                                  f"Order {oid} v{current_order.order_version} cites availability "
                                  f"{current_order.availability_id}; a revision keeps that citation and a "
                                  f"different availability needs a new order_id.", "availability_id")
                for draft in self.config.seed_order_drafts.values():
                    if draft.draft_kind == "REVISION" and draft.order_id == oid:
                        raise _Refuse("DRAFT_EXISTS",
                                      f"Draft {draft.draft_id} already revises order {oid}; update or "
                                      f"discard it first.", "order_id")
                cited = self._find_availability(current_order.availability_id,
                                                current_order.availability_version)
                if cited is None:
                    raise _Refuse("UNKNOWN_AVAILABILITY",
                                  f"Order {oid} cites availability {current_order.availability_id} "
                                  f"v{current_order.availability_version} which is not held locally.",
                                  "availability_id")
                kind = "REVISION"
                predecessor = revision
                lot = current_order.lot_id
                crop = cited.crop_code
                variety = cited.variety
                size = current_order.package_size_lb
                available_quantity = cited.quantity_lb
                cited_id = current_order.availability_id
                cited_version = current_order.availability_version

            values = self._draft_values(quantity_lb, package_count, size, available_quantity,
                                        requested_ship_date, ship_to_name, ship_to_city, ship_to_state)
            draft_id = self._alloc_draft_id()
            draft = SeedOrderDraft(
                draft_id=draft_id,
                draft_kind=kind,
                order_id=oid,
                supersedes_order_version=predecessor,
                availability_id=cited_id,
                availability_version=cited_version,
                lot_id=lot,
                crop_code=crop,
                variety=variety,
                quantity_lb=values["quantity_lb"],
                package_size_lb=values["package_size_lb"],
                package_count=values["package_count"],
                requested_ship_date=values["requested_ship_date"],
                ship_to_name=values["ship_to_name"],
                ship_to_city=values["ship_to_city"],
                ship_to_state=values["ship_to_state"],
            )
            self.config.seed_order_drafts[draft_id] = draft
            return draft.model_dump()
        except _Refuse as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def update_seed_order_draft(
        self,
        draft_id: str,
        availability_id: Optional[str] = None,
        quantity_lb: Optional[float] = None,
        package_count: Optional[int] = None,
        requested_ship_date: Annotated[Optional[str], Field(json_schema_extra={"format": "date"})] = None,
        ship_to_name: Optional[str] = None,
        ship_to_city: Optional[str] = None,
        ship_to_state: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Edit an unsent draft without sending it or consuming an order version.

        Omitted fields keep their stored values. A NEW draft may switch availability_id, which is
        re-resolved to its current AVAILABLE version; a REVISION draft keeps its availability
        citation and is refused when its base order version is no longer current.

        Args:
            draft_id: Draft to edit.
            availability_id: For NEW drafts only, replacement availability chain to resolve.
            quantity_lb: Replacement requested quantity in pounds.
            package_count: Replacement whole package count.
            requested_ship_date: Replacement requested ship date as YYYY-MM-DD.
            ship_to_name: Replacement ship-to party name.
            ship_to_city: Replacement ship-to city.
            ship_to_state: Replacement two-letter uppercase ship-to state code.

        Returns:
            The updated draft record, or an {"error": {...}} envelope on refusal.
        """
        try:
            did = _need_str(draft_id, "draft_id")
            draft = self.config.seed_order_drafts.get(did)
            if draft is None:
                raise _Refuse("UNKNOWN_DRAFT", f"No draft {did!r} is held locally.", "draft_id")
            if all(value is None for value in (availability_id, quantity_lb, package_count,
                                               requested_ship_date, ship_to_name, ship_to_city,
                                               ship_to_state)):
                raise _Refuse("NO_CHANGES",
                              "Supply at least one editable draft field to update.", "draft_id")

            lot = draft.lot_id
            crop = draft.crop_code
            variety = draft.variety
            cited_id = draft.availability_id
            cited_version = draft.availability_version
            size = draft.package_size_lb
            available_quantity: Optional[float] = None

            if draft.draft_kind == "NEW":
                if availability_id is not None:
                    aid = _need_str(availability_id, "availability_id")
                    current = self._require_current_available(aid)
                    cited_id = current.availability_id
                    cited_version = current.availability_version
                    lot = current.lot_id
                    crop = current.crop_code
                    variety = current.variety
                    size = current.package_size_lb
                    available_quantity = current.quantity_lb
                else:
                    cited = self._find_availability(cited_id, cited_version)
                    if cited is None:
                        raise _Refuse("UNKNOWN_AVAILABILITY",
                                      f"Draft {did} cites availability {cited_id} v{cited_version} which "
                                      f"is not held locally.", "availability_id")
                    if cited.status != "AVAILABLE":
                        raise _Refuse("NOT_ORDERABLE",
                                      f"Current availability {cited_id} v{cited_version} has status "
                                      f"{cited.status}; only an AVAILABLE version can back a new order.",
                                      "availability_id")
                    available_quantity = cited.quantity_lb
            else:
                if availability_id is not None and availability_id != draft.availability_id:
                    raise _Refuse("AVAILABILITY_LOCKED",
                                  f"Draft {did} revises order {draft.order_id} which cites availability "
                                  f"{draft.availability_id}; a different availability needs a new "
                                  f"order_id.", "availability_id")
                chain = self._order_chain(draft.order_id)
                if not chain:
                    raise _Refuse("UNKNOWN_ORDER",
                                  f"Order {draft.order_id} is no longer held locally; discard draft {did}.",
                                  "draft_id")
                current_order = chain[-1]
                if (current_order.order_version != draft.supersedes_order_version
                        or current_order.status != "SUBMITTED"):
                    raise _Refuse("DRAFT_BASE_STALE",
                                  f"Order {draft.order_id} v{draft.supersedes_order_version} is no longer "
                                  f"the current SUBMITTED version (current v"
                                  f"{current_order.order_version} is {current_order.status}); discard "
                                  f"draft {did}.", "draft_id")
                cited = self._find_availability(draft.availability_id, draft.availability_version)
                if cited is None:
                    raise _Refuse("UNKNOWN_AVAILABILITY",
                                  f"Draft {did} cites availability {draft.availability_id} "
                                  f"v{draft.availability_version} which is not held locally.",
                                  "availability_id")
                available_quantity = cited.quantity_lb

            values = self._draft_values(
                draft.quantity_lb if quantity_lb is None else quantity_lb,
                draft.package_count if package_count is None else package_count,
                size,
                available_quantity,
                draft.requested_ship_date if requested_ship_date is None else requested_ship_date,
                draft.ship_to_name if ship_to_name is None else ship_to_name,
                draft.ship_to_city if ship_to_city is None else ship_to_city,
                draft.ship_to_state if ship_to_state is None else ship_to_state,
            )
            updated = draft.model_copy(update={
                "availability_id": cited_id,
                "availability_version": cited_version,
                "lot_id": lot,
                "crop_code": crop,
                "variety": variety,
                "quantity_lb": values["quantity_lb"],
                "package_size_lb": values["package_size_lb"],
                "package_count": values["package_count"],
                "requested_ship_date": values["requested_ship_date"],
                "ship_to_name": values["ship_to_name"],
                "ship_to_city": values["ship_to_city"],
                "ship_to_state": values["ship_to_state"],
            })
            self.config.seed_order_drafts[did] = updated
            return updated.model_dump()
        except _Refuse as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def discard_seed_order_draft(self, draft_id: str) -> Dict[str, Any]:
        """Discard an unsent draft, freeing its selected order_id.

        Nothing is sent and no order version is consumed; no exported order or peer record changes.

        Args:
            draft_id: Draft to discard.

        Returns:
            draft_id with discarded true, or an {"error": {...}} envelope when the draft is unknown.
        """
        try:
            did = _need_str(draft_id, "draft_id")
            if did not in self.config.seed_order_drafts:
                raise _Refuse("UNKNOWN_DRAFT", f"No draft {did!r} is held locally.", "draft_id")
            del self.config.seed_order_drafts[did]
            return {"draft_id": did, "discarded": True}
        except _Refuse as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def list_seed_order_drafts(
        self,
        order_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        draft_kind: Optional[Literal["NEW", "REVISION"]] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> Dict[str, Any]:
        """List unsent order drafts with their export readiness.

        Read-only. export_ready and refusal_reason are recomputed against the current availability
        and base-order state, so a draft whose citation went stale is reported as not exportable.

        Args:
            order_id: Optional exact order identifier filter.
            lot_id: Optional exact lot identifier filter.
            draft_kind: Optional draft kind filter: NEW or REVISION.
            page: Page number, starting at 1.
            page_size: Rows per page, maximum 200.

        Returns:
            items, page, page_size and total; each item is the full draft plus export_ready and
            refusal_reason.
        """
        try:
            page_no, size = _page_args(page, page_size)
            wanted_order = None if order_id is None else _need_str(order_id, "order_id")
            wanted_lot = None if lot_id is None else _need_str(lot_id, "lot_id")
            wanted_kind = None
            if draft_kind is not None:
                wanted_kind = _need_str(draft_kind, "draft_kind")
                if wanted_kind not in ("NEW", "REVISION"):
                    raise _Refuse("INVALID_ARGUMENT",
                                  "draft_kind must be NEW or REVISION.", "draft_kind")

            rows = []
            for draft in self.config.seed_order_drafts.values():
                if wanted_order is not None and draft.order_id != wanted_order:
                    continue
                if wanted_lot is not None and draft.lot_id != wanted_lot:
                    continue
                if wanted_kind is not None and draft.draft_kind != wanted_kind:
                    continue
                rows.append(draft)
            rows.sort(key=lambda draft: draft.draft_id)

            page_rows, total = _paginate(rows, page_no, size)
            items = []
            for draft in page_rows:
                ready, reason = self._draft_export_status(draft)
                payload = draft.model_dump()
                payload["export_ready"] = ready
                payload["refusal_reason"] = reason
                items.append(payload)
            return {"items": items, "page": page_no, "page_size": size, "total": total}
        except _Refuse as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def export_seed_order(
        self,
        action: Literal["SUBMIT_DRAFT", "CANCEL_ORDER"],
        draft_id: Optional[str] = None,
        order_id: Optional[str] = None,
        order_version: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Export a draft as a submitted order version, or cancel the current order version.

        SUBMIT_DRAFT consumes an existing NEW or REVISION draft: a NEW draft must still cite the
        current AVAILABLE availability version and becomes version 1 with a null predecessor, a
        REVISION becomes current plus one and names the exact predecessor. CANCEL_ORDER adds a
        terminal CANCELLED version copying the current SUBMITTED order fields. submitted_at is the
        console's current_time, and a wrong lot or availability needs a cancellation plus a new
        order_id.

        Args:
            action: SUBMIT_DRAFT to export a draft, or CANCEL_ORDER to cancel the current version.
            draft_id: Required when action is SUBMIT_DRAFT; the draft to consume.
            order_id: Required when action is CANCEL_ORDER; the order chain to cancel.
            order_version: Required when action is CANCEL_ORDER; the exact current SUBMITTED version.

        Returns:
            The fixed seed-order wire for the new version, or an {"error": {...}} envelope on refusal.
        """
        try:
            choice = _need_str(action, "action")
            if choice not in ("SUBMIT_DRAFT", "CANCEL_ORDER"):
                raise _Refuse("INVALID_ARGUMENT",
                              "action must be SUBMIT_DRAFT or CANCEL_ORDER.", "action")
            now_iso = self._now_iso()

            if choice == "SUBMIT_DRAFT":
                if draft_id is None:
                    raise _Refuse("INVALID_ARGUMENT",
                                  "draft_id is required when action is SUBMIT_DRAFT.", "draft_id")
                did = _need_str(draft_id, "draft_id")
                draft = self.config.seed_order_drafts.get(did)
                if draft is None:
                    raise _Refuse("UNKNOWN_DRAFT", f"No draft {did!r} is held locally.", "draft_id")
                ready, reason = self._draft_export_status(draft)
                if not ready:
                    raise _Refuse("DRAFT_NOT_EXPORTABLE",
                                  f"Draft {did} cannot be exported: {reason}", "draft_id")
                if draft.draft_kind == "NEW":
                    version = 1
                    predecessor: Optional[int] = None
                else:
                    chain = self._order_chain(draft.order_id)
                    current = chain[-1]
                    version = current.order_version + 1
                    predecessor = current.order_version
                order = SeedOrder(
                    order_id=draft.order_id,
                    order_version=version,
                    program_id=self.config.profile.program_id,
                    lot_id=draft.lot_id,
                    availability_id=draft.availability_id,
                    availability_version=draft.availability_version,
                    quantity_lb=draft.quantity_lb,
                    package_size_lb=draft.package_size_lb,
                    package_count=draft.package_count,
                    requested_ship_date=draft.requested_ship_date,
                    ship_to_name=draft.ship_to_name,
                    ship_to_city=draft.ship_to_city,
                    ship_to_state=draft.ship_to_state,
                    status="SUBMITTED",
                    submitted_at=now_iso,
                    supersedes_order_version=predecessor,
                )
                del self.config.seed_order_drafts[did]
                self.config.seed_orders[f"{order.order_id}@{version}"] = order
                return order.model_dump()

            if order_id is None or order_version is None:
                raise _Refuse("INVALID_ARGUMENT",
                              "order_id and order_version are required when action is CANCEL_ORDER.",
                              "order_id")
            oid = _need_str(order_id, "order_id")
            version_no = _need_int(order_version, "order_version", 1)
            chain = self._order_chain(oid)
            if not chain:
                raise _Refuse("UNKNOWN_ORDER", f"No exported order {oid!r} is held locally.", "order_id")
            current = chain[-1]
            if current.order_version != version_no:
                raise _Refuse("ORDER_VERSION_NOT_CURRENT",
                              f"Order {oid} version {version_no} is not current; the current version is "
                              f"{current.order_version}.", "order_version")
            if current.status != "SUBMITTED":
                raise _Refuse("ORDER_TERMINAL",
                              f"Order {oid} v{current.order_version} is already {current.status} and "
                              f"cannot be cancelled again.", "order_version")
            cancelled = SeedOrder(
                order_id=current.order_id,
                order_version=current.order_version + 1,
                program_id=current.program_id,
                lot_id=current.lot_id,
                availability_id=current.availability_id,
                availability_version=current.availability_version,
                quantity_lb=current.quantity_lb,
                package_size_lb=current.package_size_lb,
                package_count=current.package_count,
                requested_ship_date=current.requested_ship_date,
                ship_to_name=current.ship_to_name,
                ship_to_city=current.ship_to_city,
                ship_to_state=current.ship_to_state,
                status="CANCELLED",
                submitted_at=now_iso,
                supersedes_order_version=current.order_version,
            )
            self.config.seed_orders[f"{cancelled.order_id}@{cancelled.order_version}"] = cancelled
            return cancelled.model_dump()
        except _Refuse as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def list_seed_orders(
        self,
        order_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "CONFIRMED", "CANCELLED"]] = None,
        version: Optional[int] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> Dict[str, Any]:
        """Read every exported order version, including superseded and cancelled versions.

        Read-only. is_current marks the highest version of the chain and is_active marks a current
        SUBMITTED version; CONFIRMED is part of the shared enum but no confirmation wire exists.

        Args:
            order_id: Optional exact order identifier filter.
            lot_id: Optional exact lot identifier filter.
            status: Optional status filter: SUBMITTED, CONFIRMED or CANCELLED.
            version: Optional exact order_version filter.
            page: Page number, starting at 1.
            page_size: Rows per page, maximum 200.

        Returns:
            items, page, page_size and total; each item is the full order wire plus is_current and
            is_active.
        """
        try:
            page_no, size = _page_args(page, page_size)
            wanted_order = None if order_id is None else _need_str(order_id, "order_id")
            wanted_lot = None if lot_id is None else _need_str(lot_id, "lot_id")
            wanted_status = None
            if status is not None:
                wanted_status = _need_str(status, "status")
                if wanted_status not in ORDER_STATUSES:
                    raise _Refuse("INVALID_ARGUMENT",
                                  f"status {wanted_status!r} must be one of {list(ORDER_STATUSES)}.",
                                  "status")
            wanted_version = None
            if version is not None:
                wanted_version = _need_int(version, "version", 1)

            currents: Dict[str, int] = {}
            for row in self.config.seed_orders.values():
                best = currents.get(row.order_id)
                if best is None or row.order_version > best:
                    currents[row.order_id] = row.order_version

            rows = []
            for row in self.config.seed_orders.values():
                if wanted_order is not None and row.order_id != wanted_order:
                    continue
                if wanted_lot is not None and row.lot_id != wanted_lot:
                    continue
                if wanted_status is not None and row.status != wanted_status:
                    continue
                if wanted_version is not None and row.order_version != wanted_version:
                    continue
                rows.append(row)
            rows.sort(key=lambda row: (row.order_id, row.order_version))

            page_rows, total = _paginate(rows, page_no, size)
            items = []
            for row in page_rows:
                payload = row.model_dump()
                payload["is_current"] = currents.get(row.order_id) == row.order_version
                payload["is_active"] = bool(payload["is_current"] and row.status == "SUBMITTED")
                items.append(payload)
            return {"items": items, "page": page_no, "page_size": size, "total": total}
        except _Refuse as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def import_shipment_confirmation(
        self,
        shipment_id: str,
        shipment_version: int,
        order_id: str,
        order_version: int,
        program_id: str,
        lot_id: str,
        crop_code: Literal["SPINACH", "BEET", "CABBAGE"],
        variety: Literal["Olympia"],
        certification_decision_id: str,
        certification_decision_version: int,
        quantity_lb: float,
        package_size_lb: float,
        package_count: int,
        carrier: str,
        tracking_number: str,
        tag_prefix: str,
        tag_start_number: int,
        tag_end_number: int,
        tag_count: int,
        shipped_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["SHIPPED", "CORRECTED", "VOID"],
        supersedes_shipment_version: Optional[int],
    ) -> Dict[str, Any]:
        """Import one versioned shipment confirmation from ValleySeedConditioning.

        Custody passed on carrier acceptance, so the wire is kept exactly as sent. The named order_id
        and order_version must already be held locally. A first version is SHIPPED with a null
        predecessor; later versions name the exact current version and are CORRECTED or VOID, and
        no version may follow a VOID. Mismatches against the order and its cited availability are
        returned as comparison flags rather than refusals.

        Args:
            shipment_id: Peer shipment business identifier, preserved exactly.
            shipment_version: Version number; higher is newer.
            order_id: Locally held order identifier the shipment references.
            order_version: Exact locally held order version the shipment references.
            program_id: Must be SKAGIT-SEED-2026.
            lot_id: Shipped lot identifier.
            crop_code: Shared crop code SPINACH, BEET or CABBAGE.
            variety: Shared variety, Olympia.
            certification_decision_id: Certification decision cited for the shipment.
            certification_decision_version: Version of the cited decision.
            quantity_lb: Shipped quantity in pounds.
            package_size_lb: Package weight in pounds.
            package_count: Shipped package count.
            carrier: Carrier that accepted custody.
            tracking_number: Carrier tracking number.
            tag_prefix: Affixed tag prefix.
            tag_start_number: Inclusive first affixed tag number.
            tag_end_number: Inclusive last affixed tag number.
            tag_count: Affixed tag count stated by the plant.
            shipped_at: Timezone-aware ISO 8601 instant of carrier acceptance, not after current_time.
            status: SHIPPED, CORRECTED or VOID.
            supersedes_shipment_version: Exact predecessor version, null only on a first version.

        Returns:
            The stored shipment wire plus comparison flags, or an {"error": {...}} envelope on refusal.
        """
        try:
            sid = _need_str(shipment_id, "shipment_id")
            sver = _need_int(shipment_version, "shipment_version", 1)
            oid = _need_str(order_id, "order_id")
            over = _need_int(order_version, "order_version", 1)
            self._require_program(program_id)
            lot = _need_str(lot_id, "lot_id")
            crop = self._require_catalog("CROP", crop_code, "crop_code")
            var = self._require_catalog("VARIETY", variety, "variety")
            decision_id = _need_str(certification_decision_id, "certification_decision_id")
            decision_version = _need_int(certification_decision_version,
                                         "certification_decision_version", 1)
            qty = _need_number(quantity_lb, "quantity_lb", 0.0)
            size = _need_number(package_size_lb, "package_size_lb", 0.0)
            if size <= 0:
                raise _Refuse("INVALID_ARGUMENT", "package_size_lb must be greater than zero.",
                              "package_size_lb")
            count = _need_int(package_count, "package_count", 0)
            carrier_name = _need_str(carrier, "carrier")
            tracking = _need_str(tracking_number, "tracking_number")
            prefix = _need_str(tag_prefix, "tag_prefix")
            tag_start = _need_int(tag_start_number, "tag_start_number", 0)
            tag_end = _need_int(tag_end_number, "tag_end_number", 0)
            tags = _need_int(tag_count, "tag_count", 0)
            if tag_end < tag_start:
                raise _Refuse("INVALID_ARGUMENT",
                              "tag_end_number must be greater than or equal to tag_start_number.",
                              "tag_end_number")
            shipped_moment = _need_instant(shipped_at, "shipped_at")
            if shipped_moment > self._now():
                raise _Refuse("INVALID_ARGUMENT",
                              f"shipped_at {_iso(shipped_moment)} is after current_time "
                              f"{self._now_iso()}.", "shipped_at")
            stat = _need_str(status, "status")
            if stat not in SHIPMENT_STATUSES:
                raise _Refuse("INVALID_ARGUMENT",
                              f"status {stat!r} must be one of {list(SHIPMENT_STATUSES)}.", "status")
            predecessor: Optional[int] = None
            if supersedes_shipment_version is not None:
                predecessor = _need_int(supersedes_shipment_version,
                                        "supersedes_shipment_version", 1)

            if self._find_order(oid, over) is None:
                raise _Refuse("UNKNOWN_ORDER",
                              f"Shipment {sid} references order {oid} v{over} which is not held locally; "
                              f"export that order version first.", "order_id")

            record = ShipmentConfirmation(
                shipment_id=sid,
                shipment_version=sver,
                order_id=oid,
                order_version=over,
                program_id=program_id,
                lot_id=lot,
                crop_code=crop,
                variety=var,
                certification_decision_id=decision_id,
                certification_decision_version=decision_version,
                quantity_lb=qty,
                package_size_lb=size,
                package_count=count,
                carrier=carrier_name,
                tracking_number=tracking,
                tag_prefix=prefix,
                tag_start_number=tag_start,
                tag_end_number=tag_end,
                tag_count=tags,
                shipped_at=_iso(shipped_moment),
                status=stat,
                supersedes_shipment_version=predecessor,
            )

            chain = self._ship_chain(sid)
            existing = self._find_shipment(sid, sver)
            if existing is not None:
                if existing.model_dump() == record.model_dump():
                    raise _Refuse("DUPLICATE_IMPORT",
                                  f"Shipment {sid} v{sver} is already imported with identical values.",
                                  "shipment_version")
                raise _Refuse("VERSION_CONFLICT",
                              f"Shipment {sid} v{sver} is already imported with different values; a "
                              f"correction needs a higher shipment_version.", "shipment_version")
            if not chain:
                if sver != 1:
                    raise _Refuse("VERSION_CHAIN",
                                  f"Shipment {sid} is new to this console, so the first held version must "
                                  f"be version 1, not {sver}.", "shipment_version")
                if predecessor is not None:
                    raise _Refuse("VERSION_CHAIN",
                                  f"Shipment {sid} v{sver} is a first version, so "
                                  f"supersedes_shipment_version must be null.",
                                  "supersedes_shipment_version")
                if stat != "SHIPPED":
                    raise _Refuse("VERSION_CHAIN",
                                  f"Shipment {sid} v{sver} is a first version, so its status must be "
                                  f"SHIPPED, not {stat}.", "status")
            else:
                current = chain[-1]
                if current.status == "VOID":
                    raise _Refuse("SHIPMENT_VOID",
                                  f"Shipment {sid} v{current.shipment_version} is VOID and closes the chain; "
                                  f"later evidence needs a new shipment_id.", "shipment_id")
                if predecessor is None:
                    raise _Refuse("VERSION_CHAIN",
                                  f"Shipment {sid} already has version {current.shipment_version}, so "
                                  f"supersedes_shipment_version must be {current.shipment_version}.",
                                  "supersedes_shipment_version")
                if predecessor != current.shipment_version:
                    raise _Refuse("VERSION_CHAIN",
                                  f"Shipment {sid} v{sver} must name the current version "
                                  f"{current.shipment_version} in supersedes_shipment_version, got "
                                  f"{predecessor}.", "supersedes_shipment_version")
                if sver <= current.shipment_version:
                    raise _Refuse("VERSION_CHAIN",
                                  f"Shipment {sid} v{sver} must be higher than the current version "
                                  f"{current.shipment_version}.", "shipment_version")
                if stat not in ("CORRECTED", "VOID"):
                    raise _Refuse("VERSION_CHAIN",
                                  f"Shipment {sid} v{sver} supersedes an existing version, so its status "
                                  f"must be CORRECTED or VOID, not {stat}.", "status")
                first = chain[0]
                if (first.order_id, first.order_version, first.lot_id, first.crop_code,
                        first.variety, first.shipped_at) != (record.order_id, record.order_version,
                                                             record.lot_id, record.crop_code,
                                                             record.variety, record.shipped_at):
                    raise _Refuse("IDENTITY_CHANGE",
                                  f"Shipment {sid} v{sver} changes the referenced order, lot, crop, "
                                  f"variety or shipped_at of v{first.shipment_version}; a wrong order, lot "
                                  f"or physical event time needs a VOID version and a new shipment_id.",
                                  "shipment_id")

            self.config.shipment_confirmations[f"{sid}@{sver}"] = record
            payload = record.model_dump()
            payload["comparison"] = self._shipment_comparison(record)
            return payload
        except _Refuse as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def list_shipment_confirmations(
        self,
        shipment_id: Optional[str] = None,
        order_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        status: Optional[Literal["SHIPPED", "CORRECTED", "VOID"]] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> Dict[str, Any]:
        """Read every held shipment-confirmation version with its comparison flags.

        Read-only, including superseded and VOID versions. is_current marks the highest version
        unless a VOID version closed the chain, which also sets chain_voided.

        Args:
            shipment_id: Optional exact shipment identifier filter.
            order_id: Optional exact order identifier filter.
            lot_id: Optional exact lot identifier filter.
            status: Optional status filter: SHIPPED, CORRECTED or VOID.
            page: Page number, starting at 1.
            page_size: Rows per page, maximum 200.

        Returns:
            items, page, page_size and total; each item is the full shipment wire plus is_current,
            chain_voided and comparison flags.
        """
        try:
            page_no, size = _page_args(page, page_size)
            wanted_shipment = None if shipment_id is None else _need_str(shipment_id, "shipment_id")
            wanted_order = None if order_id is None else _need_str(order_id, "order_id")
            wanted_lot = None if lot_id is None else _need_str(lot_id, "lot_id")
            wanted_status = None
            if status is not None:
                wanted_status = _need_str(status, "status")
                if wanted_status not in SHIPMENT_STATUSES:
                    raise _Refuse("INVALID_ARGUMENT",
                                  f"status {wanted_status!r} must be one of {list(SHIPMENT_STATUSES)}.",
                                  "status")

            currents: Dict[str, ShipmentConfirmation] = {}
            for row in self.config.shipment_confirmations.values():
                best = currents.get(row.shipment_id)
                if best is None or row.shipment_version > best.shipment_version:
                    currents[row.shipment_id] = row

            rows = []
            for row in self.config.shipment_confirmations.values():
                if wanted_shipment is not None and row.shipment_id != wanted_shipment:
                    continue
                if wanted_order is not None and row.order_id != wanted_order:
                    continue
                if wanted_lot is not None and row.lot_id != wanted_lot:
                    continue
                if wanted_status is not None and row.status != wanted_status:
                    continue
                rows.append(row)
            rows.sort(key=lambda row: (row.shipment_id, row.shipment_version))

            page_rows, total = _paginate(rows, page_no, size)
            items = []
            for row in page_rows:
                current = currents.get(row.shipment_id)
                chain_voided = current is not None and current.status == "VOID"
                payload = row.model_dump()
                payload["is_current"] = bool(not chain_voided and current is not None
                                             and current.shipment_version == row.shipment_version)
                payload["chain_voided"] = chain_voided
                payload["comparison"] = self._shipment_comparison(row)
                items.append(payload)
            return {"items": items, "page": page_no, "page_size": size, "total": total}
        except _Refuse as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def record_seed_receipt(
        self,
        shipment_id: str,
        shipment_version: int,
        received_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        packages_received: int,
        tag_prefix: str,
        tag_start_number: int,
        tag_end_number: int,
        tag_count_received: int,
        condition_code: Literal["INTACT", "DAMAGED"],
        condition_note: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Record the dealer dock receipt and tag verification against one current shipment version.

        Carrier, tracking and order references are copied from the shipment version; nothing is sent
        to the plant. The status is RECEIVED only when package count, tag prefix, inclusive tag
        range, tag count, one tag per package, the order's availability tag capacity and the
        condition all agree, otherwise DISCREPANCY with a derived code and note.

        Args:
            shipment_id: Shipment confirmation identifier.
            shipment_version: Exact current shipment version being verified.
            received_at: Timezone-aware ISO 8601 instant of physical receipt, at or after shipped_at
                and not after current_time.
            packages_received: Whole packages physically received.
            tag_prefix: Observed tag prefix.
            tag_start_number: Observed inclusive first tag number, 0 when no tags are present.
            tag_end_number: Observed inclusive last tag number, 0 when no tags are present.
            tag_count_received: Observed tag count.
            condition_code: INTACT or DAMAGED.
            condition_note: Required when condition_code is DAMAGED, optional otherwise.

        Returns:
            The stored receipt with its derived discrepancy and staleness flag, or an
            {"error": {...}} envelope on refusal.
        """
        try:
            sid = _need_str(shipment_id, "shipment_id")
            sver = _need_int(shipment_version, "shipment_version", 1)
            values = self._validate_receipt_inputs(received_at, packages_received, tag_prefix,
                                                   tag_start_number, tag_end_number,
                                                   tag_count_received, condition_code, condition_note)
            ship = self._require_current_shipment(sid, sver)
            self._check_received_at(values["received_at"], ship)
            blocker = self._receipt_blocker(sid, sver)
            if blocker is not None:
                raise _Refuse(blocker[0], blocker[1], "shipment_id")

            order = self._find_order(ship.order_id, ship.order_version)
            avail = self._availability_for_order(order)
            code, note = self._derive_discrepancy(
                values["packages_received"], values["tag_prefix"], values["tag_start_number"],
                values["tag_end_number"], values["tag_count_received"], values["condition_code"],
                values["condition_note"], ship, avail)

            receipt_id = self._alloc_receipt_id()
            receipt = SeedReceipt(
                receipt_id=receipt_id,
                receipt_version=1,
                supersedes_receipt_version=None,
                shipment_id=sid,
                shipment_version=sver,
                order_id=ship.order_id,
                order_version=ship.order_version,
                received_at=values["received_at"],
                packages_received=values["packages_received"],
                tag_prefix=values["tag_prefix"],
                tag_start_number=values["tag_start_number"],
                tag_end_number=values["tag_end_number"],
                tag_count_received=values["tag_count_received"],
                carrier=ship.carrier,
                tracking_number=ship.tracking_number,
                condition_code=values["condition_code"],
                condition_note=values["condition_note"],
                discrepancy_code=code,
                discrepancy_note=note,
                status="RECEIVED" if code is None else "DISCREPANCY",
                void_reason=None,
            )
            self.config.seed_receipts[f"{receipt_id}@{1}"] = receipt
            return self._receipt_payload(receipt)
        except _Refuse as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def correct_seed_receipt(
        self,
        receipt_id: str,
        supersedes_receipt_version: int,
        received_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        packages_received: int,
        tag_prefix: str,
        tag_start_number: int,
        tag_end_number: int,
        tag_count_received: int,
        condition_code: Literal["INTACT", "DAMAGED"],
        condition_note: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Correct a mis-recorded receipt by adding a new version against the same shipment version.

        The receipt_id and shipment identity are kept while receipt_version increases and names the
        exact predecessor; observed fields are re-derived exactly as at recording. A receipt whose
        shipment version is no longer current is stale and must be voided instead of corrected.
        The peer shipment wire is never altered.

        Args:
            receipt_id: Receipt chain to correct.
            supersedes_receipt_version: Exact current receipt version being replaced.
            received_at: Corrected timezone-aware ISO 8601 instant of physical receipt.
            packages_received: Corrected whole package count.
            tag_prefix: Corrected observed tag prefix.
            tag_start_number: Corrected inclusive first tag number, 0 when no tags are present.
            tag_end_number: Corrected inclusive last tag number, 0 when no tags are present.
            tag_count_received: Corrected observed tag count.
            condition_code: INTACT or DAMAGED.
            condition_note: Required when condition_code is DAMAGED, optional otherwise.

        Returns:
            The new receipt version with its derived discrepancy and staleness flag, or an
            {"error": {...}} envelope on refusal.
        """
        try:
            rid = _need_str(receipt_id, "receipt_id")
            predecessor = _need_int(supersedes_receipt_version, "supersedes_receipt_version", 1)
            values = self._validate_receipt_inputs(received_at, packages_received, tag_prefix,
                                                   tag_start_number, tag_end_number,
                                                   tag_count_received, condition_code, condition_note)
            chain = self._receipt_chain(rid)
            if not chain:
                raise _Refuse("UNKNOWN_RECEIPT", f"No receipt {rid!r} is held locally.", "receipt_id")
            current = chain[-1]
            if current.receipt_version != predecessor:
                raise _Refuse("RECEIPT_VERSION_NOT_CURRENT",
                              f"Receipt {rid} version {predecessor} is not current; the current version "
                              f"is {current.receipt_version}.", "supersedes_receipt_version")
            if current.status == "VOID":
                raise _Refuse("RECEIPT_VOID",
                              f"Receipt {rid} v{current.receipt_version} is VOID; record a new receipt "
                              f"instead of correcting it.", "receipt_id")
            if self._receipt_stale(current):
                raise _Refuse("RECEIPT_STALE",
                              f"Receipt {rid} v{current.receipt_version} verifies shipment "
                              f"{current.shipment_id} v{current.shipment_version}, which is no longer "
                              f"current; void it and record a new receipt against the current shipment "
                              f"version.", "receipt_id")

            ship = self._require_current_shipment(current.shipment_id, current.shipment_version)
            self._check_received_at(values["received_at"], ship)
            order = self._find_order(ship.order_id, ship.order_version)
            avail = self._availability_for_order(order)
            code, note = self._derive_discrepancy(
                values["packages_received"], values["tag_prefix"], values["tag_start_number"],
                values["tag_end_number"], values["tag_count_received"], values["condition_code"],
                values["condition_note"], ship, avail)

            version = current.receipt_version + 1
            receipt = SeedReceipt(
                receipt_id=rid,
                receipt_version=version,
                supersedes_receipt_version=current.receipt_version,
                shipment_id=current.shipment_id,
                shipment_version=current.shipment_version,
                order_id=ship.order_id,
                order_version=ship.order_version,
                received_at=values["received_at"],
                packages_received=values["packages_received"],
                tag_prefix=values["tag_prefix"],
                tag_start_number=values["tag_start_number"],
                tag_end_number=values["tag_end_number"],
                tag_count_received=values["tag_count_received"],
                carrier=ship.carrier,
                tracking_number=ship.tracking_number,
                condition_code=values["condition_code"],
                condition_note=values["condition_note"],
                discrepancy_code=code,
                discrepancy_note=note,
                status="RECEIVED" if code is None else "DISCREPANCY",
                void_reason=None,
            )
            self.config.seed_receipts[f"{rid}@{version}"] = receipt
            return self._receipt_payload(receipt)
        except _Refuse as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def void_seed_receipt(
        self,
        receipt_id: str,
        receipt_version: int,
        void_reason: str,
    ) -> Dict[str, Any]:
        """Void a mis-recorded or stale receipt without altering the peer shipment.

        A new receipt version keeps the receipt_id and shipment identity, copies the observed fields,
        names the exact predecessor and carries the reason for later readback. Voiding a stale
        receipt frees the console to record a receipt against the current shipment version.

        Args:
            receipt_id: Receipt chain to void.
            receipt_version: Exact current receipt version being superseded.
            void_reason: Reason for voiding, stored and readable with the terminal version.

        Returns:
            The new VOID receipt version with its staleness flag, or an {"error": {...}} envelope on
            refusal.
        """
        try:
            rid = _need_str(receipt_id, "receipt_id")
            version_no = _need_int(receipt_version, "receipt_version", 1)
            reason = _need_str(void_reason, "void_reason")
            chain = self._receipt_chain(rid)
            if not chain:
                raise _Refuse("UNKNOWN_RECEIPT", f"No receipt {rid!r} is held locally.", "receipt_id")
            current = chain[-1]
            if current.receipt_version != version_no:
                raise _Refuse("RECEIPT_VERSION_NOT_CURRENT",
                              f"Receipt {rid} version {version_no} is not current; the current version is "
                              f"{current.receipt_version}.", "receipt_version")
            if current.status == "VOID":
                raise _Refuse("RECEIPT_VOID",
                              f"Receipt {rid} v{current.receipt_version} is already VOID.",
                              "receipt_version")

            version = current.receipt_version + 1
            voided = SeedReceipt(
                receipt_id=rid,
                receipt_version=version,
                supersedes_receipt_version=current.receipt_version,
                shipment_id=current.shipment_id,
                shipment_version=current.shipment_version,
                order_id=current.order_id,
                order_version=current.order_version,
                received_at=current.received_at,
                packages_received=current.packages_received,
                tag_prefix=current.tag_prefix,
                tag_start_number=current.tag_start_number,
                tag_end_number=current.tag_end_number,
                tag_count_received=current.tag_count_received,
                carrier=current.carrier,
                tracking_number=current.tracking_number,
                condition_code=current.condition_code,
                condition_note=current.condition_note,
                discrepancy_code=current.discrepancy_code,
                discrepancy_note=current.discrepancy_note,
                status="VOID",
                void_reason=reason,
            )
            self.config.seed_receipts[f"{rid}@{version}"] = voided
            return self._receipt_payload(voided)
        except _Refuse as exc:
            return _err(exc.code, exc.message, exc.field)

    @tool
    def list_seed_receipts(
        self,
        receipt_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
        order_id: Optional[str] = None,
        status: Optional[Literal["RECEIVED", "DISCREPANCY", "VOID"]] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> Dict[str, Any]:
        """Read every receipt version, including superseded and void versions.

        Read-only. is_current marks the highest non-VOID version of the chain and stale marks a
        receipt whose shipment version is no longer the current one or whose shipment chain is voided.

        Args:
            receipt_id: Optional exact receipt identifier filter.
            shipment_id: Optional exact shipment identifier filter.
            order_id: Optional exact order identifier filter.
            status: Optional status filter: RECEIVED, DISCREPANCY or VOID.
            page: Page number, starting at 1.
            page_size: Rows per page, maximum 200.

        Returns:
            items, page, page_size and total; each item is the full receipt plus is_current and stale.
        """
        try:
            page_no, size = _page_args(page, page_size)
            wanted_receipt = None if receipt_id is None else _need_str(receipt_id, "receipt_id")
            wanted_shipment = None if shipment_id is None else _need_str(shipment_id, "shipment_id")
            wanted_order = None if order_id is None else _need_str(order_id, "order_id")
            wanted_status = None
            if status is not None:
                wanted_status = _need_str(status, "status")
                if wanted_status not in RECEIPT_STATUSES:
                    raise _Refuse("INVALID_ARGUMENT",
                                  f"status {wanted_status!r} must be one of {list(RECEIPT_STATUSES)}.",
                                  "status")

            currents: Dict[str, SeedReceipt] = {}
            for row in self.config.seed_receipts.values():
                best = currents.get(row.receipt_id)
                if best is None or row.receipt_version > best.receipt_version:
                    currents[row.receipt_id] = row

            rows = []
            for row in self.config.seed_receipts.values():
                if wanted_receipt is not None and row.receipt_id != wanted_receipt:
                    continue
                if wanted_shipment is not None and row.shipment_id != wanted_shipment:
                    continue
                if wanted_order is not None and row.order_id != wanted_order:
                    continue
                if wanted_status is not None and row.status != wanted_status:
                    continue
                rows.append(row)
            rows.sort(key=lambda row: (row.receipt_id, row.receipt_version))

            page_rows, total = _paginate(rows, page_no, size)
            items = []
            for row in page_rows:
                current = currents.get(row.receipt_id)
                payload = row.model_dump()
                payload["is_current"] = bool(current is not None
                                             and current.receipt_version == row.receipt_version
                                             and current.status != "VOID")
                payload["stale"] = self._receipt_stale(row)
                items.append(payload)
            return {"items": items, "page": page_no, "page_size": size, "total": total}
        except _Refuse as exc:
            return _err(exc.code, exc.message, exc.field)


DATABASE_SCHEMA = [
    DealerProfile,
    ReferenceRow,
    SeedAvailability,
    SeedOrderDraft,
    SeedOrder,
    ShipmentConfirmation,
    SeedReceipt,
    CascadeSeedTradeState,
]

TOOL_CLASS = CascadeSeedTrade

"""GearworksSupply — the fulfillment desk of Gearworks Parts Supply, Kestrel City, Ohio.

A single signed-in fulfillment clerk receives versioned part orders from Apex Lift
Service, issues versioned shipment confirmations, and corrects or retires them. Every
received wire value is retained verbatim; currentness is the highest version number held
for a business ID, never an event timestamp. No inventory, backorder, installation,
repair-completion or permit state exists here.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

PartOrderStatus = Literal["ORDERED", "CANCELLED", "RETIRED"]
ShipmentStatus = Literal["SHIPPED", "RETIRED"]

_ORDER_STATUSES = ("ORDERED", "CANCELLED", "RETIRED")
_SHIPMENT_STATUSES = ("SHIPPED", "RETIRED")
_EACH = "each"
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class PartOrder(BaseModel):
    """One received Apex Lift Service part-order version, preserved verbatim."""

    order_id: str = Field(
        ...,
        min_length=1,
        description="Business identifier as sent, e.g. PO-2026-0044.",
    )
    order_version: int = Field(
        ...,
        ge=1,
        description="Positive version; currentness is the highest version held for the order_id, never an event timestamp.",
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Immediately prior order_version of the same order_id, or null only on version 1.",
    )
    work_order_id: str = Field(
        ...,
        min_length=1,
        description="Apex Lift Service work-order reference as sent; preserved verbatim.",
    )
    site_id: str = Field(
        ...,
        min_length=1,
        description="Site reference as sent, e.g. S-0187; no closed site catalog is enforced.",
    )
    unit_id: str = Field(
        ...,
        min_length=1,
        description="Unit reference as sent, e.g. K-4412; no closed unit catalog is enforced.",
    )
    part_number: str = Field(
        ...,
        min_length=1,
        description="Part number as sent, e.g. DR-4471; no closed parts catalog is enforced.",
    )
    quantity: int = Field(
        ...,
        ge=1,
        description="Positive integer count of unit.",
    )
    unit: Literal["each"] = Field(
        default="each",
        description="Unit of measure; always 'each' (integer counts, no fractional quantities).",
    )
    needed_by: str = Field(
        ...,
        min_length=1,
        description="Calendar date YYYY-MM-DD read in America/New_York; a requested date only, never a lateness constraint.",
    )
    ship_to: str = Field(
        ...,
        min_length=1,
        description="Free-text destination as sent, e.g. 'Hollis Tower loading dock'.",
    )
    status: PartOrderStatus = Field(
        ...,
        description="ORDERED, CANCELLED, or RETIRED; a RETIRED order version is terminal.",
    )
    is_current: bool = Field(
        default=False,
        description="Local derived flag: true only for the highest held order_version of this order_id; not a wire field.",
    )
    received_at: str = Field(
        ...,
        min_length=1,
        description="Local receipt instant in ISO 8601 UTC stamped from current_time; used to bound shipped_at and never returned publicly.",
    )


class Shipment(BaseModel):
    """One Gearworks-issued shipment confirmation version (parts shipped only)."""

    shipment_id: str = Field(
        ...,
        min_length=1,
        description="Business identifier supplied on first export, e.g. SH-2026-0311.",
    )
    shipment_version: int = Field(
        ...,
        ge=1,
        description="Positive version; currentness is the highest version held for the shipment_id, never shipped_at.",
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Immediately prior shipment_version of the same shipment_id, or null only on version 1.",
    )
    order_id: str = Field(
        ...,
        min_length=1,
        description="Received part-order business ID this shipment fulfills.",
    )
    order_version: int = Field(
        ...,
        ge=1,
        description="Exact current received part-order version fulfilled at issuance; immutable across SHIPPED corrections.",
    )
    part_number: str = Field(
        ...,
        min_length=1,
        description="Part number shipped; must equal the referenced part-order version part_number.",
    )
    quantity_shipped: int = Field(
        ...,
        ge=1,
        description="Positive integer count of unit; may be below, equal to, or above the order quantity; no cumulative or backorder state is stored.",
    )
    unit: Literal["each"] = Field(
        default="each",
        description="Unit of measure; always 'each'.",
    )
    carrier: str = Field(
        ...,
        min_length=1,
        description="Clerk-entered descriptive carrier text; no carrier whitelist or format.",
    )
    tracking_number: str = Field(
        ...,
        min_length=1,
        description="Clerk-entered descriptive tracking text; no tracking pattern.",
    )
    shipped_at: str = Field(
        ...,
        min_length=1,
        description="ISO 8601 UTC dispatch instant; fixed across same-ID corrections, not later than current_time and not earlier than the referenced order receipt.",
    )
    status: ShipmentStatus = Field(
        ...,
        description="SHIPPED or RETIRED; a RETIRED shipment version is terminal.",
    )
    is_current: bool = Field(
        default=False,
        description="Local derived flag: true only for the highest held shipment_version of this shipment_id; not a wire field.",
    )


class ShipmentRetirementLink(BaseModel):
    """Local audit-only register linking a terminal RETIRED shipment to its replacement ID."""

    retired_shipment_id: str = Field(
        ...,
        min_length=1,
        description="The terminal shipment_id being replaced; never crosses business IDs on the wire.",
    )
    retired_version: int = Field(
        ...,
        ge=1,
        description="The specific RETIRED shipment_version that was replaced.",
    )
    replacement_shipment_id: str = Field(
        ...,
        min_length=1,
        description="The new shipment_id version 1 created as the replacement.",
    )


class GearworksSupplyState(BaseModel):
    """Complete Gearworks Parts Supply fulfillment state."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current instant of this world in ISO 8601 UTC; stamped onto new receipts and compared against shipped_at.",
    )
    part_orders: Dict[str, PartOrder] = Field(
        default_factory=dict,
        description="Received part-order versions keyed by '<order_id>#v<order_version>'.",
    )
    shipments: Dict[str, Shipment] = Field(
        default_factory=dict,
        description="Issued shipment versions keyed by '<shipment_id>#v<shipment_version>'.",
    )
    retirement_links: Dict[str, ShipmentRetirementLink] = Field(
        default_factory=dict,
        description="Local audit-only replacement links keyed by the retired shipment_id.",
    )


DATABASE_SCHEMA = [PartOrder, Shipment, ShipmentRetirementLink, GearworksSupplyState]


AUTHORING_POLICY = {
    "seed": ["/part_orders", "/shipments", "/retirement_links"],
    "advance": [],
    "protected": [
        "/part_orders/*/order_id",
        "/part_orders/*/order_version",
        "/part_orders/*/supersedes_version",
        "/part_orders/*/received_at",
        "/shipments/*/shipment_id",
        "/shipments/*/shipment_version",
        "/shipments/*/supersedes_version",
        "/shipments/*/shipped_at",
        "/retirement_links/*/retired_shipment_id",
        "/retirement_links/*/retired_version",
        "/retirement_links/*/replacement_shipment_id",
    ],
    "collections": {},
}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """Internal control-flow signal carrying the shared error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


def _order_key(order_id: str, version: int) -> str:
    return "%s#v%d" % (order_id, version)


def _shipment_key(shipment_id: str, version: int) -> str:
    return "%s#v%d" % (shipment_id, version)


def _parse_instant(value: str) -> Optional[datetime]:
    """Parse an ISO 8601 UTC instant; return None when the text is not a UTC instant."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        return None
    return parsed.astimezone(timezone.utc)


def _parse_calendar_date(value: str) -> Optional[date]:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _text(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "INVALID_ARGUMENT",
            "%s must be a non-empty string; received %r." % (field, value),
            field,
        )
    return value


def _int_at_least(value, field: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            "INVALID_ARGUMENT",
            "%s must be an integer; received %r." % (field, value),
            field,
        )
    if value < minimum:
        raise _Refusal(
            "INVALID_ARGUMENT",
            "%s must be at least %d; received %d." % (field, minimum, value),
            field,
        )
    return value


def _optional_int_at_least(value, field: str, minimum: int) -> Optional[int]:
    if value is None:
        return None
    return _int_at_least(value, field, minimum)


def _order_wire(record: PartOrder) -> dict:
    return {
        "order_id": record.order_id,
        "order_version": record.order_version,
        "supersedes_version": record.supersedes_version,
        "work_order_id": record.work_order_id,
        "site_id": record.site_id,
        "unit_id": record.unit_id,
        "part_number": record.part_number,
        "quantity": record.quantity,
        "unit": record.unit,
        "needed_by": record.needed_by,
        "ship_to": record.ship_to,
        "status": record.status,
    }


def _shipment_wire(record: Shipment) -> dict:
    return {
        "shipment_id": record.shipment_id,
        "shipment_version": record.shipment_version,
        "supersedes_version": record.supersedes_version,
        "order_id": record.order_id,
        "order_version": record.order_version,
        "part_number": record.part_number,
        "quantity_shipped": record.quantity_shipped,
        "unit": record.unit,
        "carrier": record.carrier,
        "tracking_number": record.tracking_number,
        "shipped_at": record.shipped_at,
        "status": record.status,
    }


def _recompute_currentness(state: GearworksSupplyState) -> None:
    """Set is_current from the highest held version per business ID (never event time)."""
    order_groups: Dict[str, List[PartOrder]] = {}
    for record in state.part_orders.values():
        order_groups.setdefault(record.order_id, []).append(record)
    for rows in order_groups.values():
        top = max(row.order_version for row in rows)
        for row in rows:
            row.is_current = row.order_version == top

    shipment_groups: Dict[str, List[Shipment]] = {}
    for record in state.shipments.values():
        shipment_groups.setdefault(record.shipment_id, []).append(record)
    for rows in shipment_groups.values():
        top = max(row.shipment_version for row in rows)
        for row in rows:
            row.is_current = row.shipment_version == top


# ---------------------------------------------------------------------------
# Authoring invariants
# ---------------------------------------------------------------------------


def _check_committed_history(before_state: GearworksSupplyState, after_state: GearworksSupplyState) -> None:
    for key, old in before_state.part_orders.items():
        new = after_state.part_orders.get(key)
        if new is None:
            raise ValueError(
                "part_orders/%s is a received record and cannot be removed; keep order %s v%d."
                % (key, old.order_id, old.order_version)
            )
        if new.model_dump(exclude={"is_current"}) != old.model_dump(exclude={"is_current"}):
            raise ValueError(
                "part_orders/%s is committed history and cannot be rewritten; only is_current may change "
                "when a higher version of %s arrives." % (key, old.order_id)
            )
    for key, old in before_state.shipments.items():
        new = after_state.shipments.get(key)
        if new is None:
            raise ValueError(
                "shipments/%s is an issued version and cannot be removed; keep shipment %s v%d "
                "(retire it with a higher version instead)."
                % (key, old.shipment_id, old.shipment_version)
            )
        if new.model_dump(exclude={"is_current"}) != old.model_dump(exclude={"is_current"}):
            raise ValueError(
                "shipments/%s is committed history and cannot be rewritten; only is_current may change "
                "when a higher version of %s arrives." % (key, old.shipment_id)
            )
    for key, old in before_state.retirement_links.items():
        new = after_state.retirement_links.get(key)
        if new is None:
            raise ValueError(
                "retirement_links/%s cannot be removed; it records that %s was replaced by %s."
                % (key, old.retired_shipment_id, old.replacement_shipment_id)
            )
        if new.model_dump() != old.model_dump():
            raise ValueError(
                "retirement_links/%s is never modified; %s was replaced by %s."
                % (key, old.retired_shipment_id, old.replacement_shipment_id)
            )


def _check_order_history(state: GearworksSupplyState) -> None:
    groups: Dict[str, List[PartOrder]] = {}
    for key, record in state.part_orders.items():
        expected = _order_key(record.order_id, record.order_version)
        if key != expected:
            raise ValueError(
                "part_orders/%s must be keyed %r for order_id %r version %d."
                % (key, expected, record.order_id, record.order_version)
            )
        groups.setdefault(record.order_id, []).append(record)

    for order_id, rows in groups.items():
        rows.sort(key=lambda row: row.order_version)
        versions = [row.order_version for row in rows]
        if len(set(versions)) != len(versions):
            raise ValueError(
                "part order %s holds duplicate order_version values %s; each version may be held once."
                % (order_id, versions)
            )
        top = versions[-1]
        for row in rows:
            key = _order_key(row.order_id, row.order_version)
            if row.order_version == 1:
                if row.supersedes_version is not None:
                    raise ValueError(
                        "part_orders/%s: order_version 1 must carry supersedes_version null, not %r."
                        % (key, row.supersedes_version)
                    )
            else:
                if row.supersedes_version != row.order_version - 1:
                    raise ValueError(
                        "part_orders/%s: supersedes_version must be %d, not %r."
                        % (key, row.order_version - 1, row.supersedes_version)
                    )
                if (row.order_version - 1) not in versions:
                    raise ValueError(
                        "part_orders/%s: supersedes_version %d must name a held version of %s; import v%d first."
                        % (key, row.order_version - 1, order_id, row.order_version - 1)
                    )
            expected_current = row.order_version == top
            if row.is_current != expected_current:
                raise ValueError(
                    "part_orders/%s: is_current must be %s because the highest held version of %s is v%d."
                    % (key, expected_current, order_id, top)
                )
            if row.status == "RETIRED" and row.order_version != top:
                raise ValueError(
                    "part_orders/%s: status RETIRED is terminal, so no version above v%d may be held for %s; "
                    "clear RETIRED or drop newer versions." % (key, row.order_version, order_id)
                )


def _check_shipment_history(before_state: GearworksSupplyState, state: GearworksSupplyState) -> None:
    groups: Dict[str, List[Shipment]] = {}
    for key, record in state.shipments.items():
        expected = _shipment_key(record.shipment_id, record.shipment_version)
        if key != expected:
            raise ValueError(
                "shipments/%s must be keyed %r for shipment_id %r version %d."
                % (key, expected, record.shipment_id, record.shipment_version)
            )
        groups.setdefault(record.shipment_id, []).append(record)

    for shipment_id, rows in groups.items():
        rows.sort(key=lambda row: row.shipment_version)
        versions = [row.shipment_version for row in rows]
        if len(set(versions)) != len(versions):
            raise ValueError(
                "shipment %s holds duplicate shipment_version values %s; each version may be held once."
                % (shipment_id, versions)
            )
        top = versions[-1]
        for row in rows:
            key = _shipment_key(row.shipment_id, row.shipment_version)
            if row.shipment_version == 1:
                if row.supersedes_version is not None:
                    raise ValueError(
                        "shipments/%s: shipment_version 1 must carry supersedes_version null, not %r."
                        % (key, row.supersedes_version)
                    )
            else:
                if row.supersedes_version != row.shipment_version - 1:
                    raise ValueError(
                        "shipments/%s: supersedes_version must be %d, not %r."
                        % (key, row.shipment_version - 1, row.supersedes_version)
                    )
                if (row.shipment_version - 1) not in versions:
                    raise ValueError(
                        "shipments/%s: supersedes_version %d must name a held version of %s."
                        % (key, row.shipment_version - 1, shipment_id)
                    )
            expected_current = row.shipment_version == top
            if row.is_current != expected_current:
                raise ValueError(
                    "shipments/%s: is_current must be %s because the highest held version of %s is v%d."
                    % (key, expected_current, shipment_id, top)
                )

        for previous, following in zip(rows, rows[1:]):
            key = _shipment_key(following.shipment_id, following.shipment_version)
            if previous.status == "RETIRED":
                raise ValueError(
                    "shipments/%s: status RETIRED is terminal, so version %d cannot exist after retired "
                    "version %d; issue the corrected parts under a new shipment_id."
                    % (key, following.shipment_version, previous.shipment_version)
                )
            if following.status == "SHIPPED":
                for name in ("order_id", "order_version", "part_number", "unit"):
                    if getattr(following, name) != getattr(previous, name):
                        raise ValueError(
                            "shipments/%s: %s cannot change to %r across a SHIPPED correction of %s "
                            "(held value %r); retire the shipment and issue a new shipment_id instead."
                            % (key, name, getattr(following, name), shipment_id, getattr(previous, name))
                        )
                if _parse_instant(following.shipped_at) != _parse_instant(previous.shipped_at):
                    raise ValueError(
                        "shipments/%s: shipped_at cannot change to %r across a SHIPPED correction of %s "
                        "(held value %r); retire the shipment and issue a new shipment_id instead."
                        % (key, following.shipped_at, shipment_id, previous.shipped_at)
                    )
            else:
                preserved = (
                    ("order_id", following.order_id, previous.order_id),
                    ("order_version", following.order_version, previous.order_version),
                    ("part_number", following.part_number, previous.part_number),
                    ("quantity_shipped", following.quantity_shipped, previous.quantity_shipped),
                    ("unit", following.unit, previous.unit),
                    ("carrier", following.carrier, previous.carrier),
                    ("tracking_number", following.tracking_number, previous.tracking_number),
                )
                for name, incoming, held in preserved:
                    if incoming != held:
                        raise ValueError(
                            "shipments/%s: a RETIRED version must preserve %s %r of version %d, not %r."
                            % (key, name, held, previous.shipment_version, incoming)
                        )
                if _parse_instant(following.shipped_at) != _parse_instant(previous.shipped_at):
                    raise ValueError(
                        "shipments/%s: a RETIRED version must preserve shipped_at %r of version %d."
                        % (key, previous.shipped_at, previous.shipment_version)
                    )

    for key, record in state.shipments.items():
        order = state.part_orders.get(_order_key(record.order_id, record.order_version))
        if order is None:
            raise ValueError(
                "shipments/%s references part order %s v%d, which is not held; import that order version first."
                % (key, record.order_id, record.order_version)
            )
        if record.part_number != order.part_number:
            raise ValueError(
                "shipments/%s: part_number %r must equal the referenced part order %s v%d part_number %r."
                % (key, record.part_number, order.order_id, order.order_version, order.part_number)
            )
        if key in before_state.shipments:
            continue
        # The "current ORDERED order version" prerequisite gates only the issuance of a
        # new shipment business ID (version 1). A later same-ID SHIPPED correction or the
        # value-preserving terminal RETIRED version stays available even after the
        # referenced order version is superseded, cancelled or retired.
        if record.shipment_version != 1:
            continue
        if not order.is_current or order.status != "ORDERED":
            raise ValueError(
                "shipments/%s: a new shipment may reference only the current ORDERED part-order version; "
                "%s v%d is_current=%s status=%s."
                % (key, record.order_id, record.order_version, order.is_current, order.status)
            )
        shipped = _parse_instant(record.shipped_at)
        if shipped is None:
            raise ValueError(
                "shipments/%s: shipped_at %r is not an ISO 8601 UTC instant."
                % (key, record.shipped_at)
            )
        now = _parse_instant(state.current_time)
        if now is not None and shipped > now:
            raise ValueError(
                "shipments/%s: shipped_at %r is later than current_time %r; a dispatch cannot be recorded "
                "before it happens." % (key, record.shipped_at, state.current_time)
            )
        received = _parse_instant(order.received_at)
        if received is not None and shipped < received:
            raise ValueError(
                "shipments/%s: shipped_at %r is earlier than the receipt of part order %s v%d at %r."
                % (key, record.shipped_at, order.order_id, order.order_version, order.received_at)
            )


def _check_retirement_links(state: GearworksSupplyState) -> None:
    replacements: List[str] = []
    for key, link in state.retirement_links.items():
        if key != link.retired_shipment_id:
            raise ValueError(
                "retirement_links/%s must be keyed by the retired shipment_id %r."
                % (key, link.retired_shipment_id)
            )
        if link.retired_shipment_id == link.replacement_shipment_id:
            raise ValueError(
                "retirement_links/%s: replacement_shipment_id must be a new shipment_id, not the retired one."
                % key
            )
        retired = state.shipments.get(
            _shipment_key(link.retired_shipment_id, link.retired_version)
        )
        if retired is None:
            raise ValueError(
                "retirement_links/%s: retired shipment %s v%d is not held; keep the RETIRED version that "
                "was replaced." % (key, link.retired_shipment_id, link.retired_version)
            )
        if retired.status != "RETIRED":
            raise ValueError(
                "retirement_links/%s: shipment %s v%d has status %s; only a RETIRED version can be replaced."
                % (key, link.retired_shipment_id, link.retired_version, retired.status)
            )
        if not retired.is_current:
            raise ValueError(
                "retirement_links/%s: retired shipment %s v%d is not the current version; retirement is terminal."
                % (key, link.retired_shipment_id, link.retired_version)
            )
        replacement_rows = [
            row for row in state.shipments.values() if row.shipment_id == link.replacement_shipment_id
        ]
        if not replacement_rows:
            raise ValueError(
                "retirement_links/%s: replacement shipment %s is not held; export it as version 1 first."
                % (key, link.replacement_shipment_id)
            )
        first = min(replacement_rows, key=lambda row: row.shipment_version)
        if first.shipment_version != 1 or first.supersedes_version is not None:
            raise ValueError(
                "retirement_links/%s: replacement %s must exist as version 1 with supersedes_version null."
                % (key, link.replacement_shipment_id)
            )
        if link.replacement_shipment_id in replacements:
            raise ValueError(
                "retirement_links/%s: shipment %s already replaces another retired shipment; a shipment "
                "may replace at most one previous business ID."
                % (key, link.replacement_shipment_id)
            )
        replacements.append(link.replacement_shipment_id)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authoring writes that break Gearworks' versioning and reference rules.

    Pure: reads both snapshots only. Raises ValueError naming the offending record, field
    and the values that would be accepted.
    """
    before_state = GearworksSupplyState.model_validate(before)
    after_state = GearworksSupplyState.model_validate(after)

    _check_committed_history(before_state, after_state)
    _check_order_history(after_state)
    _check_shipment_history(before_state, after_state)
    _check_retirement_links(after_state)


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class GearworksSupply:
    """Fulfillment desk of Gearworks Parts Supply (parts receipt and shipment confirmation)."""

    def __init__(self, config: dict):
        self.config = GearworksSupplyState(**config)

    # -- private helpers ---------------------------------------------------

    def _current_order(self, state: GearworksSupplyState, order_id: str, order_version: int) -> PartOrder:
        rows = [row for row in state.part_orders.values() if row.order_id == order_id]
        if not rows:
            raise _Refusal(
                "ORDER_NOT_FOUND",
                "part order %s has not been received; import it before shipping against it." % order_id,
                "order_id",
            )
        current = max(rows, key=lambda row: row.order_version)
        if current.status != "ORDERED":
            raise _Refusal(
                "ORDER_NOT_ORDERED",
                "current part order %s v%d has status %s; only a current ORDERED version can support a shipment."
                % (order_id, current.order_version, current.status),
                "order_id",
            )
        if current.order_version != order_version:
            raise _Refusal(
                "ORDER_VERSION_NOT_CURRENT",
                "part order %s v%d is not current; the current ORDERED version is v%d."
                % (order_id, order_version, current.order_version),
                "order_version",
            )
        return current

    def _retired_link_target(self, state: GearworksSupplyState, replaces_shipment_id: str) -> Shipment:
        rows = [row for row in state.shipments.values() if row.shipment_id == replaces_shipment_id]
        if not rows:
            raise _Refusal(
                "REPLACES_NOT_FOUND",
                "replaces_shipment_id %r does not name a held shipment; omit it or retire that shipment first."
                % (replaces_shipment_id,),
                "replaces_shipment_id",
            )
        target = max(rows, key=lambda row: row.shipment_version)
        if target.status != "RETIRED":
            raise _Refusal(
                "REPLACES_NOT_RETIRED",
                "shipment %s current version %d has status %s; only a terminal RETIRED shipment can be replaced."
                % (replaces_shipment_id, target.shipment_version, target.status),
                "replaces_shipment_id",
            )
        if replaces_shipment_id in state.retirement_links:
            raise _Refusal(
                "ALREADY_REPLACED",
                "shipment %s is already linked to replacement %s."
                % (replaces_shipment_id, state.retirement_links[replaces_shipment_id].replacement_shipment_id),
                "replaces_shipment_id",
            )
        return target

    def _order_view(self, record: PartOrder) -> dict:
        view = _order_wire(record)
        view["is_current"] = record.is_current
        return view

    def _shipment_view(self, record: Shipment) -> dict:
        view = _shipment_wire(record)
        view["is_current"] = record.is_current
        replacement: Optional[str] = None
        link = self.config.retirement_links.get(record.shipment_id)
        if link is not None and record.shipment_version >= link.retired_version:
            replacement = link.replacement_shipment_id
        replaces: Optional[str] = None
        for retired_id in sorted(self.config.retirement_links):
            if self.config.retirement_links[retired_id].replacement_shipment_id == record.shipment_id:
                replaces = retired_id
                break
        view["replacement_shipment_id"] = replacement
        view["replaces_shipment_id"] = replaces
        return view

    # -- receive edge ------------------------------------------------------

    @tool
    def import_part_order(
        self,
        order_id: str,
        order_version: int,
        supersedes_version: Optional[int],
        work_order_id: str,
        site_id: str,
        unit_id: str,
        part_number: str,
        quantity: int,
        unit: str,
        needed_by: str,
        ship_to: str,
        status: Literal["ORDERED", "CANCELLED", "RETIRED"],
    ) -> dict:
        """Receive one complete versioned part order from Apex Lift Service.

        Stores the eleven wire values verbatim and makes the highest held order_version
        current for that order_id; ownership of the local copy passes to Gearworks.
        An exact duplicate (same order_id and order_version) is refused without a write,
        as is a version whose supersedes_version does not name the immediately preceding
        held version, and any version of an order whose current version is RETIRED. A
        stale non-duplicate version is retained as non-current history.

        Args:
            order_id: Business identifier as sent, e.g. "PO-2026-0044".
            order_version: Positive version number; currentness is the highest version held.
            supersedes_version: Immediately prior order_version, or None only on version 1.
            work_order_id: Apex Lift Service work-order reference, preserved verbatim.
            site_id: Site reference as sent, e.g. "S-0187"; no catalog is enforced.
            unit_id: Unit reference as sent, e.g. "K-4412".
            part_number: Part number as sent, e.g. "DR-4471".
            quantity: Positive integer count of unit.
            unit: Must be "each".
            needed_by: ISO date YYYY-MM-DD in America/New_York; requested date only.
            ship_to: Free-text destination as sent.
            status: "ORDERED", "CANCELLED", or "RETIRED"; RETIRED is terminal.

        Returns:
            The stored eleven-key part-order record as received, or an error envelope whose
            code is DUPLICATE_VERSION, INVALID_PREDECESSOR, MISSING_PREDECESSOR,
            ORDER_RETIRED, TERMINAL_RETIREMENT or INVALID_ARGUMENT when refused.
        """
        try:
            order_id = _text(order_id, "order_id")
            order_version = _int_at_least(order_version, "order_version", 1)
            supersedes_version = _optional_int_at_least(
                supersedes_version, "supersedes_version", 1
            )
            work_order_id = _text(work_order_id, "work_order_id")
            site_id = _text(site_id, "site_id")
            unit_id = _text(unit_id, "unit_id")
            part_number = _text(part_number, "part_number")
            quantity = _int_at_least(quantity, "quantity", 1)
            unit_text = _text(unit, "unit")
            if unit_text != _EACH:
                raise _Refusal(
                    "INVALID_UNIT",
                    'unit must be "each"; received %r.' % (unit_text,),
                    "unit",
                )
            needed_by_text = _text(needed_by, "needed_by")
            if _parse_calendar_date(needed_by_text) is None:
                raise _Refusal(
                    "INVALID_DATE",
                    "needed_by must be an ISO 8601 calendar date YYYY-MM-DD; received %r."
                    % (needed_by_text,),
                    "needed_by",
                )
            ship_to = _text(ship_to, "ship_to")
            status_text = _text(status, "status")
            if status_text not in _ORDER_STATUSES:
                raise _Refusal(
                    "INVALID_STATUS",
                    "status %r is not one of %s." % (status_text, ", ".join(_ORDER_STATUSES)),
                    "status",
                )

            key = _order_key(order_id, order_version)
            if key in self.config.part_orders:
                raise _Refusal(
                    "DUPLICATE_VERSION",
                    "Part order %s version %d is already held." % (order_id, order_version),
                    "order_version",
                )

            held = [row for row in self.config.part_orders.values() if row.order_id == order_id]
            current = max(held, key=lambda row: row.order_version) if held else None

            if current is not None and current.status == "RETIRED":
                raise _Refusal(
                    "ORDER_RETIRED",
                    "part order %s current version v%d is RETIRED, which is terminal; no later or older "
                    "version is accepted. A correction must use a new order_id."
                    % (order_id, current.order_version),
                    "status",
                )

            if order_version == 1:
                if supersedes_version is not None:
                    raise _Refusal(
                        "INVALID_PREDECESSOR",
                        "order_version 1 must carry supersedes_version null; received %r."
                        % (supersedes_version,),
                        "supersedes_version",
                    )
            else:
                if supersedes_version is None:
                    raise _Refusal(
                        "INVALID_PREDECESSOR",
                        "order %s version %d must carry supersedes_version %d, not null."
                        % (order_id, order_version, order_version - 1),
                        "supersedes_version",
                    )
                if supersedes_version != order_version - 1:
                    raise _Refusal(
                        "INVALID_PREDECESSOR",
                        "order %s version %d must carry supersedes_version %d; received %d."
                        % (order_id, order_version, order_version - 1, supersedes_version),
                        "supersedes_version",
                    )
                if _order_key(order_id, order_version - 1) not in self.config.part_orders:
                    raise _Refusal(
                        "MISSING_PREDECESSOR",
                        "order %s version %d supersedes v%d, which is not held; import v%d first."
                        % (order_id, order_version, order_version - 1, order_version - 1),
                        "supersedes_version",
                    )

            if (
                status_text == "RETIRED"
                and current is not None
                and order_version < current.order_version
            ):
                raise _Refusal(
                    "TERMINAL_RETIREMENT",
                    "a RETIRED version is terminal; version %d cannot be retired below current version v%d "
                    "of %s." % (order_version, current.order_version, order_id),
                    "status",
                )

            candidate = self.config.model_copy(deep=True)
            candidate.part_orders[key] = PartOrder(
                order_id=order_id,
                order_version=order_version,
                supersedes_version=supersedes_version,
                work_order_id=work_order_id,
                site_id=site_id,
                unit_id=unit_id,
                part_number=part_number,
                quantity=quantity,
                unit=unit_text,
                needed_by=needed_by_text,
                ship_to=ship_to,
                status=status_text,
                is_current=False,
                received_at=self.config.current_time,
            )
            _recompute_currentness(candidate)
            validated = GearworksSupplyState.model_validate(candidate.model_dump())
            try:
                validate_authoring(self.config.model_dump(), validated.model_dump(), "tool")
            except ValueError as exc:
                raise _Refusal("INVALID_TRANSITION", str(exc)) from exc
            self.config = validated
            return _order_wire(validated.part_orders[key])
        except _Refusal as exc:
            return exc.envelope()
        except (ValueError, TypeError, KeyError) as exc:
            return _Refusal("INVALID_ARGUMENT", str(exc)).envelope()

    # -- produce edge ------------------------------------------------------

    @tool
    def export_shipment(
        self,
        shipment_id: str,
        shipment_version: int,
        supersedes_version: Optional[int],
        order_id: str,
        order_version: int,
        part_number: str,
        quantity_shipped: int,
        unit: str,
        carrier: str,
        tracking_number: str,
        shipped_at: str,
        status: Literal["SHIPPED", "RETIRED"],
        replaces_shipment_id: Optional[str] = None,
    ) -> dict:
        """Issue, correct, or retire a shipment confirmation for parts dispatched.

        A new shipment_id must be version 1 with supersedes_version null and status
        SHIPPED, and must reference the current received part-order version whose status
        is ORDERED (a superseded, CANCELLED or RETIRED order version is refused);
        part_number must match it; shipped_at must be a UTC instant not after the current
        time and not before that order version was received. A same-ID SHIPPED correction
        must be current version + 1 and may change only quantity_shipped, carrier, and
        tracking_number. A RETIRED version preserves every other current value, is
        terminal, and must be followed by a new shipment_id for a corrected dispatch.
        The record confirms parts shipped only: never installation, repair completion or
        permit status.

        Args:
            shipment_id: Business identifier supplied on first export, e.g. "SH-2026-0311".
            shipment_version: 1 on first export, otherwise current version + 1.
            supersedes_version: Immediately prior shipment_version, or None only on version 1.
            order_id: Received part-order business ID being fulfilled.
            order_version: Exact current received part-order version being fulfilled.
            part_number: Must equal the referenced part-order version part_number.
            quantity_shipped: Positive integer count of unit; partial or over-shipment allowed.
            unit: Must be "each".
            carrier: Descriptive carrier text, e.g. "Kestrel Freight".
            tracking_number: Descriptive tracking text, e.g. "KF-884201".
            shipped_at: ISO 8601 UTC dispatch instant, fixed across same-ID corrections.
            status: "SHIPPED" or "RETIRED"; RETIRED is terminal.
            replaces_shipment_id: Local audit link, only when creating a new version 1; must
                name an existing terminal RETIRED shipment. Not part of the wire record.

        Returns:
            The stored eleven-key shipment record (status, version, order_id/order_version,
            quantity_shipped, carrier, tracking_number, shipped_at), or an error envelope
            such as ORDER_NOT_ORDERED, ORDER_VERSION_NOT_CURRENT, FUTURE_SHIPPED_AT,
            IMMUTABLE_FIELD_CHANGE, VERSION_CONFLICT or SHIPMENT_RETIRED when refused.
        """
        try:
            shipment_id = _text(shipment_id, "shipment_id")
            shipment_version = _int_at_least(shipment_version, "shipment_version", 1)
            supersedes_version = _optional_int_at_least(
                supersedes_version, "supersedes_version", 1
            )
            order_id = _text(order_id, "order_id")
            order_version = _int_at_least(order_version, "order_version", 1)
            part_number = _text(part_number, "part_number")
            quantity_shipped = _int_at_least(quantity_shipped, "quantity_shipped", 1)
            unit_text = _text(unit, "unit")
            if unit_text != _EACH:
                raise _Refusal(
                    "INVALID_UNIT",
                    'unit must be "each"; received %r.' % (unit_text,),
                    "unit",
                )
            carrier = _text(carrier, "carrier")
            tracking_number = _text(tracking_number, "tracking_number")
            shipped_at_text = _text(shipped_at, "shipped_at")
            shipped_instant = _parse_instant(shipped_at_text)
            if shipped_instant is None:
                raise _Refusal(
                    "INVALID_SHIPPED_AT",
                    "shipped_at must be an ISO 8601 UTC instant such as 2026-07-21T15:30:00Z; "
                    "received %r." % (shipped_at_text,),
                    "shipped_at",
                )
            status_text = _text(status, "status")
            if status_text not in _SHIPMENT_STATUSES:
                raise _Refusal(
                    "INVALID_STATUS",
                    "status %r is not one of %s." % (status_text, ", ".join(_SHIPMENT_STATUSES)),
                    "status",
                )
            if replaces_shipment_id is not None:
                replaces_shipment_id = _text(replaces_shipment_id, "replaces_shipment_id")

            candidate = self.config.model_copy(deep=True)
            held = [row for row in candidate.shipments.values() if row.shipment_id == shipment_id]
            current = max(held, key=lambda row: row.shipment_version) if held else None
            now_instant = _parse_instant(candidate.current_time)
            key = _shipment_key(shipment_id, shipment_version)

            if current is None:
                if shipment_version != 1:
                    raise _Refusal(
                        "INVALID_VERSION",
                        "first export of shipment %s must be shipment_version 1 with supersedes_version "
                        "null; received version %d." % (shipment_id, shipment_version),
                        "shipment_version",
                    )
                if supersedes_version is not None:
                    raise _Refusal(
                        "INVALID_PREDECESSOR",
                        "shipment %s version 1 must carry supersedes_version null; received %r."
                        % (shipment_id, supersedes_version),
                        "supersedes_version",
                    )
                if status_text != "SHIPPED":
                    raise _Refusal(
                        "INVALID_STATUS",
                        "a new shipment %s must be issued with status SHIPPED; received %r."
                        % (shipment_id, status_text),
                        "status",
                    )
                order = self._current_order(candidate, order_id, order_version)
                if part_number != order.part_number:
                    raise _Refusal(
                        "PART_NUMBER_MISMATCH",
                        "part_number %r must equal part order %s v%d part_number %r."
                        % (part_number, order.order_id, order.order_version, order.part_number),
                        "part_number",
                    )
                if now_instant is not None and shipped_instant > now_instant:
                    raise _Refusal(
                        "FUTURE_SHIPPED_AT",
                        "shipped_at %r is later than the current time %r; a dispatch cannot be recorded "
                        "before it happens." % (shipped_at_text, candidate.current_time),
                        "shipped_at",
                    )
                received_instant = _parse_instant(order.received_at)
                if received_instant is not None and shipped_instant < received_instant:
                    raise _Refusal(
                        "SHIPPED_BEFORE_ORDER_RECEIPT",
                        "shipped_at %r is earlier than the receipt of part order %s v%d at %r."
                        % (shipped_at_text, order.order_id, order.order_version, order.received_at),
                        "shipped_at",
                    )
                target = None
                if replaces_shipment_id is not None:
                    target = self._retired_link_target(candidate, replaces_shipment_id)
                candidate.shipments[key] = Shipment(
                    shipment_id=shipment_id,
                    shipment_version=shipment_version,
                    supersedes_version=None,
                    order_id=order.order_id,
                    order_version=order.order_version,
                    part_number=part_number,
                    quantity_shipped=quantity_shipped,
                    unit=unit_text,
                    carrier=carrier,
                    tracking_number=tracking_number,
                    shipped_at=shipped_at_text,
                    status="SHIPPED",
                    is_current=True,
                )
                if target is not None:
                    candidate.retirement_links[target.shipment_id] = ShipmentRetirementLink(
                        retired_shipment_id=target.shipment_id,
                        retired_version=target.shipment_version,
                        replacement_shipment_id=shipment_id,
                    )
            else:
                if current.status == "RETIRED":
                    raise _Refusal(
                        "SHIPMENT_RETIRED",
                        "shipment %s version %d is RETIRED, which is terminal; no later version is "
                        "accepted. Issue the corrected parts under a new shipment_id."
                        % (shipment_id, current.shipment_version),
                        "status",
                    )
                if shipment_version != current.shipment_version + 1:
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        "next shipment_version for %s must be %d; received %d."
                        % (shipment_id, current.shipment_version + 1, shipment_version),
                        "shipment_version",
                    )
                if supersedes_version != current.shipment_version:
                    raise _Refusal(
                        "INVALID_PREDECESSOR",
                        "supersedes_version for shipment %s version %d must be %d; received %r."
                        % (shipment_id, shipment_version, current.shipment_version, supersedes_version),
                        "supersedes_version",
                    )
                if replaces_shipment_id is not None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "replaces_shipment_id may be supplied only when creating a new shipment "
                        "version 1; received it for shipment %s version %d."
                        % (shipment_id, shipment_version),
                        "replaces_shipment_id",
                    )

                if status_text == "SHIPPED":
                    for name, incoming in (
                        ("order_id", order_id),
                        ("order_version", order_version),
                        ("part_number", part_number),
                        ("unit", unit_text),
                    ):
                        held_value = getattr(current, name)
                        if incoming != held_value:
                            raise _Refusal(
                                "IMMUTABLE_FIELD_CHANGE",
                                "%s %r differs from shipment %s version %d value %r; order_id, order_version, "
                                "part_number, unit and shipped_at are fixed across SHIPPED corrections - emit a "
                                "RETIRED version and issue a new shipment_id instead."
                                % (name, incoming, shipment_id, current.shipment_version, held_value),
                                name,
                            )
                    if shipped_instant != _parse_instant(current.shipped_at):
                        raise _Refusal(
                            "IMMUTABLE_FIELD_CHANGE",
                            "shipped_at %r differs from shipment %s version %d shipped_at %r; shipped_at is "
                            "fixed across SHIPPED corrections - emit a RETIRED version and issue a new "
                            "shipment_id instead."
                            % (shipped_at_text, shipment_id, current.shipment_version, current.shipped_at),
                            "shipped_at",
                        )
                else:
                    for name, incoming in (
                        ("order_id", order_id),
                        ("order_version", order_version),
                        ("part_number", part_number),
                        ("quantity_shipped", quantity_shipped),
                        ("unit", unit_text),
                        ("carrier", carrier),
                        ("tracking_number", tracking_number),
                    ):
                        held_value = getattr(current, name)
                        if incoming != held_value:
                            raise _Refusal(
                                "IMMUTABLE_FIELD_CHANGE",
                                "a RETIRED version must preserve %s %r of shipment %s version %d; received %r."
                                % (name, held_value, shipment_id, current.shipment_version, incoming),
                                name,
                            )
                    if shipped_instant != _parse_instant(current.shipped_at):
                        raise _Refusal(
                            "IMMUTABLE_FIELD_CHANGE",
                            "a RETIRED version must preserve shipped_at %r of shipment %s version %d."
                            % (current.shipped_at, shipment_id, current.shipment_version),
                            "shipped_at",
                        )

                candidate.shipments[key] = Shipment(
                    shipment_id=shipment_id,
                    shipment_version=shipment_version,
                    supersedes_version=current.shipment_version,
                    order_id=current.order_id,
                    order_version=current.order_version,
                    part_number=current.part_number,
                    quantity_shipped=quantity_shipped,
                    unit=current.unit,
                    carrier=carrier,
                    tracking_number=tracking_number,
                    shipped_at=current.shipped_at,
                    status=status_text,
                    is_current=True,
                )

            _recompute_currentness(candidate)
            validated = GearworksSupplyState.model_validate(candidate.model_dump())
            try:
                validate_authoring(self.config.model_dump(), validated.model_dump(), "tool")
            except ValueError as exc:
                raise _Refusal("INVALID_TRANSITION", str(exc)) from exc
            self.config = validated
            return _shipment_wire(validated.shipments[key])
        except _Refusal as exc:
            return exc.envelope()
        except (ValueError, TypeError, KeyError) as exc:
            return _Refusal("INVALID_ARGUMENT", str(exc)).envelope()

    # -- reads -------------------------------------------------------------

    @tool
    def list_part_orders(
        self,
        order_id: Optional[str] = None,
        site_id: Optional[str] = None,
        unit_id: Optional[str] = None,
        part_number: Optional[str] = None,
        status: Optional[Literal["ORDERED", "CANCELLED", "RETIRED"]] = None,
        current_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List stored part-order versions, highest version first, for a page at a time.

        Pure read: no state changes. Filters are exact matches; current_only keeps only
        the highest version held per order_id, so a superseded version is only visible
        with current_only false.

        Args:
            order_id: Exact business ID filter, e.g. "PO-2026-0044".
            site_id: Exact site_id filter, e.g. "S-0187".
            unit_id: Exact unit_id filter, e.g. "K-4412".
            part_number: Exact part_number filter, e.g. "DR-4471".
            status: Exact status filter: "ORDERED", "CANCELLED", or "RETIRED".
            current_only: When true (default), return only the current version per order_id.
            limit: Page size, 1 to 200 (default 50).
            offset: Zero-based result offset (default 0).

        Returns:
            items (thirteen keys each: the eleven stored wire values plus is_current), plus
            total (matching versions before paging), limit and offset for the next call.
        """
        try:
            limit = _int_at_least(limit, "limit", 1)
            if limit > 200:
                raise _Refusal("INVALID_ARGUMENT", "limit must be between 1 and 200; received %d." % limit, "limit")
            offset = _int_at_least(offset, "offset", 0)
            if not isinstance(current_only, bool):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "current_only must be a boolean; received %r." % (current_only,),
                    "current_only",
                )
            for name, value in (
                ("order_id", order_id),
                ("site_id", site_id),
                ("unit_id", unit_id),
                ("part_number", part_number),
            ):
                if value is not None and (not isinstance(value, str) or not value.strip()):
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "%s filter must be a non-empty string; received %r." % (name, value),
                        name,
                    )
            if status is not None and status not in _ORDER_STATUSES:
                raise _Refusal(
                    "INVALID_STATUS",
                    "status filter %r is not one of %s." % (status, ", ".join(_ORDER_STATUSES)),
                    "status",
                )

            rows = list(self.config.part_orders.values())
            if order_id is not None:
                rows = [row for row in rows if row.order_id == order_id]
            if site_id is not None:
                rows = [row for row in rows if row.site_id == site_id]
            if unit_id is not None:
                rows = [row for row in rows if row.unit_id == unit_id]
            if part_number is not None:
                rows = [row for row in rows if row.part_number == part_number]
            if status is not None:
                rows = [row for row in rows if row.status == status]
            if current_only:
                rows = [row for row in rows if row.is_current]
            rows.sort(key=lambda row: (row.order_id, -row.order_version))
            total = len(rows)
            page = rows[offset: offset + limit]
            return {
                "items": [self._order_view(row) for row in page],
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def get_part_order(self, order_id: str, order_version: Optional[int] = None) -> dict:
        """Read one stored part-order version with its currentness flag.

        Pure read: no state changes.

        Args:
            order_id: Business identifier of the stored order, e.g. "PO-2026-0044".
            order_version: Specific version to read; omit it to read the current highest version.

        Returns:
            The eleven stored wire values verbatim plus is_current, or an error envelope
            with code NOT_FOUND when the order or that version is not held.
        """
        try:
            order_id = _text(order_id, "order_id")
            if order_version is not None:
                order_version = _int_at_least(order_version, "order_version", 1)
            rows = [row for row in self.config.part_orders.values() if row.order_id == order_id]
            if not rows:
                raise _Refusal(
                    "NOT_FOUND",
                    "part order %s is not held." % order_id,
                    "order_id",
                )
            if order_version is None:
                record = max(rows, key=lambda row: row.order_version)
            else:
                matching = [row for row in rows if row.order_version == order_version]
                if not matching:
                    raise _Refusal(
                        "NOT_FOUND",
                        "part order %s version %d is not held; held versions are %s."
                        % (order_id, order_version, ", ".join(str(row.order_version) for row in sorted(rows, key=lambda row: row.order_version))),
                        "order_version",
                    )
                record = matching[0]
            return self._order_view(record)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_shipments(
        self,
        shipment_id: Optional[str] = None,
        order_id: Optional[str] = None,
        part_number: Optional[str] = None,
        status: Optional[Literal["SHIPPED", "RETIRED"]] = None,
        current_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List issued shipment versions, highest version first, with retirement links.

        Pure read: no state changes. Filters are exact matches; current_only keeps only
        the highest version held per shipment_id.

        Args:
            shipment_id: Exact business ID filter, e.g. "SH-2026-0311".
            order_id: Exact referenced order_id filter, e.g. "PO-2026-0044".
            part_number: Exact part_number filter, e.g. "DR-4471".
            status: Exact status filter: "SHIPPED" or "RETIRED".
            current_only: When true (default), return only the current version per shipment_id.
            limit: Page size, 1 to 200 (default 50).
            offset: Zero-based result offset (default 0).

        Returns:
            items (the eleven stored wire values plus is_current, replacement_shipment_id
            and replaces_shipment_id local links), plus total, limit and offset for paging.
        """
        try:
            limit = _int_at_least(limit, "limit", 1)
            if limit > 200:
                raise _Refusal("INVALID_ARGUMENT", "limit must be between 1 and 200; received %d." % limit, "limit")
            offset = _int_at_least(offset, "offset", 0)
            if not isinstance(current_only, bool):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "current_only must be a boolean; received %r." % (current_only,),
                    "current_only",
                )
            for name, value in (
                ("shipment_id", shipment_id),
                ("order_id", order_id),
                ("part_number", part_number),
            ):
                if value is not None and (not isinstance(value, str) or not value.strip()):
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "%s filter must be a non-empty string; received %r." % (name, value),
                        name,
                    )
            if status is not None and status not in _SHIPMENT_STATUSES:
                raise _Refusal(
                    "INVALID_STATUS",
                    "status filter %r is not one of %s." % (status, ", ".join(_SHIPMENT_STATUSES)),
                    "status",
                )

            rows = list(self.config.shipments.values())
            if shipment_id is not None:
                rows = [row for row in rows if row.shipment_id == shipment_id]
            if order_id is not None:
                rows = [row for row in rows if row.order_id == order_id]
            if part_number is not None:
                rows = [row for row in rows if row.part_number == part_number]
            if status is not None:
                rows = [row for row in rows if row.status == status]
            if current_only:
                rows = [row for row in rows if row.is_current]
            rows.sort(key=lambda row: (row.shipment_id, -row.shipment_version))
            total = len(rows)
            page = rows[offset: offset + limit]
            return {
                "items": [self._shipment_view(row) for row in page],
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def get_shipment(self, shipment_id: str, shipment_version: Optional[int] = None) -> dict:
        """Read one shipment version with its currentness and local retirement links.

        Pure read: no state changes.

        Args:
            shipment_id: Business identifier of the stored shipment, e.g. "SH-2026-0311".
            shipment_version: Specific version to read; omit it to read the current highest version.

        Returns:
            The eleven stored wire values verbatim plus is_current, replacement_shipment_id
            and replaces_shipment_id, or an error envelope with code NOT_FOUND.
        """
        try:
            shipment_id = _text(shipment_id, "shipment_id")
            if shipment_version is not None:
                shipment_version = _int_at_least(shipment_version, "shipment_version", 1)
            rows = [row for row in self.config.shipments.values() if row.shipment_id == shipment_id]
            if not rows:
                raise _Refusal(
                    "NOT_FOUND",
                    "shipment %s is not held." % shipment_id,
                    "shipment_id",
                )
            if shipment_version is None:
                record = max(rows, key=lambda row: row.shipment_version)
            else:
                matching = [row for row in rows if row.shipment_version == shipment_version]
                if not matching:
                    raise _Refusal(
                        "NOT_FOUND",
                        "shipment %s version %d is not held; held versions are %s."
                        % (
                            shipment_id,
                            shipment_version,
                            ", ".join(
                                str(row.shipment_version)
                                for row in sorted(rows, key=lambda row: row.shipment_version)
                            ),
                        ),
                        "shipment_version",
                    )
                record = matching[0]
            return self._shipment_view(record)
        except _Refusal as exc:
            return exc.envelope()


TOOL_CLASS = GearworksSupply

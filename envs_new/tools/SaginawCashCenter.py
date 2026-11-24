"""SaginawCashCenter: cash operations supervisor's console at Saginaw Vault.

Imports SaginawCommerce cash orders and SentinelArmored deposit deliveries, assembles and
seals dispatch orders, records vault custody and deposit counts, and exports versioned
dispatch orders and deposit advices for the Saginaw Valley 2026 fall currency cycle.
"""

from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - depends on tz database availability
    from zoneinfo import ZoneInfo

    _DETROIT = ZoneInfo("America/Detroit")
except Exception:  # pragma: no cover
    _DETROIT = None


# --------------------------------------------------------------------------------------
# Small pure helpers
# --------------------------------------------------------------------------------------
def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_str(value) -> bool:
    return isinstance(value, str)


def _is_nonempty_str(value) -> bool:
    return isinstance(value, str) and value != ""


def _parse_instant(value):
    """Parse a timezone-aware ISO 8601 instant into an aware UTC datetime, else None."""
    if not isinstance(value, str) or value.strip() == "":
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _detroit_offset(dt_utc: datetime) -> timedelta:
    """US Eastern local offset used only when the tz database is unavailable."""
    start = datetime.combine(_nth_sunday(dt_utc.year, 3, 2), time(7, 0), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(dt_utc.year, 11, 1), time(6, 0), tzinfo=timezone.utc)
    if start <= dt_utc < end:
        return timedelta(hours=-4)
    return timedelta(hours=-5)


def _detroit_date(dt_utc: datetime) -> date:
    if _DETROIT is not None:
        return dt_utc.astimezone(_DETROIT).date()
    return (dt_utc + _detroit_offset(dt_utc)).date()


def _seq_of(identifier: str) -> int:
    digits = ""
    for char in reversed(identifier or ""):
        if char.isdigit():
            digits = char + digits
        else:
            break
    return int(digits) if digits else 0


def _order_key(order_id: str, version: int) -> str:
    return "{}#v{}".format(order_id, version)


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"success": False, "error": body}


def _default_locations() -> Dict[str, "Location"]:
    rows = [
        ("BR-0142", "Saginaw Main", "BRANCH"),
        ("BR-0187", "Bay City", "BRANCH"),
        ("BR-0210", "Midland", "BRANCH"),
        ("ATM-0142", "Saginaw Main ATM", "ATM"),
        ("ATM-0207", "Bay City Plaza ATM", "ATM"),
        ("VLT-SAG-01", "Saginaw Vault", "VAULT"),
    ]
    return {
        location_id: Location(location_id=location_id, name=name, location_type=location_type)
        for location_id, name, location_type in rows
    }


def _default_denominations() -> Dict[str, "DenominationCode"]:
    rows = [
        ("USD_20_NOTE", 2000, "NOTE", 1000),
        ("USD_10_NOTE", 1000, "NOTE", 1000),
        ("USD_QUARTER_ROLL", 1000, "ROLL", None),
    ]
    return {
        code: DenominationCode(
            denomination_code=code,
            value_cents=value_cents,
            unit_type=unit_type,
            bundle_notes=bundle_notes,
        )
        for code, value_cents, unit_type, bundle_notes in rows
    }


# --------------------------------------------------------------------------------------
# Reference entities
# --------------------------------------------------------------------------------------
class Location(BaseModel):
    location_id: str = Field(
        default="",
        description="Exact shared reference ID: BR-0142, BR-0187, BR-0210, ATM-0142, ATM-0207, or VLT-SAG-01.",
    )
    name: str = Field(
        default="",
        description="Exact shared display name, such as Saginaw Main, Bay City, or Saginaw Vault.",
    )
    location_type: Literal["BRANCH", "ATM", "VAULT"] = Field(
        default="BRANCH",
        description="BRANCH, ATM, or VAULT; decides whether the ID is a branch destination, an ATM destination, or the vault.",
    )


class DenominationCode(BaseModel):
    denomination_code: str = Field(
        default="",
        description="Exact shared code: USD_20_NOTE, USD_10_NOTE, or USD_QUARTER_ROLL.",
    )
    value_cents: int = Field(
        default=0,
        ge=0,
        description="Integer USD cents per note or roll: 2000 for USD_20_NOTE and 1000 for the others.",
    )
    unit_type: Literal["NOTE", "ROLL"] = Field(
        default="NOTE",
        description="NOTE or ROLL; coin rolls are excluded from bundle-based bag capacity arithmetic.",
    )
    bundle_notes: Optional[int] = Field(
        default=None,
        ge=1,
        description="Pieces per standard bundle (1000 for note denominations); null for coin rolls.",
    )


class OrderLine(BaseModel):
    denomination_code: str = Field(default="", description="Exact shared denomination code.")
    quantity: int = Field(default=0, ge=0, description="Integer note or roll piece count.")


class CountLine(BaseModel):
    denomination_code: str = Field(default="", description="Exact shared denomination code.")
    quantity: int = Field(default=0, ge=0, description="Credited piece count for this denomination.")
    counterfeit_quantity: int = Field(
        default=0,
        ge=0,
        description="Pieces excluded from credit as counterfeit; reported only through the discrepancy.",
    )


# --------------------------------------------------------------------------------------
# Received peer records
# --------------------------------------------------------------------------------------
class CashOrder(BaseModel):
    order_id: str = Field(default="", description="Exact bank cash-order business ID, such as CASH-2026-09-14-001.")
    version: int = Field(default=1, ge=1, description="Integer version starting at 1; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Null at version 1; otherwise the replaced version, equal to version-1."
    )
    source_allocation_id: Optional[str] = Field(
        default=None, description="Null for a branch order; the opaque ATM allocation ID for an ATM order."
    )
    destination_type: Literal["BRANCH", "ATM"] = Field(default="BRANCH", description="BRANCH or ATM.")
    destination_id: str = Field(
        default="", description="Exact branch location_id for BRANCH, or ATM site location_id for ATM."
    )
    currency: Literal["USD"] = Field(default="USD", description="USD.")
    lines: List[OrderLine] = Field(default_factory=list, description="Ordered denomination lines with integer quantities.")
    total_amount_cents: int = Field(
        default=0, ge=0, description="Integer USD cents, equal to the sum of quantity times denomination value."
    )
    requested_delivery_date: str = Field(
        default="", description="Calendar date in America/Detroit, format YYYY-MM-DD."
    )
    status: Literal["CONFIRMED", "CORRECTED", "CANCELLED"] = Field(
        default="CONFIRMED", description="CONFIRMED, CORRECTED, or CANCELLED."
    )


class DepositDelivery(BaseModel):
    deposit_delivery_id: str = Field(
        default="", description="Exact deposit-delivery business ID, such as DEPDEL-2026-09-16-0187."
    )
    version: int = Field(default=1, ge=1, description="Integer version starting at 1; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Null at version 1; otherwise the replaced version, equal to version-1."
    )
    pickup_id: str = Field(default="", description="Exact bank deposit pickup ID carried forward unchanged.")
    pickup_version: int = Field(default=1, ge=1, description="Exact bank deposit pickup version carried forward unchanged.")
    branch_id: str = Field(default="", description="Exact BRANCH location_id of the shipping branch.")
    bag_count: int = Field(default=1, ge=1, description="Integer sealed bag count; at least 1.")
    declared_amount_cents: int = Field(default=0, ge=0, description="Bank-declared integer USD cents in the sealed bags.")
    currency: Literal["USD"] = Field(default="USD", description="USD.")
    seal_number: str = Field(
        default="", description="Exact branch-applied seal string, preserved as received and never matched against vault seals."
    )
    delivered_at: str = Field(
        default="", description="Timezone-aware ISO 8601 instant when the carrier delivered the bags to the vault."
    )
    status: Literal["DELIVERED", "CORRECTED", "VOID"] = Field(
        default="DELIVERED", description="DELIVERED, CORRECTED, or VOID."
    )


# --------------------------------------------------------------------------------------
# Local assembly / produced records
# --------------------------------------------------------------------------------------
class DispatchAssembly(BaseModel):
    assembly_id: str = Field(default="", description="Local assembly identifier allocated by save_dispatch_assembly.")
    state: Literal["DRAFT", "EXPORTED", "DISCARDED"] = Field(default="DRAFT", description="DRAFT, EXPORTED, or DISCARDED.")
    dispatch_id: Optional[str] = Field(
        default=None, description="Null for a new dispatch; the existing dispatch business ID when preparing a correction."
    )
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Null for a new dispatch; the exact current dispatch version being replaced."
    )
    order_id: str = Field(default="", description="Exact cash order business ID named by the assembly.")
    order_version: int = Field(default=1, ge=1, description="Exact cash order version named by the assembly.")
    vault_id: str = Field(default="VLT-SAG-01", description="Derived vault ID; always VLT-SAG-01.")
    destination_type: Literal["BRANCH", "ATM"] = Field(
        default="BRANCH", description="Derived from the named cash order version."
    )
    destination_id: str = Field(default="", description="Derived from the named cash order version.")
    currency: Literal["USD"] = Field(default="USD", description="Derived from the named cash order version.")
    total_amount_cents: int = Field(default=0, ge=0, description="Derived from the named cash order version.")
    bag_count: int = Field(default=1, ge=1, description="Operator-entered sealed bag count, at least the capacity minimum.")
    seal_number: str = Field(default="", description="Operator-entered exact tamper-evident seal reserved for this assembly.")
    scheduled_pickup_at: str = Field(default="", description="Timezone-aware ISO 8601 instant for carrier pickup.")
    scheduled_delivery_at: str = Field(default="", description="Timezone-aware ISO 8601 instant for destination delivery.")
    intended_status: Literal["READY", "CORRECTED"] = Field(
        default="READY", description="READY for a new dispatch; CORRECTED for a correction draft."
    )


class DispatchOrder(BaseModel):
    dispatch_id: str = Field(default="", description="Exact dispatch business ID, such as DSP-2026-09-15-0042.")
    version: int = Field(default=1, ge=1, description="Integer version starting at 1; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Null at version 1; otherwise the replaced dispatch version."
    )
    order_id: str = Field(default="", description="Exact cash order business ID pinned by this dispatch version.")
    order_version: int = Field(default=1, ge=1, description="Exact authorized cash order version; never inferred.")
    vault_id: str = Field(default="VLT-SAG-01", description="Exact vault ID; always VLT-SAG-01.")
    destination_type: Literal["BRANCH", "ATM"] = Field(default="BRANCH", description="Matches the named cash order version.")
    destination_id: str = Field(default="", description="Matches the named cash order version.")
    currency: Literal["USD"] = Field(default="USD", description="USD.")
    total_amount_cents: int = Field(default=0, ge=0, description="Integer USD cents equal to the named cash order version total.")
    bag_count: int = Field(default=1, ge=1, description="Integer sealed bag count for this dispatch version.")
    seal_number: str = Field(default="", description="Exact tamper-evident seal string for this dispatch version.")
    scheduled_pickup_at: str = Field(default="", description="Timezone-aware ISO 8601 instant for carrier pickup.")
    scheduled_delivery_at: str = Field(default="", description="Timezone-aware ISO 8601 instant for destination delivery.")
    status: Literal["READY", "CORRECTED", "CANCELLED"] = Field(
        default="READY", description="READY, CORRECTED, or CANCELLED."
    )


class DepositCount(BaseModel):
    count_id: str = Field(default="", description="Local count identifier allocated by record_deposit_count.")
    deposit_delivery_id: str = Field(default="", description="Exact deposit-delivery business ID counted.")
    deposit_delivery_version: int = Field(default=1, ge=1, description="Exact deposit-delivery version counted.")
    pickup_id: str = Field(default="", description="Copied from the counted deposit delivery.")
    pickup_version: int = Field(default=1, ge=1, description="Copied from the counted deposit delivery.")
    branch_id: str = Field(default="", description="Copied from the counted deposit delivery.")
    declared_amount_cents: int = Field(default=0, ge=0, description="Copied declared amount from the counted delivery.")
    lines: List[CountLine] = Field(default_factory=list, description="Ordered credited and counterfeit piece counts.")
    counted_amount_cents: int = Field(
        default=0, ge=0, description="Sum of credited quantity times denomination value; counterfeit pieces excluded."
    )
    discrepancy_amount_cents: int = Field(
        default=0, description="Counted minus declared in integer USD cents; may be negative, zero, or positive."
    )
    counted_at: str = Field(default="", description="Timezone-aware ISO 8601 instant when the count was taken.")


class DepositAdvice(BaseModel):
    advice_id: str = Field(default="", description="Exact advice business ID, such as ADV-2026-09-16-0187.")
    version: int = Field(default=1, ge=1, description="Integer version starting at 1; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Null at version 1; otherwise the replaced advice version."
    )
    pickup_id: str = Field(default="", description="Copied from the counted deposit delivery.")
    pickup_version: int = Field(default=1, ge=1, description="Copied from the counted deposit delivery.")
    branch_id: str = Field(default="", description="Copied from the counted deposit delivery.")
    counted_amount_cents: int = Field(default=0, ge=0, description="Credited counted amount in integer USD cents.")
    currency: Literal["USD"] = Field(default="USD", description="USD.")
    discrepancy_amount_cents: int = Field(
        default=0, description="Counted minus declared; may be negative, zero, or positive."
    )
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(default="FINAL", description="FINAL, CORRECTED, or VOID.")
    count_id: Optional[str] = Field(
        default=None,
        description="Local link to the DepositCount used; copied from the prior advice for VOID. Not part of the wire.",
    )


class VaultCustodyRecord(BaseModel):
    custody_entry_id: str = Field(default="", description="Local custody-entry identifier.")
    entry_type: Literal["INBOUND_DEPOSIT", "OUTBOUND_DISPATCH", "DOCK_HANDOVER"] = Field(
        default="INBOUND_DEPOSIT", description="INBOUND_DEPOSIT, OUTBOUND_DISPATCH, or DOCK_HANDOVER."
    )
    vault_id: str = Field(default="VLT-SAG-01", description="Exact vault ID; always VLT-SAG-01.")
    reference_id: str = Field(
        default="", description="Deposit-delivery ID for inbound entries; dispatch ID for outbound and handover entries."
    )
    reference_version: int = Field(default=1, ge=1, description="Exact deposit-delivery or dispatch version referenced.")
    count_id: Optional[str] = Field(
        default=None, description="Local DepositCount ID for inbound entries; null for outbound and handover entries."
    )
    predecessor_entry_id: Optional[str] = Field(
        default=None, description="Prior custody entry superseded by this entry, or null if none."
    )
    currency: Literal["USD"] = Field(default="USD", description="USD.")
    lines: List[OrderLine] = Field(
        default_factory=list, description="Ordered denomination quantities for inbound or outbound entries; empty for handover."
    )
    bag_count: Optional[int] = Field(
        default=None, ge=1, description="Bag count for outbound and handover entries; null for inbound entries."
    )
    seal_number: Optional[str] = Field(
        default=None, description="Seal string for outbound and handover entries; null for inbound entries."
    )
    occurred_at: str = Field(default="", description="Timezone-aware ISO 8601 instant of the custody event.")
    status: Literal["ACTIVE", "SUPERSEDED", "RELEASED", "HANDED_OVER"] = Field(
        default="ACTIVE", description="ACTIVE, SUPERSEDED, RELEASED, or HANDED_OVER."
    )


# --------------------------------------------------------------------------------------
# Main state model
# --------------------------------------------------------------------------------------
class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-09-14T13:00:00+00:00",
        description="Timezone-aware ISO 8601 instant owned by the runtime; tools stamp records with it.",
    )
    locations: Dict[str, Location] = Field(
        default_factory=_default_locations, description="Shared reference locations keyed by location_id."
    )
    denominations: Dict[str, DenominationCode] = Field(
        default_factory=_default_denominations, description="Shared denomination codes keyed by denomination_code."
    )
    cash_orders: Dict[str, CashOrder] = Field(
        default_factory=dict, description="Received bank cash-order versions keyed by order_id and version."
    )
    deposit_deliveries: Dict[str, DepositDelivery] = Field(
        default_factory=dict, description="Received carrier deposit-delivery versions keyed by delivery ID and version."
    )
    dispatch_assemblies: Dict[str, DispatchAssembly] = Field(
        default_factory=dict, description="Local assembly drafts keyed by assembly_id."
    )
    dispatch_orders: Dict[str, DispatchOrder] = Field(
        default_factory=dict, description="Exported dispatch-order versions keyed by dispatch_id and version."
    )
    deposit_counts: Dict[str, DepositCount] = Field(
        default_factory=dict, description="Local deposit counts keyed by count_id."
    )
    deposit_advices: Dict[str, DepositAdvice] = Field(
        default_factory=dict, description="Exported deposit-advice versions keyed by advice_id and version."
    )
    vault_custody: Dict[str, VaultCustodyRecord] = Field(
        default_factory=dict, description="Local vault custody ledger keyed by custody_entry_id."
    )
    assembly_seq: int = Field(default=0, ge=0, description="Local assembly ID counter.")
    dispatch_seq: int = Field(default=0, ge=0, description="Dispatch business ID counter.")
    count_seq: int = Field(default=0, ge=0, description="Local deposit count ID counter.")
    advice_seq: int = Field(default=0, ge=0, description="Deposit advice business ID counter.")
    custody_seq: int = Field(default=0, ge=0, description="Local custody entry ID counter.")


DATABASE_SCHEMA = [
    Location,
    DenominationCode,
    OrderLine,
    CountLine,
    CashOrder,
    DepositDelivery,
    DispatchAssembly,
    DispatchOrder,
    DepositCount,
    DepositAdvice,
    VaultCustodyRecord,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/locations", "/denominations"],
    "advance": [],
    "protected": [
        "/current_time",
        "/locations/*/location_id",
        "/locations/*/location_type",
        "/denominations/*/denomination_code",
        "/denominations/*/value_cents",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of an authored state and raise ValueError naming the offender."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance', got {!r}.".format(mode))

    for store in ("cash_orders", "deposit_deliveries", "dispatch_orders", "deposit_advices"):
        prior = before.get(store) or {}
        current = after.get(store) or {}
        for key, record in prior.items():
            if current.get(key) != record:
                raise ValueError(
                    "{} record {} is committed versioned history and may not be changed or removed by authoring.".format(
                        store, key
                    )
                )

    locations = after.get("locations") or {}
    denominations = after.get("denominations") or {}

    for key, order in (after.get("cash_orders") or {}).items():
        expected = 0
        for line in order.get("lines") or []:
            denom = denominations.get(line.get("denomination_code"))
            if denom is None:
                raise ValueError(
                    "cash order {} version {}: denomination_code {!r} must be one of {}.".format(
                        order.get("order_id"), order.get("version"), line.get("denomination_code"), sorted(denominations)
                    )
                )
            expected += int(line.get("quantity") or 0) * int(denom.get("value_cents") or 0)
        if int(order.get("total_amount_cents") or 0) != expected:
            raise ValueError(
                "cash order {} version {}: total_amount_cents must equal the sum of line values ({}).".format(
                    order.get("order_id"), order.get("version"), expected
                )
            )
        location = locations.get(order.get("destination_id"))
        if location is None or location.get("location_type") != order.get("destination_type"):
            raise ValueError(
                "cash order {} version {}: destination_id must name a {} location, accepted values are {}.".format(
                    order.get("order_id"),
                    order.get("version"),
                    order.get("destination_type"),
                    sorted(k for k, v in locations.items() if v.get("location_type") == order.get("destination_type")),
                )
            )
        version = int(order.get("version") or 0)
        predecessor = order.get("predecessor_version")
        if version == 1 and predecessor is not None:
            raise ValueError(
                "cash order {} version 1: predecessor_version must be null.".format(order.get("order_id"))
            )
        if version > 1 and predecessor != version - 1:
            raise ValueError(
                "cash order {} version {}: predecessor_version must equal {}.".format(
                    order.get("order_id"), version, version - 1
                )
            )

    orders = after.get("cash_orders") or {}
    seals_by_dispatch: Dict[str, str] = {}
    for key, dispatch in (after.get("dispatch_orders") or {}).items():
        order = orders.get(_order_key(dispatch.get("order_id") or "", int(dispatch.get("order_version") or 0)))
        if order is not None:
            if int(dispatch.get("total_amount_cents") or 0) != int(order.get("total_amount_cents") or 0):
                raise ValueError(
                    "dispatch {} version {}: total_amount_cents must equal the named cash order version total ({}).".format(
                        dispatch.get("dispatch_id"), dispatch.get("version"), order.get("total_amount_cents")
                    )
                )
            for field in ("destination_type", "destination_id", "currency"):
                if dispatch.get(field) != order.get(field):
                    raise ValueError(
                        "dispatch {} version {}: {} must equal the named cash order version value {!r}.".format(
                            dispatch.get("dispatch_id"), dispatch.get("version"), field, order.get(field)
                        )
                    )
        seal = dispatch.get("seal_number") or ""
        if dispatch.get("status") != "CANCELLED":
            other = seals_by_dispatch.get(seal)
            if other is not None and other != dispatch.get("dispatch_id"):
                raise ValueError(
                    "dispatch {} version {}: seal_number {!r} is already held by dispatch {}.".format(
                        dispatch.get("dispatch_id"), dispatch.get("version"), seal, other
                    )
                )
            seals_by_dispatch[seal] = dispatch.get("dispatch_id") or ""

    deliveries = after.get("deposit_deliveries") or {}
    counts = after.get("deposit_counts") or {}
    for key, count in counts.items():
        expected = 0
        for line in count.get("lines") or []:
            denom = denominations.get(line.get("denomination_code"))
            if denom is None:
                raise ValueError(
                    "deposit count {}: denomination_code {!r} must be one of {}.".format(
                        count.get("count_id"), line.get("denomination_code"), sorted(denominations)
                    )
                )
            expected += int(line.get("quantity") or 0) * int(denom.get("value_cents") or 0)
        if int(count.get("counted_amount_cents") or 0) != expected:
            raise ValueError(
                "deposit count {}: counted_amount_cents must equal the sum of credited line values ({}).".format(
                    count.get("count_id"), expected
                )
            )
        expected_discrepancy = int(count.get("counted_amount_cents") or 0) - int(count.get("declared_amount_cents") or 0)
        if int(count.get("discrepancy_amount_cents") or 0) != expected_discrepancy:
            raise ValueError(
                "deposit count {}: discrepancy_amount_cents must equal counted minus declared ({}).".format(
                    count.get("count_id"), expected_discrepancy
                )
            )
        delivery = deliveries.get(
            _order_key(count.get("deposit_delivery_id") or "", int(count.get("deposit_delivery_version") or 0))
        )
        if delivery is None:
            raise ValueError(
                "deposit count {}: deposit_delivery_version must name a received delivery version of {}.".format(
                    count.get("count_id"), count.get("deposit_delivery_id")
                )
            )
        for field in ("pickup_id", "pickup_version", "branch_id", "declared_amount_cents"):
            if count.get(field) != delivery.get(field):
                raise ValueError(
                    "deposit count {}: {} must be copied from delivery {} version {} (expected {!r}).".format(
                        count.get("count_id"),
                        field,
                        delivery.get("deposit_delivery_id"),
                        delivery.get("version"),
                        delivery.get(field),
                    )
                )

    for key, advice in (after.get("deposit_advices") or {}).items():
        linked = counts.get(advice.get("count_id") or "")
        if linked is None:
            raise ValueError(
                "deposit advice {} version {}: count_id must name a recorded deposit count.".format(
                    advice.get("advice_id"), advice.get("version")
                )
            )
        if int(advice.get("counted_amount_cents") or 0) != int(linked.get("counted_amount_cents") or 0):
            raise ValueError(
                "deposit advice {} version {}: counted_amount_cents must equal the linked count value ({}).".format(
                    advice.get("advice_id"), advice.get("version"), linked.get("counted_amount_cents")
                )
            )
        if int(advice.get("discrepancy_amount_cents") or 0) != int(linked.get("discrepancy_amount_cents") or 0):
            raise ValueError(
                "deposit advice {} version {}: discrepancy_amount_cents must equal the linked count value ({}).".format(
                    advice.get("advice_id"), advice.get("version"), linked.get("discrepancy_amount_cents")
                )
            )
        for field in ("pickup_id", "pickup_version", "branch_id"):
            if advice.get(field) != linked.get(field):
                raise ValueError(
                    "deposit advice {} version {}: {} must equal the linked count value {!r}.".format(
                        advice.get("advice_id"), advice.get("version"), field, linked.get(field)
                    )
                )

    dispatches = after.get("dispatch_orders") or {}
    for key, entry in (after.get("vault_custody") or {}).items():
        if entry.get("entry_type") == "INBOUND_DEPOSIT":
            if counts.get(entry.get("count_id") or "") is None:
                raise ValueError(
                    "vault custody entry {}: count_id must name a recorded deposit count.".format(
                        entry.get("custody_entry_id")
                    )
                )
        elif entry.get("entry_type") == "OUTBOUND_DISPATCH":
            if dispatches.get(_order_key(entry.get("reference_id") or "", int(entry.get("reference_version") or 0))) is None:
                raise ValueError(
                    "vault custody entry {}: reference_version must name a dispatch-order version of {}.".format(
                        entry.get("custody_entry_id"), entry.get("reference_id")
                    )
                )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------
class SaginawCashCenter:
    """Cash operations supervisor's console at Saginaw Vault."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # ---------------- internal helpers ----------------
    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return datetime(2026, 9, 14, 13, 0, tzinfo=timezone.utc)
        return parsed

    def _business_date(self) -> str:
        return _detroit_date(self._now()).isoformat()

    def _order_record(self, order_id: str, version: int) -> Optional[CashOrder]:
        return self.config.cash_orders.get(_order_key(order_id, version))

    def _current_order(self, order_id: str) -> Optional[CashOrder]:
        records = [o for o in self.config.cash_orders.values() if o.order_id == order_id]
        if not records:
            return None
        return max(records, key=lambda record: record.version)

    def _delivery_record(self, delivery_id: str, version: int) -> Optional[DepositDelivery]:
        return self.config.deposit_deliveries.get(_order_key(delivery_id, version))

    def _current_delivery(self, delivery_id: str) -> Optional[DepositDelivery]:
        records = [d for d in self.config.deposit_deliveries.values() if d.deposit_delivery_id == delivery_id]
        if not records:
            return None
        return max(records, key=lambda record: record.version)

    def _current_dispatch(self, dispatch_id: str) -> Optional[DispatchOrder]:
        records = [d for d in self.config.dispatch_orders.values() if d.dispatch_id == dispatch_id]
        if not records:
            return None
        return max(records, key=lambda record: record.version)

    def _current_advice(self, advice_id: str) -> Optional[DepositAdvice]:
        records = [a for a in self.config.deposit_advices.values() if a.advice_id == advice_id]
        if not records:
            return None
        return max(records, key=lambda record: record.version)

    def _active_advice_for_delivery(self, delivery_id: str) -> Optional[DepositAdvice]:
        """Return the current non-VOID advice whose linked count belongs to delivery_id, if any."""
        for advice_id in sorted({row.advice_id for row in self.config.deposit_advices.values()}):
            current = self._current_advice(advice_id)
            if current is None or current.status == "VOID":
                continue
            linked = self.config.deposit_counts.get(current.count_id or "")
            if linked is None:
                continue
            if linked.deposit_delivery_id == delivery_id:
                return current
        return None

    def _current_count(self, delivery_id: str) -> Optional[DepositCount]:
        records = [c for c in self.config.deposit_counts.values() if c.deposit_delivery_id == delivery_id]
        if not records:
            return None
        return max(records, key=lambda record: _seq_of(record.count_id))

    def _count_record(self, count_id: str) -> Optional[DepositCount]:
        return self.config.deposit_counts.get(count_id)

    def _handover_entry(self, dispatch_id: str, version: Optional[int] = None) -> Optional[VaultCustodyRecord]:
        entries = [
            e
            for e in self.config.vault_custody.values()
            if e.entry_type == "DOCK_HANDOVER" and e.reference_id == dispatch_id and e.status == "HANDED_OVER"
        ]
        if version is not None:
            entries = [e for e in entries if e.reference_version == version]
        if not entries:
            return None
        return max(entries, key=lambda entry: _seq_of(entry.custody_entry_id))

    def _has_handover(self, dispatch_id: str) -> bool:
        return self._handover_entry(dispatch_id) is not None

    def _outbound_entry(self, dispatch_id: str) -> Optional[VaultCustodyRecord]:
        entries = [
            e
            for e in self.config.vault_custody.values()
            if e.entry_type == "OUTBOUND_DISPATCH" and e.reference_id == dispatch_id
        ]
        if not entries:
            return None
        return max(entries, key=lambda entry: (_seq_of(entry.custody_entry_id), entry.reference_version))

    def _inbound_entry(self, delivery_id: str) -> Optional[VaultCustodyRecord]:
        entries = [
            e
            for e in self.config.vault_custody.values()
            if e.entry_type == "INBOUND_DEPOSIT" and e.reference_id == delivery_id
        ]
        if not entries:
            return None
        return max(entries, key=lambda entry: _seq_of(entry.custody_entry_id))

    def _min_bag_count(self, lines: List[OrderLine]) -> int:
        bundles = 0
        for line in lines:
            denom = self.config.denominations.get(line.denomination_code)
            if denom is None or denom.unit_type != "NOTE" or not denom.bundle_notes:
                continue
            bundles += -(-line.quantity // denom.bundle_notes)
        if bundles <= 0:
            return 1
        return max(1, -(-bundles // 16))

    def _seal_conflict(self, seal_number: str, target_dispatch_id: Optional[str], target_assembly_id: Optional[str]) -> bool:
        for record in self.config.dispatch_orders.values():
            if record.seal_number != seal_number:
                continue
            if record.status == "CANCELLED":
                return True
            if target_dispatch_id is None or record.dispatch_id != target_dispatch_id:
                return True
        for assembly in self.config.dispatch_assemblies.values():
            if assembly.state != "DRAFT":
                continue
            if assembly.seal_number != seal_number:
                continue
            if target_assembly_id is None or assembly.assembly_id != target_assembly_id:
                return True
        return False

    def _alloc_assembly_id(self):
        seq = self.config.assembly_seq
        while True:
            seq += 1
            candidate = "ASM-{:04d}".format(seq)
            if candidate not in self.config.dispatch_assemblies:
                return seq, candidate

    def _alloc_dispatch_id(self):
        seq = self.config.dispatch_seq
        taken = {record.dispatch_id for record in self.config.dispatch_orders.values()}
        business_date = self._business_date()
        while True:
            seq += 1
            candidate = "DSP-{}-{:04d}".format(business_date, seq)
            if candidate not in taken:
                return seq, candidate

    def _alloc_count_id(self):
        seq = self.config.count_seq
        while True:
            seq += 1
            candidate = "CNT-{:04d}".format(seq)
            if candidate not in self.config.deposit_counts:
                return seq, candidate

    def _alloc_advice_id(self):
        seq = self.config.advice_seq
        taken = {record.advice_id for record in self.config.deposit_advices.values()}
        business_date = self._business_date()
        while True:
            seq += 1
            candidate = "ADV-{}-{:04d}".format(business_date, seq)
            if candidate not in taken:
                return seq, candidate

    def _alloc_custody_id(self):
        seq = self.config.custody_seq
        while True:
            seq += 1
            candidate = "CUST-{:04d}".format(seq)
            if candidate not in self.config.vault_custody:
                return seq, candidate

    def _cash_order_view(self, record: CashOrder) -> dict:
        view = record.model_dump()
        current = self._current_order(record.order_id)
        view["is_current"] = current is not None and current.version == record.version
        return view

    def _deposit_delivery_view(self, record: DepositDelivery) -> dict:
        view = record.model_dump()
        current = self._current_delivery(record.deposit_delivery_id)
        view["is_current"] = current is not None and current.version == record.version
        return view

    def _advice_wire(self, record: DepositAdvice) -> dict:
        return {
            "advice_id": record.advice_id,
            "version": record.version,
            "predecessor_version": record.predecessor_version,
            "pickup_id": record.pickup_id,
            "pickup_version": record.pickup_version,
            "branch_id": record.branch_id,
            "counted_amount_cents": record.counted_amount_cents,
            "currency": record.currency,
            "discrepancy_amount_cents": record.discrepancy_amount_cents,
            "status": record.status,
        }

    def _vault_balance(self) -> List[dict]:
        totals: Dict[str, int] = {}
        for entry in sorted(self.config.vault_custody.values(), key=lambda row: _seq_of(row.custody_entry_id)):
            if entry.entry_type == "INBOUND_DEPOSIT" and entry.status == "ACTIVE":
                for line in entry.lines:
                    totals[line.denomination_code] = totals.get(line.denomination_code, 0) + line.quantity
            elif entry.entry_type == "OUTBOUND_DISPATCH" and entry.status in ("ACTIVE", "HANDED_OVER"):
                for line in entry.lines:
                    totals[line.denomination_code] = totals.get(line.denomination_code, 0) - line.quantity
        return [
            {"denomination_code": code, "quantity": totals[code]}
            for code in sorted(totals)
        ]

    # ---------------- imports ----------------
    @tool
    def import_cash_order(
        self,
        order_id: str,
        version: int,
        predecessor_version: Optional[int],
        source_allocation_id: Optional[str],
        destination_type: Literal["BRANCH", "ATM"],
        destination_id: str,
        currency: str,
        lines: List[dict],
        total_amount_cents: int,
        requested_delivery_date: str,
        status: Literal["CONFIRMED", "CORRECTED", "CANCELLED"],
    ) -> dict:
        """Import one SaginawCommerce cash-order wire version and preserve it verbatim as bank authorization.

        Validates currency, the destination pair, positive line quantities, the line-value total, the version
        and predecessor chain, and the status enum. An exact duplicate or a conflicting order_id plus version
        is refused without any write; received versions are never edited and currentness is the highest version.

        Args:
            order_id: Exact bank cash-order business ID, such as CASH-2026-09-14-001.
            version: Integer order version starting at 1; the highest version for an order_id is current.
            predecessor_version: Null for version 1; otherwise the exact replaced version, which must equal version-1.
            source_allocation_id: Null for a branch order; the opaque ATM allocation ID for an ATM order.
            destination_type: BRANCH or ATM; selects which kind of location_id destination_id must be.
            destination_id: Exact branch location_id (BRANCH) or ATM site location_id (ATM).
            currency: Must be USD.
            lines: Ordered array of objects with denomination_code and a positive integer quantity.
            total_amount_cents: Integer USD cents; must equal the sum of quantity times denomination value.
            requested_delivery_date: YYYY-MM-DD calendar date in America/Detroit.
            status: CONFIRMED, CORRECTED, or CANCELLED.

        Returns:
            The stored cash-order wire fields plus is_current, or an error envelope with code duplicate_import,
            version_conflict, or a validation code.
        """
        if not _is_nonempty_str(order_id):
            return _error("invalid_parameter", "order_id must be a non-empty exact string.", "order_id")
        if not _is_int(version) or version < 1:
            return _error("invalid_parameter", "version must be an integer of at least 1.", "version")
        if predecessor_version is not None and (not _is_int(predecessor_version) or predecessor_version < 1):
            return _error("invalid_parameter", "predecessor_version must be null or a positive integer.", "predecessor_version")
        if version == 1 and predecessor_version is not None:
            return _error("invalid_parameter", "predecessor_version must be null for version 1.", "predecessor_version")
        if version > 1 and predecessor_version != version - 1:
            return _error(
                "invalid_parameter",
                "predecessor_version must equal {} for version {}.".format(version - 1, version),
                "predecessor_version",
            )
        if source_allocation_id is not None and not _is_str(source_allocation_id):
            return _error("invalid_parameter", "source_allocation_id must be null or an exact string.", "source_allocation_id")
        if destination_type not in ("BRANCH", "ATM"):
            return _error("invalid_parameter", "destination_type must be BRANCH or ATM.", "destination_type")
        if not _is_nonempty_str(destination_id):
            return _error("invalid_parameter", "destination_id must be a non-empty exact location ID.", "destination_id")
        location = self.config.locations.get(destination_id)
        if location is None or location.location_type != destination_type:
            return _error(
                "invalid_destination",
                "destination_id must name a {} location; accepted values are {}.".format(
                    destination_type,
                    sorted(k for k, v in self.config.locations.items() if v.location_type == destination_type),
                ),
                "destination_id",
            )
        if currency != "USD":
            return _error("invalid_parameter", "currency must be USD.", "currency")
        if status not in ("CONFIRMED", "CORRECTED", "CANCELLED"):
            return _error("invalid_parameter", "status must be CONFIRMED, CORRECTED, or CANCELLED.", "status")
        if not isinstance(lines, list) or not lines:
            return _error("invalid_parameter", "lines must be a non-empty ordered array of denomination lines.", "lines")
        parsed_lines: List[OrderLine] = []
        expected_total = 0
        for index, raw in enumerate(lines):
            if not isinstance(raw, dict):
                return _error(
                    "invalid_parameter",
                    "lines[{}] must be an object with denomination_code and quantity.".format(index),
                    "lines",
                )
            code = raw.get("denomination_code")
            quantity = raw.get("quantity")
            if not _is_nonempty_str(code) or code not in self.config.denominations:
                return _error(
                    "invalid_denomination",
                    "lines[{}].denomination_code must be one of {}.".format(
                        index, sorted(self.config.denominations)
                    ),
                    "lines",
                )
            if not _is_int(quantity) or quantity <= 0:
                return _error("invalid_parameter", "lines[{}].quantity must be a positive integer.".format(index), "lines")
            expected_total += quantity * self.config.denominations[code].value_cents
            parsed_lines.append(OrderLine(denomination_code=code, quantity=quantity))
        if not _is_int(total_amount_cents) or total_amount_cents != expected_total:
            return _error(
                "inconsistent_total",
                "total_amount_cents must equal the sum of line values ({}).".format(expected_total),
                "total_amount_cents",
            )
        if not _is_str(requested_delivery_date):
            return _error(
                "invalid_date", "requested_delivery_date must be a YYYY-MM-DD calendar date.", "requested_delivery_date"
            )
        try:
            delivery_day = date.fromisoformat(requested_delivery_date)
        except ValueError:
            return _error(
                "invalid_date", "requested_delivery_date must be a YYYY-MM-DD calendar date.", "requested_delivery_date"
            )

        record = CashOrder(
            order_id=order_id,
            version=version,
            predecessor_version=predecessor_version,
            source_allocation_id=source_allocation_id,
            destination_type=destination_type,
            destination_id=destination_id,
            currency=currency,
            lines=parsed_lines,
            total_amount_cents=total_amount_cents,
            requested_delivery_date=delivery_day.isoformat(),
            status=status,
        )
        key = _order_key(order_id, version)
        existing = self.config.cash_orders.get(key)
        if existing is not None:
            if existing == record:
                return _error(
                    "duplicate_import", "Exact duplicate cash order version already exists.", "version"
                )
            return _error(
                "version_conflict",
                "order_id {} version {} already exists with different values.".format(order_id, version),
                "version",
            )
        self.config.cash_orders[key] = record
        return self._cash_order_view(record)

    @tool
    def import_deposit_delivery(
        self,
        deposit_delivery_id: str,
        version: int,
        predecessor_version: Optional[int],
        pickup_id: str,
        pickup_version: int,
        branch_id: str,
        bag_count: int,
        declared_amount_cents: int,
        currency: str,
        seal_number: str,
        delivered_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["DELIVERED", "CORRECTED", "VOID"],
    ) -> dict:
        """Import one SentinelArmored deposit-delivery wire version and preserve it verbatim for counting.

        Validates currency, the shipping branch, bag count, declared amount, the branch-applied seal, the
        timezone-aware delivery instant, the version and predecessor chain, and the status enum. An exact
        duplicate or a conflicting ID plus version is refused without a write; a current VOID version makes
        the delivery uncountable without erasing earlier counts or advices.

        Args:
            deposit_delivery_id: Exact deposit-delivery business ID, such as DEPDEL-2026-09-16-0187.
            version: Integer version starting at 1; the highest version for the ID is current.
            predecessor_version: Null for version 1; otherwise the exact replaced version, which must equal version-1.
            pickup_id: Exact bank deposit pickup ID carried forward unchanged.
            pickup_version: Exact bank deposit pickup version carried forward unchanged.
            branch_id: Exact BRANCH location_id of the shipping branch.
            bag_count: Integer sealed bag count; must be at least 1.
            declared_amount_cents: Bank-declared integer USD cents in the sealed bags; non-negative.
            currency: Must be USD.
            seal_number: Exact branch-applied seal string; preserved as received.
            delivered_at: Timezone-aware ISO 8601 instant when the carrier delivered the bags to the vault.
            status: DELIVERED, CORRECTED, or VOID.

        Returns:
            The stored deposit-delivery wire fields plus is_current, or an error envelope with code
            duplicate_import, version_conflict, or a validation code.
        """
        if not _is_nonempty_str(deposit_delivery_id):
            return _error(
                "invalid_parameter", "deposit_delivery_id must be a non-empty exact string.", "deposit_delivery_id"
            )
        if not _is_int(version) or version < 1:
            return _error("invalid_parameter", "version must be an integer of at least 1.", "version")
        if predecessor_version is not None and (not _is_int(predecessor_version) or predecessor_version < 1):
            return _error("invalid_parameter", "predecessor_version must be null or a positive integer.", "predecessor_version")
        if version == 1 and predecessor_version is not None:
            return _error("invalid_parameter", "predecessor_version must be null for version 1.", "predecessor_version")
        if version > 1 and predecessor_version != version - 1:
            return _error(
                "invalid_parameter",
                "predecessor_version must equal {} for version {}.".format(version - 1, version),
                "predecessor_version",
            )
        if not _is_nonempty_str(pickup_id):
            return _error("invalid_parameter", "pickup_id must be a non-empty exact string.", "pickup_id")
        if not _is_int(pickup_version) or pickup_version < 1:
            return _error("invalid_parameter", "pickup_version must be an integer of at least 1.", "pickup_version")
        if not _is_nonempty_str(branch_id):
            return _error("invalid_parameter", "branch_id must be a non-empty exact location ID.", "branch_id")
        branch = self.config.locations.get(branch_id)
        if branch is None or branch.location_type != "BRANCH":
            return _error(
                "invalid_destination",
                "branch_id must name a BRANCH location; accepted values are {}.".format(
                    sorted(k for k, v in self.config.locations.items() if v.location_type == "BRANCH")
                ),
                "branch_id",
            )
        if not _is_int(bag_count) or bag_count < 1:
            return _error("invalid_parameter", "bag_count must be an integer of at least 1.", "bag_count")
        if not _is_int(declared_amount_cents) or declared_amount_cents < 0:
            return _error("invalid_parameter", "declared_amount_cents must be a non-negative integer.", "declared_amount_cents")
        if currency != "USD":
            return _error("invalid_parameter", "currency must be USD.", "currency")
        if not _is_nonempty_str(seal_number):
            return _error("invalid_parameter", "seal_number must be a non-empty exact string.", "seal_number")
        if _parse_instant(delivered_at) is None:
            return _error(
                "invalid_timestamp",
                "delivered_at must be a timezone-aware ISO 8601 instant.",
                "delivered_at",
            )
        if status not in ("DELIVERED", "CORRECTED", "VOID"):
            return _error("invalid_parameter", "status must be DELIVERED, CORRECTED, or VOID.", "status")

        record = DepositDelivery(
            deposit_delivery_id=deposit_delivery_id,
            version=version,
            predecessor_version=predecessor_version,
            pickup_id=pickup_id,
            pickup_version=pickup_version,
            branch_id=branch_id,
            bag_count=bag_count,
            declared_amount_cents=declared_amount_cents,
            currency=currency,
            seal_number=seal_number,
            delivered_at=delivered_at,
            status=status,
        )
        key = _order_key(deposit_delivery_id, version)
        existing = self.config.deposit_deliveries.get(key)
        if existing is not None:
            if existing == record:
                return _error(
                    "duplicate_import", "Exact duplicate deposit delivery version already exists.", "version"
                )
            return _error(
                "version_conflict",
                "deposit_delivery_id {} version {} already exists with different values.".format(
                    deposit_delivery_id, version
                ),
                "version",
            )
        self.config.deposit_deliveries[key] = record
        return self._deposit_delivery_view(record)

    # ---------------- dispatch assembly ----------------
    @tool
    def save_dispatch_assembly(
        self,
        order_id: str,
        order_version: int,
        bag_count: int,
        seal_number: str,
        scheduled_pickup_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        scheduled_delivery_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        assembly_id: Optional[str] = None,
        dispatch_id: Optional[str] = None,
        predecessor_version: Optional[int] = None,
    ) -> dict:
        """Create or edit an unsent dispatch assembly for a new dispatch or a correction.

        The named cash order version must be the current version for that order_id with status CONFIRMED;
        vault_id, destination, currency, and total are derived from it. The bag count must reach the bundle
        capacity minimum, the seal must be unused by other dispatches and drafts, pickup must precede delivery,
        and delivery must fall on or before the order requested_delivery_date in America/Detroit. Supplying
        dispatch_id plus predecessor_version equal to the dispatch's current version prepares a CORRECTED
        draft; after a local dock handover those four derived fields may not change.

        Args:
            order_id: Exact cash order business ID to pin.
            order_version: Exact cash order version to pin; must be the current CONFIRMED version.
            bag_count: Integer sealed bag count; at least the computed bundle capacity minimum.
            seal_number: Exact tamper-evident seal string reserved for this assembly.
            scheduled_pickup_at: Timezone-aware ISO 8601 instant for carrier pickup.
            scheduled_delivery_at: Timezone-aware ISO 8601 instant for destination delivery.
            assembly_id: Existing DRAFT assembly to edit; omit to create a new assembly.
            dispatch_id: Existing dispatch business ID when preparing a correction; omit for a new dispatch.
            predecessor_version: Current dispatch version to replace; must accompany dispatch_id.

        Returns:
            The local assembly object with state DRAFT, or an error envelope such as order_not_dispatchable,
            seal_conflict, invalid_schedule, or invalid_bag_count.
        """
        if assembly_id is not None and not _is_nonempty_str(assembly_id):
            return _error("invalid_parameter", "assembly_id must be an exact local assembly ID.", "assembly_id")
        if dispatch_id is not None and not _is_nonempty_str(dispatch_id):
            return _error("invalid_parameter", "dispatch_id must be null or an exact dispatch ID.", "dispatch_id")
        if predecessor_version is not None and (not _is_int(predecessor_version) or predecessor_version < 1):
            return _error("invalid_parameter", "predecessor_version must be null or a positive integer.", "predecessor_version")
        if not _is_nonempty_str(order_id):
            return _error("invalid_parameter", "order_id must be a non-empty exact string.", "order_id")
        if not _is_int(order_version) or order_version < 1:
            return _error("invalid_parameter", "order_version must be an integer of at least 1.", "order_version")
        if not _is_int(bag_count) or bag_count < 1:
            return _error("invalid_parameter", "bag_count must be an integer of at least 1.", "bag_count")
        if not _is_nonempty_str(seal_number):
            return _error("invalid_parameter", "seal_number must be a non-empty exact string.", "seal_number")
        pickup_dt = _parse_instant(scheduled_pickup_at)
        if pickup_dt is None:
            return _error("invalid_timestamp", "scheduled_pickup_at must be a timezone-aware ISO 8601 instant.", "scheduled_pickup_at")
        delivery_dt = _parse_instant(scheduled_delivery_at)
        if delivery_dt is None:
            return _error("invalid_timestamp", "scheduled_delivery_at must be a timezone-aware ISO 8601 instant.", "scheduled_delivery_at")
        if not pickup_dt < delivery_dt:
            return _error(
                "invalid_schedule", "scheduled_pickup_at must be before scheduled_delivery_at.", "scheduled_pickup_at"
            )

        order = self._order_record(order_id, order_version)
        if order is None:
            return _error(
                "unknown_cash_order",
                "No cash order version {} has been received for {}.".format(order_version, order_id),
                "order_version",
            )
        current_order = self._current_order(order_id)
        if current_order is None or current_order.version != order_version or order.status != "CONFIRMED":
            return _error(
                "order_not_dispatchable",
                "The named cash order version is not the current CONFIRMED version.",
                "order_version",
            )
        try:
            requested_day = date.fromisoformat(order.requested_delivery_date)
        except ValueError:
            return _error("order_not_dispatchable", "The named cash order version has no valid requested_delivery_date.", "order_version")
        if _detroit_date(delivery_dt) > requested_day:
            return _error(
                "invalid_schedule",
                "scheduled_delivery_at must fall on or before the cash order requested_delivery_date {} in America/Detroit.".format(
                    requested_day.isoformat()
                ),
                "scheduled_delivery_at",
            )
        minimum_bags = self._min_bag_count(order.lines)
        if bag_count < minimum_bags:
            return _error(
                "invalid_bag_count",
                "bag_count must be at least {} for the bundles in the named order version.".format(minimum_bags),
                "bag_count",
            )

        existing: Optional[DispatchAssembly] = None
        if assembly_id is not None:
            existing = self.config.dispatch_assemblies.get(assembly_id)
            if existing is None:
                return _error("unknown_assembly", "No dispatch assembly {} exists.".format(assembly_id), "assembly_id")
            if existing.state != "DRAFT":
                return _error(
                    "invalid_state",
                    "Only a DRAFT assembly may be edited; {} is {}.".format(assembly_id, existing.state),
                    "assembly_id",
                )

        effective_dispatch_id = existing.dispatch_id if existing is not None else None
        effective_predecessor = existing.predecessor_version if existing is not None else None
        if dispatch_id is not None or predecessor_version is not None:
            if dispatch_id is None or predecessor_version is None:
                return _error(
                    "invalid_parameter",
                    "dispatch_id and predecessor_version must be supplied together for a correction draft.",
                    "dispatch_id",
                )
            effective_dispatch_id = dispatch_id
            effective_predecessor = predecessor_version

        if effective_dispatch_id is None:
            if effective_predecessor is not None:
                return _error(
                    "invalid_parameter",
                    "predecessor_version must be null when preparing a new dispatch.",
                    "predecessor_version",
                )
            intended_status = "READY"
        else:
            current_dispatch = self._current_dispatch(effective_dispatch_id)
            if current_dispatch is None:
                return _error(
                    "unknown_dispatch",
                    "No dispatch {} exists to correct.".format(effective_dispatch_id),
                    "dispatch_id",
                )
            if current_dispatch.status == "CANCELLED":
                return _error(
                    "invalid_state",
                    "Dispatch {} is CANCELLED and terminal; it cannot be corrected.".format(effective_dispatch_id),
                    "dispatch_id",
                )
            if effective_predecessor != current_dispatch.version:
                return _error(
                    "version_conflict",
                    "predecessor_version must equal the current dispatch version {}.".format(current_dispatch.version),
                    "predecessor_version",
                )
            if self._has_handover(effective_dispatch_id):
                changed = (
                    current_dispatch.order_id != order.order_id
                    or current_dispatch.order_version != order.version
                    or current_dispatch.total_amount_cents != order.total_amount_cents
                    or current_dispatch.destination_type != order.destination_type
                    or current_dispatch.destination_id != order.destination_id
                )
                if changed:
                    return _error(
                        "invalid_state",
                        "After a local dock handover a correction may not change order_id, order_version, total_amount_cents, or destination.",
                        "order_version",
                    )
            intended_status = "CORRECTED"

        if self._seal_conflict(
            seal_number,
            effective_dispatch_id,
            existing.assembly_id if existing is not None else None,
        ):
            return _error(
                "seal_conflict",
                "seal_number {} is already held by another dispatch or draft assembly, or retired by a cancellation.".format(
                    seal_number
                ),
                "seal_number",
            )

        values = {
            "state": "DRAFT",
            "dispatch_id": effective_dispatch_id,
            "predecessor_version": effective_predecessor,
            "order_id": order.order_id,
            "order_version": order.version,
            "vault_id": "VLT-SAG-01",
            "destination_type": order.destination_type,
            "destination_id": order.destination_id,
            "currency": order.currency,
            "total_amount_cents": order.total_amount_cents,
            "bag_count": bag_count,
            "seal_number": seal_number,
            "scheduled_pickup_at": scheduled_pickup_at,
            "scheduled_delivery_at": scheduled_delivery_at,
            "intended_status": intended_status,
        }
        if existing is None:
            seq, new_id = self._alloc_assembly_id()
            record = DispatchAssembly(assembly_id=new_id, **values)
            self.config.dispatch_assemblies[new_id] = record
            self.config.assembly_seq = seq
        else:
            record = existing.model_copy(update=values)
            self.config.dispatch_assemblies[existing.assembly_id] = record
        return record.model_dump()

    @tool
    def discard_dispatch_assembly(self, assembly_id: str) -> dict:
        """Discard an unsent dispatch draft and release its reserved seal.

        Args:
            assembly_id: Exact local DRAFT assembly to discard.

        Returns:
            The discarded assembly object with state DISCARDED, or an error envelope (unknown_assembly or
            invalid_state when the assembly is missing, EXPORTED, or already DISCARDED).
        """
        if not _is_nonempty_str(assembly_id):
            return _error("invalid_parameter", "assembly_id must be a non-empty exact string.", "assembly_id")
        existing = self.config.dispatch_assemblies.get(assembly_id)
        if existing is None:
            return _error("unknown_assembly", "No dispatch assembly {} exists.".format(assembly_id), "assembly_id")
        if existing.state != "DRAFT":
            return _error(
                "invalid_state",
                "Only a DRAFT assembly may be discarded; {} is {}.".format(assembly_id, existing.state),
                "assembly_id",
            )
        record = existing.model_copy(update={"state": "DISCARDED"})
        self.config.dispatch_assemblies[assembly_id] = record
        return record.model_dump()

    @tool
    def export_dispatch_order(
        self,
        assembly_id: Optional[str] = None,
        cancel_dispatch_id: Optional[str] = None,
    ) -> dict:
        """Export a prepared assembly as dispatch version 1 READY or a later CORRECTED version, or cancel an existing dispatch.

        Supply exactly one of assembly_id or cancel_dispatch_id. A DRAFT assembly is revalidated against the
        current CONFIRMED cash order, derived amount and destination, bag-count minimum, seal uniqueness, and
        schedule, then marked EXPORTED and its outbound vault custody recorded. Cancellation writes a new
        CANCELLED version copying the prior wire fields and releases custody only when no dock handover exists.

        Args:
            assembly_id: Prepared DRAFT assembly to export as READY or CORRECTED.
            cancel_dispatch_id: Existing dispatch business ID to cancel as a new CANCELLED version.

        Returns:
            The dispatch-order wire object for the new version, or an error envelope such as invalid_parameter,
            unknown_assembly, order_not_dispatchable, seal_conflict, or invalid_state.
        """
        if (assembly_id is None) == (cancel_dispatch_id is None):
            return _error(
                "invalid_parameter", "Supply exactly one of assembly_id or cancel_dispatch_id.", "assembly_id"
            )

        if cancel_dispatch_id is not None:
            if not _is_nonempty_str(cancel_dispatch_id):
                return _error("invalid_parameter", "cancel_dispatch_id must be an exact dispatch ID.", "cancel_dispatch_id")
            current = self._current_dispatch(cancel_dispatch_id)
            if current is None:
                return _error(
                    "unknown_dispatch", "No dispatch {} exists.".format(cancel_dispatch_id), "cancel_dispatch_id"
                )
            if current.status == "CANCELLED":
                return _error(
                    "invalid_state",
                    "Dispatch {} is already CANCELLED and terminal.".format(cancel_dispatch_id),
                    "cancel_dispatch_id",
                )
            new_version = current.version + 1
            key = _order_key(cancel_dispatch_id, new_version)
            if key in self.config.dispatch_orders:
                return _error(
                    "version_conflict",
                    "dispatch_id {} version {} already exists.".format(cancel_dispatch_id, new_version),
                    "cancel_dispatch_id",
                )
            data = current.model_dump()
            data.update(
                version=new_version,
                predecessor_version=current.version,
                status="CANCELLED",
            )
            record = DispatchOrder(**data)
            self.config.dispatch_orders[key] = record
            if not self._has_handover(cancel_dispatch_id):
                outbound = self._outbound_entry(cancel_dispatch_id)
                if outbound is not None and outbound.status == "ACTIVE":
                    self.config.vault_custody[outbound.custody_entry_id] = outbound.model_copy(
                        update={"status": "RELEASED"}
                    )
            return record.model_dump()

        if not _is_nonempty_str(assembly_id):
            return _error("invalid_parameter", "assembly_id must be an exact local assembly ID.", "assembly_id")
        assembly = self.config.dispatch_assemblies.get(assembly_id)
        if assembly is None:
            return _error("unknown_assembly", "No dispatch assembly {} exists.".format(assembly_id), "assembly_id")
        if assembly.state != "DRAFT":
            return _error(
                "invalid_state",
                "Only a DRAFT assembly may be exported; {} is {}.".format(assembly_id, assembly.state),
                "assembly_id",
            )
        order = self._order_record(assembly.order_id, assembly.order_version)
        current_order = self._current_order(assembly.order_id)
        if (
            order is None
            or current_order is None
            or current_order.version != assembly.order_version
            or order.status != "CONFIRMED"
        ):
            return _error(
                "order_not_dispatchable",
                "The assembly no longer names the current CONFIRMED cash order version.",
                "assembly_id",
            )
        if (
            assembly.vault_id != "VLT-SAG-01"
            or assembly.destination_type != order.destination_type
            or assembly.destination_id != order.destination_id
            or assembly.currency != order.currency
            or assembly.total_amount_cents != order.total_amount_cents
        ):
            return _error(
                "invalid_state",
                "The assembly no longer matches the named cash order version amount, destination, or vault.",
                "assembly_id",
            )
        minimum_bags = self._min_bag_count(order.lines)
        if assembly.bag_count < minimum_bags:
            return _error(
                "invalid_bag_count",
                "bag_count must be at least {} for the bundles in the named order version.".format(minimum_bags),
                "assembly_id",
            )
        if self._seal_conflict(assembly.seal_number, assembly.dispatch_id, assembly.assembly_id):
            return _error(
                "seal_conflict",
                "seal_number {} is already held by another dispatch or draft assembly, or retired by a cancellation.".format(
                    assembly.seal_number
                ),
                "assembly_id",
            )
        pickup_dt = _parse_instant(assembly.scheduled_pickup_at)
        delivery_dt = _parse_instant(assembly.scheduled_delivery_at)
        if pickup_dt is None or delivery_dt is None:
            return _error("invalid_timestamp", "The assembly schedule is not a pair of timezone-aware instants.", "assembly_id")
        if not pickup_dt < delivery_dt:
            return _error(
                "invalid_schedule", "scheduled_pickup_at must be before scheduled_delivery_at.", "assembly_id"
            )
        try:
            requested_day = date.fromisoformat(order.requested_delivery_date)
        except ValueError:
            return _error("order_not_dispatchable", "The named cash order version has no valid requested_delivery_date.", "assembly_id")
        if _detroit_date(delivery_dt) > requested_day:
            return _error(
                "invalid_schedule",
                "scheduled_delivery_at must fall on or before the cash order requested_delivery_date {} in America/Detroit.".format(
                    requested_day.isoformat()
                ),
                "assembly_id",
            )

        expected_intended = "READY" if assembly.dispatch_id is None else "CORRECTED"
        if assembly.intended_status != expected_intended:
            return _error(
                "invalid_state",
                "The assembly intended_status must be {} for the dispatch it names.".format(expected_intended),
                "assembly_id",
            )

        if assembly.dispatch_id is None:
            seq, new_dispatch_id = self._alloc_dispatch_id()
            new_version = 1
            predecessor = None
            status = "READY"
        else:
            current_dispatch = self._current_dispatch(assembly.dispatch_id)
            if current_dispatch is None:
                return _error(
                    "unknown_dispatch",
                    "No dispatch {} exists to correct.".format(assembly.dispatch_id),
                    "assembly_id",
                )
            if current_dispatch.status == "CANCELLED":
                return _error(
                    "invalid_state",
                    "Dispatch {} is CANCELLED and terminal.".format(assembly.dispatch_id),
                    "assembly_id",
                )
            if current_dispatch.version != assembly.predecessor_version:
                return _error(
                    "version_conflict",
                    "The assembly predecessor_version must equal the current dispatch version {}.".format(
                        current_dispatch.version
                    ),
                    "assembly_id",
                )
            if self._has_handover(assembly.dispatch_id):
                changed = (
                    current_dispatch.order_id != assembly.order_id
                    or current_dispatch.order_version != assembly.order_version
                    or current_dispatch.total_amount_cents != assembly.total_amount_cents
                    or current_dispatch.destination_type != assembly.destination_type
                    or current_dispatch.destination_id != assembly.destination_id
                )
                if changed:
                    return _error(
                        "invalid_state",
                        "After a local dock handover a correction may not change order_id, order_version, total_amount_cents, or destination.",
                        "assembly_id",
                    )
            seq = None
            new_dispatch_id = assembly.dispatch_id
            new_version = current_dispatch.version + 1
            predecessor = current_dispatch.version
            status = "CORRECTED"

        key = _order_key(new_dispatch_id, new_version)
        if key in self.config.dispatch_orders:
            return _error(
                "version_conflict",
                "dispatch_id {} version {} already exists.".format(new_dispatch_id, new_version),
                "assembly_id",
            )

        record = DispatchOrder(
            dispatch_id=new_dispatch_id,
            version=new_version,
            predecessor_version=predecessor,
            order_id=assembly.order_id,
            order_version=assembly.order_version,
            vault_id="VLT-SAG-01",
            destination_type=assembly.destination_type,
            destination_id=assembly.destination_id,
            currency=assembly.currency,
            total_amount_cents=assembly.total_amount_cents,
            bag_count=assembly.bag_count,
            seal_number=assembly.seal_number,
            scheduled_pickup_at=assembly.scheduled_pickup_at,
            scheduled_delivery_at=assembly.scheduled_delivery_at,
            status=status,
        )

        self.config.dispatch_orders[key] = record
        if seq is not None:
            self.config.dispatch_seq = seq
        self.config.dispatch_assemblies[assembly.assembly_id] = assembly.model_copy(update={"state": "EXPORTED"})

        if not self._has_handover(new_dispatch_id):
            prior_entry = self._outbound_entry(new_dispatch_id)
            predecessor_entry_id = None
            if prior_entry is not None and prior_entry.status == "ACTIVE":
                self.config.vault_custody[prior_entry.custody_entry_id] = prior_entry.model_copy(
                    update={"status": "SUPERSEDED"}
                )
                predecessor_entry_id = prior_entry.custody_entry_id
            custody_seq, custody_id = self._alloc_custody_id()
            entry = VaultCustodyRecord(
                custody_entry_id=custody_id,
                entry_type="OUTBOUND_DISPATCH",
                vault_id="VLT-SAG-01",
                reference_id=new_dispatch_id,
                reference_version=new_version,
                count_id=None,
                predecessor_entry_id=predecessor_entry_id,
                currency=order.currency,
                lines=[OrderLine(denomination_code=line.denomination_code, quantity=line.quantity) for line in order.lines],
                bag_count=record.bag_count,
                seal_number=record.seal_number,
                occurred_at=self.config.current_time,
                status="ACTIVE",
            )
            self.config.vault_custody[custody_id] = entry
            self.config.custody_seq = custody_seq

        return record.model_dump()

    @tool
    def record_dock_handover(
        self,
        dispatch_id: str,
        dispatch_version: int,
        handed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        bag_count: int,
        seal_number: str,
        handover_id: Optional[str] = None,
    ) -> dict:
        """Record a local dock handover note for a current dispatch version and mark local custody handed over.

        The dispatch version must be the current version with status READY or CORRECTED, bag_count and
        seal_number must match it, and handed_at must be a timezone-aware instant no later than current_time.
        The note is local custody evidence only: it never asserts carrier pickup, carrier acceptance, or
        destination receipt, and it does not change the dispatch wire.

        Args:
            dispatch_id: Exact dispatch business ID whose bags are handed over at the vault dock.
            dispatch_version: Exact dispatch version being handed over; must be current.
            handed_at: Timezone-aware ISO 8601 instant of the local dock handover; not after current_time.
            bag_count: Bag count observed at handover; must match the dispatch version.
            seal_number: Seal observed at handover; must match the dispatch version.
            handover_id: Existing DOCK_HANDOVER entry to correct; omit to create a new handover note.

        Returns:
            The new custody entry object with entry_type DOCK_HANDOVER and status HANDED_OVER, or an error
            envelope such as invalid_state, unknown_dispatch, or invalid_timestamp.
        """
        if not _is_nonempty_str(dispatch_id):
            return _error("invalid_parameter", "dispatch_id must be a non-empty exact string.", "dispatch_id")
        if not _is_int(dispatch_version) or dispatch_version < 1:
            return _error("invalid_parameter", "dispatch_version must be an integer of at least 1.", "dispatch_version")
        handed_dt = _parse_instant(handed_at)
        if handed_dt is None:
            return _error("invalid_timestamp", "handed_at must be a timezone-aware ISO 8601 instant.", "handed_at")
        if not _is_int(bag_count) or bag_count < 1:
            return _error("invalid_parameter", "bag_count must be an integer of at least 1.", "bag_count")
        if not _is_nonempty_str(seal_number):
            return _error("invalid_parameter", "seal_number must be a non-empty exact string.", "seal_number")
        if handover_id is not None and not _is_nonempty_str(handover_id):
            return _error("invalid_parameter", "handover_id must be null or an exact custody entry ID.", "handover_id")

        dispatch = self.config.dispatch_orders.get(_order_key(dispatch_id, dispatch_version))
        if dispatch is None:
            return _error(
                "unknown_dispatch",
                "No dispatch {} version {} has been exported.".format(dispatch_id, dispatch_version),
                "dispatch_version",
            )
        current = self._current_dispatch(dispatch_id)
        if current is None or current.version != dispatch_version:
            return _error(
                "invalid_state",
                "The dispatch version is not current (current version is {}).".format(current.version if current else "none"),
                "dispatch_version",
            )
        if dispatch.status not in ("READY", "CORRECTED"):
            return _error(
                "invalid_state",
                "The dispatch version is {} and cannot be handed over.".format(dispatch.status),
                "dispatch_version",
            )
        if handed_dt > self._now():
            return _error("invalid_timestamp", "handed_at must not be after current_time.", "handed_at")
        if bag_count != dispatch.bag_count:
            return _error(
                "invalid_state",
                "bag_count must match the dispatch version value {}.".format(dispatch.bag_count),
                "bag_count",
            )
        if seal_number != dispatch.seal_number:
            return _error(
                "invalid_state",
                "seal_number must match the dispatch version value {}.".format(dispatch.seal_number),
                "seal_number",
            )

        prior_entry_id = None
        if handover_id is None:
            existing_note = self._handover_entry(dispatch_id, dispatch_version)
            if existing_note is not None:
                return _error(
                    "invalid_state",
                    "A dock handover note {} already exists for this dispatch version; supply handover_id to correct it.".format(
                        existing_note.custody_entry_id
                    ),
                    "handover_id",
                )
        else:
            existing_note = self.config.vault_custody.get(handover_id)
            if (
                existing_note is None
                or existing_note.entry_type != "DOCK_HANDOVER"
                or existing_note.reference_id != dispatch_id
                or existing_note.reference_version != dispatch_version
                or existing_note.status != "HANDED_OVER"
            ):
                return _error(
                    "invalid_state",
                    "handover_id must name an active DOCK_HANDOVER entry for this dispatch version.",
                    "handover_id",
                )
            prior_entry_id = existing_note.custody_entry_id

        seq, entry_id = self._alloc_custody_id()
        entry = VaultCustodyRecord(
            custody_entry_id=entry_id,
            entry_type="DOCK_HANDOVER",
            vault_id="VLT-SAG-01",
            reference_id=dispatch_id,
            reference_version=dispatch_version,
            count_id=None,
            predecessor_entry_id=prior_entry_id,
            currency=dispatch.currency,
            lines=[],
            bag_count=bag_count,
            seal_number=seal_number,
            occurred_at=handed_at,
            status="HANDED_OVER",
        )
        self.config.vault_custody[entry_id] = entry
        self.config.custody_seq = seq

        if prior_entry_id is not None:
            prior_note = self.config.vault_custody[prior_entry_id]
            self.config.vault_custody[prior_entry_id] = prior_note.model_copy(update={"status": "SUPERSEDED"})

        outbound = self._outbound_entry(dispatch_id)
        if outbound is not None and outbound.status == "ACTIVE":
            self.config.vault_custody[outbound.custody_entry_id] = outbound.model_copy(
                update={"status": "HANDED_OVER"}
            )
        return entry.model_dump()

    # ---------------- deposit counting and advice ----------------
    @tool
    def record_deposit_count(
        self,
        deposit_delivery_id: str,
        deposit_delivery_version: int,
        lines: List[dict],
        counted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Record a local per-denomination count for a current non-VOID deposit delivery and book the credit.

        The delivery version must be the current version with status DELIVERED or CORRECTED; counted_at must
        be a timezone-aware instant at or after delivered_at, no later than current_time, and not before the
        prior count of the same delivery. Credited quantity times denomination value gives counted_amount_cents;
        counterfeit pieces are excluded and surface only through discrepancy_amount_cents = counted - declared.
        A new count supersedes the prior inbound vault custody contribution for that delivery.

        Args:
            deposit_delivery_id: Exact deposit-delivery business ID to count.
            deposit_delivery_version: Exact current deposit-delivery version to count.
            lines: Ordered array of objects with denomination_code, non-negative integer quantity, and optional
                counterfeit_quantity (default 0); at least one piece must be present.
            counted_at: Timezone-aware ISO 8601 instant when the count was taken.

        Returns:
            The local count object (count_id, copied pickup and branch fields, lines, counted and discrepancy
            amounts, counted_at), or an error envelope such as delivery_not_countable or invalid_timestamp.
        """
        if not _is_nonempty_str(deposit_delivery_id):
            return _error(
                "invalid_parameter", "deposit_delivery_id must be a non-empty exact string.", "deposit_delivery_id"
            )
        if not _is_int(deposit_delivery_version) or deposit_delivery_version < 1:
            return _error(
                "invalid_parameter",
                "deposit_delivery_version must be an integer of at least 1.",
                "deposit_delivery_version",
            )
        counted_dt = _parse_instant(counted_at)
        if counted_dt is None:
            return _error("invalid_timestamp", "counted_at must be a timezone-aware ISO 8601 instant.", "counted_at")
        if not isinstance(lines, list) or not lines:
            return _error("invalid_parameter", "lines must be a non-empty ordered array of count lines.", "lines")

        delivery = self._delivery_record(deposit_delivery_id, deposit_delivery_version)
        if delivery is None:
            return _error(
                "unknown_deposit_delivery",
                "No deposit delivery {} version {} has been received.".format(deposit_delivery_id, deposit_delivery_version),
                "deposit_delivery_version",
            )
        current = self._current_delivery(deposit_delivery_id)
        if current is None or current.version != deposit_delivery_version:
            return _error(
                "delivery_not_countable",
                "The deposit delivery is not current (current version is {}).".format(current.version if current else "none"),
                "deposit_delivery_version",
            )
        if delivery.status not in ("DELIVERED", "CORRECTED"):
            return _error(
                "delivery_not_countable",
                "The deposit delivery is {} and cannot be counted.".format(delivery.status),
                "deposit_delivery_version",
            )
        delivered_dt = _parse_instant(delivery.delivered_at)
        if delivered_dt is None:
            return _error("delivery_not_countable", "The deposit delivery has no valid delivered_at instant.", "deposit_delivery_version")
        if counted_dt < delivered_dt:
            return _error(
                "invalid_timestamp",
                "counted_at must be at or after the delivery delivered_at instant {}.".format(delivery.delivered_at),
                "counted_at",
            )
        if counted_dt > self._now():
            return _error("invalid_timestamp", "counted_at must not be after current_time.", "counted_at")
        prior_count = self._current_count(deposit_delivery_id)
        if prior_count is not None:
            prior_dt = _parse_instant(prior_count.counted_at)
            if prior_dt is not None and counted_dt < prior_dt:
                return _error(
                    "invalid_timestamp",
                    "counted_at must be at or after the prior count instant {}.".format(prior_count.counted_at),
                    "counted_at",
                )

        parsed_lines: List[CountLine] = []
        counted_amount = 0
        total_pieces = 0
        for index, raw in enumerate(lines):
            if not isinstance(raw, dict):
                return _error(
                    "invalid_parameter",
                    "lines[{}] must be an object with denomination_code and quantity.".format(index),
                    "lines",
                )
            code = raw.get("denomination_code")
            quantity = raw.get("quantity")
            counterfeit = raw.get("counterfeit_quantity", 0)
            if counterfeit is None:
                counterfeit = 0
            if not _is_nonempty_str(code) or code not in self.config.denominations:
                return _error(
                    "invalid_denomination",
                    "lines[{}].denomination_code must be one of {}.".format(index, sorted(self.config.denominations)),
                    "lines",
                )
            if not _is_int(quantity) or quantity < 0:
                return _error(
                    "invalid_parameter", "lines[{}].quantity must be a non-negative integer.".format(index), "lines"
                )
            if not _is_int(counterfeit) or counterfeit < 0:
                return _error(
                    "invalid_parameter",
                    "lines[{}].counterfeit_quantity must be a non-negative integer.".format(index),
                    "lines",
                )
            total_pieces += quantity + counterfeit
            counted_amount += quantity * self.config.denominations[code].value_cents
            parsed_lines.append(
                CountLine(denomination_code=code, quantity=quantity, counterfeit_quantity=counterfeit)
            )
        if total_pieces <= 0:
            return _error(
                "invalid_parameter",
                "The count must include at least one credited or counterfeit piece.",
                "lines",
            )

        seq, count_id = self._alloc_count_id()
        record = DepositCount(
            count_id=count_id,
            deposit_delivery_id=delivery.deposit_delivery_id,
            deposit_delivery_version=delivery.version,
            pickup_id=delivery.pickup_id,
            pickup_version=delivery.pickup_version,
            branch_id=delivery.branch_id,
            declared_amount_cents=delivery.declared_amount_cents,
            lines=parsed_lines,
            counted_amount_cents=counted_amount,
            discrepancy_amount_cents=counted_amount - delivery.declared_amount_cents,
            counted_at=counted_at,
        )
        self.config.deposit_counts[count_id] = record
        self.config.count_seq = seq

        prior_entry = self._inbound_entry(delivery.deposit_delivery_id)
        predecessor_entry_id = None
        if prior_entry is not None and prior_entry.status == "ACTIVE":
            self.config.vault_custody[prior_entry.custody_entry_id] = prior_entry.model_copy(
                update={"status": "SUPERSEDED"}
            )
            predecessor_entry_id = prior_entry.custody_entry_id
        custody_seq, custody_id = self._alloc_custody_id()
        entry = VaultCustodyRecord(
            custody_entry_id=custody_id,
            entry_type="INBOUND_DEPOSIT",
            vault_id="VLT-SAG-01",
            reference_id=delivery.deposit_delivery_id,
            reference_version=delivery.version,
            count_id=count_id,
            predecessor_entry_id=predecessor_entry_id,
            currency=delivery.currency,
            lines=[
                OrderLine(denomination_code=line.denomination_code, quantity=line.quantity)
                for line in parsed_lines
                if line.quantity > 0
            ],
            bag_count=None,
            seal_number=None,
            occurred_at=counted_at,
            status="ACTIVE",
        )
        self.config.vault_custody[custody_id] = entry
        self.config.custody_seq = custody_seq
        return record.model_dump()

    @tool
    def export_deposit_advice(
        self,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        count_id: Optional[str] = None,
        advice_id: Optional[str] = None,
    ) -> dict:
        """Export a local count as advice version 1 FINAL, a corrected count as a later CORRECTED version, or an existing advice as VOID.

        FINAL requires count_id and no advice_id; CORRECTED requires both and a new current count whose pickup
        and branch copies match the prior advice; VOID requires advice_id only and copies the prior counted and
        discrepancy values. Every export needs a current non-VOID delivery, a current count for FINAL and
        CORRECTED, and a count not already used by an advice; a delivery already reported on a current non-VOID
        advice must be corrected through that advice_id, so a second FINAL chain is refused, and a VOID advice
        is terminal.

        Args:
            status: FINAL, CORRECTED, or VOID.
            count_id: Local count to export for FINAL or CORRECTED; omit for VOID.
            advice_id: Existing advice business ID to correct or void; omit for FINAL.

        Returns:
            The deposit-advice wire object for the new version, or an error envelope such as invalid_parameter,
            count_not_exportable, delivery_not_countable, or count_already_exported.
        """
        if status not in ("FINAL", "CORRECTED", "VOID"):
            return _error("invalid_parameter", "status must be FINAL, CORRECTED, or VOID.", "status")
        if count_id is not None and not _is_nonempty_str(count_id):
            return _error("invalid_parameter", "count_id must be null or an exact local count ID.", "count_id")
        if advice_id is not None and not _is_nonempty_str(advice_id):
            return _error("invalid_parameter", "advice_id must be null or an exact advice ID.", "advice_id")

        if status == "VOID":
            if count_id is not None:
                return _error(
                    "invalid_parameter", "count_id must be omitted when exporting a VOID advice.", "count_id"
                )
            if advice_id is None:
                return _error(
                    "invalid_parameter", "advice_id is required when exporting a VOID advice.", "advice_id"
                )
            current = self._current_advice(advice_id)
            if current is None:
                return _error("unknown_advice", "No deposit advice {} exists.".format(advice_id), "advice_id")
            if current.status == "VOID":
                return _error(
                    "invalid_state", "Deposit advice {} is already VOID and terminal.".format(advice_id), "advice_id"
                )
            new_version = current.version + 1
            key = _order_key(advice_id, new_version)
            if key in self.config.deposit_advices:
                return _error(
                    "version_conflict",
                    "advice_id {} version {} already exists.".format(advice_id, new_version),
                    "advice_id",
                )
            record = DepositAdvice(
                advice_id=current.advice_id,
                version=new_version,
                predecessor_version=current.version,
                pickup_id=current.pickup_id,
                pickup_version=current.pickup_version,
                branch_id=current.branch_id,
                counted_amount_cents=current.counted_amount_cents,
                currency=current.currency,
                discrepancy_amount_cents=current.discrepancy_amount_cents,
                status="VOID",
                count_id=current.count_id,
            )
            self.config.deposit_advices[key] = record
            return self._advice_wire(record)

        if status == "FINAL":
            if count_id is None:
                return _error(
                    "invalid_parameter", "count_id is required when exporting a FINAL advice.", "count_id"
                )
            if advice_id is not None:
                return _error(
                    "invalid_parameter", "advice_id must be omitted when exporting a FINAL advice.", "advice_id"
                )
            current = None
        else:
            if count_id is None or advice_id is None:
                return _error(
                    "invalid_parameter",
                    "count_id and advice_id are both required when exporting a CORRECTED advice.",
                    "count_id",
                )
            current = self._current_advice(advice_id)
            if current is None:
                return _error("unknown_advice", "No deposit advice {} exists.".format(advice_id), "advice_id")
            if current.status == "VOID":
                return _error(
                    "invalid_state", "Deposit advice {} is VOID and terminal.".format(advice_id), "advice_id"
                )

        count = self._count_record(count_id)
        if count is None:
            return _error("unknown_count", "No deposit count {} exists.".format(count_id), "count_id")
        latest_count = self._current_count(count.deposit_delivery_id)
        if latest_count is None or latest_count.count_id != count.count_id:
            return _error(
                "count_not_exportable",
                "The count is superseded by a later count {} for the same deposit delivery.".format(
                    latest_count.count_id if latest_count else "none"
                ),
                "count_id",
            )
        delivery = self._delivery_record(count.deposit_delivery_id, count.deposit_delivery_version)
        if delivery is None:
            return _error(
                "delivery_not_countable",
                "The counted deposit delivery version is not held.",
                "count_id",
            )
        current_delivery = self._current_delivery(count.deposit_delivery_id)
        if (
            current_delivery is None
            or current_delivery.version != count.deposit_delivery_version
            or delivery.status not in ("DELIVERED", "CORRECTED")
        ):
            return _error(
                "delivery_not_countable",
                "The deposit delivery is no longer current and countable (current version is {}).".format(
                    current_delivery.version if current_delivery else "none"
                ),
                "count_id",
            )
        for other in self.config.deposit_advices.values():
            if other.count_id == count.count_id:
                return _error(
                    "count_already_exported",
                    "Deposit count {} has already been exported on advice {} version {}.".format(
                        count.count_id, other.advice_id, other.version
                    ),
                    "count_id",
                )
        if current is None:
            blocking = self._active_advice_for_delivery(count.deposit_delivery_id)
            if blocking is not None:
                return _error(
                    "advice_exists",
                    "Deposit delivery {} is already reported on current advice {} version {}; export a CORRECTED advice for that advice_id instead of a new FINAL.".format(
                        count.deposit_delivery_id, blocking.advice_id, blocking.version
                    ),
                    "advice_id",
                )
        if current is not None:
            if (
                current.pickup_id != count.pickup_id
                or current.pickup_version != count.pickup_version
                or current.branch_id != count.branch_id
            ):
                return _error(
                    "invalid_state",
                    "The new count pickup_id, pickup_version, and branch_id must match the prior advice values.",
                    "count_id",
                )
            new_version = current.version + 1
            new_advice_id = current.advice_id
            predecessor = current.version
            seq = None
            new_status = "CORRECTED"
        else:
            seq, new_advice_id = self._alloc_advice_id()
            new_version = 1
            predecessor = None
            new_status = "FINAL"

        key = _order_key(new_advice_id, new_version)
        if key in self.config.deposit_advices:
            return _error(
                "version_conflict",
                "advice_id {} version {} already exists.".format(new_advice_id, new_version),
                "advice_id",
            )
        record = DepositAdvice(
            advice_id=new_advice_id,
            version=new_version,
            predecessor_version=predecessor,
            pickup_id=count.pickup_id,
            pickup_version=count.pickup_version,
            branch_id=count.branch_id,
            counted_amount_cents=count.counted_amount_cents,
            currency="USD",
            discrepancy_amount_cents=count.discrepancy_amount_cents,
            status=new_status,
            count_id=count.count_id,
        )
        self.config.deposit_advices[key] = record
        if seq is not None:
            self.config.advice_seq = seq
        return self._advice_wire(record)

    # ---------------- reads ----------------
    @tool
    def list_cash_orders(
        self,
        order_id: Optional[str] = None,
        version: Optional[int] = None,
        destination_type: Optional[Literal["BRANCH", "ATM"]] = None,
        destination_id: Optional[str] = None,
        status: Optional[Literal["CONFIRMED", "CORRECTED", "CANCELLED"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List imported cash-order versions with currentness flags; a pure read that never changes state.

        Args:
            order_id: Exact cash-order business ID filter.
            version: Exact version filter.
            destination_type: BRANCH or ATM filter.
            destination_id: Exact branch or ATM site location_id filter.
            status: CONFIRMED, CORRECTED, or CANCELLED filter.
            current_only: When true, return only the highest version for each order_id.
            limit: Maximum items to return; must be a non-negative integer.
            offset: Number of matching items to skip; must be a non-negative integer.

        Returns:
            An object with items (each cash-order wire field plus is_current), total, limit, and offset, or an
            error envelope for an invalid filter.
        """
        if order_id is not None and not _is_str(order_id):
            return _error("invalid_parameter", "order_id must be an exact string filter.", "order_id")
        if version is not None and (not _is_int(version) or version < 1):
            return _error("invalid_parameter", "version must be a positive integer filter.", "version")
        if destination_type is not None and destination_type not in ("BRANCH", "ATM"):
            return _error("invalid_parameter", "destination_type must be BRANCH or ATM.", "destination_type")
        if destination_id is not None and not _is_str(destination_id):
            return _error("invalid_parameter", "destination_id must be an exact string filter.", "destination_id")
        if status is not None and status not in ("CONFIRMED", "CORRECTED", "CANCELLED"):
            return _error("invalid_parameter", "status must be CONFIRMED, CORRECTED, or CANCELLED.", "status")
        page_error = self._validate_page(current_only, limit, offset)
        if page_error is not None:
            return page_error

        items = []
        for record in sorted(self.config.cash_orders.values(), key=lambda row: (row.order_id, row.version)):
            if order_id is not None and record.order_id != order_id:
                continue
            if version is not None and record.version != version:
                continue
            if destination_type is not None and record.destination_type != destination_type:
                continue
            if destination_id is not None and record.destination_id != destination_id:
                continue
            if status is not None and record.status != status:
                continue
            view = self._cash_order_view(record)
            if current_only and not view["is_current"]:
                continue
            items.append(view)
        return {"items": items[offset: offset + limit], "total": len(items), "limit": limit, "offset": offset}

    @tool
    def list_deposit_deliveries(
        self,
        deposit_delivery_id: Optional[str] = None,
        version: Optional[int] = None,
        pickup_id: Optional[str] = None,
        branch_id: Optional[str] = None,
        status: Optional[Literal["DELIVERED", "CORRECTED", "VOID"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List imported deposit-delivery versions with currentness flags; a pure read that never changes state.

        Args:
            deposit_delivery_id: Exact deposit-delivery business ID filter.
            version: Exact version filter.
            pickup_id: Exact bank deposit pickup ID filter.
            branch_id: Exact branch location_id filter.
            status: DELIVERED, CORRECTED, or VOID filter.
            current_only: When true, return only the highest version for each deposit_delivery_id.
            limit: Maximum items to return; must be a non-negative integer.
            offset: Number of matching items to skip; must be a non-negative integer.

        Returns:
            An object with items (each deposit-delivery wire field plus is_current), total, limit, and offset, or
            an error envelope for an invalid filter.
        """
        if deposit_delivery_id is not None and not _is_str(deposit_delivery_id):
            return _error("invalid_parameter", "deposit_delivery_id must be an exact string filter.", "deposit_delivery_id")
        if version is not None and (not _is_int(version) or version < 1):
            return _error("invalid_parameter", "version must be a positive integer filter.", "version")
        if pickup_id is not None and not _is_str(pickup_id):
            return _error("invalid_parameter", "pickup_id must be an exact string filter.", "pickup_id")
        if branch_id is not None and not _is_str(branch_id):
            return _error("invalid_parameter", "branch_id must be an exact string filter.", "branch_id")
        if status is not None and status not in ("DELIVERED", "CORRECTED", "VOID"):
            return _error("invalid_parameter", "status must be DELIVERED, CORRECTED, or VOID.", "status")
        page_error = self._validate_page(current_only, limit, offset)
        if page_error is not None:
            return page_error

        items = []
        for record in sorted(
            self.config.deposit_deliveries.values(),
            key=lambda row: (row.deposit_delivery_id, row.version),
        ):
            if deposit_delivery_id is not None and record.deposit_delivery_id != deposit_delivery_id:
                continue
            if version is not None and record.version != version:
                continue
            if pickup_id is not None and record.pickup_id != pickup_id:
                continue
            if branch_id is not None and record.branch_id != branch_id:
                continue
            if status is not None and record.status != status:
                continue
            view = self._deposit_delivery_view(record)
            if current_only and not view["is_current"]:
                continue
            items.append(view)
        return {"items": items[offset: offset + limit], "total": len(items), "limit": limit, "offset": offset}

    @tool
    def list_dispatch_assemblies(
        self,
        assembly_id: Optional[str] = None,
        state: Optional[Literal["DRAFT", "EXPORTED", "DISCARDED"]] = None,
        dispatch_id: Optional[str] = None,
        order_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List local dispatch assemblies in every state; a pure read that never changes state.

        Args:
            assembly_id: Exact local assembly ID filter.
            state: DRAFT, EXPORTED, or DISCARDED filter.
            dispatch_id: Exact dispatch business ID filter for correction drafts.
            order_id: Exact cash-order business ID filter.
            limit: Maximum items to return; must be a non-negative integer.
            offset: Number of matching items to skip; must be a non-negative integer.

        Returns:
            An object with items (every DispatchAssembly field), total, limit, and offset, or an error envelope
            for an invalid filter.
        """
        if assembly_id is not None and not _is_str(assembly_id):
            return _error("invalid_parameter", "assembly_id must be an exact string filter.", "assembly_id")
        if state is not None and state not in ("DRAFT", "EXPORTED", "DISCARDED"):
            return _error("invalid_parameter", "state must be DRAFT, EXPORTED, or DISCARDED.", "state")
        if dispatch_id is not None and not _is_str(dispatch_id):
            return _error("invalid_parameter", "dispatch_id must be an exact string filter.", "dispatch_id")
        if order_id is not None and not _is_str(order_id):
            return _error("invalid_parameter", "order_id must be an exact string filter.", "order_id")
        page_error = self._validate_page(True, limit, offset)
        if page_error is not None:
            return page_error

        items = []
        for record in sorted(self.config.dispatch_assemblies.values(), key=lambda row: row.assembly_id):
            if assembly_id is not None and record.assembly_id != assembly_id:
                continue
            if state is not None and record.state != state:
                continue
            if dispatch_id is not None and record.dispatch_id != dispatch_id:
                continue
            if order_id is not None and record.order_id != order_id:
                continue
            items.append(record.model_dump())
        return {"items": items[offset: offset + limit], "total": len(items), "limit": limit, "offset": offset}

    @tool
    def list_dispatch_orders(
        self,
        dispatch_id: Optional[str] = None,
        version: Optional[int] = None,
        order_id: Optional[str] = None,
        order_version: Optional[int] = None,
        destination_type: Optional[Literal["BRANCH", "ATM"]] = None,
        destination_id: Optional[str] = None,
        status: Optional[Literal["READY", "CORRECTED", "CANCELLED"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List exported dispatch-order versions with currentness and authority-staleness flags; a pure read.

        Args:
            dispatch_id: Exact dispatch business ID filter.
            version: Exact version filter.
            order_id: Exact cash-order business ID filter.
            order_version: Exact pinned cash-order version filter.
            destination_type: BRANCH or ATM filter.
            destination_id: Exact branch or ATM site location_id filter.
            status: READY, CORRECTED, or CANCELLED filter.
            current_only: When true, return only the highest version for each dispatch_id.
            limit: Maximum items to return; must be a non-negative integer.
            offset: Number of matching items to skip; must be a non-negative integer.

        Returns:
            An object with items (each dispatch-order wire field plus is_current and is_stale), total, limit, and
            offset, or an error envelope for an invalid filter.
        """
        if dispatch_id is not None and not _is_str(dispatch_id):
            return _error("invalid_parameter", "dispatch_id must be an exact string filter.", "dispatch_id")
        if version is not None and (not _is_int(version) or version < 1):
            return _error("invalid_parameter", "version must be a positive integer filter.", "version")
        if order_id is not None and not _is_str(order_id):
            return _error("invalid_parameter", "order_id must be an exact string filter.", "order_id")
        if order_version is not None and (not _is_int(order_version) or order_version < 1):
            return _error("invalid_parameter", "order_version must be a positive integer filter.", "order_version")
        if destination_type is not None and destination_type not in ("BRANCH", "ATM"):
            return _error("invalid_parameter", "destination_type must be BRANCH or ATM.", "destination_type")
        if destination_id is not None and not _is_str(destination_id):
            return _error("invalid_parameter", "destination_id must be an exact string filter.", "destination_id")
        if status is not None and status not in ("READY", "CORRECTED", "CANCELLED"):
            return _error("invalid_parameter", "status must be READY, CORRECTED, or CANCELLED.", "status")
        page_error = self._validate_page(current_only, limit, offset)
        if page_error is not None:
            return page_error

        items = []
        for record in sorted(self.config.dispatch_orders.values(), key=lambda row: (row.dispatch_id, row.version)):
            if dispatch_id is not None and record.dispatch_id != dispatch_id:
                continue
            if version is not None and record.version != version:
                continue
            if order_id is not None and record.order_id != order_id:
                continue
            if order_version is not None and record.order_version != order_version:
                continue
            if destination_type is not None and record.destination_type != destination_type:
                continue
            if destination_id is not None and record.destination_id != destination_id:
                continue
            if status is not None and record.status != status:
                continue
            view = record.model_dump()
            current = self._current_dispatch(record.dispatch_id)
            is_current = current is not None and current.version == record.version
            view["is_current"] = is_current
            stale = False
            if is_current:
                order_current = self._current_order(record.order_id)
                stale = (
                    order_current is None
                    or order_current.version != record.order_version
                    or order_current.status != "CONFIRMED"
                )
            view["is_stale"] = stale
            if current_only and not is_current:
                continue
            items.append(view)
        return {"items": items[offset: offset + limit], "total": len(items), "limit": limit, "offset": offset}

    @tool
    def list_deposit_counts(
        self,
        count_id: Optional[str] = None,
        deposit_delivery_id: Optional[str] = None,
        pickup_id: Optional[str] = None,
        branch_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List local deposit counts with a current-count flag per delivery; a pure read that never changes state.

        Args:
            count_id: Exact local count ID filter.
            deposit_delivery_id: Exact deposit-delivery business ID filter.
            pickup_id: Exact bank deposit pickup ID filter.
            branch_id: Exact branch location_id filter.
            current_only: When true, return only the latest count for each deposit_delivery_id.
            limit: Maximum items to return; must be a non-negative integer.
            offset: Number of matching items to skip; must be a non-negative integer.

        Returns:
            An object with items (every DepositCount field plus is_current), total, limit, and offset, or an error
            envelope for an invalid filter.
        """
        if count_id is not None and not _is_str(count_id):
            return _error("invalid_parameter", "count_id must be an exact string filter.", "count_id")
        if deposit_delivery_id is not None and not _is_str(deposit_delivery_id):
            return _error("invalid_parameter", "deposit_delivery_id must be an exact string filter.", "deposit_delivery_id")
        if pickup_id is not None and not _is_str(pickup_id):
            return _error("invalid_parameter", "pickup_id must be an exact string filter.", "pickup_id")
        if branch_id is not None and not _is_str(branch_id):
            return _error("invalid_parameter", "branch_id must be an exact string filter.", "branch_id")
        page_error = self._validate_page(current_only, limit, offset)
        if page_error is not None:
            return page_error

        items = []
        for record in sorted(self.config.deposit_counts.values(), key=lambda row: _seq_of(row.count_id)):
            if count_id is not None and record.count_id != count_id:
                continue
            if deposit_delivery_id is not None and record.deposit_delivery_id != deposit_delivery_id:
                continue
            if pickup_id is not None and record.pickup_id != pickup_id:
                continue
            if branch_id is not None and record.branch_id != branch_id:
                continue
            view = record.model_dump()
            latest = self._current_count(record.deposit_delivery_id)
            is_current = latest is not None and latest.count_id == record.count_id
            view["is_current"] = is_current
            if current_only and not is_current:
                continue
            items.append(view)
        return {"items": items[offset: offset + limit], "total": len(items), "limit": limit, "offset": offset}

    @tool
    def list_deposit_advices(
        self,
        advice_id: Optional[str] = None,
        version: Optional[int] = None,
        pickup_id: Optional[str] = None,
        branch_id: Optional[str] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List exported deposit-advice versions with currentness and stale-count flags; a pure read.

        Args:
            advice_id: Exact advice business ID filter.
            version: Exact version filter.
            pickup_id: Exact bank deposit pickup ID filter.
            branch_id: Exact branch location_id filter.
            status: FINAL, CORRECTED, or VOID filter.
            current_only: When true, return only the highest version for each advice_id.
            limit: Maximum items to return; must be a non-negative integer.
            offset: Number of matching items to skip; must be a non-negative integer.

        Returns:
            An object with items (each deposit-advice wire field plus is_current, is_stale, and the local count_id,
            deposit_delivery_id, and deposit_delivery_version of the underpinning count), total, limit, and offset,
            or an error envelope for an invalid filter.
        """
        if advice_id is not None and not _is_str(advice_id):
            return _error("invalid_parameter", "advice_id must be an exact string filter.", "advice_id")
        if version is not None and (not _is_int(version) or version < 1):
            return _error("invalid_parameter", "version must be a positive integer filter.", "version")
        if pickup_id is not None and not _is_str(pickup_id):
            return _error("invalid_parameter", "pickup_id must be an exact string filter.", "pickup_id")
        if branch_id is not None and not _is_str(branch_id):
            return _error("invalid_parameter", "branch_id must be an exact string filter.", "branch_id")
        if status is not None and status not in ("FINAL", "CORRECTED", "VOID"):
            return _error("invalid_parameter", "status must be FINAL, CORRECTED, or VOID.", "status")
        page_error = self._validate_page(current_only, limit, offset)
        if page_error is not None:
            return page_error

        items = []
        for record in sorted(self.config.deposit_advices.values(), key=lambda row: (row.advice_id, row.version)):
            if advice_id is not None and record.advice_id != advice_id:
                continue
            if version is not None and record.version != version:
                continue
            if pickup_id is not None and record.pickup_id != pickup_id:
                continue
            if branch_id is not None and record.branch_id != branch_id:
                continue
            if status is not None and record.status != status:
                continue
            view = self._advice_wire(record)
            linked = self.config.deposit_counts.get(record.count_id or "")
            view["count_id"] = record.count_id
            view["deposit_delivery_id"] = linked.deposit_delivery_id if linked is not None else None
            view["deposit_delivery_version"] = linked.deposit_delivery_version if linked is not None else None
            current = self._current_advice(record.advice_id)
            is_current = current is not None and current.version == record.version
            view["is_current"] = is_current
            stale = False
            if linked is not None:
                latest = self._current_count(linked.deposit_delivery_id)
                stale = latest is not None and latest.count_id != linked.count_id
            view["is_stale"] = stale
            if current_only and not is_current:
                continue
            items.append(view)
        return {"items": items[offset: offset + limit], "total": len(items), "limit": limit, "offset": offset}

    @tool
    def list_vault_custody(
        self,
        entry_type: Optional[Literal["INBOUND_DEPOSIT", "OUTBOUND_DISPATCH", "DOCK_HANDOVER"]] = None,
        reference_id: Optional[str] = None,
        reference_version: Optional[int] = None,
        status: Optional[Literal["ACTIVE", "SUPERSEDED", "RELEASED", "HANDED_OVER"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the local vault custody ledger with the effective vault balance by denomination; a pure read.

        The balance adds ACTIVE inbound counted deposits and subtracts ACTIVE or HANDED_OVER outbound sealed
        dispatches; SUPERSEDED, RELEASED, and DOCK_HANDOVER entries do not affect it. Custody entries are local
        evidence and never assert carrier pickup, carrier acceptance, or destination receipt.

        Args:
            entry_type: INBOUND_DEPOSIT, OUTBOUND_DISPATCH, or DOCK_HANDOVER filter.
            reference_id: Exact deposit-delivery or dispatch business ID filter.
            reference_version: Exact referenced version filter.
            status: ACTIVE, SUPERSEDED, RELEASED, or HANDED_OVER filter.
            limit: Maximum items to return; must be a non-negative integer.
            offset: Number of matching items to skip; must be a non-negative integer.

        Returns:
            An object with items (every VaultCustodyRecord field), balance_by_denomination, total, limit, and
            offset, or an error envelope for an invalid filter.
        """
        if entry_type is not None and entry_type not in ("INBOUND_DEPOSIT", "OUTBOUND_DISPATCH", "DOCK_HANDOVER"):
            return _error(
                "invalid_parameter", "entry_type must be INBOUND_DEPOSIT, OUTBOUND_DISPATCH, or DOCK_HANDOVER.", "entry_type"
            )
        if reference_id is not None and not _is_str(reference_id):
            return _error("invalid_parameter", "reference_id must be an exact string filter.", "reference_id")
        if reference_version is not None and (not _is_int(reference_version) or reference_version < 1):
            return _error("invalid_parameter", "reference_version must be a positive integer filter.", "reference_version")
        if status is not None and status not in ("ACTIVE", "SUPERSEDED", "RELEASED", "HANDED_OVER"):
            return _error(
                "invalid_parameter", "status must be ACTIVE, SUPERSEDED, RELEASED, or HANDED_OVER.", "status"
            )
        page_error = self._validate_page(True, limit, offset)
        if page_error is not None:
            return page_error

        items = []
        for record in sorted(self.config.vault_custody.values(), key=lambda row: _seq_of(row.custody_entry_id)):
            if entry_type is not None and record.entry_type != entry_type:
                continue
            if reference_id is not None and record.reference_id != reference_id:
                continue
            if reference_version is not None and record.reference_version != reference_version:
                continue
            if status is not None and record.status != status:
                continue
            items.append(record.model_dump())
        return {
            "items": items[offset: offset + limit],
            "balance_by_denomination": self._vault_balance(),
            "total": len(items),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def list_reference_data(
        self,
        location_type: Optional[Literal["BRANCH", "ATM", "VAULT"]] = None,
        denomination_code: Optional[str] = None,
    ) -> dict:
        """List shared reference locations and denomination codes; a pure read that never changes state.

        Args:
            location_type: BRANCH, ATM, or VAULT filter for locations.
            denomination_code: Exact denomination_code filter for denominations.

        Returns:
            An object with locations (location_id, name, location_type) and denominations (denomination_code,
            value_cents, unit_type, bundle_notes), or an error envelope for an invalid filter.
        """
        if location_type is not None and location_type not in ("BRANCH", "ATM", "VAULT"):
            return _error("invalid_parameter", "location_type must be BRANCH, ATM, or VAULT.", "location_type")
        if denomination_code is not None and not _is_str(denomination_code):
            return _error("invalid_parameter", "denomination_code must be an exact string filter.", "denomination_code")

        locations = [
            record.model_dump()
            for record in sorted(self.config.locations.values(), key=lambda row: row.location_id)
            if location_type is None or record.location_type == location_type
        ]
        denominations = [
            record.model_dump()
            for record in sorted(self.config.denominations.values(), key=lambda row: row.denomination_code)
            if denomination_code is None or record.denomination_code == denomination_code
        ]
        return {"locations": locations, "denominations": denominations}

    # ---------------- shared read helpers ----------------
    def _validate_page(self, current_only, limit, offset):
        if not isinstance(current_only, bool):
            return _error("invalid_parameter", "current_only must be a boolean.", "current_only")
        if not _is_int(limit) or limit < 0:
            return _error("invalid_parameter", "limit must be a non-negative integer.", "limit")
        if not _is_int(offset) or offset < 0:
            return _error("invalid_parameter", "offset must be a non-negative integer.", "offset")
        return None


TOOL_CLASS = SaginawCashCenter

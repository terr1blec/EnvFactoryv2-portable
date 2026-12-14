"""KeukaCrushHouse: cellar-master console for a Finger Lakes custom-crush winery.

One Pydantic v2 state module plus one tool class. All state lives in the main model;
the runtime owns ``current_time`` and advances it, tools only read it.
"""

import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is stdlib on supported runtimes
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None


# ---------------------------------------------------------------------------
# small deterministic helpers
# ---------------------------------------------------------------------------

ANALYTE_CODES = ("BRIX", "TA", "PH", "YAN")


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    """Build the native refusal envelope: top-level error plus success=false."""
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _num(value) -> Optional[float]:
    """Accept a JSON number (int or float); reject bools, strings and non-finite values."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _dec(value) -> Optional[Decimal]:
    if value is None:
        return None
    try:
        if isinstance(value, float) or isinstance(value, int):
            return Decimal(str(value))
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _parse_instant(value) -> Optional[datetime]:
    """Parse a timezone-aware ISO 8601 instant; naive or malformed values return None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text != value or not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _instant_key(value) -> datetime:
    parsed = _parse_instant(value)
    if parsed is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    return parsed


def _parse_date(value) -> Optional[date]:
    """Parse an exact YYYY-MM-DD America/New_York calendar date."""
    if not isinstance(value, str):
        return None
    if value != value.strip() or not value:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _local_dt(instant: datetime, tz_name: str) -> datetime:
    """Convert an instant into the local zone named in state (DST aware, deterministic)."""
    if ZoneInfo is not None:
        try:
            return instant.astimezone(ZoneInfo(tz_name))
        except Exception:
            pass
    utc = instant.astimezone(timezone.utc)

    def nth_sunday(year: int, month: int, n: int, hour_utc: int) -> datetime:
        first = datetime(year, month, 1, tzinfo=timezone.utc)
        offset = (6 - first.weekday()) % 7
        day = 1 + offset + 7 * (n - 1)
        return datetime(year, month, day, hour_utc, tzinfo=timezone.utc)

    start = nth_sunday(utc.year, 3, 2, 7)
    end = nth_sunday(utc.year, 11, 1, 6)
    offset = -4 if start <= utc < end else -5
    return utc.astimezone(timezone(timedelta(hours=offset)))


def _gate_message(code: str) -> str:
    return {
        "SHIP_DATE_IN_PAST": "ship_date is before the current local date",
        "NOT_YET_EFFECTIVE": "ship_date is before the governing decision effective_date",
        "EXPIRED": "ship_date is after the governing decision expiration_date",
        "NO_APPLICATION": "no registration application covers this product and vintage",
        "APPLICATION_WITHDRAWN": (
            "the registration application for this product and vintage is WITHDRAWN; "
            "file a new registration_id"
        ),
        "MULTIPLE_REGISTRATIONS": (
            "several current SUBMITTED registration applications cover this product and vintage; "
            "a confirmation needs exactly one"
        ),
        "NO_DECISION": (
            "no current received SLA decision names the current registration_version for this "
            "product and vintage"
        ),
        "DECISION_DENIED": "the governing SLA decision for this registration version is DENIED",
        "DECISION_WITHDRAWN": "the governing SLA decision for this registration version is WITHDRAWN",
        "SPLIT_PO_REQUIRED": (
            "the purchase-order lines resolve to different registrations; split the purchase order "
            "before confirming"
        ),
        "PO_CANCELLED": "the purchase order version is CANCELLED",
        "PO_VERSION_NOT_CURRENT": "the purchase order version is superseded by a higher version",
    }.get(code, code)


GATE_FIELD = {
    "SHIP_DATE_IN_PAST": "ship_date",
    "NOT_YET_EFFECTIVE": "ship_date",
    "EXPIRED": "ship_date",
    "NO_APPLICATION": "items",
    "APPLICATION_WITHDRAWN": "items",
    "MULTIPLE_REGISTRATIONS": "items",
    "NO_DECISION": "items",
    "DECISION_DENIED": "items",
    "DECISION_WITHDRAWN": "items",
    "SPLIT_PO_REQUIRED": "items",
    "PO_CANCELLED": "po_id",
    "PO_VERSION_NOT_CURRENT": "po_version",
}


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------


class ReferenceAttributes(BaseModel):
    """Type-specific lookup values carried by a read-only reference row."""

    variety: Optional[str] = Field(
        default=None, description="Grape variety recorded for a BLOCK row, when known."
    )
    area_acres: Optional[float] = Field(
        default=None, description="Planted area in acres for a BLOCK row, when known."
    )
    holder: Optional[str] = Field(
        default=None, description="Licensed holder name for a LICENSE row."
    )
    license_class: Optional[str] = Field(
        default=None, description="License class for a LICENSE row, such as WINERY."
    )
    account_name: Optional[str] = Field(
        default=None, description="Distributor business name for an ACCOUNT row."
    )
    brand_name: Optional[str] = Field(
        default=None, description="Brand or trade name for a PRODUCT row."
    )
    product_name: Optional[str] = Field(
        default=None, description="Product name for a PRODUCT row."
    )
    varietal: Optional[str] = Field(
        default=None, description="Varietal designation for a PRODUCT row."
    )
    bottle_size_ml: Optional[int] = Field(
        default=None, description="Net contents in milliliters for a PRODUCT row."
    )
    bottles_per_case: Optional[int] = Field(
        default=None, description="Bottles per case for a PRODUCT row."
    )
    appellation_type: Optional[str] = Field(
        default=None, description="Appellation kind for an APPELLATION row, such as AVA or STATE."
    )
    unit: Optional[str] = Field(
        default=None, description="Reported unit for an ANALYTE row."
    )
    method: Optional[str] = Field(
        default=None, description="Analytical method for an ANALYTE row."
    )


class ReferenceEntry(BaseModel):
    """Read-only shared reference row (grower, block, license, account, product, appellation, analyte)."""

    ref_type: Literal[
        "GROWER", "BLOCK", "LICENSE", "ACCOUNT", "PRODUCT", "APPELLATION", "ANALYTE"
    ] = Field(description="Reference kind.")
    ref_id: str = Field(description="Exact shared business identifier, such as SSV-BLK-03.")
    name: str = Field(description="Display name for the reference row.")
    attributes: ReferenceAttributes = Field(
        default_factory=ReferenceAttributes,
        description="Type-specific lookup values for this reference row.",
    )


class HarvestTicket(BaseModel):
    """One version of a grower harvest ticket; the only authority for grape intake and custody."""

    ticket_id: str = Field(description="Grower-assigned harvest-ticket identifier.")
    ticket_version: int = Field(ge=1, description="Version number; the highest held is current.")
    previous_version: Optional[int] = Field(
        default=None, description="Immediately preceding ticket_version; null only on version 1."
    )
    status: Literal["DELIVERED", "VOID"] = Field(
        description="DELIVERED, or VOID which repeats the retired values and is terminal."
    )
    grower_id: str = Field(description="Grower reference, SSV-01 for Seneca Slope Vineyards.")
    block_id: str = Field(description="Vineyard block reference, SSV-BLK-01 through SSV-BLK-06.")
    variety: str = Field(description="Grape variety stated on the ticket.")
    pick_date: str = Field(description="America/New_York calendar pick date, YYYY-MM-DD.")
    delivered_at: str = Field(
        description="Timezone-aware ISO 8601 dock-acceptance instant when grape custody passes."
    )
    net_weight_tons: float = Field(description="US short tons to three decimals.")
    brix: float = Field(description="Grower delivery Brix in degrees Brix to one decimal.")


class Lot(BaseModel):
    """Crush-house pressing record; the identity cited by sample orders and lab results."""

    lot_id: str = Field(description="Crush-house-assigned lot identifier.")
    ticket_id: str = Field(description="Harvest ticket the lot was pressed from.")
    ticket_version: int = Field(
        ge=1, description="Exact harvest-ticket version accepted at pressing."
    )
    grower_id: str = Field(description="Grower derived from the accepted harvest ticket.")
    block_id: str = Field(description="Vineyard block derived from the accepted harvest ticket.")
    variety: str = Field(description="Variety derived from the accepted harvest ticket.")
    pressed_at: str = Field(description="Timezone-aware ISO 8601 pressing instant.")
    press_net_weight_tons: float = Field(description="Pressed weight in US short tons to three decimals.")
    vessel: str = Field(description="Press or tank vessel identifier recorded for the pressing.")
    status: Literal["ACTIVE", "RETIRED"] = Field(
        description="ACTIVE lots may receive new sample orders; RETIRED lots keep their history."
    )
    retired_at: Optional[str] = Field(
        default=None, description="Timezone-aware ISO 8601 retirement instant, or null while active."
    )
    retirement_reason: Optional[Literal["TICKET_VOIDED", "PRESSING_ERROR"]] = Field(
        default=None, description="TICKET_VOIDED or PRESSING_ERROR when retired, else null."
    )


class SampleOrder(BaseModel):
    """One version of an outbound sample order to Finger Lakes Wine Lab."""

    sample_order_id: str = Field(description="Crush-house-assigned sample-order identifier.")
    order_version: int = Field(ge=1, description="Version number; the highest held is current.")
    previous_version: Optional[int] = Field(
        default=None, description="Immediately preceding order_version; null only on version 1."
    )
    status: Literal["SUBMITTED", "CANCELLED"] = Field(
        description="SUBMITTED, or CANCELLED which is terminal."
    )
    lot_id: str = Field(description="Lot being sampled; immutable across versions.")
    ticket_id: str = Field(description="Harvest ticket underlying the lot.")
    sample_type: Literal["JUICE", "WINE"] = Field(
        description="JUICE for freshly pressed juice, WINE for finished or fermenting wine."
    )
    collected_at: str = Field(description="Timezone-aware ISO 8601 sample-collection instant.")
    analytes: List[str] = Field(
        description="Non-empty unique array drawn from BRIX, TA, PH, YAN."
    )
    rush: bool = Field(description="Whether the laboratory should expedite the sample.")


class ResultAnalyte(BaseModel):
    """One analyte measurement on a lab result, with the code-fixed unit and method."""

    code: Literal["BRIX", "TA", "PH", "YAN"] = Field(description="Ordered analyte code.")
    value: Union[int, float] = Field(description="Reported numeric value in the code's unit.")
    unit: Literal["BRIX", "G_PER_L", "PH", "MG_PER_L"] = Field(
        description="Reported unit, fixed by the analyte code."
    )
    method: Literal["DENSITOMETRY", "TITRATION", "PH_METER", "ENZYMATIC"] = Field(
        description="Analytical method, fixed by the analyte code."
    )


class LabResult(BaseModel):
    """One version of a received laboratory result; lot evidence only."""

    result_id: str = Field(description="Laboratory-assigned result identifier.")
    result_version: int = Field(ge=1, description="Version number; the highest held is current.")
    previous_version: Optional[int] = Field(
        default=None, description="Immediately preceding result_version; null only on version 1."
    )
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(
        description="FINAL on version 1, CORRECTED later, or VOID which is terminal."
    )
    sample_order_id: str = Field(description="Sample order cited by the result.")
    lot_id: str = Field(description="Lot evidenced by the result.")
    completed_at: str = Field(
        description="Timezone-aware ISO 8601 analysis completion instant, preserved across corrections."
    )
    reported_at: str = Field(description="Timezone-aware ISO 8601 report instant.")
    analytes: List[ResultAnalyte] = Field(
        description="Exactly the ordered analytes, each with code, value, unit and method."
    )


class RegistrationApplication(BaseModel):
    """One version of an outbound brand-label registration application to New York SLA."""

    registration_id: str = Field(
        description="Application identifier for one brand, product name, vintage and varietal label."
    )
    registration_version: int = Field(
        ge=1, description="Version number; the highest held is current."
    )
    previous_version: Optional[int] = Field(
        default=None, description="Immediately preceding registration_version; null only on version 1."
    )
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(
        description="SUBMITTED, or WITHDRAWN which is terminal."
    )
    brand_name: str = Field(description="Brand or trade name on the label; fixed for one registration_id.")
    product_name: str = Field(description="Product name on the label; fixed for one registration_id.")
    vintage: int = Field(description="Four-digit vintage year; fixed for one registration_id.")
    appellation: str = Field(description="Appellation of origin, Finger Lakes or New York.")
    varietal: str = Field(description="Varietal designation; fixed for one registration_id.")
    alcohol_percent: float = Field(description="Alcohol by volume percent to one decimal.")
    bottle_size_ml: int = Field(description="Net contents in milliliters as a positive integer.")
    label_image_ref: str = Field(description="Exact opaque label-image reference.")
    submitted_at: str = Field(description="Timezone-aware ISO 8601 submission instant.")


class RegistrationDecision(BaseModel):
    """One version of a received New York SLA decision naming an exact application version."""

    decision_id: str = Field(description="SLA-assigned decision identifier.")
    decision_version: int = Field(
        ge=1, description="Version number; the highest held for the decision_id is current."
    )
    previous_version: Optional[int] = Field(
        default=None, description="Immediately preceding decision_version; null only on version 1."
    )
    registration_id: str = Field(description="Application identifier named by the decision.")
    registration_version: int = Field(
        ge=1, description="Exact application version authorized or refused; fixed across versions."
    )
    status: Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"] = Field(
        description="APPROVED, CONDITIONAL, DENIED, or WITHDRAWN which is terminal."
    )
    effective_date: Optional[str] = Field(
        default=None,
        description="Inclusive America/New_York effective date, or null for DENIED or WITHDRAWN.",
    )
    expiration_date: Optional[str] = Field(
        default=None,
        description="Inclusive America/New_York expiration date, or null for DENIED or WITHDRAWN.",
    )
    conditions: Optional[List[str]] = Field(
        default=None,
        description="Null, or the non-empty condition list imposed by a CONDITIONAL decision.",
    )
    decided_at: str = Field(description="Timezone-aware ISO 8601 decision instant.")


class PurchaseOrderItem(BaseModel):
    """One ordered purchase-order line."""

    product_code: str = Field(description="Product catalogue code, such as KCH-DRY-RIESLING.")
    vintage: int = Field(description="Four-digit vintage year ordered.")
    cases: int = Field(description="Ordered cases; one case is twelve bottles.")
    bottle_size_ml: int = Field(description="Bottle size in milliliters, matching the product reference.")
    case_price_usd: float = Field(description="Case price in USD with two decimals.")


class PurchaseOrder(BaseModel):
    """One version of a received Hudson Wine Merchants purchase order."""

    po_id: str = Field(description="Distributor-assigned purchase-order identifier.")
    po_version: int = Field(ge=1, description="Version number; the highest held is current.")
    previous_version: Optional[int] = Field(
        default=None, description="Immediately preceding po_version; null only on version 1."
    )
    status: Literal["SUBMITTED", "CANCELLED"] = Field(
        description="SUBMITTED, or CANCELLED which is terminal."
    )
    account_id: str = Field(description="Distributor account, HWM-014 for Hudson Wine Merchants.")
    items: List[PurchaseOrderItem] = Field(
        description="Non-empty order lines, unique by product_code and vintage."
    )
    requested_ship_date: str = Field(
        description="America/New_York calendar date requested by the distributor."
    )
    submitted_at: str = Field(description="Timezone-aware ISO 8601 submission instant.")


class ConfirmationItem(BaseModel):
    """One allocated line of an order confirmation."""

    product_code: str = Field(description="Product catalogue code confirmed.")
    vintage: int = Field(description="Vintage year confirmed.")
    cases_confirmed: int = Field(
        description="Cases allocated, from 0 through the ordered cases; 0 means not confirmed."
    )


class OrderConfirmation(BaseModel):
    """One version of an outbound order confirmation; allocates cases, transfers nothing."""

    confirmation_id: str = Field(description="Crush-house-assigned confirmation identifier.")
    confirmation_version: int = Field(
        ge=1, description="Version number; the highest held is current."
    )
    previous_version: Optional[int] = Field(
        default=None, description="Immediately preceding confirmation_version; null only on version 1."
    )
    po_id: str = Field(description="Purchase-order identifier acknowledged by the confirmation.")
    po_version: int = Field(ge=1, description="Exact purchase-order version acknowledged.")
    status: Literal["CONFIRMED", "PARTIAL", "CANCELLED"] = Field(
        description="CONFIRMED, PARTIAL, or CANCELLED which is terminal."
    )
    items: List[ConfirmationItem] = Field(
        description="One entry per purchase-order line with the cases confirmed."
    )
    ship_date: str = Field(description="America/New_York calendar ship date.")
    registration_id: Optional[str] = Field(
        default=None,
        description="Registration application relied on; null only for CANCELLED with no current decision.",
    )
    registration_decision_id: Optional[str] = Field(
        default=None,
        description="Exact received decision relied on; null only for CANCELLED with no current decision.",
    )
    confirmed_at: str = Field(description="Timezone-aware ISO 8601 export instant.")


# ---------------------------------------------------------------------------
# opening fixtures
# ---------------------------------------------------------------------------


def _ref(
    ref_type: str, ref_id: str, name: str, **attributes
) -> ReferenceEntry:
    return ReferenceEntry(
        ref_type=ref_type,
        ref_id=ref_id,
        name=name,
        attributes=ReferenceAttributes(**attributes),
    )


def _default_reference_entries() -> Dict[str, ReferenceEntry]:
    rows = [
        _ref("GROWER", "SSV-01", "Seneca Slope Vineyards"),
        _ref("BLOCK", "SSV-BLK-01", "Seneca Slope Block 01"),
        _ref("BLOCK", "SSV-BLK-02", "Seneca Slope Block 02"),
        _ref("BLOCK", "SSV-BLK-03", "Seneca Slope Block 03", variety="Riesling", area_acres=2.4),
        _ref("BLOCK", "SSV-BLK-04", "Seneca Slope Block 04"),
        _ref("BLOCK", "SSV-BLK-05", "Seneca Slope Block 05"),
        _ref("BLOCK", "SSV-BLK-06", "Seneca Slope Block 06"),
        _ref(
            "LICENSE",
            "NY-WIN-0142",
            "Keuka Crush House",
            holder="Keuka Crush House",
            license_class="WINERY",
        ),
        _ref("ACCOUNT", "HWM-014", "Hudson Wine Merchants", account_name="Hudson Wine Merchants"),
        _ref(
            "PRODUCT",
            "KCH-DRY-RIESLING",
            "Keuka Crush House Dry Riesling",
            brand_name="Keuka Crush House",
            product_name="Dry Riesling",
            varietal="Riesling",
            bottle_size_ml=750,
            bottles_per_case=12,
        ),
        _ref("APPELLATION", "Finger Lakes", "Finger Lakes", appellation_type="AVA"),
        _ref("APPELLATION", "New York", "New York", appellation_type="STATE"),
        _ref("ANALYTE", "BRIX", "Brix", unit="BRIX", method="DENSITOMETRY"),
        _ref("ANALYTE", "TA", "Titratable acidity", unit="G_PER_L", method="TITRATION"),
        _ref("ANALYTE", "PH", "pH", unit="PH", method="PH_METER"),
        _ref("ANALYTE", "YAN", "Yeast assimilable nitrogen", unit="MG_PER_L", method="ENZYMATIC"),
    ]
    return {row.ref_id: row for row in rows}


def _default_harvest_tickets() -> Dict[str, List[HarvestTicket]]:
    ticket = HarvestTicket(
        ticket_id="HT-2026-0040",
        ticket_version=1,
        previous_version=None,
        status="DELIVERED",
        grower_id="SSV-01",
        block_id="SSV-BLK-03",
        variety="Riesling",
        pick_date="2026-09-08",
        delivered_at="2026-09-08T11:20:00-04:00",
        net_weight_tons=4.62,
        brix=21.4,
    )
    return {ticket.ticket_id: [ticket]}


def _default_lots() -> Dict[str, Lot]:
    lot = Lot(
        lot_id="LOT-2026-031",
        ticket_id="HT-2026-0040",
        ticket_version=1,
        grower_id="SSV-01",
        block_id="SSV-BLK-03",
        variety="Riesling",
        pressed_at="2026-09-08T13:00:00-04:00",
        press_net_weight_tons=4.62,
        vessel="Press 2",
        status="ACTIVE",
        retired_at=None,
        retirement_reason=None,
    )
    return {lot.lot_id: lot}


def _default_sample_orders() -> Dict[str, List[SampleOrder]]:
    order = SampleOrder(
        sample_order_id="SO-2026-0112",
        order_version=1,
        previous_version=None,
        status="SUBMITTED",
        lot_id="LOT-2026-031",
        ticket_id="HT-2026-0040",
        sample_type="JUICE",
        collected_at="2026-09-08T15:05:00-04:00",
        analytes=["BRIX", "TA", "PH", "YAN"],
        rush=False,
    )
    return {order.sample_order_id: [order]}


def _default_registration_applications() -> Dict[str, List[RegistrationApplication]]:
    application = RegistrationApplication(
        registration_id="REG-2025-0033",
        registration_version=1,
        previous_version=None,
        status="SUBMITTED",
        brand_name="Keuka Crush House",
        product_name="Dry Riesling",
        vintage=2025,
        appellation="Finger Lakes",
        varietal="Riesling",
        alcohol_percent=12.5,
        bottle_size_ml=750,
        label_image_ref="LBL-2025-0033-v1",
        submitted_at="2025-09-30T10:00:00-04:00",
    )
    return {application.registration_id: [application]}


def _default_registration_decisions() -> Dict[str, List[RegistrationDecision]]:
    decision = RegistrationDecision(
        decision_id="DEC-2025-0190",
        decision_version=1,
        previous_version=None,
        registration_id="REG-2025-0033",
        registration_version=1,
        status="APPROVED",
        effective_date="2025-10-21",
        expiration_date="2028-10-20",
        conditions=None,
        decided_at="2025-10-14T14:00:00-04:00",
    )
    return {decision.decision_id: [decision]}


class KeukaCrushHouseConfig(BaseModel):
    """Complete Keuka Crush House state; every record collection is keyed by business id."""

    current_time: str = Field(
        default="2026-09-09T13:00:00+00:00",
        description="Runtime-owned current instant as a timezone-aware ISO 8601 string.",
    )
    timezone: str = Field(
        default="America/New_York",
        description="IANA time zone used for every calendar date in this environment.",
    )
    reference_entries: Dict[str, ReferenceEntry] = Field(
        default_factory=_default_reference_entries,
        description="Read-only shared reference rows keyed by ref_id.",
    )
    harvest_tickets: Dict[str, List[HarvestTicket]] = Field(
        default_factory=_default_harvest_tickets,
        description="Received harvest-ticket versions keyed by ticket_id, oldest version first.",
    )
    lots: Dict[str, Lot] = Field(
        default_factory=_default_lots, description="Crush-house lots keyed by lot_id."
    )
    sample_orders: Dict[str, List[SampleOrder]] = Field(
        default_factory=_default_sample_orders,
        description="Exported sample-order versions keyed by sample_order_id.",
    )
    lab_results: Dict[str, List[LabResult]] = Field(
        default_factory=dict, description="Received lab-result versions keyed by result_id."
    )
    registration_applications: Dict[str, List[RegistrationApplication]] = Field(
        default_factory=_default_registration_applications,
        description="Exported application versions keyed by registration_id.",
    )
    registration_decisions: Dict[str, List[RegistrationDecision]] = Field(
        default_factory=_default_registration_decisions,
        description="Received SLA decision versions keyed by decision_id.",
    )
    purchase_orders: Dict[str, List[PurchaseOrder]] = Field(
        default_factory=dict, description="Received purchase-order versions keyed by po_id."
    )
    order_confirmations: Dict[str, List[OrderConfirmation]] = Field(
        default_factory=dict, description="Exported confirmation versions keyed by confirmation_id."
    )


# ---------------------------------------------------------------------------
# authoring policy + domain invariants
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/reference_entries",
        "/harvest_tickets",
        "/lots",
        "/sample_orders",
        "/lab_results",
        "/registration_applications",
        "/registration_decisions",
        "/purchase_orders",
        "/order_confirmations",
    ],
    "advance": [
        "/harvest_tickets",
        "/lab_results",
        "/registration_decisions",
        "/purchase_orders",
    ],
    "protected": [],
    "collections": {},
}

_VERSIONED_COLLECTIONS = [
    ("harvest_tickets", "ticket_id", "ticket_version"),
    ("sample_orders", "sample_order_id", "order_version"),
    ("lab_results", "result_id", "result_version"),
    ("registration_applications", "registration_id", "registration_version"),
    ("registration_decisions", "decision_id", "decision_version"),
    ("purchase_orders", "po_id", "po_version"),
    ("order_confirmations", "confirmation_id", "confirmation_version"),
]


def _rows(state: dict, name: str) -> dict:
    value = state.get(name)
    return value if isinstance(value, dict) else {}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the cross-record links a Seed or Advance could break. Never mutates its inputs."""
    # 1. Committed wire history is immutable: no version may vanish or be rewritten.
    for name, id_field, version_field in _VERSIONED_COLLECTIONS:
        before_rows = _rows(before, name)
        after_rows = _rows(after, name)
        for business_id in before_rows:
            prior_versions = before_rows[business_id] or []
            if business_id not in after_rows:
                raise ValueError(
                    f"{name}[{business_id}] was removed; committed {name} history must be preserved"
                )
            index = {}
            for record in after_rows[business_id] or []:
                index[int(record[version_field])] = record
            for record in prior_versions:
                version = int(record[version_field])
                if version not in index:
                    raise ValueError(
                        f"{name}[{business_id}] version {version} was removed; committed history "
                        f"must be preserved"
                    )
                if json.dumps(index[version], sort_keys=True, default=str) != json.dumps(
                    record, sort_keys=True, default=str
                ):
                    raise ValueError(
                        f"{name}[{business_id}] version {version} was rewritten; import a higher "
                        f"version instead of editing a committed one"
                    )

    refs = _rows(after, "reference_entries")
    tickets = _rows(after, "harvest_tickets")
    lots = _rows(after, "lots")

    # 2. Tickets must cite held grower and block reference rows.
    for ticket_id, versions in tickets.items():
        for record in versions or []:
            grower = refs.get(record["grower_id"])
            if grower is None or grower.get("ref_type") != "GROWER":
                raise ValueError(
                    f"harvest_tickets[{ticket_id}].grower_id {record['grower_id']} is not a held "
                    f"GROWER reference row"
                )
            block = refs.get(record["block_id"])
            if block is None or block.get("ref_type") != "BLOCK":
                raise ValueError(
                    f"harvest_tickets[{ticket_id}].block_id {record['block_id']} is not a held "
                    f"BLOCK reference row"
                )

    # 3. A lot must cite a held harvest-ticket version.
    for lot_id, lot in lots.items():
        held = tickets.get(lot["ticket_id"]) or []
        if not any(int(t["ticket_version"]) == int(lot["ticket_version"]) for t in held):
            raise ValueError(
                f"lots[{lot_id}].ticket_version {lot['ticket_version']} of ticket "
                f"{lot['ticket_id']} is not held; import that ticket version before the pressing"
            )

    # 4. Sample orders must cite a held lot and its ticket.
    for order_id, versions in _rows(after, "sample_orders").items():
        for record in versions or []:
            lot = lots.get(record["lot_id"])
            if lot is None:
                raise ValueError(
                    f"sample_orders[{order_id}].lot_id {record['lot_id']} is not a crush-house lot"
                )
            if lot["ticket_id"] != record["ticket_id"]:
                raise ValueError(
                    f"sample_orders[{order_id}].ticket_id must be {lot['ticket_id']} (the ticket of "
                    f"lot {lot['lot_id']}), got {record['ticket_id']}"
                )

    # 5. Lab results must cite a held sample order and its lot.
    for result_id, versions in _rows(after, "lab_results").items():
        for record in versions or []:
            orders = _rows(after, "sample_orders").get(record["sample_order_id"]) or []
            if not orders:
                raise ValueError(
                    f"lab_results[{result_id}].sample_order_id {record['sample_order_id']} is not held"
                )
            current = max(orders, key=lambda o: int(o["order_version"]))
            if current["lot_id"] != record["lot_id"]:
                raise ValueError(
                    f"lab_results[{result_id}].lot_id must equal lot {current['lot_id']} of sample "
                    f"order {record['sample_order_id']}, got {record['lot_id']}"
                )

    # 6. Decisions must name a held application version.
    applications = _rows(after, "registration_applications")
    for decision_id, versions in _rows(after, "registration_decisions").items():
        for record in versions or []:
            held = applications.get(record["registration_id"]) or []
            if not any(
                int(a["registration_version"]) == int(record["registration_version"])
                for a in held
            ):
                raise ValueError(
                    f"registration_decisions[{decision_id}] names {record['registration_id']} "
                    f"version {record['registration_version']} which is not held; import the "
                    f"application version first"
                )

    # 7. Confirmations must name a held purchase-order version and, when citing a decision, a held
    #    decision for the registration they cite. A later SLA withdrawal or correction of that
    #    decision is a legitimate peer event that the crush house must answer with a higher
    #    confirmation version, so it is not an authoring conflict.
    purchase_orders = _rows(after, "purchase_orders")
    decisions = _rows(after, "registration_decisions")
    for confirmation_id, versions in _rows(after, "order_confirmations").items():
        for record in versions or []:
            held = purchase_orders.get(record["po_id"]) or []
            if not any(int(p["po_version"]) == int(record["po_version"]) for p in held):
                raise ValueError(
                    f"order_confirmations[{confirmation_id}] names purchase order {record['po_id']} "
                    f"version {record['po_version']} which is not held"
                )
            decision_id = record.get("registration_decision_id")
            if decision_id is None:
                continue
            decision_versions = decisions.get(decision_id) or []
            if not decision_versions:
                raise ValueError(
                    f"order_confirmations[{confirmation_id}].registration_decision_id "
                    f"{decision_id} is not a held SLA decision"
                )
            current = max(decision_versions, key=lambda d: int(d["decision_version"]))
            if record.get("registration_id") != current["registration_id"]:
                raise ValueError(
                    f"order_confirmations[{confirmation_id}].registration_id must be "
                    f"{current['registration_id']} (named by decision {decision_id}), got "
                    f"{record.get('registration_id')}"
                )


# ---------------------------------------------------------------------------
# tool class
# ---------------------------------------------------------------------------


class KeukaCrushHouse:
    """Cellar-master console for Keuka Crush House on Keuka Lake."""

    def __init__(self, config: dict):
        self.config = KeukaCrushHouseConfig(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return datetime(2026, 9, 9, 13, 0, tzinfo=timezone.utc)
        return parsed

    def _today(self) -> date:
        return _local_dt(self._now(), self.config.timezone).date()

    @staticmethod
    def _current(records: List, version_field: str):
        if not records:
            return None
        return max(records, key=lambda r: getattr(r, version_field))

    @staticmethod
    def _page_args(limit, offset) -> Optional[dict]:
        if not _is_int(limit) or limit < 1:
            return _err("VALIDATION_ERROR", "limit must be a positive integer", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("VALIDATION_ERROR", "offset must be zero or greater", "offset")
        return None

    def _versioned_page(
        self,
        collection: Dict[str, List],
        id_field: str,
        version_field: str,
        business_id: Optional[str],
        predicate,
        current_only: bool,
        limit: int,
        offset: int,
    ) -> dict:
        rows = []
        for bid, versions in collection.items():
            if business_id is not None and bid != business_id:
                continue
            for record in versions:
                if predicate is not None and not predicate(record):
                    continue
                rows.append(record)
        rows.sort(key=lambda r: (getattr(r, id_field), -getattr(r, version_field)))
        if current_only:
            kept = []
            seen = []
            for record in rows:
                bid = getattr(record, id_field)
                if bid in seen:
                    continue
                seen.append(bid)
                kept.append(record)
            rows = kept
        total = len(rows)
        page = rows[offset: offset + limit]
        return {
            "records": [r.model_dump() for r in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    def _product_for(self, product_code: str) -> Optional[ReferenceEntry]:
        ref = self.config.reference_entries.get(product_code)
        if ref is not None and ref.ref_type == "PRODUCT":
            return ref
        return None

    def _current_applications_for(self, product_code: str, vintage: int) -> List[RegistrationApplication]:
        """Current application versions whose label matches the product catalogue line and vintage."""
        product = self._product_for(product_code)
        if product is None:
            return []
        matches = []
        for registration_id, versions in self.config.registration_applications.items():
            current = self._current(versions, "registration_version")
            if current is None:
                continue
            attributes = product.attributes
            if (
                current.brand_name == attributes.brand_name
                and current.product_name == attributes.product_name
                and current.varietal == attributes.varietal
                and current.vintage == vintage
            ):
                matches.append(current)
        matches.sort(key=lambda r: r.registration_id)
        return matches

    def _governing_decision(
        self, registration_id: str, registration_version: int
    ) -> Optional[RegistrationDecision]:
        """Current decision version per decision_id naming this exact application version, ranked."""
        candidates = []
        for decision_id, versions in self.config.registration_decisions.items():
            current = self._current(versions, "decision_version")
            if current is None:
                continue
            if (
                current.registration_id == registration_id
                and current.registration_version == registration_version
            ):
                candidates.append(current)
        if not candidates:
            return None
        candidates.sort(
            key=lambda d: (_instant_key(d.decided_at), d.decision_version, d.decision_id)
        )
        return candidates[-1]

    def _gate_line(
        self, product_code: str, vintage: int, cases: int, ship: date, today: date
    ) -> dict:
        failures: List[str] = []
        line = {
            "product_code": product_code,
            "vintage": vintage,
            "cases": cases,
            "registration_id": None,
            "registration_version": None,
            "decision_id": None,
            "decision_version": None,
            "decision_status": None,
            "conditions": None,
            "effective_date": None,
            "expiration_date": None,
            "failures": failures,
        }
        if ship < today:
            failures.append("SHIP_DATE_IN_PAST")
        applications = self._current_applications_for(product_code, vintage)
        if not applications:
            failures.append("NO_APPLICATION")
            return line
        submitted = [a for a in applications if a.status == "SUBMITTED"]
        if not submitted:
            failures.append("APPLICATION_WITHDRAWN")
            line["registration_id"] = applications[0].registration_id
            line["registration_version"] = applications[0].registration_version
            return line
        if len(submitted) > 1:
            failures.append("MULTIPLE_REGISTRATIONS")
            return line
        application = submitted[0]
        line["registration_id"] = application.registration_id
        line["registration_version"] = application.registration_version
        decision = self._governing_decision(
            application.registration_id, application.registration_version
        )
        if decision is None:
            failures.append("NO_DECISION")
            return line
        line["decision_id"] = decision.decision_id
        line["decision_version"] = decision.decision_version
        line["decision_status"] = decision.status
        line["conditions"] = list(decision.conditions) if decision.conditions else None
        line["effective_date"] = decision.effective_date
        line["expiration_date"] = decision.expiration_date
        if decision.status == "DENIED":
            failures.append("DECISION_DENIED")
            return line
        if decision.status == "WITHDRAWN":
            failures.append("DECISION_WITHDRAWN")
            return line
        effective = _parse_date(decision.effective_date)
        expiration = _parse_date(decision.expiration_date)
        if effective is None or expiration is None:
            failures.append("NO_DECISION")
            return line
        if ship < effective:
            failures.append("NOT_YET_EFFECTIVE")
        if ship > expiration:
            failures.append("EXPIRED")
        return line

    def _derive_references(self, po: PurchaseOrder):
        """The single (registration_id, decision_id) pair the PO lines resolve to, else (None, None)."""
        found: List[tuple] = []
        for item in po.items:
            submitted = [
                a
                for a in self._current_applications_for(item.product_code, item.vintage)
                if a.status == "SUBMITTED"
            ]
            if len(submitted) != 1:
                return (None, None)
            application = submitted[0]
            decision = self._governing_decision(
                application.registration_id, application.registration_version
            )
            if decision is None:
                return (None, None)
            found.append((application.registration_id, decision.decision_id))
        distinct: List[tuple] = []
        for pair in found:
            if pair not in distinct:
                distinct.append(pair)
        if len(distinct) == 1:
            return distinct[0]
        return (None, None)

    # -- inbound wires ------------------------------------------------------

    @tool
    def import_harvest_ticket(
        self,
        ticket_id: str,
        ticket_version: int,
        previous_version: Optional[int],
        status: str,
        grower_id: str,
        block_id: str,
        variety: str,
        pick_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        delivered_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        net_weight_tons: float,
        brix: float,
    ) -> dict:
        """Receive one versioned harvest ticket exported by Seneca Slope Vineyards.

        Stores the version verbatim; the highest ticket_version per ticket_id becomes current, and
        grape custody passes at delivered_at of an accepted DELIVERED version. Corrections must
        chain by previous_version; a VOID version repeats the values it retires and is terminal.
        pick_date may not be after the local delivery date, and a delivered_at correction may not
        post-date the pressed_at of any pressing already recorded for that ticket.

        Args:
            ticket_id: Grower-assigned ticket identifier, such as HT-2026-0040.
            ticket_version: Version number, at least 1.
            previous_version: Immediately preceding ticket_version; null only on version 1.
            status: DELIVERED or VOID.
            grower_id: Grower reference, SSV-01 for Seneca Slope Vineyards.
            block_id: Block reference, SSV-BLK-01 through SSV-BLK-06.
            variety: Grape variety; must match the block variety when that reference row records one.
            pick_date: America/New_York calendar pick date in YYYY-MM-DD form, not after the local
                delivery date of delivered_at.
            delivered_at: Timezone-aware ISO 8601 dock-acceptance instant when custody passes; not
                after current_time and not after a pressing already recorded for this ticket.
            net_weight_tons: US short tons to three decimals, greater than zero.
            brix: Grower delivery Brix in degrees Brix to one decimal.

        Returns:
            The stored harvest-ticket wire object, or an error envelope with code, message and field;
            a refusal writes nothing.
        """
        if not isinstance(ticket_id, str) or not ticket_id.strip():
            return _err("VALIDATION_ERROR", "ticket_id must be a non-empty string", "ticket_id")
        if not _is_int(ticket_version) or ticket_version < 1:
            return _err("VALIDATION_ERROR", "ticket_version must be an integer >= 1", "ticket_version")
        if previous_version is not None and not _is_int(previous_version):
            return _err("VALIDATION_ERROR", "previous_version must be an integer or null", "previous_version")
        if status not in ("DELIVERED", "VOID"):
            return _err("VALIDATION_ERROR", "status must be DELIVERED or VOID", "status")
        if not isinstance(grower_id, str) or not grower_id:
            return _err("VALIDATION_ERROR", "grower_id must be a non-empty string", "grower_id")
        if not isinstance(block_id, str) or not block_id:
            return _err("VALIDATION_ERROR", "block_id must be a non-empty string", "block_id")
        if not isinstance(variety, str) or not variety.strip():
            return _err("VALIDATION_ERROR", "variety must be a non-empty string", "variety")

        pick = _parse_date(pick_date)
        if pick is None:
            return _err(
                "VALIDATION_ERROR",
                "pick_date must be an America/New_York calendar date in YYYY-MM-DD form",
                "pick_date",
            )
        delivered = _parse_instant(delivered_at)
        if delivered is None:
            return _err(
                "VALIDATION_ERROR",
                "delivered_at must be a timezone-aware ISO 8601 instant",
                "delivered_at",
            )
        now = self._now()
        if delivered > now:
            return _err(
                "VALIDATION_ERROR",
                f"delivered_at must not be after current_time {self.config.current_time}",
                "delivered_at",
            )
        delivered_local_date = _local_dt(delivered, self.config.timezone).date()
        if pick > delivered_local_date:
            return _err(
                "VALIDATION_ERROR",
                f"pick_date {pick_date} must not be after the local delivery date "
                f"{delivered_local_date.isoformat()} of delivered_at {delivered_at}",
                "pick_date",
            )
        for existing_lot in self.config.lots.values():
            if existing_lot.ticket_id != ticket_id:
                continue
            pressed = _parse_instant(existing_lot.pressed_at)
            if pressed is not None and delivered > pressed:
                return _err(
                    "VALIDATION_ERROR",
                    f"delivered_at {delivered_at} is after the pressed_at "
                    f"{existing_lot.pressed_at} already recorded for lot {existing_lot.lot_id} of "
                    f"ticket {ticket_id}; a delivery correction cannot post-date a recorded pressing",
                    "delivered_at",
                )
        weight = _num(net_weight_tons)
        if weight is None or weight <= 0:
            return _err("VALIDATION_ERROR", "net_weight_tons must be a finite number greater than zero", "net_weight_tons")
        weight_dec = _dec(weight)
        if weight_dec != weight_dec.quantize(Decimal("0.001")):
            return _err("VALIDATION_ERROR", "net_weight_tons must have at most three decimal places", "net_weight_tons")
        brix_value = _num(brix)
        if brix_value is None or brix_value <= 0:
            return _err("VALIDATION_ERROR", "brix must be a finite number greater than zero", "brix")
        brix_dec = _dec(brix_value)
        if brix_dec != brix_dec.quantize(Decimal("0.1")):
            return _err("VALIDATION_ERROR", "brix must have at most one decimal place", "brix")

        grower = self.config.reference_entries.get(grower_id)
        if grower is None or grower.ref_type != "GROWER":
            return _err("VALIDATION_ERROR", f"grower_id {grower_id} is not a held GROWER reference", "grower_id")
        block = self.config.reference_entries.get(block_id)
        if block is None or block.ref_type != "BLOCK":
            return _err("VALIDATION_ERROR", f"block_id {block_id} is not a held BLOCK reference", "block_id")
        if block.attributes.variety is not None and block.attributes.variety != variety:
            return _err(
                "VALIDATION_ERROR",
                f"block {block_id} records variety {block.attributes.variety}, not {variety}",
                "variety",
            )

        held = self.config.harvest_tickets.get(ticket_id) or []
        for record in held:
            if record.ticket_version == ticket_version:
                return _err(
                    "DUPLICATE_VERSION",
                    f"ticket {ticket_id} version {ticket_version} is already held",
                    "ticket_version",
                )
        current = self._current(held, "ticket_version")
        if current is None:
            if ticket_version != 1:
                return _err(
                    "VERSION_GAP",
                    f"ticket {ticket_id} version {ticket_version} requires version 1 to be held first",
                    "ticket_version",
                )
            if previous_version is not None:
                return _err(
                    "PREDECESSOR_MISMATCH",
                    "previous_version must be null on ticket version 1",
                    "previous_version",
                )
        else:
            if current.status == "VOID":
                return _err(
                    "TERMINAL_VERSION",
                    f"ticket {ticket_id} version {current.ticket_version} is VOID and terminal",
                    "status",
                )
            expected = current.ticket_version + 1
            if ticket_version != expected:
                return _err(
                    "VERSION_GAP",
                    f"ticket {ticket_id} version {ticket_version} does not chain from version "
                    f"{current.ticket_version}; the next accepted version is {expected}",
                    "ticket_version",
                )
            if previous_version != current.ticket_version:
                return _err(
                    "PREDECESSOR_MISMATCH",
                    f"previous_version must name the held version {current.ticket_version}",
                    "previous_version",
                )
            current_delivered = _parse_instant(current.delivered_at)
            weight_changed = (
                weight_dec != _dec(current.net_weight_tons)
                or brix_dec != _dec(current.brix)
            )
            time_changed = pick_date != current.pick_date or delivered != current_delivered
            if weight_changed and time_changed:
                return _err(
                    "VALIDATION_ERROR",
                    f"a weight or Brix correction of ticket {ticket_id} must preserve pick_date and "
                    f"delivered_at ({current.pick_date}, {current.delivered_at}); issue a separate "
                    f"version for a pick or delivery correction",
                    "delivered_at",
                )
            if status == "VOID":
                repeated = (
                    grower_id == current.grower_id
                    and block_id == current.block_id
                    and variety == current.variety
                    and pick_date == current.pick_date
                    and delivered == current_delivered
                    and weight_dec == _dec(current.net_weight_tons)
                    and brix_dec == _dec(current.brix)
                )
                if not repeated:
                    return _err(
                        "VALIDATION_ERROR",
                        f"a VOID version of ticket {ticket_id} must repeat the values it retires "
                        f"(version {current.ticket_version})",
                        "status",
                    )

        try:
            record = HarvestTicket(
                ticket_id=ticket_id,
                ticket_version=ticket_version,
                previous_version=previous_version,
                status=status,
                grower_id=grower_id,
                block_id=block_id,
                variety=variety,
                pick_date=pick_date,
                delivered_at=delivered_at,
                net_weight_tons=weight,
                brix=brix_value,
            )
        except ValidationError as exc:
            return _err("VALIDATION_ERROR", f"harvest ticket is invalid: {exc.errors()[0]['msg']}")

        wire = record.model_dump()
        self.config.harvest_tickets[ticket_id] = held + [record]
        return wire

    @tool
    def import_lab_result(
        self,
        result_id: str,
        result_version: int,
        previous_version: Optional[int],
        status: str,
        sample_order_id: str,
        lot_id: str,
        completed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        reported_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        analytes: list,
    ) -> dict:
        """Receive one versioned Finger Lakes Wine Lab result for a locally held sample order.

        The result is lot evidence only: it authorizes no release, registration, sale or ship date.
        Version 1 must be FINAL; later versions are CORRECTED with completed_at preserved or VOID
        repeating the retired values, and VOID is terminal.

        Args:
            result_id: Laboratory-assigned result identifier, such as LR-2026-0388.
            result_version: Version number, at least 1.
            previous_version: Immediately preceding result_version; null only on version 1.
            status: FINAL, CORRECTED or VOID.
            sample_order_id: Locally held sample-order identifier, such as SO-2026-0112.
            lot_id: Lot cited by the result; must equal the cited sample order's lot_id.
            completed_at: Timezone-aware ISO 8601 analysis completion instant.
            reported_at: Timezone-aware ISO 8601 report instant, at or after completed_at.
            analytes: Array of objects with code BRIX|TA|PH|YAN, numeric value, code-fixed unit and
                code-fixed method; exactly the ordered analytes of the cited sample order.

        Returns:
            The stored lab-result wire object, or an error envelope with code, message and field;
            a refusal writes nothing.
        """
        if not isinstance(result_id, str) or not result_id.strip():
            return _err("VALIDATION_ERROR", "result_id must be a non-empty string", "result_id")
        if not _is_int(result_version) or result_version < 1:
            return _err("VALIDATION_ERROR", "result_version must be an integer >= 1", "result_version")
        if previous_version is not None and not _is_int(previous_version):
            return _err("VALIDATION_ERROR", "previous_version must be an integer or null", "previous_version")
        if status not in ("FINAL", "CORRECTED", "VOID"):
            return _err("VALIDATION_ERROR", "status must be FINAL, CORRECTED or VOID", "status")
        if not isinstance(sample_order_id, str) or not sample_order_id:
            return _err("VALIDATION_ERROR", "sample_order_id must be a non-empty string", "sample_order_id")
        if not isinstance(lot_id, str) or not lot_id:
            return _err("VALIDATION_ERROR", "lot_id must be a non-empty string", "lot_id")

        orders = self.config.sample_orders.get(sample_order_id) or []
        if not orders:
            return _err("NOT_FOUND", f"sample order {sample_order_id} is not held", "sample_order_id")
        order = self._current(orders, "order_version")
        if lot_id != order.lot_id:
            return _err(
                "VALIDATION_ERROR",
                "result lot_id must equal the cited sample-order lot_id",
                "lot_id",
            )

        completed = _parse_instant(completed_at)
        if completed is None:
            return _err(
                "VALIDATION_ERROR",
                "completed_at must be a timezone-aware ISO 8601 instant",
                "completed_at",
            )
        reported = _parse_instant(reported_at)
        if reported is None:
            return _err(
                "VALIDATION_ERROR",
                "reported_at must be a timezone-aware ISO 8601 instant",
                "reported_at",
            )
        if reported < completed:
            return _err("VALIDATION_ERROR", "reported_at must be at or after completed_at", "reported_at")
        if reported > self._now():
            return _err(
                "VALIDATION_ERROR",
                f"reported_at must not be after current_time {self.config.current_time}",
                "reported_at",
            )
        collected = _parse_instant(order.collected_at)
        if collected is not None and completed < collected:
            return _err(
                "VALIDATION_ERROR",
                f"completed_at must be at or after the sample collection instant {order.collected_at}",
                "completed_at",
            )

        if not isinstance(analytes, list) or not analytes:
            return _err("VALIDATION_ERROR", "analytes must be a non-empty array", "analytes")
        parsed = []
        seen_codes = []
        for raw in analytes:
            if not isinstance(raw, dict):
                return _err("VALIDATION_ERROR", "each analyte must be an object", "analytes")
            code = raw.get("code")
            unit = raw.get("unit")
            method = raw.get("method")
            value = raw.get("value")
            reference = self.config.reference_entries.get(code) if isinstance(code, str) else None
            if reference is None or reference.ref_type != "ANALYTE":
                return _err(
                    "VALIDATION_ERROR",
                    f"analyte code {code!r} is not one of {list(ANALYTE_CODES)}",
                    "analytes",
                )
            if code in seen_codes:
                return _err(
                    "VALIDATION_ERROR", f"analyte {code} appears more than once", "analytes"
                )
            if unit != reference.attributes.unit:
                return _err(
                    "VALIDATION_ERROR",
                    f"analyte {code} must report unit {reference.attributes.unit}, got {unit!r}",
                    "analytes",
                )
            if method != reference.attributes.method:
                return _err(
                    "VALIDATION_ERROR",
                    f"analyte {code} must report method {reference.attributes.method}, got {method!r}",
                    "analytes",
                )
            number = _num(value)
            if number is None:
                return _err(
                    "VALIDATION_ERROR", f"analyte {code} value must be a finite number", "analytes"
                )
            seen_codes.append(code)
            parsed.append(
                ResultAnalyte(
                    code=code,
                    value=value if isinstance(value, int) else number,
                    unit=unit,
                    method=method,
                )
            )

        ordered_codes = list(order.analytes)
        missing = [c for c in ordered_codes if c not in seen_codes]
        extra = [c for c in seen_codes if c not in ordered_codes]
        if missing or extra:
            return _err(
                "VALIDATION_ERROR",
                f"result analytes must be exactly the ordered analytes {ordered_codes} of sample "
                f"order {sample_order_id}"
                + (f"; missing {missing}" if missing else "")
                + (f"; unexpected {extra}" if extra else ""),
                "analytes",
            )

        held = self.config.lab_results.get(result_id) or []
        for record in held:
            if record.result_version == result_version:
                return _err(
                    "DUPLICATE_VERSION",
                    f"result {result_id} version {result_version} is already held",
                    "result_version",
                )
        current = self._current(held, "result_version")
        if current is None:
            if result_version != 1:
                return _err(
                    "VERSION_GAP",
                    f"result {result_id} version {result_version} requires version 1 to be held first",
                    "result_version",
                )
            if previous_version is not None:
                return _err(
                    "PREDECESSOR_MISMATCH",
                    "previous_version must be null on result version 1",
                    "previous_version",
                )
            if status != "FINAL":
                return _err(
                    "VALIDATION_ERROR", "result version 1 must be FINAL", "status"
                )
        else:
            if current.status == "VOID":
                return _err(
                    "TERMINAL_VERSION",
                    f"result {result_id} version {current.result_version} is VOID and terminal",
                    "status",
                )
            expected = current.result_version + 1
            if result_version != expected:
                return _err(
                    "VERSION_GAP",
                    f"result {result_id} version {result_version} does not chain from version "
                    f"{current.result_version}; the next accepted version is {expected}",
                    "result_version",
                )
            if previous_version != current.result_version:
                return _err(
                    "PREDECESSOR_MISMATCH",
                    f"previous_version must name the held version {current.result_version}",
                    "previous_version",
                )
            if status == "FINAL":
                return _err(
                    "VALIDATION_ERROR",
                    f"a higher version of result {result_id} must be CORRECTED or VOID",
                    "status",
                )
            if sample_order_id != current.sample_order_id:
                return _err(
                    "VALIDATION_ERROR",
                    f"sample_order_id must stay {current.sample_order_id} across versions of result "
                    f"{result_id}",
                    "sample_order_id",
                )
            if completed != _parse_instant(current.completed_at):
                return _err(
                    "VALIDATION_ERROR",
                    f"completed_at must be preserved as {current.completed_at} across versions of "
                    f"result {result_id}",
                    "completed_at",
                )
            if status == "VOID":
                current_signature = [
                    (a.code, _dec(a.value), a.unit, a.method) for a in current.analytes
                ]
                new_signature = [(a.code, _dec(a.value), a.unit, a.method) for a in parsed]
                if sorted(current_signature, key=str) != sorted(new_signature, key=str):
                    return _err(
                        "VALIDATION_ERROR",
                        f"a VOID version of result {result_id} must repeat the values it retires "
                        f"(version {current.result_version})",
                        "analytes",
                    )

        try:
            record = LabResult(
                result_id=result_id,
                result_version=result_version,
                previous_version=previous_version,
                status=status,
                sample_order_id=sample_order_id,
                lot_id=lot_id,
                completed_at=completed_at,
                reported_at=reported_at,
                analytes=parsed,
            )
        except ValidationError as exc:
            return _err("VALIDATION_ERROR", f"lab result is invalid: {exc.errors()[0]['msg']}")

        wire = record.model_dump()
        self.config.lab_results[result_id] = held + [record]
        return wire

    @tool
    def import_label_registration_decision(
        self,
        decision_id: str,
        decision_version: int,
        previous_version: Optional[int],
        registration_id: str,
        registration_version: int,
        status: str,
        effective_date: Optional[str],
        expiration_date: Optional[str],
        conditions: Optional[List[str]],
        decided_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Receive one versioned New York SLA decision on an exact local registration application version.

        A decision authorizes only the registration_id and registration_version it names, and
        WITHDRAWN is terminal. APPROVED and CONDITIONAL carry both inclusive America/New_York dates;
        DENIED and WITHDRAWN carry neither. The stored decision drives the confirmation gate.

        Args:
            decision_id: SLA-assigned decision identifier, such as DEC-2026-0217.
            decision_version: Version number, at least 1.
            previous_version: Immediately preceding decision_version; null only on version 1.
            registration_id: Locally held registration application identifier.
            registration_version: Exact locally held application version named by the decision.
            status: APPROVED, CONDITIONAL, DENIED or WITHDRAWN.
            effective_date: Inclusive effective date YYYY-MM-DD, or null for DENIED/WITHDRAWN.
            expiration_date: Inclusive expiration date YYYY-MM-DD, or null for DENIED/WITHDRAWN.
            conditions: Null, or the non-empty condition strings of a CONDITIONAL decision.
            decided_at: Timezone-aware ISO 8601 decision instant, at or after the application's submitted_at.

        Returns:
            The stored decision wire object, or an error envelope with code, message and field; a
            refusal writes nothing.
        """
        if not isinstance(decision_id, str) or not decision_id.strip():
            return _err("VALIDATION_ERROR", "decision_id must be a non-empty string", "decision_id")
        if not _is_int(decision_version) or decision_version < 1:
            return _err("VALIDATION_ERROR", "decision_version must be an integer >= 1", "decision_version")
        if previous_version is not None and not _is_int(previous_version):
            return _err("VALIDATION_ERROR", "previous_version must be an integer or null", "previous_version")
        if not isinstance(registration_id, str) or not registration_id:
            return _err("VALIDATION_ERROR", "registration_id must be a non-empty string", "registration_id")
        if not _is_int(registration_version) or registration_version < 1:
            return _err(
                "VALIDATION_ERROR",
                "registration_version must be an integer >= 1",
                "registration_version",
            )
        if status not in ("APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"):
            return _err(
                "VALIDATION_ERROR",
                "status must be APPROVED, CONDITIONAL, DENIED or WITHDRAWN",
                "status",
            )

        applications = self.config.registration_applications.get(registration_id) or []
        application = next(
            (a for a in applications if a.registration_version == registration_version), None
        )
        if application is None:
            return _err(
                "NOT_FOUND",
                f"registration {registration_id} version {registration_version} is not held",
                "registration_id",
            )

        decided = _parse_instant(decided_at)
        if decided is None:
            return _err(
                "VALIDATION_ERROR",
                "decided_at must be a timezone-aware ISO 8601 instant",
                "decided_at",
            )
        submitted = _parse_instant(application.submitted_at)
        if submitted is not None and decided < submitted:
            return _err(
                "VALIDATION_ERROR",
                f"decided_at must be at or after the application submitted_at {application.submitted_at}",
                "decided_at",
            )
        if decided > self._now():
            return _err(
                "VALIDATION_ERROR",
                f"decided_at must not be after current_time {self.config.current_time}",
                "decided_at",
            )

        if status in ("APPROVED", "CONDITIONAL"):
            effective = _parse_date(effective_date)
            expiration = _parse_date(expiration_date)
            if effective is None or expiration is None:
                return _err(
                    "VALIDATION_ERROR",
                    f"{status} requires effective_date and expiration_date as YYYY-MM-DD dates",
                    "effective_date",
                )
            if expiration < effective:
                return _err(
                    "VALIDATION_ERROR",
                    "effective_date must be on or before expiration_date",
                    "effective_date",
                )
        else:
            if effective_date is not None or expiration_date is not None:
                return _err(
                    "VALIDATION_ERROR",
                    f"{status} requires effective_date and expiration_date to be null",
                    "effective_date",
                )
            effective = None
            expiration = None

        if status == "CONDITIONAL":
            if not isinstance(conditions, list) or not conditions:
                return _err(
                    "VALIDATION_ERROR",
                    "CONDITIONAL requires a non-empty conditions array",
                    "conditions",
                )
            for condition in conditions:
                if not isinstance(condition, str) or not condition.strip():
                    return _err(
                        "VALIDATION_ERROR",
                        "conditions must be non-empty strings",
                        "conditions",
                    )
            stored_conditions = list(conditions)
        else:
            if conditions is not None:
                return _err(
                    "VALIDATION_ERROR",
                    f"{status} requires conditions to be null",
                    "conditions",
                )
            stored_conditions = None

        held = self.config.registration_decisions.get(decision_id) or []
        for record in held:
            if record.decision_version == decision_version:
                return _err(
                    "DUPLICATE_VERSION",
                    f"decision {decision_id} version {decision_version} is already held",
                    "decision_version",
                )
        current = self._current(held, "decision_version")
        if current is None:
            if decision_version != 1:
                return _err(
                    "VERSION_GAP",
                    f"decision {decision_id} version {decision_version} requires version 1 to be held first",
                    "decision_version",
                )
            if previous_version is not None:
                return _err(
                    "PREDECESSOR_MISMATCH",
                    "previous_version must be null on decision version 1",
                    "previous_version",
                )
        else:
            if current.status == "WITHDRAWN":
                return _err(
                    "TERMINAL_VERSION",
                    f"decision {decision_id} version {current.decision_version} is WITHDRAWN and terminal",
                    "status",
                )
            expected = current.decision_version + 1
            if decision_version != expected:
                return _err(
                    "VERSION_GAP",
                    f"decision {decision_id} version {decision_version} does not chain from version "
                    f"{current.decision_version}; the next accepted version is {expected}",
                    "decision_version",
                )
            if previous_version != current.decision_version:
                return _err(
                    "PREDECESSOR_MISMATCH",
                    f"previous_version must name the held version {current.decision_version}",
                    "previous_version",
                )
            if (
                current.registration_id != registration_id
                or current.registration_version != registration_version
            ):
                return _err(
                    "VALIDATION_ERROR",
                    f"a higher version of decision {decision_id} must keep registration "
                    f"{current.registration_id} version {current.registration_version}",
                    "registration_id",
                )

        try:
            record = RegistrationDecision(
                decision_id=decision_id,
                decision_version=decision_version,
                previous_version=previous_version,
                registration_id=registration_id,
                registration_version=registration_version,
                status=status,
                effective_date=effective.isoformat() if effective else None,
                expiration_date=expiration.isoformat() if expiration else None,
                conditions=stored_conditions,
                decided_at=decided_at,
            )
        except ValidationError as exc:
            return _err("VALIDATION_ERROR", f"registration decision is invalid: {exc.errors()[0]['msg']}")

        wire = record.model_dump()
        self.config.registration_decisions[decision_id] = held + [record]
        return wire

    @tool
    def import_purchase_order(
        self,
        po_id: str,
        po_version: int,
        previous_version: Optional[int],
        status: str,
        account_id: str,
        items: list,
        requested_ship_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        submitted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Receive one versioned Hudson Wine Merchants purchase order for account HWM-014.

        Version 1 must be SUBMITTED; later versions chain by previous_version and may correct items
        or the requested ship date, while CANCELLED repeats the prior items and is terminal.

        Args:
            po_id: Distributor-assigned purchase-order identifier, such as PO-2026-0451.
            po_version: Version number, at least 1.
            previous_version: Immediately preceding po_version; null only on version 1.
            status: SUBMITTED or CANCELLED.
            account_id: Distributor account reference, HWM-014.
            items: Non-empty array of objects with product_code, four-digit vintage, positive integer
                cases, bottle_size_ml matching the product reference, and case_price_usd with two
                decimals; unique by product_code and vintage.
            requested_ship_date: America/New_York calendar ship date requested, YYYY-MM-DD.
            submitted_at: Timezone-aware ISO 8601 submission instant, not after current_time.

        Returns:
            The stored purchase-order wire object, or an error envelope with code, message and field;
            a refusal writes nothing.
        """
        if not isinstance(po_id, str) or not po_id.strip():
            return _err("VALIDATION_ERROR", "po_id must be a non-empty string", "po_id")
        if not _is_int(po_version) or po_version < 1:
            return _err("VALIDATION_ERROR", "po_version must be an integer >= 1", "po_version")
        if previous_version is not None and not _is_int(previous_version):
            return _err("VALIDATION_ERROR", "previous_version must be an integer or null", "previous_version")
        if status not in ("SUBMITTED", "CANCELLED"):
            return _err("VALIDATION_ERROR", "status must be SUBMITTED or CANCELLED", "status")
        if not isinstance(account_id, str) or not account_id:
            return _err("VALIDATION_ERROR", "account_id must be a non-empty string", "account_id")
        account = self.config.reference_entries.get(account_id)
        if account is None or account.ref_type != "ACCOUNT":
            return _err(
                "VALIDATION_ERROR", f"account_id {account_id} is not a held ACCOUNT reference", "account_id"
            )

        requested = _parse_date(requested_ship_date)
        if requested is None:
            return _err(
                "VALIDATION_ERROR",
                "requested_ship_date must be an America/New_York calendar date in YYYY-MM-DD form",
                "requested_ship_date",
            )
        submitted = _parse_instant(submitted_at)
        if submitted is None:
            return _err(
                "VALIDATION_ERROR",
                "submitted_at must be a timezone-aware ISO 8601 instant",
                "submitted_at",
            )
        if submitted > self._now():
            return _err(
                "VALIDATION_ERROR",
                f"submitted_at must not be after current_time {self.config.current_time}",
                "submitted_at",
            )
        submitted_local = _local_dt(submitted, self.config.timezone).date()
        if requested < submitted_local:
            return _err(
                "VALIDATION_ERROR",
                f"requested_ship_date must be on or after the local submission date "
                f"{submitted_local.isoformat()}",
                "requested_ship_date",
            )

        if not isinstance(items, list) or not items:
            return _err("VALIDATION_ERROR", "items must be a non-empty array", "items")
        parsed_items = []
        seen_keys = []
        for raw in items:
            if not isinstance(raw, dict):
                return _err("VALIDATION_ERROR", "each item must be an object", "items")
            product_code = raw.get("product_code")
            vintage = raw.get("vintage")
            cases = raw.get("cases")
            size = raw.get("bottle_size_ml")
            price = raw.get("case_price_usd")
            if not isinstance(product_code, str) or not product_code:
                return _err("VALIDATION_ERROR", "item product_code must be an exact string", "items")
            product = self._product_for(product_code)
            if product is None:
                return _err(
                    "VALIDATION_ERROR",
                    f"product_code {product_code} is not a held PRODUCT reference",
                    "items",
                )
            if not _is_int(vintage) or not (1000 <= vintage <= 9999):
                return _err("VALIDATION_ERROR", "item vintage must be a four-digit integer", "items")
            if not _is_int(cases) or cases < 1:
                return _err("VALIDATION_ERROR", "item cases must be a positive integer", "items")
            if not _is_int(size) or size < 1:
                return _err("VALIDATION_ERROR", "item bottle_size_ml must be a positive integer", "items")
            if product.attributes.bottle_size_ml is not None and size != product.attributes.bottle_size_ml:
                return _err(
                    "VALIDATION_ERROR",
                    f"item bottle_size_ml must be {product.attributes.bottle_size_ml} for {product_code}",
                    "items",
                )
            price_value = _num(price)
            if price_value is None or price_value < 0:
                return _err(
                    "VALIDATION_ERROR", "item case_price_usd must be a non-negative number", "items"
                )
            price_dec = _dec(price_value)
            if price_dec != price_dec.quantize(Decimal("0.01")):
                return _err(
                    "VALIDATION_ERROR", "item case_price_usd must have at most two decimal places", "items"
                )
            key = (product_code, vintage)
            if key in seen_keys:
                return _err(
                    "VALIDATION_ERROR",
                    "purchase-order items must be unique by product_code and vintage",
                    "items",
                )
            seen_keys.append(key)
            parsed_items.append(
                PurchaseOrderItem(
                    product_code=product_code,
                    vintage=vintage,
                    cases=cases,
                    bottle_size_ml=size,
                    case_price_usd=price_value,
                )
            )

        held = self.config.purchase_orders.get(po_id) or []
        for record in held:
            if record.po_version == po_version:
                return _err(
                    "DUPLICATE_VERSION",
                    f"purchase order {po_id} version {po_version} is already held",
                    "po_version",
                )
        current = self._current(held, "po_version")
        if current is None:
            if po_version != 1:
                return _err(
                    "VERSION_GAP",
                    f"purchase order {po_id} version {po_version} requires version 1 to be held first",
                    "po_version",
                )
            if previous_version is not None:
                return _err(
                    "PREDECESSOR_MISMATCH",
                    "previous_version must be null on purchase-order version 1",
                    "previous_version",
                )
            if status != "SUBMITTED":
                return _err(
                    "VALIDATION_ERROR", "purchase-order version 1 must be SUBMITTED", "status"
                )
        else:
            if current.status == "CANCELLED":
                return _err(
                    "TERMINAL_VERSION",
                    f"purchase order {po_id} version {current.po_version} is CANCELLED and terminal",
                    "status",
                )
            expected = current.po_version + 1
            if po_version != expected:
                return _err(
                    "VERSION_GAP",
                    f"purchase order {po_id} version {po_version} does not chain from version "
                    f"{current.po_version}; the next accepted version is {expected}",
                    "po_version",
                )
            if previous_version != current.po_version:
                return _err(
                    "PREDECESSOR_MISMATCH",
                    f"previous_version must name the held version {current.po_version}",
                    "previous_version",
                )
            if status == "CANCELLED":
                if requested.isoformat() != current.requested_ship_date:
                    return _err(
                        "VALIDATION_ERROR",
                        f"a CANCELLED version must repeat requested_ship_date "
                        f"{current.requested_ship_date}",
                        "requested_ship_date",
                    )
                current_items = [
                    (i.product_code, i.vintage, i.cases, i.bottle_size_ml, _dec(i.case_price_usd))
                    for i in current.items
                ]
                new_items = [
                    (i.product_code, i.vintage, i.cases, i.bottle_size_ml, _dec(i.case_price_usd))
                    for i in parsed_items
                ]
                if sorted(current_items, key=str) != sorted(new_items, key=str):
                    return _err(
                        "VALIDATION_ERROR",
                        f"a CANCELLED version of purchase order {po_id} must repeat the items it retires "
                        f"(version {current.po_version})",
                        "items",
                    )

        try:
            record = PurchaseOrder(
                po_id=po_id,
                po_version=po_version,
                previous_version=previous_version,
                status=status,
                account_id=account_id,
                items=parsed_items,
                requested_ship_date=requested.isoformat(),
                submitted_at=submitted_at,
            )
        except ValidationError as exc:
            return _err("VALIDATION_ERROR", f"purchase order is invalid: {exc.errors()[0]['msg']}")

        wire = record.model_dump()
        self.config.purchase_orders[po_id] = held + [record]
        return wire

    # -- outbound wires -----------------------------------------------------

    @tool
    def export_sample_order(
        self,
        sample_order_id: str,
        status: str,
        lot_id: str,
        sample_type: str,
        collected_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        analytes: List[str],
        rush: bool,
    ) -> dict:
        """Export a new SUBMITTED sample order or a CANCELLED higher version to Finger Lakes Wine Lab.

        A new identifier creates SUBMITTED version 1 for an ACTIVE lot whose current harvest ticket
        is DELIVERED, deriving ticket_id from the lot. An existing identifier accepts only a
        CANCELLED version repeating the current values; lot_id is immutable, so a wrong lot needs a
        new sample_order_id.

        Args:
            sample_order_id: Sample-order identifier; a new string creates version 1.
            status: SUBMITTED for a new order, CANCELLED for a terminal cancellation version.
            lot_id: Lot being sampled; must equal the current lot_id when cancelling.
            sample_type: JUICE for pressed juice or WINE for fermenting or finished wine.
            collected_at: Timezone-aware ISO 8601 collection instant, at or after the lot's pressed_at.
            analytes: Non-empty unique subset of BRIX, TA, PH, YAN.
            rush: Whether the laboratory should expedite the sample.

        Returns:
            The full sample-order wire object, or an error envelope with code, message and field; a
            refusal writes nothing.
        """
        if not isinstance(sample_order_id, str) or not sample_order_id.strip():
            return _err(
                "VALIDATION_ERROR", "sample_order_id must be a non-empty string", "sample_order_id"
            )
        if status not in ("SUBMITTED", "CANCELLED"):
            return _err("VALIDATION_ERROR", "status must be SUBMITTED or CANCELLED", "status")
        if sample_type not in ("JUICE", "WINE"):
            return _err("VALIDATION_ERROR", "sample_type must be JUICE or WINE", "sample_type")
        if not isinstance(lot_id, str) or not lot_id:
            return _err("VALIDATION_ERROR", "lot_id must be a non-empty string", "lot_id")
        if not isinstance(rush, bool):
            return _err("VALIDATION_ERROR", "rush must be a boolean", "rush")
        collected = _parse_instant(collected_at)
        if collected is None:
            return _err(
                "VALIDATION_ERROR",
                "collected_at must be a timezone-aware ISO 8601 instant",
                "collected_at",
            )
        if not isinstance(analytes, list) or not analytes:
            return _err("VALIDATION_ERROR", "analytes must be a non-empty array", "analytes")
        checked: List[str] = []
        for code in analytes:
            if not isinstance(code, str) or code not in ANALYTE_CODES:
                return _err(
                    "VALIDATION_ERROR",
                    f"analytes must be drawn from {list(ANALYTE_CODES)}",
                    "analytes",
                )
            if code in checked:
                return _err("VALIDATION_ERROR", f"analyte {code} appears more than once", "analytes")
            checked.append(code)

        held = self.config.sample_orders.get(sample_order_id) or []
        current = self._current(held, "order_version")
        if current is None:
            if status != "SUBMITTED":
                return _err(
                    "VALIDATION_ERROR",
                    "a new sample order must be exported with status SUBMITTED",
                    "status",
                )
            lot = self.config.lots.get(lot_id)
            if lot is None:
                return _err("NOT_FOUND", f"lot {lot_id} is not a crush-house lot", "lot_id")
            if lot.status != "ACTIVE":
                return _err(
                    "VALIDATION_ERROR",
                    f"lot {lot_id} is {lot.status}; only an ACTIVE lot may receive a new sample order",
                    "lot_id",
                )
            tickets = self.config.harvest_tickets.get(lot.ticket_id) or []
            ticket = self._current(tickets, "ticket_version")
            if ticket is None or ticket.status != "DELIVERED":
                return _err(
                    "INTAKE_AUTHORITY_LOST",
                    f"lot {lot_id} has no current DELIVERED harvest ticket for {lot.ticket_id}; no new "
                    f"sample order may be exported",
                    "lot_id",
                )
            pressed = _parse_instant(lot.pressed_at)
            if pressed is not None and collected < pressed:
                return _err(
                    "VALIDATION_ERROR",
                    f"collected_at must be at or after the lot pressed_at {lot.pressed_at}",
                    "collected_at",
                )
            if collected > self._now():
                return _err(
                    "VALIDATION_ERROR",
                    f"collected_at must not be after current_time {self.config.current_time}",
                    "collected_at",
                )
            record = SampleOrder(
                sample_order_id=sample_order_id,
                order_version=1,
                previous_version=None,
                status="SUBMITTED",
                lot_id=lot_id,
                ticket_id=lot.ticket_id,
                sample_type=sample_type,
                collected_at=collected_at,
                analytes=list(checked),
                rush=rush,
            )
            wire = record.model_dump()
            self.config.sample_orders[sample_order_id] = held + [record]
            return wire

        if current.status == "CANCELLED":
            return _err(
                "TERMINAL_VERSION",
                f"sample order {sample_order_id} version {current.order_version} is CANCELLED and terminal",
                "status",
            )
        if status != "CANCELLED":
            return _err(
                "VALIDATION_ERROR",
                f"sample order {sample_order_id} is held; only a CANCELLED higher version may be exported",
                "status",
            )
        if lot_id != current.lot_id:
            return _err(
                "VALIDATION_ERROR",
                "a CANCELLED sample order must repeat the current lot_id",
                "lot_id",
            )
        if sample_type != current.sample_type:
            return _err(
                "VALIDATION_ERROR",
                f"a CANCELLED sample order must repeat sample_type {current.sample_type}",
                "sample_type",
            )
        if sorted(checked) != sorted(current.analytes):
            return _err(
                "VALIDATION_ERROR",
                f"a CANCELLED sample order must repeat the ordered analytes {current.analytes}",
                "analytes",
            )
        if rush != current.rush:
            return _err(
                "VALIDATION_ERROR",
                f"a CANCELLED sample order must repeat rush {current.rush}",
                "rush",
            )
        if collected != _parse_instant(current.collected_at):
            return _err(
                "VALIDATION_ERROR",
                f"a CANCELLED sample order must repeat collected_at {current.collected_at}",
                "collected_at",
            )

        record = SampleOrder(
            sample_order_id=sample_order_id,
            order_version=current.order_version + 1,
            previous_version=current.order_version,
            status="CANCELLED",
            lot_id=current.lot_id,
            ticket_id=current.ticket_id,
            sample_type=current.sample_type,
            collected_at=current.collected_at,
            analytes=list(current.analytes),
            rush=current.rush,
        )
        wire = record.model_dump()
        self.config.sample_orders[sample_order_id] = held + [record]
        return wire

    @tool
    def export_label_registration_application(
        self,
        registration_id: str,
        status: str,
        brand_name: str,
        product_name: str,
        vintage: int,
        appellation: str,
        varietal: str,
        alcohol_percent: float,
        bottle_size_ml: int,
        label_image_ref: str,
    ) -> dict:
        """Export a new, corrected or withdrawn brand-label registration application to New York SLA.

        A new identifier creates SUBMITTED version 1 for one brand, product name, vintage and varietal
        label taken from the product catalogue. An existing identifier accepts a higher SUBMITTED
        version correcting appellation, alcohol, bottle size or label reference, or a terminal
        WITHDRAWN version repeating the values it retires; a brand, product, vintage or varietal
        change needs a new registration_id.

        Args:
            registration_id: Application identifier; a new string creates version 1.
            status: SUBMITTED for a new or corrected application, WITHDRAWN for a terminal withdrawal.
            brand_name: Brand or trade name; fixed for one registration_id.
            product_name: Product name; fixed for one registration_id.
            vintage: Four-digit vintage year; fixed for one registration_id.
            appellation: Finger Lakes or New York from the appellation reference rows.
            varietal: Varietal designation; fixed for one registration_id.
            alcohol_percent: Alcohol by volume percent to one decimal.
            bottle_size_ml: Net contents in milliliters as a positive integer.
            label_image_ref: Exact opaque label-image reference string.

        Returns:
            The full registration-application wire object, or an error envelope with code, message and
            field; a refusal writes nothing.
        """
        if not isinstance(registration_id, str) or not registration_id.strip():
            return _err(
                "VALIDATION_ERROR", "registration_id must be a non-empty string", "registration_id"
            )
        if status not in ("SUBMITTED", "WITHDRAWN"):
            return _err("VALIDATION_ERROR", "status must be SUBMITTED or WITHDRAWN", "status")
        if not isinstance(brand_name, str) or not brand_name.strip():
            return _err("VALIDATION_ERROR", "brand_name must be a non-empty string", "brand_name")
        if not isinstance(product_name, str) or not product_name.strip():
            return _err("VALIDATION_ERROR", "product_name must be a non-empty string", "product_name")
        if not _is_int(vintage) or not (1000 <= vintage <= 9999):
            return _err("VALIDATION_ERROR", "vintage must be a four-digit integer", "vintage")
        if not isinstance(varietal, str) or not varietal.strip():
            return _err("VALIDATION_ERROR", "varietal must be a non-empty string", "varietal")
        appellation_ref = (
            self.config.reference_entries.get(appellation) if isinstance(appellation, str) else None
        )
        if appellation_ref is None or appellation_ref.ref_type != "APPELLATION":
            return _err(
                "VALIDATION_ERROR",
                f"appellation {appellation!r} is not a held APPELLATION reference",
                "appellation",
            )
        alcohol = _num(alcohol_percent)
        if alcohol is None or alcohol <= 0 or alcohol > 100:
            return _err(
                "VALIDATION_ERROR",
                "alcohol_percent must be a finite number greater than 0 and at most 100",
                "alcohol_percent",
            )
        alcohol_dec = _dec(alcohol)
        if alcohol_dec != alcohol_dec.quantize(Decimal("0.1")):
            return _err(
                "VALIDATION_ERROR", "alcohol_percent must have at most one decimal place", "alcohol_percent"
            )
        if not _is_int(bottle_size_ml) or bottle_size_ml < 1:
            return _err(
                "VALIDATION_ERROR", "bottle_size_ml must be a positive integer", "bottle_size_ml"
            )
        if not isinstance(label_image_ref, str) or not label_image_ref.strip():
            return _err(
                "VALIDATION_ERROR", "label_image_ref must be a non-empty exact string", "label_image_ref"
            )
        catalogue_match = None
        for reference in self.config.reference_entries.values():
            if reference.ref_type != "PRODUCT":
                continue
            attributes = reference.attributes
            if (
                attributes.brand_name == brand_name
                and attributes.product_name == product_name
                and attributes.varietal == varietal
            ):
                catalogue_match = reference
                break
        if catalogue_match is None:
            return _err(
                "VALIDATION_ERROR",
                f"brand_name {brand_name!r}, product_name {product_name!r} and varietal {varietal!r} "
                f"do not match a held PRODUCT reference",
                "product_name",
            )

        held = self.config.registration_applications.get(registration_id) or []
        current = self._current(held, "registration_version")
        if current is None:
            if status != "SUBMITTED":
                return _err(
                    "VALIDATION_ERROR",
                    "a new registration application must be exported with status SUBMITTED",
                    "status",
                )
            for other_id, versions in self.config.registration_applications.items():
                other = self._current(versions, "registration_version")
                if other is None or other.status != "SUBMITTED":
                    continue
                if (
                    other.brand_name == brand_name
                    and other.product_name == product_name
                    and other.vintage == vintage
                    and other.varietal == varietal
                ):
                    return _err(
                        "VALIDATION_ERROR",
                        f"registration {other_id} already covers {brand_name} {product_name} "
                        f"{vintage} {varietal}; use a higher registration_version for a label "
                        f"particular correction or withdraw it before filing a new label",
                        "registration_id",
                    )
            record = RegistrationApplication(
                registration_id=registration_id,
                registration_version=1,
                previous_version=None,
                status="SUBMITTED",
                brand_name=brand_name,
                product_name=product_name,
                vintage=vintage,
                appellation=appellation,
                varietal=varietal,
                alcohol_percent=alcohol,
                bottle_size_ml=bottle_size_ml,
                label_image_ref=label_image_ref,
                submitted_at=self.config.current_time,
            )
            wire = record.model_dump()
            self.config.registration_applications[registration_id] = held + [record]
            return wire

        if current.status == "WITHDRAWN":
            return _err(
                "TERMINAL_VERSION",
                f"registration {registration_id} version {current.registration_version} is WITHDRAWN "
                f"and terminal; file a new registration_id",
                "status",
            )
        if current.brand_name != brand_name:
            return _err(
                "VALIDATION_ERROR",
                f"a brand change requires a new registration_id; {registration_id} is "
                f"{current.brand_name}",
                "brand_name",
            )
        if current.product_name != product_name:
            return _err(
                "VALIDATION_ERROR",
                f"a product-name change requires a new registration_id; {registration_id} is "
                f"{current.product_name}",
                "product_name",
            )
        if current.vintage != vintage:
            return _err(
                "VALIDATION_ERROR", "a vintage change requires a new registration_id", "vintage"
            )
        if current.varietal != varietal:
            return _err(
                "VALIDATION_ERROR",
                f"a varietal change requires a new registration_id; {registration_id} is "
                f"{current.varietal}",
                "varietal",
            )
        changed = (
            current.appellation != appellation
            or _dec(current.alcohol_percent) != alcohol_dec
            or current.bottle_size_ml != bottle_size_ml
            or current.label_image_ref != label_image_ref
        )
        if status == "WITHDRAWN":
            if changed:
                return _err(
                    "VALIDATION_ERROR",
                    f"a WITHDRAWN version of {registration_id} must repeat all non-status fields of "
                    f"version {current.registration_version}",
                    "status",
                )
        else:
            if not changed:
                return _err(
                    "VALIDATION_ERROR",
                    "a corrected application version must change appellation, alcohol_percent, "
                    "bottle_size_ml or label_image_ref",
                    "label_image_ref",
                )

        record = RegistrationApplication(
            registration_id=registration_id,
            registration_version=current.registration_version + 1,
            previous_version=current.registration_version,
            status=status,
            brand_name=current.brand_name,
            product_name=current.product_name,
            vintage=current.vintage,
            appellation=appellation,
            varietal=current.varietal,
            alcohol_percent=alcohol,
            bottle_size_ml=bottle_size_ml,
            label_image_ref=label_image_ref,
            submitted_at=self.config.current_time,
        )
        wire = record.model_dump()
        self.config.registration_applications[registration_id] = held + [record]
        return wire

    @tool
    def export_order_confirmation(
        self,
        confirmation_id: str,
        po_id: str,
        po_version: int,
        status: str,
        items: list,
        ship_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
    ) -> dict:
        """Export a new, corrected or cancelled order confirmation to Hudson Wine Merchants.

        CONFIRMED and PARTIAL are accepted only against the current SUBMITTED purchase-order version,
        for a single product and vintage, with every non-zero line resolving to the single current
        SUBMITTED registration application whose governing APPROVED or CONDITIONAL decision names that
        exact registration_version and whose inclusive effective and expiration dates contain
        ship_date. Registration references are derived, never supplied.

        Args:
            confirmation_id: Confirmation identifier; a new string creates version 1.
            po_id: Locally held purchase-order identifier.
            po_version: Exact purchase-order version acknowledged; must be the current held version.
            status: CONFIRMED, PARTIAL, or CANCELLED which is terminal and sets every case to 0.
            items: One object per purchase-order line with product_code, vintage and integer
                cases_confirmed from 0 through the ordered cases.
            ship_date: America/New_York calendar ship date in YYYY-MM-DD form.

        Returns:
            The full confirmation wire object, or an error envelope with code, message and field; a
            refusal writes nothing.
        """
        if not isinstance(confirmation_id, str) or not confirmation_id.strip():
            return _err(
                "VALIDATION_ERROR", "confirmation_id must be a non-empty string", "confirmation_id"
            )
        if not isinstance(po_id, str) or not po_id:
            return _err("VALIDATION_ERROR", "po_id must be a non-empty string", "po_id")
        if not _is_int(po_version) or po_version < 1:
            return _err("VALIDATION_ERROR", "po_version must be an integer >= 1", "po_version")
        if status not in ("CONFIRMED", "PARTIAL", "CANCELLED"):
            return _err(
                "VALIDATION_ERROR", "status must be CONFIRMED, PARTIAL or CANCELLED", "status"
            )
        ship = _parse_date(ship_date)
        if ship is None:
            return _err(
                "VALIDATION_ERROR",
                "ship_date must be an America/New_York calendar date in YYYY-MM-DD form",
                "ship_date",
            )

        po_rows = self.config.purchase_orders.get(po_id) or []
        if not po_rows:
            return _err("NOT_FOUND", f"purchase order {po_id} is not held", "po_id")
        po = next((p for p in po_rows if p.po_version == po_version), None)
        if po is None:
            return _err(
                "NOT_FOUND", f"purchase order {po_id} version {po_version} is not held", "po_id"
            )
        current_po = self._current(po_rows, "po_version")
        if current_po.po_version != po_version:
            return _err(
                "PO_VERSION_NOT_CURRENT",
                f"purchase order {po_id} version {po_version} is superseded by version "
                f"{current_po.po_version}; answer the current version",
                "po_version",
            )

        held = self.config.order_confirmations.get(confirmation_id) or []
        current = self._current(held, "confirmation_version")
        if current is not None:
            if current.status == "CANCELLED":
                return _err(
                    "TERMINAL_VERSION",
                    f"confirmation {confirmation_id} version {current.confirmation_version} is "
                    f"CANCELLED and terminal",
                    "status",
                )
            if current.po_id != po_id:
                return _err(
                    "VALIDATION_ERROR",
                    f"confirmation {confirmation_id} already acknowledges purchase order "
                    f"{current.po_id}; a new confirmation_id is required for {po_id}",
                    "po_id",
                )
            version = current.confirmation_version + 1
            previous = current.confirmation_version
        else:
            version = 1
            previous = None

        if po.status == "CANCELLED" and status != "CANCELLED":
            return _err(
                "PO_CANCELLED",
                f"purchase order {po_id} version {po_version} is CANCELLED; answer with a CANCELLED "
                f"confirmation",
                "status",
            )

        if not isinstance(items, list) or not items:
            return _err("VALIDATION_ERROR", "items must be a non-empty array", "items")
        ordered = {(i.product_code, i.vintage): i for i in po.items}
        parsed_items = []
        seen_keys = []
        for raw in items:
            if not isinstance(raw, dict):
                return _err("VALIDATION_ERROR", "each item must be an object", "items")
            product_code = raw.get("product_code")
            vintage = raw.get("vintage")
            confirmed = raw.get("cases_confirmed")
            key = (product_code, vintage)
            if key not in ordered:
                return _err(
                    "VALIDATION_ERROR",
                    f"item ({product_code}, {vintage}) is not a line of purchase order {po_id} version "
                    f"{po_version}",
                    "items",
                )
            if key in seen_keys:
                return _err(
                    "VALIDATION_ERROR",
                    "confirmation items must be unique by product_code and vintage",
                    "items",
                )
            seen_keys.append(key)
            if not _is_int(confirmed):
                return _err(
                    "VALIDATION_ERROR", "cases_confirmed must be an integer", "items"
                )
            if confirmed < 0 or confirmed > ordered[key].cases:
                return _err(
                    "VALIDATION_ERROR",
                    f"cases_confirmed for ({product_code}, {vintage}) must be from 0 through the "
                    f"ordered {ordered[key].cases}",
                    "items",
                )
            parsed_items.append(
                ConfirmationItem(
                    product_code=product_code, vintage=vintage, cases_confirmed=confirmed
                )
            )
        missing = [f"({c}, {v})" for (c, v) in ordered if (c, v) not in seen_keys]
        if missing:
            return _err(
                "VALIDATION_ERROR",
                f"items must cover every purchase-order line; missing {', '.join(missing)}",
                "items",
            )

        today = self._today()
        if status == "CANCELLED":
            expected_ship = (
                current.ship_date if current is not None else po.requested_ship_date
            )
            if ship.isoformat() != expected_ship:
                return _err(
                    "VALIDATION_ERROR",
                    f"a CANCELLED confirmation must carry ship_date {expected_ship}",
                    "ship_date",
                )
            for item in parsed_items:
                if item.cases_confirmed != 0:
                    return _err(
                        "VALIDATION_ERROR",
                        "status CANCELLED requires every cases_confirmed to be 0",
                        "items",
                    )
            registration_id, decision_id = self._derive_references(po)
            record = OrderConfirmation(
                confirmation_id=confirmation_id,
                confirmation_version=version,
                previous_version=previous,
                po_id=po_id,
                po_version=po_version,
                status="CANCELLED",
                items=parsed_items,
                ship_date=ship.isoformat(),
                registration_id=registration_id,
                registration_decision_id=decision_id,
                confirmed_at=self.config.current_time,
            )
            wire = record.model_dump()
            self.config.order_confirmations[confirmation_id] = held + [record]
            return wire

        # CONFIRMED / PARTIAL
        if ship < today:
            return _err(
                "SHIP_DATE_IN_PAST",
                _gate_message("SHIP_DATE_IN_PAST") + f" ({today.isoformat()})",
                "ship_date",
            )
        line_keys = {(i.product_code, i.vintage) for i in po.items}
        if len(line_keys) > 1:
            return _err("SPLIT_PO_REQUIRED", _gate_message("SPLIT_PO_REQUIRED"), "items")

        allocating = [i for i in parsed_items if i.cases_confirmed > 0]
        registration_id = None
        decision_id = None
        if allocating:
            head = po.items[0]
            line = self._gate_line(head.product_code, head.vintage, head.cases, ship, today)
            if line["failures"]:
                code = line["failures"][0]
                return _err(code, _gate_message(code), GATE_FIELD.get(code))
            registration_id = line["registration_id"]
            decision_id = line["decision_id"]
        else:
            registration_id, decision_id = self._derive_references(po)
            if registration_id is None:
                return _err(
                    "VALIDATION_ERROR",
                    f"a {status} confirmation that allocates no cases and cites no current decision "
                    f"must be exported as CANCELLED",
                    "items",
                )

        if status == "CONFIRMED":
            short = [
                i
                for i in parsed_items
                if i.cases_confirmed != ordered[(i.product_code, i.vintage)].cases
            ]
            if short:
                return _err(
                    "VALIDATION_ERROR",
                    "CONFIRMED requires every line at its ordered cases; use PARTIAL when a line is "
                    "reduced",
                    "status",
                )
        else:
            reduced = [
                i
                for i in parsed_items
                if i.cases_confirmed != ordered[(i.product_code, i.vintage)].cases
            ]
            if not reduced:
                return _err(
                    "VALIDATION_ERROR",
                    "PARTIAL requires at least one line reduced below its ordered cases or set to 0",
                    "status",
                )

        record = OrderConfirmation(
            confirmation_id=confirmation_id,
            confirmation_version=version,
            previous_version=previous,
            po_id=po_id,
            po_version=po_version,
            status=status,
            items=parsed_items,
            ship_date=ship.isoformat(),
            registration_id=registration_id,
            registration_decision_id=decision_id,
            confirmed_at=self.config.current_time,
        )
        wire = record.model_dump()
        self.config.order_confirmations[confirmation_id] = held + [record]
        return wire

    # -- local record keeping ----------------------------------------------

    @tool
    def record_pressing(
        self,
        lot_id: str,
        ticket_id: str,
        ticket_version: int,
        pressed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        press_net_weight_tons: float,
        vessel: str,
    ) -> dict:
        """Create a crush-house lot from the current DELIVERED harvest-ticket version.

        Derives grower, block and variety from the accepted ticket version and records the pressing
        evidence that sample orders and lab results will cite. One physical delivery is pressed
        once: a ticket_id may carry a new pressing only after its earlier lot was retired with
        reason PRESSING_ERROR, whichever ticket_version that lot accepted.

        Args:
            lot_id: New crush-house lot identifier, such as LOT-2026-032; must not already exist.
            ticket_id: Locally held harvest-ticket identifier not already pressed by a live lot.
            ticket_version: Exact ticket version relied on; must be the current held version and DELIVERED.
            pressed_at: Timezone-aware ISO 8601 pressing instant, at or after the ticket delivered_at.
            press_net_weight_tons: Pressed weight in US short tons to three decimals, greater than zero
                and not exceeding the accepted ticket net_weight_tons.
            vessel: Non-empty press or tank vessel identifier.

        Returns:
            The stored lot object including lot_id, status and retirement fields, or an error envelope
            with code, message and field; a refusal writes nothing.
        """
        if not isinstance(lot_id, str) or not lot_id.strip():
            return _err("VALIDATION_ERROR", "lot_id must be a non-empty string", "lot_id")
        if not isinstance(ticket_id, str) or not ticket_id:
            return _err("VALIDATION_ERROR", "ticket_id must be a non-empty string", "ticket_id")
        if not _is_int(ticket_version) or ticket_version < 1:
            return _err("VALIDATION_ERROR", "ticket_version must be an integer >= 1", "ticket_version")
        if not isinstance(vessel, str) or not vessel.strip():
            return _err("VALIDATION_ERROR", "vessel must be a non-empty string", "vessel")
        pressed = _parse_instant(pressed_at)
        if pressed is None:
            return _err(
                "VALIDATION_ERROR",
                "pressed_at must be a timezone-aware ISO 8601 instant",
                "pressed_at",
            )
        if lot_id in self.config.lots:
            return _err("DUPLICATE_LOT", f"lot {lot_id} already exists", "lot_id")

        tickets = self.config.harvest_tickets.get(ticket_id) or []
        if not tickets:
            return _err("NOT_FOUND", f"harvest ticket {ticket_id} is not held", "ticket_id")
        current = self._current(tickets, "ticket_version")
        if current.ticket_version != ticket_version:
            return _err(
                "VALIDATION_ERROR",
                f"ticket {ticket_id} version {ticket_version} is superseded by version "
                f"{current.ticket_version}",
                "ticket_version",
            )
        if current.status == "VOID":
            return _err(
                "VALIDATION_ERROR",
                f"ticket {ticket_id} version {ticket_version} is VOID and cannot be the basis of a "
                f"pressing",
                "ticket_version",
            )
        for existing in self.config.lots.values():
            if existing.ticket_id != ticket_id:
                continue
            if existing.status == "RETIRED" and existing.retirement_reason == "PRESSING_ERROR":
                continue
            return _err(
                "VALIDATION_ERROR",
                f"lot {existing.lot_id} already records the pressing of ticket {ticket_id} version "
                f"{existing.ticket_version}; re-pressing the same delivery is allowed only after that "
                f"lot is retired with reason PRESSING_ERROR",
                "ticket_id",
            )
        delivered = _parse_instant(current.delivered_at)
        if delivered is not None and pressed < delivered:
            return _err(
                "VALIDATION_ERROR",
                f"pressed_at must be at or after the ticket delivered_at {current.delivered_at}",
                "pressed_at",
            )
        if pressed > self._now():
            return _err(
                "VALIDATION_ERROR",
                f"pressed_at must not be after current_time {self.config.current_time}",
                "pressed_at",
            )
        weight = _num(press_net_weight_tons)
        if weight is None or weight <= 0:
            return _err(
                "VALIDATION_ERROR",
                "press_net_weight_tons must be a finite number greater than zero",
                "press_net_weight_tons",
            )
        weight_dec = _dec(weight)
        if weight_dec != weight_dec.quantize(Decimal("0.001")):
            return _err(
                "VALIDATION_ERROR",
                "press_net_weight_tons must have at most three decimal places",
                "press_net_weight_tons",
            )
        if weight_dec > _dec(current.net_weight_tons):
            return _err(
                "VALIDATION_ERROR",
                f"press_net_weight_tons must not exceed the accepted ticket net_weight_tons "
                f"{current.net_weight_tons}",
                "press_net_weight_tons",
            )

        record = Lot(
            lot_id=lot_id,
            ticket_id=ticket_id,
            ticket_version=ticket_version,
            grower_id=current.grower_id,
            block_id=current.block_id,
            variety=current.variety,
            pressed_at=pressed_at,
            press_net_weight_tons=weight,
            vessel=vessel,
            status="ACTIVE",
            retired_at=None,
            retirement_reason=None,
        )
        wire = record.model_dump()
        self.config.lots[lot_id] = record
        return wire

    @tool
    def retire_lot(self, lot_id: str, reason: str) -> dict:
        """Retire an ACTIVE lot when its harvest ticket is VOIDed or the pressing was recorded in error.

        Retirement preserves the lot, its sample orders and its lab results, blocks new sample orders
        and is terminal. TICKET_VOIDED requires the lot's current harvest-ticket version to be VOID.

        Args:
            lot_id: Active crush-house lot identifier to retire.
            reason: TICKET_VOIDED or PRESSING_ERROR.

        Returns:
            The lot object with status RETIRED, retired_at set to current_time and retirement_reason,
            or an error envelope with code, message and field; a refusal writes nothing.
        """
        if not isinstance(lot_id, str) or not lot_id:
            return _err("VALIDATION_ERROR", "lot_id must be a non-empty string", "lot_id")
        if reason not in ("TICKET_VOIDED", "PRESSING_ERROR"):
            return _err(
                "VALIDATION_ERROR", "reason must be TICKET_VOIDED or PRESSING_ERROR", "reason"
            )
        lot = self.config.lots.get(lot_id)
        if lot is None:
            return _err("NOT_FOUND", f"lot {lot_id} is not a crush-house lot", "lot_id")
        if lot.status == "RETIRED":
            return _err(
                "VALIDATION_ERROR", f"lot {lot_id} is already RETIRED", "lot_id"
            )
        if reason == "TICKET_VOIDED":
            tickets = self.config.harvest_tickets.get(lot.ticket_id) or []
            current = self._current(tickets, "ticket_version")
            if current is None or current.status != "VOID":
                return _err(
                    "VALIDATION_ERROR",
                    f"ticket {lot.ticket_id} has no current VOID version; use PRESSING_ERROR for a "
                    f"pressing recorded in error",
                    "reason",
                )

        updated = lot.model_copy(
            update={
                "status": "RETIRED",
                "retired_at": self.config.current_time,
                "retirement_reason": reason,
            }
        )
        wire = updated.model_dump()
        self.config.lots[lot_id] = updated
        return wire

    # -- preflight ---------------------------------------------------------

    @tool
    def preflight_order_confirmation(
        self,
        po_id: str,
        po_version: int,
        ship_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
    ) -> dict:
        """Read-only evaluation of a candidate ship date for a held purchase-order version.

        Reports, per purchase-order line, the registration and exact decision version that would be
        cited, plus any failing check such as NO_APPLICATION, APPLICATION_WITHDRAWN, NO_DECISION,
        DECISION_DENIED, DECISION_WITHDRAWN, NOT_YET_EFFECTIVE, EXPIRED, SHIP_DATE_IN_PAST,
        SPLIT_PO_REQUIRED or MULTIPLE_REGISTRATIONS. Writes nothing.

        Args:
            po_id: Locally held purchase-order identifier.
            po_version: Held purchase-order version to evaluate; need not be current.
            ship_date: Candidate America/New_York calendar ship date in YYYY-MM-DD form.

        Returns:
            An object with po_id, po_version, ship_date, feasible, overall failures, and lines carrying
            registration_id, registration_version, decision_id, decision_version, decision_status,
            conditions, effective_date, expiration_date and their own failures.
        """
        if not isinstance(po_id, str) or not po_id:
            return _err("VALIDATION_ERROR", "po_id must be a non-empty string", "po_id")
        if not _is_int(po_version) or po_version < 1:
            return _err("VALIDATION_ERROR", "po_version must be an integer >= 1", "po_version")
        ship = _parse_date(ship_date)
        if ship is None:
            return _err(
                "VALIDATION_ERROR",
                "ship_date must be an America/New_York calendar date in YYYY-MM-DD form",
                "ship_date",
            )
        rows = self.config.purchase_orders.get(po_id) or []
        po = next((p for p in rows if p.po_version == po_version), None)
        if po is None:
            return _err(
                "NOT_FOUND", f"purchase order {po_id} version {po_version} is not held", "po_id"
            )
        current_po = self._current(rows, "po_version")
        today = self._today()
        failures: List[str] = []
        if current_po.po_version != po_version:
            failures.append("PO_VERSION_NOT_CURRENT")
        if po.status == "CANCELLED":
            failures.append("PO_CANCELLED")
        lines = [
            self._gate_line(item.product_code, item.vintage, item.cases, ship, today)
            for item in po.items
        ]
        distinct: List[str] = []
        for line in lines:
            registration_id = line["registration_id"]
            if registration_id is None:
                continue
            if registration_id not in distinct:
                distinct.append(registration_id)
        if len(distinct) > 1 and "SPLIT_PO_REQUIRED" not in failures:
            failures.append("SPLIT_PO_REQUIRED")
        feasible = not failures and all(not line["failures"] for line in lines)
        return {
            "po_id": po_id,
            "po_version": po_version,
            "ship_date": ship.isoformat(),
            "feasible": feasible,
            "failures": failures,
            "lines": lines,
        }

    # -- readback ----------------------------------------------------------

    @tool
    def list_harvest_tickets(
        self,
        ticket_id: Optional[str] = None,
        current_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List locally held harvest-ticket versions for intake and lot-creation decisions.

        Args:
            ticket_id: Optional exact ticket identifier filter.
            current_only: When true return only the highest ticket_version per ticket_id; default true.
            limit: Maximum records to return; default 50.
            offset: Zero-based record offset; default 0.

        Returns:
            An envelope with records (exact harvest-ticket wire objects), total, limit and offset,
            ordered by ticket_id then version descending.
        """
        bad = self._page_args(limit, offset)
        if bad is not None:
            return bad
        if not isinstance(current_only, bool):
            return _err("VALIDATION_ERROR", "current_only must be a boolean", "current_only")
        if ticket_id is not None and not isinstance(ticket_id, str):
            return _err("VALIDATION_ERROR", "ticket_id must be an exact string", "ticket_id")
        return self._versioned_page(
            self.config.harvest_tickets,
            "ticket_id",
            "ticket_version",
            ticket_id,
            None,
            current_only,
            limit,
            offset,
        )

    @tool
    def list_lots(
        self,
        lot_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List crush-house lots and pressing records for sample-order eligibility and retirement history.

        Args:
            lot_id: Optional exact lot identifier filter.
            status: Optional ACTIVE or RETIRED status filter.
            limit: Maximum records to return; default 50.
            offset: Zero-based record offset; default 0.

        Returns:
            An envelope with records (lot objects including ticket_id, ticket_version, pressing
            particulars, status, retired_at and retirement_reason), total, limit and offset, ordered by
            lot_id.
        """
        bad = self._page_args(limit, offset)
        if bad is not None:
            return bad
        if lot_id is not None and not isinstance(lot_id, str):
            return _err("VALIDATION_ERROR", "lot_id must be an exact string", "lot_id")
        if status is not None and status not in ("ACTIVE", "RETIRED"):
            return _err("VALIDATION_ERROR", "status must be ACTIVE or RETIRED", "status")
        rows = [
            lot
            for lot in self.config.lots.values()
            if (lot_id is None or lot.lot_id == lot_id)
            and (status is None or lot.status == status)
        ]
        rows.sort(key=lambda lot: lot.lot_id)
        total = len(rows)
        page = rows[offset: offset + limit]
        return {
            "records": [lot.model_dump() for lot in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def list_sample_orders(
        self,
        sample_order_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        current_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List locally exported sample-order versions including cancellation history.

        Args:
            sample_order_id: Optional exact sample-order identifier filter.
            lot_id: Optional exact lot identifier filter.
            current_only: When true return only the highest order_version per sample_order_id; default true.
            limit: Maximum records to return; default 50.
            offset: Zero-based record offset; default 0.

        Returns:
            An envelope with records (exact sample-order wire objects), total, limit and offset, ordered
            by sample_order_id then version descending.
        """
        bad = self._page_args(limit, offset)
        if bad is not None:
            return bad
        if not isinstance(current_only, bool):
            return _err("VALIDATION_ERROR", "current_only must be a boolean", "current_only")
        if sample_order_id is not None and not isinstance(sample_order_id, str):
            return _err(
                "VALIDATION_ERROR", "sample_order_id must be an exact string", "sample_order_id"
            )
        if lot_id is not None and not isinstance(lot_id, str):
            return _err("VALIDATION_ERROR", "lot_id must be an exact string", "lot_id")
        predicate = None
        if lot_id is not None:
            predicate = lambda record: record.lot_id == lot_id  # noqa: E731
        return self._versioned_page(
            self.config.sample_orders,
            "sample_order_id",
            "order_version",
            sample_order_id,
            predicate,
            current_only,
            limit,
            offset,
        )

    @tool
    def list_lab_results(
        self,
        result_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        current_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List locally received lab-result versions with their analyte evidence and correction history.

        Args:
            result_id: Optional exact result identifier filter.
            sample_order_id: Optional exact sample-order identifier filter.
            lot_id: Optional exact lot identifier filter.
            current_only: When true return only the highest result_version per result_id; default true.
            limit: Maximum records to return; default 50.
            offset: Zero-based record offset; default 0.

        Returns:
            An envelope with records (exact lab-result wire objects with analyte objects of code, value,
            unit and method), total, limit and offset, ordered by result_id then version descending.
        """
        bad = self._page_args(limit, offset)
        if bad is not None:
            return bad
        if not isinstance(current_only, bool):
            return _err("VALIDATION_ERROR", "current_only must be a boolean", "current_only")
        for name, value in (
            ("result_id", result_id),
            ("sample_order_id", sample_order_id),
            ("lot_id", lot_id),
        ):
            if value is not None and not isinstance(value, str):
                return _err("VALIDATION_ERROR", f"{name} must be an exact string", name)
        predicate = lambda record: (  # noqa: E731
            (sample_order_id is None or record.sample_order_id == sample_order_id)
            and (lot_id is None or record.lot_id == lot_id)
        )
        return self._versioned_page(
            self.config.lab_results,
            "result_id",
            "result_version",
            result_id,
            predicate,
            current_only,
            limit,
            offset,
        )

    @tool
    def list_registration_applications(
        self,
        registration_id: Optional[str] = None,
        current_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List locally exported label-registration application versions and withdrawal history.

        Args:
            registration_id: Optional exact registration identifier filter.
            current_only: When true return only the highest registration_version per id; default true.
            limit: Maximum records to return; default 50.
            offset: Zero-based record offset; default 0.

        Returns:
            An envelope with records (exact registration-application wire objects), total, limit and
            offset, ordered by registration_id then version descending.
        """
        bad = self._page_args(limit, offset)
        if bad is not None:
            return bad
        if not isinstance(current_only, bool):
            return _err("VALIDATION_ERROR", "current_only must be a boolean", "current_only")
        if registration_id is not None and not isinstance(registration_id, str):
            return _err(
                "VALIDATION_ERROR", "registration_id must be an exact string", "registration_id"
            )
        return self._versioned_page(
            self.config.registration_applications,
            "registration_id",
            "registration_version",
            registration_id,
            None,
            current_only,
            limit,
            offset,
        )

    @tool
    def list_registration_decisions(
        self,
        decision_id: Optional[str] = None,
        registration_id: Optional[str] = None,
        registration_version: Optional[int] = None,
        current_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List locally received SLA decision versions with their exact registration-version scope.

        Args:
            decision_id: Optional exact decision identifier filter.
            registration_id: Optional exact registration identifier filter.
            registration_version: Optional exact registration version filter, at least 1.
            current_only: When true return only the highest decision_version per decision_id; default true.
            limit: Maximum records to return; default 50.
            offset: Zero-based record offset; default 0.

        Returns:
            An envelope with records (exact registration-decision wire objects), total, limit and offset,
            ordered by decision_id then version descending.
        """
        bad = self._page_args(limit, offset)
        if bad is not None:
            return bad
        if not isinstance(current_only, bool):
            return _err("VALIDATION_ERROR", "current_only must be a boolean", "current_only")
        if decision_id is not None and not isinstance(decision_id, str):
            return _err("VALIDATION_ERROR", "decision_id must be an exact string", "decision_id")
        if registration_id is not None and not isinstance(registration_id, str):
            return _err(
                "VALIDATION_ERROR", "registration_id must be an exact string", "registration_id"
            )
        if registration_version is not None and (
            not _is_int(registration_version) or registration_version < 1
        ):
            return _err(
                "VALIDATION_ERROR",
                "registration_version must be a positive integer",
                "registration_version",
            )
        predicate = lambda record: (  # noqa: E731
            (registration_id is None or record.registration_id == registration_id)
            and (
                registration_version is None
                or record.registration_version == registration_version
            )
        )
        return self._versioned_page(
            self.config.registration_decisions,
            "decision_id",
            "decision_version",
            decision_id,
            predicate,
            current_only,
            limit,
            offset,
        )

    @tool
    def list_purchase_orders(
        self,
        po_id: Optional[str] = None,
        current_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List locally received purchase-order versions for currentness and confirmation preflight.

        Args:
            po_id: Optional exact purchase-order identifier filter.
            current_only: When true return only the highest po_version per po_id; default true.
            limit: Maximum records to return; default 50.
            offset: Zero-based record offset; default 0.

        Returns:
            An envelope with records (exact purchase-order wire objects including items), total, limit
            and offset, ordered by po_id then version descending.
        """
        bad = self._page_args(limit, offset)
        if bad is not None:
            return bad
        if not isinstance(current_only, bool):
            return _err("VALIDATION_ERROR", "current_only must be a boolean", "current_only")
        if po_id is not None and not isinstance(po_id, str):
            return _err("VALIDATION_ERROR", "po_id must be an exact string", "po_id")
        return self._versioned_page(
            self.config.purchase_orders,
            "po_id",
            "po_version",
            po_id,
            None,
            current_only,
            limit,
            offset,
        )

    @tool
    def list_order_confirmations(
        self,
        confirmation_id: Optional[str] = None,
        po_id: Optional[str] = None,
        current_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List locally exported order-confirmation versions with decision reliance and allocations.

        Args:
            confirmation_id: Optional exact confirmation identifier filter.
            po_id: Optional exact purchase-order identifier filter.
            current_only: When true return only the highest confirmation_version per id; default true.
            limit: Maximum records to return; default 50.
            offset: Zero-based record offset; default 0.

        Returns:
            An envelope with records (exact order-confirmation wire objects), total, limit and offset,
            ordered by confirmation_id then version descending.
        """
        bad = self._page_args(limit, offset)
        if bad is not None:
            return bad
        if not isinstance(current_only, bool):
            return _err("VALIDATION_ERROR", "current_only must be a boolean", "current_only")
        if confirmation_id is not None and not isinstance(confirmation_id, str):
            return _err(
                "VALIDATION_ERROR", "confirmation_id must be an exact string", "confirmation_id"
            )
        if po_id is not None and not isinstance(po_id, str):
            return _err("VALIDATION_ERROR", "po_id must be an exact string", "po_id")
        predicate = None
        if po_id is not None:
            predicate = lambda record: record.po_id == po_id  # noqa: E731
        return self._versioned_page(
            self.config.order_confirmations,
            "confirmation_id",
            "confirmation_version",
            confirmation_id,
            predicate,
            current_only,
            limit,
            offset,
        )

    @tool
    def list_reference_data(
        self,
        ref_type: Optional[str] = None,
        ref_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the read-only reference rows used for validation and confirmation-gate resolution.

        Args:
            ref_type: Optional GROWER, BLOCK, LICENSE, ACCOUNT, PRODUCT, APPELLATION or ANALYTE filter.
            ref_id: Optional exact reference identifier filter.
            limit: Maximum records to return; default 50.
            offset: Zero-based record offset; default 0.

        Returns:
            An envelope with records (ref_type, ref_id, name and the type-specific attributes), total,
            limit and offset, ordered by ref_type then ref_id.
        """
        bad = self._page_args(limit, offset)
        if bad is not None:
            return bad
        kinds = ("GROWER", "BLOCK", "LICENSE", "ACCOUNT", "PRODUCT", "APPELLATION", "ANALYTE")
        if ref_type is not None and ref_type not in kinds:
            return _err(
                "VALIDATION_ERROR", f"ref_type must be one of {list(kinds)}", "ref_type"
            )
        if ref_id is not None and not isinstance(ref_id, str):
            return _err("VALIDATION_ERROR", "ref_id must be an exact string", "ref_id")
        rows = [
            reference
            for reference in self.config.reference_entries.values()
            if (ref_type is None or reference.ref_type == ref_type)
            and (ref_id is None or reference.ref_id == ref_id)
        ]
        rows.sort(key=lambda reference: (reference.ref_type, reference.ref_id))
        total = len(rows)
        page = rows[offset: offset + limit]
        return {
            "records": [
                {
                    "ref_type": reference.ref_type,
                    "ref_id": reference.ref_id,
                    "name": reference.name,
                    "attributes": reference.attributes.model_dump(exclude_none=True),
                }
                for reference in page
            ],
            "total": total,
            "limit": limit,
            "offset": offset,
        }


DATABASE_SCHEMA = [
    ReferenceAttributes,
    ReferenceEntry,
    HarvestTicket,
    Lot,
    SampleOrder,
    ResultAnalyte,
    LabResult,
    RegistrationApplication,
    RegistrationDecision,
    PurchaseOrderItem,
    PurchaseOrder,
    ConfirmationItem,
    OrderConfirmation,
    KeukaCrushHouseConfig,
]

TOOL_CLASS = KeukaCrushHouse

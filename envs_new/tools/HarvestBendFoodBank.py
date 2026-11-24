"""HarvestBendFoodBank — warehouse inventory coordinator environment.

The Harvest Bend Food Bank console: imports retail donation offers, pantry agency orders,
carrier delivery confirmations, pantry distribution reports and state remittance advices;
manages warehouse lots and holds; exports versioned transport requests, shipment manifests
and TEFAP administrative reimbursement claims.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

try:  # pragma: no cover - depends on the platform time-zone database
    from zoneinfo import ZoneInfo

    _CHICAGO_TZ = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    _CHICAGO_TZ = None

DONOR_ID = "NG-014"
PANTRY_ID = "CP-003"
WAREHOUSE_ID = "HB-WAREHOUSE-01"
TEFAP_PROGRAM = "TEFAP"

COMMODITY_CODES = ("PRODUCE", "DAIRY", "PROTEIN", "SHELF_STABLE", "BAKERY")
ZONE_CODES = ("REFRIGERATED", "FROZEN", "AMBIENT")
STORE_IDS = ("NG-MADISON-03", "NG-JANESVILLE-01")
HOLD_REASONS = ("TEMPERATURE", "QUALITY", "RECALL", "CORRECTION", "OTHER")
COST_CATEGORIES = ("STORAGE", "HANDLING", "TRANSPORT", "REPACKAGING", "PROCESSING", "DISTRIBUTION")

CommodityCode = Literal["PRODUCE", "DAIRY", "PROTEIN", "SHELF_STABLE", "BAKERY"]
TemperatureZone = Literal["REFRIGERATED", "FROZEN", "AMBIENT"]
HoldReason = Literal["TEMPERATURE", "QUALITY", "RECALL", "CORRECTION", "OTHER"]
CostCategory = Literal["STORAGE", "HANDLING", "TRANSPORT", "REPACKAGING", "PROCESSING", "DISTRIBUTION"]

_WINDOW_PATTERN = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)$")

CENT = Decimal("0.01")


# ---------------------------------------------------------------------------
# small validation helpers
# ---------------------------------------------------------------------------


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    body: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _is_text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _parse_date(value) -> Optional[date]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        return None
    try:
        return date(int(text[0:4]), int(text[5:7]), int(text[8:10]))
    except ValueError:
        return None


def _valid_window(value) -> bool:
    if not isinstance(value, str):
        return False
    match = _WINDOW_PATTERN.match(value)
    if not match:
        return False
    start = int(match.group(1)) * 60 + int(match.group(2))
    end = int(match.group(3)) * 60 + int(match.group(4))
    return start < end


def _parse_utc_timestamp(value) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    delta = (6 - first.weekday()) % 7
    return first + timedelta(days=delta + 7 * (n - 1))


def _chicago_local(moment: datetime) -> datetime:
    if _CHICAGO_TZ is not None:
        return moment.astimezone(_CHICAGO_TZ)
    dst_start = datetime(
        _nth_sunday(moment.year, 3, 2).year,
        _nth_sunday(moment.year, 3, 2).month,
        _nth_sunday(moment.year, 3, 2).day,
        8,
        0,
        tzinfo=timezone.utc,
    )
    dst_end_day = _nth_sunday(moment.year, 11, 1)
    dst_end = datetime(dst_end_day.year, dst_end_day.month, dst_end_day.day, 7, 0, tzinfo=timezone.utc)
    offset = 5 if dst_start <= moment < dst_end else 6
    return moment - timedelta(hours=offset)


def _parse_money(value) -> Optional[Decimal]:
    if not _is_number(value):
        return None
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return None
    if amount != amount.quantize(CENT):
        return None
    return amount


def _money_out(amount: Decimal) -> float:
    return float(amount.quantize(CENT))


def _version_error(version, previous_version) -> Optional[dict]:
    if not _is_int(version) or version < 1:
        return _err("INVALID_VERSION", f"version must be a positive integer, got {version!r}", "version")
    if version == 1:
        if previous_version is not None:
            return _err(
                "INVALID_PREVIOUS_VERSION",
                "previous_version must be null on version 1",
                "previous_version",
            )
    else:
        if not _is_int(previous_version) or previous_version != version - 1:
            return _err(
                "INVALID_PREVIOUS_VERSION",
                f"previous_version must be {version - 1} for version {version}, got {previous_version!r}",
                "previous_version",
            )
    return None


def _commodity_list_error(value) -> Optional[dict]:
    if not isinstance(value, list) or not value:
        return _err("INVALID_COMMODITY_CODES", "commodity_codes must be a non-empty array", "commodity_codes")
    seen: List[str] = []
    for code in value:
        if not isinstance(code, str) or code not in COMMODITY_CODES:
            return _err(
                "INVALID_COMMODITY_CODES",
                f"commodity_codes entries must be one of {list(COMMODITY_CODES)}, got {code!r}",
                "commodity_codes",
            )
        if code in seen:
            return _err(
                "INVALID_COMMODITY_CODES",
                f"commodity_codes must not repeat {code!r}",
                "commodity_codes",
            )
        seen.append(code)
    return None


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------


class DonationOffer(BaseModel):
    offer_id: str = Field(description="Donor business identifier; fixed for all versions of the offer.")
    version: int = Field(ge=1, description="Positive integer version; the highest version is current.")
    previous_version: Optional[int] = Field(
        default=None, description="Immediately prior version number, null only on version 1."
    )
    status: Literal["SENT", "WITHDRAWN"] = Field(description="SENT or WITHDRAWN.")
    donor_id: str = Field(description="Donor reference, e.g. NG-014.")
    store_id: str = Field(description="Pickup store reference, e.g. NG-MADISON-03 or NG-JANESVILLE-01.")
    pickup_date: str = Field(description="America/Chicago local pickup date in YYYY-MM-DD.")
    pickup_window: str = Field(description="America/Chicago local pickup time range HH:MM-HH:MM.")
    temperature_zone: TemperatureZone = Field(description="REFRIGERATED, FROZEN or AMBIENT.")
    estimated_pounds: int = Field(ge=1, description="Estimated donation weight in whole pounds.")
    commodity_codes: List[CommodityCode] = Field(description="Non-empty list of commodity codes.")
    contact_name: str = Field(description="Donor contact name.")
    contact_phone: str = Field(description="Donor contact telephone number.")


class AgencyOrder(BaseModel):
    order_id: str = Field(description="Pantry business identifier; fixed for all versions.")
    version: int = Field(ge=1, description="Positive integer version; the highest version is current.")
    previous_version: Optional[int] = Field(
        default=None, description="Immediately prior version number, null only on version 1."
    )
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(description="SUBMITTED or WITHDRAWN.")
    pantry_id: str = Field(description="Agency reference, e.g. CP-003.")
    requested_delivery_date: str = Field(description="America/Chicago local requested delivery date YYYY-MM-DD.")
    requested_pounds: int = Field(ge=1, description="Requested weight in whole pounds.")
    commodity_codes: List[CommodityCode] = Field(description="Non-empty list of commodity codes.")


class WarehouseLot(BaseModel):
    lot_id: str = Field(description="Local lot identifier.")
    commodity_code: CommodityCode = Field(description="PRODUCE, DAIRY, PROTEIN, SHELF_STABLE or BAKERY.")
    temperature_zone: TemperatureZone = Field(description="REFRIGERATED, FROZEN or AMBIENT.")
    source_kind: Literal["DONATED", "TEFAP", "OTHER"] = Field(description="DONATED, TEFAP or OTHER.")
    received_date: str = Field(description="America/Chicago local receipt date YYYY-MM-DD.")
    original_pounds: int = Field(ge=0, description="Original whole-pound quantity received into the lot.")
    on_hand_pounds: int = Field(ge=0, description="Whole pounds currently physically on hand.")
    allocated_pounds: int = Field(ge=0, description="Whole pounds reserved by current ALLOCATED manifests.")
    available_pounds: int = Field(ge=0, description="On hand minus allocated when RELEASED, otherwise zero.")
    quality_status: Literal["RELEASED", "HOLD", "EXCEPTION", "VOID"] = Field(
        description="RELEASED, HOLD, EXCEPTION or VOID."
    )
    hold_reason: Optional[HoldReason] = Field(default=None, description="Hold reason while held; null otherwise.")
    temperature_f: Optional[float] = Field(default=None, description="Local receiving temperature in Fahrenheit.")
    condition: Optional[str] = Field(default=None, description="Carrier condition text copied from the confirmation.")
    confirmation_id: Optional[str] = Field(default=None, description="Originating delivery confirmation ID.")
    confirmation_version: Optional[int] = Field(
        default=None, description="Originating delivery confirmation version."
    )


class TransportRequest(BaseModel):
    transport_id: str = Field(description="Food-bank transport business identifier; fixed for all versions.")
    version: int = Field(ge=1, description="Positive integer version; the highest version is current.")
    previous_version: Optional[int] = Field(
        default=None, description="Immediately prior version number, null only on version 1."
    )
    status: Literal["REQUESTED", "CANCELLED"] = Field(description="REQUESTED or CANCELLED.")
    purpose: Literal["DONATION_PICKUP", "AGENCY_DELIVERY"] = Field(
        description="DONATION_PICKUP or AGENCY_DELIVERY; fixed once dispatched."
    )
    pickup_site_id: str = Field(description="Fixed pickup site identifier.")
    pickup_date: str = Field(description="America/Chicago local pickup date; mutable as part of the schedule.")
    pickup_window: str = Field(description="America/Chicago local pickup time range; mutable by version.")
    delivery_site_id: str = Field(description="Fixed delivery site identifier.")
    temperature_zone: TemperatureZone = Field(description="REFRIGERATED, FROZEN or AMBIENT; fixed once dispatched.")
    estimated_pounds: int = Field(ge=1, description="Estimated transport weight in whole pounds.")
    source_type: Literal["DONATION_OFFER", "AGENCY_ORDER"] = Field(description="DONATION_OFFER or AGENCY_ORDER.")
    source_id: str = Field(description="offer_id or order_id cited by this request.")
    source_version: int = Field(ge=1, description="Imported source version used at dispatch.")


class ManifestItem(BaseModel):
    commodity_code: CommodityCode = Field(description="Commodity code of the allocated lot.")
    lot_id: str = Field(description="Warehouse lot identifier allocated by this item.")
    pounds: int = Field(ge=1, description="Allocated whole pounds.")
    temperature_zone: TemperatureZone = Field(description="Temperature zone of the allocated lot.")


class ShipmentManifest(BaseModel):
    manifest_id: str = Field(description="Manifest business identifier; fixed for all versions.")
    version: int = Field(ge=1, description="Positive integer version; the highest version is current.")
    previous_version: Optional[int] = Field(
        default=None, description="Immediately prior version number, null only on version 1."
    )
    status: Literal["ALLOCATED", "SUPERSEDED"] = Field(description="ALLOCATED or SUPERSEDED.")
    order_id: str = Field(description="Agency order business identifier cited by this manifest.")
    order_version: int = Field(ge=1, description="Agency order version cited by this manifest.")
    transport_id: str = Field(description="Agency-delivery transport request identifier.")
    delivery_date: str = Field(description="America/Chicago local delivery date YYYY-MM-DD.")
    items: List[ManifestItem] = Field(description="Allocated lot items.")
    total_pounds: int = Field(ge=0, description="Derived sum of item pounds.")


class DeliveryConfirmation(BaseModel):
    confirmation_id: str = Field(description="Carrier confirmation identifier; fixed for all versions.")
    version: int = Field(ge=1, description="Positive integer version; the highest version is current.")
    previous_version: Optional[int] = Field(
        default=None, description="Immediately prior version number, null only on version 1."
    )
    status: Literal["DELIVERED", "VOID"] = Field(description="DELIVERED or VOID.")
    transport_id: str = Field(description="Transport request identifier cited by the carrier.")
    transport_version: int = Field(ge=1, description="Transport request version cited by the carrier.")
    delivered_at: str = Field(description="ISO 8601 UTC delivery timestamp.")
    received_pounds: int = Field(ge=1, description="Actual received whole pounds.")
    temperature_f: float = Field(description="Recorded temperature in degrees Fahrenheit to one decimal.")
    condition: str = Field(description="Carrier condition text, e.g. ACCEPTABLE.")
    seal_id: str = Field(description="Carrier seal identifier.")
    transport_conflict: bool = Field(
        default=False,
        description="Local flag outside the wire: true when the cited transport was CANCELLED at import.",
    )


class DistributionReport(BaseModel):
    report_id: str = Field(description="Distribution report identifier; fixed for all versions.")
    version: int = Field(ge=1, description="Positive integer version; the highest version is current.")
    previous_version: Optional[int] = Field(
        default=None, description="Immediately prior version number, null only on version 1."
    )
    status: Literal["FINAL"] = Field(description="FINAL.")
    pantry_id: str = Field(description="Reporting pantry reference, e.g. CP-003.")
    period_start: str = Field(description="Inclusive America/Chicago local start date YYYY-MM-DD.")
    period_end: str = Field(description="Inclusive America/Chicago local end date YYYY-MM-DD.")
    households_served: int = Field(ge=0, description="Households served in the period.")
    pounds_distributed: int = Field(ge=0, description="Total whole pounds distributed in the period.")
    tefap_pounds: int = Field(ge=0, description="TEFAP whole pounds included in pounds_distributed.")


class ReimbursementClaim(BaseModel):
    claim_id: str = Field(description="Claim business identifier; fixed for all versions.")
    version: int = Field(ge=1, description="Positive integer version; the highest version is current.")
    previous_version: Optional[int] = Field(
        default=None, description="Immediately prior version number, null only on version 1."
    )
    status: Literal["SUBMITTED"] = Field(description="SUBMITTED.")
    program: Literal["TEFAP"] = Field(description="TEFAP.")
    period_start: str = Field(description="Inclusive America/Chicago local claim-period start date YYYY-MM-DD.")
    period_end: str = Field(description="Inclusive America/Chicago local claim-period end date YYYY-MM-DD.")
    eligible_pounds: int = Field(ge=0, description="Sum of tefap_pounds from qualifying current FINAL reports.")
    claim_amount_usd: float = Field(ge=0.0, description="Exact sum of qualifying ACTIVE allowable costs in USD.")


class RemittanceAdvice(BaseModel):
    advice_id: str = Field(description="State advice identifier; fixed for all versions.")
    version: int = Field(ge=1, description="Positive integer version; the highest version is current.")
    previous_version: Optional[int] = Field(
        default=None, description="Immediately prior version number, null only on version 1."
    )
    status: Literal["PAID", "VOID"] = Field(description="PAID or VOID.")
    claim_id: str = Field(description="Claim identifier paid by the advice.")
    claim_version: int = Field(ge=1, description="Claim version paid by the advice.")
    paid_amount_usd: float = Field(ge=0.0, description="Paid amount in USD.")
    paid_date: str = Field(description="America/Chicago local paid date YYYY-MM-DD.")


class AllowableCost(BaseModel):
    cost_id: str = Field(description="Local cost identifier.")
    service_date: str = Field(description="America/Chicago local cost service date YYYY-MM-DD.")
    category: CostCategory = Field(
        description="STORAGE, HANDLING, TRANSPORT, REPACKAGING, PROCESSING or DISTRIBUTION."
    )
    amount_usd: float = Field(gt=0.0, description="Actual incurred cost in USD, positive, at most two decimals.")
    evidence_ref: str = Field(description="Local invoice or receipt reference supporting the cost.")
    status: Literal["ACTIVE", "VOID"] = Field(description="ACTIVE or VOID.")
    claim_id: Optional[str] = Field(default=None, description="Claim that used this cost, or null.")
    claim_version: Optional[int] = Field(default=None, description="Claim version that used this cost, or null.")


def _opening_offers() -> Dict[str, DonationOffer]:
    offer = DonationOffer(
        offer_id="DON-2026-0041",
        version=1,
        previous_version=None,
        status="SENT",
        donor_id=DONOR_ID,
        store_id="NG-MADISON-03",
        pickup_date="2026-03-04",
        pickup_window="08:00-10:00",
        temperature_zone="REFRIGERATED",
        estimated_pounds=640,
        commodity_codes=["PRODUCE", "DAIRY"],
        contact_name="Dana Whitfield",
        contact_phone="608-555-0142",
    )
    return {"DON-2026-0041#1": offer}


def _opening_lots() -> Dict[str, WarehouseLot]:
    rows = [
        ("LOT-2026-0264", "PRODUCE", "REFRIGERATED", "DONATED", "2026-02-27", 1200, 38.0),
        ("LOT-2026-0271", "SHELF_STABLE", "AMBIENT", "TEFAP", "2026-02-20", 800, None),
        ("LOT-2026-0282", "PROTEIN", "FROZEN", "TEFAP", "2026-02-24", 500, -5.0),
        ("LOT-2026-0288", "DAIRY", "REFRIGERATED", "DONATED", "2026-02-26", 450, 37.5),
    ]
    lots: Dict[str, WarehouseLot] = {}
    for lot_id, commodity, zone, kind, received, pounds, temperature in rows:
        lots[lot_id] = WarehouseLot(
            lot_id=lot_id,
            commodity_code=commodity,
            temperature_zone=zone,
            source_kind=kind,
            received_date=received,
            original_pounds=pounds,
            on_hand_pounds=pounds,
            allocated_pounds=0,
            available_pounds=pounds,
            quality_status="RELEASED",
            hold_reason=None,
            temperature_f=temperature,
            condition=None,
            confirmation_id=None,
            confirmation_version=None,
        )
    return lots


class HarvestBendFoodBankState(BaseModel):
    current_time: str = Field(
        default="2026-03-02T14:00:00+00:00",
        description="Current instant in ISO 8601 UTC; tools stamp and read records against it.",
    )
    donation_offers: Dict[str, DonationOffer] = Field(
        default_factory=_opening_offers, description="Imported donor offer versions keyed by '<offer_id>#<version>'."
    )
    agency_orders: Dict[str, AgencyOrder] = Field(
        default_factory=dict, description="Imported pantry order versions keyed by '<order_id>#<version>'."
    )
    transport_requests: Dict[str, TransportRequest] = Field(
        default_factory=dict,
        description="Produced transport request versions keyed by '<transport_id>#<version>'.",
    )
    shipment_manifests: Dict[str, ShipmentManifest] = Field(
        default_factory=dict, description="Produced manifest versions keyed by '<manifest_id>#<version>'."
    )
    delivery_confirmations: Dict[str, DeliveryConfirmation] = Field(
        default_factory=dict,
        description="Imported carrier custody versions keyed by '<confirmation_id>#<version>'.",
    )
    distribution_reports: Dict[str, DistributionReport] = Field(
        default_factory=dict, description="Imported pantry report versions keyed by '<report_id>#<version>'."
    )
    reimbursement_claims: Dict[str, ReimbursementClaim] = Field(
        default_factory=dict, description="Produced claim versions keyed by '<claim_id>#<version>'."
    )
    remittance_advices: Dict[str, RemittanceAdvice] = Field(
        default_factory=dict, description="Imported state advice versions keyed by '<advice_id>#<version>'."
    )
    warehouse_lots: Dict[str, WarehouseLot] = Field(
        default_factory=_opening_lots, description="Local warehouse lots keyed by lot_id."
    )
    allowable_costs: Dict[str, AllowableCost] = Field(
        default_factory=dict, description="Local allowable cost records keyed by cost_id."
    )
    tefap_agreement_active: bool = Field(
        default=True, description="Whether a current TEFAP agreement with TEFAP-WI is on file."
    )
    transport_seq: int = Field(default=0, ge=0, description="Last issued transport request number.")
    manifest_seq: int = Field(default=0, ge=0, description="Last issued shipment manifest number.")
    claim_seq: int = Field(default=0, ge=0, description="Last issued reimbursement claim number.")
    cost_seq: int = Field(default=0, ge=0, description="Last issued allowable cost number.")
    lot_seq: int = Field(default=300, ge=0, description="Last issued warehouse lot number.")


AUTHORING_POLICY = {
    "seed": [
        "/donation_offers",
        "/agency_orders",
        "/delivery_confirmations",
        "/distribution_reports",
        "/remittance_advices",
        "/transport_requests",
        "/shipment_manifests",
        "/reimbursement_claims",
        "/warehouse_lots",
        "/allowable_costs",
        "/tefap_agreement_active",
    ],
    "advance": [
        "/donation_offers",
        "/agency_orders",
        "/delivery_confirmations",
        "/distribution_reports",
        "/remittance_advices",
    ],
    "protected": [
        "/donation_offers/*/offer_id",
        "/agency_orders/*/order_id",
        "/delivery_confirmations/*/confirmation_id",
        "/distribution_reports/*/report_id",
        "/remittance_advices/*/advice_id",
        "/transport_requests/*/transport_id",
        "/shipment_manifests/*/manifest_id",
        "/reimbursement_claims/*/claim_id",
        "/warehouse_lots/*/lot_id",
        "/allowable_costs/*/cost_id",
    ],
    "collections": {},
}

_VERSIONED_COLLECTIONS = {
    "donation_offers": "offer_id",
    "agency_orders": "order_id",
    "transport_requests": "transport_id",
    "shipment_manifests": "manifest_id",
    "delivery_confirmations": "confirmation_id",
    "distribution_reports": "report_id",
    "reimbursement_claims": "claim_id",
    "remittance_advices": "advice_id",
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance writes; raises ValueError on an invalid world."""
    for collection, id_field in _VERSIONED_COLLECTIONS.items():
        for key, row in (after.get(collection) or {}).items():
            business_id = row.get(id_field)
            version = row.get("version")
            previous = row.get("previous_version")
            if key != f"{business_id}#{version}":
                raise ValueError(
                    f"{collection}[{key}]: key must be '<{id_field}>#<version>'; "
                    f"{id_field}={business_id!r}, version={version!r}"
                )
            if version == 1:
                if previous is not None:
                    raise ValueError(
                        f"{collection}[{key}]: previous_version must be null on version 1, got {previous!r}"
                    )
            elif previous != version - 1:
                raise ValueError(
                    f"{collection}[{key}]: previous_version must be {version - 1} for version {version}, "
                    f"got {previous!r}"
                )

    current_manifests: Dict[str, dict] = {}
    for row in (after.get("shipment_manifests") or {}).values():
        manifest_id = row.get("manifest_id")
        existing = current_manifests.get(manifest_id)
        if existing is None or row.get("version", 0) > existing.get("version", 0):
            current_manifests[manifest_id] = row

    reserved: Dict[str, int] = {}
    for row in current_manifests.values():
        items = row.get("items") or []
        total = 0
        for item in items:
            pounds = item.get("pounds")
            if not isinstance(pounds, int) or pounds <= 0:
                raise ValueError(
                    f"shipment_manifests[{row.get('manifest_id')}]: item pounds must be positive integers, "
                    f"got {pounds!r}"
                )
            total += pounds
        if total != row.get("total_pounds"):
            raise ValueError(
                f"shipment_manifests[{row.get('manifest_id')}]: total_pounds must equal the item sum {total}, "
                f"got {row.get('total_pounds')!r}"
            )
        if row.get("status") == "ALLOCATED":
            for item in items:
                lot_id = item.get("lot_id")
                reserved[lot_id] = reserved.get(lot_id, 0) + item["pounds"]

    confirmation_keys = set((after.get("delivery_confirmations") or {}).keys())
    lots = after.get("warehouse_lots") or {}
    for key, lot in lots.items():
        on_hand = lot.get("on_hand_pounds") or 0
        allocated = lot.get("allocated_pounds") or 0
        quality = lot.get("quality_status")
        if on_hand < 0 or allocated < 0 or allocated > on_hand:
            raise ValueError(
                f"warehouse_lots[{key}]: allocated_pounds {allocated} must be between 0 and "
                f"on_hand_pounds {on_hand}"
            )
        expected_available = on_hand - allocated if quality == "RELEASED" else 0
        if (lot.get("available_pounds") or 0) != expected_available:
            raise ValueError(
                f"warehouse_lots[{key}]: available_pounds must be {expected_available} when quality_status "
                f"is {quality}, got {lot.get('available_pounds')!r}"
            )
        if quality == "VOID" and on_hand != 0:
            raise ValueError(
                f"warehouse_lots[{key}]: a VOID lot must have on_hand_pounds 0, got {on_hand}"
            )
        expected_reserved = reserved.get(lot.get("lot_id"), 0)
        if allocated != expected_reserved:
            raise ValueError(
                f"warehouse_lots[{key}]: allocated_pounds must equal the {expected_reserved} lb reserved by "
                f"current ALLOCATED manifests, got {allocated}"
            )
        confirmation_id = lot.get("confirmation_id")
        if confirmation_id is not None:
            confirmation_key = f"{confirmation_id}#{lot.get('confirmation_version')}"
            if confirmation_key not in confirmation_keys:
                raise ValueError(
                    f"warehouse_lots[{key}]: originating delivery confirmation {confirmation_key} is not present"
                )

    claim_keys = set((after.get("reimbursement_claims") or {}).keys())
    for key, cost in (after.get("allowable_costs") or {}).items():
        claim_id = cost.get("claim_id")
        if claim_id is not None:
            claim_key = f"{claim_id}#{cost.get('claim_version')}"
            if claim_key not in claim_keys:
                raise ValueError(f"allowable_costs[{key}]: assigned claim {claim_key} is not present")


def advance(state: dict, new_time: str) -> dict:
    """Advance the world clock; no time-driven local transitions are modelled here."""
    updated = dict(state or {})
    updated["current_time"] = new_time
    return updated


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


def _confirmation_wire(record: DeliveryConfirmation) -> dict:
    data = record.model_dump()
    data.pop("transport_conflict", None)
    return data


class HarvestBendFoodBank:
    """Warehouse inventory coordinator console for the Harvest Bend Food Bank."""

    def __init__(self, config: dict):
        self.config = HarvestBendFoodBankState(**(config or {}))

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        parsed = _parse_utc_timestamp(self.config.current_time)
        if parsed is None:
            return datetime(2026, 3, 2, 14, 0, 0, tzinfo=timezone.utc)
        return parsed

    def _local_today(self) -> date:
        return _chicago_local(self._now()).date()

    @staticmethod
    def _current_records(collection: Dict[str, BaseModel], id_field: str) -> Dict[str, BaseModel]:
        best: Dict[str, BaseModel] = {}
        for row in collection.values():
            business_id = getattr(row, id_field)
            if business_id not in best or row.version > best[business_id].version:
                best[business_id] = row
        return best

    def _current_record(self, collection: Dict[str, BaseModel], id_field: str, business_id):
        if not _is_text(business_id):
            return None
        return self._current_records(collection, id_field).get(business_id)

    def _all_versions(self, collection: Dict[str, BaseModel], id_field: str, business_id: str) -> List[BaseModel]:
        return [row for row in collection.values() if getattr(row, id_field) == business_id]

    def _next_id(self, attribute: str, maker, taken) -> str:
        sequence = int(getattr(self.config, attribute))
        while True:
            sequence += 1
            candidate = maker(sequence)
            if candidate not in taken:
                setattr(self.config, attribute, sequence)
                return candidate

    def _transport_has_current_delivery(self, transport_id: str) -> Optional[str]:
        for record in self._current_records(self.config.delivery_confirmations, "confirmation_id").values():
            if record.transport_id == transport_id and record.status == "DELIVERED":
                return record.confirmation_id
        return None

    def _claim_evidence(self, claim_id: str, period_start: str, period_end: str) -> dict:
        reports = [
            row
            for row in self._current_records(self.config.distribution_reports, "report_id").values()
            if row.period_start >= period_start and row.period_end <= period_end
        ]
        by_pantry: Dict[str, List[DistributionReport]] = {}
        for row in reports:
            by_pantry.setdefault(row.pantry_id, []).append(row)
        for pantry_id, rows in by_pantry.items():
            ordered = sorted(rows, key=lambda r: (r.period_start, r.period_end, r.report_id))
            for earlier, later in zip(ordered, ordered[1:]):
                if later.period_start <= earlier.period_end:
                    return {
                        "error": _err(
                            "OVERLAPPING_REPORTS",
                            f"current FINAL reports {earlier.report_id} and {later.report_id} for pantry "
                            f"{pantry_id} overlap; the pantry must send a corrected report version",
                            "period_end",
                        )
                    }
        eligible = sum(row.tefap_pounds for row in reports)
        costs = []
        for cost in self.config.allowable_costs.values():
            if cost.status != "ACTIVE":
                continue
            if not (period_start <= cost.service_date <= period_end):
                continue
            if cost.claim_id is not None and cost.claim_id != claim_id:
                continue
            costs.append(cost)
        amount = Decimal("0")
        for cost in costs:
            amount += Decimal(str(cost.amount_usd))
        return {
            "error": None,
            "eligible_pounds": eligible,
            "amount": amount,
            "reports": reports,
            "costs": costs,
        }

    def _claim_is_stale(self, claim: ReimbursementClaim) -> bool:
        evidence = self._claim_evidence(claim.claim_id, claim.period_start, claim.period_end)
        if evidence["error"] is not None:
            return True
        if evidence["eligible_pounds"] != claim.eligible_pounds:
            return True
        return evidence["amount"] != Decimal(str(claim.claim_amount_usd))

    def _payment_view(self, claim: ReimbursementClaim):
        best: Optional[RemittanceAdvice] = None
        for advice in self.config.remittance_advices.values():
            if advice.claim_id != claim.claim_id or advice.claim_version != claim.version:
                continue
            if best is None or advice.version > best.version:
                best = advice
        if best is None:
            return "UNPAID", None, None
        return best.status, best.paid_amount_usd, best.paid_date

    def _parse_items(self, raw_items, zone: str):
        if not isinstance(raw_items, list) or not raw_items:
            return None, None, _err("INVALID_ITEMS", "items must be a non-empty array", "items")
        parsed: List[ManifestItem] = []
        needed: Dict[str, int] = {}
        for index, raw in enumerate(raw_items):
            if not isinstance(raw, dict):
                return None, None, _err("INVALID_ITEMS", f"items[{index}] must be an object", "items")
            commodity = raw.get("commodity_code")
            lot_id = raw.get("lot_id")
            pounds = raw.get("pounds")
            item_zone = raw.get("temperature_zone")
            if not isinstance(commodity, str) or commodity not in COMMODITY_CODES:
                return None, None, _err(
                    "INVALID_COMMODITY",
                    f"items[{index}].commodity_code must be one of {list(COMMODITY_CODES)}, got {commodity!r}",
                    "items",
                )
            if not _is_text(lot_id):
                return None, None, _err(
                    "INVALID_LOT", f"items[{index}].lot_id must be a lot identifier, got {lot_id!r}", "items"
                )
            if not _is_int(pounds) or pounds <= 0:
                return None, None, _err(
                    "INVALID_POUNDS",
                    f"items[{index}].pounds must be a positive whole number of pounds, got {pounds!r}",
                    "items",
                )
            if not isinstance(item_zone, str) or item_zone not in ZONE_CODES:
                return None, None, _err(
                    "INVALID_ZONE",
                    f"items[{index}].temperature_zone must be one of {list(ZONE_CODES)}, got {item_zone!r}",
                    "items",
                )
            if item_zone != zone:
                return None, None, _err(
                    "ZONE_MISMATCH",
                    f"items[{index}].temperature_zone {item_zone} must equal the transport temperature_zone "
                    f"{zone}; split mixed-zone deliveries into one transport and manifest per zone",
                    "items",
                )
            lot = self.config.warehouse_lots.get(lot_id)
            if lot is None:
                return None, None, _err(
                    "UNKNOWN_LOT", f"items[{index}].lot_id {lot_id} is not a warehouse lot", "items"
                )
            if lot.commodity_code != commodity:
                return None, None, _err(
                    "LOT_COMMODITY_MISMATCH",
                    f"lot {lot_id} holds {lot.commodity_code}, not {commodity}",
                    "items",
                )
            if lot.temperature_zone != item_zone:
                return None, None, _err(
                    "LOT_ZONE_MISMATCH",
                    f"lot {lot_id} is {lot.temperature_zone}, not {item_zone}",
                    "items",
                )
            if lot.quality_status != "RELEASED":
                return None, None, _err(
                    "LOT_NOT_RELEASED",
                    f"lot {lot_id} is {lot.quality_status}; only RELEASED lots can be allocated",
                    "items",
                )
            parsed.append(
                ManifestItem(
                    commodity_code=commodity, lot_id=lot_id, pounds=pounds, temperature_zone=item_zone
                )
            )
            needed[lot_id] = needed.get(lot_id, 0) + pounds
        return parsed, needed, None

    def _check_availability(self, needed: Dict[str, int], released: Dict[str, int]) -> Optional[dict]:
        for lot_id, wanted in needed.items():
            lot = self.config.warehouse_lots[lot_id]
            free = lot.on_hand_pounds - (lot.allocated_pounds - released.get(lot_id, 0))
            if wanted > free:
                return _err(
                    "INSUFFICIENT_STOCK",
                    f"lot {lot_id} has {free} lb available but {wanted} lb requested",
                    "items",
                )
        return None

    def _apply_reservation(self, released: Dict[str, int], reserved: Dict[str, int]) -> None:
        for lot_id in sorted(set(released) | set(reserved)):
            lot = self.config.warehouse_lots[lot_id]
            lot.allocated_pounds += reserved.get(lot_id, 0) - released.get(lot_id, 0)
            lot.available_pounds = (
                lot.on_hand_pounds - lot.allocated_pounds if lot.quality_status == "RELEASED" else 0
            )

    # -- inbound wires ------------------------------------------------------

    @tool
    def import_donation_offer(
        self,
        offer_id: str,
        version: int,
        previous_version: Optional[int],
        status: str,
        donor_id: str,
        store_id: str,
        pickup_date: str,
        pickup_window: str,
        temperature_zone: str,
        estimated_pounds: int,
        commodity_codes: List[str],
        contact_name: str,
        contact_phone: str,
    ) -> dict:
        """Import a Northfield Grocers donation offer version exactly as sent and keep it immutable.

        A re-import of the same offer_id and version is refused without writing; a higher version
        becomes current while older versions stay readable as history.

        Args:
            offer_id: Donation offer business identifier, fixed across versions.
            version: Positive integer version; the highest version is current.
            previous_version: Immediately prior version number, null only when version is 1.
            status: SENT or WITHDRAWN.
            donor_id: Donor reference; the shared donor is NG-014.
            store_id: Pickup store, NG-MADISON-03 or NG-JANESVILLE-01.
            pickup_date: America/Chicago local pickup date in YYYY-MM-DD.
            pickup_window: America/Chicago local pickup range HH:MM-HH:MM.
            temperature_zone: REFRIGERATED, FROZEN or AMBIENT.
            estimated_pounds: Estimated donation weight in whole pounds; must be positive.
            commodity_codes: Non-empty array of PRODUCE, DAIRY, PROTEIN, SHELF_STABLE, BAKERY.
            contact_name: Donor contact name.
            contact_phone: Donor contact telephone number.

        Returns:
            The stored donation offer wire object, or an error envelope (DUPLICATE_IMPORT when that
            offer_id and version was already received).
        """
        if not _is_text(offer_id):
            return _err("INVALID_OFFER_ID", f"offer_id must be a non-empty string, got {offer_id!r}", "offer_id")
        error = _version_error(version, previous_version)
        if error is not None:
            return error
        if not isinstance(status, str) or status not in ("SENT", "WITHDRAWN"):
            return _err("INVALID_STATUS", f"status must be SENT or WITHDRAWN, got {status!r}", "status")
        if donor_id != DONOR_ID:
            return _err(
                "INVALID_DONOR", f"donor_id must be {DONOR_ID} for this exchange, got {donor_id!r}", "donor_id"
            )
        if not isinstance(store_id, str) or store_id not in STORE_IDS:
            return _err(
                "INVALID_STORE", f"store_id must be one of {list(STORE_IDS)}, got {store_id!r}", "store_id"
            )
        if _parse_date(pickup_date) is None:
            return _err(
                "INVALID_DATE", f"pickup_date must be an America/Chicago date YYYY-MM-DD, got {pickup_date!r}",
                "pickup_date",
            )
        if not _valid_window(pickup_window):
            return _err(
                "INVALID_WINDOW",
                f"pickup_window must be a local time range HH:MM-HH:MM with the end after the start, "
                f"got {pickup_window!r}",
                "pickup_window",
            )
        if not isinstance(temperature_zone, str) or temperature_zone not in ZONE_CODES:
            return _err(
                "INVALID_ZONE",
                f"temperature_zone must be one of {list(ZONE_CODES)}, got {temperature_zone!r}",
                "temperature_zone",
            )
        if not _is_int(estimated_pounds) or estimated_pounds <= 0:
            return _err(
                "INVALID_POUNDS",
                f"estimated_pounds must be a positive whole number of pounds, got {estimated_pounds!r}",
                "estimated_pounds",
            )
        error = _commodity_list_error(commodity_codes)
        if error is not None:
            return error
        if not _is_text(contact_name):
            return _err("INVALID_CONTACT_NAME", "contact_name must be a non-empty string", "contact_name")
        if not _is_text(contact_phone):
            return _err("INVALID_CONTACT_PHONE", "contact_phone must be a non-empty string", "contact_phone")

        key = f"{offer_id}#{version}"
        if key in self.config.donation_offers:
            return _err(
                "DUPLICATE_IMPORT",
                f"{offer_id} version {version} has already been imported.",
                "version",
            )

        try:
            record = DonationOffer(
                offer_id=offer_id,
                version=version,
                previous_version=previous_version,
                status=status,
                donor_id=donor_id,
                store_id=store_id,
                pickup_date=pickup_date,
                pickup_window=pickup_window,
                temperature_zone=temperature_zone,
                estimated_pounds=estimated_pounds,
                commodity_codes=commodity_codes,
                contact_name=contact_name,
                contact_phone=contact_phone,
            )
        except ValidationError as exc:
            return _err("INVALID_DONATION_OFFER", str(exc), "record")

        self.config.donation_offers[key] = record
        return record.model_dump()

    @tool
    def import_agency_order(
        self,
        order_id: str,
        version: int,
        previous_version: Optional[int],
        status: str,
        pantry_id: str,
        requested_delivery_date: str,
        requested_pounds: int,
        commodity_codes: List[str],
    ) -> dict:
        """Import a Cornerstone Pantry agency order version exactly as sent and keep it immutable.

        The highest version is current; a withdrawn current order cannot be newly allocated.

        Args:
            order_id: Agency order business identifier, fixed across versions.
            version: Positive integer version; the highest version is current.
            previous_version: Immediately prior version number, null only when version is 1.
            status: SUBMITTED or WITHDRAWN.
            pantry_id: Agency reference; the shared pantry is CP-003.
            requested_delivery_date: America/Chicago local requested delivery date YYYY-MM-DD.
            requested_pounds: Requested weight in whole pounds; must be positive.
            commodity_codes: Non-empty array of PRODUCE, DAIRY, PROTEIN, SHELF_STABLE, BAKERY.

        Returns:
            The stored agency order wire object, or an error envelope (DUPLICATE_IMPORT when that
            order_id and version was already received).
        """
        if not _is_text(order_id):
            return _err("INVALID_ORDER_ID", f"order_id must be a non-empty string, got {order_id!r}", "order_id")
        error = _version_error(version, previous_version)
        if error is not None:
            return error
        if not isinstance(status, str) or status not in ("SUBMITTED", "WITHDRAWN"):
            return _err("INVALID_STATUS", f"status must be SUBMITTED or WITHDRAWN, got {status!r}", "status")
        if pantry_id != PANTRY_ID:
            return _err(
                "INVALID_PANTRY", f"pantry_id must be {PANTRY_ID} for this exchange, got {pantry_id!r}", "pantry_id"
            )
        if _parse_date(requested_delivery_date) is None:
            return _err(
                "INVALID_DATE",
                f"requested_delivery_date must be an America/Chicago date YYYY-MM-DD, "
                f"got {requested_delivery_date!r}",
                "requested_delivery_date",
            )
        if not _is_int(requested_pounds) or requested_pounds <= 0:
            return _err(
                "INVALID_POUNDS",
                f"requested_pounds must be a positive whole number of pounds, got {requested_pounds!r}",
                "requested_pounds",
            )
        error = _commodity_list_error(commodity_codes)
        if error is not None:
            return error

        key = f"{order_id}#{version}"
        if key in self.config.agency_orders:
            return _err(
                "DUPLICATE_IMPORT", f"{order_id} version {version} has already been imported.", "version"
            )
        for other in self.config.agency_orders.values():
            if other.order_id == order_id and other.pantry_id != pantry_id:
                return _err(
                    "IDENTITY_IMMUTABLE",
                    f"order {order_id} is fixed to pantry {other.pantry_id}; a different pantry requires a "
                    f"new order_id",
                    "pantry_id",
                )

        try:
            record = AgencyOrder(
                order_id=order_id,
                version=version,
                previous_version=previous_version,
                status=status,
                pantry_id=pantry_id,
                requested_delivery_date=requested_delivery_date,
                requested_pounds=requested_pounds,
                commodity_codes=commodity_codes,
            )
        except ValidationError as exc:
            return _err("INVALID_AGENCY_ORDER", str(exc), "record")

        self.config.agency_orders[key] = record
        return record.model_dump()

    @tool
    def import_delivery_confirmation(
        self,
        confirmation_id: str,
        version: int,
        previous_version: Optional[int],
        status: str,
        transport_id: str,
        transport_version: int,
        delivered_at: str,
        received_pounds: int,
        temperature_f: float,
        condition: str,
        seal_id: str,
    ) -> dict:
        """Import Cold Route Carrier's custody record for an inbound donation delivery.

        The cited transport request version must have been produced locally and must be a donation
        pickup into HB-WAREHOUSE-01. The confirmation is evidence only; warehouse stock changes when
        record_lot_intake runs. A confirmation citing a cancelled transport is stored and flagged.

        Args:
            confirmation_id: Carrier confirmation identifier, fixed across versions.
            version: Positive integer version; the highest version is current.
            previous_version: Immediately prior version number, null only when version is 1.
            status: DELIVERED or VOID.
            transport_id: Transport request identifier produced by export_transport_request.
            transport_version: Existing transport request version cited by the carrier.
            delivered_at: ISO 8601 UTC delivery timestamp, not later than current_time.
            received_pounds: Actual received whole pounds; must be positive.
            temperature_f: Recorded temperature in degrees Fahrenheit to one decimal.
            condition: Carrier condition text, e.g. ACCEPTABLE.
            seal_id: Carrier seal identifier.

        Returns:
            The stored delivery confirmation wire object without local flags, or an error envelope
            (DUPLICATE_IMPORT when that confirmation_id and version was already received).
        """
        if not _is_text(confirmation_id):
            return _err(
                "INVALID_CONFIRMATION_ID",
                f"confirmation_id must be a non-empty string, got {confirmation_id!r}",
                "confirmation_id",
            )
        error = _version_error(version, previous_version)
        if error is not None:
            return error
        if not isinstance(status, str) or status not in ("DELIVERED", "VOID"):
            return _err("INVALID_STATUS", f"status must be DELIVERED or VOID, got {status!r}", "status")
        if not _is_text(transport_id):
            return _err(
                "INVALID_TRANSPORT_ID",
                f"transport_id must be a non-empty string, got {transport_id!r}",
                "transport_id",
            )
        if not _is_int(transport_version) or transport_version < 1:
            return _err(
                "INVALID_TRANSPORT_VERSION",
                f"transport_version must be a positive integer, got {transport_version!r}",
                "transport_version",
            )
        key = f"{confirmation_id}#{version}"
        if key in self.config.delivery_confirmations:
            return _err(
                "DUPLICATE_IMPORT",
                f"{confirmation_id} version {version} has already been imported.",
                "version",
            )
        cited = self.config.transport_requests.get(f"{transport_id}#{transport_version}")
        if cited is None:
            return _err(
                "UNKNOWN_TRANSPORT",
                f"transport request {transport_id} version {transport_version} has not been produced by this "
                f"food bank",
                "transport_id",
            )
        if cited.purpose != "DONATION_PICKUP" or cited.delivery_site_id != WAREHOUSE_ID:
            return _err(
                "NOT_INBOUND_DONATION",
                f"transport {transport_id} is an {cited.purpose} to {cited.delivery_site_id}; only donation "
                f"pickups into {WAREHOUSE_ID} are confirmed here",
                "transport_id",
            )
        for other in self.config.delivery_confirmations.values():
            if other.confirmation_id == confirmation_id and (
                other.transport_id != transport_id or other.transport_version != transport_version
            ):
                return _err(
                    "IDENTITY_IMMUTABLE",
                    f"confirmation {confirmation_id} is fixed to transport {other.transport_id} version "
                    f"{other.transport_version}; void it and reissue under a new confirmation_id",
                    "transport_id",
                )
        delivered = _parse_utc_timestamp(delivered_at)
        if delivered is None:
            return _err(
                "INVALID_TIMESTAMP",
                f"delivered_at must be an ISO 8601 UTC timestamp such as 2026-03-04T16:12:00Z, "
                f"got {delivered_at!r}",
                "delivered_at",
            )
        if delivered > self._now():
            return _err(
                "DELIVERED_IN_FUTURE",
                f"delivered_at {delivered_at} is later than current_time {self.config.current_time}",
                "delivered_at",
            )
        pickup_day = _parse_date(cited.pickup_date)
        delivered_local_date = _chicago_local(delivered).date()
        if pickup_day is not None and delivered_local_date < pickup_day:
            return _err(
                "DELIVERED_BEFORE_PICKUP",
                f"delivered_at falls on {delivered_local_date.isoformat()}, before transport {transport_id} "
                f"pickup_date {cited.pickup_date}",
                "delivered_at",
            )
        if not _is_int(received_pounds) or received_pounds <= 0:
            return _err(
                "INVALID_POUNDS",
                f"received_pounds must be a positive whole number of pounds, got {received_pounds!r}",
                "received_pounds",
            )
        if not _is_number(temperature_f):
            return _err(
                "INVALID_TEMPERATURE",
                f"temperature_f must be a finite number of degrees Fahrenheit, got {temperature_f!r}",
                "temperature_f",
            )
        temperature = round(float(temperature_f), 1)
        if temperature < -80.0 or temperature > 150.0:
            return _err(
                "INVALID_TEMPERATURE",
                f"temperature_f {temperature_f!r} is outside the plausible range -80.0 to 150.0",
                "temperature_f",
            )
        if not _is_text(condition):
            return _err("INVALID_CONDITION", "condition must be a non-empty string", "condition")
        if not _is_text(seal_id):
            return _err("INVALID_SEAL", "seal_id must be a non-empty string", "seal_id")

        current_cited = self._current_record(self.config.transport_requests, "transport_id", transport_id)
        conflict = cited.status == "CANCELLED" or (
            current_cited is not None and current_cited.status == "CANCELLED"
        )

        try:
            record = DeliveryConfirmation(
                confirmation_id=confirmation_id,
                version=version,
                previous_version=previous_version,
                status=status,
                transport_id=transport_id,
                transport_version=transport_version,
                delivered_at=delivered_at,
                received_pounds=received_pounds,
                temperature_f=temperature,
                condition=condition,
                seal_id=seal_id,
                transport_conflict=conflict,
            )
        except ValidationError as exc:
            return _err("INVALID_DELIVERY_CONFIRMATION", str(exc), "record")

        self.config.delivery_confirmations[key] = record
        return _confirmation_wire(record)

    @tool
    def import_distribution_report(
        self,
        report_id: str,
        version: int,
        previous_version: Optional[int],
        status: str,
        pantry_id: str,
        period_start: str,
        period_end: str,
        households_served: int,
        pounds_distributed: int,
        tefap_pounds: int,
    ) -> dict:
        """Import a Cornerstone Pantry FINAL distribution report version exactly as sent.

        The report is immutable and the highest version is current; a later FINAL version replaces
        the prior one for reporting and can make an existing claim stale.

        Args:
            report_id: Distribution report identifier, fixed across versions.
            version: Positive integer version; the highest version is current.
            previous_version: Immediately prior version number, null only when version is 1.
            status: FINAL.
            pantry_id: Reporting pantry; the shared pantry is CP-003.
            period_start: Inclusive America/Chicago local start date YYYY-MM-DD.
            period_end: Inclusive America/Chicago local end date YYYY-MM-DD; not before period_start and
                not after the current America/Chicago date.
            households_served: Households served; non-negative integer.
            pounds_distributed: Total whole pounds distributed; non-negative integer.
            tefap_pounds: TEFAP whole pounds included in pounds_distributed; not greater than it.

        Returns:
            The stored distribution report wire object, or an error envelope (DUPLICATE_IMPORT when
            that report_id and version was already received).
        """
        if not _is_text(report_id):
            return _err("INVALID_REPORT_ID", f"report_id must be a non-empty string, got {report_id!r}", "report_id")
        error = _version_error(version, previous_version)
        if error is not None:
            return error
        if status != "FINAL":
            return _err("INVALID_STATUS", f"status must be FINAL, got {status!r}", "status")
        if pantry_id != PANTRY_ID:
            return _err(
                "INVALID_PANTRY", f"pantry_id must be {PANTRY_ID} for this exchange, got {pantry_id!r}", "pantry_id"
            )
        start = _parse_date(period_start)
        if start is None:
            return _err(
                "INVALID_DATE",
                f"period_start must be an America/Chicago date YYYY-MM-DD, got {period_start!r}",
                "period_start",
            )
        end = _parse_date(period_end)
        if end is None:
            return _err(
                "INVALID_DATE",
                f"period_end must be an America/Chicago date YYYY-MM-DD, got {period_end!r}",
                "period_end",
            )
        if end < start:
            return _err(
                "INVALID_PERIOD",
                f"period_end {period_end} must not be before period_start {period_start}",
                "period_end",
            )
        today = self._local_today()
        if end > today:
            return _err(
                "REPORT_PERIOD_IN_FUTURE",
                f"period_end {period_end} is later than the current America/Chicago date {today.isoformat()}; "
                f"a FINAL report can only cover a closed period",
                "period_end",
            )
        for field_name, value in (
            ("households_served", households_served),
            ("pounds_distributed", pounds_distributed),
            ("tefap_pounds", tefap_pounds),
        ):
            if not _is_int(value) or value < 0:
                return _err(
                    "INVALID_QUANTITY",
                    f"{field_name} must be a non-negative whole number, got {value!r}",
                    field_name,
                )
        if tefap_pounds > pounds_distributed:
            return _err(
                "INVALID_TEFAP_POUNDS",
                f"tefap_pounds {tefap_pounds} must not exceed pounds_distributed {pounds_distributed}",
                "tefap_pounds",
            )

        key = f"{report_id}#{version}"
        if key in self.config.distribution_reports:
            return _err(
                "DUPLICATE_IMPORT", f"{report_id} version {version} has already been imported.", "version"
            )
        for other in self.config.distribution_reports.values():
            if other.report_id == report_id and other.pantry_id != pantry_id:
                return _err(
                    "IDENTITY_IMMUTABLE",
                    f"report {report_id} is fixed to pantry {other.pantry_id}; a different pantry requires a "
                    f"new report_id",
                    "pantry_id",
                )

        try:
            record = DistributionReport(
                report_id=report_id,
                version=version,
                previous_version=previous_version,
                status="FINAL",
                pantry_id=pantry_id,
                period_start=period_start,
                period_end=period_end,
                households_served=households_served,
                pounds_distributed=pounds_distributed,
                tefap_pounds=tefap_pounds,
            )
        except ValidationError as exc:
            return _err("INVALID_DISTRIBUTION_REPORT", str(exc), "record")

        self.config.distribution_reports[key] = record
        return record.model_dump()

    @tool
    def import_remittance_advice(
        self,
        advice_id: str,
        version: int,
        previous_version: Optional[int],
        status: str,
        claim_id: str,
        claim_version: int,
        paid_amount_usd: float,
        paid_date: str,
    ) -> dict:
        """Import the state food-program office's payment record for a specific exported claim version.

        claim_id and claim_version must name a claim version this food bank exported, and are fixed
        across advice versions. The advice never mutates the claim wire.

        Args:
            advice_id: State advice identifier, fixed across versions.
            version: Positive integer version; the highest version is current.
            previous_version: Immediately prior version number, null only when version is 1.
            status: PAID or VOID.
            claim_id: Claim identifier produced by export_reimbursement_claim.
            claim_version: Exported claim version being paid, fixed across advice versions.
            paid_amount_usd: Paid amount in USD; non-negative with at most two decimals.
            paid_date: America/Chicago local paid date YYYY-MM-DD; not after the current America/Chicago
                local date.

        Returns:
            The stored remittance advice wire object, or an error envelope (DUPLICATE_IMPORT when that
            advice_id and version was already received).
        """
        if not _is_text(advice_id):
            return _err("INVALID_ADVICE_ID", f"advice_id must be a non-empty string, got {advice_id!r}", "advice_id")
        error = _version_error(version, previous_version)
        if error is not None:
            return error
        if not isinstance(status, str) or status not in ("PAID", "VOID"):
            return _err("INVALID_STATUS", f"status must be PAID or VOID, got {status!r}", "status")
        if not _is_text(claim_id):
            return _err("INVALID_CLAIM_ID", f"claim_id must be a non-empty string, got {claim_id!r}", "claim_id")
        if not _is_int(claim_version) or claim_version < 1:
            return _err(
                "INVALID_CLAIM_VERSION",
                f"claim_version must be a positive integer, got {claim_version!r}",
                "claim_version",
            )
        amount = _parse_money(paid_amount_usd)
        if amount is None or amount < 0:
            return _err(
                "INVALID_AMOUNT",
                f"paid_amount_usd must be a non-negative USD amount with at most two decimals, "
                f"got {paid_amount_usd!r}",
                "paid_amount_usd",
            )
        paid_on = _parse_date(paid_date)
        if paid_on is None:
            return _err(
                "INVALID_DATE",
                f"paid_date must be an America/Chicago date YYYY-MM-DD, got {paid_date!r}",
                "paid_date",
            )
        today = self._local_today()
        if paid_on > today:
            return _err(
                "PAID_IN_FUTURE",
                f"paid_date {paid_date} is later than the current America/Chicago date {today.isoformat()}; "
                f"a payment cannot be recorded before it is made",
                "paid_date",
            )
        key = f"{advice_id}#{version}"
        if key in self.config.remittance_advices:
            return _err(
                "DUPLICATE_IMPORT", f"{advice_id} version {version} has already been imported.", "version"
            )
        if f"{claim_id}#{claim_version}" not in self.config.reimbursement_claims:
            return _err(
                "UNKNOWN_CLAIM",
                f"claim {claim_id} version {claim_version} has not been exported by this food bank",
                "claim_id",
            )
        for other in self.config.remittance_advices.values():
            if other.advice_id == advice_id and (
                other.claim_id != claim_id or other.claim_version != claim_version
            ):
                return _err(
                    "IDENTITY_IMMUTABLE",
                    f"advice {advice_id} is fixed to claim {other.claim_id} version {other.claim_version}; "
                    f"the state must void it and reissue under a new advice_id",
                    "claim_id",
                )

        try:
            record = RemittanceAdvice(
                advice_id=advice_id,
                version=version,
                previous_version=previous_version,
                status=status,
                claim_id=claim_id,
                claim_version=claim_version,
                paid_amount_usd=_money_out(amount),
                paid_date=paid_date,
            )
        except ValidationError as exc:
            return _err("INVALID_REMITTANCE_ADVICE", str(exc), "record")

        self.config.remittance_advices[key] = record
        return record.model_dump()

    # -- outbound wires -----------------------------------------------------

    @tool
    def export_transport_request(
        self,
        source_type: str,
        source_id: str,
        transport_id: Optional[str] = None,
        pickup_date: Optional[str] = None,
        pickup_window: Optional[str] = None,
        estimated_pounds: Optional[int] = None,
        temperature_zone: Optional[str] = None,
        status: str = "REQUESTED",
    ) -> dict:
        """Create, revise or cancel the food bank's versioned transport request to Cold Route Carrier.

        A new request is derived from the current SENT donation offer or SUBMITTED agency order it
        cites. On an existing request purpose, sites, temperature zone and source reference are fixed;
        pickup date, pickup window and estimated pounds may change by version, and cancellation keeps
        all other values. Once a current DELIVERED confirmation exists the request is frozen.

        Args:
            source_type: DONATION_OFFER or AGENCY_ORDER; must match an existing request's source.
            source_id: Current offer_id or order_id; must match an existing request's source.
            transport_id: Existing transport identifier for a revision or cancellation; omit to create.
            pickup_date: America/Chicago local pickup date YYYY-MM-DD; derived on create from a donation
                offer and defaulting to requested_delivery_date for an agency order.
            pickup_window: America/Chicago local range HH:MM-HH:MM; derived for a donation offer,
                required for an agency order, mutable on revision.
            estimated_pounds: Positive whole-pound estimate; derived from a donation offer, defaulting to
                requested_pounds for an agency order, mutable on revision.
            temperature_zone: REFRIGERATED, FROZEN or AMBIENT; derived for a donation offer, required for
                an agency order, and fixed on an existing request.
            status: REQUESTED or CANCELLED; defaults to REQUESTED.

        Returns:
            The full transport request wire object for the new current version, or an error envelope
            naming the field that blocks the request.
        """
        if not isinstance(source_type, str) or source_type not in ("DONATION_OFFER", "AGENCY_ORDER"):
            return _err(
                "INVALID_SOURCE_TYPE",
                f"source_type must be DONATION_OFFER or AGENCY_ORDER, got {source_type!r}",
                "source_type",
            )
        if not _is_text(source_id):
            return _err("INVALID_SOURCE_ID", f"source_id must be a non-empty string, got {source_id!r}", "source_id")
        if not isinstance(status, str) or status not in ("REQUESTED", "CANCELLED"):
            return _err("INVALID_STATUS", f"status must be REQUESTED or CANCELLED, got {status!r}", "status")

        if transport_id is None:
            return self._create_transport_request(
                source_type,
                source_id,
                pickup_date,
                pickup_window,
                estimated_pounds,
                temperature_zone,
                status,
            )
        return self._revise_transport_request(
            transport_id,
            source_type,
            source_id,
            pickup_date,
            pickup_window,
            estimated_pounds,
            temperature_zone,
            status,
        )

    def _create_transport_request(
        self,
        source_type: str,
        source_id: str,
        pickup_date: Optional[str],
        pickup_window: Optional[str],
        estimated_pounds: Optional[int],
        temperature_zone: Optional[str],
        status: str,
    ) -> dict:
        if status != "REQUESTED":
            return _err(
                "INVALID_STATUS",
                "a new transport request must start in status REQUESTED",
                "status",
            )
        if source_type == "DONATION_OFFER":
            offer = self._current_record(self.config.donation_offers, "offer_id", source_id)
            if offer is None:
                return _err(
                    "UNKNOWN_SOURCE",
                    f"donation offer {source_id} has not been imported",
                    "source_id",
                )
            if offer.status != "SENT":
                return _err(
                    "SOURCE_WITHDRAWN",
                    f"donation offer {source_id} version {offer.version} is {offer.status} and cannot be "
                    f"dispatched",
                    "source_id",
                )
            for existing in self._current_records(self.config.transport_requests, "transport_id").values():
                if (
                    existing.source_type == "DONATION_OFFER"
                    and existing.source_id == source_id
                    and existing.status == "REQUESTED"
                ):
                    return _err(
                        "ACTIVE_TRANSPORT_EXISTS",
                        f"transport request {existing.transport_id} already cites donation offer {source_id}",
                        "source_id",
                    )
            if pickup_date is not None and pickup_date != offer.pickup_date:
                return _err(
                    "SOURCE_MISMATCH",
                    f"pickup_date must equal the current offer pickup_date {offer.pickup_date}",
                    "pickup_date",
                )
            if pickup_window is not None and pickup_window != offer.pickup_window:
                return _err(
                    "SOURCE_MISMATCH",
                    f"pickup_window must equal the current offer pickup_window {offer.pickup_window}",
                    "pickup_window",
                )
            if estimated_pounds is not None and (
                not _is_int(estimated_pounds) or estimated_pounds != offer.estimated_pounds
            ):
                return _err(
                    "SOURCE_MISMATCH",
                    f"estimated_pounds must equal the current offer estimated_pounds {offer.estimated_pounds}",
                    "estimated_pounds",
                )
            if temperature_zone is not None and temperature_zone != offer.temperature_zone:
                return _err(
                    "SOURCE_MISMATCH",
                    f"temperature_zone must equal the current offer temperature_zone "
                    f"{offer.temperature_zone}",
                    "temperature_zone",
                )
            values = {
                "purpose": "DONATION_PICKUP",
                "pickup_site_id": offer.store_id,
                "pickup_date": offer.pickup_date,
                "pickup_window": offer.pickup_window,
                "delivery_site_id": WAREHOUSE_ID,
                "temperature_zone": offer.temperature_zone,
                "estimated_pounds": offer.estimated_pounds,
                "source_type": "DONATION_OFFER",
                "source_id": offer.offer_id,
                "source_version": offer.version,
            }
        else:
            order = self._current_record(self.config.agency_orders, "order_id", source_id)
            if order is None:
                return _err("UNKNOWN_SOURCE", f"agency order {source_id} has not been imported", "source_id")
            if order.status != "SUBMITTED":
                return _err(
                    "SOURCE_WITHDRAWN",
                    f"agency order {source_id} version {order.version} is {order.status} and cannot be newly "
                    f"allocated",
                    "source_id",
                )
            if not isinstance(temperature_zone, str) or temperature_zone not in ZONE_CODES:
                return _err(
                    "MISSING_ZONE",
                    f"temperature_zone is required for an agency delivery and must be one of "
                    f"{list(ZONE_CODES)}, got {temperature_zone!r}",
                    "temperature_zone",
                )
            if not _valid_window(pickup_window):
                return _err(
                    "MISSING_WINDOW",
                    f"pickup_window is required for an agency delivery as HH:MM-HH:MM, got {pickup_window!r}",
                    "pickup_window",
                )
            if pickup_date is not None and pickup_date != order.requested_delivery_date:
                return _err(
                    "SOURCE_MISMATCH",
                    f"pickup_date must equal the order requested_delivery_date "
                    f"{order.requested_delivery_date}",
                    "pickup_date",
                )
            pounds = order.requested_pounds if estimated_pounds is None else estimated_pounds
            if not _is_int(pounds) or pounds <= 0:
                return _err(
                    "INVALID_POUNDS",
                    f"estimated_pounds must be a positive whole number of pounds, got {estimated_pounds!r}",
                    "estimated_pounds",
                )
            for existing in self._current_records(self.config.transport_requests, "transport_id").values():
                if (
                    existing.source_type == "AGENCY_ORDER"
                    and existing.source_id == source_id
                    and existing.source_version == order.version
                    and existing.temperature_zone == temperature_zone
                    and existing.status == "REQUESTED"
                ):
                    return _err(
                        "ACTIVE_TRANSPORT_EXISTS",
                        f"transport request {existing.transport_id} already covers order {source_id} version "
                        f"{order.version} in zone {temperature_zone}",
                        "source_id",
                    )
            values = {
                "purpose": "AGENCY_DELIVERY",
                "pickup_site_id": WAREHOUSE_ID,
                "pickup_date": order.requested_delivery_date,
                "pickup_window": pickup_window,
                "delivery_site_id": order.pantry_id,
                "temperature_zone": temperature_zone,
                "estimated_pounds": pounds,
                "source_type": "AGENCY_ORDER",
                "source_id": order.order_id,
                "source_version": order.version,
            }

        taken = {row.transport_id for row in self.config.transport_requests.values()}
        taken |= {row.transport_id for row in self.config.shipment_manifests.values()}
        taken |= {row.transport_id for row in self.config.delivery_confirmations.values()}
        new_id = self._next_id("transport_seq", lambda n: f"TRN-2026-{n:04d}", taken)
        try:
            record = TransportRequest(
                transport_id=new_id,
                version=1,
                previous_version=None,
                status="REQUESTED",
                **values,
            )
        except ValidationError as exc:
            return _err("INVALID_TRANSPORT_REQUEST", str(exc), "record")
        self.config.transport_requests[f"{new_id}#1"] = record
        return record.model_dump()

    def _revise_transport_request(
        self,
        transport_id: str,
        source_type: str,
        source_id: str,
        pickup_date: Optional[str],
        pickup_window: Optional[str],
        estimated_pounds: Optional[int],
        temperature_zone: Optional[str],
        status: str,
    ) -> dict:
        current = self._current_record(self.config.transport_requests, "transport_id", transport_id)
        if current is None:
            return _err(
                "UNKNOWN_TRANSPORT",
                f"transport request {transport_id} has not been produced by this food bank",
                "transport_id",
            )
        if current.source_type != source_type or current.source_id != source_id:
            return _err(
                "SOURCE_IMMUTABLE",
                f"transport {transport_id} is fixed to source {current.source_type} {current.source_id}; a "
                f"different source requires a new transport_id",
                "source_id",
            )
        if current.status == "CANCELLED":
            return _err(
                "TRANSPORT_CANCELLED",
                f"transport request {transport_id} version {current.version} is CANCELLED and terminal; "
                f"reissue under a new transport_id",
                "transport_id",
            )
        delivered = self._transport_has_current_delivery(transport_id)
        if delivered is not None:
            return _err(
                "TRANSPORT_DELIVERED",
                f"delivery confirmation {delivered} already records the completion of transport "
                f"{transport_id}; the request can no longer be revised or cancelled",
                "transport_id",
            )
        if temperature_zone is not None and temperature_zone != current.temperature_zone:
            return _err(
                "TEMPERATURE_ZONE_IMMUTABLE",
                f"transport {transport_id} is fixed to {current.temperature_zone}; a different temperature "
                f"zone requires cancelling and issuing a new transport_id",
                "temperature_zone",
            )

        if status == "CANCELLED":
            for field_name, supplied in (
                ("pickup_date", pickup_date),
                ("pickup_window", pickup_window),
                ("estimated_pounds", estimated_pounds),
            ):
                if supplied is not None and supplied != getattr(current, field_name):
                    return _err(
                        "CANCELLATION_IMMUTABLE_VALUES",
                        f"a cancellation keeps the current {field_name} {getattr(current, field_name)!r}; "
                        f"got {supplied!r}",
                        field_name,
                    )
            values = current.model_dump()
            values.pop("transport_id")
            values.pop("version")
            values["previous_version"] = current.version
            values["status"] = "CANCELLED"
            try:
                record = TransportRequest(
                    transport_id=transport_id, version=current.version + 1, **values
                )
            except ValidationError as exc:
                return _err("INVALID_TRANSPORT_REQUEST", str(exc), "record")
            self.config.transport_requests[f"{transport_id}#{record.version}"] = record
            return record.model_dump()

        if source_type == "DONATION_OFFER":
            source = self._current_record(self.config.donation_offers, "offer_id", source_id)
            if source is None:
                return _err("UNKNOWN_SOURCE", f"donation offer {source_id} is no longer on file", "source_id")
            if source.status != "SENT":
                return _err(
                    "SOURCE_WITHDRAWN",
                    f"donation offer {source_id} version {source.version} is {source.status}; cancel transport "
                    f"{transport_id} instead of revising it",
                    "source_id",
                )
            if source.store_id != current.pickup_site_id or source.temperature_zone != current.temperature_zone:
                return _err(
                    "SOURCE_ATTRIBUTE_CHANGED",
                    f"current donation offer {source_id} version {source.version} now picks up at "
                    f"{source.store_id} in {source.temperature_zone}; cancel transport {transport_id} and "
                    f"issue a new transport_id",
                    "source_id",
                )
        else:
            source = self._current_record(self.config.agency_orders, "order_id", source_id)
            if source is None:
                return _err("UNKNOWN_SOURCE", f"agency order {source_id} is no longer on file", "source_id")
            if source.status != "SUBMITTED":
                return _err(
                    "SOURCE_WITHDRAWN",
                    f"agency order {source_id} version {source.version} is {source.status}; cancel transport "
                    f"{transport_id} instead of revising it",
                    "source_id",
                )
            if source.pantry_id != current.delivery_site_id:
                return _err(
                    "SOURCE_ATTRIBUTE_CHANGED",
                    f"current agency order {source_id} delivers to {source.pantry_id}; cancel transport "
                    f"{transport_id} and issue a new transport_id",
                    "source_id",
                )

        new_date = current.pickup_date if pickup_date is None else pickup_date
        if _parse_date(new_date) is None:
            return _err(
                "INVALID_DATE",
                f"pickup_date must be an America/Chicago date YYYY-MM-DD, got {new_date!r}",
                "pickup_date",
            )
        new_window = current.pickup_window if pickup_window is None else pickup_window
        if not _valid_window(new_window):
            return _err(
                "INVALID_WINDOW",
                f"pickup_window must be a local time range HH:MM-HH:MM with the end after the start, "
                f"got {new_window!r}",
                "pickup_window",
            )
        new_pounds = current.estimated_pounds if estimated_pounds is None else estimated_pounds
        if not _is_int(new_pounds) or new_pounds <= 0:
            return _err(
                "INVALID_POUNDS",
                f"estimated_pounds must be a positive whole number of pounds, got {estimated_pounds!r}",
                "estimated_pounds",
            )

        values = current.model_dump()
        values.pop("transport_id")
        values.pop("version")
        values["previous_version"] = current.version
        values["status"] = "REQUESTED"
        values["pickup_date"] = new_date
        values["pickup_window"] = new_window
        values["estimated_pounds"] = new_pounds
        try:
            record = TransportRequest(transport_id=transport_id, version=current.version + 1, **values)
        except ValidationError as exc:
            return _err("INVALID_TRANSPORT_REQUEST", str(exc), "record")
        self.config.transport_requests[f"{transport_id}#{record.version}"] = record
        return record.model_dump()

    @tool
    def export_shipment_manifest(
        self,
        manifest_id: Optional[str] = None,
        order_id: Optional[str] = None,
        order_version: Optional[int] = None,
        transport_id: Optional[str] = None,
        delivery_date: Optional[str] = None,
        items: Optional[List[dict]] = None,
        status: str = "ALLOCATED",
    ) -> dict:
        """Create, revise or supersede a shipment manifest allocating released warehouse lots.

        A new manifest needs a current SUBMITTED agency order version and its current REQUESTED
        AGENCY_DELIVERY transport, with every item in the transport's temperature zone; mixed-zone
        orders are split into one transport and manifest per zone. The manifest reserves exactly the
        item pounds and is an allocation, not proof of delivery.

        Args:
            manifest_id: Existing manifest identifier for a revision or supersede; omit to create.
            order_id: Current agency order identifier; required on create, fixed on revision.
            order_version: Current agency order version; required on create, fixed on revision.
            transport_id: Current agency-delivery transport identifier; required on create, fixed on
                revision.
            delivery_date: America/Chicago local delivery date YYYY-MM-DD; must equal the current
                transport pickup_date.
            items: Array of objects with commodity_code, lot_id, pounds (positive integer) and
                temperature_zone; all items must match the transport zone.
            status: ALLOCATED or SUPERSEDED; defaults to ALLOCATED. SUPERSEDED releases an existing
                ALLOCATED manifest and is terminal.

        Returns:
            The full manifest wire object for the new current version, or an error envelope naming the
            field or lot that blocks the allocation.
        """
        if not isinstance(status, str) or status not in ("ALLOCATED", "SUPERSEDED"):
            return _err("INVALID_STATUS", f"status must be ALLOCATED or SUPERSEDED, got {status!r}", "status")
        if manifest_id is None:
            return self._create_manifest(order_id, order_version, transport_id, delivery_date, items, status)
        return self._revise_manifest(manifest_id, order_id, order_version, transport_id, delivery_date, items, status)

    def _create_manifest(
        self,
        order_id: Optional[str],
        order_version: Optional[int],
        transport_id: Optional[str],
        delivery_date: Optional[str],
        items: Optional[List[dict]],
        status: str,
    ) -> dict:
        if status != "ALLOCATED":
            return _err(
                "INVALID_STATUS", "a new manifest must start in status ALLOCATED", "status"
            )
        if order_id is None or order_version is None or transport_id is None:
            return _err(
                "MISSING_ARGUMENT",
                "order_id, order_version and transport_id are required to create a manifest",
            )
        if delivery_date is None or items is None:
            return _err("MISSING_ARGUMENT", "delivery_date and items are required to create a manifest")
        order = self._current_record(self.config.agency_orders, "order_id", order_id)
        if order is None:
            return _err("UNKNOWN_ORDER", f"agency order {order_id} has not been imported", "order_id")
        if not _is_int(order_version) or order.version != order_version:
            return _err(
                "ORDER_VERSION_MISMATCH",
                f"current agency order {order_id} version is {order.version}, not {order_version!r}",
                "order_version",
            )
        if order.status != "SUBMITTED":
            return _err(
                "ORDER_WITHDRAWN",
                f"agency order {order_id} version {order.version} is {order.status} and cannot be newly "
                f"allocated",
                "order_id",
            )
        transport = self._current_record(self.config.transport_requests, "transport_id", transport_id)
        if transport is None:
            return _err(
                "UNKNOWN_TRANSPORT",
                f"transport request {transport_id} has not been produced by this food bank",
                "transport_id",
            )
        if transport.status != "REQUESTED":
            return _err(
                "TRANSPORT_NOT_ACTIVE",
                f"transport request {transport_id} version {transport.version} is {transport.status}",
                "transport_id",
            )
        if transport.purpose != "AGENCY_DELIVERY":
            return _err(
                "TRANSPORT_NOT_AGENCY",
                f"transport request {transport_id} is a {transport.purpose}",
                "transport_id",
            )
        if (
            transport.source_type != "AGENCY_ORDER"
            or transport.source_id != order_id
            or transport.source_version != order_version
        ):
            return _err(
                "TRANSPORT_SOURCE_MISMATCH",
                f"transport {transport_id} cites {transport.source_type} {transport.source_id} version "
                f"{transport.source_version}, not agency order {order_id} version {order_version}",
                "transport_id",
            )
        if transport.pickup_site_id != WAREHOUSE_ID or transport.delivery_site_id != order.pantry_id:
            return _err(
                "TRANSPORT_SITE_MISMATCH",
                f"transport {transport_id} runs {transport.pickup_site_id} to {transport.delivery_site_id}, "
                f"not {WAREHOUSE_ID} to {order.pantry_id}",
                "transport_id",
            )
        if _parse_date(delivery_date) is None:
            return _err(
                "INVALID_DATE",
                f"delivery_date must be an America/Chicago date YYYY-MM-DD, got {delivery_date!r}",
                "delivery_date",
            )
        if delivery_date != transport.pickup_date:
            return _err(
                "DELIVERY_DATE_MISMATCH",
                f"delivery_date must equal the current transport pickup_date {transport.pickup_date}",
                "delivery_date",
            )
        for existing in self._current_records(self.config.shipment_manifests, "manifest_id").values():
            if existing.transport_id == transport_id and existing.status == "ALLOCATED":
                return _err(
                    "MANIFEST_EXISTS",
                    f"manifest {existing.manifest_id} already allocates transport {transport_id}; revise it "
                    f"or supersede it first",
                    "transport_id",
                )
        parsed, needed, error = self._parse_items(items, transport.temperature_zone)
        if error is not None:
            return error
        error = self._check_availability(needed, {})
        if error is not None:
            return error

        taken = {row.manifest_id for row in self.config.shipment_manifests.values()}
        new_id = self._next_id("manifest_seq", lambda n: f"MAN-2026-{n:04d}", taken)
        try:
            record = ShipmentManifest(
                manifest_id=new_id,
                version=1,
                previous_version=None,
                status="ALLOCATED",
                order_id=order_id,
                order_version=order_version,
                transport_id=transport_id,
                delivery_date=delivery_date,
                items=parsed,
                total_pounds=sum(needed.values()),
            )
        except ValidationError as exc:
            return _err("INVALID_SHIPMENT_MANIFEST", str(exc), "record")

        self._apply_reservation({}, needed)
        self.config.shipment_manifests[f"{new_id}#1"] = record
        return record.model_dump()

    def _revise_manifest(
        self,
        manifest_id: str,
        order_id: Optional[str],
        order_version: Optional[int],
        transport_id: Optional[str],
        delivery_date: Optional[str],
        items: Optional[List[dict]],
        status: str,
    ) -> dict:
        current = self._current_record(self.config.shipment_manifests, "manifest_id", manifest_id)
        if current is None:
            return _err(
                "UNKNOWN_MANIFEST",
                f"manifest {manifest_id} has not been produced by this food bank",
                "manifest_id",
            )
        if current.status != "ALLOCATED":
            return _err(
                "MANIFEST_TERMINAL",
                f"manifest {manifest_id} version {current.version} is {current.status} and cannot be revised; "
                f"issue a new manifest_id",
                "manifest_id",
            )
        for field_name, supplied in (
            ("order_id", order_id),
            ("order_version", order_version),
            ("transport_id", transport_id),
        ):
            if supplied is not None and supplied != getattr(current, field_name):
                return _err(
                    "IDENTITY_IMMUTABLE",
                    f"manifest {manifest_id} is fixed to {field_name} {getattr(current, field_name)!r}; "
                    f"got {supplied!r}. Supersede it and issue a new manifest_id",
                    field_name,
                )
        old_reserved: Dict[str, int] = {}
        for item in current.items:
            old_reserved[item.lot_id] = old_reserved.get(item.lot_id, 0) + item.pounds

        if status == "SUPERSEDED":
            for field_name, supplied in (("delivery_date", delivery_date), ("items", items)):
                if supplied is not None:
                    return _err(
                        "SUPERSEDE_IMMUTABLE_VALUES",
                        f"superseding manifest {manifest_id} keeps its current {field_name}",
                        field_name,
                    )
            values = current.model_dump()
            values.pop("manifest_id")
            values.pop("version")
            values["previous_version"] = current.version
            values["status"] = "SUPERSEDED"
            try:
                record = ShipmentManifest(
                    manifest_id=manifest_id, version=current.version + 1, **values
                )
            except ValidationError as exc:
                return _err("INVALID_SHIPMENT_MANIFEST", str(exc), "record")
            self._apply_reservation(old_reserved, {})
            self.config.shipment_manifests[f"{manifest_id}#{record.version}"] = record
            return record.model_dump()

        order = self._current_record(self.config.agency_orders, "order_id", current.order_id)
        if order is None or order.version != current.order_version:
            return _err(
                "ORDER_VERSION_SUPERSEDED",
                f"agency order {current.order_id} current version is "
                f"{order.version if order is not None else 'missing'}, not the manifest's "
                f"{current.order_version}; supersede manifest {manifest_id} and issue a new manifest_id",
                "order_version",
            )
        if order.status != "SUBMITTED":
            return _err(
                "ORDER_WITHDRAWN",
                f"agency order {current.order_id} version {order.version} is {order.status}; supersede "
                f"manifest {manifest_id}",
                "order_id",
            )
        transport = self._current_record(self.config.transport_requests, "transport_id", current.transport_id)
        if transport is None or transport.status != "REQUESTED":
            return _err(
                "TRANSPORT_NOT_ACTIVE",
                f"transport request {current.transport_id} is not current REQUESTED; revise or reissue it "
                f"before revising manifest {manifest_id}",
                "transport_id",
            )
        new_delivery_date = current.delivery_date if delivery_date is None else delivery_date
        if _parse_date(new_delivery_date) is None:
            return _err(
                "INVALID_DATE",
                f"delivery_date must be an America/Chicago date YYYY-MM-DD, got {new_delivery_date!r}",
                "delivery_date",
            )
        if new_delivery_date != transport.pickup_date:
            return _err(
                "DELIVERY_DATE_MISMATCH",
                f"delivery_date must equal the current transport pickup_date {transport.pickup_date}; revise "
                f"the transport request schedule first",
                "delivery_date",
            )
        raw_items = (
            [item.model_dump() for item in current.items] if items is None else items
        )
        parsed, needed, error = self._parse_items(raw_items, transport.temperature_zone)
        if error is not None:
            return error
        error = self._check_availability(needed, old_reserved)
        if error is not None:
            return error

        values = current.model_dump()
        values.pop("manifest_id")
        values.pop("version")
        values["previous_version"] = current.version
        values["status"] = "ALLOCATED"
        values["delivery_date"] = new_delivery_date
        values["items"] = [item.model_dump() for item in parsed]
        values["total_pounds"] = sum(needed.values())
        try:
            record = ShipmentManifest(manifest_id=manifest_id, version=current.version + 1, **values)
        except ValidationError as exc:
            return _err("INVALID_SHIPMENT_MANIFEST", str(exc), "record")
        self._apply_reservation(old_reserved, needed)
        self.config.shipment_manifests[f"{manifest_id}#{record.version}"] = record
        return record.model_dump()

    @tool
    def export_reimbursement_claim(
        self,
        period_start: str,
        period_end: str,
        claim_id: Optional[str] = None,
    ) -> dict:
        """Create or correct a TEFAP administrative reimbursement claim from current evidence.

        The period must be one closed calendar quarter in America/Chicago. eligible_pounds is the sum
        of tefap_pounds from current FINAL distribution reports fully inside the period, and
        claim_amount_usd is the exact sum of ACTIVE allowable costs in the period; no per-pound rate is
        applied. Overlapping current reports for one pantry block the export.

        Args:
            period_start: Inclusive America/Chicago local period start YYYY-MM-DD; a quarter start.
            period_end: Inclusive America/Chicago local period end YYYY-MM-DD; the matching quarter end
                and before the current local date.
            claim_id: Existing claim identifier to correct; omit to create a new claim.

        Returns:
            The full claim wire object for the new current version, or an error envelope when the
            quarter is open, the evidence overlaps, or no qualifying report or cost exists.
        """
        if not self.config.tefap_agreement_active:
            return _err(
                "NO_TEFAP_AGREEMENT",
                f"no current TEFAP agreement with {TEFAP_PROGRAM}-WI is on file; a claim cannot be exported",
                "program",
            )
        start = _parse_date(period_start)
        if start is None:
            return _err(
                "INVALID_DATE",
                f"period_start must be an America/Chicago date YYYY-MM-DD, got {period_start!r}",
                "period_start",
            )
        end = _parse_date(period_end)
        if end is None:
            return _err(
                "INVALID_DATE",
                f"period_end must be an America/Chicago date YYYY-MM-DD, got {period_end!r}",
                "period_end",
            )
        quarter_starts = {(1, 1): (3, 31), (4, 1): (6, 30), (7, 1): (9, 30), (10, 1): (12, 31)}
        closing = quarter_starts.get((start.month, start.day))
        if closing is None or (end.month, end.day) != closing or end.year != start.year:
            return _err(
                "INVALID_PERIOD",
                f"{period_start} to {period_end} is not a calendar quarter; periods run January-March, "
                f"April-June, July-September or October-December",
                "period_start",
            )
        today = self._local_today()
        if end >= today:
            return _err(
                "PERIOD_OPEN",
                f"claim period_end {period_end} must be before the current America/Chicago date "
                f"{today.isoformat()}",
                "period_end",
            )

        current = None
        is_new = claim_id is None
        if not is_new:
            current = self._current_record(self.config.reimbursement_claims, "claim_id", claim_id)
            if current is None:
                return _err(
                    "UNKNOWN_CLAIM",
                    f"claim {claim_id} has not been exported by this food bank",
                    "claim_id",
                )

        for other in self._current_records(self.config.reimbursement_claims, "claim_id").values():
            if not is_new and other.claim_id == claim_id:
                continue
            if other.period_start == period_start and other.period_end == period_end:
                return _err(
                    "DUPLICATE_CLAIM_PERIOD",
                    f"claim {other.claim_id} already covers {period_start} to {period_end}",
                    "period_start",
                )

        evidence = self._claim_evidence(claim_id if claim_id is not None else "", period_start, period_end)
        if evidence["error"] is not None:
            return evidence["error"]
        if not evidence["reports"]:
            return _err(
                "NO_QUALIFYING_REPORT",
                f"no current FINAL distribution report lies entirely inside {period_start} to {period_end}",
                "period_end",
            )
        if not evidence["costs"]:
            return _err(
                "NO_ALLOWABLE_COST",
                f"no ACTIVE allowable cost has a service date inside {period_start} to {period_end}",
                "period_start",
            )

        if is_new:
            year = start.year
            quarter = (start.month + 2) // 3
            taken = {row.claim_id for row in self.config.reimbursement_claims.values()}
            taken |= {row.claim_id for row in self.config.remittance_advices.values()}
            claim_id = self._next_id(
                "claim_seq", lambda n, y=year, q=quarter: f"CLM-{y}-Q{q}-{n:03d}", taken
            )

        version = current.version + 1 if current is not None else 1
        previous = current.version if current is not None else None
        for cost in self.config.allowable_costs.values():
            if cost.claim_id == claim_id:
                cost.claim_id = None
                cost.claim_version = None
        try:
            record = ReimbursementClaim(
                claim_id=claim_id,
                version=version,
                previous_version=previous,
                status="SUBMITTED",
                program=TEFAP_PROGRAM,
                period_start=period_start,
                period_end=period_end,
                eligible_pounds=evidence["eligible_pounds"],
                claim_amount_usd=_money_out(evidence["amount"]),
            )
        except ValidationError as exc:
            return _err("INVALID_REIMBURSEMENT_CLAIM", str(exc), "record")

        for cost in evidence["costs"]:
            cost.claim_id = claim_id
            cost.claim_version = version
        self.config.reimbursement_claims[f"{claim_id}#{version}"] = record
        return record.model_dump()

    # -- local inventory ----------------------------------------------------

    @tool
    def record_lot_intake(
        self,
        confirmation_id: str,
        confirmation_version: int,
        source_kind: str,
        lines: List[dict],
    ) -> dict:
        """Create warehouse lots from the current DELIVERED version of an imported confirmation.

        The received total is split into local commodity lines that sum exactly to received_pounds,
        each line in the cited donation transport's temperature zone. A line is RELEASED only when the
        carrier condition is ACCEPTABLE and the zone temperature gate passes; temperature failure takes
        precedence and places the lot on a TEMPERATURE hold.

        Args:
            confirmation_id: Imported delivery confirmation identifier.
            confirmation_version: The confirmation's current version, which must be DELIVERED.
            source_kind: DONATED or OTHER for this receipt.
            lines: Non-empty array of objects with commodity_code, temperature_zone, pounds (positive
                integer) and optional temperature_f in Fahrenheit to one decimal.

        Returns:
            An object with a lots array holding each created lot, or an error envelope when the
            confirmation is not current, intake already exists, or the lines do not sum to the receipt.
        """
        if not _is_text(confirmation_id):
            return _err(
                "INVALID_CONFIRMATION_ID",
                f"confirmation_id must be a non-empty string, got {confirmation_id!r}",
                "confirmation_id",
            )
        if not _is_int(confirmation_version) or confirmation_version < 1:
            return _err(
                "INVALID_VERSION",
                f"confirmation_version must be a positive integer, got {confirmation_version!r}",
                "confirmation_version",
            )
        if not isinstance(source_kind, str) or source_kind not in ("DONATED", "OTHER"):
            return _err(
                "INVALID_SOURCE_KIND", f"source_kind must be DONATED or OTHER, got {source_kind!r}",
                "source_kind",
            )
        record = self.config.delivery_confirmations.get(f"{confirmation_id}#{confirmation_version}")
        if record is None:
            return _err(
                "UNKNOWN_CONFIRMATION",
                f"delivery confirmation {confirmation_id} version {confirmation_version} has not been imported",
                "confirmation_id",
            )
        current = self._current_record(self.config.delivery_confirmations, "confirmation_id", confirmation_id)
        if current is None or current.version != confirmation_version:
            return _err(
                "NOT_CURRENT_VERSION",
                f"delivery confirmation {confirmation_id} current version is "
                f"{current.version if current is not None else 'missing'}, not {confirmation_version}",
                "confirmation_version",
            )
        if record.status != "DELIVERED":
            return _err(
                "NOT_DELIVERED",
                f"delivery confirmation {confirmation_id} version {confirmation_version} is {record.status}; "
                f"only a DELIVERED confirmation can be received into stock",
                "confirmation_version",
            )
        transport = self.config.transport_requests.get(f"{record.transport_id}#{record.transport_version}")
        if transport is None or transport.purpose != "DONATION_PICKUP" or transport.delivery_site_id != WAREHOUSE_ID:
            return _err(
                "NOT_INBOUND_DONATION",
                f"delivery confirmation {confirmation_id} does not cite an inbound donation pickup to "
                f"{WAREHOUSE_ID}",
                "confirmation_id",
            )
        for lot in self.config.warehouse_lots.values():
            if lot.confirmation_id == confirmation_id and lot.quality_status != "VOID":
                return _err(
                    "INTAKE_EXISTS",
                    f"lot {lot.lot_id} already records intake for confirmation {confirmation_id}; void that "
                    f"intake before recording a corrected receipt",
                    "confirmation_id",
                )
        if not isinstance(lines, list) or not lines:
            return _err("INVALID_LINES", "lines must be a non-empty array", "lines")

        planned = []
        seen_commodities: List[str] = []
        total_pounds = 0
        for index, raw in enumerate(lines):
            if not isinstance(raw, dict):
                return _err("INVALID_LINES", f"lines[{index}] must be an object", "lines")
            commodity = raw.get("commodity_code")
            zone = raw.get("temperature_zone")
            pounds = raw.get("pounds")
            if not isinstance(commodity, str) or commodity not in COMMODITY_CODES:
                return _err(
                    "INVALID_COMMODITY",
                    f"lines[{index}].commodity_code must be one of {list(COMMODITY_CODES)}, got {commodity!r}",
                    "lines",
                )
            if commodity in seen_commodities:
                return _err(
                    "DUPLICATE_COMMODITY",
                    f"lines[{index}].commodity_code {commodity} repeats; use one line per commodity",
                    "lines",
                )
            if not isinstance(zone, str) or zone not in ZONE_CODES:
                return _err(
                    "INVALID_ZONE",
                    f"lines[{index}].temperature_zone must be one of {list(ZONE_CODES)}, got {zone!r}",
                    "lines",
                )
            if zone != transport.temperature_zone:
                return _err(
                    "ZONE_MISMATCH",
                    f"lines[{index}].temperature_zone {zone} must equal transport {transport.transport_id} "
                    f"temperature_zone {transport.temperature_zone}",
                    "lines",
                )
            if not _is_int(pounds) or pounds <= 0:
                return _err(
                    "INVALID_POUNDS",
                    f"lines[{index}].pounds must be a positive whole number of pounds, got {pounds!r}",
                    "lines",
                )
            reading = raw.get("temperature_f", None)
            if reading is None:
                temperature = round(float(record.temperature_f), 1)
            else:
                if not _is_number(reading):
                    return _err(
                        "INVALID_TEMPERATURE",
                        f"lines[{index}].temperature_f must be a finite number of degrees Fahrenheit, "
                        f"got {reading!r}",
                        "lines",
                    )
                temperature = round(float(reading), 1)
                if temperature < -80.0 or temperature > 150.0:
                    return _err(
                        "INVALID_TEMPERATURE",
                        f"lines[{index}].temperature_f {reading!r} is outside the plausible range -80.0 to 150.0",
                        "lines",
                    )
            seen_commodities.append(commodity)
            total_pounds += pounds
            planned.append((commodity, zone, pounds, temperature))
        if total_pounds != record.received_pounds:
            return _err(
                "POUNDS_MISMATCH",
                f"line pounds sum to {total_pounds} but confirmation {confirmation_id} version "
                f"{confirmation_version} received_pounds is {record.received_pounds}",
                "lines",
            )

        received_local = _chicago_local(_parse_utc_timestamp(record.delivered_at) or self._now()).date()
        taken = set(self.config.warehouse_lots.keys())
        created: List[WarehouseLot] = []
        for commodity, zone, pounds, temperature in planned:
            new_lot_id = self._next_id("lot_seq", lambda n: f"LOT-2026-{n:04d}", taken)
            taken.add(new_lot_id)
            temperature_failed = (
                (zone == "REFRIGERATED" and temperature > 41.0)
                or (zone == "FROZEN" and temperature > 0.0)
            )
            if temperature_failed:
                quality = "HOLD"
                reason = "TEMPERATURE"
            elif record.condition != "ACCEPTABLE":
                quality = "HOLD"
                reason = "QUALITY"
            else:
                quality = "RELEASED"
                reason = None
            created.append(
                WarehouseLot(
                    lot_id=new_lot_id,
                    commodity_code=commodity,
                    temperature_zone=zone,
                    source_kind=source_kind,
                    received_date=received_local.isoformat(),
                    original_pounds=pounds,
                    on_hand_pounds=pounds,
                    allocated_pounds=0,
                    available_pounds=pounds if quality == "RELEASED" else 0,
                    quality_status=quality,
                    hold_reason=reason,
                    temperature_f=temperature,
                    condition=record.condition,
                    confirmation_id=confirmation_id,
                    confirmation_version=confirmation_version,
                )
            )
        for lot in created:
            self.config.warehouse_lots[lot.lot_id] = lot
        return {"lots": [lot.model_dump() for lot in created]}

    @tool
    def void_lot_intake(self, confirmation_id: str, confirmation_version: int) -> dict:
        """Retire local lots recorded for a specific delivery confirmation version.

        Unallocated lots become VOID with no stock; allocated lots become EXCEPTION and keep their
        pounds so no negative inventory is created. Lot records stay readable through
        list_warehouse_lots.

        Args:
            confirmation_id: Delivery confirmation whose local intake is being retired.
            confirmation_version: Specific confirmation version whose lots are being retired.

        Returns:
            An object with confirmation_id, confirmation_version, voided_lots and exception_lots
            summaries, or an error envelope when no open intake exists for that version.
        """
        if not _is_text(confirmation_id):
            return _err(
                "INVALID_CONFIRMATION_ID",
                f"confirmation_id must be a non-empty string, got {confirmation_id!r}",
                "confirmation_id",
            )
        if not _is_int(confirmation_version) or confirmation_version < 1:
            return _err(
                "INVALID_VERSION",
                f"confirmation_version must be a positive integer, got {confirmation_version!r}",
                "confirmation_version",
            )
        matches = [
            lot
            for lot in self.config.warehouse_lots.values()
            if lot.confirmation_id == confirmation_id
            and lot.confirmation_version == confirmation_version
            and lot.quality_status != "VOID"
        ]
        if not matches:
            return _err(
                "NO_INTAKE",
                f"no open lot records intake for confirmation {confirmation_id} version {confirmation_version}",
                "confirmation_id",
            )
        voided = []
        exceptions = []
        for lot in sorted(matches, key=lambda item: item.lot_id):
            if lot.allocated_pounds > 0:
                lot.quality_status = "EXCEPTION"
                lot.hold_reason = "CORRECTION"
                lot.available_pounds = 0
                exceptions.append(
                    {
                        "lot_id": lot.lot_id,
                        "quality_status": lot.quality_status,
                        "on_hand_pounds": lot.on_hand_pounds,
                        "allocated_pounds": lot.allocated_pounds,
                        "available_pounds": lot.available_pounds,
                    }
                )
            else:
                lot.quality_status = "VOID"
                lot.hold_reason = None
                lot.on_hand_pounds = 0
                lot.available_pounds = 0
                voided.append(
                    {
                        "lot_id": lot.lot_id,
                        "quality_status": lot.quality_status,
                        "on_hand_pounds": lot.on_hand_pounds,
                        "allocated_pounds": lot.allocated_pounds,
                        "available_pounds": lot.available_pounds,
                    }
                )
        return {
            "confirmation_id": confirmation_id,
            "confirmation_version": confirmation_version,
            "voided_lots": voided,
            "exception_lots": exceptions,
        }

    @tool
    def set_lot_hold(self, lot_id: str, hold: bool, hold_reason: Optional[str] = None) -> dict:
        """Place a warehouse lot on hold or release a held lot after temperature clearance.

        Releasing requires the zone temperature gate: REFRIGERATED at or below 41.0 F and FROZEN at or
        below 0.0 F; AMBIENT has no gate. VOID and EXCEPTION lots cannot be changed, and repeating the
        current state is a successful no-op.

        Args:
            lot_id: Warehouse lot identifier from list_warehouse_lots.
            hold: True places the lot on hold; False releases a held lot.
            hold_reason: Required when hold is True: TEMPERATURE, QUALITY, RECALL, CORRECTION or OTHER.
                Ignored when releasing.

        Returns:
            The full lot object with recomputed available_pounds, or an error envelope naming the reason
            the change was refused.
        """
        if not _is_text(lot_id):
            return _err("INVALID_LOT_ID", f"lot_id must be a non-empty string, got {lot_id!r}", "lot_id")
        if not isinstance(hold, bool):
            return _err("INVALID_HOLD", f"hold must be true or false, got {hold!r}", "hold")
        lot = self.config.warehouse_lots.get(lot_id)
        if lot is None:
            return _err("UNKNOWN_LOT", f"lot {lot_id} does not exist", "lot_id")
        if lot.quality_status in ("VOID", "EXCEPTION"):
            return _err(
                "LOT_TERMINAL",
                f"lot {lot_id} is {lot.quality_status} and can no longer be held or released",
                "lot_id",
            )
        if hold:
            if not isinstance(hold_reason, str) or hold_reason not in HOLD_REASONS:
                return _err(
                    "INVALID_HOLD_REASON",
                    f"hold_reason must be one of {list(HOLD_REASONS)}, got {hold_reason!r}",
                    "hold_reason",
                )
            if lot.quality_status == "HOLD" and lot.hold_reason == hold_reason:
                return lot.model_dump()
            lot.quality_status = "HOLD"
            lot.hold_reason = hold_reason
            lot.available_pounds = 0
            return lot.model_dump()
        if lot.quality_status == "RELEASED":
            return lot.model_dump()
        if lot.temperature_zone in ("REFRIGERATED", "FROZEN"):
            if lot.temperature_f is None:
                return _err(
                    "NO_TEMPERATURE_READING",
                    f"lot {lot_id} is {lot.temperature_zone} but has no temperature reading to clear",
                    "lot_id",
                )
            limit = 41.0 if lot.temperature_zone == "REFRIGERATED" else 0.0
            if round(float(lot.temperature_f), 1) > limit:
                return _err(
                    "TEMPERATURE_GATE_FAILED",
                    f"lot {lot_id} recorded {lot.temperature_f} F; release requires {limit} F or colder",
                    "lot_id",
                )
        lot.quality_status = "RELEASED"
        lot.hold_reason = None
        lot.available_pounds = lot.on_hand_pounds - lot.allocated_pounds
        return lot.model_dump()

    @tool
    def record_allowable_cost(
        self,
        service_date: str,
        category: str,
        amount_usd: float,
        evidence_ref: str,
    ) -> dict:
        """Record an actual allowable TEFAP administrative cost supporting a future claim amount.

        This records an incurred cost with its supporting invoice reference; it is not a caller-set
        price or per-pound rate. A wrong record is voided and recreated.

        Args:
            service_date: America/Chicago local cost service date YYYY-MM-DD.
            category: STORAGE, HANDLING, TRANSPORT, REPACKAGING, PROCESSING or DISTRIBUTION.
            amount_usd: Actual incurred cost in USD; positive with at most two decimals.
            evidence_ref: Local invoice or receipt reference supporting the cost.

        Returns:
            The stored cost object with its generated cost_id and ACTIVE status, or an error envelope
            naming the invalid field.
        """
        if _parse_date(service_date) is None:
            return _err(
                "INVALID_DATE",
                f"service_date must be an America/Chicago date YYYY-MM-DD, got {service_date!r}",
                "service_date",
            )
        if not isinstance(category, str) or category not in COST_CATEGORIES:
            return _err(
                "INVALID_CATEGORY",
                f"category must be one of {list(COST_CATEGORIES)}, got {category!r}",
                "category",
            )
        amount = _parse_money(amount_usd)
        if amount is None or amount <= 0:
            return _err(
                "INVALID_AMOUNT",
                f"amount_usd must be a positive USD amount with at most two decimals, got {amount_usd!r}",
                "amount_usd",
            )
        if not _is_text(evidence_ref):
            return _err("INVALID_EVIDENCE", "evidence_ref must be a non-empty string", "evidence_ref")

        taken = set(self.config.allowable_costs.keys())
        new_id = self._next_id("cost_seq", lambda n: f"COST-2026-{n:04d}", taken)
        try:
            record = AllowableCost(
                cost_id=new_id,
                service_date=service_date,
                category=category,
                amount_usd=_money_out(amount),
                evidence_ref=evidence_ref,
                status="ACTIVE",
                claim_id=None,
                claim_version=None,
            )
        except ValidationError as exc:
            return _err("INVALID_ALLOWABLE_COST", str(exc), "record")
        self.config.allowable_costs[new_id] = record
        return record.model_dump()

    @tool
    def void_allowable_cost(self, cost_id: str) -> dict:
        """Void an incorrectly recorded allowable cost so a claim built on it becomes stale.

        The claim keeps its stored wire values but list_outbound_records reports it stale until
        export_reimbursement_claim creates a corrective version. Voiding an already void cost is a
        successful no-op.

        Args:
            cost_id: Allowable cost identifier from list_allowable_costs or record_allowable_cost.

        Returns:
            The cost object with its current status and any claim assignment retained for audit, or an
            error envelope when the cost_id is unknown.
        """
        if not _is_text(cost_id):
            return _err("INVALID_COST_ID", f"cost_id must be a non-empty string, got {cost_id!r}", "cost_id")
        cost = self.config.allowable_costs.get(cost_id)
        if cost is None:
            return _err("UNKNOWN_COST", f"allowable cost {cost_id} does not exist", "cost_id")
        if cost.status == "VOID":
            return cost.model_dump()
        cost.status = "VOID"
        return cost.model_dump()

    # -- readback -----------------------------------------------------------

    @tool
    def list_inbound_records(
        self,
        record_type: str,
        business_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: bool = True,
    ) -> dict:
        """Read imported peer records, current and historical, with every wire field retained.

        Args:
            record_type: DONATION_OFFER, AGENCY_ORDER, DELIVERY_CONFIRMATION, DISTRIBUTION_REPORT or
                REMITTANCE_ADVICE.
            business_id: Optional offer_id, order_id, confirmation_id, report_id or advice_id filter.
            version: Optional exact version filter.
            current_only: When true (default) return only the highest version of each business ID; when
                false return every preserved version.

        Returns:
            An object with a records array of {record, is_current} rows, plus transport_conflict outside
            record for delivery confirmations; the array is empty when nothing matches.
        """
        inbound = {
            "DONATION_OFFER": (self.config.donation_offers, "offer_id"),
            "AGENCY_ORDER": (self.config.agency_orders, "order_id"),
            "DELIVERY_CONFIRMATION": (self.config.delivery_confirmations, "confirmation_id"),
            "DISTRIBUTION_REPORT": (self.config.distribution_reports, "report_id"),
            "REMITTANCE_ADVICE": (self.config.remittance_advices, "advice_id"),
        }
        if not isinstance(record_type, str) or record_type not in inbound:
            return _err(
                "INVALID_RECORD_TYPE",
                f"record_type must be one of {sorted(inbound)}, got {record_type!r}",
                "record_type",
            )
        if business_id is not None and not _is_text(business_id):
            return _err(
                "INVALID_BUSINESS_ID", f"business_id must be a non-empty string, got {business_id!r}",
                "business_id",
            )
        if version is not None and (not _is_int(version) or version < 1):
            return _err("INVALID_VERSION", f"version must be a positive integer, got {version!r}", "version")
        if not isinstance(current_only, bool):
            return _err(
                "INVALID_CURRENT_ONLY", f"current_only must be true or false, got {current_only!r}",
                "current_only",
            )
        collection, id_field = inbound[record_type]
        currents = self._current_records(collection, id_field)
        rows = []
        ordered = sorted(collection.values(), key=lambda row: (getattr(row, id_field), row.version))
        for row in ordered:
            row_id = getattr(row, id_field)
            if business_id is not None and row_id != business_id:
                continue
            if version is not None and row.version != version:
                continue
            is_current = currents[row_id].version == row.version
            if current_only and not is_current:
                continue
            if record_type == "DELIVERY_CONFIRMATION":
                rows.append(
                    {
                        "record": _confirmation_wire(row),
                        "is_current": is_current,
                        "transport_conflict": row.transport_conflict,
                    }
                )
            else:
                rows.append({"record": row.model_dump(), "is_current": is_current})
        return {"records": rows}

    @tool
    def list_outbound_records(
        self,
        record_type: str,
        business_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: bool = True,
    ) -> dict:
        """Read produced transport requests, shipment manifests and reimbursement claims.

        Args:
            record_type: TRANSPORT_REQUEST, SHIPMENT_MANIFEST or REIMBURSEMENT_CLAIM.
            business_id: Optional transport_id, manifest_id or claim_id filter.
            version: Optional exact version filter.
            current_only: When true (default) return only the highest version of each business ID; when
                false return every preserved version.

        Returns:
            An object with a records array of {record, is_current} rows; claim rows also carry stale and
            payment_status, paid_amount_usd and paid_date from the advice matching that claim version.
        """
        outbound = {
            "TRANSPORT_REQUEST": (self.config.transport_requests, "transport_id"),
            "SHIPMENT_MANIFEST": (self.config.shipment_manifests, "manifest_id"),
            "REIMBURSEMENT_CLAIM": (self.config.reimbursement_claims, "claim_id"),
        }
        if not isinstance(record_type, str) or record_type not in outbound:
            return _err(
                "INVALID_RECORD_TYPE",
                f"record_type must be one of {sorted(outbound)}, got {record_type!r}",
                "record_type",
            )
        if business_id is not None and not _is_text(business_id):
            return _err(
                "INVALID_BUSINESS_ID", f"business_id must be a non-empty string, got {business_id!r}",
                "business_id",
            )
        if version is not None and (not _is_int(version) or version < 1):
            return _err("INVALID_VERSION", f"version must be a positive integer, got {version!r}", "version")
        if not isinstance(current_only, bool):
            return _err(
                "INVALID_CURRENT_ONLY", f"current_only must be true or false, got {current_only!r}",
                "current_only",
            )
        collection, id_field = outbound[record_type]
        currents = self._current_records(collection, id_field)
        rows = []
        ordered = sorted(collection.values(), key=lambda row: (getattr(row, id_field), row.version))
        for row in ordered:
            row_id = getattr(row, id_field)
            if business_id is not None and row_id != business_id:
                continue
            if version is not None and row.version != version:
                continue
            is_current = currents[row_id].version == row.version
            if current_only and not is_current:
                continue
            entry = {"record": row.model_dump(), "is_current": is_current}
            if record_type == "REIMBURSEMENT_CLAIM":
                payment_status, paid_amount, paid_date = self._payment_view(row)
                entry["stale"] = self._claim_is_stale(row)
                entry["payment_status"] = payment_status
                entry["paid_amount_usd"] = paid_amount
                entry["paid_date"] = paid_date
            rows.append(entry)
        return {"records": rows}

    @tool
    def list_warehouse_lots(
        self,
        lot_id: Optional[str] = None,
        commodity_code: Optional[str] = None,
        temperature_zone: Optional[str] = None,
        quality_status: Optional[str] = None,
        confirmation_id: Optional[str] = None,
    ) -> dict:
        """Discover warehouse lots, availability, temperatures and holds.

        Args:
            lot_id: Optional exact lot identifier.
            commodity_code: Optional PRODUCE, DAIRY, PROTEIN, SHELF_STABLE or BAKERY filter.
            temperature_zone: Optional REFRIGERATED, FROZEN or AMBIENT filter.
            quality_status: Optional RELEASED, HOLD, EXCEPTION or VOID filter.
            confirmation_id: Optional originating delivery confirmation identifier filter.

        Returns:
            An object with a lots array of lot objects including recomputed available_pounds; the array
            is empty when nothing matches.
        """
        for field_name, value, allowed in (
            ("commodity_code", commodity_code, COMMODITY_CODES),
            ("temperature_zone", temperature_zone, ZONE_CODES),
            ("quality_status", quality_status, ("RELEASED", "HOLD", "EXCEPTION", "VOID")),
        ):
            if value is not None and (not isinstance(value, str) or value not in allowed):
                return _err(
                    "INVALID_FILTER",
                    f"{field_name} must be one of {list(allowed)}, got {value!r}",
                    field_name,
                )
        for field_name, value in (("lot_id", lot_id), ("confirmation_id", confirmation_id)):
            if value is not None and not _is_text(value):
                return _err(
                    "INVALID_FILTER", f"{field_name} must be a non-empty string, got {value!r}", field_name
                )
        rows = []
        for lot in sorted(self.config.warehouse_lots.values(), key=lambda item: item.lot_id):
            if lot_id is not None and lot.lot_id != lot_id:
                continue
            if commodity_code is not None and lot.commodity_code != commodity_code:
                continue
            if temperature_zone is not None and lot.temperature_zone != temperature_zone:
                continue
            if quality_status is not None and lot.quality_status != quality_status:
                continue
            if confirmation_id is not None and lot.confirmation_id != confirmation_id:
                continue
            data = lot.model_dump()
            data["available_pounds"] = (
                lot.on_hand_pounds - lot.allocated_pounds if lot.quality_status == "RELEASED" else 0
            )
            rows.append(data)
        return {"lots": rows}

    @tool
    def list_allowable_costs(
        self,
        cost_id: Optional[str] = None,
        service_date_from: Optional[str] = None,
        service_date_to: Optional[str] = None,
        status: Optional[str] = None,
        claim_id: Optional[str] = None,
    ) -> dict:
        """Read recorded allowable costs used to derive and verify reimbursement claim amounts.

        Args:
            cost_id: Optional exact allowable cost identifier.
            service_date_from: Optional inclusive America/Chicago local service-date lower bound
                YYYY-MM-DD.
            service_date_to: Optional inclusive America/Chicago local service-date upper bound YYYY-MM-DD.
            status: Optional ACTIVE or VOID filter.
            claim_id: Optional claim identifier filter for costs assigned to a claim.

        Returns:
            An object with a costs array of cost objects including amount_usd, evidence_ref, status and
            claim assignment; the array is empty when nothing matches.
        """
        for field_name, value in (("service_date_from", service_date_from), ("service_date_to", service_date_to)):
            if value is not None and _parse_date(value) is None:
                return _err(
                    "INVALID_DATE",
                    f"{field_name} must be an America/Chicago date YYYY-MM-DD, got {value!r}",
                    field_name,
                )
        if status is not None and (not isinstance(status, str) or status not in ("ACTIVE", "VOID")):
            return _err(
                "INVALID_FILTER", f"status must be ACTIVE or VOID, got {status!r}", "status"
            )
        for field_name, value in (("cost_id", cost_id), ("claim_id", claim_id)):
            if value is not None and not _is_text(value):
                return _err(
                    "INVALID_FILTER", f"{field_name} must be a non-empty string, got {value!r}", field_name
                )
        rows = []
        for cost in sorted(self.config.allowable_costs.values(), key=lambda item: item.cost_id):
            if cost_id is not None and cost.cost_id != cost_id:
                continue
            if service_date_from is not None and cost.service_date < service_date_from:
                continue
            if service_date_to is not None and cost.service_date > service_date_to:
                continue
            if status is not None and cost.status != status:
                continue
            if claim_id is not None and cost.claim_id != claim_id:
                continue
            rows.append(cost.model_dump())
        return {"costs": rows}


DATABASE_SCHEMA = [
    DonationOffer,
    AgencyOrder,
    WarehouseLot,
    TransportRequest,
    ManifestItem,
    ShipmentManifest,
    DeliveryConfirmation,
    DistributionReport,
    ReimbursementClaim,
    RemittanceAdvice,
    AllowableCost,
    HarvestBendFoodBankState,
]

TOOL_CLASS = HarvestBendFoodBank

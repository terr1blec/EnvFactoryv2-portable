"""ParcelCounter — the Hollis Street parcel-shop counter clerk's quote-and-label desk.

Neighborhood parcel shop in Linden Hill, Dayton, Ohio: records a local seller's parcel
against the seller order reference, verifies the recipient address, prices contracted
UPS/USPS services in USD, prints versioned 4x6 labels carrying the shop shipment
reference and the carrier tracking number, and voids or replaces printed labels
without erasing them.
"""

from __future__ import annotations

import hashlib
import math
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# Reference data (fixed tables shipped with the environment)
# --------------------------------------------------------------------------------------

SHOP_PROFILE = {
    "name": "Hollis Street Parcel Shop",
    "street1": "1418 Hollis Street",
    "city": "Dayton",
    "region": "OH",
    "postal_code": "45402",
    "country": "US",
    "phone": "+1-937-555-0142",
    "time_zone": "America/New_York",
    "open_hours": "09:00-18:00 Mon-Sat",
}

SERVICE_CATALOG = [
    {
        "service_code": "GROUND",
        "carrier": "UPS",
        "service_name": "UPS Ground",
        "base_fee_usd": 8.5,
        "per_lb_usd": 0.85,
        "max_weight_lb": 150,
        "dim_divisor": 139,
        "dim_applies_above_in3": 0,
        "max_length_in": 108,
        "max_length_plus_girth_in": 165,
        "estimated_days": 5,
        "guaranteed_delivery": False,
        "accepts_unverified_address": True,
    },
    {
        "service_code": "TWO_DAY",
        "carrier": "UPS",
        "service_name": "UPS 2nd Day Air",
        "base_fee_usd": 14.0,
        "per_lb_usd": 1.6,
        "max_weight_lb": 150,
        "dim_divisor": 139,
        "dim_applies_above_in3": 0,
        "max_length_in": 108,
        "max_length_plus_girth_in": 165,
        "estimated_days": 2,
        "guaranteed_delivery": True,
        "accepts_unverified_address": False,
    },
    {
        "service_code": "NEXT_DAY",
        "carrier": "UPS",
        "service_name": "UPS Next Day Air",
        "base_fee_usd": 24.0,
        "per_lb_usd": 2.4,
        "max_weight_lb": 150,
        "dim_divisor": 139,
        "dim_applies_above_in3": 0,
        "max_length_in": 108,
        "max_length_plus_girth_in": 165,
        "estimated_days": 1,
        "guaranteed_delivery": True,
        "accepts_unverified_address": False,
    },
    {
        "service_code": "PRIORITY_MAIL",
        "carrier": "USPS",
        "service_name": "USPS Priority Mail",
        "base_fee_usd": 7.95,
        "per_lb_usd": 1.05,
        "max_weight_lb": 70,
        "dim_divisor": 166,
        "dim_applies_above_in3": 1728,
        "max_length_in": 36,
        "max_length_plus_girth_in": 130,
        "estimated_days": 3,
        "guaranteed_delivery": False,
        "accepts_unverified_address": False,
    },
    {
        "service_code": "GROUND_ADVANTAGE",
        "carrier": "USPS",
        "service_name": "USPS Ground Advantage",
        "base_fee_usd": 6.4,
        "per_lb_usd": 0.95,
        "max_weight_lb": 70,
        "dim_divisor": 166,
        "dim_applies_above_in3": 1728,
        "max_length_in": 36,
        "max_length_plus_girth_in": 130,
        "estimated_days": 5,
        "guaranteed_delivery": False,
        "accepts_unverified_address": True,
    },
]

PACKAGING_CATALOG = [
    {
        "packaging_code": "OWN_BOX",
        "description": "Customer box",
        "dimensions_required": True,
        "inner_length_in": None,
        "inner_width_in": None,
        "inner_height_in": None,
        "dim_weight_applies": True,
    },
    {
        "packaging_code": "SHOP_BOX_S",
        "description": "Shop box, small",
        "dimensions_required": False,
        "inner_length_in": 8,
        "inner_width_in": 6,
        "inner_height_in": 4,
        "dim_weight_applies": True,
    },
    {
        "packaging_code": "SHOP_BOX_M",
        "description": "Shop box, medium",
        "dimensions_required": False,
        "inner_length_in": 12,
        "inner_width_in": 10,
        "inner_height_in": 8,
        "dim_weight_applies": True,
    },
    {
        "packaging_code": "SHOP_BOX_L",
        "description": "Shop box, large",
        "dimensions_required": False,
        "inner_length_in": 18,
        "inner_width_in": 14,
        "inner_height_in": 12,
        "dim_weight_applies": True,
    },
    {
        "packaging_code": "PADDED_ENVELOPE",
        "description": "Padded envelope",
        "dimensions_required": False,
        "inner_length_in": 12,
        "inner_width_in": 9,
        "inner_height_in": 1,
        "dim_weight_applies": False,
    },
]

VOID_REASON_CODES = [
    "WRONG_WEIGHT",
    "WRONG_DIMENSIONS",
    "WRONG_ADDRESS",
    "WRONG_SERVICE",
    "DUPLICATE_LABEL",
    "LABEL_UNUSABLE",
    "OTHER",
]

WITHDRAWAL_REASON_CODES = ["SERVICE_UNAVAILABLE", "CLERK_ERROR", "CUSTOMER_DECLINED"]

VERIFICATION_MESSAGE_CODES = [
    "E.ADDRESS.NOT_FOUND",
    "E.HOUSE_NUMBER.MISSING",
    "E.STREET.MISSING",
    "E.CITY.STATE.MISMATCH",
    "E.ZIP.NOT_FOUND",
    "E.COUNTRY.NOT_SUPPORTED",
    "ADDRESS.STATE_ABBREVIATED",
    "ADDRESS.STREET_ABBREVIATED",
    "ADDRESS.OUTSIDE_COVERAGE",
    "ADDRESS.STREET_NORMALIZED",
]

INSURANCE_REF = {"rate_percent": 0.75, "max_declared_value_usd": 5000}

LIMITS_REF = {"max_weight_lb": 150, "quote_lifetime_hours": 24}

SERVICE_BY_CODE = {row["service_code"]: row for row in SERVICE_CATALOG}
PACKAGING_BY_CODE = {row["packaging_code"]: row for row in PACKAGING_CATALOG}

SERVICE_CODE = Literal[
    "GROUND", "TWO_DAY", "NEXT_DAY", "PRIORITY_MAIL", "GROUND_ADVANTAGE"
]
CARRIER = Literal["UPS", "USPS"]
PACKAGING_CODE = Literal[
    "OWN_BOX", "SHOP_BOX_S", "SHOP_BOX_M", "SHOP_BOX_L", "PADDED_ENVELOPE"
]
VOID_REASON = Literal[
    "WRONG_WEIGHT",
    "WRONG_DIMENSIONS",
    "WRONG_ADDRESS",
    "WRONG_SERVICE",
    "DUPLICATE_LABEL",
    "LABEL_UNUSABLE",
    "OTHER",
]
CARRIER_REJECTION = Literal["REJECTED_BY_CARRIER", "REFUND_WINDOW_CLOSED", "LABEL_IN_USE"]

STATE_NAMES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR",
    "california": "CA", "colorado": "CO", "connecticut": "CT", "delaware": "DE",
    "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID",
    "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS",
    "kentucky": "KY", "louisiana": "LA", "maine": "ME", "maryland": "MD",
    "massachusetts": "MA", "michigan": "MI", "minnesota": "MN", "mississippi": "MS",
    "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY",
    "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK",
    "oregon": "OR", "pennsylvania": "PA", "rhode island": "RI",
    "south carolina": "SC", "south dakota": "SD", "tennessee": "TN", "texas": "TX",
    "utah": "UT", "vermont": "VT", "virginia": "VA", "washington": "WA",
    "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
    "district of columbia": "DC", "puerto rico": "PR",
}

STATE_CODES = set(STATE_NAMES.values())

STREET_SUFFIXES = {
    "street": "ST",
    "boulevard": "BLVD",
    "avenue": "AVE",
    "road": "RD",
    "drive": "DR",
    "lane": "LN",
}

OHIO_ZIP_PREFIXES = set(range(430, 460))

# America/New_York is UTC-4 (EDT) throughout the opening counter window.
LOCAL_OFFSET_HOURS = -4


# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------

class RecipientAddress(BaseModel):
    name: str = Field(description="Recipient name as typed.")
    company: Optional[str] = Field(default=None, description="Company, or null.")
    street1: str = Field(description="Street line 1 as typed.")
    street2: Optional[str] = Field(default=None, description="Street line 2, or null.")
    city: str = Field(description="City as typed.")
    state: str = Field(description="Two-letter USPS abbreviation or state name as typed.")
    postal_code: str = Field(description="ZIP or ZIP+4 as typed.")
    country: str = Field(default="US", description="ISO 3166-1 alpha-2 country; US only.")
    phone: Optional[str] = Field(default=None, description="Phone, or null.")
    email: Optional[str] = Field(default=None, description="Email, or null.")


class VerificationMessage(BaseModel):
    code: str = Field(description="Verification message code.")
    message: str = Field(description="Human readable message.")


class AddressVerification(BaseModel):
    status: Literal["unverified", "verified", "corrected", "failed"] = Field(
        default="unverified", description="Verification status."
    )
    messages: List[VerificationMessage] = Field(
        default_factory=list, description="Verification messages."
    )
    resolved_address: Optional[RecipientAddress] = Field(
        default=None, description="Carrier-resolved address, or null."
    )
    checked_at: Optional[str] = Field(default=None, description="ISO-8601 UTC check instant.")


class Dimensions(BaseModel):
    length: float = Field(description="Length in inches.")
    width: float = Field(description="Width in inches.")
    height: float = Field(description="Height in inches.")


class DeclaredContents(BaseModel):
    description: str = Field(description="Declared contents description.")
    quantity: Optional[int] = Field(default=None, description="Piece count, or null.")
    declared_value_usd: float = Field(description="Declared value in USD.")


class PricedSnapshot(BaseModel):
    weight_lb: float = Field(description="Actual weight in pounds.")
    dimensions_in: Dimensions = Field(description="Parcel dimensions in inches.")
    packaging_code: PACKAGING_CODE = Field(description="Packaging code.")
    recipient_address: RecipientAddress = Field(description="Address priced against.")
    declared_contents: DeclaredContents = Field(description="Declared contents priced.")
    service_code: SERVICE_CODE = Field(description="Service priced.")


class Quote(BaseModel):
    quote_reference: str = Field(description="Shop quote identifier.")
    draft_reference: str = Field(description="Draft this quote prices.")
    revision: int = Field(description="Draft revision priced.")
    service_code: SERVICE_CODE = Field(description="Service catalog code.")
    carrier: CARRIER = Field(description="Carrier that issues the label.")
    postage_amount_usd: str = Field(description="Postage as a 2-decimal USD string.")
    insurance_premium_usd: str = Field(description="Insurance premium as 2-decimal USD string.")
    amount_usd: str = Field(description="Total quoted charge as 2-decimal USD string.")
    currency: str = Field(default="USD", description="Always USD.")
    estimated_days: Optional[int] = Field(default=None, description="Estimated transit days, or null.")
    guaranteed_delivery: bool = Field(default=False, description="Money-back delivery guarantee.")
    insurance_amount_usd: Optional[str] = Field(default=None, description="Insured amount, or null.")
    billable_weight_lb: float = Field(description="Billable weight in pounds.")
    dim_weight_lb: float = Field(description="Dimensional weight used, in pounds.")
    priced_snapshot: PricedSnapshot = Field(description="Snapshot that produced this price.")
    status: Literal["active", "used", "withdrawn", "superseded"] = Field(
        default="active", description="Stored quote status."
    )
    withdrawal_reason_code: Optional[
        Literal["SERVICE_UNAVAILABLE", "CLERK_ERROR", "CUSTOMER_DECLINED"]
    ] = Field(default=None, description="Withdrawal reason.")
    created_at: str = Field(description="ISO-8601 UTC instant the quote was priced.")
    expires_at: str = Field(description="ISO-8601 UTC instant the quote stops being printable.")


class RevisionEntry(BaseModel):
    revision: int = Field(description="Revision number opened.")
    correction_reason_code: VOID_REASON = Field(description="Correction reason code.")
    reason_note: Optional[str] = Field(default=None, description="Free-text detail.")
    revised_at: str = Field(description="ISO-8601 UTC instant of the reopen.")


class ParcelDraft(BaseModel):
    draft_reference: str = Field(description="Shop draft identifier.")
    revision: int = Field(default=1, description="Draft revision, 1 on creation.")
    status: Literal["draft", "quoted", "labeled", "discarded"] = Field(
        default="draft", description="Draft status."
    )
    order_reference: str = Field(description="Seller order citation.")
    seller_name: str = Field(description="Seller name.")
    recipient_address: RecipientAddress = Field(description="Typed destination.")
    address_verification: AddressVerification = Field(
        default_factory=AddressVerification, description="Verification result."
    )
    packaging_code: PACKAGING_CODE = Field(description="Packaging catalog code.")
    weight_lb: float = Field(description="Actual counter weight in pounds.")
    dimensions_in: Dimensions = Field(description="Parcel dimensions in inches.")
    volume_in3: float = Field(description="Derived volume in cubic inches.")
    girth_in: float = Field(description="Derived girth in inches.")
    declared_contents: DeclaredContents = Field(description="Declared contents.")
    shipment_reference: Optional[str] = Field(default=None, description="Shop shipment reference.")
    quotes: List[str] = Field(default_factory=list, description="Quote references, newest first.")
    revisions: List[RevisionEntry] = Field(default_factory=list, description="Correction history.")
    created_at: str = Field(description="ISO-8601 UTC creation instant.")
    updated_at: str = Field(description="ISO-8601 UTC instant of the last change.")


class VoidBlock(BaseModel):
    status: Literal["none", "submitted", "voided", "rejected"] = Field(
        default="none", description="Void status."
    )
    reason_code: Optional[VOID_REASON] = Field(default=None, description="Void reason code.")
    reason_note: Optional[str] = Field(default=None, description="Void reason note.")
    carrier_reference: Optional[str] = Field(default=None, description="Carrier void confirmation.")
    outcome_reason_code: Optional[CARRIER_REJECTION] = Field(
        default=None, description="Carrier rejection reason."
    )
    requested_at: Optional[str] = Field(default=None, description="ISO-8601 UTC request instant.")
    resolved_at: Optional[str] = Field(default=None, description="ISO-8601 UTC resolution instant.")


class LabelFacts(BaseModel):
    recipient_name: str = Field(description="Recipient name printed.")
    recipient_address: RecipientAddress = Field(description="Address printed.")
    declared_contents: DeclaredContents = Field(description="Declared contents printed.")
    weight_lb: float = Field(description="Actual weight printed.")
    dimensions_in: Dimensions = Field(description="Dimensions printed.")
    packaging_code: PACKAGING_CODE = Field(description="Packaging code printed.")
    billable_weight_lb: float = Field(description="Billable weight printed.")


class LabelArtifact(BaseModel):
    format: Literal["PDF", "PNG", "ZPL"] = Field(description="Artifact format.")
    size: str = Field(default="4x6", description="Label size, always 4x6.")
    file_reference: str = Field(description="Shop artifact reference.")
    sha256: str = Field(description="Artifact checksum.")
    printed_at: str = Field(description="ISO-8601 UTC print instant.")


class LabelVersion(BaseModel):
    shipment_reference: str = Field(description="Shop shipment reference.")
    version: int = Field(description="1-based print sequence.")
    draft_reference: str = Field(description="Draft the label was printed from.")
    draft_revision: int = Field(description="Draft revision the label froze.")
    tracking_number: str = Field(description="Carrier-assigned tracking number.")
    carrier: CARRIER = Field(description="UPS or USPS.")
    service_code: SERVICE_CODE = Field(description="Service printed.")
    quote_reference: str = Field(description="Quote consumed.")
    quoted_amount_usd: str = Field(description="Total charge paid, 2-decimal USD string.")
    label_facts: LabelFacts = Field(description="Frozen label facts.")
    label_artifact: LabelArtifact = Field(description="Printed artifact.")
    supersedes_version: Optional[int] = Field(default=None, description="Version replaced, or null.")
    correction_reason_code: Optional[VOID_REASON] = Field(
        default=None, description="Correction reason, or null."
    )
    void: VoidBlock = Field(default_factory=VoidBlock, description="Void history.")
    printed_at: str = Field(description="ISO-8601 UTC print instant.")


class Shipment(BaseModel):
    shipment_reference: str = Field(description="Shop shipment identifier.")
    draft_reference: str = Field(description="Draft that produced this shipment.")
    order_reference: str = Field(description="Seller order citation.")
    seller_name: str = Field(description="Seller name.")
    status: Literal["labeled", "voided"] = Field(default="labeled", description="Shipment status.")
    active_label_version: Optional[int] = Field(default=None, description="Current label version, or null.")
    tracking_number: Optional[str] = Field(default=None, description="Current tracking number, or null.")
    label_versions: List[int] = Field(default_factory=list, description="Version numbers, oldest first.")
    created_at: str = Field(description="ISO-8601 UTC instant of first print.")
    updated_at: str = Field(description="ISO-8601 UTC instant of last change.")


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="ISO-8601 UTC instant the environment treats as now.",
    )
    draft_seq: int = Field(default=0, description="Draft reference counter.")
    quote_seq: int = Field(default=0, description="Quote reference counter.")
    shipment_seq: int = Field(default=0, description="Shipment reference counter.")
    drafts: Dict[str, ParcelDraft] = Field(default_factory=dict, description="Drafts by reference.")
    quotes: Dict[str, Quote] = Field(default_factory=dict, description="Quotes by reference.")
    shipments: Dict[str, Shipment] = Field(default_factory=dict, description="Shipments by reference.")
    label_versions: Dict[str, LabelVersion] = Field(
        default_factory=dict, description="Label versions keyed by shipment reference + version."
    )


DATABASE_SCHEMA = [
    RecipientAddress,
    VerificationMessage,
    AddressVerification,
    Dimensions,
    DeclaredContents,
    PricedSnapshot,
    Quote,
    RevisionEntry,
    ParcelDraft,
    VoidBlock,
    LabelFacts,
    LabelArtifact,
    LabelVersion,
    Shipment,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": ["/drafts", "/quotes"],
    "advance": [],
    "protected": [
        "/shipments/*/shipment_reference",
        "/label_versions",
    ],
    "collections": {
        "/drafts": {"key": "draft_reference", "counter": "/draft_seq"},
        "/quotes": {"key": "quote_reference", "counter": "/quote_seq"},
        "/shipments": {"key": "shipment_reference", "counter": "/shipment_seq"},
    },
}


# --------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------

def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _is_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _utc_iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _round_weight(value: float) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _round_dim(value: float) -> float:
    return float((Decimal(str(value)) * 4).quantize(Decimal("1"), rounding=ROUND_HALF_UP) / 4)


def _ceil_tenth(value: float) -> float:
    hundredths = math.ceil(round(value * 10, 6))
    return float(Decimal(hundredths) / Decimal(10))


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ParcelCounter:
    """The Hollis Street parcel-shop counter clerk's quote-and-label desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- internals
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_iso(self) -> str:
        return _utc_iso(self._now())

    def _next_reference(self, counter_field: str, prefix: str, taken: Dict[str, object]) -> str:
        value = getattr(self.config, counter_field)
        while True:
            value += 1
            candidate = f"{prefix}-{value:06d}"
            if candidate not in taken:
                break
        setattr(self.config, counter_field, value)
        return candidate

    def _effective_status(self, quote: Quote) -> str:
        if quote.status == "active" and self._now() >= _parse_instant(quote.expires_at):
            return "expired"
        return quote.status

    def _quote_expiry(self, created: datetime) -> datetime:
        """Earlier of created + 24h and the next 18:00 America/New_York counter close.

        A close that would fall on the counter's closed Sunday rolls to the next
        counter day, and the Saturday close is held to Monday 09:00 local.
        """
        local = created + timedelta(hours=LOCAL_OFFSET_HOURS)
        close = local.replace(hour=18, minute=0, second=0, microsecond=0)
        if local >= close or local.weekday() == 6:
            close = close + timedelta(days=1)
            while close.weekday() == 6:
                close = close + timedelta(days=1)
        if close.weekday() == 5:
            close = (close + timedelta(days=2)).replace(hour=9, minute=0)
        close_utc = close - timedelta(hours=LOCAL_OFFSET_HOURS)
        return min(created + timedelta(hours=LIMIT_HOURS), close_utc)

    def _priced_address(self, draft: ParcelDraft) -> RecipientAddress:
        verification = draft.address_verification
        if verification.status in ("verified", "corrected") and verification.resolved_address is not None:
            return verification.resolved_address
        return draft.recipient_address

    def _snapshot_matches(self, draft: ParcelDraft, quote: Quote) -> bool:
        snapshot = quote.priced_snapshot
        return (
            snapshot.weight_lb == draft.weight_lb
            and snapshot.dimensions_in == draft.dimensions_in
            and snapshot.packaging_code == draft.packaging_code
            and snapshot.recipient_address == self._priced_address(draft)
            and snapshot.declared_contents == draft.declared_contents
            and snapshot.service_code == quote.service_code
        )

    def _weights_for(self, draft: ParcelDraft, service: dict) -> tuple:
        packaging = PACKAGING_BY_CODE[draft.packaging_code]
        if packaging["dim_weight_applies"] and draft.volume_in3 > service["dim_applies_above_in3"]:
            dim = _ceil_tenth(draft.volume_in3 / service["dim_divisor"])
        else:
            dim = _round_weight(draft.weight_lb)
        billable = _round_weight(max(draft.weight_lb, dim))
        return billable, _round_weight(dim)

    def _limit_violation(self, draft: ParcelDraft, service: dict) -> Optional[dict]:
        if draft.weight_lb > service["max_weight_lb"]:
            return {
                "service_code": service["service_code"],
                "reason_code": "OVER_SERVICE_WEIGHT_LIMIT",
                "max_weight_lb": service["max_weight_lb"],
            }
        longest = max(
            draft.dimensions_in.length, draft.dimensions_in.width, draft.dimensions_in.height
        )
        if longest > service["max_length_in"]:
            return {
                "service_code": service["service_code"],
                "reason_code": "OVER_SERVICE_LENGTH_LIMIT",
                "max_length_in": service["max_length_in"],
            }
        if draft.girth_in > service["max_length_plus_girth_in"]:
            return {
                "service_code": service["service_code"],
                "reason_code": "OVER_SERVICE_LENGTH_PLUS_GIRTH_LIMIT",
                "max_length_plus_girth_in": service["max_length_plus_girth_in"],
            }
        return None

    def _latest_version(self, shipment: Shipment) -> Optional[LabelVersion]:
        if not shipment.label_versions:
            return None
        highest = max(shipment.label_versions)
        return self.config.label_versions.get(f"{shipment.shipment_reference}:v{highest}")

    def _version_at(self, shipment_reference: str, version: int) -> Optional[LabelVersion]:
        return self.config.label_versions.get(f"{shipment_reference}:v{version}")

    def _sync_shipment(self, shipment: Shipment) -> None:
        """Recompute the shipment's active version: only the highest printed version.

        Every earlier version is superseded by the later print, so a superseded label -
        even one whose own void was rejected - can never become the shipment's active
        label or current tracking number again. A submitted void keeps the version in
        force until the carrier answers voided.
        """
        latest = self._latest_version(shipment)
        if latest is not None and latest.void.status != "voided":
            shipment.status = "labeled"
            shipment.active_label_version = latest.version
            shipment.tracking_number = latest.tracking_number
        else:
            shipment.status = "voided"
            shipment.active_label_version = None
            shipment.tracking_number = None

    def _tracking_number(self, shipment_reference: str, version: int, carrier: str) -> str:
        shipment_number = int(shipment_reference.split("-")[1])
        if carrier == "UPS":
            core = f"9LH{shipment_number:06d}{version:04d}"
            digest = _sha256(f"UPS|{core}")
            tail = f"{int(digest[:6], 16) % 1000:03d}"
            return f"1Z{core}{tail}"
        core = f"9400{shipment_number:06d}{version:04d}"
        digest = _sha256(f"USPS|{core}")
        tail = f"{int(digest[:16], 16) % 100000000:08d}"
        return f"{core}{tail}"

    # ---------------------------------------------------------------- serializers
    def _addr(self, addr: RecipientAddress) -> dict:
        return {
            "name": addr.name,
            "company": addr.company,
            "street1": addr.street1,
            "street2": addr.street2,
            "city": addr.city,
            "state": addr.state,
            "postal_code": addr.postal_code,
            "country": addr.country,
            "phone": addr.phone,
            "email": addr.email,
        }

    def _dims(self, dims: Dimensions) -> dict:
        return {"length": dims.length, "width": dims.width, "height": dims.height}

    def _contents(self, contents: DeclaredContents) -> dict:
        return {
            "description": contents.description,
            "quantity": contents.quantity,
            "declared_value_usd": contents.declared_value_usd,
        }

    def _verification(self, verification: AddressVerification) -> dict:
        return {
            "status": verification.status,
            "messages": [
                {"code": item.code, "message": item.message} for item in verification.messages
            ],
            "resolved_address": (
                self._addr(verification.resolved_address)
                if verification.resolved_address is not None
                else None
            ),
            "checked_at": verification.checked_at,
        }

    def _quote(self, quote: Quote) -> dict:
        return {
            "quote_reference": quote.quote_reference,
            "draft_reference": quote.draft_reference,
            "revision": quote.revision,
            "service_code": quote.service_code,
            "carrier": quote.carrier,
            "postage_amount_usd": quote.postage_amount_usd,
            "insurance_premium_usd": quote.insurance_premium_usd,
            "amount_usd": quote.amount_usd,
            "currency": quote.currency,
            "estimated_days": quote.estimated_days,
            "guaranteed_delivery": quote.guaranteed_delivery,
            "insurance_amount_usd": quote.insurance_amount_usd,
            "billable_weight_lb": quote.billable_weight_lb,
            "dim_weight_lb": quote.dim_weight_lb,
            "priced_snapshot": {
                "weight_lb": quote.priced_snapshot.weight_lb,
                "dimensions_in": self._dims(quote.priced_snapshot.dimensions_in),
                "packaging_code": quote.priced_snapshot.packaging_code,
                "recipient_address": self._addr(quote.priced_snapshot.recipient_address),
                "declared_contents": self._contents(quote.priced_snapshot.declared_contents),
                "service_code": quote.priced_snapshot.service_code,
            },
            "status": quote.status,
            "effective_status": self._effective_status(quote),
            "withdrawal_reason_code": quote.withdrawal_reason_code,
            "created_at": quote.created_at,
            "expires_at": quote.expires_at,
        }

    def _void(self, void: VoidBlock) -> dict:
        return {
            "status": void.status,
            "reason_code": void.reason_code,
            "reason_note": void.reason_note,
            "carrier_reference": void.carrier_reference,
            "outcome_reason_code": void.outcome_reason_code,
            "requested_at": void.requested_at,
            "resolved_at": void.resolved_at,
        }

    def _version(self, version: LabelVersion, is_active: bool) -> dict:
        return {
            "shipment_reference": version.shipment_reference,
            "version": version.version,
            "draft_reference": version.draft_reference,
            "draft_revision": version.draft_revision,
            "tracking_number": version.tracking_number,
            "carrier": version.carrier,
            "service_code": version.service_code,
            "quote_reference": version.quote_reference,
            "quoted_amount_usd": version.quoted_amount_usd,
            "label_facts": {
                "recipient_name": version.label_facts.recipient_name,
                "recipient_address": self._addr(version.label_facts.recipient_address),
                "declared_contents": self._contents(version.label_facts.declared_contents),
                "weight_lb": version.label_facts.weight_lb,
                "dimensions_in": self._dims(version.label_facts.dimensions_in),
                "packaging_code": version.label_facts.packaging_code,
                "billable_weight_lb": version.label_facts.billable_weight_lb,
            },
            "label_artifact": {
                "format": version.label_artifact.format,
                "size": version.label_artifact.size,
                "file_reference": version.label_artifact.file_reference,
                "sha256": version.label_artifact.sha256,
                "printed_at": version.label_artifact.printed_at,
            },
            "supersedes_version": version.supersedes_version,
            "correction_reason_code": version.correction_reason_code,
            "void": self._void(version.void),
            "is_active": is_active,
            "printed_at": version.printed_at,
        }

    def _shipment_core(self, shipment: Shipment) -> dict:
        return {
            "shipment_reference": shipment.shipment_reference,
            "order_reference": shipment.order_reference,
            "seller_name": shipment.seller_name,
            "status": shipment.status,
            "active_label_version": shipment.active_label_version,
            "tracking_number": shipment.tracking_number,
            "created_at": shipment.created_at,
            "updated_at": shipment.updated_at,
        }

    def _draft(self, draft: ParcelDraft) -> dict:
        return {
            "draft_reference": draft.draft_reference,
            "revision": draft.revision,
            "status": draft.status,
            "order_reference": draft.order_reference,
            "seller_name": draft.seller_name,
            "recipient_address": self._addr(draft.recipient_address),
            "address_verification": self._verification(draft.address_verification),
            "packaging_code": draft.packaging_code,
            "weight_lb": draft.weight_lb,
            "dimensions_in": self._dims(draft.dimensions_in),
            "volume_in3": draft.volume_in3,
            "girth_in": draft.girth_in,
            "declared_contents": self._contents(draft.declared_contents),
            "shipment_reference": draft.shipment_reference,
            "quotes": [self._quote(self.config.quotes[ref]) for ref in draft.quotes if ref in self.config.quotes],
            "revisions": [
                {
                    "revision": entry.revision,
                    "correction_reason_code": entry.correction_reason_code,
                    "reason_note": entry.reason_note,
                    "revised_at": entry.revised_at,
                }
                for entry in draft.revisions
            ],
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
        }

    def _supersede_active_quotes(self, draft: ParcelDraft) -> List[str]:
        superseded: List[str] = []
        for ref in draft.quotes:
            quote = self.config.quotes.get(ref)
            if quote is not None and quote.status == "active":
                quote.status = "superseded"
                superseded.append(ref)
        return superseded

    # ---------------------------------------------------------------- intake validation
    def _recipient_payload(self, payload) -> tuple:
        if not isinstance(payload, dict):
            return None, _err("validation_error", "recipient must be an object.", "recipient")
        required = ("name", "street1", "city", "state", "postal_code")
        values: Dict[str, Optional[str]] = {}
        for field in required:
            value = payload.get(field)
            if not isinstance(value, str) or not value.strip():
                return None, _err(
                    "validation_error",
                    f"recipient.{field} is required and must be a non-blank string.",
                    f"recipient.{field}",
                )
            values[field] = value
        optional = {}
        for field in ("company", "street2", "phone", "email"):
            value = payload.get(field)
            if value is None:
                optional[field] = None
            elif isinstance(value, str):
                optional[field] = value
            else:
                return None, _err(
                    "validation_error",
                    f"recipient.{field} must be a string or null.",
                    f"recipient.{field}",
                )
        country = payload.get("country")
        if country is None:
            country = "US"
        if not isinstance(country, str):
            return None, _err(
                "validation_error", "recipient.country must be a string.", "recipient.country"
            )
        if country.strip().upper() != "US":
            return None, _err(
                "unsupported_destination",
                "The counter ships to US destinations only.",
                "recipient.country",
            )
        address = RecipientAddress(
            name=values["name"],
            company=optional["company"],
            street1=values["street1"],
            street2=optional["street2"],
            city=values["city"],
            state=values["state"],
            postal_code=values["postal_code"],
            country="US",
            phone=optional["phone"],
            email=optional["email"],
        )
        return address, None

    def _weight_payload(self, value) -> tuple:
        if not _is_number(value):
            return None, _err("validation_error", "weight_lb must be a number.", "weight_lb")
        weight = _round_weight(float(value))
        if weight <= 0:
            return None, _err(
                "validation_error", "weight_lb must be greater than 0.", "weight_lb"
            )
        if weight > LIMITS_REF["max_weight_lb"]:
            return None, _err(
                "weight_over_counter_limit",
                f"weight_lb {weight} exceeds the counter limit of {LIMITS_REF['max_weight_lb']} lb.",
                "weight_lb",
            )
        return weight, None

    def _dimensions_payload(self, payload, packaging_code: str) -> tuple:
        catalog = PACKAGING_BY_CODE[packaging_code]
        if not catalog["dimensions_required"]:
            dims = Dimensions(
                length=float(catalog["inner_length_in"]),
                width=float(catalog["inner_width_in"]),
                height=float(catalog["inner_height_in"]),
            )
            return dims, None
        if not isinstance(payload, dict):
            return None, _err(
                "validation_error",
                "dimensions_in is required for packaging_code OWN_BOX.",
                "dimensions_in",
            )
        sides = {}
        for side in ("length", "width", "height"):
            value = payload.get(side)
            if not _is_number(value):
                return None, _err(
                    "validation_error",
                    f"dimensions_in.{side} must be a number.",
                    f"dimensions_in.{side}",
                )
            if float(value) <= 0:
                return None, _err(
                    "validation_error",
                    f"dimensions_in.{side} must be greater than 0.",
                    f"dimensions_in.{side}",
                )
            sides[side] = _round_dim(float(value))
        dims = Dimensions(length=sides["length"], width=sides["width"], height=sides["height"])
        return dims, None

    def _contents_payload(self, payload) -> tuple:
        if not isinstance(payload, dict):
            return None, _err(
                "validation_error", "declared_contents must be an object.", "declared_contents"
            )
        description = payload.get("description")
        if not isinstance(description, str) or not description.strip():
            return None, _err(
                "validation_error",
                "declared_contents.description is required and must be a non-blank string.",
                "declared_contents.description",
            )
        quantity = payload.get("quantity")
        if quantity is not None:
            if isinstance(quantity, bool) or not isinstance(quantity, int):
                return None, _err(
                    "validation_error",
                    "declared_contents.quantity must be an integer or null.",
                    "declared_contents.quantity",
                )
            if quantity < 1:
                return None, _err(
                    "validation_error",
                    "declared_contents.quantity must be at least 1.",
                    "declared_contents.quantity",
                )
        value = payload.get("declared_value_usd")
        if not _is_number(value):
            return None, _err(
                "validation_error",
                "declared_contents.declared_value_usd must be a number.",
                "declared_contents.declared_value_usd",
            )
        amount = Decimal(str(value))
        if amount <= 0:
            return None, _err(
                "validation_error",
                "declared_contents.declared_value_usd must be greater than 0.",
                "declared_contents.declared_value_usd",
            )
        if amount > Decimal(str(INSURANCE_REF["max_declared_value_usd"])):
            return None, _err(
                "declared_value_over_limit",
                "declared_contents.declared_value_usd must not exceed "
                f"{INSURANCE_REF['max_declared_value_usd']} USD.",
                "declared_contents.declared_value_usd",
            )
        contents = DeclaredContents(
            description=description, quantity=quantity, declared_value_usd=float(value)
        )
        return contents, None

    def _geometry(self, dims: Dimensions) -> tuple:
        volume = _round_dim(dims.length) * dims.width * dims.height
        volume = float(Decimal(str(volume)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        girth = dims.length + 2 * (dims.width + dims.height)
        girth = float(Decimal(str(girth)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        return volume, girth

    def _local_time(self) -> str:
        local = self._now() + timedelta(hours=LOCAL_OFFSET_HOURS)
        return local.strftime("%Y-%m-%dT%H:%M:%S") + "-04:00"

    # ---------------------------------------------------------------- reference data
    @tool
    def get_reference_data(self, section: Optional[str] = None) -> dict:
        """Reads the counter's fixed reference tables.

        Returns the shop profile with the current local time, the contracted service
        catalog, the packaging catalog, the void and withdrawal reason codes, the
        address-verification message codes and the counter's insurance and size limits.

        Args:
            section: Optional single section to return: shop | service_catalog |
                packaging_catalog | void_reason_codes | withdrawal_reason_codes |
                verification_message_codes | insurance | limits. Omit for every section.

        Returns:
            A dict holding the requested sections (all of them when section is omitted);
            an unknown section is refused with error code validation_error.
        """
        shop = dict(SHOP_PROFILE)
        shop["current_local_time"] = self._local_time()
        sections = {
            "shop": shop,
            "service_catalog": [dict(row) for row in SERVICE_CATALOG],
            "packaging_catalog": [dict(row) for row in PACKAGING_CATALOG],
            "void_reason_codes": list(VOID_REASON_CODES),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "verification_message_codes": list(VERIFICATION_MESSAGE_CODES),
            "insurance": dict(INSURANCE_REF),
            "limits": dict(LIMITS_REF),
        }
        if section is None:
            return dict(sections)
        if not isinstance(section, str) or section not in sections:
            return _err(
                "validation_error",
                f"Unknown section: {section}. Accepted sections are "
                + ", ".join(sections.keys())
                + ".",
                "section",
            )
        return {section: sections[section]}

    # ---------------------------------------------------------------- intake
    @tool
    def create_parcel_draft(
        self,
        order_reference: str,
        seller_name: str,
        recipient: Dict[str, Union[str, int, float, None]],
        packaging_code: Literal[
            "OWN_BOX", "SHOP_BOX_S", "SHOP_BOX_M", "SHOP_BOX_L", "PADDED_ENVELOPE"
        ],
        weight_lb: float,
        declared_contents: Dict[str, Union[str, int, float, None]],
        dimensions_in: Optional[Dict[str, float]] = None,
    ) -> dict:
        """Starts the counter case for one boxed seller parcel.

        Records the seller order citation, the typed recipient address, the packaging,
        the counter weight, the dimensions and the declared contents, producing a draft
        in status draft with revision 1 and unverified address.

        Args:
            order_reference: Seller order citation quoted at the counter, e.g. FC-2291.
            seller_name: Seller name as given at the counter.
            recipient: Typed destination with required name, street1, city, state,
                postal_code and optional company, street2, phone, email, country
                (default US; US destinations only).
            packaging_code: OWN_BOX | SHOP_BOX_S | SHOP_BOX_M | SHOP_BOX_L |
                PADDED_ENVELOPE.
            weight_lb: Counter scale weight in pounds, greater than 0 and at most 150,
                rounded to 0.1 lb.
            declared_contents: description (required), quantity (integer >= 1 or null)
                and declared_value_usd (greater than 0, at most 5000).
            dimensions_in: length, width, height in inches to 0.25 in; required only for
                OWN_BOX, ignored for catalog packaging.

        Returns:
            The full draft record as get_parcel_draft returns it, including the issued
            draft_reference used by quote_shipment and print_label.
        """
        if not isinstance(order_reference, str) or not order_reference.strip():
            return _err(
                "validation_error",
                "order_reference must be a non-blank string.",
                "order_reference",
            )
        if not isinstance(seller_name, str) or not seller_name.strip():
            return _err(
                "validation_error", "seller_name must be a non-blank string.", "seller_name"
            )
        if not isinstance(packaging_code, str) or packaging_code not in PACKAGING_BY_CODE:
            return _err(
                "validation_error",
                f"Unknown packaging_code: {packaging_code}. Accepted values are "
                + ", ".join(PACKAGING_BY_CODE.keys())
                + ".",
                "packaging_code",
            )
        address, error = self._recipient_payload(recipient)
        if error is not None:
            return error
        weight, error = self._weight_payload(weight_lb)
        if error is not None:
            return error
        dims, error = self._dimensions_payload(dimensions_in, packaging_code)
        if error is not None:
            return error
        contents, error = self._contents_payload(declared_contents)
        if error is not None:
            return error

        for existing in self.config.drafts.values():
            if existing.status not in ("draft", "quoted"):
                continue
            if existing.order_reference != order_reference:
                continue
            same_recipient = (
                existing.recipient_address.name == address.name
                and existing.recipient_address.street1 == address.street1
                and existing.recipient_address.postal_code == address.postal_code
            )
            if same_recipient:
                return _err(
                    "duplicate_open_draft",
                    f"Draft {existing.draft_reference} is already open for order "
                    f"{order_reference} and this recipient.",
                    "order_reference",
                )

        draft_reference = self._next_reference("draft_seq", "DR", self.config.drafts)
        volume, girth = self._geometry(dims)
        now = self._now_iso()
        draft = ParcelDraft(
            draft_reference=draft_reference,
            revision=1,
            status="draft",
            order_reference=order_reference,
            seller_name=seller_name,
            recipient_address=address,
            address_verification=AddressVerification(),
            packaging_code=packaging_code,
            weight_lb=weight,
            dimensions_in=dims,
            volume_in3=volume,
            girth_in=girth,
            declared_contents=contents,
            shipment_reference=None,
            quotes=[],
            revisions=[],
            created_at=now,
            updated_at=now,
        )
        self.config.drafts[draft_reference] = draft
        return self._draft(draft)

    # ---------------------------------------------------------------- discovery
    @tool
    def list_parcel_drafts(
        self,
        status: Optional[Literal["draft", "quoted", "labeled", "discarded"]] = None,
        order_reference: Optional[str] = None,
        recipient_name: Optional[str] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """Lists counter cases newest first, filtered by status, order or recipient.

        Args:
            status: Filter by draft status: draft | quoted | labeled | discarded.
            order_reference: Exact seller order citation, e.g. FC-2291.
            recipient_name: Case-insensitive substring of the typed recipient name.
            page: 1-based page number; default 1.
            per_page: Rows per page; default 20, maximum 100.

        Returns:
            items[] with draft_reference, revision, status, order_reference, seller_name,
            recipient name/city/state, packaging_code, weight_lb, shipment_reference and
            active_quote_count, plus page, per_page and total.
        """
        if status is not None and (
            not isinstance(status, str)
            or status not in ("draft", "quoted", "labeled", "discarded")
        ):
            return _err(
                "validation_error",
                f"Unknown status: {status}. Accepted values are draft, quoted, labeled, "
                "discarded.",
                "status",
            )
        page_number, error = self._page_args(page, per_page)
        if error is not None:
            return error
        page_number, size = page_number
        rows = []
        for draft in sorted(
            self.config.drafts.values(), key=lambda item: item.draft_reference, reverse=True
        ):
            if status is not None and draft.status != status:
                continue
            if order_reference is not None and draft.order_reference != order_reference:
                continue
            if recipient_name is not None:
                needle = recipient_name.strip().lower()
                if needle not in draft.recipient_address.name.lower():
                    continue
            active = 0
            for ref in draft.quotes:
                quote = self.config.quotes.get(ref)
                if quote is not None and self._effective_status(quote) == "active":
                    active += 1
            rows.append(
                {
                    "draft_reference": draft.draft_reference,
                    "revision": draft.revision,
                    "status": draft.status,
                    "order_reference": draft.order_reference,
                    "seller_name": draft.seller_name,
                    "recipient_name": draft.recipient_address.name,
                    "recipient_city": draft.recipient_address.city,
                    "recipient_state": draft.recipient_address.state,
                    "packaging_code": draft.packaging_code,
                    "weight_lb": draft.weight_lb,
                    "shipment_reference": draft.shipment_reference,
                    "active_quote_count": active,
                    "created_at": draft.created_at,
                    "updated_at": draft.updated_at,
                }
            )
        start = (page_number - 1) * size
        return {
            "items": rows[start : start + size],
            "page": page_number,
            "per_page": size,
            "total": len(rows),
        }

    @tool
    def get_parcel_draft(self, draft_reference: str) -> dict:
        """Reads one counter case in full with every quote and the correction history.

        Args:
            draft_reference: Draft identifier from create_parcel_draft or
                list_parcel_drafts, e.g. DR-000001.

        Returns:
            The draft with typed address beside its verification, measurements, declared
            contents, shipment_reference, quotes[] each carrying status and
            effective_status (expired when past expires_at) and revisions[].
        """
        if not isinstance(draft_reference, str) or not draft_reference.strip():
            return _err(
                "validation_error",
                "draft_reference must be a non-blank string.",
                "draft_reference",
            )
        draft = self.config.drafts.get(draft_reference)
        if draft is None:
            return _err(
                "not_found", f"No parcel draft {draft_reference}.", "draft_reference"
            )
        return self._draft(draft)

    def _page_args(self, page, per_page) -> tuple:
        page_number = 1 if page is None else page
        size = 20 if per_page is None else per_page
        if isinstance(page_number, bool) or not isinstance(page_number, int) or page_number < 1:
            return None, _err(
                "validation_error", "page must be an integer of at least 1.", "page"
            )
        if isinstance(size, bool) or not isinstance(size, int) or size < 1 or size > 100:
            return None, _err(
                "validation_error",
                "per_page must be an integer between 1 and 100.",
                "per_page",
            )
        return (page_number, size), None

    # ---------------------------------------------------------------- correction
    @tool
    def update_parcel_draft(
        self,
        draft_reference: str,
        order_reference: Optional[str] = None,
        seller_name: Optional[str] = None,
        recipient: Optional[Dict[str, Union[str, int, float, None]]] = None,
        packaging_code: Optional[
            Literal["OWN_BOX", "SHOP_BOX_S", "SHOP_BOX_M", "SHOP_BOX_L", "PADDED_ENVELOPE"]
        ] = None,
        weight_lb: Optional[float] = None,
        dimensions_in: Optional[Dict[str, float]] = None,
        declared_contents: Optional[Dict[str, Union[str, int, float, None]]] = None,
    ) -> dict:
        """Corrects an unprinted counter case and retires the quotes priced from old facts.

        Allowed only while the draft is draft or quoted. Every supplied field replaces
        the stored value and every quote still active is superseded; changing the typed
        recipient resets address verification to unverified.

        Args:
            draft_reference: Draft to edit, e.g. DR-000001.
            order_reference: Replacement seller order citation; omit to keep the current.
            seller_name: Replacement seller name; omit to keep the current.
            recipient: Full replacement typed destination in the create_parcel_draft shape.
            packaging_code: Replacement packaging code.
            weight_lb: Replacement weight in pounds, greater than 0 and at most 150.
            dimensions_in: length, width, height in inches to 0.25 in; required when the
                resulting packaging_code is OWN_BOX.
            declared_contents: Full replacement {description, quantity,
                declared_value_usd}.

        Returns:
            The full updated draft in status draft with each superseded quote's new
            status, ready for validate_recipient_address and quote_shipment.
        """
        if not isinstance(draft_reference, str) or not draft_reference.strip():
            return _err(
                "validation_error", "draft_reference must be a non-blank string.",
                "draft_reference",
            )
        draft = self.config.drafts.get(draft_reference)
        if draft is None:
            return _err("not_found", f"No parcel draft {draft_reference}.", "draft_reference")
        if draft.status == "labeled":
            return _err(
                "draft_locked",
                f"Draft {draft_reference} has a printed label; reopen it with "
                "revise_parcel_draft to change the parcel.",
                "draft_reference",
            )
        if draft.status == "discarded":
            return _err(
                "draft_locked",
                f"Draft {draft_reference} is discarded and cannot be edited.",
                "draft_reference",
            )

        new_order = draft.order_reference
        if order_reference is not None:
            if not isinstance(order_reference, str) or not order_reference.strip():
                return _err(
                    "validation_error", "order_reference must be a non-blank string.",
                    "order_reference",
                )
            new_order = order_reference
        new_seller = draft.seller_name
        if seller_name is not None:
            if not isinstance(seller_name, str) or not seller_name.strip():
                return _err(
                    "validation_error", "seller_name must be a non-blank string.",
                    "seller_name",
                )
            new_seller = seller_name

        new_packaging = draft.packaging_code
        if packaging_code is not None:
            if not isinstance(packaging_code, str) or packaging_code not in PACKAGING_BY_CODE:
                return _err(
                    "validation_error",
                    f"Unknown packaging_code: {packaging_code}. Accepted values are "
                    + ", ".join(PACKAGING_BY_CODE.keys())
                    + ".",
                    "packaging_code",
                )
            new_packaging = packaging_code

        if new_packaging == "OWN_BOX" and dimensions_in is None and draft.packaging_code == "OWN_BOX":
            new_dims = draft.dimensions_in
        else:
            new_dims, error = self._dimensions_payload(dimensions_in, new_packaging)
            if error is not None:
                return error

        new_weight = draft.weight_lb
        if weight_lb is not None:
            new_weight, error = self._weight_payload(weight_lb)
            if error is not None:
                return error

        new_contents = draft.declared_contents
        if declared_contents is not None:
            new_contents, error = self._contents_payload(declared_contents)
            if error is not None:
                return error

        new_address = draft.recipient_address
        if recipient is not None:
            new_address, error = self._recipient_payload(recipient)
            if error is not None:
                return error

        for existing in self.config.drafts.values():
            if existing.draft_reference == draft.draft_reference:
                continue
            if existing.status not in ("draft", "quoted"):
                continue
            if existing.order_reference != new_order:
                continue
            same_recipient = (
                existing.recipient_address.name == new_address.name
                and existing.recipient_address.street1 == new_address.street1
                and existing.recipient_address.postal_code == new_address.postal_code
            )
            if same_recipient:
                return _err(
                    "duplicate_open_draft",
                    f"Draft {existing.draft_reference} is already open for order {new_order} "
                    "and this recipient.",
                    "order_reference",
                )

        address_changed = new_address != draft.recipient_address
        volume, girth = self._geometry(new_dims)
        superseded = self._supersede_active_quotes(draft)

        draft.order_reference = new_order
        draft.seller_name = new_seller
        draft.recipient_address = new_address
        draft.packaging_code = new_packaging
        draft.dimensions_in = new_dims
        draft.weight_lb = new_weight
        draft.declared_contents = new_contents
        draft.volume_in3 = volume
        draft.girth_in = girth
        draft.status = "draft"
        if address_changed:
            draft.address_verification = AddressVerification()
        draft.updated_at = self._now_iso()
        return self._draft(draft)

    @tool
    def discard_parcel_draft(self, draft_reference: str) -> dict:
        """Closes an unprinted counter case, keeping the intake record as discarded.

        Allowed only for a draft in status draft or quoted that never printed a label;
        every active quote is superseded and the record stays readable.

        Args:
            draft_reference: Draft to close, e.g. DR-000001.

        Returns:
            The draft record with status discarded and its superseded quotes; a labeled
            draft is refused with error code draft_locked.
        """
        if not isinstance(draft_reference, str) or not draft_reference.strip():
            return _err(
                "validation_error", "draft_reference must be a non-blank string.",
                "draft_reference",
            )
        draft = self.config.drafts.get(draft_reference)
        if draft is None:
            return _err("not_found", f"No parcel draft {draft_reference}.", "draft_reference")
        if draft.status == "labeled" or draft.shipment_reference is not None:
            return _err(
                "draft_locked",
                f"Draft {draft_reference} has a printed label; void the label instead.",
                "draft_reference",
            )
        if draft.status == "discarded":
            return _err(
                "draft_locked",
                f"Draft {draft_reference} is already discarded.",
                "draft_reference",
            )
        self._supersede_active_quotes(draft)
        draft.status = "discarded"
        draft.updated_at = self._now_iso()
        return self._draft(draft)

    # ---------------------------------------------------------------- address verification
    @tool
    def validate_recipient_address(self, draft_reference: str) -> dict:
        """Runs the carrier-style verification on the draft's typed destination.

        Writes the verification result beside the never-rewritten typed address: failed
        with E.* codes for a structurally broken address, unverified when the ZIP falls
        outside the depot's Ohio coverage, corrected with a resolved address when the
        state name, street suffix or spacing needed normalizing, otherwise verified.

        Args:
            draft_reference: Draft whose current typed address should be verified.

        Returns:
            The draft_reference, the unchanged typed recipient_address, the new
            address_verification block and updated_at; a labeled or discarded draft is
            refused with error code draft_locked.
        """
        if not isinstance(draft_reference, str) or not draft_reference.strip():
            return _err(
                "validation_error", "draft_reference must be a non-blank string.",
                "draft_reference",
            )
        draft = self.config.drafts.get(draft_reference)
        if draft is None:
            return _err("not_found", f"No parcel draft {draft_reference}.", "draft_reference")
        if draft.status == "labeled":
            return _err(
                "draft_locked",
                f"Draft {draft_reference} has a printed label; verification is frozen at "
                "print.",
                "draft_reference",
            )
        if draft.status == "discarded":
            return _err(
                "draft_locked",
                f"Draft {draft_reference} is discarded and cannot be verified.",
                "draft_reference",
            )

        typed = draft.recipient_address
        messages: List[VerificationMessage] = []

        def note(code: str, message: str) -> None:
            messages.append(VerificationMessage(code=code, message=message))

        street = typed.street1.strip()
        if len(street) < 3:
            note("E.STREET.MISSING", "recipient.street1 has no usable street line.")
        elif not re.match(r"^\d+[A-Za-z]?\b", street):
            note(
                "E.HOUSE_NUMBER.MISSING",
                f"recipient.street1 {typed.street1!r} carries no leading house number.",
            )
        if not typed.city.strip():
            note("E.ADDRESS.NOT_FOUND", "recipient.city is blank.")

        state_key = typed.state.strip().lower()
        if len(state_key) == 2 and state_key.upper() in STATE_CODES:
            state_code = state_key.upper()
        elif state_key in STATE_NAMES:
            state_code = STATE_NAMES[state_key]
        else:
            state_code = None
            note(
                "E.CITY.STATE.MISMATCH",
                f"recipient.state {typed.state!r} is not a known USPS state.",
            )

        postal = typed.postal_code.strip()
        if not re.match(r"^\d{5}(-\d{4})?$", postal):
            note(
                "E.ZIP.NOT_FOUND",
                f"recipient.postal_code {typed.postal_code!r} is not a ZIP or ZIP+4.",
            )
            postal_ok = False
        else:
            postal_ok = True
        if typed.country != "US":
            note(
                "E.COUNTRY.NOT_SUPPORTED",
                f"recipient.country {typed.country!r} is not a supported destination.",
            )

        now = self._now_iso()
        if messages:
            draft.address_verification = AddressVerification(
                status="failed", messages=messages, resolved_address=None, checked_at=now
            )
            draft.updated_at = now
            return {
                "draft_reference": draft.draft_reference,
                "recipient_address": self._addr(draft.recipient_address),
                "address_verification": self._verification(draft.address_verification),
                "updated_at": draft.updated_at,
            }

        resolved_street = " ".join(street.split())
        if resolved_street != street:
            note(
                "ADDRESS.STREET_NORMALIZED",
                f"Repeated spaces collapsed in recipient.street1: {resolved_street!r}.",
            )
        tokens = resolved_street.split(" ")
        if tokens:
            suffix = tokens[-1].strip(",.").lower()
            if suffix in STREET_SUFFIXES:
                tokens[-1] = STREET_SUFFIXES[suffix]
                resolved_street = " ".join(tokens)
                note(
                    "ADDRESS.STREET_ABBREVIATED",
                    f"Street suffix normalized to {STREET_SUFFIXES[suffix]}.",
                )
        if typed.state.strip() != state_code:
            note("ADDRESS.STATE_ABBREVIATED", f"State name normalized to {state_code}.")

        resolved = RecipientAddress(
            name=typed.name,
            company=typed.company,
            street1=resolved_street,
            street2=typed.street2,
            city=typed.city,
            state=state_code,
            postal_code=postal,
            country="US",
            phone=typed.phone,
            email=typed.email,
        )

        prefix = int(postal[:3]) if postal_ok else 0
        if postal_ok and prefix not in OHIO_ZIP_PREFIXES:
            draft.address_verification = AddressVerification(
                status="unverified",
                messages=[
                    VerificationMessage(
                        code="ADDRESS.OUTSIDE_COVERAGE",
                        message=f"ZIP {postal} is outside the depot's Ohio verification coverage.",
                    )
                ],
                resolved_address=None,
                checked_at=now,
            )
        elif messages:
            draft.address_verification = AddressVerification(
                status="corrected", messages=messages, resolved_address=resolved, checked_at=now
            )
        else:
            draft.address_verification = AddressVerification(
                status="verified", messages=[], resolved_address=resolved, checked_at=now
            )
        draft.updated_at = now
        return {
            "draft_reference": draft.draft_reference,
            "recipient_address": self._addr(draft.recipient_address),
            "address_verification": self._verification(draft.address_verification),
            "updated_at": draft.updated_at,
        }

    # ---------------------------------------------------------------- pricing
    @tool
    def quote_shipment(
        self,
        draft_reference: str,
        service_code: Optional[
            Literal["GROUND", "TWO_DAY", "NEXT_DAY", "PRIORITY_MAIL", "GROUND_ADVANTAGE"]
        ] = None,
        include_insurance: Optional[bool] = None,
    ) -> dict:
        """Prices a draft in USD for one service or for every eligible service.

        Each quote stores the exact address, measurement, packaging, declared-value and
        service snapshot behind its price; quoting supersedes any quote still active on
        the draft. Prices come only from the service catalog and the counter measurements.

        Args:
            draft_reference: Draft to price, e.g. DR-000001.
            service_code: Price only this service; omit to price every eligible service.
            include_insurance: When true, add the additional insurance premium for the
                declared value; default false.

        Returns:
            draft_reference, revision, status quoted, the new quotes[] with amount_usd and
            expires_at, the ineligible_services[] report and the superseded quote
            references.
        """
        if not isinstance(draft_reference, str) or not draft_reference.strip():
            return _err(
                "validation_error", "draft_reference must be a non-blank string.",
                "draft_reference",
            )
        draft = self.config.drafts.get(draft_reference)
        if draft is None:
            return _err("not_found", f"No parcel draft {draft_reference}.", "draft_reference")
        if draft.status in ("labeled", "discarded"):
            return _err(
                "draft_locked",
                f"Draft {draft_reference} is {draft.status} and cannot be quoted.",
                "draft_reference",
            )
        if include_insurance is not None and not isinstance(include_insurance, bool):
            return _err(
                "validation_error", "include_insurance must be a boolean.", "include_insurance"
            )
        insured = bool(include_insurance)
        if service_code is None:
            targets = [row["service_code"] for row in SERVICE_CATALOG]
        elif not isinstance(service_code, str) or service_code not in SERVICE_BY_CODE:
            return _err(
                "unknown_service",
                f"Unknown service_code: {service_code}. Accepted values are "
                + ", ".join(SERVICE_BY_CODE.keys())
                + ".",
                "service_code",
            )
        else:
            targets = [service_code]

        now_dt = self._now()
        now = _utc_iso(now_dt)
        expires_at = _utc_iso(self._quote_expiry(now_dt))
        priced_address = self._priced_address(draft)
        ineligible: List[dict] = []
        planned: List[dict] = []
        for code in targets:
            service = SERVICE_BY_CODE[code]
            violation = self._limit_violation(draft, service)
            if violation is not None:
                ineligible.append(violation)
                continue
            billable, dim_weight = self._weights_for(draft, service)
            postage = Decimal(str(service["base_fee_usd"])) + Decimal(
                str(service["per_lb_usd"])
            ) * Decimal(str(billable))
            postage_text = _money(postage)
            premium_text = "0.00"
            insured_text = None
            if insured:
                premium = Decimal(str(draft.declared_contents.declared_value_usd)) * Decimal(
                    "0.0075"
                )
                premium_text = _money(premium)
                insured_text = _money(Decimal(str(draft.declared_contents.declared_value_usd)))
            total_text = _money(Decimal(postage_text) + Decimal(premium_text))
            planned.append(
                {
                    "service": service,
                    "billable": billable,
                    "dim_weight": dim_weight,
                    "postage": postage_text,
                    "premium": premium_text,
                    "insured": insured_text,
                    "total": total_text,
                }
            )

        if not planned:
            return _err(
                "parcel_over_service_limits",
                "The parcel exceeds the limits of every requested service.",
                "service_code",
            )

        superseded = self._supersede_active_quotes(draft)
        created: List[str] = []
        for item in planned:
            service = item["service"]
            reference = self._next_reference("quote_seq", "QT", self.config.quotes)
            quote = Quote(
                quote_reference=reference,
                draft_reference=draft.draft_reference,
                revision=draft.revision,
                service_code=service["service_code"],
                carrier=service["carrier"],
                postage_amount_usd=item["postage"],
                insurance_premium_usd=item["premium"],
                amount_usd=item["total"],
                currency="USD",
                estimated_days=service["estimated_days"],
                guaranteed_delivery=service["guaranteed_delivery"],
                insurance_amount_usd=item["insured"],
                billable_weight_lb=item["billable"],
                dim_weight_lb=item["dim_weight"],
                priced_snapshot=PricedSnapshot(
                    weight_lb=draft.weight_lb,
                    dimensions_in=draft.dimensions_in,
                    packaging_code=draft.packaging_code,
                    recipient_address=priced_address,
                    declared_contents=draft.declared_contents,
                    service_code=service["service_code"],
                ),
                status="active",
                withdrawal_reason_code=None,
                created_at=now,
                expires_at=expires_at,
            )
            self.config.quotes[reference] = quote
            created.append(reference)
        draft.quotes = created + draft.quotes
        draft.status = "quoted"
        draft.updated_at = now
        return {
            "draft_reference": draft.draft_reference,
            "revision": draft.revision,
            "status": draft.status,
            "quotes": [self._quote(self.config.quotes[ref]) for ref in created],
            "ineligible_services": ineligible,
            "superseded_quote_references": superseded,
        }

    @tool
    def withdraw_quote(
        self,
        quote_reference: str,
        reason_code: Literal["SERVICE_UNAVAILABLE", "CLERK_ERROR", "CUSTOMER_DECLINED"],
    ) -> dict:
        """Retires an active quote so it can never be printed.

        Only a quote whose stored status is active and whose expires_at is later than the
        counter's current time can be withdrawn; an expired, used, withdrawn or
        superseded quote is refused.

        Args:
            quote_reference: Quote to retire, e.g. QT-000002, from quote_shipment or
                get_parcel_draft.
            reason_code: SERVICE_UNAVAILABLE | CLERK_ERROR | CUSTOMER_DECLINED.

        Returns:
            The updated quote with status and effective_status withdrawn and its
            withdrawal_reason_code; the draft keeps its reference and needs a fresh
            quote_shipment before print_label.
        """
        if not isinstance(quote_reference, str) or not quote_reference.strip():
            return _err(
                "validation_error", "quote_reference must be a non-blank string.",
                "quote_reference",
            )
        quote = self.config.quotes.get(quote_reference)
        if quote is None:
            return _err("not_found", f"No quote {quote_reference}.", "quote_reference")
        if not isinstance(reason_code, str) or reason_code not in WITHDRAWAL_REASON_CODES:
            return _err(
                "validation_error",
                f"Unknown reason_code: {reason_code}. Accepted values are "
                + ", ".join(WITHDRAWAL_REASON_CODES)
                + ".",
                "reason_code",
            )
        effective = self._effective_status(quote)
        if effective != "active":
            return _err(
                "quote_not_withdrawable",
                f"Quote {quote_reference} is {effective} and cannot be withdrawn.",
                "quote_reference",
            )
        quote.status = "withdrawn"
        quote.withdrawal_reason_code = reason_code
        return self._quote(quote)

    # ---------------------------------------------------------------- labeling
    def _quote_check(self, draft: ParcelDraft, quote: Quote) -> Optional[dict]:
        if quote.draft_reference != draft.draft_reference:
            return _err(
                "quote_draft_mismatch",
                f"Quote {quote.quote_reference} belongs to draft {quote.draft_reference}, "
                f"not {draft.draft_reference}.",
                "quote_reference",
            )
        effective = self._effective_status(quote)
        if effective != "active":
            return _err(
                "quote_not_printable",
                f"Quote {quote.quote_reference} is {effective} (expires_at "
                f"{quote.expires_at}); quote the draft again.",
                "quote_reference",
            )
        if quote.revision != draft.revision or not self._snapshot_matches(draft, quote):
            return _err(
                "quote_snapshot_stale",
                f"Quote {quote.quote_reference} was priced from different draft facts; "
                "quote the draft again.",
                "quote_reference",
            )
        service = SERVICE_BY_CODE[quote.service_code]
        verification = draft.address_verification.status
        if verification == "failed":
            return _err(
                "address_verification_failed",
                f"Draft {draft.draft_reference} has a failed address verification.",
                "draft_reference",
            )
        if verification == "unverified" and not service["accepts_unverified_address"]:
            return _err(
                "service_requires_verified_address",
                f"{service['service_name']} requires a verified or corrected address.",
                "quote_reference",
            )
        violation = self._limit_violation(draft, service)
        if violation is not None:
            return _err(
                "parcel_over_service_limits",
                f"The parcel exceeds the {service['service_name']} limit "
                f"({violation['reason_code']}).",
                "quote_reference",
            )
        return None

    def _buy_label(
        self, draft: ParcelDraft, quote: Quote, label_format: str, correction: Optional[str]
    ) -> dict:
        now = self._now_iso()
        if draft.shipment_reference is None:
            reference = self._next_reference("shipment_seq", "LH", self.config.shipments)
            draft.shipment_reference = reference
        shipment_reference = draft.shipment_reference
        shipment = self.config.shipments.get(shipment_reference)
        if shipment is None:
            shipment = Shipment(
                shipment_reference=shipment_reference,
                draft_reference=draft.draft_reference,
                order_reference=draft.order_reference,
                seller_name=draft.seller_name,
                status="labeled",
                active_label_version=None,
                tracking_number=None,
                label_versions=[],
                created_at=now,
                updated_at=now,
            )
            self.config.shipments[shipment_reference] = shipment
        version = (max(shipment.label_versions) + 1) if shipment.label_versions else 1
        previous = max(shipment.label_versions) if shipment.label_versions else None
        service = SERVICE_BY_CODE[quote.service_code]
        tracking = self._tracking_number(shipment_reference, version, service["carrier"])
        extension = label_format.lower()
        file_reference = f"shop://labels/{shipment_reference}-v{version}.{extension}"
        checksum = _sha256(
            "|".join(
                [
                    shipment_reference,
                    str(version),
                    tracking,
                    quote.quote_reference,
                    quote.amount_usd,
                    quote.service_code,
                    now,
                ]
            )
        )
        label = LabelVersion(
            shipment_reference=shipment_reference,
            version=version,
            draft_reference=draft.draft_reference,
            draft_revision=draft.revision,
            tracking_number=tracking,
            carrier=service["carrier"],
            service_code=quote.service_code,
            quote_reference=quote.quote_reference,
            quoted_amount_usd=quote.amount_usd,
            label_facts=LabelFacts(
                recipient_name=self._priced_address(draft).name,
                recipient_address=self._priced_address(draft),
                declared_contents=draft.declared_contents,
                weight_lb=draft.weight_lb,
                dimensions_in=draft.dimensions_in,
                packaging_code=draft.packaging_code,
                billable_weight_lb=quote.billable_weight_lb,
            ),
            label_artifact=LabelArtifact(
                format=label_format,
                size="4x6",
                file_reference=file_reference,
                sha256=checksum,
                printed_at=now,
            ),
            supersedes_version=previous,
            correction_reason_code=correction if previous is not None else None,
            void=VoidBlock(),
            printed_at=now,
        )
        self.config.label_versions[f"{shipment_reference}:v{version}"] = label
        shipment.label_versions = sorted(shipment.label_versions + [version])
        shipment.updated_at = now
        self._sync_shipment(shipment)
        quote.status = "used"
        draft.status = "labeled"
        draft.updated_at = now
        response = self._shipment_core(shipment)
        response["label_versions"] = list(shipment.label_versions)
        response["label_version"] = self._version(label, shipment.active_label_version == version)
        response["draft_status"] = draft.status
        response["quote_status"] = quote.status
        return response

    def _label_format_arg(self, label_format: Optional[str]) -> tuple:
        if label_format is None:
            return "PDF", None
        if not isinstance(label_format, str) or label_format not in ("PDF", "PNG", "ZPL"):
            return None, _err(
                "validation_error",
                f"Unknown label_format: {label_format}. Accepted values are PDF, PNG, ZPL.",
                "label_format",
            )
        return label_format, None

    @tool
    def print_label(
        self,
        draft_reference: str,
        quote_reference: str,
        label_format: Optional[Literal["PDF", "PNG", "ZPL"]] = None,
    ) -> dict:
        """Buys postage from an active quote and prints the case's first label.

        Issues the shop shipment reference and records the carrier-assigned tracking
        number on an immutable label version. Refuses a labeled draft, a quote that is
        not active, expired, from another revision or priced from different parcel facts,
        an address that failed verification (or is unverified for a service that requires
        verification), and a parcel over the service's limits.

        Args:
            draft_reference: Quoted draft to label, e.g. DR-000001.
            quote_reference: The active quote to buy, e.g. QT-000001.
            label_format: Artifact format PDF | PNG | ZPL; default PDF. Size is 4x6.

        Returns:
            The shipment with shipment_reference, status, active_label_version and
            tracking_number plus label_version (frozen label_facts and artifact),
            draft_status and quote_status.
        """
        if not isinstance(draft_reference, str) or not draft_reference.strip():
            return _err(
                "validation_error", "draft_reference must be a non-blank string.",
                "draft_reference",
            )
        draft = self.config.drafts.get(draft_reference)
        if draft is None:
            return _err("not_found", f"No parcel draft {draft_reference}.", "draft_reference")
        if not isinstance(quote_reference, str) or not quote_reference.strip():
            return _err(
                "validation_error", "quote_reference must be a non-blank string.",
                "quote_reference",
            )
        quote = self.config.quotes.get(quote_reference)
        if quote is None:
            return _err("not_found", f"No quote {quote_reference}.", "quote_reference")
        label_format, error = self._label_format_arg(label_format)
        if error is not None:
            return error
        if draft.shipment_reference is not None:
            return _err(
                "draft_locked",
                f"Draft {draft_reference} already carries shipment "
                f"{draft.shipment_reference}; print a replacement with reprint_label.",
                "draft_reference",
            )
        if draft.status != "quoted":
            return _err(
                "draft_locked" if draft.status == "discarded" else "quote_required",
                f"Draft {draft_reference} is {draft.status}; price it with quote_shipment "
                "before printing.",
                "draft_reference",
            )
        error = self._quote_check(draft, quote)
        if error is not None:
            return error
        return self._buy_label(draft, quote, label_format, None)

    @tool
    def reprint_label(
        self,
        draft_reference: str,
        quote_reference: str,
        label_format: Optional[Literal["PDF", "PNG", "ZPL"]] = None,
    ) -> dict:
        """Prints a replacement label version under the same shop shipment reference.

        Requires a reopened, re-quoted draft whose latest label version is already
        submitted for void or voided; the new version gets a new carrier tracking number
        and cites the version it replaces, while earlier versions stay readable.

        Args:
            draft_reference: Reopened and re-quoted draft, e.g. DR-000001.
            quote_reference: Active quote for the draft's current revision.
            label_format: Artifact format PDF | PNG | ZPL; default PDF. Size is 4x6.

        Returns:
            The shipment with the new active_label_version and tracking_number, the full
            label_versions list and the new label_version record; a label still in force
            is refused with error code void_required.
        """
        if not isinstance(draft_reference, str) or not draft_reference.strip():
            return _err(
                "validation_error", "draft_reference must be a non-blank string.",
                "draft_reference",
            )
        draft = self.config.drafts.get(draft_reference)
        if draft is None:
            return _err("not_found", f"No parcel draft {draft_reference}.", "draft_reference")
        if not isinstance(quote_reference, str) or not quote_reference.strip():
            return _err(
                "validation_error", "quote_reference must be a non-blank string.",
                "quote_reference",
            )
        quote = self.config.quotes.get(quote_reference)
        if quote is None:
            return _err("not_found", f"No quote {quote_reference}.", "quote_reference")
        label_format, error = self._label_format_arg(label_format)
        if error is not None:
            return error
        if draft.shipment_reference is None:
            return _err(
                "no_shipment",
                f"Draft {draft_reference} has no printed label; use print_label first.",
                "draft_reference",
            )
        shipment = self.config.shipments.get(draft.shipment_reference)
        if shipment is None:
            return _err(
                "not_found",
                f"No shipment {draft.shipment_reference}.",
                "shipment_reference",
            )
        if draft.status != "quoted" or draft.revision < 2:
            return _err(
                "revision_required",
                f"Draft {draft_reference} must be reopened with revise_parcel_draft and "
                "re-quoted before a replacement label can print.",
                "draft_reference",
            )
        latest = self._latest_version(shipment)
        if latest is None or latest.void.status not in ("submitted", "voided"):
            return _err(
                "void_required",
                f"The latest label version of {draft.shipment_reference} is still in force; "
                "void it before printing a replacement.",
                "draft_reference",
            )
        error = self._quote_check(draft, quote)
        if error is not None:
            return error
        correction = draft.revisions[-1].correction_reason_code if draft.revisions else None
        return self._buy_label(draft, quote, label_format, correction)

    # ---------------------------------------------------------------- void and correction
    @tool
    def void_label(
        self,
        shipment_reference: str,
        version: int,
        reason_code: Literal[
            "WRONG_WEIGHT",
            "WRONG_DIMENSIONS",
            "WRONG_ADDRESS",
            "WRONG_SERVICE",
            "DUPLICATE_LABEL",
            "LABEL_UNUSABLE",
            "OTHER",
        ],
        reason_note: Optional[str] = None,
    ) -> dict:
        """Submits the carrier void request for a printed label version.

        Starts the correction path while leaving the printed version and its tracking
        number readable. Only a version whose void status is none or rejected, and which
        has no later version printed under the shipment, can be submitted.

        Args:
            shipment_reference: Shop shipment reference, e.g. LH-000001.
            version: Label version number to void, e.g. 1.
            reason_code: WRONG_WEIGHT | WRONG_DIMENSIONS | WRONG_ADDRESS |
                WRONG_SERVICE | DUPLICATE_LABEL | LABEL_UNUSABLE | OTHER.
            reason_note: Free-text detail; required when reason_code is OTHER.

        Returns:
            The shipment's reference, status, active_label_version and tracking_number
            plus the label version with its void block showing status submitted and the
            requested_at instant.
        """
        if not isinstance(shipment_reference, str) or not shipment_reference.strip():
            return _err(
                "validation_error", "shipment_reference must be a non-blank string.",
                "shipment_reference",
            )
        shipment = self.config.shipments.get(shipment_reference)
        if shipment is None:
            return _err(
                "not_found", f"No shipment {shipment_reference}.", "shipment_reference"
            )
        if isinstance(version, bool) or not isinstance(version, int):
            return _err("validation_error", "version must be an integer.", "version")
        label = self._version_at(shipment_reference, version)
        if label is None:
            return _err(
                "not_found",
                f"Shipment {shipment_reference} has no version {version}.",
                "version",
            )
        if not isinstance(reason_code, str) or reason_code not in VOID_REASON_CODES:
            return _err(
                "validation_error",
                f"Unknown reason_code: {reason_code}. Accepted values are "
                + ", ".join(VOID_REASON_CODES)
                + ".",
                "reason_code",
            )
        note = None
        if reason_note is not None:
            if not isinstance(reason_note, str):
                return _err(
                    "validation_error", "reason_note must be a string.", "reason_note"
                )
            note = reason_note
        if reason_code == "OTHER" and (note is None or not note.strip()):
            return _err(
                "validation_error",
                "reason_note is required when reason_code is OTHER.",
                "reason_note",
            )
        if label.void.status not in ("none", "rejected"):
            return _err(
                "void_not_allowed",
                f"Version {version} of {shipment_reference} already has a void outcome of "
                f"{label.void.status}.",
                "version",
            )
        if any(number > version for number in shipment.label_versions):
            return _err(
                "void_not_allowed",
                f"Version {version} of {shipment_reference} is already superseded by a "
                "later version.",
                "version",
            )
        now = self._now_iso()
        label.void = VoidBlock(
            status="submitted",
            reason_code=reason_code,
            reason_note=note,
            carrier_reference=label.void.carrier_reference,
            outcome_reason_code=None,
            requested_at=now,
            resolved_at=None,
        )
        shipment.updated_at = now
        self._sync_shipment(shipment)
        return {
            "shipment_reference": shipment.shipment_reference,
            "shipment_status": shipment.status,
            "active_label_version": shipment.active_label_version,
            "tracking_number": shipment.tracking_number,
            "label_version": self._version(
                label, shipment.active_label_version == label.version
            ),
        }

    @tool
    def record_void_outcome(
        self,
        shipment_reference: str,
        version: int,
        outcome: Literal["voided", "rejected"],
        carrier_reference: Optional[str] = None,
        reason_code: Optional[
            Literal["REJECTED_BY_CARRIER", "REFUND_WINDOW_CLOSED", "LABEL_IN_USE"]
        ] = None,
    ) -> dict:
        """Records the carrier's answer to a submitted void request.

        A voided answer retires that version; a rejected answer leaves it in force. Only
        the highest printed version may be resolved, and only while its void request is
        submitted; the outcome is terminal for that version.

        Args:
            shipment_reference: Shop shipment reference, e.g. LH-000001.
            version: Label version whose submitted void is being resolved.
            outcome: voided | rejected.
            carrier_reference: The carrier's void confirmation code; required when the
                outcome is voided.
            reason_code: For outcome rejected: REJECTED_BY_CARRIER |
                REFUND_WINDOW_CLOSED | LABEL_IN_USE; ignored for voided.

        Returns:
            The shipment's reference, status, active_label_version and tracking_number
            (null when voided) plus the resolved label version and its void block.
        """
        if not isinstance(shipment_reference, str) or not shipment_reference.strip():
            return _err(
                "validation_error", "shipment_reference must be a non-blank string.",
                "shipment_reference",
            )
        shipment = self.config.shipments.get(shipment_reference)
        if shipment is None:
            return _err(
                "not_found", f"No shipment {shipment_reference}.", "shipment_reference"
            )
        if isinstance(version, bool) or not isinstance(version, int):
            return _err("validation_error", "version must be an integer.", "version")
        label = self._version_at(shipment_reference, version)
        if label is None:
            return _err(
                "not_found",
                f"Shipment {shipment_reference} has no version {version}.",
                "version",
            )
        if not isinstance(outcome, str) or outcome not in ("voided", "rejected"):
            return _err(
                "validation_error", "outcome must be voided or rejected.", "outcome"
            )
        if label.void.status != "submitted":
            return _err(
                "void_not_submitted",
                f"Version {version} of {shipment_reference} has no submitted void "
                f"request (status {label.void.status}).",
                "version",
            )
        if any(number > version for number in shipment.label_versions):
            return _err(
                "void_not_allowed",
                f"Version {version} of {shipment_reference} is superseded by a later "
                "printed version; only the highest version can be resolved.",
                "version",
            )
        accepted = ("REJECTED_BY_CARRIER", "REFUND_WINDOW_CLOSED", "LABEL_IN_USE")
        if reason_code is not None and (
            not isinstance(reason_code, str) or reason_code not in accepted
        ):
            return _err(
                "validation_error",
                "reason_code must be one of " + ", ".join(accepted) + ".",
                "reason_code",
            )
        if outcome == "voided":
            if not isinstance(carrier_reference, str) or not carrier_reference.strip():
                return _err(
                    "validation_error",
                    "carrier_reference is required when outcome is voided.",
                    "carrier_reference",
                )
            label.void.carrier_reference = carrier_reference
            label.void.outcome_reason_code = None
        else:
            if reason_code is None:
                return _err(
                    "validation_error",
                    "reason_code is required when outcome is rejected: "
                    + ", ".join(accepted)
                    + ".",
                    "reason_code",
                )
            label.void.outcome_reason_code = reason_code
        now = self._now_iso()
        label.void.status = outcome
        label.void.resolved_at = now
        shipment.updated_at = now
        self._sync_shipment(shipment)
        return {
            "shipment_reference": shipment.shipment_reference,
            "shipment_status": shipment.status,
            "active_label_version": shipment.active_label_version,
            "tracking_number": shipment.tracking_number,
            "label_version": self._version(
                label, shipment.active_label_version == label.version
            ),
        }

    @tool
    def revise_parcel_draft(
        self,
        draft_reference: str,
        correction_reason_code: Literal[
            "WRONG_WEIGHT",
            "WRONG_DIMENSIONS",
            "WRONG_ADDRESS",
            "WRONG_SERVICE",
            "DUPLICATE_LABEL",
            "LABEL_UNUSABLE",
            "OTHER",
        ],
        reason_note: Optional[str] = None,
    ) -> dict:
        """Reopens a labelled case whose latest label is submitted for void or voided.

        Sets the draft back to draft, increments its revision, records the correction
        reason and clears address verification so the new facts must be re-verified. The
        shipment reference and every earlier label version stay unchanged.

        Args:
            draft_reference: Labelled draft to reopen, e.g. DR-000001.
            correction_reason_code: Why the printed label is being replaced.
            reason_note: Free-text detail; required when correction_reason_code is OTHER.

        Returns:
            The reopened draft with its new revision, revision history and unchanged
            shipment_reference, ready for update_parcel_draft and quote_shipment.
        """
        if not isinstance(draft_reference, str) or not draft_reference.strip():
            return _err(
                "validation_error", "draft_reference must be a non-blank string.",
                "draft_reference",
            )
        draft = self.config.drafts.get(draft_reference)
        if draft is None:
            return _err("not_found", f"No parcel draft {draft_reference}.", "draft_reference")
        if not isinstance(correction_reason_code, str) or correction_reason_code not in VOID_REASON_CODES:
            return _err(
                "validation_error",
                f"Unknown correction_reason_code: {correction_reason_code}. Accepted values "
                "are " + ", ".join(VOID_REASON_CODES) + ".",
                "correction_reason_code",
            )
        note = None
        if reason_note is not None:
            if not isinstance(reason_note, str):
                return _err(
                    "validation_error", "reason_note must be a string.", "reason_note"
                )
            note = reason_note
        if correction_reason_code == "OTHER" and (note is None or not note.strip()):
            return _err(
                "validation_error",
                "reason_note is required when correction_reason_code is OTHER.",
                "reason_note",
            )
        if draft.status != "labeled" or draft.shipment_reference is None:
            return _err(
                "revision_not_allowed",
                f"Draft {draft_reference} is {draft.status}; only a labelled draft can be "
                "reopened.",
                "draft_reference",
            )
        shipment = self.config.shipments.get(draft.shipment_reference)
        latest = self._latest_version(shipment) if shipment is not None else None
        if latest is None or latest.void.status not in ("submitted", "voided"):
            return _err(
                "revision_not_allowed",
                f"The latest label version of {draft.shipment_reference} is still in force; "
                "void it before revising.",
                "draft_reference",
            )
        now = self._now_iso()
        self._supersede_active_quotes(draft)
        draft.status = "draft"
        draft.revision += 1
        draft.address_verification = AddressVerification()
        draft.revisions = draft.revisions + [
            RevisionEntry(
                revision=draft.revision,
                correction_reason_code=correction_reason_code,
                reason_note=note,
                revised_at=now,
            )
        ]
        draft.updated_at = now
        return self._draft(draft)

    # ---------------------------------------------------------------- shipment reads
    @tool
    def list_shipments(
        self,
        order_reference: Optional[str] = None,
        tracking_number: Optional[str] = None,
        recipient_name: Optional[str] = None,
        status: Optional[Literal["labeled", "voided"]] = None,
        printed_from: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        printed_to: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """Lists labelled cases newest first, filtered by order, tracking or recipient.

        Args:
            order_reference: Exact seller order citation, e.g. FC-2291.
            tracking_number: Exact carrier tracking number from any printed version.
            recipient_name: Case-insensitive substring of the printed recipient name.
            status: labeled | voided.
            printed_from: Inclusive lower bound on the first label's printed_at, ISO-8601
                date-time.
            printed_to: Inclusive upper bound on the first label's printed_at, ISO-8601
                date-time.
            page: 1-based page number; default 1.
            per_page: Rows per page; default 20, maximum 100.

        Returns:
            items[] with shipment_reference, order_reference, seller_name, status,
            active_label_version, active tracking_number, version_count and first
            printed_at, plus page, per_page and total.
        """
        if status is not None and (
            not isinstance(status, str) or status not in ("labeled", "voided")
        ):
            return _err(
                "validation_error",
                f"Unknown status: {status}. Accepted values are labeled, voided.",
                "status",
            )
        page_args, error = self._page_args(page, per_page)
        if error is not None:
            return error
        page_number, size = page_args
        lower = None
        if printed_from is not None:
            if not isinstance(printed_from, str):
                return _err(
                    "validation_error", "printed_from must be an ISO-8601 string.",
                    "printed_from",
                )
            try:
                lower = _parse_instant(printed_from)
            except ValueError:
                return _err(
                    "validation_error", "printed_from must be an ISO-8601 date-time.",
                    "printed_from",
                )
        upper = None
        if printed_to is not None:
            if not isinstance(printed_to, str):
                return _err(
                    "validation_error", "printed_to must be an ISO-8601 string.",
                    "printed_to",
                )
            try:
                upper = _parse_instant(printed_to)
            except ValueError:
                return _err(
                    "validation_error", "printed_to must be an ISO-8601 date-time.",
                    "printed_to",
                )
        rows = []
        for shipment in sorted(
            self.config.shipments.values(),
            key=lambda item: item.shipment_reference,
            reverse=True,
        ):
            if order_reference is not None and shipment.order_reference != order_reference:
                continue
            if status is not None and shipment.status != status:
                continue
            versions = [
                self._version_at(shipment.shipment_reference, number)
                for number in shipment.label_versions
            ]
            versions = [item for item in versions if item is not None]
            if not versions:
                continue
            if tracking_number is not None:
                if not any(item.tracking_number == tracking_number for item in versions):
                    continue
            if recipient_name is not None:
                needle = recipient_name.strip().lower()
                if not any(
                    needle in item.label_facts.recipient_name.lower() for item in versions
                ):
                    continue
            first = _parse_instant(versions[0].printed_at)
            if lower is not None and first < lower:
                continue
            if upper is not None and first > upper:
                continue
            rows.append(
                {
                    "shipment_reference": shipment.shipment_reference,
                    "order_reference": shipment.order_reference,
                    "seller_name": shipment.seller_name,
                    "status": shipment.status,
                    "active_label_version": shipment.active_label_version,
                    "tracking_number": shipment.tracking_number,
                    "version_count": len(versions),
                    "first_printed_at": versions[0].printed_at,
                    "updated_at": shipment.updated_at,
                }
            )
        start = (page_number - 1) * size
        return {
            "items": rows[start : start + size],
            "page": page_number,
            "per_page": size,
            "total": len(rows),
        }

    @tool
    def get_shipment(self, shipment_reference: str) -> dict:
        """Reads one labelled case by its shop shipment reference.

        Resolves the reference to the active label's tracking number, carrier, service,
        quoted USD amount, declared contents, printed artifact and the ordered
        version/void history, so a downstream member can act without a tracking number.

        Args:
            shipment_reference: Shop shipment reference, e.g. LH-000001, from print_label,
                list_shipments or the counter receipt.

        Returns:
            The shipment with status, active_label_version, active tracking_number (null
            when voided) and label_versions[] each with label_facts, label_artifact, void
            block and is_active.
        """
        if not isinstance(shipment_reference, str) or not shipment_reference.strip():
            return _err(
                "validation_error", "shipment_reference must be a non-blank string.",
                "shipment_reference",
            )
        shipment = self.config.shipments.get(shipment_reference)
        if shipment is None:
            return _err(
                "not_found", f"No shipment {shipment_reference}.", "shipment_reference"
            )
        response = self._shipment_core(shipment)
        response["draft_reference"] = shipment.draft_reference
        response["label_versions"] = [
            self._version(item, shipment.active_label_version == item.version)
            for item in (
                self._version_at(shipment.shipment_reference, number)
                for number in sorted(shipment.label_versions)
            )
            if item is not None
        ]
        return response

    @tool
    def list_label_versions(self, shipment_reference: str, version: Optional[int] = None) -> dict:
        """Reads every printed label version under one shipment reference.

        Args:
            shipment_reference: Shop shipment reference, e.g. LH-000001.
            version: Optional single version number to read, e.g. 1; omit for all.

        Returns:
            shipment_reference, versions[] ordered ascending with frozen label facts,
            artifact, is_active and void outcome, and total; an unknown version is
            refused with error code not_found.
        """
        if not isinstance(shipment_reference, str) or not shipment_reference.strip():
            return _err(
                "validation_error", "shipment_reference must be a non-blank string.",
                "shipment_reference",
            )
        shipment = self.config.shipments.get(shipment_reference)
        if shipment is None:
            return _err(
                "not_found", f"No shipment {shipment_reference}.", "shipment_reference"
            )
        if version is not None:
            if isinstance(version, bool) or not isinstance(version, int):
                return _err("validation_error", "version must be an integer.", "version")
            single = self._version_at(shipment_reference, version)
            if single is None:
                return _err(
                    "not_found",
                    f"Shipment {shipment_reference} has no version {version}.",
                    "version",
                )
            return {
                "shipment_reference": shipment_reference,
                "versions": [
                    self._version(single, shipment.active_label_version == version)
                ],
                "total": 1,
            }
        versions = [
            self._version(item, shipment.active_label_version == item.version)
            for item in (
                self._version_at(shipment_reference, number)
                for number in sorted(shipment.label_versions)
            )
            if item is not None
        ]
        return {
            "shipment_reference": shipment_reference,
            "versions": versions,
            "total": len(versions),
        }


LIMIT_HOURS = LIMITS_REF["quote_lifetime_hours"]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring beyond host path permissions."""
    drafts = after.get("drafts", {}) or {}
    quotes = after.get("quotes", {}) or {}
    shipments = after.get("shipments", {}) or {}
    versions = after.get("label_versions", {}) or {}

    for key, draft in drafts.items():
        if draft.get("draft_reference") != key:
            raise ValueError(
                f"draft {key}: field 'draft_reference' must equal its key {key!r}; "
                f"accepted values are the draft reference itself."
            )
        for quote_ref in draft.get("quotes", []) or []:
            quote = quotes.get(quote_ref)
            if quote is None:
                raise ValueError(
                    f"draft {key}: field 'quotes' cites unknown quote {quote_ref!r}; "
                    f"accepted values are keys of /quotes."
                )
            if quote.get("draft_reference") != key:
                raise ValueError(
                    f"quote {quote_ref}: field 'draft_reference' is "
                    f"{quote.get('draft_reference')!r} but the draft citing it is {key!r}."
                )
        shipment_ref = draft.get("shipment_reference")
        if shipment_ref is not None and shipment_ref not in shipments:
            raise ValueError(
                f"draft {key}: field 'shipment_reference' cites unknown shipment "
                f"{shipment_ref!r}; accepted values are keys of /shipments."
            )

    for key, quote in quotes.items():
        if quote.get("quote_reference") != key:
            raise ValueError(
                f"quote {key}: field 'quote_reference' must equal its key {key!r}."
            )
        if quote.get("draft_reference") not in drafts:
            raise ValueError(
                f"quote {key}: field 'draft_reference' cites unknown draft "
                f"{quote.get('draft_reference')!r}."
            )
        snapshot = quote.get("priced_snapshot") or {}
        if snapshot.get("service_code") != quote.get("service_code"):
            raise ValueError(
                f"quote {key}: field 'priced_snapshot.service_code' "
                f"{snapshot.get('service_code')!r} must equal 'service_code' "
                f"{quote.get('service_code')!r}."
            )

    for key, shipment in shipments.items():
        if shipment.get("shipment_reference") != key:
            raise ValueError(
                f"shipment {key}: field 'shipment_reference' must equal its key {key!r}."
            )
        if shipment.get("draft_reference") not in drafts:
            raise ValueError(
                f"shipment {key}: field 'draft_reference' cites unknown draft "
                f"{shipment.get('draft_reference')!r}."
            )
        listed = list(shipment.get("label_versions", []) or [])
        for number in listed:
            version_key = f"{key}:v{number}"
            if version_key not in versions:
                raise ValueError(
                    f"shipment {key}: field 'label_versions' lists version {number} but "
                    f"/label_versions has no {version_key!r}."
                )
        active = shipment.get("active_label_version")
        if active is not None and active not in listed:
            raise ValueError(
                f"shipment {key}: field 'active_label_version' is {active} but "
                f"'label_versions' lists {listed}."
            )

    for key, version in versions.items():
        shipment_ref = version.get("shipment_reference")
        if shipment_ref not in shipments:
            raise ValueError(
                f"label version {key}: field 'shipment_reference' cites unknown shipment "
                f"{shipment_ref!r}."
            )
        expected_key = f"{shipment_ref}:v{version.get('version')}"
        if key != expected_key:
            raise ValueError(
                f"label version {key}: key must be {expected_key!r} for shipment "
                f"{shipment_ref!r} version {version.get('version')}."
            )
        if version.get("tracking_number") == shipment_ref:
            raise ValueError(
                f"label version {key}: field 'tracking_number' must not equal the shop "
                f"shipment reference {shipment_ref!r}."
            )
        if version.get("draft_reference") not in drafts:
            raise ValueError(
                f"label version {key}: field 'draft_reference' cites unknown draft "
                f"{version.get('draft_reference')!r}."
            )
        if version.get("quote_reference") not in quotes:
            raise ValueError(
                f"label version {key}: field 'quote_reference' cites unknown quote "
                f"{version.get('quote_reference')!r}."
            )

    if mode == "advance":
        before_versions = before.get("label_versions", {}) or {}
        for key, version in before_versions.items():
            if key not in versions:
                raise ValueError(
                    f"label version {key}: printed label versions cannot be removed."
                )
            now_version = versions[key]
            for field in (
                "tracking_number", "version", "shipment_reference", "label_facts",
                "label_artifact", "quoted_amount_usd", "quote_reference",
                "draft_revision", "service_code", "carrier", "printed_at",
            ):
                if now_version.get(field) != version.get(field):
                    raise ValueError(
                        f"label version {key}: field {field!r} is immutable once printed; "
                        f"was {version.get(field)!r}, attempted {now_version.get(field)!r}."
                    )


TOOL_CLASS = ParcelCounter

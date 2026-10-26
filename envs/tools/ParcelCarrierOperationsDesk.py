from typing import Dict, List, Optional
from datetime import datetime, timedelta, timezone
import re

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ============================================================================
# Shared helpers
# ============================================================================

def _parse_iso(v: str) -> datetime:
    """Parse ISO 8601 (any offset, fractional seconds, or date-only) to a naive UTC datetime."""
    dt = datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _iso(dt: datetime) -> str:
    """Render a naive/simple UTC datetime as ISO 8601."""
    return dt.strftime("%Y-%m-%dT%H:%M:%S") + "Z"


def _iso_ms(dt: datetime) -> str:
    """Render with millisecond precision timestamp suffix .000Z."""
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _date_iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d") + "T00:00:00Z"


# ============================================================================
# Database Schema
# ============================================================================

class PolicyWindows(BaseModel):
    """The desk's named policy obligations every derived deadline reads."""
    claim_filing_days: int = Field(default=270, ge=0, description="Days from delivery to file a claim")
    pickup_cutoff_local_time: str = Field(default="15:00", description="Carrier pickup cutoff as local HH:MM")
    carrier_investigation_days: int = Field(default=30, ge=0, description="Days the carrier has to respond to a claim")
    delivery_exception_grace_hours: int = Field(default=24, ge=0, description="Grace hours past EDD before a guarantee breach")


class Address(BaseModel):
    """A postal address record."""
    name: str = Field(default="", description="Recipient/location name")
    street_line1: str = Field(default="", description="First street line")
    street_line2: str = Field(default="", description="Second street line (optional)")
    city_locality: str = Field(default="", description="City or locality")
    state_province: str = Field(default="", description="State or province")
    postal_code: str = Field(default="", description="Postal code")
    country_code: str = Field(default="US", description="Country code")


class Money(BaseModel):
    """A decimal amount denominated in a currency."""
    amount: float = Field(default=0.0, ge=0, description="Monetary amount")
    currency: str = Field(default="usd", description="Currency code")


class Weight(BaseModel):
    """Weight of a package."""
    value: float = Field(default=0.0, ge=0, description="Weight value")
    unit: str = Field(default="pound", description="pound|kilogram")


class Dimensions(BaseModel):
    """Box dimensions of a package."""
    unit: str = Field(default="inch", description="inch|centimeter")
    length: float = Field(default=0.0, ge=0, description="Length")
    width: float = Field(default=0.0, ge=0, description="Width")
    height: float = Field(default=0.0, ge=0, description="Height")


class LabelMessages(BaseModel):
    """Optional label messages (reference1 doubles as the tracking reference)."""
    reference1: str = Field(default="", description="Package tracking reference")


class Package(BaseModel):
    """One box/sku within a Shipment."""
    package_id: str = Field(default="", description="Unique package identifier (pck_...)")
    weight: Weight = Field(default=Weight(), description="Package weight")
    dimensions: Dimensions = Field(default=Dimensions(), description="Package dimensions")
    package_code: str = Field(default="package", description="Packaging code from reference table")
    label_messages: Optional[LabelMessages] = Field(default=None, description="Optional label messages")
    insured_value: Optional[Money] = Field(default=None, description="Optional insured value")


class CustomsItem(BaseModel):
    """One line item in an international customs declaration."""
    customs_item_type: str = Field(default="merchandise", description="Customs item type")
    description: str = Field(default="", description="Item description")
    quantity: int = Field(default=1, ge=0, description="Quantity")
    value: Money = Field(default=Money(), description="Item value")
    weight: Weight = Field(default=Weight(), description="Item weight")


class Customs(BaseModel):
    """Customs declaration for an international shipment."""
    customs_items: List[CustomsItem] = Field(default=[], description="Customs line items")


class Warehouse(BaseModel):
    """An origin location a Shipment may ship from."""
    warehouse_id: str = Field(default="", description="Unique warehouse identifier (whs_...)")
    name: str = Field(default="", description="Display name")
    code: str = Field(default="", description="Short internal code")
    address: Address = Field(default=Address(), description="Warehouse address")
    created_at: str = Field(default="", description="ISO 8601 UTC creation timestamp")
    modified_at: str = Field(default="", description="ISO 8601 UTC last-modified timestamp")


class Shipment(BaseModel):
    """The central mutable consignment under construction."""
    shipment_id: str = Field(default="", description="Unique shipment identifier (se-...)")
    name: str = Field(default="", description="Optional order reference name")
    carrier_id: str = Field(default="", description="Selected carrier identifier (car_...)")
    service_code: str = Field(default="", description="Selected service code")
    ship_date: str = Field(default="", description="ISO 8601 ship date")
    ship_to: Address = Field(default=Address(), description="Destination address")
    ship_from: Address = Field(default=Address(), description="Origin address")
    warehouse_id: str = Field(default="", description="Ship-from warehouse reference (whs_...)")
    confirmed: bool = Field(default=False, description="True when ship_to is verified; label purchase blocked when false")
    packages: List[Package] = Field(default=[], description="Array of Package objects; at least one required")
    comparison_rate_type: str = Field(default="desktop", description="Rate comparison context")
    customs: Optional[Customs] = Field(default=None, description="Optional customs object for international shipments")
    return_to: Optional[Address] = Field(default=None, description="Optional return address")
    is_return: bool = Field(default=False, description="True for return shipments")
    label_id: str = Field(default="", description="Set when a label is purchased; guards re-purchase")
    created_at: str = Field(default="", description="ISO 8601 UTC creation timestamp")
    modified_at: str = Field(default="", description="ISO 8601 UTC last-modified timestamp")


class Rate(BaseModel):
    """A priced, service-qualified offer for one Shipment."""
    rate_id: str = Field(default="", description="Unique rate identifier (rat_...)")
    carrier_id: str = Field(default="", description="Carrier identifier (car_...)")
    carrier_code: str = Field(default="", description="Carrier code (ups, fedex, usps, ...)")
    service_code: str = Field(default="", description="Service code (e.g. ups_ground)")
    service_type: str = Field(default="", description="Service display type")
    shipping_amount: Money = Field(default=Money(), description="Total shipping cost")
    confirmation_amount: Optional[Money] = Field(default=None, description="Optional confirmation fee")
    insurance_amount: Optional[Money] = Field(default=None, description="Optional insurance cost")
    negotiated_rate: Optional[Money] = Field(default=None, description="Optional negotiated rate")
    tracking_required: bool = Field(default=True, description="True when tracking is mandatory")
    delivery_days: int = Field(default=1, ge=0, description="Transit days promised")
    delivery_date: str = Field(default="", description="Promised delivery date")
    guaranteed_service: bool = Field(default=False, description="True when the service carries a delivery guarantee")
    estimated_delivery_datetime: Dict[str, str] = Field(default={}, description="Object of date_time and type")
    ship_date: str = Field(default="", description="The shipment's ship date")
    warning_messages: List[str] = Field(default=[], description="Array of warning strings")


class LabelDownload(BaseModel):
    """Download links for a purchased shipping label."""
    href: str = Field(default="", description="Label resource URL")
    pdf: str = Field(default="", description="PDF download link")
    png: str = Field(default="", description="PNG download (data URI)")
    zpl: str = Field(default="", description="ZPL download link")


class TrackingEvent(BaseModel):
    """One immutable carrier tracking event."""
    event_id: str = Field(default="", description="Unique event identifier")
    carrier_status_code: str = Field(default="", description="Raw carrier status code")
    created_at: str = Field(default="", description="ISO 8601 created timestamp")
    occurred_at: str = Field(default="", description="ISO 8601 occurred timestamp")
    carrier_status_description: str = Field(default="", description="Raw carrier status text")
    status_description: str = Field(default="", description="Human-readable status")
    status_code: str = Field(default="", description="Two-letter tracking code")
    city_locality: str = Field(default="", description="City")
    state_province: str = Field(default="", description="State/province")
    postal_code: str = Field(default="", description="Postal code")
    country_code: str = Field(default="US", description="Country code")
    signer: Optional[str] = Field(default=None, description="Proof-of-delivery signature name")


class TrackingDetail(BaseModel):
    """The carrier tracking response for one tracking number."""
    tracking_number: str = Field(default="", description="The label's tracking number")
    status_code: str = Field(default="", description="Two-letter tracking code")
    status_description: str = Field(default="", description="Human-readable status")
    carrier_code: str = Field(default="", description="Carrier code")
    tracking_url: str = Field(default="", description="Carrier tracking URL")
    carrier_status_code: str = Field(default="", description="Raw carrier status code")
    carrier_status_description: str = Field(default="", description="Raw carrier status text")
    ship_date: str = Field(default="", description="ISO 8601 ship date")
    estimated_delivery_date: str = Field(default="", description="ISO 8601 estimated delivery date")
    actual_delivery_date: Optional[str] = Field(default=None, description="ISO 8601 actual delivery date when delivered")
    exception_description: Optional[str] = Field(default=None, description="Nullable exception detail")
    events: List[TrackingEvent] = Field(default=[], description="Array of TrackingEvent objects, newest first")


class Label(BaseModel):
    """The purchased shipping label."""
    label_id: str = Field(default="", description="Label identifier (lab_... / se-...)")
    status: str = Field(default="processing", description="processing|completed|error")
    shipment_id: str = Field(default="", description="The shipment this label belongs to")
    ship_date: str = Field(default="", description="ISO 8601 ship date")
    created_at: str = Field(default="", description="ISO 8601 UTC creation timestamp")
    shipment_cost: Money = Field(default=Money(), description="Money charged at purchase")
    insurance_cost: Money = Field(default=Money(), description="Insurance cost")
    tracking_number: str = Field(default="", description="Carrier tracking number")
    tracking_status: str = Field(default="unknown", description="unknown|in_transit|error|delivered")
    rate: Optional[Rate] = Field(default=None, description="The chosen rate snapshot")
    label_download: LabelDownload = Field(default=LabelDownload(), description="Download links")
    form_download: Optional[Dict[str, str]] = Field(default=None, description="Customs form download")
    is_return_label: bool = Field(default=False, description="True when this is a return label")
    return_label_id: str = Field(default="", description="Return label id set on a forward label")


class PickupLocation(BaseModel):
    """One location participating in a scheduled pickup."""
    pickup_location_id: str = Field(default="", description="Warehouse identifier")
    carrier: str = Field(default="", description="Carrier code")


class PickupWindow(BaseModel):
    """The carrier collection window for a pickup."""
    start_at: str = Field(default="", description="ISO 8601 window start")
    end_at: str = Field(default="", description="ISO 8601 window end")


class ScheduledPickup(BaseModel):
    """The carrier collection request for a batch of labels."""
    pickup_id: str = Field(default="", description="Unique pickup identifier (sch_...)")
    pickup_window: PickupWindow = Field(default=PickupWindow(), description="Collection window")
    carrier_id: str = Field(default="", description="Carrier performing the pickup")
    status: str = Field(default="scheduled", description="scheduled|confirmed|completed|canceled")
    confirmation_number: str = Field(default="", description="Carrier pickup reference")
    created_at: str = Field(default="", description="ISO 8601 UTC creation timestamp")
    pickup_locations: List[PickupLocation] = Field(default=[], description="Participating locations")
    label_ids: List[str] = Field(default=[], description="Labels collected by this pickup")


class Claim(BaseModel):
    """Loss/damage/recovery request against a delivered label."""
    claim_id: str = Field(default="", description="Unique claim identifier (clm_...)")
    status: str = Field(default="pending", description="pending|in_review|approved|rejected|settled")
    label_id: str = Field(default="", description="The delivered label being claimed against")
    shipment_id: str = Field(default="", description="The shipment the label belongs to")
    carrier_id: str = Field(default="", description="The carrier of the label")
    claim_amount: Money = Field(default=Money(), description="Money being claimed")
    claim_reason: str = Field(default="", description="From claim reasons table")
    description: str = Field(default="", description="Free-text description")
    supporting_documents: List[str] = Field(default=[], description="Document references")
    filed_at: str = Field(default="", description="ISO 8601 when the claim was filed")
    filed_by: str = Field(default="shipper", description="Always shipper")
    basis_delivery_date: str = Field(default="", description="Basis that starts the 270-day window")
    claim_due_at: str = Field(default="", description="basis_delivery_date + claim_filing_days")
    carrier_response_due_at: str = Field(default="", description="filed_at + carrier_investigation_days")
    responded_at: Optional[str] = Field(default=None, description="When the carrier decision was recorded")
    carrier_decision: Optional[str] = Field(default=None, description="investigating|approved|rejected|settled")
    payment_reference: Optional[str] = Field(default=None, description="Payment reference on settle")


class ReferenceItem(BaseModel):
    """One row in a reference table."""
    key: str = Field(default="", description="The table's primary key or first column")
    payload: Dict[str, object] = Field(default={}, description="All columns of the reference row")


class CarrierEvent(BaseModel):
    """Append-only internal ledger proving every state advance."""
    event_id: str = Field(default="", description="Unique event identifier")
    shipment_id: str = Field(default="", description="The shipment the event concerns")
    label_id: str = Field(default="", description="The label the event concerns, if any")
    type: str = Field(default="", description="shipment.created, label.purchased, tracking.delivered, ...")
    created_at: str = Field(default="", description="ISO 8601 event timestamp")
    payload_ref: str = Field(default="", description="Reference to the payload behind the event")


class DeskProfile(BaseModel):
    """Account-level seed carrying identity, policy windows, and the simulated clock."""
    account_id: str = Field(default="acc_opsdesk001", description="ShipEngine account id")
    organization_name: str = Field(default="Desk Logistics Co.", description="Owning shipper organization")
    default_carrier_id: str = Field(default="car_ups", description="Default connected carrier ID (car_...), used when carrier_id is omitted")
    home_warehouse_id: str = Field(default="whs_home_001", description="Default ship-from warehouse")
    base_currency: str = Field(default="usd", description="Default currency")
    policy_windows: PolicyWindows = Field(default=PolicyWindows(), description="Named policy obligations")


class MainModel(BaseModel):
    """Top-level model holding the complete parcel carrier operations desk state."""
    current_time: str = Field(default="2026-02-15T14:30:00Z", description="Current time (ISO 8601 UTC); runtime advances it")
    profile: DeskProfile = Field(default=DeskProfile(), description="Account-level seed")
    warehouses: Dict[str, Warehouse] = Field(default={}, description="Warehouses keyed by warehouse_id")
    shipments: Dict[str, Shipment] = Field(default={}, description="Shipments keyed by shipment_id")
    packages: Dict[str, Package] = Field(default={}, description="Packages keyed by package_id")
    labels: Dict[str, Label] = Field(default={}, description="Labels keyed by label_id")
    tracking_counts: Dict[str, int] = Field(default={}, description="Per-label tracking pull counter to advance deterministic events")
    pickups: Dict[str, ScheduledPickup] = Field(default={}, description="Scheduled pickups keyed by pickup_id")
    claims: Dict[str, Claim] = Field(default={}, description="Claims keyed by claim_id")
    ledger: List[CarrierEvent] = Field(default=[], description="Append-only CarrierEvent ledger")
    # deterministic ID counters
    counters: Dict[str, int] = Field(default={}, description="ID allocator counters")


DATABASE_SCHEMA = [
    PolicyWindows, Address, Money, Weight, Dimensions, LabelMessages, Package,
    CustomsItem, Customs, Warehouse, Shipment, Rate, LabelDownload, TrackingEvent,
    TrackingDetail, Label, PickupLocation, PickupWindow, ScheduledPickup, Claim,
    ReferenceItem, CarrierEvent, DeskProfile, MainModel,
]


# ============================================================================
# Authoring policy
# ============================================================================
AUTHORING_POLICY = {
    "seed": ["/profile", "/warehouses", "/shipments", "/packages", "/labels",
             "/pickups", "/claims", "/ledger", "/tracking_counts", "/counters"],
    "advance": ["/current_time"],
    "protected": [],
    "collections": {
        "/warehouses": {"key": "warehouse_id"},
        "/shipments": {"key": "shipment_id"},
        "/packages": {"key": "package_id"},
        "/labels": {"key": "label_id"},
        "/pickups": {"key": "pickup_id"},
        "/claims": {"key": "claim_id"},
    },
}


def _get(d, path):
    """Resolve a dotted-ish JSON pointer path from a dict."""
    cur = d
    for seg in path.lstrip("/").split("/"):
        if seg == "":
            return cur
        if isinstance(cur, dict) and seg in cur:
            cur = cur[seg]
        elif isinstance(cur, list) and seg.isdigit() and int(seg) < len(cur):
            cur = cur[int(seg)]
        else:
            return None
    return cur


def _validate_coll(after, pointer, key):
    """Validate a dict collection: all keys match the key field value and keys are unique."""
    coll = _get(after, pointer)
    if coll is None:
        return
    for k, row in coll.items():
        if not isinstance(row, dict):
            raise ValueError(f"Collection {pointer} row {k} is not an object")
        if row.get(key) != k:
            raise ValueError(f"Collection {pointer} row key {k} does not match its {key} field ({row.get(key)!r})")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants across Seed/Advance edits."""
    # Collections integrity: keys match key field.
    _validate_coll(after, "/warehouses", "warehouse_id")
    _validate_coll(after, "/shipments", "shipment_id")
    _validate_coll(after, "/packages", "package_id")
    _validate_coll(after, "/labels", "label_id")
    _validate_coll(after, "/pickups", "pickup_id")
    _validate_coll(after, "/claims", "claim_id")

    # Every label's shipment must exist.
    labels = _get(after, "/labels") or {}
    shipments = _get(after, "/shipments") or {}
    carriers = {c["carrier_id"] for c in ParcelCarrierOperationsDesk.CARRIERS}
    for sid, shp in shipments.items():
        if shp.get("carrier_id") and shp["carrier_id"] not in carriers:
            raise ValueError(f"Shipment {sid} carrier_id {shp['carrier_id']!r} is not one of {sorted(carriers)}")
    for lid, lab in labels.items():
        if lab.get("shipment_id") and lab["shipment_id"] not in shipments:
            raise ValueError(f"Label {lid} references unknown shipment {lab['shipment_id']}")

    # A shipment's label_id must reference an existing label (if set).
    for sid, shp in shipments.items():
        if shp.get("label_id") and shp["label_id"] not in labels:
            raise ValueError(f"Shipment {sid} references unknown label {shp['label_id']}")

    # Label <-> shipment linkage must be bidirectional.
    for sid, shp in shipments.items():
        if shp.get("label_id"):
            linked = labels[shp["label_id"]]
            if linked.get("shipment_id") != sid:
                raise ValueError(f"Shipment {sid} label_id {shp['label_id']} has mismatched shipment {linked.get('shipment_id')}")

    # Claims reference existing delivered labels.
    claims = _get(after, "/claims") or {}
    for cid, clm in claims.items():
        if clm.get("label_id") and clm["label_id"] not in labels:
            raise ValueError(f"Claim {cid} references unknown label {clm['label_id']}")
        if clm.get("shipment_id") and clm["shipment_id"] not in shipments:
            raise ValueError(f"Claim {cid} references unknown shipment {clm['shipment_id']}")

    # Ledger events must reference existing payload entities.
    ledger = _get(after, "/ledger") or []
    for ev in ledger:
        if ev.get("shipment_id") and ev["shipment_id"] not in shipments:
            raise ValueError(f"Ledger event {ev.get('event_id')} references unknown shipment {ev['shipment_id']}")

    # Pickups reference existing labels and warehouses.
    pickups = _get(after, "/pickups") or {}
    warehouses = _get(after, "/warehouses") or {}
    for pid, pk in pickups.items():
        for loc in pk.get("pickup_locations") or []:
            if loc.get("pickup_location_id") and loc["pickup_location_id"] not in warehouses:
                raise ValueError(f"Pickup {pid} references unknown warehouse {loc['pickup_location_id']}")
        for lid in pk.get("label_ids") or []:
            if lid not in labels:
                raise ValueError(f"Pickup {pid} references unknown label {lid}")


# ============================================================================
# Environment Class
# ============================================================================

class ParcelCarrierOperationsDesk:
    """A single parcel carrier / 3PL operations desk."""

    _ID_PREFIXES = {
        "shipment": "se-", "package": "pck_", "rate": "rat_", "label": "lab_",
        "warehouse": "whs_", "pickup": "sch_", "claim": "clm_", "deadline": "dl_",
        "request": "prf_", "event": "evt_",
    }

    # Reference tables
    CARRIERS = [
        {"carrier_id": "car_ups", "carrier_code": "ups", "name": "United Parcel Service", "is_international": True},
        {"carrier_id": "car_fedex", "carrier_code": "fedex", "name": "FedEx", "is_international": True},
        {"carrier_id": "car_usps", "carrier_code": "usps", "name": "USPS", "is_international": False},
        {"carrier_id": "car_dhl", "carrier_code": "dhl_express", "name": "DHL Express", "is_international": True},
        {"carrier_id": "car_ontrac", "carrier_code": "ontrac", "name": "OnTrac", "is_international": False},
    ]

    SERVICES = [
        # carrier_code, service_code, service_type, guaranteed, delivery_days, is_international
        ("ups", "ups_ground", "Ground", False, "1-5", False),
        ("ups", "ups_2nd_day_air", "2nd Day Air", False, "2", False),
        ("ups", "ups_next_day_air", "Next Day Air", True, "1", False),
        ("ups", "ups_worldwide_saver", "Worldwide Saver", False, "1-3", True),
        ("fedex", "fedex_ground", "FedEx Ground", False, "1-7", False),
        ("fedex", "fedex_2day", "FedEx 2Day", False, "2", False),
        ("fedex", "fedex_priority_overnight", "Priority Overnight", True, "1", False),
        ("fedex", "fedex_international_economy", "International Economy", False, "2-5", True),
        ("usps", "usps_priority_mail", "Priority Mail", False, "2-4", False),
        ("usps", "usps_priority_mail_express", "Priority Mail Express", True, "1-2", False),
        ("usps", "usps_first_class_package_service", "First-Class Package Service", False, "2-5", False),
        ("dhl_express", "dhl_express_easy", "DHL Express Easy", True, "1-3", True),
        ("ontrac", "ontrac_ground", "Ground", False, "1-4", False),
        ("ontrac", "ontrac_2day", "2Day", True, "2", False),
    ]

    PACKAGING_CODES = [
        ("package", "Cardboard package"), ("tube", "Cylinder package"),
        ("pallet", "Pallets"), ("envelope", "Flat envelope"),
        ("small_box", "Small box"), ("medium_box", "Medium box"),
        ("large_box", "Large box"), ("custom", "Custom packaging"),
    ]

    WEIGHT_UNITS = [("pound", "Pound"), ("kilogram", "Kilogram")]
    DIMENSION_UNITS = [("inch", "Inch"), ("centimeter", "Centimeter")]
    ADDRESS_VALIDATION = [("verified", "Verified"), ("warning", "Warning"),
                          ("unverified", "Unverified"), ("error", "Error")]
    TRACKING_STATUSES = [("unknown", "Unknown"), ("in_transit", "In Transit"),
                         ("error", "Error"), ("delivered", "Delivered")]
    TRACKING_CODES = [("LA", "Label Created"), ("TR", "In Transit"), ("AT", "Arrived"),
                      ("IT", "In Transit"), ("DE", "Delivered"), ("EX", "Exception")]
    LABEL_STATUSES = [("processing", "Processing"), ("completed", "Completed"), ("error", "Error")]
    SHIPMENT_LABEL_STATUSES = [("unlabeled", "Unlabeled"), ("labeled", "Labeled"),
                               ("processing", "Processing"), ("error", "Error")]
    CLAIM_REASONS = [("package_damaged", "Package damaged"), ("package_lost", "Package lost"),
                     ("package_unreceived", "Package unreceived"), ("item_damaged", "Item damaged"),
                     ("item_missing", "Item missing"), ("delivery_exception", "Delivery exception")]
    CLAIM_STATUSES = [("pending", "Pending"), ("in_review", "In Review"),
                      ("approved", "Approved"), ("rejected", "Rejected"), ("settled", "Settled")]
    PICKUP_STATUSES = [("scheduled", "Scheduled"), ("confirmed", "Confirmed"),
                       ("completed", "Completed"), ("canceled", "Canceled")]
    ERROR_CODES = [
        ("field_validation_error", "Field validation error"),
        ("no_rates_available", "No rates available"),
        ("shipment_not_confirmed", "Shipment not confirmed"),
        ("label_generation_error", "Label generation error"),
        ("ship_date_in_past", "Ship date in past"),
        ("pickup_after_cutoff", "Pickup after cutoff"),
        ("pickup_window_in_past", "Pickup window in past"),
        ("labels_not_labeled", "Labels not labeled"),
        ("pickup_conflict", "Pickup conflict"),
        ("label_not_delivered", "Label not delivered"),
        ("claim_window_expired", "Claim window expired"),
        ("duplicate_claim", "Duplicate claim"),
        ("carrier_not_connected", "Carrier not connected"),
        ("carrier_not_found", "Carrier not found"),
        ("shipment_not_found", "Shipment not found"),
        ("label_not_found", "Label not found"),
        ("rate_not_found", "Rate not found"),
        ("pickup_not_found", "Pickup not found"),
        ("claim_not_found", "Claim not found"),
        ("claim_not_in_decision", "Claim not in decision"),
        ("duplicate_label", "Duplicate label"),
        ("forward_label_not_found", "Forward label not found"),
        ("service_not_international", "Service not international"),
        ("address_invalid", "Address invalid"),
        ("ledger_mismatch", "Ledger mismatch"),
        ("tracking_number_not_found", "Tracking number not found"),
        ("reference_table_not_found", "Reference table not found"),
        ("no_carriers_connected", "No carriers connected"),
    ]
    DEADLINE_CATEGORIES = [("ship", "Ship"), ("delivery", "Delivery"),
                           ("pickup", "Pickup"), ("claim", "Claim")]
    CUSTOMS_ITEM_TYPES = [("gift", "Gift"), ("merchandise", "Merchandise"),
                          ("documents", "Documents"), ("commercial_sample", "Commercial sample"),
                          ("returned_goods", "Returned goods"), ("sample", "Sample")]

    # Reference tables structure: name -> list of dicts (each dict is all columns)
    REFERENCE_TABLES = {
        "carriers": [
            {"carrier_id": "car_ups", "carrier_code": "ups", "name": "United Parcel Service", "is_international": True},
            {"carrier_id": "car_fedex", "carrier_code": "fedex", "name": "FedEx", "is_international": True},
            {"carrier_id": "car_usps", "carrier_code": "usps", "name": "USPS", "is_international": False},
            {"carrier_id": "car_dhl", "carrier_code": "dhl_express", "name": "DHL Express", "is_international": True},
            {"carrier_id": "car_ontrac", "carrier_code": "ontrac", "name": "OnTrac", "is_international": False},
        ],
        "service_codes": [
            {"carrier_code": "ups", "service_code": "ups_ground", "service_type": "Ground", "guaranteed": False, "delivery_days": "1-5", "is_international": False},
            {"carrier_code": "ups", "service_code": "ups_2nd_day_air", "service_type": "2nd Day Air", "guaranteed": False, "delivery_days": "2", "is_international": False},
            {"carrier_code": "ups", "service_code": "ups_next_day_air", "service_type": "Next Day Air", "guaranteed": True, "delivery_days": "1", "is_international": False},
            {"carrier_code": "ups", "service_code": "ups_worldwide_saver", "service_type": "Worldwide Saver", "guaranteed": False, "delivery_days": "1-3", "is_international": True},
            {"carrier_code": "fedex", "service_code": "fedex_ground", "service_type": "FedEx Ground", "guaranteed": False, "delivery_days": "1-7", "is_international": False},
            {"carrier_code": "fedex", "service_code": "fedex_2day", "service_type": "FedEx 2Day", "guaranteed": False, "delivery_days": "2", "is_international": False},
            {"carrier_code": "fedex", "service_code": "fedex_priority_overnight", "service_type": "Priority Overnight", "guaranteed": True, "delivery_days": "1", "is_international": False},
            {"carrier_code": "fedex", "service_code": "fedex_international_economy", "service_type": "International Economy", "guaranteed": False, "delivery_days": "2-5", "is_international": True},
            {"carrier_code": "usps", "service_code": "usps_priority_mail", "service_type": "Priority Mail", "guaranteed": False, "delivery_days": "2-4", "is_international": False},
            {"carrier_code": "usps", "service_code": "usps_priority_mail_express", "service_type": "Priority Mail Express", "guaranteed": True, "delivery_days": "1-2", "is_international": False},
            {"carrier_code": "usps", "service_code": "usps_first_class_package_service", "service_type": "First-Class Package Service", "guaranteed": False, "delivery_days": "2-5", "is_international": False},
            {"carrier_code": "dhl_express", "service_code": "dhl_express_easy", "service_type": "DHL Express Easy", "guaranteed": True, "delivery_days": "1-3", "is_international": True},
            {"carrier_code": "ontrac", "service_code": "ontrac_ground", "service_type": "Ground", "guaranteed": False, "delivery_days": "1-4", "is_international": False},
            {"carrier_code": "ontrac", "service_code": "ontrac_2day", "service_type": "2Day", "guaranteed": True, "delivery_days": "2", "is_international": False},
        ],
        "packaging_codes": [
            {"package_code": "package", "description": "Cardboard package"},
            {"package_code": "tube", "description": "Cylinder package"},
            {"package_code": "pallet", "description": "Pallets"},
            {"package_code": "envelope", "description": "Flat envelope"},
            {"package_code": "small_box", "description": "Small box"},
            {"package_code": "medium_box", "description": "Medium box"},
            {"package_code": "large_box", "description": "Large box"},
            {"package_code": "custom", "description": "Custom packaging"},
        ],
        "weight_units": [{"value": "pound", "description": "Pound"}, {"value": "kilogram", "description": "Kilogram"}],
        "dimension_units": [{"value": "inch", "description": "Inch"}, {"value": "centimeter", "description": "Centimeter"}],
        "address_validation_statuses": [
            {"status": "verified", "description": "Verified"},
            {"status": "warning", "description": "Warning"},
            {"status": "unverified", "description": "Unverified"},
            {"status": "error", "description": "Error"},
        ],
        "tracking_statuses": [
            {"status": "unknown", "description": "Unknown"},
            {"status": "in_transit", "description": "In Transit"},
            {"status": "error", "description": "Error"},
            {"status": "delivered", "description": "Delivered"},
        ],
        "tracking_codes": [
            {"code": "LA", "description": "Label Created"},
            {"code": "TR", "description": "In Transit"},
            {"code": "AT", "description": "Arrived"},
            {"code": "IT", "description": "In Transit"},
            {"code": "DE", "description": "Delivered"},
            {"code": "EX", "description": "Exception"},
        ],
        "label_statuses": [
            {"status": "processing", "description": "Processing"},
            {"status": "completed", "description": "Completed"},
            {"status": "error", "description": "Error"},
        ],
        "shipment_label_statuses": [
            {"status": "unlabeled", "description": "Unlabeled"},
            {"status": "labeled", "description": "Labeled"},
            {"status": "processing", "description": "Processing"},
            {"status": "error", "description": "Error"},
        ],
        "claim_reasons": [
            {"reason": "package_damaged", "description": "Package damaged"},
            {"reason": "package_lost", "description": "Package lost"},
            {"reason": "package_unreceived", "description": "Package unreceived"},
            {"reason": "item_damaged", "description": "Item damaged"},
            {"reason": "item_missing", "description": "Item missing"},
            {"reason": "delivery_exception", "description": "Delivery exception"},
        ],
        "claim_statuses": [
            {"status": "pending", "description": "Pending"},
            {"status": "in_review", "description": "In Review"},
            {"status": "approved", "description": "Approved"},
            {"status": "rejected", "description": "Rejected"},
            {"status": "settled", "description": "Settled"},
        ],
        "pickup_statuses": [
            {"status": "scheduled", "description": "Scheduled"},
            {"status": "confirmed", "description": "Confirmed"},
            {"status": "completed", "description": "Completed"},
            {"status": "canceled", "description": "Canceled"},
        ],
        "error_codes": [
            {"code": c, "description": d} for c, d in ERROR_CODES
        ],
        "deadline_categories": [
            {"category": "ship", "description": "Ship"},
            {"category": "delivery", "description": "Delivery"},
            {"category": "pickup", "description": "Pickup"},
            {"category": "claim", "description": "Claim"},
        ],
        "customs_item_types": [
            {"item_type": "gift", "description": "Gift"},
            {"item_type": "merchandise", "description": "Merchandise"},
            {"item_type": "documents", "description": "Documents"},
            {"item_type": "commercial_sample", "description": "Commercial sample"},
            {"item_type": "returned_goods", "description": "Returned goods"},
            {"item_type": "sample", "description": "Sample"},
        ],
    }

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MainModel(**config)
        if not self.config.warehouses:
            self._seed_state()

    # ------------------------------------------------------------------
    # Seed helpers
    # ------------------------------------------------------------------
    def _seed_state(self):
        """Seed reference warehouses, home profile linkage, and a few small fixtures."""
        now = _iso(_parse_iso(self.config.current_time))
        home = Warehouse(
            warehouse_id="whs_home_001",
            name="Louisville Fulfillment",
            code="LOU",
            address=Address(name="Desk Fulfillment", street_line1="1 Inventory Way",
                            city_locality="Louisville", state_province="KY",
                            postal_code="40213", country_code="US"),
            created_at=now, modified_at=now,
        )
        self.config.warehouses["whs_home_001"] = home
        self.config.profile.home_warehouse_id = "whs_home_001"

        # A second warehouse for variety.
        wh2 = Warehouse(
            warehouse_id="whs_2T7kMqBn",
            name="Austin Fulfillment",
            code="AUS",
            address=Address(name="Desk Fulfillment TX", street_line1="200 Riverside Dr",
                            city_locality="Austin", state_province="TX",
                            postal_code="78701", country_code="US"),
            created_at=now, modified_at=now,
        )
        self.config.warehouses["whs_2T7kMqBn"] = wh2

        # A small fixture shipment that is confirmed and label-ready so every
        # downstream tool has a legitimate target.
        pkg = Package(package_id="pck_fixture_001", weight=Weight(value=3.2, unit="pound"),
                      dimensions=Dimensions(unit="inch", length=14, width=10, height=6),
                      package_code="medium_box")
        ship = Shipment(
            shipment_id="se-100001",
            name="Fixture Order",
            carrier_id="car_ups",
            service_code="ups_ground",
            ship_date=_date_iso(_parse_iso(self.config.current_time) + timedelta(days=1)),
            ship_to=Address(name="Acme Retail", street_line1="100 Congress Ave",
                            city_locality="Austin", state_province="TX",
                            postal_code="78701-3916", country_code="US"),
            ship_from=home.address,
            warehouse_id="whs_home_001",
            confirmed=True,
            packages=[pkg],
            comparison_rate_type="desktop",
            created_at=now, modified_at=now,
        )
        self.config.shipments["se-100001"] = ship
        self.config.packages[pkg.package_id] = pkg

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _request_id(self) -> str:
        """A response request id; reads must not write state, so it is not allocated."""
        return f"{self._ID_PREFIXES['request']}{self.config.counters.get('request', 0) + 1}"

    def _new_id(self, kind: str) -> str:
        """Allocate the next deterministic id for a given kind from the counters dict."""
        if kind not in self._ID_PREFIXES:
            raise ValueError(f"Unknown id kind {kind!r}")
        count = self.config.counters.get(kind, 0) + 1
        self.config.counters[kind] = count
        taken = self._existing_ids()
        while f"{self._ID_PREFIXES[kind]}{count}" in taken:
            count += 1
        self.config.counters[kind] = count
        return f"{self._ID_PREFIXES[kind]}{count}"

    def _existing_ids(self) -> set:
        """Collect all ids currently present in state to avoid collisions."""
        ids = set()
        ids.update(self.config.warehouses.keys())
        ids.update(self.config.shipments.keys())
        ids.update(self.config.packages.keys())
        ids.update(self.config.labels.keys())
        ids.update(self.config.pickups.keys())
        ids.update(self.config.claims.keys())
        for wh in self.config.warehouses.values():
            ids.add(wh.warehouse_id)
        for sh in self.config.shipments.values():
            ids.add(sh.shipment_id)
        for pk in self.config.packages.values():
            ids.add(pk.package_id)
        for lb in self.config.labels.values():
            ids.add(lb.label_id)
        for p in self.config.pickups.values():
            ids.add(p.pickup_id)
        for c in self.config.claims.values():
            ids.add(c.claim_id)
        return ids

    def _now(self) -> datetime:
        return _parse_iso(self.config.current_time)

    def _today(self) -> datetime:
        """The simulated clock date (derived from current_time)."""
        return self._now()

    def _error(self, code: str, message: str, detail: str = None) -> dict:
        return {"error_type": "business_rules_error", "error_code": code, "message": message,
                **({"detail": detail} if detail else {})}

    def _ledger(self, shipment_id: str, label_id: str, ev_type: str, payload_ref: str):
        ev = CarrierEvent(
            event_id=self._new_id("event"),
            shipment_id=shipment_id,
            label_id=label_id,
            type=ev_type,
            created_at=_iso_ms(self._now()),
            payload_ref=payload_ref,
        )
        self.config.ledger.append(ev)

    @staticmethod
    def _money_factory(data) -> Money:
        if not data:
            return Money()
        amount = data.get("amount", 0.0)
        currency = data.get("currency", "usd")
        return Money(amount=float(amount), currency=currency)

    @staticmethod
    def _addr(data) -> Address:
        return Address(
            name=data.get("name", ""),
            street_line1=data.get("street_line1", ""),
            street_line2=data.get("street_line2", ""),
            city_locality=data.get("city_locality", ""),
            state_province=data.get("state_province", ""),
            postal_code=data.get("postal_code", ""),
            country_code=data.get("country_code", "US"),
        )

    def _addr_structurally_valid(self, a: Address) -> bool:
        return bool(a.street_line1 and a.city_locality and a.postal_code and a.country_code)

    def _validate_address_status(self, a: Address) -> str:
        """Return verified/warning/unverified/error for an address (deterministic heuristic)."""
        if not self._addr_structurally_valid(a):
            return "error"
        # A recognized normalized pattern (5 or 5-4 digits) verifies.
        if re.fullmatch(r"\d{5}(-\d{4})?", a.postal_code.strip()):
            return "verified"
        if re.fullmatch(r"[A-Za-z]\d[A-Za-z] ?\d[A-Za-z]\d", a.postal_code.strip()):
            return "verified"
        return "warning"

    def _carrier_by_id(self, carrier_id: str):
        for c in self.CARRIERS:
            if c["carrier_id"] == carrier_id:
                return c
        return None

    def _service(self, carrier_code: str, service_code: str):
        for s in self.SERVICES:
            if s[0] == carrier_code and s[1] == service_code:
                return s
        return None

    def _tracking_number(self, label_id: str) -> str:
        """Deterministic tracking number minted from state."""
        seq = 7000000000 + len(self.config.labels) + 1
        num = int(seq)
        return f"1Z{label_id[-4:]}AA{num}"

    def _rate_price(self, shipment) -> Money:
        """Compute a deterministic freight cost from package weight/dimensions."""
        total = 0.0
        for pkg in shipment.packages:
            base = 6.0
            w = pkg.weight.value
            if w > 0:
                base += w * 2.5
            dim = self._dim_weight(pkg)
            if dim > w:
                base += (dim - w) * 0.9
            total += base
        return Money(amount=round(total, 2), currency=self.config.profile.base_currency)

    @staticmethod
    def _dim_weight(pkg: Package) -> float:
        d = pkg.dimensions
        if pkg.dimensions.unit == "inch":
            cubic = d.length * d.width * d.height / 139.0
        else:
            cubic = d.length * d.width * d.height / 5000.0
        return cubic

    def _delivery_days_for(self, service_code: str) -> int:
        for s in self.SERVICES:
            if s[1] == service_code:
                rng = s[4]
                first = rng.split("-")[0]
                return int(first)
        return 3

    def _guaranteed_for(self, service_code: str) -> bool:
        for s in self.SERVICES:
            if s[1] == service_code:
                return s[3]
        return False

    def _build_rates(self, shipment: Shipment, carrier_filter=None, service_filter=None) -> List[Rate]:
        """Build rate offers for a shipment's carrier/service (and any requested)."""
        rates = []
        carrier = self._carrier_by_id(shipment.carrier_id)
        if not carrier:
            return rates
        shipping = self._rate_price(shipment)
        ship_date = _parse_iso(shipment.ship_date)
        base_service = self._service(carrier["carrier_code"], shipment.service_code)
        if not base_service:
            return rates
        dd = self._delivery_days_for(shipment.service_code)
        delivery_date = ship_date + timedelta(days=dd)
        gu = self._guaranteed_for(shipment.service_code)
        edt = delivery_date.replace(hour=18, minute=0)
        rates.append(Rate(
            rate_id=f"rat_{shipment.shipment_id}_{shipment.service_code}",
            carrier_id=shipment.carrier_id,
            carrier_code=carrier["carrier_code"],
            service_code=shipment.service_code,
            service_type=base_service[2],
            shipping_amount=shipping,
            insurance_amount=self._insurance_cost(shipment),
            tracking_required=True,
            delivery_days=dd,
            delivery_date=_date_iso(delivery_date),
            guaranteed_service=gu,
            estimated_delivery_datetime={"date_time": _iso(edt), "type": "unknown"},
            ship_date=shipment.ship_date,
            warning_messages=[],
        ))
        # additional services for the same carrier if requested
        if service_filter:
            for s in self.SERVICES:
                if s[0] == carrier["carrier_code"] and s[1] in service_filter and s[1] != shipment.service_code:
                    dd2 = self._delivery_days_for(s[1])
                    dl = ship_date + timedelta(days=dd2)
                    edt2 = dl.replace(hour=18, minute=0)
                    rates.append(Rate(
                        rate_id=f"rat_{shipment.shipment_id}_{s[1]}",
                        carrier_id=shipment.carrier_id,
                        carrier_code=carrier["carrier_code"],
                        service_code=s[1],
                        service_type=s[2],
                        shipping_amount=shipping,
                        insurance_amount=self._insurance_cost(shipment),
                        tracking_required=True,
                        delivery_days=dd2,
                        delivery_date=_date_iso(dl),
                        guaranteed_service=s[3],
                        estimated_delivery_datetime={"date_time": _iso(edt2), "type": "unknown"},
                        ship_date=shipment.ship_date,
                        warning_messages=[],
                    ))
        return rates

    def _insurance_cost(self, shipment: Shipment) -> Money:
        total = 0.0
        for pkg in shipment.packages:
            if pkg.insured_value:
                total += pkg.insured_value.amount * 0.006
        return Money(amount=round(total, 2), currency=self.config.profile.base_currency)

    def _label_status_filter(self, shipment) -> str:
        if not shipment.label_id:
            return "unlabeled"
        lab = self.config.labels.get(shipment.label_id)
        if not lab:
            return "unlabeled"
        if lab.status == "processing":
            return "processing"
        if lab.status == "error":
            return "error"
        return "labeled"

    # ------------------------------------------------------------------
    # Deadline derivation
    # ------------------------------------------------------------------
    def _deadline(self, category, subject_type, subject_id, obligation, basis_field,
                  basis_at, due_at, consequence) -> dict:
        now = self._now()
        hours = (due_at - now).total_seconds() / 3600.0
        if hours < 0:
            status = "overdue"
        elif hours <= 48:
            status = "due_soon"
        else:
            status = "upcoming"
        return {
            "deadline_id": f"{category}_{subject_id}",
            "category": category,
            "subject_type": subject_type,
            "subject_id": subject_id,
            "obligation": obligation,
            "basis_field": basis_field,
            "basis_at": _iso(basis_at),
            "due_at": _iso(due_at),
            "hours_remaining": round(hours, 1),
            "status": status,
            "consequence": consequence,
        }

    def _derive_deadlines(self) -> List[dict]:
        """Derive all pending dated obligations from current state."""
        now = self._now()
        deadlines = []
        policy = self.config.profile.policy_windows

        for sid, ship in self.config.shipments.items():
            shipment_date = _parse_iso(ship.ship_date)
            if not ship.label_id:
                # must-ship obligation
                deadlines.append(self._deadline(
                    "ship", "shipment", sid, "Ship by", "ship_date",
                    shipment_date, shipment_date,
                    "ship_date in past — label cannot be purchased"))
                continue
            lab = self.config.labels.get(ship.label_id)
            if lab and lab.tracking_status != "delivered":
                # delivery obligation.
                edd_dt = None
                if lab.rate and lab.rate.estimated_delivery_datetime.get("date_time"):
                    edd_dt = _parse_iso(lab.rate.estimated_delivery_datetime["date_time"])
                if edd_dt:
                    due = edd_dt + timedelta(hours=policy.delivery_exception_grace_hours)
                    consequences = "non-guaranteed late delivery warning"
                    if lab.rate and lab.rate.guaranteed_service and lab.tracking_status != "delivered" and now > due:
                        consequences = "guarantee breach — customer may claim"
                    deadlines.append(self._deadline(
                        "delivery", "label", lab.label_id, "Deliver", "estimated_delivery_date",
                        edd_dt, due, consequences))

        for pid, pk in self.config.pickups.items():
            if pk.status in ("scheduled", "confirmed"):
                start = _parse_iso(pk.pickup_window.start_at)
                end = _parse_iso(pk.pickup_window.end_at)
                deadlines.append(self._deadline(
                    "pickup", "pickup", pid, "Carrier pickup window", "pickup_window.start_at",
                    start, end, "pickup not completed — labels not collected"))

        for cid, clm in self.config.claims.items():
            if clm.status in ("pending", "in_review"):
                resp = _parse_iso(clm.carrier_response_due_at)
                deadlines.append(self._deadline(
                    "claim", "claim", cid, "Carrier must respond to claim", "filed_at",
                    _parse_iso(clm.filed_at), resp,
                    "claim window expired — recovery lost"))

        # sort by due_at ascending
        deadlines.sort(key=lambda d: d["due_at"])
        return deadlines

    # ==================================================================
    # Tool 1: get_desk_profile
    # ==================================================================
    @tool
    def get_desk_profile(self) -> dict:
        """Return the full desk profile: default carrier, warehouse, currency, policy windows, and today.

        Returns:
            Dictionary with account_id, organization_name, default_carrier_id, home_warehouse_id,
            base_currency, policy_windows and today.
        """
        p = self.config.profile
        return {
            "account_id": p.account_id,
            "organization_name": p.organization_name,
            "default_carrier_id": p.default_carrier_id,
            "home_warehouse_id": p.home_warehouse_id,
            "base_currency": p.base_currency,
            "policy_windows": p.policy_windows.model_dump(),
            "today": self.config.current_time,
        }

    # ==================================================================
    # Tool 2: get_reference_data
    # ==================================================================
    @tool
    def get_reference_data(self, table: str = None, query: str = None, limit: int = 20) -> dict:
        """Query one closed reference vocabulary (carriers, service_codes, claim_reasons, ...).

        Args:
            table: Vocabulary name (carriers, service_codes, packaging_codes, ...).
            query: Optional substring filter over the table's textual columns.
            limit: Maximum rows to return (1-100), default 20.

        Returns:
            ReferenceTable with matching items, total_results, table and query.
        """
        if limit is None:
            limit = 20
        limit = max(1, min(100, limit))
        if not table or table not in self.REFERENCE_TABLES:
            return self._error("reference_table_not_found", "Unknown reference table.",
                               f"Known tables: {', '.join(sorted(self.REFERENCE_TABLES.keys()))}")
        items = self.REFERENCE_TABLES[table]
        if query:
            q = str(query).lower()
            filtered = []
            for row in items:
                hay = " ".join(str(v).lower() for v in row.values())
                if q in hay:
                    filtered.append(row)
            items = filtered
        return {
            "table": table,
            "query": query,
            "total_results": len(items),
            "items": items[:limit],
        }

    # ==================================================================
    # Tool 3: list_carriers
    # ==================================================================
    @tool
    def list_carriers(self, is_international: bool = None, limit: int = 20) -> dict:
        """Return connected carriers with their available services.

        Args:
            is_international: If set, filter to carriers capable of international service.
            limit: Maximum carriers to return, default 20.

        Returns:
            Envelope with carriers array (each with services), total, request_id and errors.
        """
        if limit is None:
            limit = 20
        carriers = []
        for c in self.CARRIERS:
            if is_international is not None and c["is_international"] != is_international:
                continue
            services = []
            for s in self.SERVICES:
                if s[0] == c["carrier_code"]:
                    services.append({
                        "service_code": s[1],
                        "service_type": s[2],
                        "guaranteed": s[3],
                        "is_international": s[5],
                        "delivery_days": s[4],
                    })
            carriers.append({
                "carrier_id": c["carrier_id"],
                "carrier_code": c["carrier_code"],
                "name": c["name"],
                "is_international": c["is_international"],
                "services": services,
            })
        if not carriers:
            return self._error("no_carriers_connected", "No carriers are connected to this account.")
        return {
            "carriers": carriers[:limit],
            "total": len(carriers),
            "request_id": self._request_id(),
            "errors": [],
        }

    # ==================================================================
    # Tool 4: get_carrier
    # ==================================================================
    @tool
    def get_carrier(self, carrier_id: str = None) -> dict:
        """Return one connected carrier with its full services list.

        Args:
            carrier_id: Carrier identifier (car_...) from list_carriers.

        Returns:
            The carrier object with its services.
        """
        c = self._carrier_by_id(carrier_id)
        if not c:
            return self._error("carrier_not_found", "Carrier not found.")
        services = []
        for s in self.SERVICES:
            if s[0] == c["carrier_code"]:
                services.append({
                    "service_code": s[1],
                    "service_type": s[2],
                    "is_international": s[5],
                    "guaranteed": s[3],
                    "delivery_days": s[4],
                })
        return {
            "carrier_id": c["carrier_id"],
            "carrier_code": c["carrier_code"],
            "name": c["name"],
            "is_international": c["is_international"],
            "services": services,
        }

    # ==================================================================
    # Tool 5: list_warehouses
    # ==================================================================
    @tool
    def list_warehouses(self, limit: int = 20) -> dict:
        """Return all on-boarded warehouses.

        Args:
            limit: Maximum warehouses to return, default 20.

        Returns:
            Envelope with warehouses array, total, request_id and errors.
        """
        if limit is None:
            limit = 20
        items = sorted(self.config.warehouses.values(), key=lambda w: w.warehouse_id)
        return {
            "warehouses": [w.model_dump() for w in items[:limit]],
            "total": len(items),
            "request_id": self._request_id(),
            "errors": [],
        }

    # ==================================================================
    # Tool 6: create_warehouse
    # ==================================================================
    @tool
    def create_warehouse(self, name: str = None, code: str = None, address: dict = None) -> dict:
        """Onboard a new origin warehouse location.

        Args:
            name: Warehouse display name.
            code: Short internal code.
            address: Address dict {name, street_line1, street_line2, city_locality, state_province, postal_code, country_code}.

        Returns:
            The created Warehouse.
        """
        if not name or not code or not address:
            return self._error("field_validation_error", "name, code and address are required.")
        a = self._addr(address)
        if not self._addr_structurally_valid(a):
            return self._error("address_invalid", "The provided address is invalid.")
        wid = self._new_id("warehouse")
        now = _iso_ms(self._now())
        wh = Warehouse(
            warehouse_id=wid, name=name, code=code, address=a,
            created_at=now, modified_at=now,
        )
        self.config.warehouses[wid] = wh
        return wh.model_dump()

    # ==================================================================
    # Tool 7: validate_address
    # ==================================================================
    @tool
    def validate_address(self, address: dict = None) -> dict:
        """Validate and normalize a US/CA ship_to address (idempotent, no state change).

        Args:
            address: Address dict {name, street_line1, street_line2, city_locality, state_province, postal_code, country_code}.

        Returns:
            {status, original_address, normalized_address, messages}.
        """
        if not address:
            return self._error("field_validation_error", "Address is missing required field: city_locality.")
        a = self._addr(address)
        if not self._addr_structurally_valid(a):
            missing = []
            if not a.street_line1:
                missing.append("street_line1")
            if not a.city_locality:
                missing.append("city_locality")
            if not a.postal_code:
                missing.append("postal_code")
            return self._error("field_validation_error",
                               f"Address is missing required field: {missing[0]}.")
        status = self._validate_address_status(a)
        normalized = a.model_dump()
        if status == "verified" and re.fullmatch(r"\d{5}", normalized.get("postal_code", "")):
            normalized["postal_code"] = normalized["postal_code"] + "-3916"
        return {
            "status": status,
            "original_address": a.model_dump(),
            "normalized_address": normalized,
            "messages": [],
        }

    # ==================================================================
    # Tool 8: create_shipment
    # ==================================================================
    @tool
    def create_shipment(self, name: str = None, carrier_id: str = None, service_code: str = None,
                        ship_date: str = None, ship_to: dict = None, ship_from: dict = None,
                        warehouse_id: str = None, packages: list = None,
                        comparison_rate_type: str = "desktop", customs: dict = None,
                        is_return: bool = False, return_to: dict = None) -> dict:
        """Create a new consignment (Shipment) that can be rated and labeled.

        Args:
            name: Optional order reference name.
            carrier_id: Carrier id (car_...); defaults to DeskProfile.default_carrier_id.
            service_code: Service code for the carrier.
            ship_date: ISO 8601; must be today or future.
            ship_to: Destination address dict.
            ship_from: Origin address dict; defaults to the warehouse address.
            warehouse_id: Ship-from warehouse (whs_...); defaults to home warehouse.
            packages: Array of package dicts {package_code, weight, dimensions, ...}.
            comparison_rate_type: Rate comparison context (default desktop).
            customs: Optional customs object for international shipments.
            is_return: True for return shipments.
            return_to: Optional return address for return shipments.

        Returns:
            The created Shipment.
        """
        # Resolve defaults
        if carrier_id is None or not carrier_id:
            carrier_id = self.config.profile.default_carrier_id

        # Validate the whole request before the first write.
        if not self._carrier_by_id(carrier_id):
            return self._error("carrier_not_found", "Carrier not found.")
        if not service_code:
            return self._error("field_validation_error", "service_code is required.")
        carrier = self._carrier_by_id(carrier_id)
        if not self._service(carrier["carrier_code"], service_code):
            return self._error("field_validation_error",
                               f"Service {service_code} is not offered by {carrier['carrier_code']}.")

        # ship date
        try:
            ship_dt = _parse_iso(ship_date)
        except Exception:
            return self._error("field_validation_error", "ship_date must be a valid ISO 8601 datetime.")
        today = self._today()
        if ship_dt.date() < today.date():
            return self._error("field_validation_error", "ship_date must be today or in the future.")

        if not ship_to or not isinstance(ship_to, dict):
            return self._error("field_validation_error", "ship_to address is required.")
        ship_to_addr = self._addr(ship_to)
        if not self._addr_structurally_valid(ship_to_addr):
            return self._error("field_validation_error", "ship_to address is incomplete.")

        # ship_from: default to warehouse address
        if warehouse_id is None or not warehouse_id:
            warehouse_id = self.config.profile.home_warehouse_id
        wh = self.config.warehouses.get(warehouse_id)
        if not wh:
            return self._error("field_validation_error", f"Unknown warehouse {warehouse_id}.")
        if ship_from and isinstance(ship_from, dict):
            ship_from_addr = self._addr(ship_from)
        else:
            ship_from_addr = wh.address

        # packages
        if not packages or not isinstance(packages, list) or len(packages) == 0:
            return self._error("field_validation_error", "At least one package is required.")
        pkg_models = []
        known_codes = {pc[0] for pc in self.PACKAGING_CODES}
        for i, p in enumerate(packages):
            if not isinstance(p, dict):
                return self._error("field_validation_error", f"packages[{i}] must be an object.")
            code = p.get("package_code", "package")
            if code not in known_codes:
                return self._error("field_validation_error", f"Unknown package_code {code}.")
            w = p.get("weight") or {}
            d = p.get("dimensions") or {}
            try:
                weight = Weight(value=float(w.get("value", 0.0)), unit=w.get("unit", "pound"))
                dims = Dimensions(unit=d.get("unit", "inch"),
                                  length=float(d.get("length", 0.0)),
                                  width=float(d.get("width", 0.0)),
                                  height=float(d.get("height", 0.0)))
            except (TypeError, ValueError):
                return self._error("field_validation_error", f"packages[{i}] weight/dimensions invalid.")
            pkg_models.append((p, weight, dims))

        # customs
        customs_model = None
        customs_items = []
        if customs and isinstance(customs, dict):
            for ci in customs.get("customs_items") or []:
                customs_items.append((
                    ci.get("customs_item_type", "merchandise"),
                    ci.get("description", ""),
                    ci.get("quantity", 1),
                    self._money_factory(ci.get("value", {})),
                    (ci.get("weight") or {}).get("value", 0.0),
                    (ci.get("weight") or {}).get("unit", "pound"),
                ))

        # confirmation
        status = self._validate_address_status(ship_to_addr)
        confirmed = (status == "verified")

        # ---- all validation passed, now write ----
        # allocate package ids and build all write objects
        sid = self._new_id("shipment")
        now = _iso_ms(self._now())
        ship_pkgs = []
        for (p, weight, dims) in pkg_models:
            pid = self._new_id("package")
            lm = p.get("label_messages")
            label_msgs = LabelMessages(reference1=lm.get("reference1", "")) if isinstance(lm, dict) and lm.get("reference1") else None
            iv = p.get("insured_value")
            insured = self._money_factory(iv) if isinstance(iv, dict) else None
            ship_pkgs.append(Package(
                package_id=pid, weight=weight, dimensions=dims, package_code=p.get("package_code", "package"),
                label_messages=label_msgs, insured_value=insured,
            ))
        if customs and isinstance(customs, dict):
            items = []
            for (ctype, cdesc, cq, cvalue, wv, wu) in customs_items:
                items.append(CustomsItem(
                    customs_item_type=ctype, description=cdesc, quantity=int(cq),
                    value=cvalue, weight=Weight(value=float(wv), unit=wu),
                ))
            customs_model = Customs(customs_items=items)

        ship = Shipment(
            shipment_id=sid, name=name or "", carrier_id=carrier_id,
            service_code=service_code, ship_date=_iso(ship_dt),
            ship_to=ship_to_addr, ship_from=ship_from_addr, warehouse_id=warehouse_id,
            confirmed=confirmed, packages=ship_pkgs,
            comparison_rate_type=comparison_rate_type, customs=customs_model,
            return_to=self._addr(return_to) if isinstance(return_to, dict) else None,
            is_return=bool(is_return), created_at=now, modified_at=now,
        )
        self.config.shipments[sid] = ship
        for pkg in ship_pkgs:
            self.config.packages[pkg.package_id] = pkg
        self._ledger(sid, "", "shipment.created", sid)
        return ship.model_dump()

    # ==================================================================
    # Tool 9: get_shipment
    # ==================================================================
    @tool
    def get_shipment(self, shipment_id: str = None) -> dict:
        """Return one Shipment with its packages, confirmation and label linkage.

        Args:
            shipment_id: Shipment identifier (se-...).

        Returns:
            The Shipment.
        """
        ship = self.config.shipments.get(shipment_id)
        if not ship:
            return self._error("shipment_not_found", "Shipment not found.")
        return ship.model_dump()

    # ==================================================================
    # Tool 10: list_shipments
    # ==================================================================
    @tool
    def list_shipments(self, label_status: str = None, carrier_id: str = None,
                       ship_date_from: str = None, ship_date_to: str = None,
                       created_at_from: str = None, created_at_to: str = None,
                       limit: int = 20, page_token: str = None) -> dict:
        """List shipments as a work queue with the next clock attached.

        Args:
            label_status: unlabeled|labeled|processing|error filter.
            carrier_id: Filter by carrier (car_...).
            ship_date_from: ISO 8601 inclusive lower bound on ship_date.
            ship_date_to: ISO 8601 inclusive upper bound on ship_date.
            created_at_from: ISO 8601 inclusive lower bound on created_at.
            created_at_to: ISO 8601 inclusive upper bound on created_at.
            limit: Maximum rows to return, default 20.
            page_token: Opaque pagination token from a prior call.

        Returns:
            ShipEngine list envelope {shipments, total, request_id, errors}.
        """
        if carrier_id and not self._carrier_by_id(carrier_id):
            return self._error("carrier_not_found", "Carrier not found.")
        if limit is None:
            limit = 20
        items = list(self.config.shipments.values())

        def _in_range(ts, lo, hi):
            if not ts:
                return True
            if lo:
                try:
                    if _parse_iso(ts) < _parse_iso(lo):
                        return False
                except Exception:
                    pass
            if hi:
                try:
                    if _parse_iso(ts) > _parse_iso(hi):
                        return False
                except Exception:
                    pass
            return True

        filtered = []
        for s in items:
            if label_status:
                actual = self._label_status_filter(s)
                if actual != label_status:
                    continue
            if carrier_id and s.carrier_id != carrier_id:
                continue
            if not _in_range(s.ship_date, ship_date_from, ship_date_to):
                continue
            if not _in_range(s.created_at, created_at_from, created_at_to):
                continue
            filtered.append(s)
        filtered.sort(key=lambda s: s.shipment_id)
        total = len(filtered)

        offset = 0
        if page_token:
            try:
                offset = int(page_token)
            except ValueError:
                offset = 0
        page = filtered[offset:offset + limit]
        return {
            "shipments": [s.model_dump() for s in page],
            "total": total,
            "request_id": self._request_id(),
            "errors": [],
            "next_page_token": str(offset + len(page)) if (offset + len(page)) < total else None,
        }

    # ==================================================================
    # Tool 11: get_rates
    # ==================================================================
    @tool
    def get_rates(self, shipment_id: str = None, rate_options: dict = None) -> dict:
        """Price a confirmed Shipment across qualifying services.

        Args:
            shipment_id: Shipment identifier (se-...).
            rate_options: Optional {carrier_ids, service_codes, package_types, calculate_tax_amount}.

        Returns:
            {rates} array of Rate objects; the chosen rate_id feeds buy_label.
        """
        ship = self.config.shipments.get(shipment_id)
        if not ship:
            return self._error("shipment_not_found", "Shipment not found.")
        if not ship.confirmed:
            return self._error(
                "shipment_not_confirmed",
                "This shipment is not confirmed because the shipping address is unverified.",
                "Run validate_address on the ship_to address and re-create the shipment before purchasing a label.")

        carrier_ids = []
        service_codes = []
        if rate_options and isinstance(rate_options, dict):
            carrier_ids = rate_options.get("carrier_ids") or []
            service_codes = rate_options.get("service_codes") or []
        rates = self._build_rates(ship, carrier_filter=carrier_ids, service_filter=service_codes)
        if not rates:
            return self._error("no_rates_available",
                               "No carrier/service serves this shipment.")
        return {"rates": [r.model_dump() for r in rates]}

    # ==================================================================
    # Tool 12: buy_label
    # ==================================================================
    @tool
    def buy_label(self, shipment_id: str = None, rate_id: str = None,
                  package_code: str = None, label_layout: str = "4x6",
                  download_format: str = "pdf", validate_address: bool = None,
                  label_request_options: dict = None) -> dict:
        """Purchase a shipping label for a confirmed Shipment given a chosen rate.

        Args:
            shipment_id: Shipment identifier (se-...).
            rate_id: Chosen rate identifier (rat_...) from get_rates.
            package_code: Optional override packaging code.
            label_layout: 4x6|letter (default 4x6).
            download_format: pdf|png|zpl (default pdf).
            validate_address: Optional re-verification of ship_to at purchase.
            label_request_options: Optional object (e.g. {ship_date}).

        Returns:
            The purchased Label.
        """
        # Validate the whole request before any state writes (including ID counters).
        ship = self.config.shipments.get(shipment_id)
        if not ship:
            return self._error("shipment_not_found", "Shipment not found.")
        if not ship.confirmed:
            return self._error(
                "shipment_not_confirmed",
                "This shipment is not confirmed because the shipping address is unverified.",
                "Run validate_address on the ship_to address and re-create the shipment before purchasing a label.")
        if ship.label_id:
            return self._error("duplicate_label",
                               f"This shipment already has a label {ship.label_id}; re-purchase is refused.")

        today = self._today()
        if _parse_iso(ship.ship_date).date() < today.date():
            return self._error("ship_date_in_past", "The ship date is in the past; a label cannot be purchased.")

        if not rate_id:
            return self._error("rate_not_found", "A rate_id is required.")
        # The rate must have been generated for this shipment. We rebuild rates
        # to verify ownership deterministically (rates are transient).
        candidate = None
        rates = self._build_rates(ship)
        for r in rates:
            if r.rate_id == rate_id:
                candidate = r
                break
        if not candidate:
            return self._error("rate_not_found", f"Rate {rate_id} not found or does not belong to this shipment.")

        # re-verify address optionally
        if validate_address:
            status = self._validate_address_status(ship.ship_to)
            if status != "verified":
                return self._error(
                    "shipment_not_confirmed",
                    "This shipment is not confirmed because the shipping address is unverified.",
                    "Run validate_address on the ship_to address and re-create the shipment before purchasing a label.")

        # mint label (all writes after full validation)
        now = self._now()
        lid = self._new_id("label")
        tracking = self._tracking_number(lid)
        ship_date_str = _iso(_parse_iso(ship.ship_date))
        download = LabelDownload(
            href=f"https://api.shipengine.com/v1/labels/{lid}/download",
            pdf=f"https://api.shipengine.com/v1/labels/{lid}/download/label.pdf",
            png=f"data:image/png;base64,{lid}",
            zpl=f"https://api.shipengine.com/v1/labels/{lid}/download/label.zpl",
        )
        form = None
        if ship.customs:
            form = {
                "href": f"https://api.shipengine.com/v1/labels/{lid}/forms/customs",
                "pdf": f"https://api.shipengine.com/v1/labels/{lid}/forms/customs.pdf",
            }
        label = Label(
            label_id=lid, status="completed", shipment_id=ship.shipment_id,
            ship_date=ship_date_str, created_at=_iso_ms(now),
            shipment_cost=candidate.shipping_amount,
            insurance_cost=candidate.insurance_amount or Money(),
            tracking_number=tracking,
            tracking_status="unknown",
            rate=candidate,
            label_download=download,
            form_download=form,
            is_return_label=ship.is_return,
        )
        self.config.labels[lid] = label
        ship.label_id = lid
        ship.modified_at = _iso_ms(now)
        self.config.tracking_counts[lid] = 1
        self._ledger(ship.shipment_id, lid, "label.purchased", lid)
        out = label.model_dump()
        return out

    # ==================================================================
    # Tool 13: get_label
    # ==================================================================
    @tool
    def get_label(self, label_id: str = None) -> dict:
        """Return one Label with current tracking status, cost and download links.

        Args:
            label_id: Label identifier (lab_... / se-...).

        Returns:
            The Label.
        """
        lab = self.config.labels.get(label_id)
        if not lab:
            return self._error("label_not_found", "Label not found.")
        return lab.model_dump()

    # ==================================================================
    # Tool 14: list_labels
    # ==================================================================
    @tool
    def list_labels(self, label_status: str = None, carrier_id: str = None,
                    shipment_id: str = None, created_at_from: str = None,
                    created_at_to: str = None, limit: int = 20,
                    page_token: str = None) -> dict:
        """List labels by tracking status, carrier, shipment and created range.

        Args:
            label_status: unknown|in_transit|error|delivered.
            carrier_id: Filter by carrier (car_...).
            shipment_id: Filter by shipment (se-...).
            created_at_from: ISO 8601 inclusive lower bound on created_at.
            created_at_to: ISO 8601 inclusive upper bound on created_at.
            limit: Maximum rows to return, default 20.
            page_token: Opaque pagination token.

        Returns:
            ShipEngine list envelope {labels, total, request_id, errors}.
        """
        if limit is None:
            limit = 20
        items = list(self.config.labels.values())
        filtered = []
        for lab in items:
            if label_status and lab.tracking_status != label_status:
                continue
            if carrier_id:
                if not (lab.rate and lab.rate.carrier_id == carrier_id):
                    continue
            if shipment_id and lab.shipment_id != shipment_id:
                continue
            if created_at_from:
                try:
                    if _parse_iso(lab.created_at) < _parse_iso(created_at_from):
                        continue
                except Exception:
                    pass
            if created_at_to:
                try:
                    if _parse_iso(lab.created_at) > _parse_iso(created_at_to):
                        continue
                except Exception:
                    pass
            filtered.append(lab)
        filtered.sort(key=lambda l: l.label_id)
        offset = 0
        if page_token:
            try:
                offset = int(page_token)
            except ValueError:
                offset = 0
        page = filtered[offset:offset + limit]
        return {
            "labels": [l.model_dump() for l in page],
            "total": len(filtered),
            "request_id": self._request_id(),
            "errors": [],
            "next_page_token": str(offset + len(page)) if (offset + len(page)) < len(filtered) else None,
        }

    # ==================================================================
    # Tracking event synthesis
    # ==================================================================
    def _synthesize_events(self, label: Label, pull: int) -> List[TrackingEvent]:
        """Deterministically produce tracking events for label based on pull number."""
        ship_dt = _parse_iso(label.ship_date)
        carrier_code = label.rate.carrier_code if label.rate else "ups"
        edd = ship_dt + timedelta(days=label.rate.delivery_days if label.rate else 3)
        ship = self.config.shipments.get(label.shipment_id)
        dest_locality = ship.ship_to.city_locality if ship else "Austin"
        dest_state = ship.ship_to.state_province if ship else "TX"
        dest_postal = ship.ship_to.postal_code if ship else "78701"
        origin_locality = ship.ship_from.city_locality if ship else "Louisville"
        origin_state = ship.ship_from.state_province if ship else "KY"
        origin_postal = ship.ship_from.postal_code if ship else "40213"

        events = []
        # Event 1: label created (always present)
        events.append(TrackingEvent(
            event_id=f"{label.label_id}-e1",
            carrier_status_code="SV",
            created_at=_iso_ms(ship_dt.replace(hour=8, minute=14)),
            occurred_at=_iso(ship_dt),
            carrier_status_description="Shipment information received",
            status_description="Label Created",
            status_code="LA",
            city_locality=origin_locality, state_province=origin_state,
            postal_code=origin_postal, country_code="US", signer=None,
        ))
        if pull >= 2:
            events.append(TrackingEvent(
                event_id=f"{label.label_id}-e2",
                carrier_status_code="AR",
                created_at=_iso_ms(ship_dt + timedelta(days=1, hours=2)),
                occurred_at=_iso(ship_dt + timedelta(days=1)),
                carrier_status_description="Arrived at facility",
                status_description="In Transit",
                status_code="TR",
                city_locality=origin_locality, state_province=origin_state,
                postal_code=origin_postal, country_code="US", signer=None,
            ))
        if pull >= 3:
            events.append(TrackingEvent(
                event_id=f"{label.label_id}-e3",
                carrier_status_code="OD",
                created_at=_iso_ms(edd.replace(hour=8, minute=0)),
                occurred_at=_iso(edd.replace(hour=8, minute=0)),
                carrier_status_description="Out for delivery",
                status_description="Out for Delivery",
                status_code="IT",
                city_locality=dest_locality, state_province=dest_state,
                postal_code=dest_postal, country_code="US", signer=None,
            ))
        if pull >= 4:
            delivered_at = edd.replace(hour=14, minute=55)
            events.append(TrackingEvent(
                event_id=f"{label.label_id}-e4",
                carrier_status_code="OK",
                created_at=_iso_ms(delivered_at),
                occurred_at=_iso(delivered_at),
                carrier_status_description="Delivered",
                status_description="Delivered",
                status_code="DE",
                city_locality=dest_locality, state_province=dest_state,
                postal_code=dest_postal, country_code="US",
                signer="RECEIVED BY: FRONT DESK",
            ))
        # newest first (descending by occurred_at)
        events.sort(key=lambda e: _parse_iso(e.occurred_at), reverse=True)
        return events

    # ==================================================================
    # Tool 15: track_shipment
    # ==================================================================
    @tool
    def track_shipment(self, tracking_number: str = None, carrier_code: str = None) -> dict:
        """Pull the carrier tracking response for a tracking number and fold new events into the label.

        Args:
            tracking_number: Tracking number from buy_label/create_return_label.
            carrier_code: Carrier code; resolves via the label's carrier when omitted.

        Returns:
            TrackingDetail with events, folding status into the label (only path to delivered).
        """
        if not tracking_number:
            return self._error("tracking_number_not_found", "No tracking record found for this number.")
        label = None
        lab_id = None
        for lid, l in self.config.labels.items():
            if l.tracking_number == tracking_number:
                label = l
                lab_id = lid
                break
        if not label:
            return self._error("tracking_number_not_found", "No tracking record found for this number.")

        if carrier_code:
            if label.rate and label.rate.carrier_code != carrier_code:
                connected = {c["carrier_code"]: c for c in self.CARRIERS}
                if carrier_code not in connected:
                    return self._error("carrier_not_connected", f"Carrier {carrier_code} is not connected.")
            resolved_code = carrier_code
        else:
            resolved_code = label.rate.carrier_code if label.rate else "ups"

        pull = self.config.tracking_counts.get(lab_id, 1)
        events = self._synthesize_events(label, pull)

        newest = events[0] if events else None
        code = newest.status_code if newest else "unknown"
        if code == "DE":
            folded_status = "delivered"
        elif code == "EX":
            folded_status = "error"
        elif code in ("TR", "AT", "IT"):
            folded_status = "in_transit"
        else:
            folded_status = "unknown"

        was_delivered_transition = (folded_status == "delivered" and label.tracking_status != "delivered")
        label.tracking_status = folded_status
        self.config.tracking_counts[lab_id] = pull + 1

        actual_delivery_date = None
        exception_description = None
        if folded_status == "delivered":
            actual_delivery_date = newest.occurred_at
        if folded_status == "error":
            exception_description = "Address problem or delivery exception reported by carrier."

        detail = TrackingDetail(
            tracking_number=tracking_number,
            status_code=code,
            status_description={
                "DE": "Delivered", "EX": "Exception", "LA": "Label Created",
                "TR": "In Transit", "AT": "Arrived", "IT": "In Transit",
            }.get(code, "Unknown"),
            carrier_code=resolved_code,
            tracking_url=f"https://www.{resolved_code}.com/track?tracknum={tracking_number}",
            carrier_status_code=newest.carrier_status_code if newest else "",
            carrier_status_description=newest.carrier_status_description if newest else "",
            ship_date=_iso(_parse_iso(label.ship_date)),
            estimated_delivery_date=label.rate.delivery_date if label.rate else "",
            actual_delivery_date=actual_delivery_date,
            exception_description=exception_description,
            events=[e.model_dump() for e in events],
        )
        if was_delivered_transition:
            self._ledger(label.shipment_id, label.label_id, "tracking.delivered",
                         f"{lab_id}::{actual_delivery_date}")
        return detail.model_dump()

    # ==================================================================
    # Tool 16: create_pickup
    # ==================================================================
    @tool
    def create_pickup(self, warehouse_id: str = None, carrier_id: str = None,
                      pickup_window: dict = None, labels: list = None) -> dict:
        """Schedule carrier collection for a set of completed labels at a warehouse.

        Args:
            warehouse_id: Warehouse id (whs_...).
            carrier_id: Carrier id (car_...).
            pickup_window: {start_at, end_at} ISO 8601; start_at >= today, end_at <= 15:00 local on one ship date.
                Portland OR, Louisville KY and Austin TX use their civil timezones, including DST.
                Other locations require timestamps with one explicit local UTC offset.
            labels: Array of label ids (must all be status completed).

        Returns:
            ScheduledPickup with confirmation_number.
        """
        wh = self.config.warehouses.get(warehouse_id)
        if not wh:
            return self._error("field_validation_error", f"Unknown warehouse {warehouse_id}.")
        if not labels or not isinstance(labels, list) or len(labels) == 0:
            return self._error("field_validation_error", "At least one label must be included.")
        for lid in labels:
            lab = self.config.labels.get(lid)
            if not lab:
                return self._error("labels_not_labeled", f"Label {lid} not found.")
            if lab.status != "completed":
                return self._error("labels_not_labeled", f"Label {lid} is not completed.")

        if not pickup_window or not isinstance(pickup_window, dict):
            return self._error("field_validation_error", "pickup_window is required.")
        start_s, end_s = pickup_window.get("start_at"), pickup_window.get("end_at")
        try:
            start = _parse_iso(start_s)
            end = _parse_iso(end_s)
        except Exception:
            return self._error("field_validation_error", "pickup_window must be valid ISO 8601.")
        now = self._now()
        if start < now:
            return self._error("pickup_window_in_past", "The pickup window start must not be in the past.")

        if end <= start:
            return self._error("field_validation_error", "The pickup window end must follow its start.")

        # Convert UTC instants to the supported warehouse's civil clock before local cutoff.
        from zoneinfo import ZoneInfo
        address = wh.address
        zones = {
            ("US", "portland", "OR"): "America/Los_Angeles",
            ("US", "louisville", "KY"): "America/Kentucky/Louisville",
            ("US", "austin", "TX"): "America/Chicago",
        }
        zone = zones.get((address.country_code.upper(), address.city_locality.strip().lower(),
                          address.state_province.upper()))
        if zone:
            local_start = start.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(zone))
            local_end = end.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(zone))
        else:
            # Other locations require an explicit local offset; do not guess a geographic zone.
            local_start = datetime.fromisoformat(start_s.strip().replace("Z", "+00:00"))
            local_end = datetime.fromisoformat(end_s.strip().replace("Z", "+00:00"))
            if (local_start.tzinfo is None or local_end.tzinfo is None
                    or local_start.utcoffset() != local_end.utcoffset()):
                return self._error("field_validation_error", "Use one explicit local UTC offset for this warehouse.")
        if local_start.date() != local_end.date():
            return self._error("field_validation_error", "The pickup window must stay within one local ship date.")

        policy = self.config.profile.policy_windows
        cutoff_s = policy.pickup_cutoff_local_time
        ch, cm = cutoff_s.split(":")
        cutoff_time = int(ch), int(cm), 0, 0
        end_time = (local_end.hour, local_end.minute, local_end.second, local_end.microsecond)
        if end_time > cutoff_time:
            return self._error("pickup_after_cutoff",
                               "The pickup window must end no later than the carrier cutoff (15:00 local) on the ship date.")

        carrier = self._carrier_by_id(carrier_id)
        if not carrier:
            return self._error("carrier_not_found", "Carrier not found.")

        # pickup conflict
        for pid, pk in self.config.pickups.items():
            if pk.status not in ("scheduled", "confirmed"):
                continue
            if pk.carrier_id != carrier_id:
                continue
            locs = {loc.pickup_location_id for loc in pk.pickup_locations}
            if warehouse_id in locs:
                p_start = _parse_iso(pk.pickup_window.start_at)
                p_end = _parse_iso(pk.pickup_window.end_at)
                if not (end <= p_start or start >= p_end):
                    return self._error("pickup_conflict",
                                       "A pickup already exists for this warehouse+carrier window.")

        pid = self._new_id("pickup")
        now_s = _iso_ms(now)
        confirmation = f"1ZPICKUP{str(len(self.config.pickups) + 1).zfill(5)}"
        pk = ScheduledPickup(
            pickup_id=pid,
            pickup_window=PickupWindow(start_at=_iso(start), end_at=_iso(end)),
            carrier_id=carrier_id,
            status="scheduled",
            confirmation_number=confirmation,
            created_at=now_s,
            pickup_locations=[PickupLocation(pickup_location_id=warehouse_id, carrier=carrier["carrier_code"])],
            label_ids=list(labels),
        )
        self.config.pickups[pid] = pk
        first_lab = self.config.labels.get(labels[0])
        self._ledger(first_lab.shipment_id if first_lab else "", "", "pickup.scheduled", pid)
        out = pk.model_dump()
        out.pop("label_ids", None)
        return out

    # ==================================================================
    # Tool 17: get_pickup
    # ==================================================================
    @tool
    def get_pickup(self, pickup_id: str = None) -> dict:
        """Return one scheduled pickup.

        Args:
            pickup_id: Pickup identifier (sch_...).

        Returns:
            The ScheduledPickup.
        """
        pk = self.config.pickups.get(pickup_id)
        if not pk:
            return self._error("pickup_not_found", "Pickup not found.")
        out = pk.model_dump()
        out.pop("label_ids", None)
        return out

    # ==================================================================
    # Tool 18: list_pickups
    # ==================================================================
    @tool
    def list_pickups(self, status: str = None, warehouse_id: str = None,
                     scheduled_before: str = None, limit: int = 20) -> dict:
        """List scheduled/confirmed/completed/canceled pickups.

        Args:
            status: scheduled|confirmed|completed|canceled.
            warehouse_id: Filter by warehouse (whs_...).
            scheduled_before: ISO 8601; only pickups with start_at before this.
            limit: Maximum rows to return, default 20.

        Returns:
            {pickups, total, request_id, errors}.
        """
        if limit is None:
            limit = 20
        items = list(self.config.pickups.values())
        filtered = []
        for pk in items:
            if status and pk.status != status:
                continue
            if warehouse_id:
                locs = {loc.pickup_location_id for loc in pk.pickup_locations}
                if warehouse_id not in locs:
                    continue
            if scheduled_before:
                try:
                    if not (_parse_iso(pk.pickup_window.start_at) < _parse_iso(scheduled_before)):
                        continue
                except Exception:
                    pass
            filtered.append(pk)
        filtered.sort(key=lambda p: p.pickup_id)
        return {
            "pickups": [{k: v for k, v in pk.model_dump().items() if k != "label_ids"} for pk in filtered[:limit]],
            "total": len(filtered),
            "request_id": self._request_id(),
            "errors": [],
        }

    # ==================================================================
    # Tool 19: create_return_label
    # ==================================================================
    @tool
    def create_return_label(self, forward_label_id: str = None, service_code: str = None,
                            return_reason: str = None) -> dict:
        """Issue a return label against an already-bought forward label.

        Args:
            forward_label_id: Label id of the forward label from buy_label.
            service_code: Optional override service; defaults to the forward label's service.
            return_reason: Optional return reason note.

        Returns:
            The new return Label (is_return_label: true).
        """
        forward = self.config.labels.get(forward_label_id)
        if not forward or forward.status != "completed":
            return self._error("forward_label_not_found",
                               "The forward label was not found or is not completed.")
        ship = self.config.shipments.get(forward.shipment_id)
        if not ship:
            return self._error("forward_label_not_found", "The forward label's shipment was not found.")

        svc = service_code or (forward.rate.service_code if forward.rate else None)
        if not svc:
            return self._error("forward_label_not_found", "No service available for the return label.")
        carrier_code = forward.rate.carrier_code if forward.rate else None
        if carrier_code:
            service = self._service(carrier_code, svc)
            if not service:
                return self._error("service_not_international",
                                   f"Service {svc} is not offered by {carrier_code} for returns.")

        now = self._now()
        lid = self._new_id("label")
        tracking = self._tracking_number(lid)
        download = LabelDownload(
            href=f"https://api.shipengine.com/v1/labels/{lid}/download",
            pdf=f"https://api.shipengine.com/v1/labels/{lid}/download/label.pdf",
            png=f"data:image/png;base64,{lid}",
            zpl=f"https://api.shipengine.com/v1/labels/{lid}/download/label.zpl",
        )
        rate_snapshot = None
        if forward.rate:
            rate_snapshot = forward.rate.model_copy()
        cost = forward.shipment_cost
        return_label = Label(
            label_id=lid, status="completed", shipment_id=forward.shipment_id,
            ship_date=forward.ship_date, created_at=_iso_ms(now),
            shipment_cost=cost, insurance_cost=Money(),
            tracking_number=tracking, tracking_status="unknown",
            rate=rate_snapshot, label_download=download,
            is_return_label=True,
        )
        self.config.labels[lid] = return_label
        forward.return_label_id = lid
        self.config.tracking_counts[lid] = 1
        self._ledger(forward.shipment_id, lid, "label.purchased", lid)
        return return_label.model_dump()

    # ==================================================================
    # Tool 20: create_claim
    # ==================================================================
    @tool
    def create_claim(self, label_id: str = None, claim_amount: dict = None,
                     claim_reason: str = None, description: str = None,
                     supporting_documents: list = None) -> dict:
        """File a loss/damage claim against a delivered label.

        Args:
            label_id: Delivered label id.
            claim_amount: Money {amount, currency} being claimed.
            claim_reason: From claim_reasons table.
            description: Free-text description.
            supporting_documents: Array of document references.

        Returns:
            The created Claim.
        """
        lab = self.config.labels.get(label_id)
        if not lab:
            return self._error("label_not_delivered", "Claims may only be filed against delivered labels.",
                               "No label with that id.")
        if lab.tracking_status != "delivered":
            return self._error("label_not_delivered", "Claims may only be filed against delivered labels.")

        reasons = {r[0] for r in self.CLAIM_REASONS}
        if claim_reason not in reasons:
            return self._error("field_validation_error", f"Invalid claim_reason {claim_reason!r}.")

        if not claim_amount or not isinstance(claim_amount, dict):
            return self._error("field_validation_error", "claim_amount is required.")
        amt = self._money_factory(claim_amount)
        if amt.amount <= 0:
            return self._error("field_validation_error", "claim_amount must be positive.")

        ship = self.config.shipments.get(lab.shipment_id)
        carrier_id = lab.rate.carrier_id if lab.rate else (ship.carrier_id if ship else "")

        # open claim check
        for cid, clm in self.config.claims.items():
            if clm.label_id == label_id and clm.status in ("pending", "in_review", "approved", "settled"):
                return self._error("duplicate_claim", f"An open claim already exists for label {label_id}.")

        policy = self.config.profile.policy_windows
        now = self._now()
        events = self._synthesize_events(lab, 4)
        delivered_ev = next((e for e in events if e.status_code == "DE"), None)
        if delivered_ev:
            basis_str = delivered_ev.occurred_at
            basis_dt = _parse_iso(basis_str)
        else:
            edd = _parse_iso(lab.rate.delivery_date) if lab.rate and lab.rate.delivery_date else _parse_iso(lab.ship_date)
            basis_dt = edd
            basis_str = _iso(basis_dt)

        claim_due = basis_dt + timedelta(days=policy.claim_filing_days)
        if now > claim_due:
            return self._error("claim_window_expired",
                               f"The claim-filing window (270 days from {basis_str}) has expired.")

        filed_at = now
        carrier_response_due = filed_at + timedelta(days=policy.carrier_investigation_days)

        cid = self._new_id("claim")
        clm = Claim(
            claim_id=cid, status="pending", label_id=label_id,
            shipment_id=lab.shipment_id, carrier_id=carrier_id,
            claim_amount=amt, claim_reason=claim_reason,
            description=description or "", supporting_documents=list(supporting_documents or []),
            filed_at=_iso_ms(filed_at), filed_by="shipper",
            basis_delivery_date=_date_iso(basis_dt),
            claim_due_at=_date_iso(claim_due),
            carrier_response_due_at=_date_iso(carrier_response_due),
            responded_at=None, carrier_decision=None, payment_reference=None,
        )
        self.config.claims[cid] = clm
        self._ledger(lab.shipment_id, label_id, "claim.filed", cid)
        return clm.model_dump()

    # ==================================================================
    # Tool 21: get_claim
    # ==================================================================
    @tool
    def get_claim(self, claim_id: str = None) -> dict:
        """Return one claim's status, due dates and carrier decision.

        Args:
            claim_id: Claim identifier (clm_...).

        Returns:
            The Claim.
        """
        clm = self.config.claims.get(claim_id)
        if not clm:
            return self._error("claim_not_found", "Claim not found.")
        return clm.model_dump()

    # ==================================================================
    # Tool 22: list_claims
    # ==================================================================
    @tool
    def list_claims(self, status: str = None, filed_after: str = None,
                    limit: int = 20) -> dict:
        """List claims by status and filed-after window.

        Args:
            status: pending|in_review|approved|rejected|settled.
            filed_after: ISO 8601; only claims filed after this.
            limit: Maximum rows to return, default 20.

        Returns:
            {claims, total, request_id, errors}.
        """
        if limit is None:
            limit = 20
        items = list(self.config.claims.values())
        filtered = []
        for clm in items:
            if status and clm.status != status:
                continue
            if filed_after:
                try:
                    if _parse_iso(clm.filed_at) <= _parse_iso(filed_after):
                        continue
                except Exception:
                    pass
            filtered.append(clm)
        filtered.sort(key=lambda c: c.claim_id)
        return {
            "claims": [c.model_dump() for c in filtered[:limit]],
            "total": len(filtered),
            "request_id": self._request_id(),
            "errors": [],
        }

    # ==================================================================
    # Tool 23: respond_to_claim_decision
    # ==================================================================
    @tool
    def respond_to_claim_decision(self, claim_id: str = None, carrier_decision: str = None,
                                  payment_reference: str = None,
                                  responded_at: str = None) -> dict:
        """Record the carrier's decision on a claim.

        Args:
            claim_id: Claim identifier (clm_...).
            carrier_decision: investigating|approved|rejected|settled.
            payment_reference: Payment reference, required when carrier_decision is settled.
            responded_at: ISO 8601 timestamp of the decision.

        Returns:
            The updated Claim.
        """
        clm = self.config.claims.get(claim_id)
        if not clm:
            return self._error("claim_not_found", "Claim not found.")
        if clm.status not in ("pending", "in_review"):
            return self._error("claim_not_in_decision",
                               "This claim is not in a state that accepts a carrier decision.")
        valid = {"investigating", "approved", "rejected", "settled"}
        if carrier_decision not in valid:
            return self._error("field_validation_error", f"Invalid carrier_decision {carrier_decision!r}.")
        if carrier_decision == "settled" and not payment_reference:
            return self._error("field_validation_error", "A payment_reference is required when settling a claim.")

        # Strictly validate responded_at (impossible dates such as 2025-02-31 are refused).
        responded = None
        if responded_at:
            try:
                parsed = _parse_iso(responded_at)
            except Exception:
                return self._error("field_validation_error",
                                   "responded_at must be a valid ISO 8601 datetime.")
            # Re-serialize to strip fractional seconds and enforce canonical form.
            responded = _iso(parsed)

        if carrier_decision == "investigating":
            clm.status = "in_review"
        elif carrier_decision == "approved":
            clm.status = "approved"
        elif carrier_decision == "rejected":
            clm.status = "rejected"
        elif carrier_decision == "settled":
            clm.status = "settled"
            clm.payment_reference = payment_reference

        clm.carrier_decision = carrier_decision
        clm.responded_at = responded if responded else _iso_ms(self._now())
        self._ledger(clm.shipment_id, clm.label_id, "claim.decision", claim_id)
        return clm.model_dump()

    # ==================================================================
    # Tool 24: list_deadlines
    # ==================================================================
    @tool
    def list_deadlines(self, category: str = None, subject_id: str = None,
                       horizon_hours: int = None, include_overdue: bool = True) -> dict:
        """List the dated obligation inventory across shipments, labels, pickups and claims.

        Args:
            category: ship|delivery|pickup|claim.
            subject_id: Filter obligations to one entity id.
            horizon_hours: Only obligations due within this many hours.
            include_overdue: Include overdue obligations (default true).

        Returns:
            {deadlines, request_id, errors}.
        """
        if horizon_hours is not None and horizon_hours < 0:
            return self._error("field_validation_error", "horizon_hours must be non-negative.")
        deadlines = self._derive_deadlines()
        filtered = []
        for d in deadlines:
            if category and d["category"] != category:
                continue
            if subject_id and d["subject_id"] != subject_id:
                continue
            if not include_overdue and d["status"] == "overdue":
                continue
            if horizon_hours is not None and d["hours_remaining"] > horizon_hours:
                continue
            filtered.append(d)
        return {
            "deadlines": filtered,
            "request_id": self._request_id(),
            "errors": [],
        }

    # ==================================================================
    # Tool 25: check_shipment_compliance
    # ==================================================================
    @tool
    def check_shipment_compliance(self, shipment_id: str = None,
                                  horizon_hours: int = None) -> dict:
        """Audit a shipment: recompute every clock and cross-check ledger vs label/tracking state.

        Args:
            shipment_id: Shipment identifier (se-...).
            horizon_hours: Optional horizon for flagging upcoming deadlines.

        Returns:
            Compliance report {shipment_id, compliant, violations, warnings, deadlines}.
        """
        ship = self.config.shipments.get(shipment_id)
        if not ship:
            return self._error("shipment_not_found", "Shipment not found.")
        if horizon_hours is not None and horizon_hours < 0:
            return self._error("field_validation_error", "horizon_hours must be non-negative.")

        policy = self.config.profile.policy_windows
        now = self._now()
        violations = []
        warnings = []

        def _has_ledger(ev_type, payload_ref=None, label_id=None, shipment_id=None):
            for ev in self.config.ledger:
                if ev.type != ev_type:
                    continue
                if payload_ref is not None and ev.payload_ref != payload_ref:
                    continue
                if label_id is not None and ev.label_id != label_id:
                    continue
                if shipment_id is not None and ev.shipment_id != shipment_id:
                    continue
                return True
            return False

        if ship.label_id:
            lab = self.config.labels.get(ship.label_id)
            if not lab:
                violations.append({"code": "ledger_mismatch",
                                   "message": "Label referenced but not present in label store."})
            else:
                if not _has_ledger("label.purchased", payload_ref=ship.label_id):
                    violations.append({"code": "ledger_mismatch",
                                       "message": "Missing label.purchased ledger event for the shipment's label."})
                if lab.tracking_status == "delivered" and not _has_ledger("tracking.delivered", label_id=ship.label_id):
                    violations.append({"code": "ledger_mismatch",
                                       "message": "Label is delivered but no tracking.delivered ledger event exists."})
                if lab.tracking_status == "delivered":
                    events = self._synthesize_events(lab, 4)
                    if not any(e.status_code == "DE" for e in events):
                        violations.append({"code": "ledger_mismatch",
                                           "message": "Delivered label has no delivered tracking event."})
        else:
            if _has_ledger("label.purchased", shipment_id=ship.shipment_id):
                violations.append({"code": "ledger_mismatch",
                                   "message": "label.purchased ledger exists but shipment has no label."})

        # ship_date not past
        if _parse_iso(ship.ship_date).date() < _parse_iso(self.config.current_time).date():
            violations.append({"code": "ship_date_in_past", "message": "Ship date is in the past."})

        if not ship.confirmed:
            violations.append({"code": "shipment_not_confirmed",
                               "message": "Shipment is not confirmed; a label cannot be purchased."})

        deadlines = self._derive_deadlines()
        for d in deadlines:
            if d["subject_id"] in (ship.label_id, ship.shipment_id):
                if d["status"] == "overdue" and d["category"] == "delivery" and "guarantee breach" in d.get("consequence", ""):
                    violations.append({"code": "guarantee_breach", "message": d["consequence"]})
                elif d["status"] == "overdue":
                    warnings.append({"code": "overdue", "message": d["obligation"]})

        for cid, clm in self.config.claims.items():
            if clm.label_id == (ship.label_id or ""):
                if _parse_iso(clm.carrier_response_due_at) < now and clm.status in ("pending", "in_review"):
                    warnings.append({"code": "carrier_response_overdue",
                                     "message": f"Carrier response to claim {cid} is overdue."})

        compliant = len(violations) == 0

        return {
            "shipment_id": shipment_id,
            "compliant": compliant,
            "violations": violations,
            "warnings": warnings,
            "deadlines": deadlines,
        }


TOOL_CLASS = ParcelCarrierOperationsDesk

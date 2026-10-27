from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------


def _parse_dt(s: str):
    """Parse an RFC3339/ISO-8601 string into a naive-UTC datetime."""
    s = s.strip()
    if not s:
        raise ValueError("empty datetime")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        dt = datetime.strptime(s[:10], "%Y-%m-%d")
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc)
    return dt.replace(tzinfo=None)


def _fmt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _add_days(ts: str, days: int) -> str:
    dt = _parse_dt(ts)
    return _fmt(dt + timedelta(days=days))


def _add_hours(ts: str, hours: float) -> str:
    dt = _parse_dt(ts)
    return _fmt(dt + timedelta(hours=hours))


# --- Sub-object models ------------------------------------------------------


class Verifications(BaseModel):
    delivery: Optional[dict] = Field(default=None, description="Delivery verification result")


class TrackingLocation(BaseModel):
    city: str = Field(default="", description="Scan city")
    state: str = Field(default="", description="Scan state")
    zip: str = Field(default="", description="Scan postal code")
    country: str = Field(default="", description="Scan country")


class TrackingDetail(BaseModel):
    object: str = Field(default="TrackingDetail", description="Object type")
    message: str = Field(default="", description="Event message")
    status: str = Field(default="", description="Tracker status at this event")
    datetime: str = Field(default="", description="RFC3339 event time")
    source: str = Field(default="", description="Carrier source")
    tracking_location: TrackingLocation = Field(default_factory=lambda: TrackingLocation())


class CarrierDetail(BaseModel):
    object: str = Field(default="CarrierDetail", description="Object type")
    service: Optional[str] = Field(default=None, description="Carrier service")
    container_type: Optional[str] = Field(default=None, description="Container type")
    est_delivery_date_local: Optional[str] = Field(default=None, description="Local estimate")


class Address(BaseModel):
    id: str = Field(..., description="adr_* identifier")
    object: str = Field(default="Address", description="Object type")
    mode: str = Field(default="test", description="Mode")
    name: Optional[str] = Field(default=None, description="Recipient/sender name")
    company: Optional[str] = Field(default=None, description="Company name")
    phone: Optional[str] = Field(default=None, description="Contact phone")
    email: Optional[str] = Field(default=None, description="Contact email")
    street1: str = Field(..., description="Primary street line")
    street2: Optional[str] = Field(default=None, description="Secondary street line")
    city: str = Field(..., description="City")
    state: str = Field(..., description="State/province code")
    zip: str = Field(..., description="Postal code")
    country: str = Field(default="US", description="ISO 3166-1 alpha-2")
    residential: bool = Field(default=False, description="Residential flag")
    verify: bool = Field(default=False, description="Verification requested")
    verifications: Verifications = Field(default_factory=Verifications, description="Verification results")
    created_at: Optional[str] = Field(default=None, description="RFC3339 creation timestamp")
    idempotency_key: Optional[str] = Field(default=None, description="Request idempotency key, if provided")


class Parcel(BaseModel):
    id: str = Field(..., description="prcl_* identifier")
    object: str = Field(default="Parcel", description="Object type")
    mode: str = Field(default="test", description="Mode")
    predefined_package: Optional[str] = Field(default=None, description="Standard package enum")
    length: Optional[float] = Field(default=None, ge=0, description="Length inches")
    width: Optional[float] = Field(default=None, ge=0, description="Width inches")
    height: Optional[float] = Field(default=None, ge=0, description="Height inches")
    weight: float = Field(..., ge=0, description="Weight in ounces")
    created_at: Optional[str] = Field(default=None, description="RFC3339 creation timestamp")


class CustomsItem(BaseModel):
    id: str = Field(..., description="cstitem_* identifier")
    object: str = Field(default="CustomsItem", description="Object type")
    description: str = Field(default="", description="Item description")
    quantity: int = Field(..., ge=0, description="Quantity, must be > 0")
    weight: float = Field(default=0, ge=0, description="Weight in ounces")
    value: str = Field(default="0", description="Declared value in minor units (string)")
    hs_tariff_number: Optional[str] = Field(default=None, description="HS tariff code")
    origin_country: str = Field(default="US", description="ISO country of origin")
    currency: str = Field(default="USD", description="Currency code")


class CustomsInfo(BaseModel):
    id: str = Field(..., description="cstinfo_* identifier")
    object: str = Field(default="CustomsInfo", description="Object type")
    mode: str = Field(default="test", description="Mode")
    customs_certify: bool = Field(default=False, description="Certification flag")
    customs_signer: Optional[str] = Field(default=None, description="Certifying signer name")
    contents_type: Optional[str] = Field(default=None, description="Contents type enum")
    contents_explanation: Optional[str] = Field(default=None, description="Contents explanation")
    restriction_type: str = Field(default="none", description="Restriction type enum")
    non_delivery_option: str = Field(default="return", description="Non-delivery option enum")
    eel_pfc: Optional[str] = Field(default=None, description="Export filing code")
    customs_items: List[CustomsItem] = Field(default_factory=list, description="Embedded CustomsItem objects")
    created_at: Optional[str] = Field(default=None, description="RFC3339 creation timestamp")


class Rate(BaseModel):
    id: str = Field(..., description="rate_* identifier")
    object: str = Field(default="Rate", description="Object type")
    mode: str = Field(default="test", description="Mode")
    service: str = Field(..., description="Carrier service name")
    carrier: str = Field(..., description="Carrier name")
    rate: str = Field(..., description="Price in USD as string")
    currency: str = Field(default="USD", description="Always USD")
    retail_rate: Optional[str] = Field(default=None, description="Retail price")
    list_rate: Optional[str] = Field(default=None, description="List price")
    delivery_days: Optional[int] = Field(default=None, description="Nominal delivery days")
    delivery_date: Optional[str] = Field(default=None, description="ISO delivery date")
    delivery_date_guaranteed: Optional[bool] = Field(default=False, description="Guaranteed date")
    est_delivery_days: Optional[int] = Field(default=None, description="Estimated delivery days")
    carrier_account_id: Optional[str] = Field(default=None, description="Pricing carrier account id")
    shipment_id: Optional[str] = Field(default=None, description="Owning shipment id")
    created_at: Optional[str] = Field(default=None, description="RFC3339 creation timestamp")


class PostageLabel(BaseModel):
    id: str = Field(..., description="pl_* identifier")
    object: str = Field(default="PostageLabel", description="Object type")
    label_url: str = Field(default="", description="URL to PNG label")
    label_file_type: str = Field(default="PNG", description="PNG or ZPL")
    label_zpl_url: Optional[str] = Field(default=None, description="URL to ZPL variant")
    integrated_form: Optional[str] = Field(default=None, description="Integrated form data")


class Tracker(BaseModel):
    id: str = Field(..., description="trk_* identifier")
    object: str = Field(default="Tracker", description="Object type")
    mode: str = Field(default="test", description="Mode")
    tracking_code: str = Field(..., description="Carrier tracking barcode")
    status: str = Field(default="unknown", description="Tracker status enum")
    status_detail: str = Field(default="unknown", description="Detailed status label")
    carrier: Optional[str] = Field(default=None, description="Carrier name")
    public_url: Optional[str] = Field(default=None, description="Public tracking URL")
    signed_by: Optional[str] = Field(default=None, description="Signer name when delivered")
    weight: Optional[str] = Field(default=None, description="Delivered weight as string")
    est_delivery_date: Optional[str] = Field(default=None, description="Estimated delivery date ISO")
    is_return: bool = Field(default=False, description="Return shipment flag")
    tracking_details: List[TrackingDetail] = Field(default_factory=list, description="Chronological events")
    carrier_detail: Optional[dict] = Field(default=None, description="Carrier detail meta")
    created_at: Optional[str] = Field(default=None, description="RFC3339 creation timestamp")
    updated_at: Optional[str] = Field(default=None, description="RFC3339 last-update")


class Insurance(BaseModel):
    id: str = Field(..., description="ins_* identifier")
    object: str = Field(default="Insurance", description="Object type")
    mode: str = Field(default="test", description="Mode")
    amount: str = Field(..., description="Insured amount in minor units (string)")
    provider: str = Field(default="CarrierInsurance", description="Insurance provider")
    tracking_code: Optional[str] = Field(default=None, description="Tracking code insured")
    to_address: Optional[dict] = Field(default=None, description="Destination address")
    from_address: Optional[dict] = Field(default=None, description="Origin address")
    carrier: Optional[str] = Field(default=None, description="Carrier name")
    status: str = Field(default="pending", description="Insurance status enum")
    shipment_id: Optional[str] = Field(default=None, description="Owning shipment id")
    created_at: Optional[str] = Field(default=None, description="RFC3339 creation timestamp")


class ClaimEvidenceItem(BaseModel):
    id: str = Field(..., description="Evidence file id")
    file_type: str = Field(default="pdf", description="File type")
    created_at: Optional[str] = Field(default=None, description="RFC3339 timestamp")


class RefundObj(BaseModel):
    id: str = Field(..., description="Refund id")
    amount: str = Field(default="", description="Refund amount")
    status: str = Field(default="paid", description="Refund status")


class Claim(BaseModel):
    id: str = Field(..., description="clm_* identifier")
    object: str = Field(default="Claim", description="Object type")
    mode: str = Field(default="test", description="Mode")
    insurance_id: Optional[str] = Field(default=None, description="ins_* id if attached")
    tracking_code: Optional[str] = Field(default=None, description="Tracking code")
    carrier: Optional[str] = Field(default=None, description="Carrier name")
    type: str = Field(..., description="Claim type enum")
    status: str = Field(default="awaiting_to_receive_fundamentals", description="Claim status enum")
    reason: Optional[str] = Field(default=None, description="Claim reason enum")
    incident_date: Optional[str] = Field(default=None, description="ISO date of incident/delivery")
    estimated_refund_amount: Optional[str] = Field(default=None, description="Estimated refund cents")
    total_refund_amount: Optional[str] = Field(default=None, description="Paid refund cents")
    payer: Optional[str] = Field(default=None, description="Paying carrier")
    claimant: Optional[dict] = Field(default=None, description="Claimant map")
    evidence: List[ClaimEvidenceItem] = Field(default_factory=list, description="Evidence attachments")
    refund: Optional[dict] = Field(default=None, description="Refund object when settled")
    shipment_id: Optional[str] = Field(default=None, description="Owning shipment id")
    created_at: Optional[str] = Field(default=None, description="RFC3339 creation timestamp")
    updated_at: Optional[str] = Field(default=None, description="RFC3339 last-update")


class CarrierAccount(BaseModel):
    id: str = Field(..., description="ca_* identifier")
    object: str = Field(default="CarrierAccount", description="Object type")
    type: Literal["USPSAccount", "FedexAccount", "UpsAccount", "DhlEcommerceAccount", "OnTracAccount"] = Field(..., description="Carrier type enum")
    reference: Optional[str] = Field(default=None, description="Operator reference")
    description: Optional[str] = Field(default=None, description="Human description")
    billing_type: str = Field(default="carrier", description="carrier or ezp")
    credentials: dict = Field(default_factory=dict, description="Masked credential object")
    operational_status: str = Field(default="enabled", description="enabled|disabled|review")
    created_at: Optional[str] = Field(default=None, description="RFC3339 creation timestamp")


class PolicyWindows(BaseModel):
    international_departure_notice_days: int = Field(default=3, ge=0)
    claim_filing_deadline_days: Dict[str, int] = Field(default_factory=dict, description="Per-carrier claim window days")
    blank_label_refund_window_days: int = Field(default=7, ge=0)
    precarrier_investigation_days: int = Field(default=30, ge=0)
    carrier_parameter_update_days: int = Field(default=30, ge=0)


class WorkspaceProfile(BaseModel):
    name: str = Field(default="Aptify Ops Desk", description="Workspace display name")
    organization_name: str = Field(default="Aptify Fulfillment", description="Organization legal name")
    easy_post_account_id: str = Field(default="ep_123456", description="Aggregator account id")
    api_version: str = Field(default="v2", description="API version")
    production: bool = Field(default=False, description="Test mode flag")
    label_formats: List[str] = Field(default=["PNG", "ZPL"], description="Supported label formats")
    default_carrier_accounts: List[str] = Field(default=["ca_111111", "ca_222222"], description="Default ca_* ids")
    default_insurance_provider: str = Field(default="CarrierInsurance", description="Default insurance provider")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Policy windows")


class Shipment(BaseModel):
    id: str = Field(..., description="shp_* identifier")
    object: str = Field(default="Shipment", description="Object type")
    mode: str = Field(default="test", description="Mode")
    to_address: dict = Field(default_factory=dict, description="Embedded to Address")
    from_address: dict = Field(default_factory=dict, description="Embedded from Address")
    parcel: dict = Field(default_factory=dict, description="Embedded Parcel")
    carrier_accounts: List[dict] = Field(default_factory=list, description="Considered carrier accounts")
    customs_info: Optional[dict] = Field(default=None, description="Embedded CustomsInfo")
    options: dict = Field(default_factory=dict, description="Options map")
    rates: List[Rate] = Field(default_factory=list, description="Available rates")
    selected_rate: Optional[Rate] = Field(default=None, description="Rate chosen at buy")
    postage_label: Optional[PostageLabel] = Field(default=None, description="Minted PostageLabel")
    tracker: Optional[Tracker] = Field(default=None, description="Tracker object")
    insurance: Optional[Insurance] = Field(default=None, description="Bought Insurance")
    reference: Optional[str] = Field(default=None, description="Order reference")
    status: str = Field(default="created", description="created|purchased")
    refund_status: Optional[str] = Field(default=None, description="refund state")
    is_return: bool = Field(default=False, description="Return shipment flag")
    buy_rate: Optional[str] = Field(default=None, description="Selected rate price")
    batch_id: Optional[str] = Field(default=None, description="Batch id (null)")
    message: Optional[str] = Field(default=None, description="Warning message")
    created_at: Optional[str] = Field(default=None, description="RFC3339 creation timestamp")
    updated_at: Optional[str] = Field(default=None, description="RFC3339 last-update timestamp")


class DeskEvent(BaseModel):
    event_id: str = Field(..., description="Unique event id")
    entity_ref: str = Field(..., description="Entity id the event concerns")
    type: str = Field(..., description="Event type")
    source: str = Field(default="api", description="api or webhook")
    created_at: Optional[str] = Field(default=None, description="RFC3339 event time")
    payload_ref: Optional[str] = Field(default=None, description="Reference into state")


# --- Main model -------------------------------------------------------------


class FreightShipMainModel(BaseModel):
    """Top-level scenario model holding the full freight desk state."""
    current_time: str = Field(
        default="2026-01-12T00:00:00Z",
        description="Current time as RFC3339; the single clock all derivations read",
    )
    profile: WorkspaceProfile = Field(default_factory=WorkspaceProfile, description="Desk seed profile")

    # Record collections keyed by id
    carrier_accounts: Dict[str, CarrierAccount] = Field(default_factory=dict, description="Onboarded carrier accounts")
    addresses: Dict[str, Address] = Field(default_factory=dict, description="Addresses by adr_* id")
    parcels: Dict[str, Parcel] = Field(default_factory=dict, description="Parcels by prcl_* id")
    customs_info: Dict[str, CustomsInfo] = Field(default_factory=dict, description="CustomsInfo by cstinfo_* id")
    shipments: Dict[str, Shipment] = Field(default_factory=dict, description="Shipments by shp_* id")
    trackers: Dict[str, Tracker] = Field(default_factory=dict, description="Trackers by trk_* id")
    insurances: Dict[str, Insurance] = Field(default_factory=dict, description="Insurance by ins_* id")
    claims: Dict[str, Claim] = Field(default_factory=dict, description="Claims by clm_* id")
    events: List[DeskEvent] = Field(default_factory=list, description="Append-only DeskEvent ledger")

    carrier_account_counter: int = Field(default=0, ge=0, description="Next ca_* numeric suffix")
    address_counter: int = Field(default=0, ge=0, description="Next adr_* numeric suffix")
    parcel_counter: int = Field(default=0, ge=0, description="Next prcl_* numeric suffix")
    customs_info_counter: int = Field(default=0, ge=0, description="Next cstinfo_* numeric suffix")
    shipment_counter: int = Field(default=0, ge=0, description="Next shp_* numeric suffix")
    tracker_counter: int = Field(default=0, ge=0, description="Next trk_* numeric suffix")
    insurance_counter: int = Field(default=0, ge=0, description="Next ins_* numeric suffix")
    claim_counter: int = Field(default=0, ge=0, description="Next clm_* numeric suffix")
    postage_label_counter: int = Field(default=0, ge=0, description="Next pl_* numeric suffix")
    rate_counter: int = Field(default=0, ge=0, description="Next rate_* numeric suffix")
    event_counter: int = Field(default=0, ge=0, description="Next evt_* numeric suffix")
    customs_item_counter: int = Field(default=0, ge=0, description="Next cstitem_* numeric suffix")


DATABASE_SCHEMA = [
    PolicyWindows, TrackingLocation, TrackingDetail, CarrierDetail, Verifications, Address,
    Parcel, CustomsItem, CustomsInfo, Rate, PostageLabel, Tracker, Insurance,
    ClaimEvidenceItem, RefundObj, Claim, CarrierAccount, WorkspaceProfile, Shipment,
    DeskEvent, FreightShipMainModel,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------


class FreightShipOperationsDesk:
    def __init__(self, config: dict):
        self.config = FreightShipMainModel(**config)
        # Seed reference carrier accounts so the default world can create shipments
        # and register addresses/parcels reachable from an empty config.
        if not self.config.carrier_accounts:
            seed_cas = {
                "ca_111111": {"type": "USPSAccount", "reference": "USPS-PROD", "description": "USPS Production"},
                "ca_222222": {"type": "FedexAccount", "reference": "FDX-PROD", "description": "FedEx Production"},
            }
            for cid, vals in seed_cas.items():
                self.config.carrier_accounts[cid] = CarrierAccount(
                    id=cid,
                    type=vals["type"],
                    reference=vals["reference"],
                    description=vals["description"],
                    billing_type="carrier",
                    credentials={"key": "****"},
                    operational_status="enabled",
                    created_at=self.config.current_time,
                )
        # Seed the profile default carrier accounts if empty with the fixtures.
        if not self.config.profile.default_carrier_accounts:
            self.config.profile.default_carrier_accounts = list(self.config.carrier_accounts.keys())

    def _advance_counters(self) -> None:
        """Keep counters above the largest seeded suffix so IDs never collide (run on allocation)."""
        for counter_attr, prefix in (
            ("carrier_account_counter", "ca_"),
            ("address_counter", "adr_"),
            ("parcel_counter", "prcl_"),
            ("customs_info_counter", "cstinfo_"),
            ("shipment_counter", "shp_"),
            ("tracker_counter", "trk_"),
            ("insurance_counter", "ins_"),
            ("claim_counter", "clm_"),
        ):
            coll = {
                "ca_": self.config.carrier_accounts,
                "adr_": self.config.addresses,
                "prcl_": self.config.parcels,
                "cstinfo_": self.config.customs_info,
                "shp_": self.config.shipments,
                "trk_": self.config.trackers,
                "ins_": self.config.insurances,
                "clm_": self.config.claims,
            }[prefix]
            maxn = 0
            for key in coll.keys():
                if key.startswith(prefix) and key[len(prefix):].isdigit():
                    maxn = max(maxn, int(key[len(prefix):]))
            cur = getattr(self.config, counter_attr)
            if maxn + 1 > cur:
                setattr(self.config, counter_attr, maxn + 1)

    # ---------- ID helpers ---------------------------------------------------

    def _next_id(self, counter_attr: str, prefix: str, taken: List[str]) -> str:
        self._advance_counters()
        n = getattr(self.config, counter_attr)
        while f"{prefix}{n}" in taken:
            n += 1
        setattr(self.config, counter_attr, n + 1)
        return f"{prefix}{n}"

    # ---------- Reference data ------------------------------------------------

    def _reference_data(self) -> dict:
        return {
            "carrier_types": [
                {"type": "USPSAccount", "carrier": "USPS"},
                {"type": "FedexAccount", "carrier": "FedEx"},
                {"type": "UpsAccount", "carrier": "UPS"},
                {"type": "DhlEcommerceAccount", "carrier": "DHL eCommerce"},
                {"type": "OnTracAccount", "carrier": "OnTrac"},
            ],
            "services": [
                {"carrier": "USPS", "service": "Priority", "delivery_days": 3},
                {"carrier": "USPS", "service": "Priority Mail Express", "delivery_days": 1},
                {"carrier": "USPS", "service": "Priority Mail International", "delivery_days": 7},
                {"carrier": "USPS", "service": "Ground Advantage", "delivery_days": 4},
                {"carrier": "USPS", "service": "Parcel Select", "delivery_days": 5},
                {"carrier": "USPS", "service": "Media Mail", "delivery_days": 6},
                {"carrier": "FedEx", "service": "Ground", "delivery_days": 4},
                {"carrier": "FedEx", "service": "Express Saver", "delivery_days": 3},
                {"carrier": "FedEx", "service": "2Day", "delivery_days": 2},
                {"carrier": "FedEx", "service": "Overnight", "delivery_days": 1},
                {"carrier": "FedEx", "service": "SmartPost", "delivery_days": 6},
                {"carrier": "UPS", "service": "Ground", "delivery_days": 4},
                {"carrier": "UPS", "service": "3 Day Select", "delivery_days": 3},
                {"carrier": "UPS", "service": "2nd Day Air", "delivery_days": 2},
                {"carrier": "UPS", "service": "Next Day Air", "delivery_days": 1},
                {"carrier": "OnTrac", "service": "Ground", "delivery_days": 3},
                {"carrier": "DHL eCommerce", "service": "Ground", "delivery_days": 5},
            ],
            "predefined_packages": [
                "Parcel", "LargeFlatRateBox", "MediumFlatRateBox", "SmallFlatRateBox",
                "RegionalRateBoxA", "RegionalRateBoxB", "FlatRateEnvelope",
                "LegalFlatRateEnvelope", "PaddedFlatRateEnvelope", "Box1", "Irregular", "",
            ],
            "tracker_statuses": [
                {"status": "unknown", "message": "Label created, awaiting carrier scan"},
                {"status": "pre_transit", "message": "Shipping label created, awaiting item"},
                {"status": "in_transit", "message": "Package in transit"},
                {"status": "out_for_delivery", "message": "Out for delivery"},
                {"status": "delivered", "message": "Delivered"},
                {"status": "available_for_pickup", "message": "Available for pickup"},
                {"status": "return_to_sender", "message": "Returning to sender"},
                {"status": "undelivered", "message": "Undeliverable"},
                {"status": "delivery_failed", "message": "Delivery failed"},
            ],
            "claim_types": [
                "damage", "loss", "multiple_lost_packages", "multiple_damaged_packages",
                "theft", "general",
            ],
            "claim_statuses": [
                "awaiting_to_receive_fundamentals", "pending", "insurance_requested",
                "evidence_review", "settlement_decided", "complete", "declined",
                "employee_related_canceled",
            ],
            "claim_reasons": [
                "package_lost", "package_damaged_on_arrival", "package_damaged_in_transit",
                "package_stolen", "package_empty_on_arrival", "contents_partially_missing",
                "contents_damaged", "package_never_arrived", "package_delayed_missing_contents",
                "multiple_packages_lost",
            ],
            "contents_types": ["merchandise", "sample", "gift", "documents", "returned_goods"],
            "restriction_types": ["none", "quarantine", "sanitary_phytosanitary_inspection", "other"],
            "non_delivery_options": ["return", "abandon"],
            "insurance_statuses": [
                "draft", "requires_auth", "pending", "success", "failed", "cancelled", "error", "void",
            ],
            "refund_statuses": ["submitted", "refunded", "rejected"],
            "error_codes": [
                "ADDRESS.VERIFICATION_FAILED", "SHIPMENT.NO_RATES", "BUY_SHIPMENT_INVALID_RATE",
                "RATE_UNSELECTABLE", "CARRIER_ACCOUNT.CREDENTIALS_INVALID",
                "PARCEL.WEIGHT_INVALID", "CUSTOMS_INFO.RECIPIENT_OR_SENDER.CUSTOMS_INFO_REQUIRED",
                "INSURANCE.AMOUNT_INVALID", "INSURANCE.NOT_ELIGIBLE", "CLAIM.INCIDENT_AFTER_DEADLINE",
                "CLAIM.TYPE_INVALID", "REFUND_LABEL_ALREADY_IN_TRANSIT",
                "TRACKER.CARRIER_NOT_SUPPORTED", "CARRIER_ACCOUNT.TYPE_INVALID",
                "PARCEL.DIMENSIONS_INVALID", "CUSTOMS_INFO.CONTENTS_TYPE_INVALID",
                "CLAIM.EVIDENCE_REQUIRED",
            ],
            "rate_table": [
                {"carrier": "USPS", "service": "Priority", "base": 16.75, "delivery_days": 3},
                {"carrier": "USPS", "service": "Priority Mail Express", "base": 26.90, "delivery_days": 1},
                {"carrier": "USPS", "service": "Priority Mail International", "base": 30.50, "delivery_days": 7},
                {"carrier": "USPS", "service": "Ground Advantage", "base": 7.50, "delivery_days": 4},
                {"carrier": "USPS", "service": "Parcel Select", "base": 9.25, "delivery_days": 5},
                {"carrier": "USPS", "service": "Media Mail", "base": 4.50, "delivery_days": 6},
                {"carrier": "FedEx", "service": "Ground", "base": 18.34, "delivery_days": 4},
                {"carrier": "FedEx", "service": "Express Saver", "base": 24.10, "delivery_days": 3},
                {"carrier": "FedEx", "service": "2Day", "base": 28.75, "delivery_days": 2},
                {"carrier": "FedEx", "service": "Overnight", "base": 45.20, "delivery_days": 1},
                {"carrier": "FedEx", "service": "SmartPost", "base": 8.10, "delivery_days": 6},
                {"carrier": "UPS", "service": "Ground", "base": 15.90, "delivery_days": 4},
                {"carrier": "UPS", "service": "3 Day Select", "base": 22.40, "delivery_days": 3},
                {"carrier": "UPS", "service": "2nd Day Air", "base": 26.85, "delivery_days": 2},
                {"carrier": "UPS", "service": "Next Day Air", "base": 42.60, "delivery_days": 1},
                {"carrier": "OnTrac", "service": "Ground", "base": 11.20, "delivery_days": 3},
                {"carrier": "DHL eCommerce", "service": "Ground", "base": 10.45, "delivery_days": 5},
            ],
            "zone_table": [
                {"zip_prefix": "9", "zone": 2},
                {"zip_prefix": "8", "zone": 3},
                {"zip_prefix": "7", "zone": 4},
                {"zip_prefix": "6", "zone": 5},
                {"zip_prefix": "5", "zone": 6},
                {"zip_prefix": "4", "zone": 7},
                {"zip_prefix": "3", "zone": 8},
                {"zip_prefix": "2", "zone": 9},
                {"zip_prefix": "1", "zone": 2},
            ],
        }

    # ---------- event helper --------------------------------------------------

    def _log_event(self, entity_ref: str, etype: str, source: str = "api", payload_ref: str = None):
        taken = [e.event_id for e in self.config.events]
        n = self.config.event_counter
        while f"evt_{n}" in taken:
            n += 1
        self.config.event_counter = n + 1
        ev = DeskEvent(
            event_id=f"evt_{n}",
            entity_ref=entity_ref,
            type=etype,
            source=source,
            created_at=self.config.current_time,
            payload_ref=payload_ref,
        )
        self.config.events.append(ev)

    # ---------- reference lookups ---------------------------------------------

    def _carrier_for_type(self, ca_type: str) -> Optional[str]:
        for t in self._reference_data()["carrier_types"]:
            if t["type"] == ca_type:
                return t["carrier"]
        return None

    def _enabled_carrier_ids(self, requested: Optional[List[str]]) -> List[str]:
        if requested:
            ids = [c for c in requested if self.config.carrier_accounts.get(c)]
        else:
            ids = list(self.config.profile.default_carrier_accounts)
        enabled = []
        for cid in ids:
            ca = self.config.carrier_accounts.get(cid)
            if ca and ca.operational_status == "enabled":
                enabled.append(cid)
        return enabled

    def _zone_for_zip(self, zip_code: str) -> int:
        if not zip_code:
            return 3
        for z in self._reference_data()["zone_table"]:
            if zip_code.startswith(z["zip_prefix"]):
                return z["zone"]
        return 3

    def _rate_lookup(self, carrier: str, service: str) -> Optional[dict]:
        for r in self._reference_data()["rate_table"]:
            if r["carrier"] == carrier and r["service"] == service:
                return r
        return None

    def _services_for_carrier(self, carrier: str) -> List[dict]:
        return [s for s in self._reference_data()["services"] if s["carrier"] == carrier]

    def _resolve_address(self, spec) -> Optional[Address]:
        if spec is None:
            return None
        if isinstance(spec, str):
            return self.config.addresses.get(spec)
        try:
            return Address(**spec)
        except Exception:
            return None

    def _resolve_parcel(self, spec) -> Optional[Parcel]:
        if spec is None:
            return None
        if isinstance(spec, str):
            return self.config.parcels.get(spec)
        try:
            return Parcel(**spec)
        except Exception:
            return None

    def _resolve_customs_info(self, spec) -> Optional[CustomsInfo]:
        if spec is None:
            return None
        if isinstance(spec, str):
            return self.config.customs_info.get(spec)
        data = dict(spec)
        items = data.get("customs_items") or []
        normalized = []
        for it in items:
            item = dict(it)
            if not item.get("id"):
                item["id"] = self._next_id("customs_item_counter", "cstitem_", [])
            normalized.append(item)
        data["customs_items"] = normalized
        try:
            return CustomsInfo(**data)
        except Exception:
            return None

    def _mask_credentials(self, credentials: dict) -> dict:
        masked = {}
        for k in credentials.keys():
            masked[k] = "****"
        if not masked:
            masked = {"key": "****"}
        return masked

    def _valid_credentials(self, credentials: Optional[dict]) -> bool:
        if not credentials:
            return False
        for v in credentials.values():
            if isinstance(v, str) and v:
                return True
        return False

    def _validate_positive_minor(self, amount: Optional[str]) -> bool:
        if amount is None:
            return False
        try:
            return int(amount) > 0
        except (ValueError, TypeError):
            return False

    # ---------- tracker helpers ----------------------------------------------

    def _tracker_moved(self, tracker: Tracker) -> bool:
        return tracker.status not in ("unknown", "pre_transit")

    def _refund_window_open(self, shipment: Shipment) -> bool:
        window = self.config.profile.policy_windows.blank_label_refund_window_days
        purchase_time = shipment.updated_at or shipment.created_at
        due = _add_days(purchase_time, window)
        return _parse_dt(due) >= _parse_dt(self.config.current_time)

    def _claim_window_days(self, carrier: str) -> int:
        windows = self.config.profile.policy_windows.claim_filing_deadline_days
        return windows.get(carrier, 60)

    def _today(self) -> str:
        """Derive the current date from the single clock (current_time)."""
        return self.config.current_time[:10]

    def _claim_within_window(self, carrier: str, incident_date: str, today: str) -> bool:
        days = self._claim_window_days(carrier)
        due = _add_days(incident_date + "T00:00:00Z", days)
        return _parse_dt(due) >= _parse_dt(today + "T00:00:00Z")

    # ---------------------------------------------------------------------------
    # TOOLS
    # ---------------------------------------------------------------------------

    @tool
    def get_workspace_profile(self) -> dict:
        """Return the desk's identity, policy windows, and today.

        Returns:
            Workspace profile dictionary (never mutates state).
        """
        return self.config.profile.model_dump()

    @tool
    def get_reference_data(self, table: str = None, query: str = None, limit: int = 20) -> dict:
        """Return reference/enum data for the requested table.

        Args:
            table: Reference table name.
            query: Optional search filter.
            limit: Max entries to return.

        Returns:
            Reference data envelope with paging.
        """
        ref = self._reference_data()
        if table is None:
            data = [{"tables": list(ref.keys())}]
        else:
            data = ref.get(table, [])
        if query:
            q = query.lower()
            data = [row for row in data if any(q in str(v).lower() for v in row.values())]
        limited = data[: max(0, limit)]
        return {
            "object": "ReferenceData",
            "table": table,
            "data": limited,
            "has_more": len(data) > len(limited),
            "page": {"per_page": max(0, limit), "current_page": 1},
        }

    @tool
    def list_carrier_accounts(
        self, type: str = None, operational_status: str = None, limit: int = 20
    ) -> dict:
        """List onboarded carrier accounts, optionally filtered.

        Args:
            type: Filter by carrier type.
            operational_status: Filter by enabled|disabled|review.
            limit: Page size.

        Returns:
            Carrier accounts envelope.
        """
        rows = list(self.config.carrier_accounts.values())
        if type:
            rows = [r for r in rows if r.type == type]
        if operational_status:
            rows = [r for r in rows if r.operational_status == operational_status]
        rows = sorted(rows, key=lambda r: r.id)
        limited = rows[: max(0, limit)]
        return {
            "carrier_accounts": [r.model_dump() for r in limited],
            "has_more": len(rows) > len(limited),
            "page": {"per_page": max(0, limit), "current_page": 1},
        }

    @tool
    def register_carrier_account(
        self,
        type: str = None,
        reference: str = None,
        description: str = None,
        billing_type: str = "carrier",
        credentials: dict = None,
        test_credentials: dict = None,
    ) -> dict:
        """Onboard a new carrier account so it can price, carry, insure, accept claims.

        Args:
            type: Carrier type enum (e.g. USPSAccount).
            reference: Operator reference.
            description: Human description.
            billing_type: carrier or ezp.
            credentials: Credential object stored masked.
            test_credentials: Optional test-mode credentials.

        Returns:
            The created ca_* CarrierAccount.
        """
        if type not in {t["type"] for t in self._reference_data()["carrier_types"]}:
            return {"error": {"code": "CARRIER_ACCOUNT.TYPE_INVALID", "message": "Carrier type not supported", "errors": []}}
        if not self._valid_credentials(credentials):
            return {"error": {"code": "CARRIER_ACCOUNT.CREDENTIALS_INVALID", "message": "Invalid carrier credentials", "errors": []}}
        taken = list(self.config.carrier_accounts.keys())
        cid = self._next_id("carrier_account_counter", "ca_", taken)
        ca = CarrierAccount(
            id=cid,
            type=type,
            reference=reference,
            description=description,
            billing_type=billing_type,
            credentials=self._mask_credentials(credentials),
            operational_status="enabled",
            created_at=self.config.current_time,
        )
        self.config.carrier_accounts[cid] = ca
        self._log_event(cid, "carrier_account.created")
        return ca.model_dump()

    @tool
    def create_address(
        self,
        street1: str = None,
        street2: str = None,
        city: str = None,
        state: str = None,
        zip: str = None,
        country: str = "US",
        name: str = None,
        company: str = None,
        phone: str = None,
        email: str = None,
        residential: bool = False,
        verify: bool = False,
        idempotency_key: str = None,
    ) -> dict:
        """Create a physical address, optionally with delivery verification.

        Args:
            street1: Primary street (required).
            street2: Secondary street.
            city: City (required).
            state: State code (required).
            zip: Postal code (required).
            country: ISO country code.
            name: Recipient name.
            company: Company name.
            phone: Phone.
            email: Email.
            residential: Residential flag.
            verify: Run delivery verification.
            idempotency_key: Dedup key.

        Returns:
            The created adr_* Address.
        """
        if not (street1 and city and state and zip):
            return {"error": {"code": "INVALID_REQUEST", "message": "street1, city, state, and zip are required", "errors": []}}
        if idempotency_key:
            for a in self.config.addresses.values():
                if a.idempotency_key == idempotency_key:
                    return a.model_dump()
        verifications = Verifications()
        if verify:
            v_status = "success"
            if not street2 and ("po box" in street1.lower() or "town" in street1.lower()):
                v_status = "failure"
            verifications = Verifications(delivery={"status": v_status, "messages": [] if v_status == "success" else ["Invalid delivery address; could not verify"]})
        taken = list(self.config.addresses.keys())
        aid = self._next_id("address_counter", "adr_", taken)
        addr = Address(
            id=aid,
            name=name,
            company=company,
            phone=phone,
            email=email,
            street1=street1,
            street2=street2,
            city=city,
            state=state,
            zip=zip,
            country=country,
            residential=residential,
            verify=verify,
            verifications=verifications,
            created_at=self.config.current_time,
            idempotency_key=idempotency_key,
        )
        self.config.addresses[aid] = addr
        self._log_event(aid, "address.created")
        return addr.model_dump()

    @tool
    def get_address(self, id: str) -> dict:
        """Read an address and its verification result.

        Args:
            id: adr_* id.

        Returns:
            The Address object.
        """
        addr = self.config.addresses.get(id)
        if addr is None:
            return {"error": {"code": "NOT_FOUND", "message": "Address not found", "errors": []}}
        return addr.model_dump()

    @tool
    def list_addresses(self, zip: str = None, city: str = None, company: str = None, limit: int = 20) -> dict:
        """List addresses, optionally filtered.

        Args:
            zip: Filter by postal code.
            city: Filter by city.
            company: Filter by company.
            limit: Page size.

        Returns:
            Addresses envelope.
        """
        rows = list(self.config.addresses.values())
        if zip:
            rows = [r for r in rows if r.zip == zip]
        if city:
            rows = [r for r in rows if (r.city or "").lower() == city.lower()]
        if company:
            rows = [r for r in rows if (r.company or "").lower() == company.lower()]
        rows = sorted(rows, key=lambda r: r.id)
        limited = rows[: max(0, limit)]
        return {
            "addresses": [r.model_dump() for r in limited],
            "has_more": len(rows) > len(limited),
            "page": {"per_page": max(0, limit), "current_page": 1},
        }

    @tool
    def create_parcel(
        self,
        predefined_package: str = None,
        length: float = None,
        width: float = None,
        height: float = None,
        weight: float = None,
    ) -> dict:
        """Create a parcel definition (custom dimensions/weight or predefined package).

        Args:
            predefined_package: Standard package enum or null for custom.
            length: Length inches.
            width: Width inches.
            height: Height inches.
            weight: Weight in ounces (required, > 0).

        Returns:
            The created prcl_* Parcel.
        """
        if weight is None:
            return {"error": {"code": "PARCEL.WEIGHT_INVALID", "message": "Weight must be greater than 0", "errors": []}}
        try:
            w = float(weight)
        except (TypeError, ValueError):
            return {"error": {"code": "PARCEL.WEIGHT_INVALID", "message": "Weight must be greater than 0", "errors": []}}
        if w <= 0:
            return {"error": {"code": "PARCEL.WEIGHT_INVALID", "message": "Weight must be greater than 0", "errors": []}}
        if not predefined_package:
            dims = [length, width, height]
            if any(d is None for d in dims):
                return {"error": {"code": "PARCEL.DIMENSIONS_INVALID", "message": "Dimensions must be provided for custom package", "errors": []}}
            try:
                dims = [float(d) for d in dims]
            except (TypeError, ValueError):
                return {"error": {"code": "PARCEL.DIMENSIONS_INVALID", "message": "Dimensions must be positive numbers", "errors": []}}
            if any(d <= 0 for d in dims):
                return {"error": {"code": "PARCEL.DIMENSIONS_INVALID", "message": "Dimensions must be positive numbers", "errors": []}}
            length, width, height = dims
        else:
            if predefined_package not in self._reference_data()["predefined_packages"]:
                return {"error": {"code": "PARCEL.DIMENSIONS_INVALID", "message": "Unknown predefined package", "errors": []}}
            length = width = height = None
        taken = list(self.config.parcels.keys())
        pid = self._next_id("parcel_counter", "prcl_", taken)
        parcel = Parcel(
            id=pid,
            predefined_package=predefined_package,
            length=length,
            width=width,
            height=height,
            weight=w,
            created_at=self.config.current_time,
        )
        self.config.parcels[pid] = parcel
        self._log_event(pid, "parcel.created")
        return parcel.model_dump()

    @tool
    def get_parcel(self, id: str) -> dict:
        """Read a parcel.

        Args:
            id: prcl_* id.

        Returns:
            The Parcel object.
        """
        parcel = self.config.parcels.get(id)
        if parcel is None:
            return {"error": {"code": "NOT_FOUND", "message": "Parcel not found", "errors": []}}
        return parcel.model_dump()

    @tool
    def create_customs_info(
        self,
        customs_certify: bool = None,
        customs_signer: str = None,
        contents_type: str = None,
        contents_explanation: str = None,
        restriction_type: str = "none",
        non_delivery_option: str = "return",
        eel_pfc: str = None,
        customs_items: list = None,
    ) -> dict:
        """Create a customs declaration bundle with certified contents and items.

        Args:
            customs_certify: Certification flag.
            customs_signer: Certifying signer name.
            contents_type: Contents type enum.
            contents_explanation: Explanation.
            restriction_type: Restriction type enum.
            non_delivery_option: return or abandon.
            eel_pfc: Export filing code.
            customs_items: List of CustomsItem dicts.

        Returns:
            The created cstinfo_* CustomsInfo.
        """
        if contents_type not in self._reference_data()["contents_types"]:
            return {"error": {"code": "CUSTOMS_INFO.CONTENTS_TYPE_INVALID", "message": "Invalid contents type", "errors": []}}
        if non_delivery_option not in self._reference_data()["non_delivery_options"]:
            return {"error": {"code": "CUSTOMS_INFO.CONTENTS_TYPE_INVALID", "message": "Invalid non-delivery option", "errors": []}}
        if restriction_type not in self._reference_data()["restriction_types"]:
            return {"error": {"code": "CUSTOMS_INFO.CONTENTS_TYPE_INVALID", "message": "Invalid restriction type", "errors": []}}
        if customs_certify is not True:
            return {"error": {"code": "INVALID_REQUEST", "message": "customs_certify must be true", "errors": []}}
        if not customs_signer:
            return {"error": {"code": "INVALID_REQUEST", "message": "customs_signer is required", "errors": []}}
        if not customs_items:
            return {"error": {"code": "INVALID_REQUEST", "message": "At least one customs item is required", "errors": []}}
        items = []
        for item in customs_items:
            if not isinstance(item, dict):
                return {"error": {"code": "INVALID_REQUEST", "message": "Invalid customs item", "errors": []}}
            qty = item.get("quantity")
            value = item.get("value")
            if qty is None or qty <= 0:
                return {"error": {"code": "INVALID_REQUEST", "message": "Each customs item requires a non-zero quantity", "errors": []}}
            if value is None:
                return {"error": {"code": "INVALID_REQUEST", "message": "Each customs item requires a value", "errors": []}}
            item_id = self._next_id("customs_item_counter", "cstitem_", [])
            items.append(CustomsItem(id=item_id, **item))
        taken = list(self.config.customs_info.keys())
        cid = self._next_id("customs_info_counter", "cstinfo_", taken)
        ci = CustomsInfo(
            id=cid,
            customs_certify=customs_certify,
            customs_signer=customs_signer,
            contents_type=contents_type,
            contents_explanation=contents_explanation,
            restriction_type=restriction_type,
            non_delivery_option=non_delivery_option,
            eel_pfc=eel_pfc,
            customs_items=items,
            created_at=self.config.current_time,
        )
        self.config.customs_info[cid] = ci
        self._log_event(cid, "customs_info.created")
        return ci.model_dump()

    def _build_rates(self, shipment_id: str, carrier_ids: List[str], parcel: Parcel, to_zip: str, created_at: str) -> List[Rate]:
        rates = []
        for cid in carrier_ids:
            ca = self.config.carrier_accounts.get(cid)
            if not ca or ca.operational_status != "enabled":
                continue
            carrier = self._carrier_for_type(ca.type)
            if not carrier:
                continue
            for svc in self._services_for_carrier(carrier):
                lookup = self._rate_lookup(carrier, svc["service"])
                if not lookup:
                    continue
                base = lookup["base"]
                zone = self._zone_for_zip(to_zip)
                amount = round(base + (zone - 2) * 0.85, 2)
                retail = round(base * 1.04 + 0.35, 2)
                list_price = round(base * 1.12 + 0.70, 2)
                dlv_days = svc["delivery_days"]
                est_date = _add_days(created_at, dlv_days)[:10] if dlv_days else None
                rate_id = self._next_id("rate_counter", "rate_", [])
                rates.append(Rate(
                    id=rate_id,
                    service=svc["service"],
                    carrier=carrier,
                    rate=f"{amount:.2f}",
                    retail_rate=f"{retail:.2f}",
                    list_rate=f"{list_price:.2f}",
                    delivery_days=dlv_days,
                    delivery_date=est_date,
                    delivery_date_guaranteed=False,
                    est_delivery_days=dlv_days,
                    carrier_account_id=cid,
                    shipment_id=shipment_id,
                    created_at=created_at,
                ))
        return rates

    def _validate_international_customs(self, customs_info: CustomsInfo):
        if not customs_info:
            return False
        if customs_info.customs_certify is not True:
            return False
        if not customs_info.customs_signer:
            return False
        if customs_info.contents_type is None:
            return False
        if customs_info.non_delivery_option is None:
            return False
        if not customs_info.customs_items:
            return False
        for item in customs_info.customs_items:
            if item.quantity <= 0:
                return False
            try:
                if int(item.value) < 0:
                    return False
            except (ValueError, TypeError):
                return False
        return True

    @tool
    def create_shipment(
        self,
        to_address: dict = None,
        from_address: dict = None,
        parcel: dict = None,
        carrier_accounts: list = None,
        customs_info: dict = None,
        options: dict = {"label_format": "PNG"},
        reference: str = None,
        is_return: bool = False,
    ) -> dict:
        """Build a shipment from addresses/parcel/customs and prefetch rates.

        Args:
            to_address: adr_* id or inline Address dict (required).
            from_address: adr_* id or inline Address dict (required).
            parcel: prcl_* id or inline Parcel dict (required).
            carrier_accounts: ca_* ids to rate against (defaults to profile default).
            customs_info: cstinfo_* id or inline CustomsInfo (required for international).
            options: Options map (label_format, payment).
            reference: Order reference.
            is_return: Return shipment flag.

        Returns:
            The created shp_* Shipment with rates.
        """
        to = self._resolve_address(to_address)
        frm = self._resolve_address(from_address)
        pcl = self._resolve_parcel(parcel)
        cst = self._resolve_customs_info(customs_info)
        if to is None or frm is None or pcl is None:
            return {"error": {"code": "INVALID_REQUEST", "message": "to_address, from_address, and parcel are required", "errors": []}}

        for label, addr in (("to", to), ("from", frm)):
            if addr.verifications and addr.verifications.delivery:
                dv = addr.verifications.delivery
                if isinstance(dv, dict) and dv.get("status") == "failure":
                    return {"error": {"code": "ADDRESS.VERIFICATION_FAILED", "message": f"Address verification failed for {label} address", "errors": []}}

        if to.country and to.country.upper() != "US":
            if not self._validate_international_customs(cst):
                return {"error": {"code": "CUSTOMS_INFO.RECIPIENT_OR_SENDER.CUSTOMS_INFO_REQUIRED", "message": "Customs info is required for international shipments", "errors": []}}

        requested = self._enabled_carrier_ids(carrier_accounts)
        if not requested:
            return {"error": {"code": "SHIPMENT.NO_RATES", "message": "No enabled carrier accounts available", "errors": []}}

        taken = list(self.config.shipments.keys())
        sid = self._next_id("shipment_counter", "shp_", taken)
        created = self.config.current_time

        rates = self._build_rates(sid, requested, pcl, to.zip, created)
        if not rates:
            return {"error": {"code": "SHIPMENT.NO_RATES", "message": "No rates available for the requested carrier accounts", "errors": []}}

        ca_objs = [{"id": cid, "type": self.config.carrier_accounts[cid].type} for cid in requested if cid in self.config.carrier_accounts]

        message = None
        if frm.residential and frm.company:
            message = "Verify address: from_address residential/delivery-type mismatch warning"

        shipment = Shipment(
            id=sid,
            to_address=to.model_dump(),
            from_address=frm.model_dump(),
            parcel=pcl.model_dump(),
            carrier_accounts=ca_objs,
            customs_info=cst.model_dump() if cst else None,
            options=options or {},
            rates=rates,
            reference=reference,
            status="created",
            message=message,
            created_at=created,
            updated_at=created,
        )
        self.config.shipments[sid] = shipment
        self._log_event(sid, "shipment.created")
        return shipment.model_dump()

    def _find_shipment_by_tracker(self, tracking_code: str) -> Optional[Shipment]:
        for s in self.config.shipments.values():
            if s.tracker and s.tracker.tracking_code == tracking_code:
                return s
        return None

    @tool
    def get_shipment(self, id: str = None, qr_code: str = None) -> dict:
        """Read a shipment; rates refresh on each read.

        Args:
            id: shp_* id.
            qr_code: QR/barcode lookup alternative.

        Returns:
            The Shipment with current rates.
        """
        shipment = None
        if id:
            shipment = self.config.shipments.get(id)
        if shipment is None and qr_code:
            for s in self.config.shipments.values():
                if s.tracker and s.tracker.tracking_code == qr_code:
                    shipment = s
                    break
        if shipment is None:
            return {"error": {"code": "NOT_FOUND", "message": "Shipment not found", "errors": []}}
        # Re-pricing on read must not mutate state (no counter consumption).
        # Recompute the delivery estimate for each existing rate and return it.
        snapshot = shipment.model_copy(deep=True)
        result = snapshot.model_dump()
        if shipment.status == "created":
            now = snapshot.created_at
            for r in result.get("rates", []):
                days = r.get("est_delivery_days") or r.get("delivery_days")
                if days:
                    r["delivery_date"] = _add_days(now, days)[:10]
        return result

    def _shipment_matches(self, s, reference, carrier, status, tracking_code, purchased_after,
                          purchased_before, created_after, created_before, rate_type) -> bool:
        if reference and s.reference != reference:
            return False
        if status and s.status != status:
            return False
        if carrier:
            sel = s.selected_rate
            if not (sel and sel.carrier == carrier):
                return False
        if tracking_code:
            if not (s.tracker and s.tracker.tracking_code == tracking_code):
                return False
        if rate_type:
            if not (s.selected_rate and s.selected_rate.service == rate_type):
                return False
        if purchased_after or purchased_before:
            if s.status != "purchased":
                return False
            pu = s.updated_at
            if purchased_after and _parse_dt(pu) < _parse_dt(purchased_after):
                return False
            if purchased_before and _parse_dt(pu) > _parse_dt(purchased_before):
                return False
        if created_after and _parse_dt(s.created_at) < _parse_dt(created_after):
            return False
        if created_before and _parse_dt(s.created_at) > _parse_dt(created_before):
            return False
        return True

    @tool
    def list_shipments(
        self,
        reference: str = None,
        carrier: str = None,
        status: str = None,
        tracking_code: str = None,
        purchased_after: str = None,
        purchased_before: str = None,
        created_after: str = None,
        created_before: str = None,
        rate_type: str = None,
        limit: int = 20,
    ) -> dict:
        """List shipments matching filters, paged.

        Args:
            reference: Filter by reference.
            carrier: Filter by carrier.
            status: Filter by status (created|purchased).
            tracking_code: Filter by tracking code.
            purchased_after: ISO datetime lower bound on purchase.
            purchased_before: ISO datetime upper bound on purchase.
            created_after: ISO datetime lower bound on creation.
            created_before: ISO datetime upper bound on creation.
            rate_type: Filter by selected rate service.
            limit: Page size.

        Returns:
            Shipments envelope.
        """
        rows = [s for s in self.config.shipments.values()
                if self._shipment_matches(s, reference, carrier, status, tracking_code,
                                         purchased_after, purchased_before, created_after,
                                         created_before, rate_type)]
        rows = sorted(rows, key=lambda s: s.created_at)
        limited = rows[: max(0, limit)]
        return {
            "shipments": [s.model_dump() for s in limited],
            "has_more": len(rows) > len(limited),
            "page": {"per_page": max(0, limit), "current_page": 1},
        }

    def _rate_selectable(self, shipment: Shipment, rate_id: str) -> Optional[Rate]:
        for r in shipment.rates:
            if r.id == rate_id:
                return r
        return None

    def _rate_expired(self, shipment: Shipment, rate: Rate) -> bool:
        """Rates are only selectable within a 6-hour pricing window from creation."""
        due = _add_hours(shipment.created_at, 6)
        return _parse_dt(self.config.current_time) > _parse_dt(due)

    @tool
    def buy_shipment(self, id: str = None, rate: str = None, insurance: str = None) -> dict:
        """Purchase a shipment: select a rate, mint the postage label and tracker.

        Args:
            id: shp_* id.
            rate: rate_* id to purchase.
            insurance: Optional insurance amount (cents string).

        Returns:
            The purchased Shipment with postage_label and tracker.
        """
        shipment = self.config.shipments.get(id)
        if shipment is None:
            return {"error": {"code": "NOT_FOUND", "message": "Shipment not found", "errors": []}}
        if shipment.status != "created":
            return {"error": {"code": "BUY_SHIPMENT_INVALID_RATE", "message": "Shipment is not in created status", "errors": []}}
        if shipment.refund_status == "refunded":
            return {"error": {"code": "BUY_SHIPMENT_INVALID_RATE", "message": "Shipment is refunded and terminal", "errors": []}}
        if not rate:
            return {"error": {"code": "BUY_SHIPMENT_INVALID_RATE", "message": "A rate is required", "errors": []}}
        sel = self._rate_selectable(shipment, rate)
        if sel is None:
            return {"error": {"code": "RATE_UNSELECTABLE", "message": "Buying shipment failed: invalid or expired rate", "errors": []}}
        if sel.shipment_id != shipment.id:
            return {"error": {"code": "RATE_UNSELECTABLE", "message": "Rate does not belong to this shipment", "errors": []}}
        if self._rate_expired(shipment, sel):
            return {"error": {"code": "RATE_UNSELECTABLE", "message": "Rate is no longer selectable: pricing window has lapsed", "errors": []}}
        if sel.est_delivery_days is None:
            return {"error": {"code": "RATE_UNSELECTABLE", "message": "Rate is no longer selectable", "errors": []}}

        if insurance is not None and not self._validate_positive_minor(insurance):
            return {"error": {"code": "INSURANCE.AMOUNT_INVALID", "message": "Insurance amount must be a positive minor-unit string", "errors": []}}

        pl_used = set()
        for s in self.config.shipments.values():
            if s.postage_label:
                pl_used.add(s.postage_label.id)
        pl_id = self._next_id("postage_label_counter", "pl_", list(pl_used))
        fmt = (shipment.options or {}).get("label_format", "PNG")
        label = PostageLabel(
            id=pl_id,
            label_url=f"https://label.easypost.com/label-{pl_id}.png",
            label_file_type=fmt if fmt in ("PNG", "ZPL") else "PNG",
            label_zpl_url=f"https://label.easypost.com/label-zpl-{pl_id}.zpl",
        )

        carrier = sel.carrier
        tracking_code = "9400" + str(self.config.tracker_counter).rjust(16, "0")
        trk_used = list(self.config.trackers.keys())
        trk_id = self._next_id("tracker_counter", "trk_", trk_used)
        est_date = _add_days(self.config.current_time, sel.est_delivery_days or 3)[:10]
        tracker = Tracker(
            id=trk_id,
            tracking_code=tracking_code,
            status="pre_transit",
            status_detail="pre_transit",
            carrier=carrier,
            public_url=f"https://track.easypost.com/{trk_id}",
            signed_by=None,
            weight=None,
            est_delivery_date=est_date,
            is_return=shipment.is_return,
            tracking_details=[TrackingDetail(
                message="Shipping label created, awaiting item",
                status="pre_transit",
                datetime=self.config.current_time,
                source=carrier,
                tracking_location=TrackingLocation(
                    city=(shipment.from_address or {}).get("city", ""),
                    state=(shipment.from_address or {}).get("state", ""),
                    zip=(shipment.from_address or {}).get("zip", ""),
                    country=(shipment.from_address or {}).get("country", "US"),
                ),
            )],
            carrier_detail={"object": "CarrierDetail", "service": f"{carrier} {sel.service}", "container_type": None, "est_delivery_date_local": None},
            created_at=self.config.current_time,
            updated_at=self.config.current_time,
        )
        self.config.trackers[trk_id] = tracker

        shipment.status = "purchased"
        shipment.selected_rate = sel
        shipment.buy_rate = sel.rate
        shipment.postage_label = label
        shipment.tracker = tracker
        shipment.refund_status = None
        shipment.updated_at = self.config.current_time

        if insurance is not None:
            ins = self._purchase_insurance_inner(
                shipment=shipment, amount=insurance, provider=self.config.profile.default_insurance_provider
            )
            if not isinstance(ins, dict) or "error" not in ins:
                shipment.insurance = ins

        self._log_event(shipment.id, "shipment.purchased")
        return shipment.model_dump()

    def _purchase_insurance_inner(self, shipment: Shipment, amount: str, provider: str) -> Union[Insurance, dict]:
        tracker = shipment.tracker
        eligible = False
        if tracker:
            st = tracker.status
            if provider == "EasyPostInsurance":
                if st == "delivered":
                    delivered_time = tracker.updated_at or tracker.created_at
                    if (_parse_dt(self.config.current_time) - _parse_dt(delivered_time)).total_seconds() <= 72 * 3600:
                        eligible = True
                elif st in ("in_transit", "out_for_delivery", "pre_transit", "unknown", "available_for_pickup"):
                    eligible = True
            else:
                if st in ("in_transit", "out_for_delivery", "pre_transit", "unknown", "available_for_pickup"):
                    eligible = True
        if not eligible:
            return {"error": {"code": "INSURANCE.NOT_ELIGIBLE", "message": "Insurance not eligible for this package state", "errors": []}}
        ins_used = list(self.config.insurances.keys())
        ins_id = self._next_id("insurance_counter", "ins_", ins_used)
        ins = Insurance(
            id=ins_id,
            amount=amount,
            provider=provider,
            tracking_code=tracker.tracking_code if tracker else None,
            to_address=shipment.to_address,
            from_address=shipment.from_address,
            carrier=shipment.selected_rate.carrier if shipment.selected_rate else None,
            status="success",
            shipment_id=shipment.id,
            created_at=self.config.current_time,
        )
        self.config.insurances[ins_id] = ins
        return ins

    @tool
    def refund_shipment(self, id: str = None, customer_refund_idempotency_key: str = None) -> dict:
        """Reclaim a purchased, unused label within the blank-label window.

        Args:
            id: shp_* id.
            customer_refund_idempotency_key: Idempotency key.

        Returns:
            The shipment with refund_status.
        """
        shipment = self.config.shipments.get(id)
        if shipment is None:
            return {"error": {"code": "NOT_FOUND", "message": "Shipment not found", "errors": []}}
        if shipment.status != "purchased":
            return {"error": {"code": "REFUND_LABEL_ALREADY_IN_TRANSIT", "message": "Shipment is not purchased", "errors": []}}
        if shipment.refund_status == "refunded":
            return {"error": {"code": "REFUND_LABEL_ALREADY_IN_TRANSIT", "message": "Shipment already refunded", "errors": []}}
        tracker = shipment.tracker
        if tracker is None or self._tracker_moved(tracker):
            return {"error": {"code": "REFUND_LABEL_ALREADY_IN_TRANSIT", "message": "Label cannot be refunded: package already in transit", "errors": []}}
        if not self._refund_window_open(shipment):
            return {"error": {"code": "REFUND_LABEL_ALREADY_IN_TRANSIT", "message": "Label cannot be refunded: blank-label window closed", "errors": []}}
        shipment.refund_status = "refunded"
        shipment.updated_at = self.config.current_time
        self._log_event(shipment.id, "shipment.refunded")
        return shipment.model_dump()

    @tool
    def create_tracker(self, tracking_code: str = None, carrier: str = None, data: dict = None) -> dict:
        """Register a tracking code for a supported carrier.

        Args:
            tracking_code: Carrier tracking barcode.
            carrier: Carrier name.
            data: Optional overrides.

        Returns:
            The created trk_* Tracker.
        """
        if not tracking_code or len(str(tracking_code)) < 4:
            return {"error": {"code": "TRACKER.TRACKING_CODE_INVALID", "message": "Invalid tracking code", "errors": []}}
        supported = {s["carrier"] for s in self._reference_data()["services"]}
        carrier_name = carrier
        if carrier and carrier not in supported:
            c = self._carrier_for_type(carrier) if any(t["type"] == carrier for t in self._reference_data()["carrier_types"]) else None
            if c:
                carrier_name = c
        if carrier_name not in supported:
            return {"error": {"code": "TRACKER.CARRIER_NOT_SUPPORTED", "message": "Tracking for this carrier is not supported", "errors": []}}
        trk_used = list(self.config.trackers.keys())
        trk_id = self._next_id("tracker_counter", "trk_", trk_used)
        est_date = data.get("est_delivery_date") if data else None
        tracker = Tracker(
            id=trk_id,
            tracking_code=str(tracking_code),
            status="unknown",
            status_detail="unknown",
            carrier=carrier_name,
            public_url=f"https://track.easypost.com/{trk_id}",
            signed_by=None,
            weight=None,
            est_delivery_date=est_date,
            is_return=bool(data and data.get("is_return", False)),
            tracking_details=[],
            created_at=self.config.current_time,
            updated_at=self.config.current_time,
        )
        self.config.trackers[trk_id] = tracker
        self._log_event(trk_id, "tracker.created")
        return tracker.model_dump()

    @tool
    def get_tracker(self, id: str = None, tracking_code: str = None) -> dict:
        """Read one tracker's status and details.

        Args:
            id: trk_* id.
            tracking_code: Tracking code alternative.

        Returns:
            The Tracker object.
        """
        tracker = None
        if id:
            tracker = self.config.trackers.get(id)
        if tracker is None and tracking_code:
            for t in self.config.trackers.values():
                if t.tracking_code == tracking_code:
                    tracker = t
                    break
        if tracker is None:
            return {"error": {"code": "NOT_FOUND", "message": "Tracker not found", "errors": []}}
        return tracker.model_dump()

    @tool
    def advance_tracker_status(
        self,
        tracker_id: str = None,
        tracking_code: str = None,
        new_status: str = None,
        signed_by: str = None,
        message: str = None,
    ) -> dict:
        """Apply a carrier scan/webhook event to advance a tracker's status.

        The lifecycle progresses unknown -> pre_transit -> in_transit ->
        out_for_delivery -> delivered (recording signed_by), with
        available_for_pickup / return_to_sender / undelivered /
        delivery_failed as terminal or near-terminal branches. Reaching a
        delivered/exception state is the prerequisite that unlocks claim
        creation.

        Args:
            tracker_id: trk_* id.
            tracking_code: Tracking code alternative.
            new_status: Target tracker status.
            signed_by: Signer name (recorded when marking delivered).
            message: Optional carrier scan message.

        Returns:
            The updated Tracker.
        """
        tracker = None
        if tracker_id:
            tracker = self.config.trackers.get(tracker_id)
        if tracker is None and tracking_code:
            for t in self.config.trackers.values():
                if t.tracking_code == tracking_code:
                    tracker = t
                    break
        if tracker is None:
            return {"error": {"code": "NOT_FOUND", "message": "Tracker not found", "errors": []}}
        valid = {s["status"] for s in self._reference_data()["tracker_statuses"]}
        if new_status not in valid:
            return {"error": {"code": "TRACKER.CARRIER_NOT_SUPPORTED", "message": f"Unknown tracker status {new_status}", "errors": []}}
        updated = self._advance_tracker_status(tracker.id, new_status, message=message, signed_by=signed_by)
        if updated is None:
            return {"error": {"code": "INVALID_REQUEST", "message": "Unable to advance tracker status", "errors": []}}
        return updated.model_dump()

    @tool
    def list_trackers(
        self,
        carrier: str = None,
        status: str = None,
        tracking_code: str = None,
        created_at_after: str = None,
        created_at_before: str = None,
        limit: int = 20,
    ) -> dict:
        """List trackers matching filters, paged.

        Args:
            carrier: Filter by carrier.
            status: Filter by tracker status.
            tracking_code: Filter by tracking code.
            created_at_after: ISO lower bound on created_at.
            created_at_before: ISO upper bound on created_at.
            limit: Page size.

        Returns:
            Trackers envelope.
        """
        rows = [
            t for t in self.config.trackers.values()
            if (not carrier or t.carrier == carrier)
            and (not status or t.status == status)
            and (not tracking_code or t.tracking_code == tracking_code)
            and (not created_at_after or _parse_dt(t.created_at) >= _parse_dt(created_at_after))
            and (not created_at_before or _parse_dt(t.created_at) <= _parse_dt(created_at_before))
        ]
        rows = sorted(rows, key=lambda t: t.created_at)
        limited = rows[: max(0, limit)]
        return {
            "trackers": [t.model_dump() for t in limited],
            "has_more": len(rows) > len(limited),
            "page": {"per_page": max(0, limit), "current_page": 1},
        }

    @tool
    def purchase_insurance(
        self,
        amount: str = None,
        provider: str = None,
        to_address: str = None,
        from_address: str = None,
        shipment_id: str = None,
        tracking_code: str = None,
    ) -> dict:
        """Buy optional coverage on a shipment/tracking code.

        Args:
            amount: Insured amount in minor units (cents string).
            provider: CarrierInsurance or EasyPostInsurance.
            to_address: adr_* id.
            from_address: adr_* id.
            shipment_id: shp_* id to insure.
            tracking_code: Tracking code alternative.

        Returns:
            The created ins_* Insurance.
        """
        if not self._validate_positive_minor(amount):
            return {"error": {"code": "INSURANCE.AMOUNT_INVALID", "message": "Insurance amount must be a positive minor-unit string", "errors": []}}
        provider = provider or self.config.profile.default_insurance_provider
        if provider not in ("CarrierInsurance", "EasyPostInsurance"):
            return {"error": {"code": "INSURANCE.NOT_ELIGIBLE", "message": "Invalid insurance provider", "errors": []}}
        shipment = self.config.shipments.get(shipment_id)
        if shipment is None and tracking_code:
            shipment = self._find_shipment_by_tracker(tracking_code)
        if shipment is None:
            return {"error": {"code": "NOT_FOUND", "message": "Shipment not found", "errors": []}}
        if shipment.status != "purchased":
            return {"error": {"code": "INSURANCE.NOT_ELIGIBLE", "message": "Shipment not purchased", "errors": []}}
        if shipment.refund_status == "refunded":
            return {"error": {"code": "INSURANCE.NOT_ELIGIBLE", "message": "Refunded shipment cannot be insured", "errors": []}}
        ins = self._purchase_insurance_inner(shipment, amount, provider)
        if isinstance(ins, dict) and "error" in ins:
            return ins
        shipment.insurance = ins
        self._log_event(ins.id, "insurance.created")
        return ins.model_dump()

    @tool
    def list_insurances(self, shipment_id: str = None, tracking_code: str = None, limit: int = 20) -> dict:
        """List insurance policies, optionally filtered.

        Args:
            shipment_id: Filter by shipment.
            tracking_code: Filter by tracking code.
            limit: Page size.

        Returns:
            Insurance envelope.
        """
        rows = list(self.config.insurances.values())
        if shipment_id:
            rows = [r for r in rows if r.shipment_id == shipment_id]
        if tracking_code:
            rows = [r for r in rows if r.tracking_code == tracking_code]
        rows = sorted(rows, key=lambda r: r.created_at)
        limited = rows[: max(0, limit)]
        return {
            "insurances": [r.model_dump() for r in limited],
            "has_more": len(rows) > len(limited),
            "page": {"per_page": max(0, limit), "current_page": 1},
        }

    def _claimable_tracker(self, shipment: Shipment) -> bool:
        tracker = shipment.tracker
        if tracker is None:
            return False
        return tracker.status in ("delivered", "undelivered", "delivery_failed", "return_to_sender")

    def _notice_window(self, reason: str, incident_date: str, today: str) -> bool:
        if "damaged" in reason or "empty_on_arrival" in reason:
            days = 60 if "concealed" in reason else 21
            due = _add_days(incident_date + "T00:00:00Z", days)
            return _parse_dt(due) >= _parse_dt(today + "T00:00:00Z")
        return True

    @tool
    def create_claim(
        self,
        insurance_id: str = None,
        tracking_code: str = None,
        type: str = None,
        reason: str = None,
        incident_date: str = None,
        claimant: dict = None,
        evidence: list = None,
        refund_bank_account: str = None,
    ) -> dict:
        """Open a formal claim against a carrier for a lost/damaged shipment.

        Args:
            insurance_id: ins_* id or tracking_code alternative.
            tracking_code: Tracking code alternative.
            type: Claim type enum.
            reason: Claim reason enum.
            incident_date: ISO date of incident/delivery.
            claimant: Map: name, company, phone.
            evidence: Evidence file ids.
            refund_bank_account: Refund destination.

        Returns:
            The created clm_* Claim.
        """
        if type not in self._reference_data()["claim_types"]:
            return {"error": {"code": "CLAIM.TYPE_INVALID", "message": "Invalid claim type", "errors": []}}
        if reason not in self._reference_data()["claim_reasons"]:
            return {"error": {"code": "CLAIM.TYPE_INVALID", "message": "Invalid claim reason", "errors": []}}

        shipment = None
        ins = None
        if insurance_id:
            ins = self.config.insurances.get(insurance_id)
            if ins and ins.tracking_code:
                shipment = self._find_shipment_by_tracker(ins.tracking_code)
        if shipment is None and tracking_code:
            shipment = self._find_shipment_by_tracker(tracking_code)

        if shipment is None:
            return {"error": {"code": "NOT_FOUND", "message": "No shipment found for the given insurance/tracking", "errors": []}}
        if shipment.status != "purchased":
            return {"error": {"code": "CLAIM.TYPE_INVALID", "message": "Shipment must be purchased to file a claim", "errors": []}}
        if shipment.refund_status == "refunded":
            return {"error": {"code": "CLAIM.TYPE_INVALID", "message": "Refunded shipments cannot be claimed", "errors": []}}
        if not self._claimable_tracker(shipment):
            return {"error": {"code": "CLAIM.TYPE_INVALID", "message": "Tracker must be delivered/undelivered/delivery_failed/return_to_sender to claim", "errors": []}}
        if shipment.insurance and shipment.insurance.status == "failed":
            return {"error": {"code": "INSURANCE.NOT_ELIGIBLE", "message": "Failed insurance must be cancelled and re-purchased before filing", "errors": []}}

        if not incident_date:
            tracker = shipment.tracker
            incident_date = (tracker.updated_at or tracker.created_at or self.config.current_time)[:10]
        else:
            # Validate the incident date before any comparison; impossible dates
            # (e.g. 2025-02-31) must be refused cleanly.
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", incident_date):
                return {"error": {"code": "CLAIM.TYPE_INVALID", "message": "Invalid incident date", "errors": []}}
            try:
                datetime.strptime(incident_date, "%Y-%m-%d")
            except ValueError:
                return {"error": {"code": "CLAIM.TYPE_INVALID", "message": "Invalid incident date", "errors": []}}
        carrier = shipment.selected_rate.carrier if shipment.selected_rate else (shipment.tracker.carrier if shipment.tracker else "USPS")
        today = self._today()
        if not self._claim_within_window(carrier, incident_date, today):
            return {"error": {"code": "CLAIM.INCIDENT_AFTER_DEADLINE", "message": "Claims must be filed within the carrier's documented window from delivery/incident (FedEx/UPS: 9 months; USPS: 60 days)", "errors": []}}
        if not self._notice_window(reason or "", incident_date, today):
            return {"error": {"code": "CLAIM.INCIDENT_AFTER_DEADLINE", "message": "Damage notice must be filed within the carrier's notice window", "errors": []}}

        claimed = list(self.config.claims.keys())
        cid = self._next_id("claim_counter", "clm_", claimed)
        est_amount = shipment.buy_rate or (shipment.selected_rate.rate if shipment.selected_rate else "0")
        if shipment.insurance and shipment.insurance.status == "success":
            est_amount = shipment.insurance.amount
        evid = [ClaimEvidenceItem(id=str(e), file_type="pdf", created_at=self.config.current_time) for e in (evidence or [])]
        claim = Claim(
            id=cid,
            insurance_id=insurance_id,
            tracking_code=shipment.tracker.tracking_code if shipment.tracker else tracking_code,
            carrier=carrier,
            type=type,
            status="awaiting_to_receive_fundamentals",
            reason=reason,
            incident_date=incident_date,
            estimated_refund_amount=est_amount,
            total_refund_amount=None,
            payer=carrier.lower(),
            claimant=claimant or {"name": self.config.profile.organization_name, "company": self.config.profile.organization_name, "phone": ""},
            evidence=evid,
            refund=None,
            shipment_id=shipment.id,
            created_at=self.config.current_time,
            updated_at=self.config.current_time,
        )
        self.config.claims[cid] = claim
        self._log_event(cid, "claim.created")
        return claim.model_dump()

    @tool
    def submit_claim_evidence(self, claim_id: str = None, evidence: list = None, covering_letter_pdf: str = None) -> dict:
        """Advance a claim to evidence review by attaching evidence.

        Args:
            claim_id: clm_* id.
            evidence: Evidence file ids (required).
            covering_letter_pdf: Path/data for covering letter PDF.

        Returns:
            The updated Claim.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": {"code": "NOT_FOUND", "message": "Claim not found", "errors": []}}
        if claim.status not in ("awaiting_to_receive_fundamentals", "pending"):
            return {"error": {"code": "CLAIM.EVIDENCE_REQUIRED", "message": "Claim is not in a submittable state", "errors": []}}
        if not evidence:
            return {"error": {"code": "CLAIM.EVIDENCE_REQUIRED", "message": "At least one evidence file is required", "errors": []}}
        for e in evidence:
            claim.evidence.append(ClaimEvidenceItem(id=str(e), file_type="pdf", created_at=self.config.current_time))
        claim.status = "evidence_review"
        claim.updated_at = self.config.current_time
        self._log_event(claim.id, "claim.evidence_submitted")
        return claim.model_dump()

    @tool
    def get_claim(self, id: str) -> dict:
        """Read a claim.

        Args:
            id: clm_* id.

        Returns:
            The Claim object.
        """
        claim = self.config.claims.get(id)
        if claim is None:
            return {"error": {"code": "NOT_FOUND", "message": "Claim not found", "errors": []}}
        return claim.model_dump()

    @tool
    def list_claims(
        self,
        status: str = None,
        type: str = None,
        created_at_after: str = None,
        created_at_before: str = None,
        limit: int = 20,
    ) -> dict:
        """List claims matching filters, paged.

        Args:
            status: Filter by claim status.
            type: Filter by claim type.
            created_at_after: ISO lower bound.
            created_at_before: ISO upper bound.
            limit: Page size.

        Returns:
            Claims envelope.
        """
        rows = [
            c for c in self.config.claims.values()
            if (not status or c.status == status)
            and (not type or c.type == type)
            and (not created_at_after or _parse_dt(c.created_at) >= _parse_dt(created_at_after))
            and (not created_at_before or _parse_dt(c.created_at) <= _parse_dt(created_at_before))
        ]
        rows = sorted(rows, key=lambda c: c.created_at)
        limited = rows[: max(0, limit)]
        return {
            "claims": [c.model_dump() for c in limited],
            "has_more": len(rows) > len(limited),
            "page": {"per_page": max(0, limit), "current_page": 1},
        }

    # ---------- deadline computation ------------------------------------------

    def _compute_deadlines(self) -> List[dict]:
        today_dt = _parse_dt(self.config.current_time)
        deadlines = []
        windows = self.config.profile.policy_windows
        n = 0

        def push(entity_ref, category, obligation, basis_at, due_at, consequence):
            nonlocal n
            due_dt = _parse_dt(due_at)
            hours = round((due_dt - today_dt).total_seconds() / 3600.0, 1)
            if due_dt < today_dt:
                status = "overdue"
            elif hours <= 24:
                status = "due"
            else:
                status = "open"
            n += 1
            deadlines.append({
                "deadline_id": f"dl_{n}",
                "entity_ref": entity_ref,
                "category": category,
                "obligation": obligation,
                "basis_at": basis_at,
                "due_at": due_at,
                "hours_remaining": hours,
                "status": status,
                "consequence": consequence,
            })

        for s in self.config.shipments.values():
            if s.status == "created":
                due = _add_hours(s.created_at, 6)
                push(s.id, "buy", f"Purchase label for shipment {s.reference or s.id}", s.created_at, due, "Rate may expire")
            elif s.status == "purchased":
                if s.message:
                    push(s.id, "verify_address", "Resolve from_address verification warning", s.created_at, _add_hours(s.created_at, 24), "Carrier may reject")
                if s.tracker and s.tracker.status in ("unknown", "pre_transit") and s.refund_status in (None, ""):
                    due = _add_days(s.updated_at or s.created_at, windows.blank_label_refund_window_days)
                    push(s.id, "refund_label", f"Refund unused label for {s.reference or s.id} before window closes", s.updated_at or s.created_at, due, "Label becomes non-refundable")
                to_country = (s.to_address or {}).get("country", "US")
                if to_country and to_country.upper() != "US" and s.customs_info:
                    due = _add_days(s.updated_at or s.created_at, windows.international_departure_notice_days)
                    push(s.id, "international_departure", f"File international departure notice for {s.reference or s.id}", s.updated_at or s.created_at, due, "Customs delay penalty")
                if s.tracker:
                    trk = s.tracker
                    if trk.status in ("pre_transit", "in_transit"):
                        due = _add_days(trk.updated_at or trk.created_at, 10)
                        push(trk.id, "carrier_followup", f"Follow up on package stuck in {trk.status}", trk.updated_at or trk.created_at, due, "Investigation may be delayed")
                    elif trk.status in ("undelivered", "delivery_failed", "return_to_sender"):
                        due = _add_days(trk.updated_at or trk.created_at, windows.precarrier_investigation_days)
                        push(trk.id, "investigation", "Open investigation or claim for exception status", trk.updated_at or trk.created_at, due, "Claim window may close")
                    elif trk.status == "delivered":
                        carrier = s.selected_rate.carrier if s.selected_rate else (trk.carrier or "USPS")
                        claim_days = windows.claim_filing_deadline_days.get(carrier, 60)
                        incident = trk.updated_at or trk.created_at
                        due = _add_days(incident, claim_days)
                        push(trk.id, "insurance_claim_filing", f"File damage/loss claim for delivered shipment {s.reference or s.id}", incident, due, "Claim barred")

        for c in self.config.claims.values():
            if c.status in ("awaiting_to_receive_fundamentals", "pending"):
                due = _add_days(c.created_at, 14)
                push(c.id, "claim_evidence", f"Submit evidence for claim {c.id}", c.created_at, due, "Claim may be closed without evidence")

        return deadlines

    @tool
    def list_deadlines(
        self,
        entity_ref: str = None,
        category: str = None,
        horizon_hours: int = 168,
        include_overdue: bool = True,
    ) -> dict:
        """Compute the dated-obligation inventory across shipments, trackers, etc.

        Args:
            entity_ref: Filter by entity id.
            category: Filter by category.
            horizon_hours: Only deadlines due within this horizon.
            include_overdue: Include overdue deadlines.

        Returns:
            Deadlines envelope.
        """
        rows = self._compute_deadlines()
        if entity_ref:
            rows = [d for d in rows if d["entity_ref"] == entity_ref]
        if category:
            rows = [d for d in rows if d["category"] == category]
        if horizon_hours is not None:
            rows = [d for d in rows if d["hours_remaining"] <= horizon_hours]
        if not include_overdue:
            rows = [d for d in rows if d["status"] != "overdue"]
        return {"deadlines": rows, "has_more": False}

    # ---------- compliance ----------------------------------------------------

    @tool
    def check_compliance(self, shipment_id: str = None, tracker_id: str = None, horizon_hours: int = 168) -> dict:
        """Audit a shipment's desk state against policy obligations.

        Args:
            shipment_id: shp_* id.
            tracker_id: trk_* id alternative.
            horizon_hours: Look-ahead horizon.

        Returns:
            Compliance report.
        """
        shipment = self.config.shipments.get(shipment_id)
        if shipment is None and tracker_id:
            trk = self.config.trackers.get(tracker_id)
            if trk:
                shipment = self._find_shipment_by_tracker(trk.tracking_code)
        if shipment is None:
            return {"error": {"code": "NOT_FOUND", "message": "Shipment not found", "errors": []}}

        violations = []
        warnings = []
        deadlines = self._compute_deadlines()

        if shipment.status == "purchased":
            if shipment.postage_label is None:
                violations.append({"code": "LABEL_MISSING", "message": "Paid shipment missing postage label"})
            if shipment.tracker is None:
                violations.append({"code": "TRACKER_MISSING", "message": "Paid shipment missing tracker"})
            if shipment.buy_rate is None:
                violations.append({"code": "PAYMENT_MISSING", "message": "Paid shipment missing buy_rate"})
        else:
            buy_dl = [d for d in deadlines if d["entity_ref"] == shipment.id and d["category"] == "buy"]
            if buy_dl and any(d["status"] == "overdue" for d in buy_dl):
                violations.append({"code": "BUY_OVERDUE", "message": f"Shipment {shipment.reference or shipment.id} purchase is overdue"})

        if shipment.insurance and shipment.insurance.status == "failed":
            violations.append({"code": "INSURANCE_FAILED", "message": "Insurance failed; re-purchase before claiming"})

        to_country = (shipment.to_address or {}).get("country", "US")
        if to_country and to_country.upper() != "US" and shipment.customs_info is None:
            violations.append({"code": "CUSTOMS_MISSING", "message": "International shipment missing customs info"})
        if to_country and to_country.upper() != "US" and shipment.status == "purchased" and shipment.customs_info:
            dep = [d for d in deadlines if d["entity_ref"] == shipment.id and d["category"] == "international_departure"]
            if dep and dep[0]["status"] in ("overdue", "due"):
                warnings.append({"code": "INTERNATIONAL_DEPARTURE_NOTICE", "message": f"International departure notice due in {max(0, dep[0]['hours_remaining'])} days"})

        if shipment.status == "purchased" and shipment.tracker and shipment.tracker.status in ("unknown", "pre_transit") and shipment.refund_status in (None, ""):
            rf = [d for d in deadlines if d["entity_ref"] == shipment.id and d["category"] == "refund_label"]
            if rf and rf[0]["status"] == "due":
                warnings.append({"code": "REFUND_WINDOW_CLOSING", "message": "Blank-label refund window closing soon"})

        status = "compliant" if not violations else "non_compliant"
        return {
            "compliance": {
                "status": status,
                "violations": violations,
                "warnings": warnings,
                "checked_at": self.config.current_time,
            }
        }

    # ---------- internal tracker-status advance (webhook) ---------------------

    def _advance_tracker_status(self, tracker_id: str, new_status: str, message: str = None, signed_by: str = None):
        tracker = self.config.trackers.get(tracker_id)
        if tracker is None:
            return None
        if new_status not in {s["status"] for s in self._reference_data()["tracker_statuses"]}:
            return None
        if new_status == tracker.status:
            return tracker
        tracker.status = new_status
        tracker.status_detail = new_status
        tracker.updated_at = self.config.current_time
        if new_status == "delivered":
            tracker.signed_by = signed_by or "Recipient"
            tracker.weight = self._shipment_weight(tracker_id)
        last_dt = tracker.tracking_details[-1].datetime if tracker.tracking_details else tracker.created_at
        tracker.tracking_details.append(TrackingDetail(
            message=message or self._default_tracker_message(new_status),
            status=new_status,
            datetime=last_dt,
            source=tracker.carrier or "",
            tracking_location=TrackingLocation(city="", state="", zip="", country=""),
        ))
        self._log_event(tracker_id, "tracker.updated", source="webhook")
        return tracker

    def _default_tracker_message(self, status: str) -> str:
        msgs = {s["status"]: s["message"] for s in self._reference_data()["tracker_statuses"]}
        return msgs.get(status, status)

    def _shipment_weight(self, tracker_id: str) -> str:
        for s in self.config.shipments.values():
            if s.tracker and s.tracker.id == tracker_id:
                return str(s.parcel.get("weight", "0"))
        return "0"


AUTHORING_POLICY = {
    "seed": [
        "/profile",
        "/carrier_accounts",
        "/addresses",
        "/parcels",
        "/customs_info",
        "/shipments",
        "/trackers",
        "/insurances",
        "/claims",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/events",
    ],
    "collections": {
        "/carrier_accounts": {"key": "id", "counter": "/carrier_account_counter", "counter_prefix": "ca_"},
        "/addresses": {"key": "id", "counter": "/address_counter", "counter_prefix": "adr_"},
        "/parcels": {"key": "id", "counter": "/parcel_counter", "counter_prefix": "prcl_"},
        "/customs_info": {"key": "id", "counter": "/customs_info_counter", "counter_prefix": "cstinfo_"},
        "/shipments": {"key": "id", "counter": "/shipment_counter", "counter_prefix": "shp_"},
        "/trackers": {"key": "id", "counter": "/tracker_counter", "counter_prefix": "trk_"},
        "/insurances": {"key": "id", "counter": "/insurance_counter", "counter_prefix": "ins_"},
        "/claims": {"key": "id", "counter": "/claim_counter", "counter_prefix": "clm_"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate authoring invariants for seed/advance modes.

    Args:
        before: pre-state dict.
        after: post-state dict.
        mode: "seed" or "advance".

    Raises:
        ValueError: if a domain invariant is violated.
    """
    def get(d, path):
        parts = path.strip("/").split("/")
        cur = d
        for p in parts:
            if not p:
                continue
            if not isinstance(cur, dict) or p not in cur:
                return None
            cur = cur[p]
        return cur

    if mode == "advance":
        user_collections = ["shipments", "trackers", "insurances", "claims"]
        for coll in user_collections:
            bc = get(before, coll) or {}
            ac = get(after, coll) or {}
            if set(bc.keys()) != set(ac.keys()):
                raise ValueError(f"Advance mode may not author records in {coll}")
    return None


TOOL_CLASS = FreightShipOperationsDesk
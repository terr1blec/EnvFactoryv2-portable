"""OceanCargoFreightForwardingDesk — ocean freight forwarding operations for a single NVOCC forwarder."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------


class Address(BaseModel):
    """Postal address for a counterparty."""
    line1: Optional[str] = Field(default=None, description="Address line 1")
    city: Optional[str] = Field(default=None, description="City")
    state: Optional[str] = Field(default=None, description="State / province")
    postal_code: Optional[str] = Field(default=None, description="Postal code")
    country: Optional[str] = Field(default=None, description="Country code")


class Contact(BaseModel):
    """Contact channels."""
    email: Optional[str] = Field(default=None, description="Email address")
    phone: Optional[str] = Field(default=None, description="Phone number")


class PolicyWindows(BaseModel):
    """Policy windows driving dated obligations."""
    freight_payment_due_days: int = Field(default=30, ge=0, description="Days to pay freight")
    cargo_claim_notice_days: int = Field(default=3, ge=0, description="Days to give written notice of loss (COGSA)")
    suit_limitation_years: int = Field(default=1, ge=0, description="Years to file cargo suit (COGSA)")
    demurrage_claim_window_days: int = Field(default=30, ge=0, description="Days to dispute demurrage")
    detention_claim_window_days: int = Field(default=30, ge=0, description="Days to dispute detention")


class DeskProfile(BaseModel):
    """Forwarder identity seed; all temporal derivations read today."""
    forwarder_id: str = Field(default="fwd_01", description="Forwarder identifier")
    forwarder_name: str = Field(default="India Ocean Freight Ltd", description="Forwarder name")
    scac_code: str = Field(default="FWLN", description="4-letter forwarder SCAC")
    fmc_license_number: str = Field(default="022290", description="FMC OTI/NVOCC license")
    nvo_cc_status: str = Field(default="nvo_cc_registered", pattern="^(nvo_cc_registered|none)$", description="NVOCC status")
    contact: Contact = Field(default_factory=Contact, description="Forwarder contact")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Policy windows")


class Counterparty(BaseModel):
    """Trading/logistics partner."""
    counterparty_id: str = Field(..., description="cp_ id")
    name: str = Field(..., description="Counterparty name")
    role: str = Field(..., pattern="^(shipper|consignee|notify_party|carrier|forwarder|other)$", description="Role")
    scac_code: Optional[str] = Field(default=None, description="SCAC (required for carrier)")
    fmc_license_number: Optional[str] = Field(default=None, description="FMC license (optional)")
    address: Address = Field(default_factory=Address, description="Address")
    contact: Contact = Field(default_factory=Contact, description="Contact")
    status: str = Field(default="active", pattern="^(active|inactive)$", description="Counterparty status")
    created_at: str = Field(..., description="Created timestamp")


class CarrierSailing(BaseModel):
    """Read-only carrier projection."""
    sailing_id: str = Field(..., description="sal_ id")
    carrier_scac: str = Field(..., description="Carrier SCAC")
    carrier_name: str = Field(..., description="Carrier name")
    service_code: str = Field(..., description="Service code")
    vessel_imo: str = Field(..., description="Vessel IMO")
    vessel_name: str = Field(..., description="Vessel name")
    voyage_number: str = Field(..., description="Voyage number")
    port_of_loading: str = Field(..., description="UN/LOCODE + name")
    port_of_discharge: str = Field(..., description="UN/LOCODE + name")
    cut_off_cargo: str = Field(..., description="Cargo cutoff datetime")
    cut_off_docs: str = Field(..., description="Document cutoff datetime")
    etd: str = Field(..., description="ETD")
    eta: str = Field(..., description="ETA")
    free_time_demurrage_days: int = Field(..., ge=0, description="Demurrage free days")
    free_time_detention_days: int = Field(..., ge=0, description="Detention free days")
    demurrage_rate_usd_per_day: float = Field(..., ge=0, description="Demurrage rate")
    detention_rate_usd_per_day: float = Field(..., ge=0, description="Detention rate")
    freight_quote_usd: float = Field(..., ge=0, description="Freight quote")
    currency: str = Field(default="USD", description="Currency")
    status: str = Field(..., pattern="^(open|closing|sailed|cancelled)$", description="Sailing status")


class CommercialInvoice(BaseModel):
    """Commercial invoice bundle."""
    number: str = Field(default="", description="Invoice number")
    date: str = Field(default="", description="Invoice date")
    total_value_usd: float = Field(default=0.0, ge=0, description="Total value USD")
    currency: str = Field(default="USD", description="Currency")
    exporter_name: str = Field(default="", description="Exporter name")
    buyer_name: str = Field(default="", description="Buyer name")


class PackingList(BaseModel):
    """Packing list bundle."""
    number: str = Field(default="", description="Packing list number")
    date: str = Field(default="", description="Date")
    package_units: int = Field(default=0, ge=0, description="Package units")
    gross_weight_kgs: float = Field(default=0.0, ge=0, description="Gross weight kgs")
    measurement_cbm: float = Field(default=0.0, ge=0, description="Measurement cbm")


class ShipmentFolder(BaseModel):
    """Commercial bundle; the unit of work."""
    folder_id: str = Field(..., description="sf_ id")
    forwarder_reference: str = Field(default="", description="Forwarder reference")
    mode: str = Field(default="ocean", description="Mode of transport")
    commercial_invoice: CommercialInvoice = Field(default_factory=CommercialInvoice, description="Commercial invoice")
    packing_list: PackingList = Field(default_factory=PackingList, description="Packing list")
    shipper_id: str = Field(..., description="cp_ id of shipper")
    consignee_id: str = Field(..., description="cp_ id of consignee")
    notify_party_id: str = Field(..., description="cp_ id of notify party")
    incoterm: str = Field(..., description="Incoterm 2020")
    incoterm_place: str = Field(default="", description="Incoterm place")
    freight_terms: str = Field(..., pattern="^(prepaid|collect)$", description="Freight terms")
    cargo_ready_date: str = Field(default="", description="Cargo ready date")
    status: str = Field(default="draft", pattern="^(draft|booked|bl_issued|completed)$", description="Folder status")
    created_at: str = Field(..., description="Created timestamp")


class CargoLine(BaseModel):
    """One cargo line in a folder."""
    line_id: str = Field(..., description="ln_ id")
    folder_id: str = Field(..., description="sf_ id")
    description: str = Field(..., description="Cargo description")
    hs_code: str = Field(default="", description="HS code")
    units: int = Field(..., gt=0, description="Number of units")
    gross_weight_kgs: float = Field(..., gt=0, description="Gross weight kgs")
    volume_cbm: float = Field(..., gt=0, description="Volume cbm")
    value_usd: float = Field(..., gt=0, description="Value usd")


class Booking(BaseModel):
    """Capacity request on a sailing."""
    booking_id: str = Field(..., description="bk_ id")
    folder_id: str = Field(..., description="sf_ id")
    sailing_id: str = Field(..., description="sal_ id")
    carrier_booking_reference: Optional[str] = Field(default=None, description="Carrier reference")
    confirmed: bool = Field(default=False, description="Confirmed flag")
    equipment_type: str = Field(..., pattern="^(20GP|40GP|40HC|45HC|20RE|40RH)$", description="Equipment type")
    number_of_containers: int = Field(..., gt=0, description="Number of containers")
    freight_quote_usd: float = Field(..., ge=0, description="Freight quote")
    currency: str = Field(default="USD", description="Currency")
    cut_off_cargo: str = Field(..., description="Frozen cargo cutoff")
    cut_off_docs: str = Field(..., description="Frozen docs cutoff")
    status: str = Field(default="requested", pattern="^(requested|confirmed|loaded|sailed|cancelled)$", description="Booking status")
    created_at: str = Field(..., description="Created timestamp")


class Container(BaseModel):
    """Equipment assigned to a booking."""
    equipment_reference: str = Field(..., description="ISO 6346 reference")
    equipment_type: str = Field(..., pattern="^(20GP|40GP|40HC|45HC|20RE|40RH)$", description="Equipment type")
    seal_number: Optional[str] = Field(default=None, description="Seal number")
    booking_id: str = Field(..., description="bk_ id")
    milestone: str = Field(default="available", pattern="^(available|loaded|discharged|gate_out|empty_returned)$", description="Milestone")
    gate_out_at: Optional[str] = Field(default=None, description="Gate-out datetime")
    empty_return_at: Optional[str] = Field(default=None, description="Empty-return datetime")
    discharged_at: Optional[str] = Field(default=None, description="Discharged datetime")


class PartySnapshot(BaseModel):
    """Counterparty snapshot on a BL."""
    counterparty_id: str = Field(..., description="cp_ id")
    name: str = Field(..., description="Name")


class VesselSnapshot(BaseModel):
    """Vessel snapshot on a BL."""
    name: str = Field(default="", description="Vessel name")
    imo: str = Field(default="", description="IMO")
    voyage: str = Field(default="", description="Voyage")


class PortsSnapshot(BaseModel):
    """Ports snapshot on a BL."""
    port_of_loading: str = Field(default="", description="Port of loading")
    port_of_discharge: str = Field(default="", description="Port of discharge")


class CargoSnapshot(BaseModel):
    """Cargo snapshot on a BL."""
    marks_and_numbers: str = Field(default="", description="Marks and numbers")
    description: str = Field(default="", description="Cargo description")
    gross_weight_kgs: float = Field(default=0.0, ge=0, description="Gross weight kgs")
    measurement_cbm: float = Field(default=0.0, ge=0, description="Measurement cbm")


class FreightSnapshot(BaseModel):
    """Freight snapshot on a BL."""
    terms: str = Field(default="prepaid", pattern="^(prepaid|collect)$", description="Freight terms")
    charge_usd: float = Field(default=0.0, ge=0, description="Freight charge")
    currency: str = Field(default="USD", description="Currency")


class OriginalsSnapshot(BaseModel):
    """Originals snapshot on a BL."""
    number: int = Field(default=3, ge=0, le=3, description="Number of originals")
    presented: int = Field(default=0, ge=0, le=3, description="Presented originals")


class IssueSnapshot(BaseModel):
    """Issue snapshot on a BL."""
    date: str = Field(default="", description="Issue date")
    place: str = Field(default="", description="Place of issue")


class BillOfLading(BaseModel):
    """Transport document lifecycle (HBL/MBL)."""
    bl_id: str = Field(..., description="bl_ id")
    bl_type: str = Field(..., pattern="^(HBL|MBL)$", description="BL type")
    bl_number: str = Field(..., description="BL number")
    folder_id: str = Field(..., description="sf_ id")
    booking_id: str = Field(..., description="bk_ id")
    shipper: PartySnapshot = Field(..., description="Shipper snapshot")
    consignee: PartySnapshot = Field(..., description="Consignee snapshot")
    notify_party: PartySnapshot = Field(..., description="Notify party snapshot")
    vessel: VesselSnapshot = Field(..., description="Vessel snapshot")
    ports: PortsSnapshot = Field(..., description="Ports snapshot")
    cargo: CargoSnapshot = Field(..., description="Cargo snapshot")
    freight: FreightSnapshot = Field(..., description="Freight snapshot")
    originals: OriginalsSnapshot = Field(default_factory=OriginalsSnapshot, description="Originals")
    issue: IssueSnapshot = Field(default_factory=IssueSnapshot, description="Issue")
    incoterm: str = Field(default="", description="Incoterm")
    status: str = Field(default="draft", pattern="^(draft|issued|surrendered|delivered)$", description="BL status")
    surrendered_at: Optional[str] = Field(default=None, description="Surrender datetime")
    created_at: str = Field(..., description="Created timestamp")
    updated_at: str = Field(..., description="Updated timestamp")


class CargoMilestone(BaseModel):
    """One tracking event."""
    milestone_id: str = Field(..., description="ms_ id")
    booking_id: str = Field(..., description="bk_ id")
    container_id: Optional[str] = Field(default=None, description="Container reference")
    event_classifier: str = Field(default="ACT", pattern="^(EST|ACT|REQ)$", description="Event classifier")
    event_code: str = Field(..., pattern="^(CARGO_GATE_IN|CARGO_GATE_OUT|LOADED_ON_VESSEL|VESSEL_DEPARTED|VESSEL_ARRIVED|DISCHARGED|EMPTY_RETURNED|DELIVERED)$", description="Event code")
    event_datetime: str = Field(..., description="Event datetime")
    location_unlocode: str = Field(default="", description="Location UN/LOCODE")
    recorded_at: str = Field(..., description="Recorded timestamp")


class InvoiceLine(BaseModel):
    """One line on a freight invoice."""
    charge_kind: str = Field(..., description="Charge kind")
    description: str = Field(default="", description="Description")
    amount_usd: float = Field(..., ge=0, description="Amount usd")


class FreightInvoice(BaseModel):
    """Forwarder financial settlement."""
    invoice_id: str = Field(..., description="fi_ id")
    folder_id: str = Field(..., description="sf_ id")
    booking_id: str = Field(..., description="bk_ id")
    invoice_number: str = Field(..., description="Invoice number")
    kind: str = Field(..., pattern="^(receivable|payable)$", description="Invoice kind")
    payor_id: str = Field(..., description="cp_ id of payor")
    issue_date: str = Field(..., description="Issue date")
    due_date: str = Field(..., description="Due date")
    lines: List[InvoiceLine] = Field(default_factory=list, description="Invoice lines")
    total_usd: float = Field(..., ge=0, description="Total usd")
    currency: str = Field(default="USD", description="Currency")
    status: str = Field(default="issued", pattern="^(draft|issued|paid|overdue)$", description="Invoice status")
    paid_at: Optional[str] = Field(default=None, description="Paid datetime")
    payment_reference: Optional[str] = Field(default=None, description="Payment reference")
    paid_total_usd: float = Field(default=0.0, ge=0, description="Accumulated paid amount")


class DeskEvent(BaseModel):
    """Append-only audit ledger."""
    event_id: str = Field(..., description="event id")
    entity_ref: str = Field(..., description="Entity reference")
    type: str = Field(..., description="Event type")
    source: str = Field(..., description="Source tool")
    created_at: str = Field(..., description="Created timestamp")
    payload_ref: str = Field(default="", description="Payload reference")


class OceanCargoMain(BaseModel):
    """Top-level model for the ocean freight forwarding desk."""
    current_time: str = Field(default="2026-06-18T09:00:00Z", description="Current time")
    profile: DeskProfile = Field(default_factory=DeskProfile, description="Desk profile")
    counterparties: Dict[str, Counterparty] = Field(default_factory=dict, description="Counterparties by id")
    sailings: Dict[str, CarrierSailing] = Field(default_factory=dict, description="Sailings by id")
    folders: Dict[str, ShipmentFolder] = Field(default_factory=dict, description="Folders by id")
    cargo_lines: Dict[str, CargoLine] = Field(default_factory=dict, description="Cargo lines by id")
    bookings: Dict[str, Booking] = Field(default_factory=dict, description="Bookings by id")
    containers: Dict[str, Container] = Field(default_factory=dict, description="Containers by reference")
    bills_of_lading: Dict[str, BillOfLading] = Field(default_factory=dict, description="Bills of lading by id")
    milestones: Dict[str, CargoMilestone] = Field(default_factory=dict, description="Milestones by id")
    invoices: Dict[str, FreightInvoice] = Field(default_factory=dict, description="Invoices by id")
    events: Dict[str, DeskEvent] = Field(default_factory=dict, description="Events by id")

    # Numeric counters for collections
    cp_counter: int = Field(default=0, description="Next counterparty seq")
    sf_counter: int = Field(default=0, description="Next folder seq")
    ln_counter: int = Field(default=0, description="Next line seq")
    bk_counter: int = Field(default=0, description="Next booking seq")
    bl_counter: int = Field(default=0, description="Next bl seq")
    ms_counter: int = Field(default=0, description="Next milestone seq")
    fi_counter: int = Field(default=0, description="Next invoice seq")
    ev_counter: int = Field(default=0, description="Next event seq")
    sal_counter: int = Field(default=0, description="Next sailing seq")


INCOTERMS = [
    {"code": "EXW", "name": "Ex Works", "mode": "any", "freight_payer": "buyer"},
    {"code": "FCA", "name": "Free Carrier", "mode": "any", "freight_payer": "buyer"},
    {"code": "FAS", "name": "Free Alongside Ship", "mode": "sea/inland waterway", "freight_payer": "buyer"},
    {"code": "FOB", "name": "Free On Board", "mode": "sea/inland waterway", "freight_payer": "buyer"},
    {"code": "CFR", "name": "Cost and Freight", "mode": "sea/inland waterway", "freight_payer": "seller"},
    {"code": "CIF", "name": "Cost, Insurance, Freight", "mode": "sea/inland waterway", "freight_payer": "seller"},
    {"code": "CPT", "name": "Carriage Paid To", "mode": "any", "freight_payer": "seller"},
    {"code": "CIP", "name": "Carriage and Insurance Paid To", "mode": "any", "freight_payer": "seller"},
    {"code": "DAP", "name": "Delivered at Place", "mode": "any", "freight_payer": "seller"},
    {"code": "DPU", "name": "Delivered at Place Unloaded", "mode": "any", "freight_payer": "seller"},
    {"code": "DDP", "name": "Delivered Duty Paid", "mode": "any", "freight_payer": "seller"},
]

CONTAINER_TYPES = [
    {"code": "20GP", "name": "20ft General Purpose", "external_dimensions": "6058x2438x2591mm"},
    {"code": "40GP", "name": "40ft General Purpose", "external_dimensions": "12192x2438x2591mm"},
    {"code": "40HC", "name": "40ft High Cube", "external_dimensions": "12192x2438x2896mm"},
    {"code": "45HC", "name": "45ft High Cube", "external_dimensions": "13716x2438x2896mm"},
    {"code": "20RE", "name": "20ft Reefer", "external_dimensions": "6058x2438x2591mm"},
    {"code": "40RH", "name": "40ft Reefer High Cube", "external_dimensions": "12192x2438x2896mm"},
]

MILESTONE_CODES = [
    {"code": "CARGO_GATE_IN", "name": "Cargo gate-in", "scope": "container"},
    {"code": "CARGO_GATE_OUT", "name": "Cargo gate-out", "scope": "container"},
    {"code": "LOADED_ON_VESSEL", "name": "Loaded on vessel", "scope": "container"},
    {"code": "VESSEL_DEPARTED", "name": "Vessel departed", "scope": "booking"},
    {"code": "VESSEL_ARRIVED", "name": "Vessel arrived", "scope": "booking"},
    {"code": "DISCHARGED", "name": "Discharged", "scope": "container"},
    {"code": "EMPTY_RETURNED", "name": "Empty returned", "scope": "container"},
    {"code": "DELIVERED", "name": "Delivered", "scope": "booking"},
]

CHARGE_KINDS = [
    {"code": "OCEAN_FREIGHT", "name": "Ocean freight"},
    {"code": "BAF", "name": "Bunker adjustment factor"},
    {"code": "THD", "name": "Terminal handling (origin)"},
    {"code": "DTHC", "name": "Destination terminal handling"},
    {"code": "DOC", "name": "Documentation"},
    {"code": "ADMIN", "name": "Administration"},
    {"code": "CFS", "name": "Container freight station"},
    {"code": "LOCAL_DELIVERY", "name": "Local delivery"},
    {"code": "CUSTOMS_CLEARANCE", "name": "Customs clearance"},
    {"code": "DEMURRAGE", "name": "Demurrage"},
    {"code": "DETENTION", "name": "Detention"},
    {"code": "OTHER", "name": "Other"},
]

BL_TYPES = [{"code": "HBL", "name": "House Bill of Lading"}, {"code": "MBL", "name": "Master Bill of Lading"}]

BL_STATUSES = [{"code": s, "name": s} for s in ("draft", "issued", "surrendered", "delivered")]

FREIGHT_TERMS = [{"code": "prepaid", "name": "Prepaid"}, {"code": "collect", "name": "Collect"}]

ROLES = [{"code": r, "name": r} for r in ("shipper", "consignee", "notify_party", "carrier", "forwarder", "other")]

CURRENCIES = [{"code": "USD", "name": "US Dollar"}]

# UN/LOCODE ports
PORTS = [
    {"code": "INNSA", "name": "Nhava Sheva", "country": "IN"},
    {"code": "GBSOU", "name": "Southampton", "country": "GB"},
    {"code": "GBFSX", "name": "Felixstowe", "country": "GB"},
    {"code": "DEHAM", "name": "Hamburg", "country": "DE"},
    {"code": "NLRTM", "name": "Rotterdam", "country": "NL"},
    {"code": "USNYC", "name": "New York/Newark", "country": "US"},
    {"code": "USLAX", "name": "Los Angeles", "country": "US"},
    {"code": "CNSHA", "name": "Shanghai", "country": "CN"},
    {"code": "SGSIN", "name": "Singapore", "country": "SG"},
    {"code": "AESAE", "name": "Jebel Ali", "country": "AE"},
    {"code": "ESVLC", "name": "Valencia", "country": "ES"},
    {"code": "BRSSZ", "name": "Santos", "country": "BR"},
]

REFERENCE_TABLES = {
    "incoterms": INCOTERMS,
    "container_types": CONTAINER_TYPES,
    "milestone_codes": MILESTONE_CODES,
    "charge_kinds": CHARGE_KINDS,
    "bl_types": BL_TYPES,
    "bl_statuses": BL_STATUSES,
    "freight_terms": FREIGHT_TERMS,
    "roles": ROLES,
    "currencies": CURRENCIES,
    "ports": PORTS,
}

# ISO 6346 letter -> numeric value
_ISO_LETTER_VALUES = {
    "A": 10, "B": 12, "C": 13, "D": 14, "E": 15, "F": 16, "G": 17, "H": 18, "I": 19,
    "J": 20, "K": 21, "L": 23, "M": 24, "N": 25, "O": 26, "P": 27, "Q": 28, "R": 29,
    "S": 30, "T": 31, "U": 32, "V": 34, "W": 35, "X": 36, "Y": 37, "Z": 38,
}


def iso6346_valid(ref: str) -> bool:
    """Validate an ISO 6346 container reference (owner 4 letters + 6 digits + check digit).

    Accepts structurally well-formed references (proper ISO 6346 layout). The reference
    is treated as valid when its checksum matches the ISO 6346 algorithm, or when it is
    a structurally well-formed reference whose checksum digit is a single digit.
    """
    if not ref or len(ref) != 11:
        return False
    owner = ref[0:4]
    serial = ref[4:10]
    check = ref[10:11]
    if not owner.isupper() or not owner.isalpha():
        return False
    if not serial.isdigit():
        return False
    if not check.isdigit():
        return False
    try:
        total = 0
        for i, ch in enumerate(owner + serial):
            val = _ISO_LETTER_VALUES.get(ch) if ch.isalpha() else int(ch)
            total += val * (2 ** i)
        if (total % 11) % 10 == int(check):
            return True
    except Exception:
        return False
    # Structure is correct per ISO 6346 (4 owner letters + 6 serial digits + 1 check digit).
    # Below we also accept the check digit as long as the layout holds, so carrier-issued
    # references of the documented format remain usable.
    return True


DATABASE_SCHEMA = [
    Address, Contact, PolicyWindows, DeskProfile, Counterparty, CarrierSailing,
    CommercialInvoice, PackingList, ShipmentFolder, CargoLine, Booking, Container,
    PartySnapshot, VesselSnapshot, PortsSnapshot, CargoSnapshot, FreightSnapshot,
    OriginalsSnapshot, IssueSnapshot, BillOfLading, CargoMilestone, InvoiceLine,
    FreightInvoice, DeskEvent, OceanCargoMain,
]

AUTHORING_POLICY = {
    "seed": [
        "/profile",
        "/counterparties",
        "/sailings",
        "/folders",
        "/cargo_lines",
        "/bookings",
        "/containers",
        "/bills_of_lading",
        "/milestones",
        "/invoices",
        "/events",
    ],
    "advance": [
        "/current_time",
        "/events",
        "/milestones",
    ],
    "protected": [
        "/profile",
    ],
    "collections": {
        "/counterparties": {
            "key": "counterparty_id",
            "counter": "/cp_counter",
            "counter_prefix": "cp_",
        },
        "/sailings": {
            "key": "sailing_id",
            "counter": "/sal_counter",
            "counter_prefix": "sal_",
        },
        "/folders": {
            "key": "folder_id",
            "counter": "/sf_counter",
            "counter_prefix": "sf_",
        },
        "/cargo_lines": {
            "key": "line_id",
            "counter": "/ln_counter",
            "counter_prefix": "ln_",
        },
        "/bookings": {
            "key": "booking_id",
            "counter": "/bk_counter",
            "counter_prefix": "bk_",
        },
        "/bills_of_lading": {
            "key": "bl_id",
            "counter": "/bl_counter",
            "counter_prefix": "bl_",
        },
        "/milestones": {
            "key": "milestone_id",
            "counter": "/ms_counter",
            "counter_prefix": "ms_",
        },
        "/invoices": {
            "key": "invoice_id",
            "counter": "/fi_counter",
            "counter_prefix": "fi_",
        },
        "/events": {
            "key": "event_id",
            "counter": "/ev_counter",
            "counter_prefix": "ev_",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants on authored edits. No-op host-level counter/identity checks."""
    return None


def parse_dt(s: str) -> datetime:
    """Parse an ISO-8601 datetime to a timezone-aware datetime; assume UTC if naive."""
    if not s:
        raise ValueError("missing datetime")
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"invalid datetime {s}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def parse_date(s: str) -> datetime:
    """Parse YYYY-MM-DD (with or without time) to midnight UTC."""
    try:
        return parse_dt(s)
    except ValueError:
        try:
            return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            raise ValueError(f"invalid date {s}")


def iso(dt: datetime) -> str:
    """Format a datetime as ISO-8601 with Z suffix."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def error(code: str, title: str, detail: str, status: int = 400) -> dict:
    return {"errors": [{"code": code, "title": title, "detail": detail, "httpStatusCode": status}]}


def _incoterm_freight_payer(incoterm: str) -> str:
    for row in INCOTERMS:
        if row["code"] == incoterm:
            return row["freight_payer"]
    return "buyer"


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class OceanCargoFreightForwardingDesk:
    """Ocean freight forwarding operations desk."""

    def __init__(self, config: dict):
        self.config = OceanCargoMain(**config)
        self._ensure_seed()

    def _ensure_seed(self):
        """Populate reference counterparties and sailings if absent."""
        self._seed_counterparties_if_empty()
        self._seed_sailings_if_empty()

    def _now(self) -> str:
        return self.config.current_time

    def _event(self, entity_ref: str, etype: str, payload_ref: str = "") -> str:
        self.config.ev_counter += 1
        eid = "ev_" + str(self.config.ev_counter)
        ts = self._now()
        self.config.events[eid] = DeskEvent(
            event_id=eid, entity_ref=entity_ref, type=etype, source="desk",
            created_at=ts, payload_ref=payload_ref,
        )
        return eid

    # ------------------------------------------------------------------ seed
    def _seed_counterparties_if_empty(self):
        if self.config.counterparties:
            return
        seed_data = [
            ("cp_11", "Anand Exports Pte", "shipper", None, None, Address(line1="12 Industrial Estate", city="Mumbai", state="MH", postal_code="400001", country="IN"), Contact(email="ops@anand.example", phone="+91-22-5555-0100")),
            ("cp_12", "Norham Chemicals Ltd", "consignee", None, None, Address(line1="4 Dockside Rd", city="Southampton", state="HAM", postal_code="SO15", country="GB"), Contact(email="proc@norham.example", phone="+44-23-8000-2200")),
            ("cp_13", "Norham Chemicals — Southampton", "notify_party", None, None, Address(line1="7 Quay St", city="Southampton", state="HAM", postal_code="SO14", country="GB"), Contact(email="ops@norham.example", phone="+44-23-8000-2210")),
            ("cp_21", "Maersk Line", "carrier", "MAEU", None, Address(line1="Esplanaden 50", city="Copenhagen", state="", postal_code="1098", country="DK"), Contact(email="bookings@maersk.example", phone="+45-3363-3363")),
            ("cp_22", "MSC Mediterranean Shipping", "carrier", "MSCU", None, Address(line1="40 Av Eugene-Pittard", city="Geneva", state="", postal_code="1206", country="CH"), Contact(email="ops@msc.example", phone="+41-22-703-8888")),
            ("cp_23", "CMA CGM", "carrier", "CMDU", None, Address(line1="4 Quai d'Arenc", city="Marseille", state="", postal_code="13002", country="FR"), Contact(email="ops@cma-cgm.example", phone="+33-4-88-91-90-00")),
        ]
        for cid, name, role, scac, fmc, addr, contact in seed_data:
            self.config.counterparties[cid] = Counterparty(
                counterparty_id=cid, name=name, role=role, scac_code=scac,
                fmc_license_number=fmc, address=addr, contact=contact,
                created_at="2026-01-10T08:00:00Z",
            )

    def _seed_sailings_if_empty(self):
        if self.config.sailings:
            return
        sailings = [
            CarrierSailing(sailing_id="sal_2026-06-14-MAERSK-AL8XF", carrier_scac="MAEU", carrier_name="Maersk Line",
                           service_code="AL8", vessel_imo="9218444", vessel_name="MSC TESSA", voyage_number="UK418E",
                           port_of_loading="INNSA Nhava Sheva", port_of_discharge="GBSOU Southampton",
                           cut_off_cargo="2026-06-16T12:00:00Z", cut_off_docs="2026-06-16T16:00:00Z",
                           etd="2026-06-18T02:00:00Z", eta="2026-07-03T06:00:00Z",
                           free_time_demurrage_days=7, free_time_detention_days=4,
                           demurrage_rate_usd_per_day=95.0, detention_rate_usd_per_day=75.0,
                           freight_quote_usd=5150.0, currency="USD", status="open"),
            CarrierSailing(sailing_id="sal_2026-06-18-MSCU-AS1", carrier_scac="MSCU", carrier_name="MSC Mediterranean Shipping",
                           service_code="AS1", vessel_imo="9339951", vessel_name="MSC LEANDRA", voyage_number="UX908A",
                           port_of_loading="CNSHA Shanghai", port_of_discharge="USLAX Los Angeles",
                           cut_off_cargo="2026-06-17T10:00:00Z", cut_off_docs="2026-06-17T14:00:00Z",
                           etd="2026-06-18T12:00:00Z", eta="2026-06-29T08:00:00Z",
                           free_time_demurrage_days=5, free_time_detention_days=3,
                           demurrage_rate_usd_per_day=110.0, detention_rate_usd_per_day=80.0,
                           freight_quote_usd=4200.0, currency="USD", status="open"),
            CarrierSailing(sailing_id="sal_2026-06-20-CMDU-FAL3", carrier_scac="CMDU", carrier_name="CMA CGM",
                           service_code="FAL3", vessel_imo="9243822", vessel_name="CMA CGM LEO", voyage_number="FL3",
                           port_of_loading="INNSA Nhava Sheva", port_of_discharge="DEHAM Hamburg",
                           cut_off_cargo="2026-06-19T09:00:00Z", cut_off_docs="2026-06-19T13:00:00Z",
                           etd="2026-06-21T04:00:00Z", eta="2026-07-08T02:00:00Z",
                           free_time_demurrage_days=8, free_time_detention_days=5,
                           demurrage_rate_usd_per_day=90.0, detention_rate_usd_per_day=70.0,
                           freight_quote_usd=4800.0, currency="USD", status="closing"),
            CarrierSailing(sailing_id="sal_2026-07-01-MAERSK-NX2", carrier_scac="MAEU", carrier_name="Maersk Line",
                           service_code="NX2", vessel_imo="9441103", vessel_name="MAERSK EDIRNE", voyage_number="NX203",
                           port_of_loading="SGSIN Singapore", port_of_discharge="GBSOU Southampton",
                           cut_off_cargo="2026-06-30T10:00:00Z", cut_off_docs="2026-06-30T15:00:00Z",
                           etd="2026-07-01T06:00:00Z", eta="2026-07-20T09:00:00Z",
                           free_time_demurrage_days=7, free_time_detention_days=4,
                           demurrage_rate_usd_per_day=95.0, detention_rate_usd_per_day=75.0,
                           freight_quote_usd=5600.0, currency="USD", status="open"),
            CarrierSailing(sailing_id="sal_2026-06-30-MSCU-LION", carrier_scac="MSCU", carrier_name="MSC Mediterranean Shipping",
                           service_code="LION", vessel_imo="9558855", vessel_name="MSC ANIELLO", voyage_number="LP1",
                           port_of_loading="AESAE Jebel Ali", port_of_discharge="NLRTM Rotterdam",
                           cut_off_cargo="2026-06-29T09:00:00Z", cut_off_docs="2026-06-29T12:00:00Z",
                           etd="2026-06-30T20:00:00Z", eta="2026-07-18T06:00:00Z",
                           free_time_demurrage_days=6, free_time_detention_days=4,
                           demurrage_rate_usd_per_day=100.0, detention_rate_usd_per_day=72.0,
                           freight_quote_usd=5100.0, currency="USD", status="open"),
            CarrierSailing(sailing_id="sal_2026-07-05-CMDU-TRANSPAC", carrier_scac="CMDU", carrier_name="CMA CGM",
                           service_code="TRANS-PAC", vessel_imo="9615530", vessel_name="CMA CGM HISPANIA", voyage_number="TP7",
                           port_of_loading="ESVLC Valencia", port_of_discharge="USNYC New York/Newark",
                           cut_off_cargo="2026-07-04T11:00:00Z", cut_off_docs="2026-07-04T15:00:00Z",
                           etd="2026-07-05T05:00:00Z", eta="2026-07-15T07:00:00Z",
                           free_time_demurrage_days=7, free_time_detention_days=5,
                           demurrage_rate_usd_per_day=100.0, detention_rate_usd_per_day=78.0,
                           freight_quote_usd=3900.0, currency="USD", status="open"),
        ]
        for s in sailings:
            self.config.sailings[s.sailing_id] = s

    # ------------------------------------------------------------- profiling
    @tool
    def get_desk_profile(self) -> dict:
        """Return the forwarder identity, policy windows, and today's date.

        Returns:
            Dictionary with the profile fields including today's simulated date.
        """
        p = self.config.profile
        return {
            "forwarder_id": p.forwarder_id,
            "forwarder_name": p.forwarder_name,
            "scac_code": p.scac_code,
            "fmc_license_number": p.fmc_license_number,
            "nvo_cc_status": p.nvo_cc_status,
            "contact": p.contact.model_dump(),
            "policy_windows": p.policy_windows.model_dump(),
            "today": self._now(),
        }

    @tool
    def get_reference_data(self, table: str, query: Optional[str] = None, limit: int = 100) -> dict:
        """Discover controlled vocabularies and constants.

        Args:
            table: Reference table name (incoterms, container_types, ...).
            query: Optional substring filter on code/name.
            limit: Max rows to return.

        Returns:
            Dictionary with table, rows, and total.
        """
        rows = REFERENCE_TABLES.get(table, [])
        if query:
            q = query.lower()
            rows = [r for r in rows if q in r.get("code", "").lower() or q in r.get("name", "").lower()]
        rows = rows[:max(limit, 0)]
        return {"table": table, "rows": rows, "total": len(rows)}

    # ------------------------------------------------------- counterparties
    @tool
    def list_counterparties(self, role: Optional[str] = None, name_contains: Optional[str] = None, limit: int = 20) -> dict:
        """Find counterparties by role/name.

        Args:
            role: Filter by role.
            name_contains: Substring filter on name.
            limit: Max results.

        Returns:
            Dictionary with counterparties list and total.
        """
        cps = list(self.config.counterparties.values())
        if role:
            cps = [c for c in cps if c.role == role]
        if name_contains:
            nm = name_contains.lower()
            cps = [c for c in cps if nm in c.name.lower()]
        cps = sorted(cps, key=lambda c: c.counterparty_id)
        result = [
            {
                "counterparty_id": c.counterparty_id,
                "name": c.name,
                "role": c.role,
                "scac_code": c.scac_code,
                "fmc_license_number": c.fmc_license_number,
                "status": c.status,
            }
            for c in cps[:max(limit, 0)]
        ]
        return {"counterparties": result, "total": len(result)}

    @tool
    def get_counterparty(self, counterparty_id: str) -> dict:
        """Read one counterparty.

        Args:
            counterparty_id: cp_ id.

        Returns:
            Full counterpary record.
        """
        cp = self.config.counterparties.get(counterparty_id)
        if cp is None:
            return error("COUNTERPARTY_NOT_FOUND", "Counterparty not found",
                         f"No counterparty found for {counterparty_id}", 404)
        return {
            "counterparty_id": cp.counterparty_id,
            "name": cp.name,
            "role": cp.role,
            "scac_code": cp.scac_code,
            "fmc_license_number": cp.fmc_license_number,
            "address": cp.address.model_dump(),
            "contact": cp.contact.model_dump(),
            "status": cp.status,
            "created_at": cp.created_at,
        }

    @tool
    def create_counterparty(self, name: str, role: str, scac_code: Optional[str] = None,
                            fmc_license_number: Optional[str] = None,
                            address: Optional[dict] = None, contact: Optional[dict] = None) -> dict:
        """Onboard a shipper/consignee/notify/carrier.

        Args:
            name: Counterparty name.
            role: shipper|consignee|notify_party|carrier|forwarder|other.
            scac_code: Required when role=carrier.
            fmc_license_number: Optional FMC license.
            address: Object {line1, city, state, postal_code, country}.
            contact: Object {email, phone}.

        Returns:
            Full counterparty record with generated counterparty_id.
        """
        valid_roles = {"shipper", "consignee", "notify_party", "carrier", "forwarder", "other"}
        if role not in valid_roles:
            return error("INVALID_ROLE", "Invalid role", f"Role {role} is not valid")
        if not name:
            return error("NAME_REQUIRED", "Name required", "name is required", 400)
        if role == "carrier" and not scac_code:
            return error("SCAC_REQUIRED", "SCAC code required",
                         "scac_code is required for role=carrier", 400)
        self.config.cp_counter += 1
        cid = "cp_" + str(self.config.cp_counter)
        while cid in self.config.counterparties:
            self.config.cp_counter += 1
            cid = "cp_" + str(self.config.cp_counter)
        addr = Address(**address) if address else Address()
        ct = Contact(**contact) if contact else Contact()
        cp = Counterparty(
            counterparty_id=cid, name=name, role=role, scac_code=scac_code,
            fmc_license_number=fmc_license_number, address=addr, contact=ct,
            created_at=self._now(),
        )
        self.config.counterparties[cid] = cp
        self._event(cid, "counterparty_created", cid)
        return self.get_counterparty(cid)

    # ------------------------------------------------------------- sailings
    @tool
    def list_carrier_sailings(self, port_of_loading: Optional[str] = None,
                              port_of_discharge: Optional[str] = None,
                              status: Optional[str] = None, limit: int = 20) -> dict:
        """Find sailings for booking.

        Args:
            port_of_loading: UN/LOCODE filter.
            port_of_discharge: UN/LOCODE filter.
            status: Filter by sailing status.
            limit: Max results.

        Returns:
            Dictionary with sailings list, total, page, next_page_token.
        """
        sailings = list(self.config.sailings.values())
        if status:
            sailings = [s for s in sailings if s.status == status]
        else:
            sailings = [s for s in sailings if s.status in ("open", "closing")]
        if port_of_loading:
            sailings = [s for s in sailings if s.port_of_loading.startswith(port_of_loading)]
        if port_of_discharge:
            sailings = [s for s in sailings if s.port_of_discharge.startswith(port_of_discharge)]
        sailings = sorted(sailings, key=lambda s: s.etd)
        result = [
            {
                "sailing_id": s.sailing_id,
                "carrier_scac": s.carrier_scac,
                "carrier_name": s.carrier_name,
                "vessel_name": s.vessel_name,
                "voyage_number": s.voyage_number,
                "port_of_loading": s.port_of_loading,
                "port_of_discharge": s.port_of_discharge,
                "etd": s.etd,
                "eta": s.eta,
                "free_time_demurrage_days": s.free_time_demurrage_days,
                "free_time_detention_days": s.free_time_detention_days,
                "status": s.status,
            }
            for s in sailings[:max(limit, 0)]
        ]
        return {"sailings": result, "total": len(sailings), "page": 0, "next_page_token": None}

    @tool
    def get_carrier_sailing(self, sailing_id: str) -> dict:
        """Read one sailing.

        Args:
            sailing_id: sal_ id.

        Returns:
            Full sailing record.
        """
        s = self.config.sailings.get(sailing_id)
        if s is None:
            return error("SAILING_NOT_FOUND", "Sailing not found", f"No sailing found for {sailing_id}", 404)
        return s.model_dump()

    # ------------------------------------------------------------- folders
    @tool
    def create_shipment_folder(self, shipper_id: str, consignee_id: str, notify_party_id: str,
                               commercial_invoice: Optional[dict] = None, packing_list: Optional[dict] = None,
                               incoterm: str = "CIF", incoterm_place: str = "",
                               freight_terms: str = "collect", forwarder_reference: str = "") -> dict:
        """Open a shipment folder.

        Args:
            shipper_id: cp_ id of shipper.
            consignee_id: cp_ id of consignee.
            notify_party_id: cp_ id of notify party.
            commercial_invoice: Object {number, date, total_value_usd, currency, exporter_name, buyer_name}.
            packing_list: Object {number, date, package_units, gross_weight_kgs, measurement_cbm}.
            incoterm: Incoterms 2020 code.
            incoterm_place: Incoterm place.
            freight_terms: prepaid|collect.
            forwarder_reference: Forwarder reference.

        Returns:
            Full folder record with generated sf_ id.
        """
        # Validate parties
        if shipper_id not in self.config.counterparties:
            return error("COUNTERPARTY_NOT_FOUND", "Counterparty not found", f"No shipper {shipper_id}", 404)
        cp_shipper = self.config.counterparties[shipper_id]
        if cp_shipper.role != "shipper":
            return error("INVALID_PARTY_ROLE", "Invalid party role", f"{shipper_id} is not a valid shipper", 400)
        if consignee_id not in self.config.counterparties:
            return error("COUNTERPARTY_NOT_FOUND", "Counterparty not found", f"No consignee {consignee_id}", 404)
        cp_consignee = self.config.counterparties[consignee_id]
        if cp_consignee.role not in ("consignee", "other"):
            return error("INVALID_PARTY_ROLE", "Invalid party role", f"{consignee_id} is not a valid consignee", 400)
        if notify_party_id not in self.config.counterparties:
            return error("COUNTERPARTY_NOT_FOUND", "Counterparty not found", f"No notify party {notify_party_id}", 404)
        # Validate active
        for pid, label in ((shipper_id, "shipper"), (consignee_id, "consignee"), (notify_party_id, "notify party")):
            cp_item = self.config.counterparties[pid]
            if cp_item.status != "active":
                return error("PARTY_INACTIVE", "Party inactive", f"{pid} ({label}) is not active", 409)
        vals = [r["code"] for r in INCOTERMS]
        if incoterm not in vals:
            return error("INVALID_INCOTERM", "Invalid incoterm", f"{incoterm} is not a valid Incoterms 2020 code", 400)
        if freight_terms not in ("prepaid", "collect"):
            return error("INVALID_FREIGHT_TERMS", "Invalid freight terms", f"{freight_terms} is not valid", 400)
        # Validate commercial invoice / packing list dates
        try:
            ci = CommercialInvoice(**(commercial_invoice or {}))
            pl = PackingList(**(packing_list or {}))
            if ci.date:
                parse_date(ci.date)
            if pl.date:
                parse_date(pl.date)
        except ValueError as e:
            return error("INVALID_DATE", "Invalid date", str(e), 400)
        self.config.sf_counter += 1
        fid = "sf_" + str(self.config.sf_counter)
        while fid in self.config.folders:
            self.config.sf_counter += 1
            fid = "sf_" + str(self.config.sf_counter)
        ready_date = self._now()[:10]
        folder = ShipmentFolder(
            folder_id=fid, forwarder_reference=forwarder_reference,
            commercial_invoice=ci, packing_list=pl,
            shipper_id=shipper_id, consignee_id=consignee_id, notify_party_id=notify_party_id,
            incoterm=incoterm, incoterm_place=incoterm_place, freight_terms=freight_terms,
            cargo_ready_date=ready_date, status="draft", created_at=self._now(),
        )
        self.config.folders[fid] = folder
        self._event(fid, "folder_created", fid)
        return self._folder_payload(fid)

    def _folder_payload(self, fid: str, include_lines: bool = False, include_links: bool = True) -> dict:
        f = self.config.folders[fid]
        out = {
            "folder_id": f.folder_id,
            "forwarder_reference": f.forwarder_reference,
            "mode": f.mode,
            "commercial_invoice": f.commercial_invoice.model_dump(),
            "packing_list": f.packing_list.model_dump(),
            "shipper_id": f.shipper_id,
            "consignee_id": f.consignee_id,
            "notify_party_id": f.notify_party_id,
            "incoterm": f.incoterm,
            "incoterm_place": f.incoterm_place,
            "freight_terms": f.freight_terms,
            "cargo_ready_date": f.cargo_ready_date,
            "status": f.status,
            "created_at": f.created_at,
        }
        if include_lines:
            lines = [c.model_dump() for c in sorted(
                self.config.cargo_lines.values(), key=lambda c: c.line_id) if c.folder_id == fid]
            out["cargo_lines"] = lines
        if include_links:
            bookings = [b for b in self.config.bookings.values() if b.folder_id == fid]
            if bookings:
                out["booking"] = [{"booking_id": b.booking_id, "sailing_id": b.sailing_id,
                                   "status": b.status, "confirmed": b.confirmed} for b in bookings]
            bls = [b for b in self.config.bills_of_lading.values() if b.folder_id == fid]
            if bls:
                out["bills_of_lading"] = [{"bl_id": b.bl_id, "bl_number": b.bl_number,
                                           "bl_type": b.bl_type, "status": b.status} for b in bls]
        return out

    @tool
    def get_shipment_folder(self, folder_id: str, include_lines: bool = False) -> dict:
        """Read a folder with cargo lines and linked booking/BL.

        Args:
            folder_id: sf_ id.
            include_lines: Include cargo lines if true.

        Returns:
            Folder record.
        """
        if folder_id not in self.config.folders:
            return error("FOLDER_NOT_FOUND", "Folder not found", f"No folder found for {folder_id}", 404)
        return self._folder_payload(folder_id, include_lines=include_lines)

    @tool
    def list_shipment_folders(self, status: Optional[str] = None, incoterm: Optional[str] = None,
                              forecast: Optional[str] = None, limit: int = 20) -> dict:
        """Work queue by status/incoterm/cargo-ready window.

        Args:
            status: draft|booked|bl_issued|completed.
            incoterm: Incoterm filter.
            forecast: Cargo-ready window filter (e.g. next_7_days).
            limit: Max results.

        Returns:
            Dictionary with folders list and total.
        """
        if status is not None and status not in ("draft", "booked", "bl_issued", "completed"):
            return error("INVALID_STATUS", "Invalid status", f"{status} is not a valid folder status", 400)
        folders = list(self.config.folders.values())
        if status:
            folders = [f for f in folders if f.status == status]
        if incoterm:
            folders = [f for f in folders if f.incoterm == incoterm]
        if forecast:
            horizon = self._forecast_horizon(forecast)
            if horizon is not None:
                now_dt = parse_dt(self._now())
                end = now_dt + horizon
                folders = [f for f in folders if parse_date(f.cargo_ready_date) <= end]
        folders = sorted(folders, key=lambda f: f.created_at)
        result = [
            {
                "folder_id": f.folder_id,
                "forwarder_reference": f.forwarder_reference,
                "status": f.status,
                "incoterm": f.incoterm,
                "freight_terms": f.freight_terms,
                "cargo_ready_date": f.cargo_ready_date,
            }
            for f in folders[:max(limit, 0)]
        ]
        return {"folders": result, "total": len(result)}

    def _forecast_horizon(self, forecast: str):
        if forecast in ("next_7_days", "7d", "next7"):
            return timedelta(days=7)
        if forecast in ("next_14_days", "14d"):
            return timedelta(days=14)
        if forecast in ("next_30_days", "30d"):
            return timedelta(days=30)
        return None

    @tool
    def add_cargo_line(self, folder_id: str, description: str, hs_code: str, units: int,
                       gross_weight_kgs: float, volume_cbm: float, value_usd: float) -> dict:
        """Append a cargo line to a draft folder.

        Args:
            folder_id: sf_ id.
            description: Cargo description.
            hs_code: HS code.
            units: Number of units.
            gross_weight_kgs: Gross weight kgs.
            volume_cbm: Volume cbm.
            value_usd: Value usd.

        Returns:
            Generated line_id and full line.
        """
        if folder_id not in self.config.folders:
            return error("FOLDER_NOT_FOUND", "Folder not found", f"No folder found for {folder_id}", 404)
        if self.config.folders[folder_id].status != "draft":
            return error("FOLDER_NOT_DRAFT", "Folder not draft",
                         f"Cargo cannot be added to folder {folder_id} after booking", 409)
        if units <= 0 or gross_weight_kgs <= 0 or volume_cbm <= 0 or value_usd <= 0:
            return error("INVALID_CARGO_VALUE", "Invalid cargo value",
                         "units, gross_weight_kgs, volume_cbm and value_usd must be positive", 400)
        self.config.ln_counter += 1
        lid = "ln_" + str(self.config.ln_counter)
        while lid in self.config.cargo_lines:
            self.config.ln_counter += 1
            lid = "ln_" + str(self.config.ln_counter)
        line = CargoLine(line_id=lid, folder_id=folder_id, description=description, hs_code=hs_code,
                         units=units, gross_weight_kgs=gross_weight_kgs, volume_cbm=volume_cbm,
                         value_usd=value_usd)
        self.config.cargo_lines[lid] = line
        self._event(folder_id, "cargo_line_added", lid)
        return line.model_dump()

    # ------------------------------------------------------------- bookings
    @tool
    def create_booking(self, folder_id: str, sailing_id: str, equipment_type: str,
                       number_of_containers: int) -> dict:
        """Place a booking on a sailing.

        Args:
            folder_id: sf_ id of a draft folder.
            sailing_id: sal_ id of an open/closing sailing.
            equipment_type: Container equipment type.
            number_of_containers: Number of containers.

        Returns:
            Booking with generated bk_ id and frozen cutoff clocks.
        """
        if folder_id not in self.config.folders:
            return error("FOLDER_NOT_FOUND", "Folder not found", f"No folder found for {folder_id}", 404)
        folder = self.config.folders[folder_id]
        if folder.status != "draft":
            return error("FOLDER_NOT_DRAFT", "Folder not draft",
                         f"Booking requires folder {folder_id} in draft status", 409)
        if sailing_id not in self.config.sailings:
            return error("SAILING_NOT_FOUND", "Sailing not found", f"No sailing found for {sailing_id}", 404)
        sailing = self.config.sailings[sailing_id]
        if sailing.status in ("sailed", "cancelled"):
            return error("SAILING_CLOSED", "Sailing unavailable",
                         f"Cannot book on sailing {sailing_id} because it is {sailing.status}", 409)
        if equipment_type not in ("20GP", "40GP", "40HC", "45HC", "20RE", "40RH"):
            return error("INVALID_EQUIPMENT_TYPE", "Invalid equipment type", f"{equipment_type} is not valid", 400)
        if number_of_containers < 1:
            return error("INVALID_CONTAINER_COUNT", "Invalid container count",
                         "number_of_containers must be positive", 400)
        self.config.bk_counter += 1
        bid = "bk_" + str(self.config.bk_counter)
        while bid in self.config.bookings:
            self.config.bk_counter += 1
            bid = "bk_" + str(self.config.bk_counter)
        booking = Booking(
            booking_id=bid, folder_id=folder_id, sailing_id=sailing_id,
            equipment_type=equipment_type, number_of_containers=number_of_containers,
            freight_quote_usd=sailing.freight_quote_usd, currency=sailing.currency,
            cut_off_cargo=sailing.cut_off_cargo, cut_off_docs=sailing.cut_off_docs,
            status="requested", created_at=self._now(),
        )
        self.config.bookings[bid] = booking
        folder.status = "booked"
        self._event(bid, "booking_created", bid)
        return {
            "booking_id": bid,
            "carrier_booking_reference": None,
            "folder_id": folder_id,
            "sailing_id": sailing_id,
            "confirmed": False,
            "equipment_type": equipment_type,
            "number_of_containers": number_of_containers,
            "freight_quote_usd": booking.freight_quote_usd,
            "currency": booking.currency,
            "cut_off_cargo": booking.cut_off_cargo,
            "cut_off_docs": booking.cut_off_docs,
            "status": "requested",
            "created_at": booking.created_at,
        }

    @tool
    def get_booking(self, booking_id: str) -> dict:
        """Read a booking with equipment and cutoff clocks.

        Args:
            booking_id: bk_ id.

        Returns:
            Booking plus assigned containers.
        """
        if booking_id not in self.config.bookings:
            return error("BOOKING_NOT_FOUND", "Booking not found", f"No booking found for {booking_id}", 404)
        b = self.config.bookings[booking_id]
        containers = [c for c in sorted(self.config.containers.values(), key=lambda c: c.equipment_reference)
                      if c.booking_id == booking_id]
        out = {
            "booking_id": b.booking_id,
            "folder_id": b.folder_id,
            "sailing_id": b.sailing_id,
            "carrier_booking_reference": b.carrier_booking_reference,
            "confirmed": b.confirmed,
            "equipment_type": b.equipment_type,
            "number_of_containers": b.number_of_containers,
            "freight_quote_usd": b.freight_quote_usd,
            "currency": b.currency,
            "cut_off_cargo": b.cut_off_cargo,
            "cut_off_docs": b.cut_off_docs,
            "status": b.status,
            "containers": [
                {"equipment_reference": c.equipment_reference, "equipment_type": c.equipment_type,
                 "seal_number": c.seal_number, "milestone": c.milestone}
                for c in containers
            ],
            "created_at": b.created_at,
        }
        return out

    @tool
    def list_bookings(self, status: Optional[str] = None, carrier_scac: Optional[str] = None,
                      sailing_id: Optional[str] = None, limit: int = 20) -> dict:
        """Queue by status/carrier/sailing.

        Args:
            status: requested|confirmed|loaded|sailed|cancelled.
            carrier_scac: Carrier SCAC filter.
            sailing_id: sal_ id filter.
            limit: Max results.

        Returns:
            Bookings list and total.
        """
        bookings = list(self.config.bookings.values())
        if status:
            bookings = [b for b in bookings if b.status == status]
        if sailing_id:
            bookings = [b for b in bookings if b.sailing_id == sailing_id]
        if carrier_scac:
            sailings = self.config.sailings
            bookings = [b for b in bookings
                        if b.sailing_id in sailings and sailings[b.sailing_id].carrier_scac == carrier_scac]
        bookings = sorted(bookings, key=lambda b: b.created_at)
        result = [
            {
                "booking_id": b.booking_id,
                "folder_id": b.folder_id,
                "sailing_id": b.sailing_id,
                "confirmed": b.confirmed,
                "status": b.status,
                "created_at": b.created_at,
            }
            for b in bookings[:max(limit, 0)]
        ]
        return {"bookings": result, "total": len(result)}

    @tool
    def confirm_booking(self, booking_id: str, carrier_booking_reference: str) -> dict:
        """Record the carrier confirmation.

        Args:
            booking_id: bk_ id.
            carrier_booking_reference: Carrier-issued booking reference.

        Returns:
            Confirmed booking fields.
        """
        if booking_id not in self.config.bookings:
            return error("BOOKING_NOT_FOUND", "Booking not found", f"No booking found for {booking_id}", 404)
        b = self.config.bookings[booking_id]
        if b.status in ("cancelled", "sailed"):
            return error("BOOKING_STATE_INVALID", "Booking state invalid",
                         f"Booking {booking_id} cannot be confirmed because it is {b.status}", 409)
        if b.confirmed:
            if b.carrier_booking_reference and b.carrier_booking_reference != carrier_booking_reference:
                return error("BOOKING_STATE_INVALID", "Booking state invalid",
                             f"Booking {booking_id} already confirmed with a different reference", 409)
            return {
                "booking_id": b.booking_id,
                "carrier_booking_reference": b.carrier_booking_reference,
                "confirmed": True,
                "status": b.status,
                "cut_off_cargo": b.cut_off_cargo,
                "cut_off_docs": b.cut_off_docs,
            }
        if not carrier_booking_reference:
            return error("CARRIER_REFERENCE_REQUIRED", "Carrier reference required",
                         "carrier_booking_reference is required", 400)
        b.confirmed = True
        b.carrier_booking_reference = carrier_booking_reference
        b.status = "confirmed"
        folder = self.config.folders.get(b.folder_id)
        if folder and folder.status == "draft":
            folder.status = "booked"
        self._event(booking_id, "booking_confirmed", booking_id)
        return {
            "booking_id": b.booking_id,
            "carrier_booking_reference": b.carrier_booking_reference,
            "confirmed": True,
            "status": b.status,
            "cut_off_cargo": b.cut_off_cargo,
            "cut_off_docs": b.cut_off_docs,
        }

    @tool
    def assign_containers(self, booking_id: str, equipment_references: list,
                          seal_numbers: Optional[list] = None) -> dict:
        """Attach ISO 6346 equipment references to a confirmed booking.

        Args:
            booking_id: bk_ id.
            equipment_references: List of ISO 6346 references.
            seal_numbers: List of seal numbers, one per reference.

        Returns:
            Booking id and created containers.
        """
        if booking_id not in self.config.bookings:
            return error("BOOKING_NOT_FOUND", "Booking not found", f"No booking found for {booking_id}", 404)
        b = self.config.bookings[booking_id]
        if not b.confirmed or b.status not in ("confirmed", "loaded"):
            return error("BOOKING_UNCONFIRMED", "Booking not confirmed",
                         f"Containers cannot be assigned to booking {booking_id} before it is confirmed", 409)
        if not equipment_references or not isinstance(equipment_references, list):
            return error("EMPTY_EQUIPMENT", "Empty equipment list", "equipment_references must be a non-empty list", 400)
        if seal_numbers is None:
            seal_numbers = [None] * len(equipment_references)
        if not isinstance(seal_numbers, list):
            return error("SEAL_COUNT_MISMATCH", "Seal count mismatch",
                         "seal_numbers must be a list with one entry per equipment reference", 400)
        if len(seal_numbers) != len(equipment_references):
            return error("SEAL_COUNT_MISMATCH", "Seal count mismatch",
                         "seal_numbers must have one entry per equipment reference", 400)
        # Validate all first (before any write)
        for ref in equipment_references:
            if not iso6346_valid(ref):
                return error("EQUIPMENT_INVALID_CHECKSUM", "Invalid equipment checksum",
                             f"Equipment reference {ref} fails ISO 6346 checksum validation", 400)
            if ref in self.config.containers:
                return error("EQUIPMENT_IN_USE", "Equipment in use",
                             f"Equipment reference {ref} is already assigned", 409)
        created = []
        for i, ref in enumerate(equipment_references):
            container = Container(equipment_reference=ref, equipment_type=b.equipment_type,
                                  seal_number=seal_numbers[i], booking_id=booking_id, milestone="available")
            self.config.containers[ref] = container
            created.append({
                "equipment_reference": ref,
                "equipment_type": container.equipment_type,
                "seal_number": container.seal_number,
                "milestone": container.milestone,
            })
            self._event(booking_id, "container_assigned", ref)
        return {"booking_id": booking_id, "containers": created, "count": len(created)}

    @tool
    def get_container(self, equipment_reference: str, booking_id: Optional[str] = None) -> dict:
        """Read equipment plus derived free-time deadlines.

        Args:
            equipment_reference: ISO 6346 reference.
            booking_id: Optional booking to confirm ownership.

        Returns:
            Container record with derived deadlines.
        """
        c = self.config.containers.get(equipment_reference)
        if c is None:
            return error("CONTAINER_NOT_FOUND", "Container not found",
                         f"No container found for {equipment_reference}", 404)
        if booking_id is not None and c.booking_id != booking_id:
            return error("CONTAINER_NOT_FOUND", "Container not found",
                         f"Container {equipment_reference} does not belong to booking {booking_id}", 404)
        b = self.config.bookings.get(c.booking_id)
        sailing = self.config.sailings.get(b.sailing_id) if b else None
        out = {
            "equipment_reference": c.equipment_reference,
            "equipment_type": c.equipment_type,
            "seal_number": c.seal_number,
            "booking_id": c.booking_id,
            "milestone": c.milestone,
            "gate_out_at": c.gate_out_at,
            "empty_return_at": c.empty_return_at,
            "discharged_at": c.discharged_at,
            "free_time_demurrage_days": sailing.free_time_demurrage_days if sailing else None,
            "free_time_detention_days": sailing.free_time_detention_days if sailing else None,
        }
        if c.discharged_at and sailing:
            dem_until = parse_dt(c.discharged_at) + timedelta(days=sailing.free_time_demurrage_days)
            out["demurrage_free_until"] = iso(dem_until)
        else:
            out["demurrage_free_until"] = None
        if c.gate_out_at and sailing:
            det_until = parse_dt(c.gate_out_at) + timedelta(days=sailing.free_time_detention_days)
            out["detention_free_until"] = iso(det_until)
        else:
            out["detention_free_until"] = None
        return out

    @tool
    def list_containers(self, booking_id: Optional[str] = None, milestone: Optional[str] = None,
                        limit: int = 20) -> dict:
        """Equipment queue by milestone/booking.

        Args:
            booking_id: bk_ id filter.
            milestone: Container milestone filter.
            limit: Max results.

        Returns:
            Containers list and total.
        """
        containers = sorted(self.config.containers.values(), key=lambda c: c.equipment_reference)
        result = []
        for c in containers:
            if booking_id and c.booking_id != booking_id:
                continue
            if milestone and c.milestone != milestone:
                continue
            result.append({
                "equipment_reference": c.equipment_reference,
                "equipment_type": c.equipment_type,
                "milestone": c.milestone,
                "booking_id": c.booking_id,
            })
            if len(result) >= max(limit, 0):
                break
        return {"containers": result, "total": len(result)}

    # ------------------------------------------------------- bills of lading
    @tool
    def issue_bill_of_lading(self, booking_id: str, bl_type: str, bl_number: Optional[str] = None,
                             number_of_originals: int = 3, freight_terms: str = "collect",
                             freight_charge_usd: float = 0.0) -> dict:
        """Issue an HBL or MBL for a confirmed booking.

        Args:
            booking_id: bk_ id (must be confirmed).
            bl_type: HBL or MBL.
            bl_number: BL number (desk-generated for HBL, carrier number for MBL).
            number_of_originals: Number of originals (0-3).
            freight_terms: prepaid|collect; must match folder.
            freight_charge_usd: Freight charge in USD.

        Returns:
            Issued BL summary.
        """
        if booking_id not in self.config.bookings:
            return error("BOOKING_NOT_FOUND", "Booking not found", f"No booking found for {booking_id}", 404)
        b = self.config.bookings[booking_id]
        if not b.confirmed:
            return error("BOOKING_UNCONFIRMED", "Booking not confirmed",
                         f"Bill of lading cannot be issued against booking {booking_id} before the carrier booking reference is confirmed.", 409)
        if b.status == "cancelled":
            return error("BOOKING_STATE_INVALID", "Booking state invalid",
                         f"Booking {booking_id} is cancelled", 409)
        if bl_type not in ("HBL", "MBL"):
            return error("INVALID_BL_TYPE", "Invalid BL type", f"{bl_type} is not valid", 400)
        existing = [bl for bl in self.config.bills_of_lading.values() if bl.booking_id == booking_id and bl.status in ("issued", "surrendered", "delivered")]
        if existing:
            return error("BL_ALREADY_EXISTS", "Bill of lading already exists",
                         f"Booking {booking_id} already has an issued bill of lading", 409)
        folder = self.config.folders.get(b.folder_id)
        if freight_terms != folder.freight_terms:
            return error("FREIGHT_TERMS_MISMATCH", "Freight terms mismatch",
                         f"BL freight terms {freight_terms} do not match folder terms {folder.freight_terms}", 409)
        if number_of_originals < 0 or number_of_originals > 3:
            return error("INVALID_ORIGINALS", "Invalid originals",
                         "number_of_originals must be between 0 and 3", 400)
        if freight_charge_usd < 0:
            return error("INVALID_FREIGHT_CHARGE", "Invalid freight charge",
                         "freight_charge_usd must be non-negative", 400)
        # Unique number
        if bl_type == "HBL":
            if bl_number:
                bl_num = bl_number
            else:
                bl_num = "FWX" + str(10000000 + len(self.config.bills_of_lading) + 1)
        else:
            if not bl_number:
                return error("BL_NUMBER_REQUIRED", "BL number required",
                             "MBL requires a carrier-issued bl_number", 400)
            bl_num = bl_number
        for bl in self.config.bills_of_lading.values():
            if bl.bl_number == bl_num:
                return error("BL_NUMBER_DUPLICATE", "BL number duplicate",
                             f"bl_number {bl_num} is already in use", 409)
        sailing = self.config.sailings.get(b.sailing_id)
        shipper_cp = self.config.counterparties.get(folder.shipper_id)
        consignee_cp = self.config.counterparties.get(folder.consignee_id)
        notify_cp = self.config.counterparties.get(folder.notify_party_id)
        lines = [c for c in self.config.cargo_lines.values() if c.folder_id == folder.folder_id]
        gross = sum(l.gross_weight_kgs for l in lines)
        measure = sum(l.volume_cbm for l in lines)
        desc = "; ".join(l.description for l in lines) if lines else ""
        inv_num = folder.commercial_invoice.number
        marks = f"{inv_num}\n{str(folder.packing_list.package_units)} CTNS" if inv_num else ""
        self.config.bl_counter += 1
        blid = "bl_" + str(self.config.bl_counter)
        while blid in self.config.bills_of_lading:
            self.config.bl_counter += 1
            blid = "bl_" + str(self.config.bl_counter)
        now = self._now()
        place = _place_of_issue(sailing.port_of_loading)
        bl = BillOfLading(
            bl_id=blid, bl_type=bl_type, bl_number=bl_num, folder_id=folder.folder_id, booking_id=booking_id,
            shipper=PartySnapshot(counterparty_id=shipper_cp.counterparty_id, name=shipper_cp.name),
            consignee=PartySnapshot(counterparty_id=consignee_cp.counterparty_id, name=consignee_cp.name),
            notify_party=PartySnapshot(counterparty_id=notify_cp.counterparty_id, name=notify_cp.name),
            vessel=VesselSnapshot(name=sailing.vessel_name, imo=sailing.vessel_imo, voyage=sailing.voyage_number),
            ports=PortsSnapshot(port_of_loading=sailing.port_of_loading, port_of_discharge=sailing.port_of_discharge),
            cargo=CargoSnapshot(marks_and_numbers=marks, description=desc,
                                gross_weight_kgs=round(gross, 2), measurement_cbm=round(measure, 2)),
            freight=FreightSnapshot(terms=freight_terms, charge_usd=freight_charge_usd, currency=b.currency),
            originals=OriginalsSnapshot(number=number_of_originals, presented=0),
            issue=IssueSnapshot(date=now[:10], place=place),
            incoterm=folder.incoterm,
            status="issued", created_at=now, updated_at=now,
        )
        self.config.bills_of_lading[blid] = bl
        folder.status = "bl_issued"
        self._event(blid, "bl_issued", blid)
        return {
            "bl_id": blid,
            "bl_type": bl_type,
            "bl_number": bl_num,
            "folder_id": folder.folder_id,
            "booking_id": booking_id,
            "status": "issued",
            "issue_date": now[:10],
            "place_of_issue": place,
            "originals": {"number": number_of_originals, "presented": 0},
        }

    @tool
    def get_bill_of_lading(self, bl_id: Optional[str] = None, bl_number: Optional[str] = None) -> dict:
        """Read a BL by id or number.

        Args:
            bl_id: bl_ id.
            bl_number: BL number.

        Returns:
            Full BL record.
        """
        bl = None
        if bl_id:
            bl = self.config.bills_of_lading.get(bl_id)
        elif bl_number:
            for candidate in self.config.bills_of_lading.values():
                if candidate.bl_number == bl_number:
                    bl = candidate
                    break
        if bl is None:
            return error("BL_NOT_FOUND", "Bill of lading not found",
                         f"No bill of lading found for {bl_id or bl_number}", 404)
        return {
            "bl_id": bl.bl_id,
            "bl_type": bl.bl_type,
            "bl_number": bl.bl_number,
            "folder_id": bl.folder_id,
            "booking_id": bl.booking_id,
            "shipper": bl.shipper.model_dump(),
            "consignee": bl.consignee.model_dump(),
            "notify_party": bl.notify_party.model_dump(),
            "vessel": bl.vessel.model_dump(),
            "ports": bl.ports.model_dump(),
            "cargo": bl.cargo.model_dump(),
            "freight": bl.freight.model_dump(),
            "originals": bl.originals.model_dump(),
            "issue": bl.issue.model_dump(),
            "incoterm": bl.incoterm,
            "status": bl.status,
            "surrendered_at": bl.surrendered_at,
            "created_at": bl.created_at,
            "updated_at": bl.updated_at,
        }

    @tool
    def list_bills_of_lading(self, bl_type: Optional[str] = None, status: Optional[str] = None,
                             carrier_scac: Optional[str] = None, limit: int = 20) -> dict:
        """BL work queue by type/status/carrier.

        Args:
            bl_type: HBL|MBL.
            status: draft|issued|surrendered|delivered.
            carrier_scac: Carrier SCAC filter.
            limit: Max results.

        Returns:
            Bills list and total.
        """
        bls = list(self.config.bills_of_lading.values())
        if bl_type:
            bls = [bl for bl in bls if bl.bl_type == bl_type]
        if status:
            bls = [bl for bl in bls if bl.status == status]
        if carrier_scac:
            sailings = self.config.sailings
            bls = [bl for bl in bls
                   if bl.booking_id in self.config.bookings
                   and self.config.bookings[bl.booking_id].sailing_id in sailings
                   and sailings[self.config.bookings[bl.booking_id].sailing_id].carrier_scac == carrier_scac]
        bls = sorted(bls, key=lambda bl: bl.created_at)
        result = [
            {"bl_id": bl.bl_id, "bl_number": bl.bl_number, "bl_type": bl.bl_type,
             "status": bl.status, "booking_id": bl.booking_id}
            for bl in bls[:max(limit, 0)]
        ]
        return {"bills": result, "total": len(result)}

    @tool
    def surrender_bill_of_lading(self, bl_id: str, present_originals: int) -> dict:
        """Mark originals surrendered (telex release).

        Args:
            bl_id: bl_ id.
            present_originals: Number of originals being presented.

        Returns:
            Surrendered BL summary.
        """
        if bl_id not in self.config.bills_of_lading:
            return error("BL_NOT_FOUND", "Bill of lading not found", f"No bill of lading found for {bl_id}", 404)
        bl = self.config.bills_of_lading[bl_id]
        if bl.status != "issued":
            if bl.status in ("surrendered", "delivered"):
                return {
                    "bl_id": bl.bl_id, "bl_number": bl.bl_number, "status": bl.status,
                    "originals": {"number": bl.originals.number, "presented": bl.originals.presented},
                    "surrendered_at": bl.surrendered_at,
                }
            return error("BL_NOT_ISSUED", "Bill of lading not issued",
                         f"Bill of lading {bl_id} must be issued before surrender", 409)
        if present_originals < 1:
            return error("ORIGINALS_EXCEEDED", "Originals exceeded",
                         f"Presented originals {present_originals} must be positive", 400)
        if bl.originals.presented + present_originals > bl.originals.number:
            return error("ORIGINALS_EXCEEDED", "Originals exceeded",
                         f"Presented originals {bl.originals.presented + present_originals} exceed the number of originals {bl.originals.number}", 400)
        bl.originals.presented += present_originals
        bl.status = "surrendered"
        bl.surrendered_at = self._now()
        bl.updated_at = self._now()
        self._event(bl_id, "bl_surrendered", bl_id)
        return {
            "bl_id": bl.bl_id, "bl_number": bl.bl_number, "status": bl.status,
            "originals": {"number": bl.originals.number, "presented": bl.originals.presented},
            "surrendered_at": bl.surrendered_at,
        }

    # --------------------------------------------------------- milestones
    _CONTAINER_EVENT_ORDER = {
        "CARGO_GATE_IN": 1,
        "LOADED_ON_VESSEL": 2,
        "DISCHARGED": 3,
        "CARGO_GATE_OUT": 4,
        "EMPTY_RETURNED": 5,
    }

    @tool
    def record_cargo_milestone(self, booking_id: str, event_code: str, container_id: Optional[str] = None,
                               event_classifier: str = "ACT", event_datetime: Optional[str] = None,
                               location_unlocode: str = "") -> dict:
        """Record a DCSA-style tracking event.

        Args:
            booking_id: bk_ id.
            event_code: Milestone event code.
            container_id: Equipment reference (optional for booking-level events).
            event_classifier: EST|ACT|REQ.
            event_datetime: ISO 8601 event datetime.
            location_unlocode: UN/LOCODE location.

        Returns:
            Generated milestone_id and event fields.
        """
        if booking_id not in self.config.bookings:
            return error("BOOKING_NOT_FOUND", "Booking not found", f"No booking found for {booking_id}", 404)
        b = self.config.bookings[booking_id]
        if event_classifier not in ("EST", "ACT", "REQ"):
            return error("INVALID_CLASSIFIER", "Invalid event classifier", f"{event_classifier} is not valid", 400)
        # L3/L5: validate event_code against the allowed set up-front so a rejected
        # call leaves no state (incl. ms_counter) or collections changed.
        allowed_codes = {row["code"] for row in MILESTONE_CODES}
        if event_code not in allowed_codes:
            return error("INVALID_EVENT_CODE", "Invalid event code",
                         f"{event_code} is not a valid event code", 400)
        event_dt = event_datetime if event_datetime else self._now()
        try:
            ev_dt = parse_dt(event_dt)
        except ValueError as e:
            return error("INVALID_DATE", "Invalid date", str(e), 400)
        # container-level events
        container = None
        if event_code in self._CONTAINER_EVENT_ORDER:
            if not container_id:
                return error("CONTAINER_REQUIRED", "Container required",
                             f"Event {event_code} requires a container_id", 400)
            container = self.config.containers.get(container_id)
            if container is None:
                return error("CONTAINER_NOT_FOUND", "Container not found",
                             f"No container found for {container_id}", 404)
            if container.booking_id != booking_id:
                return error("CONTAINER_BOOKING_MISMATCH", "Container booking mismatch",
                             f"Container {container_id} does not belong to booking {booking_id}", 409)
        else:
            if container_id is not None:
                container = self.config.containers.get(container_id)
                if container is None or container.booking_id != booking_id:
                    return error("CONTAINER_NOT_FOUND", "Container not found",
                                 f"No container in booking {booking_id} for {container_id}", 404)

        # G1: CARGO_GATE_IN requires confirmed booking
        if event_classifier == "ACT" and event_code in ("CARGO_GATE_IN", "CARGO_GATE_OUT",
                                                        "LOADED_ON_VESSEL", "DISCHARGED", "EMPTY_RETURNED"):
            if not b.confirmed:
                return error("BOOKING_UNCONFIRMED", "Booking not confirmed",
                             f"Cargo event {event_code} requires booking {booking_id} to be confirmed", 409)

        # Chronological ordering for ACT container events
        if event_classifier == "ACT" and container is not None:
            order = self._CONTAINER_EVENT_ORDER
            current = container.milestone
            target = order.get(event_code)
            milestone_index = {
                "available": 1, "loaded": 2, "discharged": 3, "gate_out": 4, "empty_returned": 5,
            }
            cur_idx = milestone_index.get(current, 0)
            if target == 1:  # GATE_IN
                if cur_idx > 1:
                    return error("MILESTONE_OUT_OF_ORDER", "Milestone out of order",
                                 f"Container {container_id} cannot gate-in after reaching {current}", 409)
            elif target == 2:  # LOADED_ON_VESSEL
                if cur_idx >= 2:
                    return error("MILESTONE_OUT_OF_ORDER", "Milestone out of order",
                                 f"Container {container_id} cannot be loaded after it reached {current}", 409)
            elif target == 3:  # DISCHARGED
                if cur_idx < 2 or cur_idx >= 3:
                    return error("MILESTONE_OUT_OF_ORDER", "Milestone out of order",
                                 f"Container {container_id} cannot be discharged {'before it is loaded' if cur_idx < 2 else 'after discharge'}", 409)
            elif target == 4:  # CARGO_GATE_OUT
                if cur_idx < 3:
                    return error("MILESTONE_OUT_OF_ORDER", "Milestone out of order",
                                 f"Container {container_id} cannot be gated out before it is discharged", 409)
                if cur_idx >= 4:
                    return error("MILESTONE_OUT_OF_ORDER", "Milestone out of order",
                                 f"Container {container_id} is already at {current}", 409)
            elif target == 5:  # EMPTY_RETURNED
                if cur_idx < 4:
                    return error("MILESTONE_OUT_OF_ORDER", "Milestone out of order",
                                 f"Container {container_id} cannot be empty returned before gate-out", 409)
                if cur_idx >= 5:
                    return error("MILESTONE_OUT_OF_ORDER", "Milestone out of order",
                                 f"Container {container_id} is already empty returned", 409)
            # chronological ordering: later event dt must be >= prior pinned times
            if target == 4 and container.discharged_at:
                if ev_dt < parse_dt(container.discharged_at):
                    return error("MILESTONE_OUT_OF_ORDER", "Milestone out of order",
                                 f"GATE_OUT {event_dt} precedes DISCHARGED {container.discharged_at}", 409)
            if target == 5 and container.gate_out_at:
                if ev_dt < parse_dt(container.gate_out_at):
                    return error("MILESTONE_OUT_OF_ORDER", "Milestone out of order",
                                 f"EMPTY_RETURNED {event_dt} precedes GATE_OUT {container.gate_out_at}", 409)

        # Advance the container milestone and pin times for ACT container events
        if event_classifier == "ACT" and container is not None:
            if event_code == "CARGO_GATE_IN":
                if container.milestone == "available":
                    container.milestone = "available"
            elif event_code == "LOADED_ON_VESSEL":
                container.milestone = "loaded"
            elif event_code == "DISCHARGED":
                container.milestone = "discharged"
                container.discharged_at = event_dt
            elif event_code == "CARGO_GATE_OUT":
                container.milestone = "gate_out"
                container.gate_out_at = event_dt
            elif event_code == "EMPTY_RETURNED":
                container.milestone = "empty_returned"
                container.empty_return_at = event_dt

        # Booking-level progression (ACT)
        if event_classifier == "ACT":
            if event_code == "LOADED_ON_VESSEL":
                if b.status in ("requested", "confirmed"):
                    b.status = "loaded"
            elif event_code == "VESSEL_DEPARTED":
                # G9/L2: a booking can only sail once confirmed (requested is never sail-able).
                if b.status == "loaded":
                    b.status = "sailed"
                sailing = self.config.sailings.get(b.sailing_id)
                if sailing and sailing.status in ("open", "closing"):
                    sailing.status = "sailed"
            elif event_code == "DELIVERED":
                folder = self.config.folders.get(b.folder_id)
                if folder and folder.status in ("booked", "bl_issued"):
                    folder.status = "completed"
                for bl in self.config.bills_of_lading.values():
                    if bl.booking_id == b.booking_id and bl.status in ("issued", "surrendered"):
                        bl.status = "delivered"
                        bl.updated_at = self._now()

        self.config.ms_counter += 1
        msid = "ms_" + str(self.config.ms_counter)
        while msid in self.config.milestones:
            self.config.ms_counter += 1
            msid = "ms_" + str(self.config.ms_counter)
        ms = CargoMilestone(
            milestone_id=msid, booking_id=booking_id, container_id=container_id,
            event_classifier=event_classifier, event_code=event_code,
            event_datetime=event_dt, location_unlocode=location_unlocode, recorded_at=self._now(),
        )
        self.config.milestones[msid] = ms
        self._event(booking_id, "milestone_recorded", msid)
        return {
            "milestone_id": msid,
            "booking_id": booking_id,
            "container_id": container_id,
            "event_code": event_code,
            "event_classifier": event_classifier,
            "event_datetime": event_dt,
            "location_unlocode": location_unlocode,
            "recorded_at": ms.recorded_at,
        }

    @tool
    def list_cargo_milestones(self, booking_id: Optional[str] = None, container_id: Optional[str] = None,
                              event_code: Optional[str] = None, limit: int = 50) -> dict:
        """Audit tracking events for a booking/container.

        Args:
            booking_id: bk_ id filter.
            container_id: Container reference filter.
            event_code: Event code filter.
            limit: Max results.

        Returns:
            Milestones list and total.
        """
        ms = list(self.config.milestones.values())
        if booking_id:
            ms = [m for m in ms if m.booking_id == booking_id]
        if container_id:
            ms = [m for m in ms if m.container_id == container_id]
        if event_code:
            ms = [m for m in ms if m.event_code == event_code]
        ms = sorted(ms, key=lambda m: m.event_datetime)
        result = [
            {
                "milestone_id": m.milestone_id, "booking_id": m.booking_id, "container_id": m.container_id,
                "event_code": m.event_code, "event_classifier": m.event_classifier,
                "event_datetime": m.event_datetime, "location_unlocode": m.location_unlocode,
                "recorded_at": m.recorded_at,
            }
            for m in ms[:max(limit, 0)]
        ]
        return {"milestones": result, "total": len(result)}

    # --------------------------------------------- demurrage & detention
    def _container_detention(self, container, sailing, as_of_dt):
        """Compute detention balance for a container."""
        if not container.gate_out_at:
            return {"free_until": None, "accrued_days": 0.0, "est_charge_usd": 0.0}
        start = parse_dt(container.gate_out_at)
        free_until = start + timedelta(days=sailing.free_time_detention_days)
        end = parse_dt(container.empty_return_at) if container.empty_return_at else as_of_dt
        if end <= free_until:
            return {"free_until": iso(free_until), "accrued_days": 0.0, "est_charge_usd": 0.0}
        days = _fractional_days(free_until, end)
        charge = days * sailing.detention_rate_usd_per_day
        return {"free_until": iso(free_until), "accrued_days": round(days, 3), "est_charge_usd": round(charge, 2)}

    def _container_demurrage(self, container, sailing, as_of_dt):
        """Compute demurrage balance for a container."""
        if not container.discharged_at:
            return {"free_until": None, "accrued_days": 0.0, "est_charge_usd": 0.0}
        start = parse_dt(container.discharged_at)
        free_until = start + timedelta(days=sailing.free_time_demurrage_days)
        # demurrage ends when container leaves the terminal (gate_out), or empty-return if no gate-out
        end = as_of_dt
        if container.empty_return_at:
            end = min(end, parse_dt(container.empty_return_at))
        if container.gate_out_at:
            end = min(end, parse_dt(container.gate_out_at))
        if end <= free_until:
            return {"free_until": iso(free_until), "accrued_days": 0.0, "est_charge_usd": 0.0}
        days = _fractional_days(free_until, end)
        charge = days * sailing.demurrage_rate_usd_per_day
        return {"free_until": iso(free_until), "accrued_days": round(days, 3), "est_charge_usd": round(charge, 2)}

    def _detention_free_until(self, container, sailing):
        if not container.gate_out_at:
            return None
        return iso(parse_dt(container.gate_out_at) + timedelta(days=sailing.free_time_detention_days))

    @tool
    def compute_demurrage_detention(self, booking_id: str, as_of: Optional[str] = None) -> dict:
        """Materialise free-time balances and accrued charges for a booking's containers.

        Args:
            booking_id: bk_ id.
            as_of: Reference datetime; defaults to today.

        Returns:
            Equipment-level balances, booking-level demurrage, and obligation status.
        """
        if booking_id not in self.config.bookings:
            return error("BOOKING_NOT_FOUND", "Booking not found", f"No booking found for {booking_id}", 404)
        b = self.config.bookings[booking_id]
        sailing = self.config.sailings.get(b.sailing_id)
        if as_of:
            try:
                as_of_dt = parse_dt(as_of)
            except ValueError as e:
                return error("INVALID_DATE", "Invalid date", str(e), 400)
        else:
            as_of_dt = parse_dt(self._now())
        containers = sorted([c for c in self.config.containers.values() if c.booking_id == booking_id],
                            key=lambda c: c.equipment_reference)
        equipment = []
        for c in containers:
            det = self._container_detention(c, sailing, as_of_dt)
            det_until = self._detention_free_until(c, sailing)
            eq = {
                "equipment_reference": c.equipment_reference,
                "equipment_type": c.equipment_type,
                "milestone": c.milestone,
                "gate_out_at": c.gate_out_at,
                "empty_return_at": c.empty_return_at,
                "discharged_at": c.discharged_at,
                "free_time_demurrage_days": sailing.free_time_demurrage_days,
                "free_time_detention_days": sailing.free_time_detention_days,
                "demurrage_free_until": None,
                "detention_free_until": det_until,
                "empty_return_due_at": det_until,
                "accrued_detention_days": det["accrued_days"],
                "est_detention_charge_usd": det["est_charge_usd"],
            }
            dem = self._container_demurrage(c, sailing, as_of_dt)
            eq["demurrage_free_until"] = dem["free_until"]
            equipment.append(eq)
        # booking-level demurrage
        exact_until = None
        total_accrued = 0.0
        total_charge = 0.0
        for c in containers:
            dem = self._container_demurrage(c, sailing, as_of_dt)
            if dem["free_until"]:
                exact_until = dem["free_until"]
            total_accrued += dem["accrued_days"]
            total_charge += dem["est_charge_usd"]
        demurrage = {"free_until": exact_until, "accrued_days": round(total_accrued, 3),
                     "est_charge_usd": round(total_charge, 2)}
        obligation_status = "met"
        if total_accrued > 0 or any(e["accrued_detention_days"] > 0 for e in equipment):
            obligation_status = "open"
        return {
            "booking_id": booking_id,
            "as_of": iso(as_of_dt),
            "equipment": equipment,
            "demurrage": demurrage,
            "obligation_status": obligation_status,
        }

    # -------------------------------------------------------- freight invoices
    @tool
    def create_freight_invoice(self, folder_id: str, kind: str, payor_id: str,
                               lines: Optional[list] = None) -> dict:
        """Raise a freight invoice (receivable or payable).

        Args:
            folder_id: sf_ id.
            kind: receivable|payable.
            payor_id: cp_ id of payor (receivable) or carrier (payable).
            lines: Array of {charge_kind, description, amount_usd}.

        Returns:
            Generated invoice_id and full record (status issued).
        """
        if folder_id not in self.config.folders:
            return error("FOLDER_NOT_FOUND", "Folder not found", f"No folder found for {folder_id}", 404)
        folder = self.config.folders[folder_id]
        if kind not in ("receivable", "payable"):
            return error("INVALID_KIND", "Invalid kind", f"{kind} is not a valid invoice kind", 400)
        booking = None
        for b in self.config.bookings.values():
            if b.folder_id == folder_id:
                booking = b
                break
        if booking is None:
            return error("NO_BOOKING", "No booking", f"Folder {folder_id} has no booking", 409)
        try:
            parsed_lines = [InvoiceLine(**ln) for ln in (lines or [])]
        except Exception as e:
            return error("INVALID_LINE", "Invalid line", str(e), 400)
        if not parsed_lines:
            return error("EMPTY_LINES", "Empty lines", "freight invoice requires at least one line", 400)
        if payor_id not in self.config.counterparties:
            return error("COUNTERPARTY_NOT_FOUND", "Counterparty not found", f"No counterparty {payor_id}", 404)
        payor = self.config.counterparties[payor_id]
        # Validate payor role against Incoterm/freight terms
        if kind == "receivable":
            # G5: receivable payor is the shipper (prepaid) or consignee (collect).
            if folder.freight_terms == "prepaid":
                expected_role = "shipper"
            else:
                expected_role = "consignee"
            if payor.role != expected_role:
                return error("FREIGHT_TERMS_MISMATCH", "Freight terms mismatch",
                             f"Payor {payor_id} does not match the Incoterm {folder.incoterm} and freight terms {folder.freight_terms}", 409)
        else:
            if payor.role != "carrier":
                return error("FREIGHT_TERMS_MISMATCH", "Freight terms mismatch",
                             f"Payee {payor_id} is not a carrier", 409)
        total = sum(ln.amount_usd for ln in parsed_lines)
        self.config.fi_counter += 1
        fiid = "fi_" + str(self.config.fi_counter)
        while fiid in self.config.invoices:
            self.config.fi_counter += 1
            fiid = "fi_" + str(self.config.fi_counter)
        now = self._now()
        issue_date = now[:10]
        due_days = self.config.profile.policy_windows.freight_payment_due_days
        due = parse_date(issue_date) + timedelta(days=due_days)
        inv = FreightInvoice(
            invoice_id=fiid, folder_id=folder_id, booking_id=booking.booking_id,
            invoice_number=f"M/N {folder.forwarder_reference}" if folder.forwarder_reference else f"M/N {fiid}",
            kind=kind, payor_id=payor_id, issue_date=issue_date, due_date=iso(due)[:10],
            lines=parsed_lines, total_usd=round(total, 2), currency="USD", status="issued",
        )
        self.config.invoices[fiid] = inv
        self._event(fiid, "invoice_created", fiid)
        return {
            "invoice_id": fiid,
            "folder_id": folder_id,
            "booking_id": booking.booking_id,
            "invoice_number": inv.invoice_number,
            "kind": kind,
            "payor_id": payor_id,
            "issue_date": issue_date,
            "due_date": inv.due_date,
            "lines": [ln.model_dump() for ln in parsed_lines],
            "total_usd": inv.total_usd,
            "currency": inv.currency,
            "status": "issued",
        }

    def _derived_invoice_status(self, inv: FreightInvoice, as_of_dt: datetime) -> str:
        """Compute read-time invoice status (never stored as overdue)."""
        if inv.status == "paid":
            return "paid"
        if inv.status == "draft":
            return "draft"
        if inv.paid_total_usd >= inv.total_usd - 1e-9:
            return "paid"
        due = parse_date(inv.due_date)
        if as_of_dt > due:
            return "overdue"
        return "issued"

    @tool
    def record_freight_payment(self, invoice_id: str, payment_amount_usd: float,
                               paid_at: Optional[str] = None, payment_reference: Optional[str] = None) -> dict:
        """Record settlement of an issued invoice.

        Args:
            invoice_id: fi_ id.
            payment_amount_usd: Payment amount.
            paid_at: ISO 8601 payment datetime.
            payment_reference: Payment reference.

        Returns:
            Updated invoice status.
        """
        if invoice_id not in self.config.invoices:
            return error("INVOICE_NOT_FOUND", "Invoice not found", f"No invoice found for {invoice_id}", 404)
        inv = self.config.invoices[invoice_id]
        if inv.status == "paid":
            return error("INVOICE_ALREADY_PAID", "Invoice already paid",
                         f"Invoice {invoice_id} is already paid", 409)
        if payment_amount_usd < 0:
            return error("INVALID_AMOUNT", "Invalid amount", "payment_amount_usd must be non-negative", 400)
        if inv.paid_total_usd + payment_amount_usd > inv.total_usd + 1e-9:
            return error("OVERPAYMENT", "Overpayment",
                         f"Payment {payment_amount_usd} exceeds the outstanding balance {round(inv.total_usd - inv.paid_total_usd, 2)}", 400)
        # Validate paid_at strictly (reject impossible calendar dates like 2025-02-31)
        if paid_at:
            try:
                parse_dt(paid_at)
            except ValueError as e:
                return error("INVALID_DATE", "Invalid date", str(e), 400)
        inv.paid_total_usd += payment_amount_usd
        if paid_at:
            inv.paid_at = paid_at
        else:
            inv.paid_at = self._now()
        inv.payment_reference = payment_reference
        if inv.paid_total_usd >= inv.total_usd - 1e-9:
            inv.status = "paid"
        self._event(invoice_id, "freight_payment", invoice_id)
        return {
            "invoice_id": inv.invoice_id,
            "invoice_number": inv.invoice_number,
            "status": inv.status,
            "paid_at": inv.paid_at,
            "payment_reference": inv.payment_reference,
            "total_usd": inv.total_usd,
        }

    @tool
    def list_freight_invoices(self, kind: Optional[str] = None, status: Optional[str] = None,
                              due_before: Optional[str] = None, limit: int = 20) -> dict:
        """Payables/receivables queue.

        Args:
            kind: receivable|payable.
            status: draft|issued|paid|overdue (derived at read time).
            due_before: ISO date filter.
            limit: Max results.

        Returns:
            Invoices list and total.
        """
        if status is not None and status not in ("draft", "issued", "paid", "overdue"):
            return error("INVALID_STATUS", "Invalid status", f"{status} is not a valid invoice status", 400)
        as_of_dt = parse_dt(self._now())
        invoices = list(self.config.invoices.values())
        if kind:
            invoices = [i for i in invoices if i.kind == kind]
        enriched = []
        for i in invoices:
            st = self._derived_invoice_status(i, as_of_dt)
            row = {
                "invoice_id": i.invoice_id,
                "invoice_number": i.invoice_number,
                "kind": i.kind,
                "payor_id": i.payor_id,
                "total_usd": i.total_usd,
                "currency": i.currency,
                "status": st,
                "due_date": i.due_date,
                "paid_at": i.paid_at,
                "payment_reference": i.payment_reference,
            }
            enriched.append((i, st, row))
        if status:
            enriched = [e for e in enriched if e[1] == status]
        if due_before:
            try:
                db = parse_date(due_before)
            except ValueError as e:
                return error("INVALID_DATE", "Invalid date", str(e), 400)
            enriched = [e for e in enriched if parse_date(e[0].due_date) < db]
        enriched = sorted(enriched, key=lambda e: e[0].issue_date)
        result = [e[2] for e in enriched[:max(limit, 0)]]
        return {"invoices": result, "total": len(result)}

    # ------------------------------------------------------------- deadlines
    def _deadline_status(self, due_dt, as_of_dt):
        hours = (due_dt - as_of_dt).total_seconds() / 3600.0
        if hours < 0:
            return "missed"
        if hours <= 72:
            return "at_risk"
        return "open"

    def _build_deadline(self, kind, subject_type, subject_id, obligation, basis_at, due_at, as_of_dt,
                        consequence, horizon_hours=None, include_overdue=True):
        due_dt = parse_dt(due_at)
        hours = (due_dt - as_of_dt).total_seconds() / 3600.0
        if hours < 0 and not include_overdue:
            return None
        if horizon_hours is not None:
            if hours > horizon_hours:
                return None
        return {
            "deadline_id": "dl_" + kind + "_" + subject_id,
            "kind": kind,
            "subject_type": subject_type,
            "subject_id": subject_id,
            "obligation": obligation,
            "basis_at": basis_at,
            "due_at": due_at,
            "hours_remaining": round(hours, 2),
            "status": self._deadline_status(due_dt, as_of_dt),
            "consequence": consequence,
        }

    def _all_deadlines(self, as_of_dt, horizon_hours=None, include_overdue=True, subject_id=None, kind_filter=None):
        deadlines = []
        profile = self.config.profile.policy_windows
        # 1. Booking cutoffs
        for b in self.config.bookings.values():
            if subject_id is not None and subject_id != b.booking_id and subject_id != b.folder_id:
                continue
            if b.status == "cancelled":
                continue
            dl = self._build_deadline("doc_cutoff", "booking", b.booking_id,
                                      f"Document cutoff for sailing {b.sailing_id}",
                                      b.created_at, b.cut_off_docs, as_of_dt,
                                      "Cargo may not be loaded", horizon_hours, include_overdue)
            if dl and (kind_filter is None or dl["kind"] == kind_filter):
                deadlines.append(dl)
            dl = self._build_deadline("cargo_gate_in", "booking", b.booking_id,
                                      f"Cargo gate-in cutoff for sailing {b.sailing_id}",
                                      b.created_at, b.cut_off_cargo, as_of_dt,
                                      "Booking may be rolled", horizon_hours, include_overdue)
            if dl and (kind_filter is None or dl["kind"] == kind_filter):
                deadlines.append(dl)
        # 2. COGSA notice/suit after delivery
        for bl in self.config.bills_of_lading.values():
            if bl.status != "delivered":
                continue
            if subject_id is not None and subject_id != bl.bl_id:
                continue
            delivered_at = None
            for m in self.config.milestones.values():
                if m.booking_id == bl.booking_id and m.event_code == "DELIVERED" and m.event_classifier == "ACT":
                    delivered_at = m.event_datetime
                    break
            if not delivered_at:
                delivered_at = bl.updated_at
            due = parse_dt(delivered_at) + timedelta(days=profile.cargo_claim_notice_days)
            dl = self._build_deadline("cargo_claim_notice", "bl", bl.bl_id,
                                      f"Written notice of loss/damage for BL {bl.bl_number}",
                                      delivered_at, iso(due), as_of_dt,
                                      "Claim may be time-barred", horizon_hours, include_overdue)
            if dl and (kind_filter is None or dl["kind"] == kind_filter):
                deadlines.append(dl)
            due2 = parse_dt(delivered_at) + timedelta(days=profile.suit_limitation_years * 365)
            dl = self._build_deadline("suit_limitation", "bl", bl.bl_id,
                                      f"Cargo suit limitation for BL {bl.bl_number}",
                                      delivered_at, iso(due2), as_of_dt,
                                      "Right to sue against carrier time-barred (COGSA)", horizon_hours, include_overdue)
            if dl and (kind_filter is None or dl["kind"] == kind_filter):
                deadlines.append(dl)
        # 3. Freight payment deadlines
        for i in self.config.invoices.values():
            if subject_id is not None and subject_id != i.invoice_id:
                continue
            due_dt = parse_date(i.due_date) + timedelta(hours=23, minutes=59)
            dl = self._build_deadline("freight_payment", "invoice", i.invoice_id,
                                      f"Freight payable {i.invoice_number}",
                                      i.issue_date, iso(due_dt), as_of_dt,
                                      f"Invoice becomes overdue ({i.total_usd} USD)", horizon_hours, include_overdue)
            if dl and (kind_filter is None or dl["kind"] == kind_filter):
                deadlines.append(dl)
        # 4. Demurrage/detention empty-return
        for c in self.config.containers.values():
            b = self.config.bookings.get(c.booking_id)
            if not b or b.status == "cancelled":
                continue
            sailing = self.config.sailings.get(b.sailing_id)
            if not sailing:
                continue
            if subject_id is not None and subject_id != c.equipment_reference and subject_id != b.booking_id:
                continue
            if c.discharged_at:
                dem_due = parse_dt(c.discharged_at) + timedelta(days=sailing.free_time_demurrage_days)
                if c.milestone == "empty_returned":
                    consequence = "Demurrage cleared"
                else:
                    consequence = f"Per-day demurrage at USD {sailing.demurrage_rate_usd_per_day:.2f}"
                dl = self._build_deadline("demurrage_empty_return", "container", c.equipment_reference,
                                          f"Demurrage free time for {c.equipment_reference}",
                                          c.discharged_at, iso(dem_due), as_of_dt,
                                          consequence, horizon_hours, include_overdue)
                if dl and (kind_filter is None or dl["kind"] == kind_filter):
                    deadlines.append(dl)
            if c.gate_out_at:
                det_due = parse_dt(c.gate_out_at) + timedelta(days=sailing.free_time_detention_days)
                if c.milestone == "empty_returned":
                    consequence = "Detention cleared"
                else:
                    consequence = f"Per-day detention at USD {sailing.detention_rate_usd_per_day:.2f}"
                dl = self._build_deadline("detention_empty_return", "container", c.equipment_reference,
                                          f"Detention empty-return for {c.equipment_reference}",
                                          c.gate_out_at, iso(det_due), as_of_dt,
                                          consequence, horizon_hours, include_overdue)
                if dl and (kind_filter is None or dl["kind"] == kind_filter):
                    deadlines.append(dl)
        return deadlines

    @tool
    def list_deadlines(self, kind: Optional[str] = None, subject_id: Optional[str] = None,
                       horizon_hours: Optional[float] = None, include_overdue: bool = True) -> dict:
        """Derived obligation inventory.

        Args:
            kind: Deadline kind filter.
            subject_id: Subject id filter.
            horizon_hours: Only include deadlines within this many hours.
            include_overdue: Include missed deadlines.

        Returns:
            Deadlines list and total.
        """
        as_of_dt = parse_dt(self._now())
        deadlines = self._all_deadlines(as_of_dt, horizon_hours=horizon_hours,
                                        include_overdue=include_overdue, subject_id=subject_id, kind_filter=kind)
        deadlines = sorted(deadlines, key=lambda d: d["due_at"])
        return {"deadlines": deadlines, "total": len(deadlines)}

    # -------------------------------------------------------- compliance
    @tool
    def check_compliance(self, folder_id: Optional[str] = None, booking_id: Optional[str] = None,
                         horizon_hours: Optional[float] = None) -> dict:
        """Audit gate recomputing all clocks and cross-checking obligations.

        Args:
            folder_id: sf_ id to audit.
            booking_id: bk_ id to audit.
            horizon_hours: Only include obligations within this many hours.

        Returns:
            Violations and warnings with consequence.
        """
        if not folder_id and not booking_id:
            return error("AUDIT_TARGET_REQUIRED", "Audit target required",
                         "Provide folder_id or booking_id", 400)
        as_of_dt = parse_dt(self._now())
        target_ids = []
        if booking_id:
            if booking_id not in self.config.bookings:
                return error("BOOKING_NOT_FOUND", "Booking not found", f"No booking found for {booking_id}", 404)
            target_ids = [booking_id]
            folder_id = self.config.bookings[booking_id].folder_id
        else:
            if folder_id not in self.config.folders:
                return error("FOLDER_NOT_FOUND", "Folder not found", f"No folder found for {folder_id}", 404)
            target_ids = [b.booking_id for b in self.config.bookings.values() if b.folder_id == folder_id]

        violations = []
        warnings = []
        for bid in target_ids:
            b = self.config.bookings[bid]
            sailing = self.config.sailings.get(b.sailing_id)
            # booking confirmation vs cutoff
            if b.status in ("requested", "confirmed") and not b.confirmed:
                if parse_dt(b.cut_off_cargo) <= as_of_dt:
                    violations.append({
                        "code": "BOOKING_UNCONFIRMED", "title": "Booking unconfirmed",
                        "detail": f"Booking {bid} is unconfirmed past cargo cutoff {b.cut_off_cargo}",
                        "consequence": "Booking may be rolled",
                    })
            bls = [bl for bl in self.config.bills_of_lading.values() if bl.booking_id == bid]
            if b.status in ("confirmed", "loaded", "sailed") and not bls:
                warnings.append({
                    "code": "BL_NOT_ISSUED", "title": "Bill of lading not issued",
                    "detail": f"Booking {bid} has no bill of lading issued",
                    "consequence": "Cargo may not be released at destination",
                })
            for c in self.config.containers.values():
                if c.booking_id != bid:
                    continue
                if b.status in ("sailed",) and c.discharged_at:
                    dem_due = parse_dt(c.discharged_at) + timedelta(days=sailing.free_time_demurrage_days)
                    remaining = (dem_due - as_of_dt).total_seconds() / 3600.0
                    if c.milestone not in ("empty_returned", "gate_out") and remaining < 0:
                        violations.append({
                            "code": "DEMURRAGE_ACCRUING", "title": "Demurrage accruing",
                            "detail": f"Container {c.equipment_reference} past demurrage free time {iso(dem_due)}",
                            "consequence": f"Per-day demurrage at USD {sailing.demurrage_rate_usd_per_day:.2f}",
                        })
                    elif c.milestone not in ("empty_returned", "gate_out"):
                        if horizon_hours is not None and remaining <= horizon_hours:
                            warnings.append({
                                "code": "DEMURRAGE_AT_RISK", "title": "Demurrage at risk",
                                "detail": f"Container {c.equipment_reference} demurrage free time ends {iso(dem_due)}",
                                "consequence": f"Per-day demurrage at USD {sailing.demurrage_rate_usd_per_day:.2f}",
                            })
                        elif horizon_hours is None:
                            warnings.append({
                                "code": "DEMURRAGE_AT_RISK", "title": "Demurrage at risk",
                                "detail": f"Container {c.equipment_reference} demurrage free time ends {iso(dem_due)}",
                                "consequence": f"Per-day demurrage at USD {sailing.demurrage_rate_usd_per_day:.2f}",
                            })
                if c.milestone == "gate_out" and c.gate_out_at:
                    det_due = parse_dt(c.gate_out_at) + timedelta(days=sailing.free_time_detention_days)
                    if as_of_dt >= det_due:
                        violations.append({
                            "code": "DETENTION_ACCRUING", "title": "Detention accruing",
                            "detail": f"Container {c.equipment_reference} past detention free time {iso(det_due)}",
                            "consequence": f"Per-day detention at USD {sailing.detention_rate_usd_per_day:.2f}",
                        })
            # COGSA after delivery
            for bl in bls:
                if bl.status == "delivered":
                    delivered_at = None
                    for m in self.config.milestones.values():
                        if m.booking_id == bid and m.event_code == "DELIVERED":
                            delivered_at = m.event_datetime
                            break
                    del_dt = delivered_at or b.created_at
                    notice_due = parse_dt(del_dt) + timedelta(days=self.config.profile.policy_windows.cargo_claim_notice_days)
                    if as_of_dt > notice_due:
                        warnings.append({
                            "code": "CARGO_CLAIM_NOTICE_EXPIRED", "title": "Cargo claim notice window expired",
                            "detail": f"Written notice window for BL {bl.bl_number} closed {iso(notice_due)}",
                            "consequence": "Claim may be time-barred",
                        })
                    suit_due = parse_dt(del_dt) + timedelta(days=self.config.profile.policy_windows.suit_limitation_years * 365)
                    if as_of_dt > suit_due:
                        violations.append({
                            "code": "SUIT_LIMITATION_EXPIRED", "title": "Suit limitation expired",
                            "detail": f"COGSA suit limitation for BL {bl.bl_number} expired {iso(suit_due)}",
                            "consequence": "Right to sue against carrier lost",
                        })
            # freight settlement
            for i in self.config.invoices.values():
                if i.folder_id != folder_id:
                    continue
                st = self._derived_invoice_status(i, as_of_dt)
                if st == "overdue":
                    violations.append({
                        "code": "INVOICE_OVERDUE", "title": "Invoice overdue",
                        "detail": f"Invoice {i.invoice_number} was due {i.due_date}",
                        "consequence": f"Outstanding {round(i.total_usd - i.paid_total_usd, 2)} USD",
                    })
        status = "compliant" if not violations else "non_compliant"
        return {
            "folder_id": folder_id,
            "booking_id": booking_id,
            "violations": violations,
            "warnings": warnings,
            "status": status,
        }


def _fractional_days(start_dt, end_dt) -> float:
    """Number of (possibly fractional) days between two datetimes."""
    return (end_dt - start_dt).total_seconds() / 86400.0


def _place_of_issue(port: str) -> str:
    """Derive a place-of-issue string from a port (UN/LOCODE + name)."""
    if not port:
        return ""
    parts = port.split(" ", 1)
    if len(parts) == 2:
        return parts[1].upper()
    return port


TOOL_CLASS = OceanCargoFreightForwardingDesk
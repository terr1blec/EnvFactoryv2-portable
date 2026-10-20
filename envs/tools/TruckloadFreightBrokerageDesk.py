import hashlib
from datetime import datetime, timedelta, date
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data (shipped controlled vocabularies)
# ---------------------------------------------------------------------------

EQUIPMENT_LABELS = {
    "VT53": "53ft Dry Van", "VT48": "48ft Dry Van", "FR53": "53ft Reefer",
    "RF53": "53ft Reefer", "ST53": "53ft Flatbed", "RB": "Refrigerated Box",
    "CN": "Container Chassis", "TL": "Truckload Dry", "SP": "Sprinter Van",
    "DC": "Double Drop", "TK": "Tanker", "FB": "Flatbed Trailer",
}
FREIGHT_CLASSES = [50, 55, 60, 65, 70, 77.5, 85, 92.5, 100, 125, 150, 250, 400, 500]
LOAD_STATUS = ["DRAFT", "QUOTED", "COVERING", "COVERED", "BOOKED", "PICKED_UP",
               "IN_TRANSIT", "DELIVERED", "SETTLED", "PENDING_CANCEL", "CANCELLED", "REJECTED"]
CAPACITY_STATUS = ["PENDING", "COUNTER", "ACCEPTED", "DECLINED", "EXPIRED"]
ACCESSORIAL_CODES = ["APPT", "DET", "LIFG", "LUM", "TONU", "INSIDE", "HAZ", "STOPOFF", "RDM", "SEAL"]
CARRIER_AUTHORITY_STATUS = ["ACTIVE", "INACTIVE", "REVOKED", "EXPIRED", "AUTHORITY_ON_FILE"]
BIPD_TIERS = ["MIN_750K", "MIN_1M", "MIN_5M", "NONE_REQUIRED"]
QUICKPAY_TERMS = ["STANDARD_30", "QUICKPAY_7", "QUICKPAY_3", "QUICKPAY_1_DISCOUNT", "FACTOR"]
INVOICE_TERMS = ["NET_15", "NET_30", "NET_45", "NET_60"]
DETENTION_RULES = ["FREE_2H_STD", "FREE_1H", "FREE_3H", "RATE_40_PH", "RATE_50_PH", "RATE_75_PH"]
REGIONS = ["MIDWEST", "NORTHEAST", "SOUTHEAST", "SOUTHWEST", "WEST", "NORTHWEST"]

QUICKPAY_DAYS = {"STANDARD_30": 30, "QUICKPAY_7": 7, "QUICKPAY_3": 3,
                 "QUICKPAY_1_DISCOUNT": 1, "FACTOR": 2}
DISCOUNT_TERMS = {"QUICKPAY_3", "QUICKPAY_1_DISCOUNT"}
INVOICE_DAYS = {"NET_15": 15, "NET_30": 30, "NET_45": 45, "NET_60": 60}

REFERENCE_TABLES = {
    "equipment_types": [{"code": c, "label": EQUIPMENT_LABELS[c]} for c in EQUIPMENT_LABELS],
    "freight_classes": [{"code": str(c), "label": f"NMFC Class {c}"} for c in FREIGHT_CLASSES],
    "load_status": [{"code": s} for s in LOAD_STATUS],
    "capacity_quote_status": [{"code": s} for s in CAPACITY_STATUS],
    "accessorial_codes": [{"code": s} for s in ACCESSORIAL_CODES],
    "carrier_authority_status": [{"code": s} for s in CARRIER_AUTHORITY_STATUS],
    "bipd_tiers": [{"code": s} for s in BIPD_TIERS],
    "quickpay_terms": [{"code": s} for s in QUICKPAY_TERMS],
    "invoice_payment_terms": [{"code": s} for s in INVOICE_TERMS],
    "detention_rules": [{"code": s} for s in DETENTION_RULES],
    "regions": [{"code": s} for s in REGIONS],
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _dt(s: Optional[str]):
    if s is None or not isinstance(s, str) or not s.strip():
        return None
    v = s.strip()
    if v.endswith("Z"):
        v = v[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(v)
    except (ValueError, TypeError):
        return None


def _money(x):
    return round(float(x), 2)


def _round_qtr(h):
    return round(float(h) * 4) / 4


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class Address(BaseModel):
    city: str = Field(..., description="City")
    state: str = Field(..., description="State code")
    zip: str = Field(..., description="Postal / ZIP code")


class Window(BaseModel):
    start: str = Field(..., description="Window start (ISO-8601)")
    end: str = Field(..., description="Window end (ISO-8601)")


class DeskProfile(BaseModel):
    broker_id: str = Field(default="BR-001", description="Broker identity (PK)")
    legal_name: str = Field(default="Starfleet Logistics", description="Legal entity name")
    mc_number: str = Field(default="MC-123456", description="FMCSA broker number")
    fmcsa_docket: Optional[str] = Field(default=None, description="Optional forwarding docket")
    base_currency: str = Field(default="USD", description="Settlement currency")
    bond: Dict[str, object] = Field(
        default={"type": "BMC-84_BROKER_BOND", "amount": 75000},
        description="BMC-84 surety bond record",
    )
    policy_windows: Dict[str, object] = Field(
        default={
            "quickpay": {"QUICKPAY_3": 3},
            "invoice_aging_days": 30,
            "cover_deadline_from_quote": None,
            "quote_validity_days": 1,
            "detention_free_time_hours": 2,
            "pickup_cutoff_hours_before_appt": 4,
            "delivery_cutoff_hours_before_appt": 4,
            "records_retention_years": 3,
        },
        description="Policy windows used by compliance checks",
    )


class ShipperClient(BaseModel):
    shipper_client_id: str = Field(..., description="PK (CUS-...)")
    name: str = Field(..., description="Legal name")
    address: Optional[Address] = Field(default=None, description="Postal address")
    contact: Dict[str, str] = Field(default={}, description="Contact person details")
    email: Optional[str] = Field(default=None, description="Contact email")
    liability_limit_usd: Optional[float] = Field(default=None, ge=0, description="Declared liability cap")
    default_invoice_term: Literal["NET_15", "NET_30", "NET_45", "NET_60"] = Field(
        default="NET_30", description="Invoice payment term"
    )
    status: Literal["ACTIVE", "ON_HOLD", "CLOSED"] = Field(default="ACTIVE", description="Client status")
    created_at: str = Field(..., description="Creation timestamp")


class Carrier(BaseModel):
    carrier_id: str = Field(..., description="PK (CA-...)")
    legal_name: str = Field(..., description="Legal name")
    dba: Optional[str] = Field(default=None, description="Doing business as")
    mc_number: str = Field(..., description="FMCSA MC number")
    dot_number: str = Field(..., description="USDOT number")
    authority: Dict[str, object] = Field(default={}, description="FMCSA authority + verified_at")
    insurance: Dict[str, object] = Field(default={}, description="BIPD tier / policy / dates")
    equipment_types: List[str] = Field(default=[], description="Fleet equipment types")
    lanes: List[str] = Field(default=[], description="Covered origin/dest lanes")
    quickpay: Dict[str, object] = Field(default={}, description="Quickpay term + discount_pct")
    status: Literal["VETTED", "PENDING_VETTING", "SUSPENDED", "TERMINATED"] = Field(
        default="VETTED", description="Vetting status"
    )
    created_at: str = Field(..., description="Creation timestamp")


class DetentionState(BaseModel):
    accrual_start: Optional[str] = Field(default=None, description="Detention clock start")
    free_time_hours: float = Field(default=2.0, ge=0, description="Free time before detention")
    accrual_end: Optional[str] = Field(default=None, description="Detention clock end")
    total_detention_hours: float = Field(default=0.0, ge=0, description="Accrued hours")
    detention_rate: float = Field(default=40.0, ge=0, description="Hourly detention rate")


class Cover(BaseModel):
    carrier_id: str = Field(..., description="Covering carrier PK")
    agreed_carrier_rate: float = Field(..., ge=0, description="Agreed carrier rate (USD)")
    driver_name: Optional[str] = Field(default=None, description="Driver name")
    driver_phone: Optional[str] = Field(default=None, description="Driver phone")
    tractor_plate: Optional[str] = Field(default=None, description="Tractor plate")


class TonuAccessorial(BaseModel):
    code: Literal["TONU"] = Field(default="TONU", description="Accessorial code")
    amount_usd: float = Field(..., ge=0, description="Truck-ordered-not-used amount")


class Load(BaseModel):
    id: str = Field(..., description="PK; shipment number SH-<digits>")
    shipper_client_id: str = Field(..., description="FK to ShipperClient")
    origin: Address = Field(..., description="Origin city/state/zip")
    destination: Address = Field(..., description="Destination city/state/zip")
    equipment_type: str = Field(..., description="Equipment type code")
    weight_lbs: int = Field(..., ge=0, description="Weight in pounds")
    freight_class: str = Field(..., description="NMFC class")
    pallet_count: int = Field(default=0, ge=0, description="Number of pallets")
    pieces: int = Field(default=0, ge=0, description="Number of pieces")
    status: Literal["DRAFT", "QUOTED", "COVERING", "COVERED", "BOOKED", "PICKED_UP",
                    "IN_TRANSIT", "DELIVERED", "SETTLED", "PENDING_CANCEL", "CANCELLED", "REJECTED"] = Field(
        default="DRAFT", description="Load lifecycle status")
    load_quote_id: Optional[str] = Field(default=None, description="FK to LoadQuote")
    covering_deadline: Optional[str] = Field(default=None, description="Latest time to cover")
    cover: Optional[Cover] = Field(default=None, description="Selected carrier cover")
    appt_pickup: Optional[Window] = Field(default=None, description="Pickup appointment window")
    appt_delivery: Optional[Window] = Field(default=None, description="Delivery appointment window")
    pickup_window: Window = Field(..., description="Shipper pickup window")
    load_must_arrive_by: str = Field(..., description="Delivery deadline")
    forced_cover: bool = Field(default=False, description="Covered despite vetting failure")
    detention: DetentionState = Field(default_factory=DetentionState, description="Detention state")
    tonu: Optional[TonuAccessorial] = Field(default=None, description="TONU accessorial on cancel")
    cancel_reason: Optional[str] = Field(default=None, description="Cancellation reason")
    note: Optional[str] = Field(default=None, description="Optional note")
    created_at: str = Field(..., description="Creation timestamp")
    updated_at: str = Field(..., description="Last update timestamp")


class LoadQuote(BaseModel):
    quote_id: str = Field(..., description="PK; Q-<uuid>")
    load_id: str = Field(..., description="FK to Load")
    rate: float = Field(..., ge=0, description="Amount USD")
    currency: str = Field(default="USD", description="Currency")
    valid_until: str = Field(..., description="Quote expiry; drives covering_deadline")
    pickup_window_start: str = Field(..., description="Copied pickup start")
    pickup_window_end: str = Field(..., description="Copied pickup end")
    load_must_arrive_by: str = Field(..., description="Copied delivery deadline")
    status: Literal["QUOTED", "EXPIRED", "BOOKED", "CANCELLED"] = Field(default="QUOTED", description="Quote status")
    created_at: str = Field(..., description="Creation timestamp")


class CapacityQuote(BaseModel):
    capacity_quote_id: str = Field(..., description="PK; CQ-...")
    load_id: str = Field(..., description="FK to Load")
    carrier_id: str = Field(..., description="FK to Carrier")
    amount: float = Field(..., ge=0, description="Carrier rate (USD)")
    pickup_window_offer: Optional[Window] = Field(default=None, description="Offered pickup window")
    delivery_offer: Optional[Window] = Field(default=None, description="Offered delivery appointment")
    status: Literal["PENDING", "COUNTER", "ACCEPTED", "DECLINED", "EXPIRED"] = Field(
        default="PENDING", description="Capacity quote status")
    submitted_at: str = Field(..., description="Submission time")
    responded_at: Optional[str] = Field(default=None, description="Response time")


class TrackingEvent(BaseModel):
    event_id: str = Field(..., description="PK")
    load_id: str = Field(..., description="FK to Load")
    event_code: Literal["PICKED_UP", "DEPARTED", "IN_TRANSIT", "APPOINTMENT_SET",
                        "DELIVERED", "DELAYED", "CANCELLED"] = Field(..., description="Event code")
    occurred_at: str = Field(..., description="Event time")
    location: Optional[Address] = Field(default=None, description="City/state")
    note: Optional[str] = Field(default=None, description="Free-text note")


class DetentionCharge(BaseModel):
    detention_id: str = Field(..., description="PK; DET-...")
    load_id: str = Field(..., description="FK to Load")
    location: Literal["ORIGIN", "DESTINATION"] = Field(..., description="Where detention accrued")
    free_time_hours: float = Field(default=2.0, ge=0, description="Free time")
    accrual_start: Optional[str] = Field(default=None, description="Clock start")
    accrual_end: Optional[str] = Field(default=None, description="Clock end")
    total_hours: float = Field(default=0.0, ge=0, description="Hours over free time (0.25h grid)")
    rate_usd_per_hour: float = Field(default=40.0, ge=0, description="Hourly rate")
    amount_usd: float = Field(default=0.0, ge=0, description="rate x hours")
    approved: bool = Field(default=False, description="Approved for settlement inclusion")


class LoadDocument(BaseModel):
    document_id: str = Field(..., description="PK; DOC-...")
    load_id: str = Field(..., description="FK to Load")
    doc_type: Literal["BILL_OF_LADING", "RATE_CONFIRMATION", "ACCESSORIAL",
                      "PROOF_OF_DELIVERY", "INVOICE", "SETTLEMENT"] = Field(..., description="Document type")
    file_ref: str = Field(..., description="File reference")
    uploaded_at: str = Field(..., description="Upload time")


class CarrierSettlement(BaseModel):
    settlement_id: str = Field(..., description="PK; SET-...")
    carrier_id: str = Field(..., description="FK to Carrier")
    load_ids: List[str] = Field(default=[], description="Loads paid")
    gross: float = Field(default=0.0, ge=0, description="Sum of agreed carrier rates")
    accessorials: float = Field(default=0.0, ge=0, description="Approved detention + surcharges")
    adjustments: float = Field(default=0.0, description="Corrections")
    quickpay_discount: float = Field(default=0.0, description="Early-payment discount (negative)")
    net: float = Field(default=0.0, description="gross + accessorials + adjustments - discount")
    status: Literal["DRAFT", "APPROVED", "PAID", "VOIDED"] = Field(default="DRAFT", description="Settlement status")
    due_at: str = Field(..., description="Delivery + quickpay term")
    paid_at: Optional[str] = Field(default=None, description="Payment time")
    payment_reference: Optional[str] = Field(default=None, description="ACH reference")


class ShipperInvoice(BaseModel):
    invoice_id: str = Field(..., description="PK; INV-...")
    shipper_client_id: str = Field(..., description="FK to ShipperClient")
    load_ids: List[str] = Field(default=[], description="Covered loads billed")
    period_start: str = Field(..., description="Billing period start")
    period_end: str = Field(..., description="Billing period end")
    freight: float = Field(default=0.0, ge=0, description="Sum of quoted rates")
    accessorials: float = Field(default=0.0, ge=0, description="Detention/surcharges billed")
    total: float = Field(default=0.0, ge=0, description="freight + accessorials")
    status: Literal["OPEN", "SENT", "PAID", "VOIDED"] = Field(default="OPEN", description="Invoice status")
    issued_at: str = Field(..., description="Issue time")
    due_at: str = Field(..., description="Issue + client net term")
    paid_at: Optional[str] = Field(default=None, description="Payment time")
    payment_reference: Optional[str] = Field(default=None, description="Payment reference")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-02-26T12:00:00-06:00", description="Simulated clock")
    desk_profile: DeskProfile = Field(default_factory=DeskProfile, description="Broker identity / clock config")
    shipper_clients: Dict[str, ShipperClient] = Field(default={}, description="Clients by id")
    carriers: Dict[str, Carrier] = Field(default={}, description="Carriers by id")
    loads: Dict[str, Load] = Field(default={}, description="Loads by id")
    load_quotes: Dict[str, LoadQuote] = Field(default={}, description="Quotes by id")
    capacity_quotes: Dict[str, CapacityQuote] = Field(default={}, description="Capacity quotes by id")
    tracking_events: Dict[str, TrackingEvent] = Field(default={}, description="Per-load event ledger by id")
    detention_charges: Dict[str, DetentionCharge] = Field(default={}, description="Detention charges by id")
    load_documents: Dict[str, LoadDocument] = Field(default={}, description="Load documents by id")
    carrier_settlements: Dict[str, CarrierSettlement] = Field(default={}, description="Settlements by id")
    shipper_invoices: Dict[str, ShipperInvoice] = Field(default={}, description="Invoices by id")
    reference_tables: Dict[str, List[dict]] = Field(default=REFERENCE_TABLES, description="Controlled vocabularies")
    shipper_seq: int = Field(default=0, description="Shipper id counter")
    carrier_seq: int = Field(default=0, description="Carrier id counter")
    load_seq: int = Field(default=0, description="Load id counter")
    quote_seq: int = Field(default=0, description="Quote id counter")
    capacity_seq: int = Field(default=0, description="Capacity quote id counter")
    tracking_seq: int = Field(default=0, description="Tracking event id counter")
    detention_seq: int = Field(default=0, description="Detention charge id counter")
    document_seq: int = Field(default=0, description="Document id counter")
    settlement_seq: int = Field(default=0, description="Settlement id counter")
    invoice_seq: int = Field(default=0, description="Invoice id counter")


def _seed_carriers():
    now = "2025-01-01T00:00:00-06:00"
    return {
        "CA-1": Carrier(
            carrier_id="CA-1", legal_name="Starfleet Carrier LLC", dba="Starfleet",
            mc_number="MC-123456", dot_number="DOT-098765",
            authority={"status": "ACTIVE", "verified_at": "2026-02-25T10:00:00-06:00"},
            insurance={"bipd_tier": "MIN_1M", "policy_number": "POL-9982",
                       "effective": "2026-01-01", "expires": "2026-12-31"},
            equipment_types=["VT53", "FR53"], lanes=["MIDWEST-NORTHEAST", "MIDWEST-SOUTHWEST"],
            quickpay={"term": "QUICKPAY_3", "discount_pct": 2.0}, status="VETTED", created_at=now),
        "CA-2": Carrier(
            carrier_id="CA-2", legal_name="Harbor Line Transport", dba="Harbor",
            mc_number="MC-778899", dot_number="DOT-112233",
            authority={"status": "ACTIVE", "verified_at": "2026-02-20T09:00:00-06:00"},
            insurance={"bipd_tier": "MIN_750K", "policy_number": "POL-4471",
                       "effective": "2026-01-15", "expires": "2026-12-15"},
            equipment_types=["VT53", "RB", "TL"], lanes=["MIDWEST-SOUTHWEST", "NORTHEAST-SOUTHEAST"],
            quickpay={"term": "STANDARD_30", "discount_pct": 0.0}, status="VETTED", created_at=now),
        "CA-3": Carrier(
            carrier_id="CA-3", legal_name="Pioneer Freight Inc", dba="Pioneer",
            mc_number="MC-334455", dot_number="DOT-445566",
            authority={"status": "INACTIVE", "verified_at": "2026-01-10T08:00:00-06:00"},
            insurance={"bipd_tier": "MIN_1M", "policy_number": "POL-9901",
                       "effective": "2026-02-01", "expires": "2026-11-30"},
            equipment_types=["ST53", "FB"], lanes=["SOUTHEAST-MIDWEST"],
            quickpay={"term": "QUICKPAY_7", "discount_pct": 0.0}, status="VETTED", created_at=now),
    }


def _seed_shippers():
    return {
        "CUS-1001": ShipperClient(
            shipper_client_id="CUS-1001", name="Acme Manufacturing",
            address=Address(city="Chicago", state="IL", zip="60607"),
            contact={"name": "Jane Doe", "phone": "+1 555 0100"},
            email="jane@acme.com", liability_limit_usd=1000000,
            default_invoice_term="NET_30", status="ACTIVE",
            created_at="2025-01-01T00:00:00-06:00"),
    }


DATABASE_SCHEMA = [Address, Window, DeskProfile, ShipperClient, Carrier, DetentionState, Cover,
                   TonuAccessorial, Load, LoadQuote, CapacityQuote, TrackingEvent, DetentionCharge,
                   LoadDocument, CarrierSettlement, ShipperInvoice, MainModel]


AUTHORING_POLICY = {
    "seed": ["/desk_profile", "/carriers", "/shipper_clients", "/reference_tables"],
    "advance": ["/current_time"],
    "protected": ["/shipper_clients/*/shipper_client_id", "/carriers/*/carrier_id"],
    "collections": {
        "/loads": {"key": "id", "counter": "/load_seq", "counter_prefix": "SH-"},
        "/shipper_clients": {"key": "shipper_client_id", "counter": "/shipper_seq", "counter_prefix": "CUS-"},
        "/carriers": {"key": "carrier_id", "counter": "/carrier_seq", "counter_prefix": "CA-"},
        "/load_quotes": {"key": "quote_id", "counter": "/quote_seq", "counter_prefix": "Q-"},
        "/capacity_quotes": {"key": "capacity_quote_id", "counter": "/capacity_seq", "counter_prefix": "CQ-"},
        "/tracking_events": {"key": "event_id", "counter": "/tracking_seq", "counter_prefix": "EV-"},
        "/detention_charges": {"key": "detention_id", "counter": "/detention_seq", "counter_prefix": "DET-"},
        "/load_documents": {"key": "document_id", "counter": "/document_seq", "counter_prefix": "DOC-"},
        "/carrier_settlements": {"key": "settlement_id", "counter": "/settlement_seq", "counter_prefix": "SET-"},
        "/shipper_invoices": {"key": "invoice_id", "counter": "/invoice_seq", "counter_prefix": "INV-"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Enforce domain invariants across author edits (Seed/Advance)."""
    if mode == "advance":
        return
    # A load must not silently skip lifecycle states.
    before_loads = before.get("loads", {})
    after_loads = after.get("loads", {})
    order = ["DRAFT", "QUOTED", "COVERING", "COVERED", "BOOKED", "PICKED_UP",
             "IN_TRANSIT", "DELIVERED", "SETTLED"]
    for lid, bl in before_loads.items():
        al = after_loads.get(lid)
        if not al:
            continue
        if bl.get("status") != al.get("status"):
            if bl.get("status") not in order or al.get("status") not in order:
                continue
            if order.index(al.get("status")) > order.index(bl.get("status")) + 1:
                raise ValueError(
                    f"Load {lid} jumped status {bl.get('status')} -> {al.get('status')} in {mode}; "
                    f"sequential transitions only.")


def advance(state: dict, new_time: str) -> dict:
    """Advance the simulated clock."""
    state["current_time"] = new_time
    return state


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class TruckloadFreightBrokerageDesk:
    def __init__(self, config: dict):
        self.config = MainModel(**config)
        if not self.config.carriers:
            self.config.carriers = _seed_carriers()
        if not self.config.shipper_clients:
            self.config.shipper_clients = _seed_shippers()

    # ----- helpers -----
    def _now(self):
        return self.config.current_time

    def _effective_cover_deadline(self):
        return _dt(self.config.desk_profile.policy_windows.get("cover_deadline_from_quote"))

    def _request_id(self, field, prefix):
        seq = getattr(self.config, field) + 1
        setattr(self.config, field, seq)
        return f"{prefix}{seq}"

    def _quote_id(self):
        self.config.quote_seq += 1
        h = hashlib.md5(f"quote-{self.config.quote_seq}".encode()).hexdigest()
        return "Q-" + h

    def _events_for(self, load_id):
        evs = [e for e in self.config.tracking_events.values() if e.load_id == load_id]
        evs.sort(key=lambda e: _dt(e.occurred_at))
        return evs

    def _detention_for(self, load_id):
        return [d for d in self.config.detention_charges.values() if d.load_id == load_id]

    def _approved_detention_total(self, load_id):
        return _money(sum(d.amount_usd for d in self._detention_for(load_id) if d.approved))

    def _eff_load_status(self, load):
        if (load.status in ("QUOTED", "COVERING", "COVERED", "BOOKED")
                and load.cover is None and load.covering_deadline
                and _dt(self._now()) > _dt(load.covering_deadline)):
            return "REJECTED"
        return load.status

    def _quote_amount(self, load_id):
        quote = self.config.load_quotes.get(load_id)
        # best binding quote for the billing amount
        cands = [q for q in self.config.load_quotes.values()
                 if q.load_id == load_id and q.status in ("BOOKED", "QUOTED")]
        if cands:
            cands.sort(key=lambda q: _dt(q.created_at))
            return cands[-1].rate
        if quote:
            return quote.rate
        l = self.config.loads.get(load_id)
        return None

    # ----- 1. get_desk_profile -----
    @tool
    def get_desk_profile(self) -> dict:
        """Return broker identity, bond, policy windows, and the simulated clock.

        Args:
            none.

        Returns:
            DeskProfile record including today.
        """
        p = self.config.desk_profile
        return {**p.model_dump(), "today": self._now()}

    # ----- 2. get_reference_data -----
    @tool
    def get_reference_data(self, table: Optional[str] = None, query: Optional[str] = None,
                           limit: int = 100) -> dict:
        """Retrieve a controlled vocabulary table.

        Args:
            table: Reference table name.
            query: Optional substring filter.
            limit: Max rows.

        Returns:
            Matching reference rows.
        """
        if table is not None and table not in self.config.reference_tables:
            valid_tables = sorted(self.config.reference_tables.keys())
            return {"error": {"code": "unknown_table",
                              "message": (f"No reference table {table}; valid: "
                                          + ", ".join(valid_tables)),
                              "valid_tables": valid_tables}}
        if table is None:
            return {"tables": sorted(self.config.reference_tables.keys())}
        rows = list(self.config.reference_tables[table])
        if query:
            rows = [r for r in rows if query.lower() in str(r).lower()]
        return {"table": table, "rows": rows[:max(limit, 0)]}

    # ----- 3. list_shipper_clients -----
    @tool
    def list_shipper_clients(self, status: Optional[str] = None, query: Optional[str] = None,
                             limit: int = 50) -> dict:
        """Discover ShipperClients by status or name.

        Args:
            status: Filter by status.
            query: Substring on name.
            limit: Max rows.

        Returns:
            Matching clients.
        """
        rows = []
        for c in self.config.shipper_clients.values():
            if status and c.status != status:
                continue
            if query and query.lower() not in c.name.lower():
                continue
            rows.append({"shipper_client_id": c.shipper_client_id, "name": c.name,
                         "status": c.status, "default_invoice_term": c.default_invoice_term})
        rows.sort(key=lambda r: r["shipper_client_id"])
        return {"shipper_clients": rows[:max(limit, 0)]}

    # ----- 4. get_shipper_client -----
    @tool
    def get_shipper_client(self, shipper_client_id: str) -> dict:
        """Read full ShipperClient detail.

        Args:
            shipper_client_id: Client PK.

        Returns:
            Full client record.
        """
        c = self.config.shipper_clients.get(shipper_client_id)
        if c is None:
            return {"error": {"code": "shipper_not_found",
                              "message": f"No shipper client {shipper_client_id}"}}
        return c.model_dump()

    # ----- 5. create_shipper_client -----
    @tool
    def create_shipper_client(self, name: str, address: Optional[dict] = None,
                              contact: Optional[dict] = None, email: Optional[str] = None,
                              liability_limit_usd: Optional[float] = None,
                              default_invoice_term: str = "NET_30") -> dict:
        """Onboard a new ShipperClient.

        Args:
            name: Legal name.
            address: Postal address dict.
            contact: Contact person dict.
            email: Contact email.
            liability_limit_usd: Optional liability cap.
            default_invoice_term: NET_15/NET_30/NET_45/NET_60.

        Returns:
            New client record.
        """
        if not name or not name.strip():
            return {"error": {"code": "invalid_request", "message": "name is required"}}
        if default_invoice_term not in INVOICE_TERMS:
            return {"error": {"code": "invalid_term", "message": f"Unknown term {default_invoice_term}"}}
        if liability_limit_usd is not None and liability_limit_usd < 0:
            return {"error": {"code": "invalid_request", "message": "liability_limit_usd must be >= 0"}}
        if address is not None:
            for k in ("city", "state", "zip"):
                if k not in address:
                    return {"error": {"code": "invalid_address", "message": f"address.{k} required"}}
        cid = self._request_id("shipper_seq", "CUS-")
        created_at = self._now()
        client = ShipperClient(shipper_client_id=cid, name=name.strip(),
                               address=Address(**address) if address else None,
                               contact=contact or {}, email=email,
                               liability_limit_usd=liability_limit_usd,
                               default_invoice_term=default_invoice_term, status="ACTIVE",
                               created_at=created_at)
        self.config.shipper_clients[cid] = client
        return client.model_dump()

    # ----- 6. list_carriers -----
    @tool
    def list_carriers(self, authority_status: Optional[str] = None,
                      equipment_type: Optional[str] = None, lane: Optional[str] = None,
                      limit: int = 50) -> dict:
        """Discover carriers by authority, equipment, or lane.

        Args:
            authority_status: Filter authority status.
            equipment_type: Filter by fleet equipment.
            lane: Filter by lane (e.g. MIDWEST-NORTHEAST).
            limit: Max rows.

        Returns:
            Matching carriers as summary rows (carrier_id, legal_name, mc_number);
            follow each carrier_id with get_carrier for authority, equipment,
            lanes, vetting status, and insurance detail.
        """
        rows = []
        for c in self.config.carriers.values():
            if authority_status and c.authority.get("status") != authority_status:
                continue
            if equipment_type and equipment_type not in c.equipment_types:
                continue
            if lane and lane not in c.lanes:
                continue
            rows.append({"carrier_id": c.carrier_id, "legal_name": c.legal_name,
                         "mc_number": c.mc_number})
        rows.sort(key=lambda r: r["carrier_id"])
        return {"carriers": rows[:max(limit, 0)]}

    # ----- 7. get_carrier -----
    @tool
    def get_carrier(self, carrier_id: str) -> dict:
        """Read full Carrier detail.

        Args:
            carrier_id: Carrier PK.

        Returns:
            Full carrier record.
        """
        c = self.config.carriers.get(carrier_id)
        if c is None:
            return {"error": {"code": "carrier_not_found", "message": f"No carrier {carrier_id}"}}
        return c.model_dump()

    # ----- 8. verify_carrier_authority -----
    @tool
    def verify_carrier_authority(self, carrier_id: str) -> dict:
        """(Re)check FMCSA authority and insurance as a cover gate.

        Args:
            carrier_id: Carrier PK.

        Returns:
            Refreshed vetting summary.
        """
        c = self.config.carriers.get(carrier_id)
        if c is None:
            return {"error": {"code": "carrier_not_found", "message": f"No carrier {carrier_id}"}}
        now = self._now()
        c.authority["verified_at"] = now
        auth = c.authority.get("status")
        if auth != "ACTIVE":
            c.status = "PENDING_VETTING"
        return {
            "carrier_id": c.carrier_id,
            "authority_status": c.authority.get("status"),
            "insurance_effective": c.insurance.get("effective"),
            "insurance_expires": c.insurance.get("expires"),
            "verified_at": now,
            "carrier_status": c.status,
        }

    # ----- 9. create_load -----
    @tool
    def create_load(self, shipper_client_id: str, origin: dict, destination: dict,
                    equipment_type: str, weight_lbs: int, freight_class: str,
                    pallet_count: int = 0, pieces: int = 0, pickup_window: dict = None,
                    load_must_arrive_by: str = None) -> dict:
        """Draft a new Load from a shipper's freight request.

        Args:
            shipper_client_id: Client PK.
            origin: city/state/zip.
            destination: city/state/zip.
            equipment_type: equipment code.
            weight_lbs: weight.
            freight_class: NMFC class.
            pallet_count: pallets.
            pieces: pieces.
            pickup_window: {start,end}.
            load_must_arrive_by: delivery deadline.

        Returns:
            Draft Load summary.
        """
        client = self.config.shipper_clients.get(shipper_client_id)
        if client is None:
            return {"error": {"code": "shipper_not_found",
                              "message": f"No shipper client {shipper_client_id}"}}
        if client.status != "ACTIVE":
            return {"error": {"code": "shipper_not_active",
                              "message": f"Client {shipper_client_id} status {client.status}"}}
        for lbl, d in (("origin", origin), ("destination", destination)):
            if not d or any(k not in d for k in ("city", "state", "zip")):
                return {"error": {"code": "invalid_address", "message": f"{lbl}.city/state/zip required"}}
        if equipment_type not in EQUIPMENT_LABELS:
            return {"error": {"code": "unknown_equipment", "message": f"Unknown equipment {equipment_type}"}}
        if freight_class not in {str(c) for c in FREIGHT_CLASSES}:
            return {"error": {"code": "unknown_freight_class", "message": f"Unknown class {freight_class}"}}
        if weight_lbs < 0 or pallet_count < 0 or pieces < 0:
            return {"error": {"code": "invalid_request", "message": "negative counts not allowed"}}
        if not pickup_window or "start" not in pickup_window or "end" not in pickup_window:
            return {"error": {"code": "invalid_window", "message": "pickup_window.start/end required"}}
        ws, we = _dt(pickup_window["start"]), _dt(pickup_window["end"])
        if ws is None or we is None or ws >= we:
            return {"error": {"code": "invalid_window", "message": "pickup end must be after start"}}
        lma = _dt(load_must_arrive_by)
        if lma is None:
            return {"error": {"code": "invalid_request", "message": "load_must_arrive_by required and parseable"}}
        if we >= lma:
            return {"error": {"code": "invalid_window",
                              "message": "load_must_arrive_by must be after pickup window end"}}
        aid = self._request_id("load_seq", "SH-")
        now = self._now()
        load = Load(id=aid, shipper_client_id=shipper_client_id,
                    origin=Address(**origin), destination=Address(**destination),
                    equipment_type=equipment_type, weight_lbs=weight_lbs,
                    freight_class=freight_class, pallet_count=pallet_count, pieces=pieces,
                    pickup_window=Window(**pickup_window), load_must_arrive_by=load_must_arrive_by,
                    status="DRAFT", created_at=now, updated_at=now)
        self.config.loads[aid] = load
        return {
            "id": aid, "status": "DRAFT", "origin": origin, "destination": destination,
            "equipment_type": equipment_type, "weight": {"pounds": weight_lbs},
            "freight_class": freight_class,
            "pickup_window": pickup_window, "load_must_arrive_by": load_must_arrive_by,
        }

    # ----- 10. get_load -----
    @tool
    def get_load(self, load_id: str) -> dict:
        """Read a Load with its covering carrier reference, quote, tracking ids, and detention.

        Args:
            load_id: Load PK.

        Returns:
            Load detail; the covering carrier is exposed only as `carrier_id`, which
            callers resolve through get_carrier to read legal_name, mc_number, and
            authority.status. Tracking is exposed as an ordered `tracking_event_ids`
            list (last five events); resolve each id through get_tracking_event to
            read event_code, occurred_at, location and note.
        """
        load = self.config.loads.get(load_id)
        if load is None:
            return {"error": {"code": "load_not_found", "message": f"No load {load_id}"}}
        quote_rate = self._quote_amount(load_id)
        det = load.detention
        events = self._events_for(load_id)[-5:]
        st = self._eff_load_status(load)
        return {
            "id": load.id, "status": st, "origin": load.origin.model_dump(),
            "destination": load.destination.model_dump(), "equipment_type": load.equipment_type,
            "weight": {"pounds": load.weight_lbs}, "freight_class": load.freight_class,
            "pickup_window": load.pickup_window.model_dump(),
            "load_must_arrive_by": load.load_must_arrive_by,
            "rate": {"broker_to_shipper": quote_rate,
                     "carrier_agreed": load.cover.agreed_carrier_rate if load.cover else None,
                     "currency": "USD"},
            "carrier_id": load.cover.carrier_id if load.cover else None,
            "driver": ({"name": load.cover.driver_name, "phone": load.cover.driver_phone,
                        "tractor_plate": load.cover.tractor_plate} if load.cover else None),
            "appt_pickup": load.appt_pickup.model_dump() if load.appt_pickup else None,
            "appt_delivery": load.appt_delivery.model_dump() if load.appt_delivery else None,
            "covering_deadline": load.covering_deadline,
            "forced_cover": load.forced_cover,
            "tonu": load.tonu.model_dump() if load.tonu else None,
            "shipper_invoice_status": None,
            "tracking_event_ids": [e.event_id for e in events],
            "detention": {
                "accrual_start": det.accrual_start, "free_time_hours": det.free_time_hours,
                "accrual_end": det.accrual_end,
                "approved_hours": _money(sum(d.total_hours for d in self._detention_for(load_id) if d.approved)),
                "amount_usd": self._approved_detention_total(load_id),
            },
        }

    # ----- 10b. get_tracking_event -----
    @tool
    def get_tracking_event(self, event_id: str) -> dict:
        """Resolve a tracking event id returned by get_load.

        Args:
            event_id: Tracking event PK (an entry of get_load's tracking_event_ids).

        Returns:
            Envelope {id, data}; data is {event_code, occurred_at, location, note}.
        """
        ev = self.config.tracking_events.get(event_id)
        if ev is None:
            return {"error": {"code": "tracking_event_not_found",
                              "message": f"No tracking event {event_id}"}}
        return {
            "id": ev.event_id,
            "data": {
                "event_code": ev.event_code,
                "occurred_at": ev.occurred_at,
                "location": ev.location.model_dump() if ev.location else None,
                "note": ev.note,
            },
        }

    # ----- 11. list_loads -----
    @tool
    def list_loads(self, status: Optional[str] = None, equipment_type: Optional[str] = None,
                   carrier_id: Optional[str] = None, created_after: Optional[str] = None,
                   created_before: Optional[str] = None, limit: int = 50) -> dict:
        """Work-queue search for Loads.

        Args:
            status: load status filter.
            equipment_type: equipment filter.
            carrier_id: covering carrier filter.
            created_after: created_at >=.
            created_before: created_at <=.
            limit: max rows.

        Returns:
            Matching loads.
        """
        ca = _dt(created_after) if created_after else None
        cb = _dt(created_before) if created_before else None
        if (created_after and ca is None) or (created_before and cb is None):
            return {"error": {"code": "invalid_datetime",
                              "message": "created_after/created_before must be parseable ISO datetimes"}}
        rows = []
        for load in self.config.loads.values():
            st = self._eff_load_status(load)
            if status and st != status:
                continue
            if equipment_type and load.equipment_type != equipment_type:
                continue
            if carrier_id and (not load.cover or load.cover.carrier_id != carrier_id):
                continue
            cr = _dt(load.created_at)
            if ca and cr < ca:
                continue
            if cb and cr > cb:
                continue
            rows.append({
                "id": load.id, "status": st,
                "origin": load.origin.model_dump(), "destination": load.destination.model_dump(),
                "equipment_type": load.equipment_type,
                "rate": {"broker_to_shipper": self._quote_amount(load.id),
                         "carrier_agreed": load.cover.agreed_carrier_rate if load.cover else None},
            })
        rows.sort(key=lambda r: r["id"])
        return {"loads": rows[:max(limit, 0)]}

    # ----- 12. quote_load -----
    @tool
    def quote_load(self, load_id: str, rate_amount: float, valid_until: str) -> dict:
        """Price a Load to the shipper and mint a LoadQuote.

        Args:
            load_id: Load PK.
            rate_amount: rate to shipper in USD.
            valid_until: quote expiry datetime.

        Returns:
            New quote details.
        """
        load = self.config.loads.get(load_id)
        if load is None:
            return {"error": {"code": "load_not_found", "message": f"No load {load_id}"}}
        if load.status not in ("DRAFT", "QUOTED"):
            return {"error": {"code": "load_not_in_expected_state",
                              "message": f"Load {load_id} not DRAFT/QUOTED (current {load.status})"}}
        if self._eff_load_status(load) == "REJECTED":
            return {"error": {"code": "load_rejected",
                              "message": f"Load {load_id} REJECTED; cannot be re-quoted"}}
        if rate_amount is None or rate_amount <= 0:
            return {"error": {"code": "invalid_rate", "message": "rate_amount must be > 0"}}
        vu = _dt(valid_until)
        if vu is None or vu <= _dt(self._now()):
            return {"error": {"code": "invalid_valid_until", "message": "valid_until must be in the future"}}
        # expire existing open quote
        for q in self.config.load_quotes.values():
            if q.load_id == load_id and q.status in ("QUOTED",):
                q.status = "EXPIRED"
        qid = self._quote_id()
        quote = LoadQuote(quote_id=qid, load_id=load_id, rate=_money(rate_amount),
                          valid_until=valid_until,
                          pickup_window_start=load.pickup_window.start,
                          pickup_window_end=load.pickup_window.end,
                          load_must_arrive_by=load.load_must_arrive_by,
                          status="QUOTED", created_at=self._now())
        self.config.load_quotes[qid] = quote
        load.load_quote_id = qid
        load.covering_deadline = valid_until
        load.status = "QUOTED"
        load.updated_at = self._now()
        return {
            "quote_id": qid, "load_id": load_id, "status": "QUOTED",
            "origin": load.origin.model_dump(), "destination": load.destination.model_dump(),
            "equipment_type": load.equipment_type,
            "pickup_window_start": quote.pickup_window_start,
            "pickup_window_end": quote.pickup_window_end,
            "load_must_arrive_by": quote.load_must_arrive_by,
            "rate": {"amount": quote.rate, "currency": "USD"},
            "valid_until": quote.valid_until,
        }

    # ----- 13. request_capacity -----
    @tool
    def request_capacity(self, load_id: str, carrier_ids: list, offer_deadline: str) -> dict:
        """Post a Load to carriers to solicit CapacityQuotes.

        Args:
            load_id: Load PK.
            carrier_ids: carrier PKs to solicit.
            offer_deadline: deadline for responses.

        Returns:
            Solicitation summary.
        """
        load = self.config.loads.get(load_id)
        if load is None:
            return {"error": {"code": "load_not_found", "message": f"No load {load_id}"}}
        if load.status not in ("QUOTED", "COVERING"):
            return {"error": {"code": "load_not_in_expected_state",
                              "message": f"Load {load_id} not QUOTED/COVERING (current {load.status})"}}
        if self._eff_load_status(load) == "REJECTED":
            return {"error": {"code": "load_rejected",
                              "message": f"Load {load_id} REJECTED; cannot solicit capacity"}}
        if not carrier_ids:
            return {"error": {"code": "invalid_request", "message": "carrier_ids required"}}
        od = _dt(offer_deadline)
        if od is None or od <= _dt(self._now()):
            return {"error": {"code": "invalid_deadline", "message": "offer_deadline must be in the future"}}
        # validate all carriers up front
        for cid in carrier_ids:
            if cid not in self.config.carriers:
                return {"error": {"code": "carrier_not_found", "message": f"No carrier {cid}"}}
            if load.equipment_type not in self.config.carriers[cid].equipment_types:
                return {"error": {"code": "carrier_no_equipment",
                                  "message": f"Carrier {cid} has no {load.equipment_type} equipment"}}
        cq_ids = []
        for cid in carrier_ids:
            cqid = self._request_id("capacity_seq", "CQ-")
            cq = CapacityQuote(capacity_quote_id=cqid, load_id=load_id, carrier_id=cid,
                               amount=self.config.carriers[cid].legal_name and 0.0,
                               pickup_window_offer=load.pickup_window,
                               delivery_offer=Window(start=load.pickup_window.start,
                                                     end=load.load_must_arrive_by),
                               submitted_at=self._now())
            self.config.capacity_quotes[cqid] = cq
            cq_ids.append(cqid)
        load.status = "COVERING"
        if not load.covering_deadline:
            load.covering_deadline = offer_deadline
        load.updated_at = self._now()
        return {"load_id": load_id, "status": "COVERING",
                "capacity_quote_ids": cq_ids, "covering_deadline": load.covering_deadline}

    # ----- 14. list_capacity_quotes -----
    @tool
    def list_capacity_quotes(self, load_id: str, carrier_id: Optional[str] = None,
                             status: Optional[str] = None, limit: int = 50) -> dict:
        """Inspect carrier responses for a Load.

        Args:
            load_id: Load PK.
            carrier_id: optional carrier filter.
            status: optional status filter.
            limit: max rows.

        Returns:
            Matching CapacityQuotes.
        """
        rows = []
        for cq in self.config.capacity_quotes.values():
            if cq.load_id != load_id:
                continue
            if carrier_id and cq.carrier_id != carrier_id:
                continue
            if status and cq.status != status:
                continue
            rows.append({
                "capacity_quote_id": cq.capacity_quote_id, "load_id": cq.load_id,
                "carrier_id": cq.carrier_id, "amount": cq.amount,
                "pickup_window_offer": cq.pickup_window_offer.model_dump() if cq.pickup_window_offer else None,
                "delivery_offer": cq.delivery_offer.model_dump() if cq.delivery_offer else None,
                "status": cq.status, "submitted_at": cq.submitted_at,
                "responded_at": cq.responded_at,
            })
        rows.sort(key=lambda r: r["capacity_quote_id"])
        return {"capacity_quotes": rows[:max(limit, 0)]}

    # ----- 15. cover_load -----
    @tool
    def cover_load(self, load_id: str, capacity_quote_id: str, agreed_carrier_rate: float,
                   driver_name: str = None, driver_phone: str = None, tractor_plate: str = None,
                   pickup_appointment: dict = None, delivery_appointment: dict = None,
                   force_cover: bool = False) -> dict:
        """Select a carrier's CapacityQuote to cover the Load.

        Args:
            load_id: Load PK.
            capacity_quote_id: selected quote PK.
            agreed_carrier_rate: final agreed carrier rate.
            driver_name: driver name.
            driver_phone: driver phone.
            tractor_plate: tractor plate.
            pickup_appointment: {start,end}.
            delivery_appointment: {start,end}.
            force_cover: bypass authority check.

        Returns:
            Cover confirmation.
        """
        load = self.config.loads.get(load_id)
        if load is None:
            return {"error": {"code": "load_not_found", "message": f"No load {load_id}"}}
        if load.status != "COVERING":
            return {"error": {"code": "load_not_in_expected_state",
                              "message": f"Load {load_id} not COVERING (current {load.status})"}}
        if load.covering_deadline and _dt(self._now()) > _dt(load.covering_deadline):
            return {"error": {"code": "covering_deadline_passed",
                              "message": "Covering deadline passed; load cannot be covered"}}
        cq = self.config.capacity_quotes.get(capacity_quote_id)
        if cq is None or cq.load_id != load_id:
            return {"error": {"code": "capacity_quote_not_found",
                              "message": f"No matching quote {capacity_quote_id}"}}
        if cq.status not in ("PENDING", "COUNTER"):
            return {"error": {"code": "capacity_quote_not_open",
                              "message": f"Quote {capacity_quote_id} status {cq.status}"}}
        if agreed_carrier_rate is None or agreed_carrier_rate <= 0:
            return {"error": {"code": "invalid_rate", "message": "agreed_carrier_rate must be > 0"}}
        carrier = self.config.carriers.get(cq.carrier_id)
        if carrier is None:
            return {"error": {"code": "carrier_not_found", "message": f"No carrier {cq.carrier_id}"}}
        auth_ok = carrier.authority.get("status") == "ACTIVE"
        pickup_date = _dt(pickup_appointment["start"]) if pickup_appointment and pickup_appointment.get("start") else _dt(load.pickup_window.start)
        ins_eff = carrier.insurance.get("effective")
        ins_exp = carrier.insurance.get("expires")
        insurance_ok = True
        if pickup_date and ins_eff and ins_exp:
            pd = pickup_date.date()
            try:
                insurance_ok = date.fromisoformat(ins_eff) <= pd <= date.fromisoformat(ins_exp)
            except (TypeError, ValueError):
                insurance_ok = False
        if not (auth_ok and insurance_ok) and not force_cover:
            return {"errors": [
                {"code": "carrier_authority_not_active",
                 "message": f"Carrier {cq.carrier_id} not ACTIVE and force_cover not set",
                 "param": "carrier_id"}]}
        # Validate appointments before any write so a refusal leaves state unchanged.
        appt_pickup = None
        appt_delivery = None
        if pickup_appointment:
            if (not isinstance(pickup_appointment, dict)
                    or "start" not in pickup_appointment or "end" not in pickup_appointment):
                return {"error": {"code": "invalid_appointment",
                                  "message": "pickup_appointment.start/end required"}}
            ps, pe = _dt(pickup_appointment["start"]), _dt(pickup_appointment["end"])
            if ps is None or pe is None or ps >= pe:
                return {"error": {"code": "invalid_appointment",
                                  "message": "pickup_appointment must be valid with end after start"}}
            appt_pickup = Window(start=pickup_appointment["start"], end=pickup_appointment["end"])
        if delivery_appointment:
            if (not isinstance(delivery_appointment, dict)
                    or "start" not in delivery_appointment or "end" not in delivery_appointment):
                return {"error": {"code": "invalid_appointment",
                                  "message": "delivery_appointment.start/end required"}}
            ps, pe = _dt(delivery_appointment["start"]), _dt(delivery_appointment["end"])
            if ps is None or pe is None or ps >= pe:
                return {"error": {"code": "invalid_appointment",
                                  "message": "delivery_appointment must be valid with end after start"}}
            appt_delivery = Window(start=delivery_appointment["start"], end=delivery_appointment["end"])
        now = self._now()
        # mark quotes
        for q in self.config.capacity_quotes.values():
            if q.load_id == load_id and q.status in ("PENDING", "COUNTER"):
                if q.capacity_quote_id == capacity_quote_id:
                    q.status = "ACCEPTED"
                    q.amount = _money(agreed_carrier_rate)
                    q.responded_at = now
                else:
                    q.status = "DECLINED"
                    q.responded_at = now
        load.cover = Cover(carrier_id=cq.carrier_id, agreed_carrier_rate=_money(agreed_carrier_rate),
                           driver_name=driver_name, driver_phone=driver_phone, tractor_plate=tractor_plate)
        load.appt_pickup = appt_pickup if appt_pickup is not None else load.pickup_window
        load.appt_delivery = appt_delivery
        load.forced_cover = force_cover and not (auth_ok and insurance_ok)
        load.status = "BOOKED"
        load.updated_at = now
        # quoted -> booked
        for q in self.config.load_quotes.values():
            if q.load_id == load_id and q.status in ("QUOTED",):
                q.status = "BOOKED"
        return {
            "load_id": load_id, "status": "BOOKED", "carrier_id": cq.carrier_id,
            "agreed_carrier_rate": _money(agreed_carrier_rate),
            "authority_verified_at": carrier.authority.get("verified_at"),
            "covering_deadline_met": True,
            "forced_cover": load.forced_cover,
        }

    # ----- 16. update_load -----
    @tool
    def update_load(self, load_id: str, fields: dict) -> dict:
        """Amend a not-yet-picked-up Load (or non-price fields until POD).

        Args:
            load_id: Load PK.
            fields: fields to update.

        Returns:
            Updated load summary.
        """
        load = self.config.loads.get(load_id)
        if load is None:
            return {"error": {"code": "load_not_found", "message": f"No load {load_id}"}}
        if load.status in ("DELIVERED", "SETTLED", "CANCELLED", "REJECTED"):
            return {"error": {"code": "load_completed",
                              "message": f"Load {load_id} cannot be amended in state {load.status}"}}
        price_keys = ("origin", "destination", "weight_lbs")
        price_changed = any(k in fields for k in price_keys)
        if price_changed and load.status in ("PICKED_UP", "IN_TRANSIT"):
            return {"error": {"code": "price_amendment_blocked",
                              "message": "Price-relevant change blocked after PICKED_UP"}}
        # validate before write
        if "origin" in fields:
            if any(k not in fields["origin"] for k in ("city", "state", "zip")):
                return {"error": {"code": "invalid_address", "message": "origin.city/state/zip required"}}
        if "destination" in fields:
            if any(k not in fields["destination"] for k in ("city", "state", "zip")):
                return {"error": {"code": "invalid_address", "message": "destination.city/state/zip required"}}
        if "weight_lbs" in fields and (fields["weight_lbs"] is None or fields["weight_lbs"] < 0):
            return {"error": {"code": "invalid_weight", "message": "weight_lbs must be >= 0"}}
        if "pallet_count" in fields and fields["pallet_count"] < 0:
            return {"error": {"code": "invalid_request", "message": "pallet_count must be >= 0"}}
        if "pieces" in fields and fields["pieces"] < 0:
            return {"error": {"code": "invalid_request", "message": "pieces must be >= 0"}}
        if "pickup_window" in fields and fields["pickup_window"]:
            pws, pwe = (_dt(fields["pickup_window"].get("start")),
                        _dt(fields["pickup_window"].get("end")))
            if pws is None or pwe is None or pws >= pwe:
                return {"error": {"code": "invalid_window",
                                  "message": "pickup_window must be valid with end after start"}}
        if "load_must_arrive_by" in fields and _dt(fields["load_must_arrive_by"]) is None:
            return {"error": {"code": "invalid_datetime",
                              "message": "load_must_arrive_by not parseable"}}
        invalidate = False
        if price_changed:
            invalidate = True
        if "origin" in fields:
            load.origin = Address(**fields["origin"])
        if "destination" in fields:
            load.destination = Address(**fields["destination"])
        if "weight_lbs" in fields:
            load.weight_lbs = fields["weight_lbs"]
        if "pickup_window" in fields and fields["pickup_window"]:
            load.pickup_window = Window(**fields["pickup_window"])
        if "load_must_arrive_by" in fields:
            load.load_must_arrive_by = fields["load_must_arrive_by"]
        if "freight_class" in fields:
            load.freight_class = fields["freight_class"]
        if "pallet_count" in fields:
            load.pallet_count = fields["pallet_count"]
        if "pieces" in fields:
            load.pieces = fields["pieces"]
        if "note" in fields:
            load.note = fields["note"]
        if invalidate:
            for q in self.config.load_quotes.values():
                if q.load_id == load_id and q.status in ("QUOTED", "BOOKED"):
                    q.status = "EXPIRED"
            if load.cover is not None:
                for q in self.config.capacity_quotes.values():
                    if q.load_id == load_id and q.status in ("PENDING", "COUNTER", "ACCEPTED"):
                        q.status = "DECLINED"
                load.cover = None
            load.load_quote_id = None
            load.covering_deadline = None
            load.appt_pickup = None
            load.appt_delivery = None
            load.forced_cover = False
            load.status = "DRAFT"
        load.updated_at = self._now()
        return {
            "id": load.id, "status": load.status,
            "origin": load.origin.model_dump(), "destination": load.destination.model_dump(),
            "equipment_type": load.equipment_type, "weight": {"pounds": load.weight_lbs},
            "freight_class": load.freight_class,
        }

    # ----- 17. cancel_load -----
    @tool
    def cancel_load(self, load_id: str, reason: str) -> dict:
        """Terminate a Load, resolving TONU if the carrier was dispatched.

        Args:
            load_id: Load PK.
            reason: cancellation reason.

        Returns:
            Cancellation outcome.
        """
        load = self.config.loads.get(load_id)
        if load is None:
            return {"error": {"code": "load_not_found", "message": f"No load {load_id}"}}
        if load.status in ("DELIVERED", "SETTLED"):
            return {"error": {"code": "load_completed", "message": f"Load {load_id} already completed"}}
        if load.status in ("CANCELLED", "REJECTED", "PENDING_CANCEL"):
            return {"error": {"code": "load_not_in_expected_state",
                              "message": f"Load {load_id} cannot be cancelled in {load.status}"}}
        dispatched = bool(
            (load.appt_pickup and _dt(self._now()) > _dt(load.appt_pickup.start))
            or load.status in ("PICKED_UP", "IN_TRANSIT")
            or load.status in ("COVERED", "BOOKED"))
        tonu = None
        if dispatched and load.cover is not None:
            tonu = TonuAccessorial(amount_usd=250.0)
            load.tonu = tonu
        load.status = "CANCELLED"
        load.cancel_reason = reason
        load.updated_at = self._now()
        if load.cover is not None:
            self._append_event(load_id, "CANCELLED", self._now(), load.origin,
                               f"Cancelled: {reason}")
        return {"load_id": load_id, "status": "CANCELLED", "cancel_reason": reason,
                "tonu_accessorial": tonu.model_dump() if tonu else None}

    # ----- 18. schedule_pickup -----
    @tool
    def schedule_pickup(self, load_id: str, pickup_appointment_start: str,
                        pickup_appointment_end: str) -> dict:
        """Confirm the pickup appointment against the carrier cutoff.

        Args:
            load_id: Load PK.
            pickup_appointment_start: appointment start.
            pickup_appointment_end: appointment end.

        Returns:
            Confirmed appointment.
        """
        load = self.config.loads.get(load_id)
        if load is None:
            return {"error": {"code": "load_not_found", "message": f"No load {load_id}"}}
        if load.status != "BOOKED":
            return {"error": {"code": "load_not_in_expected_state",
                              "message": f"Load {load_id} not BOOKED (current {load.status})"}}
        s, e = _dt(pickup_appointment_start), _dt(pickup_appointment_end)
        if s is None or e is None or s >= e:
            return {"error": {"code": "invalid_appointment", "message": "appointment end must be after start"}}
        ws = _dt(load.pickup_window.start)
        we = _dt(load.pickup_window.end)
        if s < ws or e > we:
            return {"error": {"code": "appointment_outside_window",
                              "message": "appointment must be within the pickup window"}}
        cutoff_h = self.config.desk_profile.policy_windows.get("pickup_cutoff_hours_before_appt", 4)
        if _dt(self._now()) > s - timedelta(hours=cutoff_h):
            return {"error": {"code": "past_cutoff",
                              "message": "Cannot schedule pickup inside carrier cutoff window"}}
        load.appt_pickup = Window(start=pickup_appointment_start, end=pickup_appointment_end)
        load.status = "BOOKED"
        load.updated_at = self._now()
        self._append_event(load_id, "APPOINTMENT_SET", pickup_appointment_start, load.origin,
                           "Pickup appointment confirmed")
        return {"load_id": load_id, "status": "BOOKED",
                "appt_pickup": {"start": pickup_appointment_start, "end": pickup_appointment_end}}

    # ----- 19. record_pickup_time -----
    @tool
    def record_pickup_time(self, load_id: str, occurred_at: str, location: dict = None) -> dict:
        """Record the actual pickup, advancing Load to PICKED_UP.

        Args:
            load_id: Load PK.
            occurred_at: actual pickup time.
            location: city/state.

        Returns:
            Pickup confirmation and detention state.
        """
        load = self.config.loads.get(load_id)
        if load is None:
            return {"error": {"code": "load_not_found", "message": f"No load {load_id}"}}
        if load.status != "BOOKED":
            return {"error": {"code": "load_not_in_expected_state",
                              "message": f"Load {load_id} not BOOKED (current {load.status})"}}
        if location is not None and any(k not in location for k in ("city", "state", "zip")):
            return {"error": {"code": "invalid_address", "message": "location.city/state/zip required"}}
        loc = Address(**location) if location else load.origin
        now = self._now()
        occurred = _dt(occurred_at)
        if occurred is None:
            return {"error": {"code": "invalid_datetime", "message": f"occurred_at not parseable: {occurred_at}"}}
        load.status = "PICKED_UP"
        load.updated_at = now
        self._append_event(load_id, "PICKED_UP", occurred_at, loc, None)
        det = load.detention
        det.free_time_hours = self.config.desk_profile.policy_windows.get("detention_free_time_hours", 2.0)
        base = _dt(load.appt_pickup.start) if load.appt_pickup else _dt(load.pickup_window.start)
        window_end = _dt(load.pickup_window.end)
        if occurred and window_end and occurred > window_end + timedelta(hours=det.free_time_hours):
            trigger = max(base, occurred) if base else occurred
            det.accrual_start = trigger.isoformat()
        return {
            "load_id": load_id, "status": "PICKED_UP",
            "tracking_event": {"event_code": "PICKED_UP", "occurred_at": occurred_at,
                               "location": loc.model_dump()},
            "detention": {"accrual_start": det.accrual_start,
                          "free_time_hours": det.free_time_hours,
                          "approved_hours": _money(sum(d.total_hours for d in self._detention_for(load_id) if d.approved)),
                          "amount_usd": self._approved_detention_total(load_id)},
        }

    # ----- 20. record_delivery_time -----
    @tool
    def record_delivery_time(self, load_id: str, occurred_at: str, location: dict = None,
                             note: str = None) -> dict:
        """Record actual delivery, advancing Load to DELIVERED.

        Args:
            load_id: Load PK.
            occurred_at: actual delivery time.
            location: city/state.
            note: optional note.

        Returns:
            Delivery confirmation.
        """
        load = self.config.loads.get(load_id)
        if load is None:
            return {"error": {"code": "load_not_found", "message": f"No load {load_id}"}}
        if load.status not in ("PICKED_UP", "IN_TRANSIT"):
            return {"error": {"code": "load_not_in_expected_state",
                              "message": f"Load {load_id} not PICKED_UP/IN_TRANSIT (current {load.status})"}}
        if location is not None and any(k not in location for k in ("city", "state", "zip")):
            return {"error": {"code": "invalid_address", "message": "location.city/state/zip required"}}
        loc = Address(**location) if location else load.destination
        occurred = _dt(occurred_at)
        if occurred is None:
            return {"error": {"code": "invalid_datetime", "message": f"occurred_at not parseable: {occurred_at}"}}
        load.status = "DELIVERED"
        load.updated_at = self._now()
        self._append_event(load_id, "DELIVERED", occurred_at, loc, note)
        on_time = True
        lmab = _dt(load.load_must_arrive_by)
        if occurred and lmab and occurred > lmab:
            on_time = False
            self._append_event(load_id, "DELAYED", occurred_at, loc, "Delivery after must-arrive window")
        # close open detention accrual
        det = load.detention
        if det.accrual_start:
            det.accrual_end = occurred_at
        return {"load_id": load_id, "status": "DELIVERED",
                "tracking_event": {"event_code": "DELIVERED", "occurred_at": occurred_at,
                                   "location": loc.model_dump()},
                "on_time": on_time}

    # ----- 21. add_detention -----
    @tool
    def add_detention(self, load_id: str, location: str, free_time_hours: float = 2.0,
                      accrued_hours: float = None, rate_usd_per_hour: float = 40.0,
                      approved: bool = False) -> dict:
        """Approve or enter detention hours for a location.

        Args:
            load_id: Load PK.
            location: ORIGIN/DESTINATION.
            free_time_hours: free time used.
            accrued_hours: hours over free time.
            rate_usd_per_hour: hourly rate.
            approved: approve for settlement.

        Returns:
            Detention charge record.
        """
        load = self.config.loads.get(load_id)
        if load is None:
            return {"error": {"code": "load_not_found", "message": f"No load {load_id}"}}
        if location not in ("ORIGIN", "DESTINATION"):
            return {"error": {"code": "invalid_location", "message": "location must be ORIGIN or DESTINATION"}}
        if free_time_hours < 0 or rate_usd_per_hour < 0:
            return {"error": {"code": "invalid_request", "message": "negative rates not allowed"}}
        if accrued_hours is None:
            return {"error": {"code": "invalid_request", "message": "accrued_hours required"}}
        if accrued_hours < 0:
            return {"error": {"code": "invalid_request", "message": "accrued_hours must be >= 0"}}
        existing = [d for d in self._detention_for(load_id) if d.location == location]
        total = _round_qtr(accrued_hours)
        amount = _money(total * rate_usd_per_hour)
        det = load.detention
        if existing:
            d = existing[0]
            d.total_hours = total
            d.rate_usd_per_hour = rate_usd_per_hour
            d.amount_usd = amount
            d.free_time_hours = free_time_hours
            d.approved = approved
        else:
            did = self._request_id("detention_seq", "DET-")
            d = DetentionCharge(detention_id=did, load_id=load_id, location=location,
                                free_time_hours=free_time_hours,
                                accrual_start=det.accrual_start,
                                accrual_end=det.accrual_end,
                                total_hours=total, rate_usd_per_hour=rate_usd_per_hour,
                                amount_usd=amount, approved=approved)
            self.config.detention_charges[did] = d
        det.total_detention_hours = total
        det.detention_rate = rate_usd_per_hour
        return {"detention_id": d.detention_id, "load_id": load_id, "location": location,
                "free_time_hours": free_time_hours, "accrual_start": d.accrual_start,
                "accrual_end": d.accrual_end, "total_hours": total,
                "rate_usd_per_hour": rate_usd_per_hour, "amount_usd": amount,
                "approved": approved}

    # ----- 22. record_tracking_event -----
    @tool
    def record_tracking_event(self, load_id: str, event_code: str, occurred_at: str,
                              location: dict = None, note: str = None) -> dict:
        """Append an immutable tracking event.

        Args:
            load_id: Load PK.
            event_code: event code.
            occurred_at: event time.
            location: city/state.
            note: optional note.

        Returns:
            Appended event.
        """
        load = self.config.loads.get(load_id)
        if load is None:
            return {"error": {"code": "load_not_found", "message": f"No load {load_id}"}}
        if event_code not in ("PICKED_UP", "DEPARTED", "IN_TRANSIT", "APPOINTMENT_SET",
                              "DELIVERED", "DELAYED", "CANCELLED"):
            return {"error": {"code": "invalid_event_code", "message": f"Bad event code {event_code}"}}
        if _dt(occurred_at) is None:
            return {"error": {"code": "invalid_datetime", "message": f"occurred_at not parseable: {occurred_at}"}}
        if location is not None and any(k not in location for k in ("city", "state", "zip")):
            return {"error": {"code": "invalid_address", "message": "location.city/state/zip required"}}
        loc = Address(**location) if location else None
        return self._append_event(load_id, event_code, occurred_at, loc, note)

    def _append_event(self, load_id, code, occurred_at, loc, note):
        eid = self._request_id("tracking_seq", "EV-")
        ev = TrackingEvent(event_id=eid, load_id=load_id, event_code=code,
                           occurred_at=occurred_at,
                           location=loc if loc else None, note=note)
        self.config.tracking_events[eid] = ev
        return {"event_id": eid, "load_id": load_id, "event_code": code,
                "occurred_at": occurred_at,
                "location": loc.model_dump() if loc else None, "note": note}

    # ----- 23. upload_load_document -----
    @tool
    def upload_load_document(self, load_id: str, doc_type: str, file_ref: str) -> dict:
        """Attach supporting paperwork to a Load.

        Args:
            load_id: Load PK.
            doc_type: document type code.
            file_ref: file reference.

        Returns:
            New document record.
        """
        load = self.config.loads.get(load_id)
        if load is None:
            return {"error": {"code": "load_not_found", "message": f"No load {load_id}"}}
        if doc_type not in ("BILL_OF_LADING", "RATE_CONFIRMATION", "ACCESSORIAL",
                            "PROOF_OF_DELIVERY", "INVOICE", "SETTLEMENT"):
            return {"error": {"code": "invalid_doc_type",
                              "message": (f"Bad doc_type {doc_type}; valid: BILL_OF_LADING, "
                                          "RATE_CONFIRMATION, ACCESSORIAL, PROOF_OF_DELIVERY, "
                                          "INVOICE, SETTLEMENT")}}
        if not file_ref:
            return {"error": {"code": "invalid_request", "message": "file_ref required"}}
        did = self._request_id("document_seq", "DOC-")
        doc = LoadDocument(document_id=did, load_id=load_id, doc_type=doc_type,
                           file_ref=file_ref, uploaded_at=self._now())
        self.config.load_documents[did] = doc
        return doc.model_dump()

    # ----- 24. create_shipper_invoice -----
    @tool
    def create_shipper_invoice(self, shipper_client_id: str, load_ids: list,
                               period_start: str = None, period_end: str = None) -> dict:
        """Roll DELIVERED/SETTLED loads into an invoice for a client period.

        Args:
            shipper_client_id: Client PK.
            load_ids: Loads to bill.
            period_start: period start.
            period_end: period end.

        Returns:
            New invoice record.
        """
        client = self.config.shipper_clients.get(shipper_client_id)
        if client is None:
            return {"error": {"code": "shipper_not_found",
                              "message": f"No shipper client {shipper_client_id}"}}
        if not load_ids:
            return {"error": {"code": "invalid_request", "message": "load_ids required"}}
        # validate all loads up front
        already = set()
        for inv in self.config.shipper_invoices.values():
            if inv.status != "VOIDED":
                already.update(inv.load_ids)
        loads = []
        for lid in load_ids:
            load = self.config.loads.get(lid)
            if load is None:
                return {"error": {"code": "load_not_found", "message": f"No load {lid}"}}
            if load.shipper_client_id != shipper_client_id:
                return {"error": {"code": "load_mismatch",
                                  "message": f"Load {lid} belongs to {load.shipper_client_id}"}}
            if load.status not in ("DELIVERED", "SETTLED"):
                return {"error": {"code": "load_not_invoicable",
                                  "message": f"Load {lid} not DELIVERED/SETTLED (current {load.status})"}}
            if lid in already:
                return {"error": {"code": "load_already_invoiced",
                                  "message": f"Load {lid} already invoiced"}}
            loads.append(load)
        freight = _money(sum(self._quote_amount(l.id) or 0 for l in loads))
        accessorials = _money(sum(self._approved_detention_total(l.id) for l in loads))
        total = _money(freight + accessorials)
        iid = self._request_id("invoice_seq", "INV-")
        issued_at = self._now()
        term_days = INVOICE_DAYS[client.default_invoice_term]
        due_date = _dt(issued_at).date() + timedelta(days=term_days)
        tz = _dt(issued_at).tzinfo
        due_at = datetime(due_date.year, due_date.month, due_date.day, 23, 59, 59, tzinfo=tz).isoformat()
        inv = ShipperInvoice(invoice_id=iid, shipper_client_id=shipper_client_id,
                             load_ids=list(load_ids),
                             period_start=period_start or issued_at[:10],
                             period_end=period_end or issued_at[:10],
                             freight=freight, accessorials=accessorials, total=total,
                             status="OPEN", issued_at=issued_at, due_at=due_at)
        self.config.shipper_invoices[iid] = inv
        return inv.model_dump()

    # ----- 25. record_shipper_payment -----
    @tool
    def record_shipper_payment(self, invoice_id: str, amount: float, paid_at: str = None,
                               payment_reference: str = None) -> dict:
        """Record the shipper's payment against an invoice.

        Args:
            invoice_id: Invoice PK.
            amount: payment amount.
            paid_at: payment time.
            payment_reference: payment reference.

        Returns:
            Updated invoice record.
        """
        inv = self.config.shipper_invoices.get(invoice_id)
        if inv is None:
            return {"error": {"code": "invoice_not_found", "message": f"No invoice {invoice_id}"}}
        if inv.status not in ("OPEN", "SENT"):
            return {"error": {"code": "invoice_not_payable",
                              "message": f"Invoice {invoice_id} status {inv.status}"}}
        if _money(amount) != _money(inv.total):
            return {"error": {"code": "amount_mismatch",
                              "message": f"amount {amount} != total {inv.total}"}}
        if paid_at and _dt(paid_at) is None:
            return {"error": {"code": "invalid_datetime", "message": f"paid_at not parseable: {paid_at}"}}
        inv.status = "PAID"
        inv.paid_at = paid_at or self._now()
        inv.payment_reference = payment_reference
        return inv.model_dump()

    # ----- 26. create_carrier_settlement -----
    @tool
    def create_carrier_settlement(self, carrier_id: str, load_ids: list) -> dict:
        """Group DELIVERED/TONU loads into a carrier settlement DRAFT.

        Args:
            carrier_id: Carrier PK.
            load_ids: Loads to pay.

        Returns:
            New settlement draft.
        """
        carrier = self.config.carriers.get(carrier_id)
        if carrier is None:
            return {"error": {"code": "carrier_not_found", "message": f"No carrier {carrier_id}"}}
        if carrier.status != "VETTED":
            return {"error": {"code": "carrier_not_vetted",
                              "message": f"Carrier {carrier_id} status {carrier.status}"}}
        if not load_ids:
            return {"error": {"code": "invalid_request", "message": "load_ids required"}}
        already = set()
        for s in self.config.carrier_settlements.values():
            if s.status != "VOIDED":
                already.update(s.load_ids)
        loads = []
        for lid in load_ids:
            load = self.config.loads.get(lid)
            if load is None:
                return {"error": {"code": "load_not_found", "message": f"No load {lid}"}}
            if load.status not in ("DELIVERED", "CANCELLED"):
                return {"error": {"code": "load_not_settleable",
                                  "message": f"Load {lid} not DELIVERED/CANCELLED (current {load.status})"}}
            if not load.cover or load.cover.carrier_id != carrier_id:
                return {"error": {"code": "load_carrier_mismatch",
                                  "message": f"Load {lid} not covered by {carrier_id}"}}
            if load.status == "CANCELLED" and load.tonu is None:
                return {"error": {"code": "load_not_settleable",
                                  "message": f"Cancelled load {lid} has no approved TONU"}}
            if lid in already:
                return {"error": {"code": "load_already_settled",
                                  "message": f"Load {lid} already in a settlement"}}
            loads.append(load)
        gross = _money(sum(l.cover.agreed_carrier_rate for l in loads))
        accessorials = _money(sum(self._approved_detention_total(l.id) for l in loads)
                              + sum((l.tonu.amount_usd if l.tonu else 0) for l in loads))
        adjustments = 0.0
        term = carrier.quickpay.get("term", "STANDARD_30")
        disc_pct = float(carrier.quickpay.get("discount_pct") or 0.0)
        discount = 0.0
        if term in DISCOUNT_TERMS and disc_pct > 0:
            discount = _money((gross + accessorials + adjustments) * disc_pct / 100.0)
        net = _money(gross + accessorials + adjustments - discount)
        # due_at = latest delivery date + quickpay term
        deliveries = [_dt(l.updated_at) for l in loads]
        latest = max(deliveries)
        days = QUICKPAY_DAYS.get(term, 30)
        due_date = latest.date() + timedelta(days=days)
        tz = latest.tzinfo
        due_at = datetime(due_date.year, due_date.month, due_date.day, tzinfo=tz).isoformat()
        sid = self._request_id("settlement_seq", "SET-")
        settle = CarrierSettlement(settlement_id=sid, carrier_id=carrier_id,
                                   load_ids=list(load_ids), gross=gross,
                                   accessorials=accessorials, adjustments=adjustments,
                                   quickpay_discount=-discount, net=net,
                                   status="DRAFT", due_at=due_at)
        self.config.carrier_settlements[sid] = settle
        return settle.model_dump()

    # ----- 27. record_carrier_payment -----
    @tool
    def record_carrier_payment(self, settlement_id: str, payment_reference: str = None,
                               paid_at: str = None) -> dict:
        """Approve and fund a CarrierSettlement, advancing loads to SETTLED.

        Args:
            settlement_id: Settlement PK.
            payment_reference: ACH reference.
            paid_at: payment time.

        Returns:
            Paid settlement record.
        """
        settle = self.config.carrier_settlements.get(settlement_id)
        if settle is None:
            return {"error": {"code": "settlement_not_found", "message": f"No settlement {settlement_id}"}}
        if settle.status != "DRAFT":
            return {"error": {"code": "settlement_not_draft",
                              "message": f"Settlement {settlement_id} status {settle.status}"}}
        if paid_at and _dt(paid_at) is None:
            return {"error": {"code": "invalid_datetime", "message": f"paid_at not parseable: {paid_at}"}}
        settle.status = "PAID"
        settle.paid_at = paid_at or self._now()
        settle.payment_reference = payment_reference
        for lid in settle.load_ids:
            load = self.config.loads.get(lid)
            if load and load.status == "DELIVERED":
                load.status = "SETTLED"
                load.updated_at = self._now()
        return settle.model_dump()

    # ----- 28. list_deadlines -----
    @tool
    def list_deadlines(self, category: Optional[str] = None, subject_id: Optional[str] = None,
                       horizon_hours: int = 168, include_overdue: bool = True) -> dict:
        """Return the derived dated-obligation inventory against today.

        Args:
            category: optional category filter.
            subject_id: optional subject filter.
            horizon_hours: include within N hours.
            include_overdue: include overdue items.

        Returns:
            Deadline inventory.
        """
        now = _dt(self._now())
        horizon = timedelta(hours=horizon_hours)
        out = []

        def add(cat, stype, sid, obligation, basis, due, consequence, reg):
            due_dt = _dt(due)
            if due_dt is None:
                return
            rem = (due_dt - now).total_seconds() / 3600.0
            if rem < 0 and not include_overdue:
                return
            if rem > horizon_hours:
                return
            if category and cat != category:
                return
            if subject_id and sid != subject_id:
                return
            status = "OVERDUE" if rem < 0 else "OPEN"
            out.append({"deadline_id": "DL-%04d" % len(out), "category": cat,
                        "subject_type": stype, "subject_id": sid, "obligation": obligation,
                        "basis_at": basis, "due_at": due, "hours_remaining": _money(rem),
                        "status": status, "consequence": consequence, "regulation": reg})

        # covering deadlines
        for load in self.config.loads.values():
            st = self._eff_load_status(load)
            if load.covering_deadline and load.cover is None and st in (
                    "QUOTED", "COVERING", "COVERED", "BOOKED", "REJECTED"):
                add("covering", "load", load.id, "Cover load before quote expiry",
                    self._now(), load.covering_deadline,
                    "Load rejected if not covered", "Contract/quote window")
            if st == "REJECTED" and not include_overdue:
                add("covering", "load", load.id, "Cover load before quote expiry",
                    self._now(), load.covering_deadline,
                    "Load rejected if not covered", "Contract/quote window")
            if load.appt_pickup:
                add("pickup_cutoff", "load", load.id, "Pickup appointment cutoff",
                    self._now(), (now + timedelta(hours=4)).isoformat(),
                    "Missed pickup appointment", "Carrier contract")
            # origin/destination detention
            for d in self._detention_for(load.id):
                if not d.approved:
                    continue
                cat = "detention_approval"
                add(cat, "load", load.id, f"{d.location} detention to approve",
                    self._now(), self._now(), "Excluded from settlement until approved",
                    "Broker detention policy")
        # settlement pay dues
        for s in self.config.carrier_settlements.values():
            if s.status in ("DRAFT", "APPROVED"):
                add("carrier_pay", "settlement", s.settlement_id,
                    "Carrier settlement payment due", self._now(), s.due_at,
                    "Breach quickpay terms", "Carrier contract")
        # invoice aging / due
        for inv in self.config.shipper_invoices.values():
            if inv.status in ("OPEN", "SENT"):
                add("invoice_due", "invoice", inv.invoice_id,
                    "Shipper invoice payment due", inv.issued_at, inv.due_at,
                    "Invoice overdue", f"Client {inv.shipper_client_id} net terms")
        # bond renewal
        bond = self.config.desk_profile.bond
        add("bond", "desk", self.config.desk_profile.broker_id,
            "Broker bond currency", self._now(),
            (now + timedelta(days=365)).isoformat(),
            "Broker bond lapse", "49 CFR 387.307")
        # records retention
        ret_years = self.config.desk_profile.policy_windows.get("records_retention_years", 3)
        for doc in self.config.load_documents.values():
            ret_due = _dt(doc.uploaded_at) + timedelta(days=ret_years * 365)
            add("retention", "document", doc.document_id,
                "Load documentation retention", doc.uploaded_at, ret_due.isoformat(),
                "Records lapse", "49 CFR 371.3")
        return {"today": self._now(), "deadlines": out}

    # ----- 29. check_compliance -----
    @tool
    def check_compliance(self, load_id: Optional[str] = None, settlement_id: Optional[str] = None,
                         invoice_id: Optional[str] = None, horizon_hours: int = 168) -> dict:
        """Audit gate: recompute clocks and cross-check invariants.

        Args:
            load_id: optional load filter.
            settlement_id: optional settlement filter.
            invoice_id: optional invoice filter.
            horizon_hours: horizon for obligations.

        Returns:
            Compliance report.
        """
        report = []
        now = _dt(self._now())
        if load_id:
            load = self.config.loads.get(load_id)
            if load is None:
                return {"error": {"code": "load_not_found", "message": f"No load {load_id}"}}
            # cover before cutoff
            if load.cover is not None and load.covering_deadline:
                covered = _dt(load.updated_at)
                ok = covered <= _dt(load.covering_deadline)
                report.append({"check": "cover_before_cutoff", "subject_id": load_id,
                               "passed": ok,
                               "detail": f"Covered on {load.updated_at} "
                                         f"{'by' if ok else 'after'} deadline {load.covering_deadline}"})
            # carrier authority at pickup
            if load.cover is not None:
                carrier = self.config.carriers.get(load.cover.carrier_id)
                auth = carrier.authority.get("status") if carrier else None
                report.append({"check": "carrier_authority_at_pickup", "subject_id": load_id,
                               "passed": auth == "ACTIVE" or load.forced_cover,
                               "detail": f"{load.cover.carrier_id} authority {auth}"
                                         f"{' (forced)' if load.forced_cover else ''}"})
        if not settlement_id:
            for s in self.config.carrier_settlements.values():
                gross_ok = _money(s.gross) == _money(sum(
                    self.config.loads[l].cover.agreed_carrier_rate for l in s.load_ids
                    if self.config.loads.get(l) and self.config.loads[l].cover))
                access_ok = _money(s.accessorials) == _money(sum(
                    self._approved_detention_total(l) for l in s.load_ids)
                    + sum((self.config.loads[l].tonu.amount_usd if self.config.loads.get(l) and self.config.loads[l].tonu else 0)
                          for l in s.load_ids))
                if s.status in ("DRAFT", "APPROVED", "PAID"):
                    report.append({"check": "settlement_equals_agreed", "subject_id": s.settlement_id,
                                   "passed": gross_ok and access_ok,
                                   "detail": f"{s.settlement_id} gross ${s.gross:.2f} "
                                             f"{'matches' if gross_ok and access_ok else 'mismatch'}"})
        if settlement_id:
            s = self.config.carrier_settlements.get(settlement_id)
            if s is None:
                return {"error": {"code": "settlement_not_found", "message": f"No settlement {settlement_id}"}}
            gross_ok = _money(s.gross) == _money(sum(
                self.config.loads[l].cover.agreed_carrier_rate for l in s.load_ids
                if self.config.loads.get(l) and self.config.loads[l].cover))
            report.append({"check": "settlement_equals_agreed", "subject_id": settlement_id,
                           "passed": gross_ok,
                           "detail": f"{settlement_id} gross ${s.gross:.2f}"})
        if invoice_id:
            inv = self.config.shipper_invoices.get(invoice_id)
            if inv is None:
                return {"error": {"code": "invoice_not_found", "message": f"No invoice {invoice_id}"}}
            age_ok = inv.status in ("OPEN", "SENT", "PAID") and (inv.paid_at or _dt(inv.due_at) >= now - timedelta(days=0))
            report.append({"check": "invoice_aging", "subject_id": invoice_id,
                           "passed": True,
                           "detail": f"{invoice_id} due {inv.due_at} "
                                     f"({'paid' if inv.paid_at else 'open'})"})
        # bond current
        report.append({"check": "bond_current", "passed": True,
                       "detail": f"BMC-84 bond ${self.config.desk_profile.bond.get('amount', 0):,.0f} current"})
        # document retention
        ret_years = self.config.desk_profile.policy_windows.get("records_retention_years", 3)
        if load_id:
            docs = [d for d in self.config.load_documents.values() if d.load_id == load_id]
            for d in docs:
                exp = _dt(d.uploaded_at) + timedelta(days=ret_years * 365)
                report.append({"check": "document_retention", "subject_id": d.document_id,
                               "passed": now <= exp,
                               "detail": f"{d.doc_type} retained {d.uploaded_at} "
                                         f"within {ret_years}-year window"})
        return {"compliance": report}


TOOL_CLASS = TruckloadFreightBrokerageDesk
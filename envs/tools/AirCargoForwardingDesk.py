from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# =============================================================================
# Helpers for deterministic date math
# =============================================================================

def _parse_dt(value: Optional[str]) -> Optional[datetime]:
    if value is None:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _fmt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


_HOLIDAYS = ["2026-05-25", "2026-12-25", "2026-01-01", "2026-04-06", "2026-07-04"]

# =============================================================================
# Database Schema
# =============================================================================

class PolicyWindows(BaseModel):
    """Policy time windows driving all deadline derivations."""
    notice_damage_days: int = Field(default=14, ge=0, description="Days to file a damage notice (Art. 31).")
    notice_delay_days: int = Field(default=21, ge=0, description="Days to file a delay notice (Art. 31).")
    action_time_limit_years: int = Field(default=2, ge=0, description="Years to commence action (Art. 35).")
    booking_cutoff_hours: int = Field(default=6, ge=0, description="Hours before STD to close bookings.")
    cargo_receipt_cutoff_hours: int = Field(default=24, ge=0, description="Hours before STD to close cargo receipt.")
    claim_response_days: int = Field(default=10, ge=0, description="Expected claim response days.")


class DeskProfile(BaseModel):
    """Forwarder identity and the single desk clock."""
    desk_id: str = Field(default="dsk_01", description="Desk identifier.")
    forwarder_name: str = Field(default="ACME Air Freight", description="Legal name of the forwarder.")
    iata_cargo_agent_code: str = Field(default="01-4 56789", description="7-8 digit IATA CASS code.")
    cass_house_prefix: str = Field(default="981", description="3-digit numeric HAWB prefix.")
    base_currency: str = Field(default="USD", description="Settlement currency.")
    daily_sdr_rate_usd: float = Field(default=1.34, gt=0, description="SDR to USD rate for claim limits.")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Policy windows.")
    today: str = Field(default="2026-05-14", description="Current date used for all derivations.")
    holiday_calendar: List[str] = Field(default_factory=lambda: list(_HOLIDAYS), description="IATA holidays.")


class Counterparty(BaseModel):
    """A shipment party or service provider."""
    counterparty_id: str = Field(..., description="Primary key.")
    name: str = Field(..., description="Legal name.")
    role: str = Field(..., description="shipper / consignee / notify / airline / ground_handler.")
    iata_code: Optional[str] = Field(default=None, description="Two-letter IATA code when role=airline.")
    awb_prefix: Optional[str] = Field(default=None, description="3-digit airline numeric AWB prefix when role=airline.")
    city_airport: Optional[str] = Field(default=None, description="Principal IATA airport.")
    address: Optional[str] = Field(default=None, description="Street/city address.")
    contact: Optional[str] = Field(default=None, description="Contact person/phone.")
    carrier_liability_opted_out: bool = Field(default=False, description="SDR-limit disclaimer on file.")
    status: str = Field(default="active", description="active / suspended.")
    created_at: str = Field(default="2026-05-14T00:00:00Z", description="Creation timestamp.")


class Flight(BaseModel):
    """A read-only carrier projection the forwarder books against."""
    flight_id: str = Field(..., description="Primary key.")
    airline_id: str = Field(..., description="Issuing carrier counterparty id.")
    flight_number: str = Field(..., description="e.g. LX 0017.")
    origin_airport: str = Field(..., description="IATA origin.")
    destination_airport: str = Field(..., description="IATA destination.")
    std: str = Field(..., description="Scheduled departure datetime.")
    sta: str = Field(..., description="Scheduled arrival datetime.")
    aircraft_type: str = Field(default="B747-8F", description="Aircraft type.")
    capacity_kg: float = Field(..., ge=0, description="Allocatable chargeable kg remaining.")
    booking_deadline: str = Field(..., description="Derived = STD - booking_cutoff_hours.")
    cargo_receipt_cutoff: str = Field(..., description="Derived = STD - cargo_receipt_cutoff_hours.")
    status: str = Field(default="scheduled", description="scheduled / departed / arrived / cancelled.")


class Booking(BaseModel):
    """Allocation of space for one AWB on one flight."""
    booking_id: str = Field(..., description="Primary key.")
    awb_id: str = Field(..., description="The AWB being booked.")
    flight_id: str = Field(..., description="The flight allocated.")
    chargeable_weight_kg: float = Field(..., ge=0, description="Space allocated.")
    booking_status: str = Field(default="requested", description="requested / confirmed / standby / rejected.")
    cutoff_met: bool = Field(default=True, description="Whether tender before cutoff is feasible.")
    confirmed_at: Optional[str] = Field(default=None, description="Timestamp when confirmed.")


class CargoLine(BaseModel):
    """One commodity line within a shipment."""
    line_id: str = Field(..., description="Primary key.")
    shipment_id: str = Field(..., description="Owning shipment.")
    description: str = Field(..., description="Commodity description.")
    hs_code: str = Field(default="", description="Harmonized System code.")
    units: int = Field(default=0, ge=0, description="Number of units.")
    gross_weight_kg: float = Field(default=0.0, ge=0, description="Line gross weight.")
    volume_cbm: float = Field(default=0.0, ge=0, description="Line volume.")
    value_usd: float = Field(default=0.0, ge=0, description="Line value.")


class CargoShipment(BaseModel):
    """The job folder; unit of work for a consignment."""
    shipment_id: str = Field(..., description="Primary key.")
    shipper_id: str = Field(..., description="Counterparty id.")
    consignee_id: str = Field(..., description="Counterparty id.")
    notify_id: Optional[str] = Field(default=None, description="Counterparty id.")
    commodity: str = Field(default="", description="Generic description.")
    total_pieces: int = Field(..., gt=0, description="Total piece count.")
    gross_weight_kg: float = Field(..., gt=0, description="Gross weight.")
    volume_cbm: float = Field(default=0.0, ge=0, description="Volume in cubic meters.")
    chargeable_weight_kg: float = Field(..., ge=0, description="Derived max(gross, volume×167).")
    incoterm: str = Field(default="FCA", description="EXW/FCA/FOB/CIF/CIP/DPU/DAP/DDP.")
    freight_terms: str = Field(default="prepaid", description="prepaid / collect.")
    declared_value_carriage: str = Field(default="NVD", description="NVD or SVD with amount.")
    declared_value_customs_usd: Optional[float] = Field(default=None, ge=0, description="Customs value.")
    dg_flag: bool = Field(default=False, description="True when DangerousGoods attaches.")
    status: str = Field(default="draft", description="Shipment lifecycle status.")
    cargo_lines: List[CargoLine] = Field(default_factory=list, description="Commodity lines.")


class RoutingLeg(BaseModel):
    """One routing leg on an AWB."""
    carrier_code: str = Field(..., description="Carrier numeric/AWB code.")
    first: str = Field(default="", description="First airport.")
    second: str = Field(default="", description="Second airport.")
    third: str = Field(default="", description="Third airport.")


class AirWaybill(BaseModel):
    """The contract of carriage and the central state machine."""
    awb_id: str = Field(..., description="Primary key.")
    awb_number: str = Field(..., description="HAWB 981-{serial} or MAWB {airline_prefix}-{serial}.")
    awb_type: str = Field(..., description="house / master.")
    master_awb_id: Optional[str] = Field(default=None, description="House's holding master, null for master.")
    shipment_id: str = Field(..., description="Owning shipment.")
    issuing_carrier_id: str = Field(..., description="Airline counterparty that signed the AWB.")
    origin_airport: str = Field(..., description="IATA origin.")
    destination_airport: str = Field(..., description="IATA destination.")
    routing: List[RoutingLeg] = Field(default_factory=list, description="Routing legs.")
    pieces: int = Field(default=0, ge=0, description="Piece count.")
    gross_weight_kg: float = Field(default=0.0, ge=0, description="Gross weight.")
    chargeable_weight_kg: float = Field(default=0.0, ge=0, description="Billing weight.")
    rate_class: str = Field(default="Q", description="M / R / Q / C / S.")
    rate_charge: float = Field(default=0.0, ge=0, description="Per-kg rate.")
    weight_charge_usd: float = Field(default=0.0, ge=0, description="Weight charge.")
    valuation_charge_usd: float = Field(default=0.0, ge=0, description="Valuation charge.")
    other_charges_usd: float = Field(default=0.0, ge=0, description="Other charges.")
    total_charge_usd: float = Field(default=0.0, ge=0, description="weight + valuation + tax + other.")
    freight_terms: str = Field(default="prepaid", description="prepaid / collect.")
    handling_information: str = Field(default="", description="Free-text handling notes.")
    dg_flag: bool = Field(default=False, description="True when DangerousGoods attaches.")
    status: str = Field(default="issued", description="AWB lifecycle status.")
    messages_sent: List[str] = Field(default_factory=list, description="FWB / FHL / FSU messages emitted.")
    issued_at: str = Field(..., description="Issue timestamp.")


class DangerousGoods(BaseModel):
    """IATA DGR shipper's declaration and carrier acceptance record."""
    dg_id: str = Field(..., description="Primary key.")
    awb_id: str = Field(..., description="Owning AWB.")
    un_number: str = Field(..., description="e.g. UN 3481.")
    proper_shipping_name: str = Field(default="", description="Proper shipping name.")
    dg_class: int = Field(..., ge=1, le=9, description="1..9.")
    subsidiary_risk: Optional[str] = Field(default=None, description="Subsidiary risk class.")
    packing_group: str = Field(default="II", description="I / II / III.")
    net_qty_kg: float = Field(default=0.0, ge=0, description="Net quantity.")
    packaging_type: str = Field(default="", description="Packaging type.")
    declared: bool = Field(default=False, description="Declaration complete.")
    carrier_acceptance: str = Field(default="pending", description="pending / accepted / rejected.")
    limited_quantity_flag: bool = Field(default=False, description="LQ indication.")
    checked_rules: bool = Field(default=False, description="DGR rules pass.")


class Uld(BaseModel):
    """Records physical build-up of a consignment onto a ULD."""
    uld_id: str = Field(..., description="Primary key.")
    uld_code: str = Field(..., description="e.g. PMC.")
    uld_serial: str = Field(..., description="Serial number.")
    awb_id: str = Field(..., description="Owning AWB.")
    pieces: int = Field(..., ge=0, description="Pieces on ULD.")
    gross_weight_kg: float = Field(default=0.0, ge=0, description="Loaded gross weight.")
    tare_kg: float = Field(default=0.0, ge=0, description="ULD tare weight.")
    built_at: str = Field(..., description="Build timestamp.")


class CargoMilestone(BaseModel):
    """One append-only Cargo-IMP FSU tracking event."""
    milestone_id: str = Field(..., description="Primary key.")
    awb_id: str = Field(..., description="Owning AWB.")
    airport: str = Field(..., description="IATA airport of event.")
    event_code: str = Field(..., description="RCS/DEP/ARR/RCF/DLV/TGC.")
    event_datetime: str = Field(..., description="Event timestamp.")
    recorded_at: str = Field(..., description="Record timestamp.")
    signer_name: Optional[str] = Field(default=None, description="Proof-of-delivery signer for DLV.")


class Claim(BaseModel):
    """Montreal Convention 1999 cargo claim."""
    claim_id: str = Field(..., description="Primary key.")
    awb_id: str = Field(..., description="Owning AWB.")
    consignee_id: str = Field(..., description="Counterparty claimant.")
    claim_type: str = Field(..., description="damage / loss / delay.")
    notice_due_at: str = Field(..., description="Derived notice deadline.")
    noticed_at: str = Field(..., description="When written notice was given.")
    notice_timely: bool = Field(default=True, description="Within the notice window.")
    weight_kg: float = Field(..., ge=0, description="Claim basis weight.")
    claimed_usd: float = Field(..., ge=0, description="Amount claimed.")
    liability_limit_sdr_usd: float = Field(..., ge=0, description="kg × 17 × daily rate.")
    outcome: str = Field(default="pending", description="pending / acknowledged / paid / rejected / closed.")
    paid_usd: float = Field(default=0.0, ge=0, description="Capped at liability limit.")
    action_deadline: str = Field(..., description="Derived arrival + 2 years.")
    resolved_at: Optional[str] = Field(default=None, description="Resolution timestamp.")


# Reference data
AIRLINES = [
    {"code": "LH", "name": "Lufthansa", "awb_prefix": "020"},
    {"code": "LX", "name": "Swiss", "awb_prefix": "724"},
    {"code": "AF", "name": "Air France", "awb_prefix": "057"},
    {"code": "KL", "name": "KLM", "awb_prefix": "074"},
    {"code": "BA", "name": "British Airways", "awb_prefix": "125"},
    {"code": "EK", "name": "Emirates", "awb_prefix": "176"},
    {"code": "QR", "name": "Qatar Airways", "awb_prefix": "157"},
    {"code": "SQ", "name": "Singapore Airlines", "awb_prefix": "618"},
    {"code": "CX", "name": "Cathay Pacific", "awb_prefix": "160"},
    {"code": "UA", "name": "United Airlines", "awb_prefix": "016"},
    {"code": "DL", "name": "Delta Air Lines", "awb_prefix": "006"},
    {"code": "AA", "name": "American Airlines", "awb_prefix": "001"},
    {"code": "3S", "name": "AeroLogic", "awb_prefix": "506"},
    {"code": "KZ", "name": "Nippon Cargo", "awb_prefix": "933"},
    {"code": "IB", "name": "Iberia", "awb_prefix": "075"},
    {"code": "UX", "name": "Air Europa", "awb_prefix": "996"},
    {"code": "LA", "name": "LATAM Airlines", "awb_prefix": "045"},
    {"code": "AM", "name": "Aeromexico", "awb_prefix": "139"},
]
AIRPORTS = ["JFK", "LHR", "FRA", "CDG", "AMS", "SIN", "HKG", "DXB", "LAX", "ORD", "MIA", "SCL", "ZRH", "PVG", "NRT", "ICN", "GRU",
            "MAD", "BCN", "ALC", "VLC", "SVQ", "BIO", "AGP", "PMI", "ZAZ", "VGO", "OVD", "SDR", "LPA", "TFS",
            "YYZ", "YVR", "YUL", "YYC", "YEG", "YOW", "YWG", "YHZ"]
AIRCRAFT = ["B747-8F", "B777-200F", "MD-11F", "A330-200F", "B767-300F", "A350-900F", "B757-200F"]
ULD_CODES = [
    {"code": "PMC", "tare_kg": 350.0},
    {"code": "PAG", "tare_kg": 340.0},
    {"code": "AKE", "tare_kg": 120.0},
    {"code": "AAY", "tare_kg": 105.0},
    {"code": "AMA", "tare_kg": 118.0},
    {"code": "AQ6", "tare_kg": 105.0},
    {"code": "DQF", "tare_kg": 210.0},
    {"code": "RKN", "tare_kg": 78.0},
    {"code": "AAP", "tare_kg": 95.0},
    {"code": "PLA", "tare_kg": 680.0},
    {"code": "PRA", "tare_kg": 390.0},
    {"code": "PGA", "tare_kg": 370.0},
    {"code": "AKH", "tare_kg": 115.0},
    {"code": "ALF", "tare_kg": 125.0},
    {"code": "DPE", "tare_kg": 215.0},
    {"code": "P1P", "tare_kg": 420.0},
    {"code": "P6P", "tare_kg": 450.0},
]
DG_CLASSES = [
    {"class": 1, "label": "Explosives"},
    {"class": 2, "label": "Gases"},
    {"class": 3, "label": "Flammable Liquids"},
    {"class": 4, "label": "Flammable Solids"},
    {"class": 5, "label": "Oxidizing Substances"},
    {"class": 6, "label": "Toxic Substances"},
    {"class": 7, "label": "Radioactive Material"},
    {"class": 8, "label": "Corrosives"},
    {"class": 9, "label": "Miscellaneous Dangerous Goods"},
]
UN_NUMBERS = [
    {"un_number": "UN 1203", "name": "Petrol", "pg": "II", "class": 3},
    {"un_number": "UN 1133", "name": "Adhesives", "pg": "II", "class": 3},
    {"un_number": "UN 1263", "name": "Paint", "pg": "II", "class": 3},
    {"un_number": "UN 1993", "name": "Flammable liquid n.o.s.", "pg": "II", "class": 3},
    {"un_number": "UN 1950", "name": "Aerosols", "pg": None, "class": 2},
    {"un_number": "UN 3082", "name": "Environmentally hazardous substance", "pg": "III", "class": 9},
    {"un_number": "UN 3481", "name": "Lithium-ion batteries in equipment", "pg": "II", "class": 9},
    {"un_number": "UN 1006", "name": "Argon", "pg": None, "class": 2},
    {"un_number": "UN 1230", "name": "Methanol", "pg": "II", "class": 3},
    {"un_number": "UN 3480", "name": "Lithium-ion batteries", "pg": None, "class": 9},
    {"un_number": "UN 3090", "name": "Lithium metal batteries", "pg": None, "class": 9},
    {"un_number": "UN 1266", "name": "Perfumery products", "pg": "II", "class": 3},
    {"un_number": "UN 1202", "name": "Diesel fuel", "pg": "III", "class": 3},
    {"un_number": "UN 1789", "name": "Hydrochloric acid", "pg": "II", "class": 8},
    {"un_number": "UN 3264", "name": "Corrosive liquid, acidic, inorganic, n.o.s.", "pg": "II", "class": 8},
    {"un_number": "UN 1992", "name": "Flammable liquid, toxic, n.o.s.", "pg": "III", "class": 3},
]
FSU_CODES = ["RCS", "DEP", "ARR", "RCF", "DLV", "TGC"]
CHARGE_CODES = ["AWT", "AWC", "XPS"]
RATE_CLASSES = ["M", "R", "Q", "C", "S"]
INCOTERMS = ["EXW", "FCA", "FOB", "CIF", "CIP", "DPU", "DAP", "DDP"]
ROLES = ["shipper", "consignee", "notify", "airline", "ground_handler"]
CURRENCIES = ["USD", "EUR", "GBP", "CHF", "JPY", "SGD", "HKD", "AED"]

REFERENCE_TABLES = {
    "airlines": [{"code": a["code"], "name": a["name"], "awb_prefix": a["awb_prefix"]} for a in AIRLINES],
    "airports": [{"code": ap} for ap in AIRPORTS],
    "aircraft_types": [{"code": ac} for ac in AIRCRAFT],
    "uld_codes": [{"code": u["code"], "tare_kg": u["tare_kg"]} for u in ULD_CODES],
    "dg_classes": DG_CLASSES,
    "un_numbers": [
        {"un_number": u["un_number"], "name": u["name"], "packing_group": u["pg"], "class": u["class"]}
        for u in UN_NUMBERS
    ],
    "fsu_codes": [{"code": c} for c in FSU_CODES],
    "charge_codes": [{"code": c} for c in CHARGE_CODES],
    "rate_classes": [{"code": c} for c in RATE_CLASSES],
    "incoterms": [{"code": c} for c in INCOTERMS],
    "roles": [{"code": c} for c in ROLES],
    "currencies": [{"code": c} for c in CURRENCIES],
}


class AirportTotals(BaseModel):
    """Aggregate container to ease typing of derived structures."""
    pass


class MainModel(BaseModel):
    """Top-level scenario model holding the full desk state."""
    current_time: str = Field(default="2026-05-14T00:00:00Z", description="Current time (ISO-8601).")
    profile: DeskProfile = Field(default_factory=DeskProfile, description="Desk identity and clock.")
    counterparties: Dict[str, Counterparty] = Field(default_factory=dict, description="Counterparties by id.")
    flights: Dict[str, Flight] = Field(default_factory=dict, description="Carrier projections by id.")
    bookings: Dict[str, Booking] = Field(default_factory=dict, description="Bookings by id.")
    shipments: Dict[str, CargoShipment] = Field(default_factory=dict, description="Shipments by id.")
    waybills: Dict[str, AirWaybill] = Field(default_factory=dict, description="AWBs by id.")
    dangerous_goods: Dict[str, DangerousGoods] = Field(default_factory=dict, description="DG records by id.")
    ulds: Dict[str, Uld] = Field(default_factory=dict, description="ULDs by id.")
    milestones: Dict[str, CargoMilestone] = Field(default_factory=dict, description="Milestones by id.")
    claims: Dict[str, Claim] = Field(default_factory=dict, description="Claims by id.")
    # deterministic ID counters
    shipment_seq: int = Field(default=2, ge=0, description="Shipment id counter.")
    awb_seq: int = Field(default=100, ge=0, description="AWB serial counter.")
    booking_seq: int = Field(default=0, ge=0, description="Booking id counter.")
    dg_seq: int = Field(default=0, ge=0, description="DG id counter.")
    uld_seq: int = Field(default=0, ge=0, description="ULD id counter.")
    milestone_seq: int = Field(default=0, ge=0, description="Milestone id counter.")
    claim_seq: int = Field(default=0, ge=0, description="Claim id counter.")
    cp_seq: int = Field(default=4, ge=0, description="Counterparty id counter.")


DATABASE_SCHEMA = [
    PolicyWindows, DeskProfile, Counterparty, Flight, Booking, CargoLine,
    CargoShipment, RoutingLeg, AirWaybill, DangerousGoods, Uld,
    CargoMilestone, Claim, AirportTotals, MainModel,
]


def _validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Authoring invariant checks (narrow, domain-specific)."""
    return None


class AirCargoForwardingDesk:
    """IATA air-cargo forwarder's export operations desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)
        self._seed_reference()

    # ------------------------------------------------------------------
    # Seeding
    # ------------------------------------------------------------------
    def _seed_reference(self):
        profile = self.config.profile
        today = _parse_dt(profile.today)
        # Seed airlines, airports, ground handlers, and a shipper/consignee; a supplied world keeps its own
        fresh = not self.config.counterparties
        if fresh and "cp_lh" not in self.config.counterparties:
            self.config.counterparties["cp_lh"] = Counterparty(
                counterparty_id="cp_lh", name="Lufthansa Cargo", role="airline",
                iata_code="LH", awb_prefix="020", city_airport="FRA", status="active")
        if fresh and "cp_lx" not in self.config.counterparties:
            self.config.counterparties["cp_lx"] = Counterparty(
                counterparty_id="cp_lx", name="Swiss WorldCargo", role="airline",
                iata_code="LX", awb_prefix="724", city_airport="ZRH", status="active")
        if fresh and "cp_shipper_1" not in self.config.counterparties:
            self.config.counterparties["cp_shipper_1"] = Counterparty(
                counterparty_id="cp_shipper_1", name="Acme Corp", role="shipper",
                city_airport="JFK", status="active",
                created_at="2026-05-01T08:00:00Z")
        if fresh and "cp_consignee_1" not in self.config.counterparties:
            self.config.counterparties["cp_consignee_1"] = Counterparty(
                counterparty_id="cp_consignee_1", name="Acme Retail GmbH", role="consignee",
                city_airport="FRA", status="active",
                created_at="2026-05-01T08:00:00Z")
        if fresh and "cp_handler_1" not in self.config.counterparties:
            self.config.counterparties["cp_handler_1"] = Counterparty(
                counterparty_id="cp_handler_1", name="Frankfurt Cargo Services", role="ground_handler",
                city_airport="FRA", status="active",
                created_at="2026-05-01T08:00:00Z")

        # Seed one flight per origin route on the reference schedule.
        if not self.config.flights:
            base_cut_h = profile.policy_windows.cargo_receipt_cutoff_hours
            base_book_h = profile.policy_windows.booking_cutoff_hours
            schedule = [
                ("flt_77", "cp_lx", "LX 0017", "JFK", "FRA", "2026-05-16T08:00:00Z", "2026-05-16T20:30:00Z", 102400.0),
                ("flt_78", "cp_lh", "LH 0401", "JFK", "FRA", "2026-05-17T12:00:00Z", "2026-05-17T23:00:00Z", 85000.0),
                ("flt_79", "cp_lh", "LH 0405", "ORD", "FRA", "2026-05-17T15:00:00Z", "2026-05-17T22:00:00Z", 78000.0),
                ("flt_80", "cp_lx", "LX 0090", "LAX", "LHR", "2026-05-18T06:00:00Z", "2026-05-18T18:00:00Z", 60000.0),
            ]
            for fid, aid, fnum, org, dst, std, sta, cap in schedule:
                std_dt = _parse_dt(std)
                cutoff_dt = std_dt - timedelta(hours=base_cut_h)
                book_dt = std_dt - timedelta(hours=base_book_h)
                self.config.flights[fid] = Flight(
                    flight_id=fid, airline_id=aid, flight_number=fnum,
                    origin_airport=org, destination_airport=dst,
                    std=std, sta=sta, aircraft_type="B747-8F",
                    capacity_kg=cap, booking_deadline=_fmt(book_dt),
                    cargo_receipt_cutoff=_fmt(cutoff_dt), status="scheduled")

        # Seed a realistic fixture shipment + house AWB + master for demonstration.
        if not self.config.shipments:
            shp = CargoShipment(
                shipment_id="shp_1a2b3c", shipper_id="cp_shipper_1",
                consignee_id="cp_consignee_1", commodity="ELECTRONICS",
                total_pieces=12, gross_weight_kg=1520.0, volume_cbm=4.8,
                chargeable_weight_kg=1760.0, incoterm="FCA",
                freight_terms="prepaid", status="awb_issued",
                cargo_lines=[CargoLine(
                    line_id="ln_01", shipment_id="shp_1a2b3c", description="LAPTOPS",
                    hs_code="847130", units=200, gross_weight_kg=1500.0,
                    volume_cbm=4.5, value_usd=120000.0)])
            self.config.shipments["shp_1a2b3c"] = shp

            # Master MAWB (consolidation)
            master = AirWaybill(
                awb_id="awb_m_1", awb_number="020-57684123", awb_type="master",
                master_awb_id=None, shipment_id="shp_1a2b3c",
                issuing_carrier_id="cp_lh", origin_airport="JFK",
                destination_airport="FRA", pieces=12, gross_weight_kg=1520.0,
                chargeable_weight_kg=1760.0, rate_class="Q", rate_charge=3.85,
                weight_charge_usd=6776.0, valuation_charge_usd=0.0,
                other_charges_usd=214.5, total_charge_usd=6990.5,
                freight_terms="prepaid", handling_information="KEEP DRY / NOTIFY CONSIGNEE BLDG 402",
                dg_flag=False, status="accepted_by_carrier",
                messages_sent=["FWB"], issued_at="2026-05-14T09:00:00Z")
            self.config.waybills["awb_m_1"] = master

            house = AirWaybill(
                awb_id="awb_9f3a2", awb_number="981-84219365", awb_type="house",
                master_awb_id="awb_m_1", shipment_id="shp_1a2b3c",
                issuing_carrier_id="cp_lh", origin_airport="JFK",
                destination_airport="FRA",
                routing=[RoutingLeg(carrier_code="020", first="JFK", second="CDG", third="FRA")],
                pieces=12, gross_weight_kg=1520.0, chargeable_weight_kg=1760.0,
                rate_class="Q", rate_charge=3.85, weight_charge_usd=6776.0,
                valuation_charge_usd=0.0, other_charges_usd=214.5,
                total_charge_usd=6990.5, freight_terms="prepaid",
                handling_information="KEEP DRY / NOTIFY CONSIGNEE BLDG 402",
                dg_flag=False, status="issued", messages_sent=["FWB"],
                issued_at="2026-05-14T09:30:00Z")
            self.config.waybills["awb_9f3a2"] = house

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _now(self) -> str:
        return self.config.current_time

    def _next_id(self, prefix: str, counter_attr: str) -> str:
        idx = getattr(self.config, counter_attr)
        setattr(self.config, counter_attr, idx + 1)
        return f"{prefix}{idx}"

    def _serial_exists(self, serial: int) -> bool:
        for awb in self.config.waybills.values():
            if awb.awb_number.endswith(f"-{serial}"):
                return True
        return False

    def _next_awb_serial(self) -> int:
        s = self.config.awb_seq
        while self._serial_exists(s):
            s += 1
        self.config.awb_seq = s + 1
        return s

    def _get_shipment(self, shipment_id: str) -> Optional[CargoShipment]:
        return self.config.shipments.get(shipment_id)

    def _get_awb(self, awb_id: str) -> Optional[AirWaybill]:
        return self.config.waybills.get(awb_id)

    def _get_cp(self, cp_id: str) -> Optional[Counterparty]:
        return self.config.counterparties.get(cp_id)

    def _err(self, code: str, message: str, detail: Optional[dict] = None, suggestion: Optional[str] = None) -> dict:
        body = {"error": {"code": code, "message": message}}
        if detail is not None:
            body["error"]["detail"] = detail
        if suggestion is not None:
            body["error"]["suggestion"] = suggestion
        return body

    def _business_days_ahead(self, dt: datetime, days: int) -> datetime:
        """Add calendar days, skipping weekend days and configured holidays."""
        holidays = set(self.config.profile.holiday_calendar)
        count = 0
        cur = dt
        while count < days:
            cur += timedelta(days=1)
            date_key = cur.strftime("%Y-%m-%d")
            if cur.weekday() >= 5 or date_key in holidays:
                continue
            count += 1
        return cur

    def _due_after(self, basis: str, days: int) -> str:
        """Derive an Art. 31 / response deadline in calendar days from its basis.

        The policy windows (notice_damage_days, notice_delay_days,
        claim_response_days) are calendar-day counts, so weekends and holidays
        are not skipped here.
        """
        dt = _parse_dt(basis)
        if dt is None:
            return basis
        return _fmt(dt + timedelta(days=days))

    def _action_deadline(self, arrival_basis: str) -> str:
        dt = _parse_dt(arrival_basis)
        return _fmt(dt + timedelta(days=365 * 2))

    def _hours_remaining(self, due_at: str) -> float:
        now = _parse_dt(self.config.current_time)
        due = _parse_dt(due_at)
        if now is None or due is None:
            return 0.0
        return round((due - now).total_seconds() / 3600.0, 1)

    def _deadline_status(self, due_at: str) -> str:
        hrs = self._hours_remaining(due_at)
        if hrs <= 0:
            return "overdue"
        if hrs <= 24:
            return "due"
        return "open"

    def _next_deadline_for_awb(self, awb_id: str) -> Optional[dict]:
        """Derive the next datable obligation for an AWB from its bookings."""
        bookings = [b for b in self.config.bookings.values()
                    if b.awb_id == awb_id and b.booking_status not in ("rejected",)]
        if not bookings:
            return None
        booking = sorted(bookings, key=lambda b: b.booking_id)[0]
        flight = self.config.flights.get(booking.flight_id)
        if not flight:
            return None
        return {
            "kind": "cargo_receipt_cutoff",
            "due_at": flight.cargo_receipt_cutoff,
            "hours_remaining": self._hours_remaining(flight.cargo_receipt_cutoff),
        }

    def _flight_for_awb(self, awb_id: str) -> Optional[Flight]:
        for b in self.config.bookings.values():
            if b.awb_id == awb_id:
                return self.config.flights.get(b.flight_id)
        return None

    def _delivery_milestone(self, awb_id: str) -> Optional[CargoMilestone]:
        for m in self.config.milestones.values():
            if m.awb_id == awb_id and m.event_code == "DLV":
                return m
        return None

    def _latest_delivery_milestone(self, awb_id: str) -> Optional[CargoMilestone]:
        """Return the most recent DLV milestone for an AWB (deterministic order)."""
        dlvs = sorted([m for m in self.config.milestones.values()
                       if m.awb_id == awb_id and m.event_code == "DLV"],
                      key=lambda m: (m.event_datetime, m.milestone_id))
        return dlvs[-1] if dlvs else None

    def _last_milestone(self, awb_id: str) -> Optional[CargoMilestone]:
        ms = sorted([m for m in self.config.milestones.values() if m.awb_id == awb_id],
                    key=lambda m: m.event_datetime)
        return ms[-1] if ms else None

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------
    @tool
    def get_desk_profile(self) -> dict:
        """Return desk identity, policy windows, holiday calendar, and today.

        Args:
            None.

        Returns:
            Dictionary with the desk profile.
        """
        p = self.config.profile
        return {"data": {
            "desk_id": p.desk_id,
            "forwarder_name": p.forwarder_name,
            "iata_cargo_agent_code": p.iata_cargo_agent_code,
            "cass_house_prefix": p.cass_house_prefix,
            "base_currency": p.base_currency,
            "daily_sdr_rate_usd": p.daily_sdr_rate_usd,
            "policy_windows": p.policy_windows.model_dump(),
            "today": p.today,
            "holiday_calendar": p.holiday_calendar,
        }}

    @tool
    def get_reference_data(self, table: str, query: str = "", limit: int = 25) -> dict:
        """Search a shipped reference table.

        Args:
            table: Reference table name (airlines, airports, ...).
            query: Case-insensitive substring filter.
            limit: Max rows to return.

        Returns:
            Matching reference rows.
        """
        if table not in REFERENCE_TABLES:
            return self._err("UNKNOWN_TABLE", "Reference table not found.", {"table": table})
        q = query.strip().lower()
        rows = REFERENCE_TABLES[table]
        if q:
            rows = [r for r in rows if q in str(r).lower()]
        rows = rows[:limit]
        return {"data": rows, "total": len(rows), "limit": limit}

    @tool
    def create_counterparty(
            self, name: str, role: str, iata_code: Optional[str] = None,
            awb_prefix: Optional[str] = None, city_airport: Optional[str] = None,
            address: Optional[str] = None, contact: Optional[str] = None,
            carrier_liability_opted_out: bool = False) -> dict:
        """Onboard a shipper, consignee, notify party, airline, or ground handler.

        Args:
            name: Legal name.
            role: shipper / consignee / notify / airline / ground_handler.
            iata_code: Two-letter code when role=airline.
            awb_prefix: 3-digit AWB prefix when role=airline.
            city_airport: Principal IATA airport.
            address: Address.
            contact: Contact person/phone.
            carrier_liability_opted_out: SDR disclaimer on file.

        Returns:
            The created counterparty record.
        """
        if role not in ROLES:
            return self._err("INVALID_ROLE", "Unsupported counterparty role.", {"role": role})
        if role == "airline":
            if not iata_code:
                return self._err("INVALID_AIRLINE", "iata_code is required for airline role.")
            if not awb_prefix:
                return self._err("INVALID_AIRLINE", "awb_prefix is required for airline role.")
            matches = [a for a in REFERENCE_TABLES["airlines"]
                       if a["code"] == iata_code and a["awb_prefix"] == awb_prefix]
            if not matches:
                return self._err("INVALID_AIRLINE", "IATA code/prefix not in reference data.",
                                 {"iata_code": iata_code, "awb_prefix": awb_prefix})
        if city_airport and city_airport not in AIRPORTS:
            return self._err("INVALID_AIRPORT", "Airport not in reference data.", {"airport": city_airport})

        cp_id = self._next_id("cp_", "cp_seq")
        self.config.counterparties[cp_id] = Counterparty(
            counterparty_id=cp_id, name=name, role=role,
            iata_code=iata_code, awb_prefix=awb_prefix, city_airport=city_airport,
            address=address, contact=contact,
            carrier_liability_opted_out=carrier_liability_opted_out,
            status="active", created_at=self._now())
        return {"data": self._cp_summary(self.config.counterparties[cp_id])}

    def _cp_summary(self, cp: Counterparty) -> dict:
        d = cp.model_dump()
        for k in ("address", "contact", "carrier_liability_opted_out", "created_at"):
            if k in d and d[k] is None:
                pass
        return d

    @tool
    def list_counterparties(self, role: Optional[str] = None, status: Optional[str] = None,
                            limit: int = 25, offset: int = 0) -> dict:
        """List onboarded parties filtered by role and status.

        Args:
            role: Filter by role; null returns all.
            status: Filter by status; null returns all.
            limit: Max rows.
            offset: Pagination offset.

        Returns:
            Matching counterparty records.
        """
        rows = list(self.config.counterparties.values())
        if role:
            rows = [r for r in rows if r.role == role]
        if status:
            rows = [r for r in rows if r.status == status]
        rows = sorted(rows, key=lambda r: r.counterparty_id)
        total = len(rows)
        rows = rows[offset:offset + limit]
        return {"data": [r.model_dump() for r in rows], "total": total, "limit": limit}

    @tool
    def get_counterparty(self, counterparty_id: str) -> dict:
        """Read one counterparty record.

        Args:
            counterparty_id: Counterparty id.

        Returns:
            The named counterparty record.
        """
        cp = self._get_cp(counterparty_id)
        if cp is None:
            return self._err("NOT_FOUND", "Counterparty not found.", {"counterparty_id": counterparty_id})
        return {"data": cp.model_dump()}

    @tool
    def list_carrier_flights(self, origin_airport: Optional[str] = None,
                             destination_airport: Optional[str] = None,
                             status: str = "scheduled") -> dict:
        """Discover the airline schedule with capacity and cut-offs.

        Args:
            origin_airport: IATA origin filter.
            destination_airport: IATA destination filter.
            status: scheduled / departed / arrived / cancelled.

        Returns:
            Matching flight projections.
        """
        rows = list(self.config.flights.values())
        if origin_airport:
            rows = [r for r in rows if r.origin_airport == origin_airport]
        if destination_airport:
            rows = [r for r in rows if r.destination_airport == destination_airport]
        if status:
            rows = [r for r in rows if r.status == status]
        rows = sorted(rows, key=lambda r: r.flight_id)
        return {"data": [r.model_dump() for r in rows], "total": len(rows), "limit": 25}

    @tool
    def get_carrier_flight(self, flight_id: str) -> dict:
        """Read one flight record.

        Args:
            flight_id: Flight id.

        Returns:
            The named flight record.
        """
        flt = self.config.flights.get(flight_id)
        if flt is None:
            return self._err("NOT_FOUND", "Flight not found.", {"flight_id": flight_id})
        return {"data": flt.model_dump()}

    @tool
    def create_shipment(
            self, shipper_id: str, consignee_id: str, notify_id: Optional[str] = None,
            commodity: str = "", total_pieces: int = 0, gross_weight_kg: float = 0.0,
            volume_cbm: float = 0.0, incoterm: str = "FCA",
            freight_terms: str = "prepaid", declared_value_carriage: str = "NVD",
            declared_value_customs_usd: Optional[float] = None,
            dg_flag: bool = False) -> dict:
        """Open a cargo job folder.

        Args:
            shipper_id: Counterparty id of shipper.
            consignee_id: Counterparty id of consignee.
            notify_id: Counterparty id of notify party (optional).
            commodity: Generic description.
            total_pieces: Piece count > 0.
            gross_weight_kg: Gross weight > 0.
            volume_cbm: Volume in m3 >= 0.
            incoterm: EXW/FCA/FOB/CIF/CIP/DPU/DAP/DDP.
            freight_terms: prepaid / collect.
            declared_value_carriage: NVD or SVD with amount.
            declared_value_customs_usd: Customs value.
            dg_flag: Whether DG declaration attaches.

        Returns:
            The created shipment.
        """
        for pid, label in ((shipper_id, "shipper_id"), (consignee_id, "consignee_id")):
            cp = self._get_cp(pid)
            if cp is None or cp.status != "active":
                return self._err("INVALID_PARTY", "Counterparty not found or suspended.", {"counterparty_id": pid})
        if notify_id:
            cp = self._get_cp(notify_id)
            if cp is None or cp.status != "active":
                return self._err("INVALID_PARTY", "Counterparty not found or suspended.", {"counterparty_id": notify_id})
        if incoterm not in INCOTERMS:
            return self._err("INVALID_INCOTERM", "Unsupported Incoterm.", {"incoterm": incoterm})
        if freight_terms not in ("prepaid", "collect"):
            return self._err("INVALID_FREIGHT_TERMS", "freight_terms must be prepaid or collect.",
                             {"freight_terms": freight_terms})
        if total_pieces <= 0 or gross_weight_kg <= 0:
            return self._err("INVALID_WEIGHT", "total_pieces and gross_weight_kg must be > 0.")
        if volume_cbm < 0:
            return self._err("INVALID_VOLUME", "volume_cbm must be >= 0.")
        if declared_value_customs_usd is not None and declared_value_customs_usd < 0:
            return self._err("INVALID_VALUE", "declared_value_customs_usd must be >= 0.")
        chargeable = max(gross_weight_kg, volume_cbm * 167.0)
        shp_id = self._next_id("shp_", "shipment_seq")
        self.config.shipments[shp_id] = CargoShipment(
            shipment_id=shp_id, shipper_id=shipper_id, consignee_id=consignee_id,
            notify_id=notify_id, commodity=commodity, total_pieces=total_pieces,
            gross_weight_kg=gross_weight_kg, volume_cbm=volume_cbm,
            chargeable_weight_kg=round(chargeable, 2), incoterm=incoterm,
            freight_terms=freight_terms, declared_value_carriage=declared_value_carriage,
            declared_value_customs_usd=declared_value_customs_usd, dg_flag=dg_flag)
        return {"data": self._shipment_summary(self.config.shipments[shp_id])}

    def _shipment_summary(self, shp: CargoShipment) -> dict:
        return {
            "shipment_id": shp.shipment_id, "shipper_id": shp.shipper_id,
            "consignee_id": shp.consignee_id, "notify_id": shp.notify_id,
            "commodity": shp.commodity, "total_pieces": shp.total_pieces,
            "gross_weight_kg": shp.gross_weight_kg, "volume_cbm": shp.volume_cbm,
            "chargeable_weight_kg": shp.chargeable_weight_kg, "incoterm": shp.incoterm,
            "freight_terms": shp.freight_terms, "dg_flag": shp.dg_flag, "status": shp.status,
            "cargo_line_ids": [c.line_id for c in shp.cargo_lines],
        }

    def _get_cargo_line(self, line_id: str) -> Optional[Tuple[CargoShipment, CargoLine]]:
        """Look up a cargo line and its owning shipment by line id."""
        for sid in sorted(self.config.shipments.keys()):
            shp = self.config.shipments[sid]
            for line in shp.cargo_lines:
                if line.line_id == line_id:
                    return (shp, line)
        return None

    @tool
    def get_shipment(self, shipment_id: str) -> dict:
        """Read the job folder summary, including references to its cargo lines.

        Args:
            shipment_id: Shipment id.

        Returns:
            The named shipment summary with cargo_line_ids; resolve each id with
            get_cargo_line for the line's weights, units, and value.
        """
        shp = self._get_shipment(shipment_id)
        if shp is None:
            return self._err("NOT_FOUND", "Shipment not found.", {"shipment_id": shipment_id})
        return {"data": self._shipment_summary(shp)}

    @tool
    def get_cargo_line(self, line_id: str) -> dict:
        """Read one cargo line record by its line id.

        Args:
            line_id: Cargo line id, as returned in a shipment's cargo_line_ids.

        Returns:
            The named cargo line record, or a NOT_FOUND refusal.
        """
        found = self._get_cargo_line(line_id)
        if found is None:
            return self._err("NOT_FOUND", "Cargo line not found.", {"line_id": line_id})
        _shp, line = found
        return {"data": line.model_dump()}

    @tool
    def list_shipments(self, status: Optional[str] = None, origin_airport: Optional[str] = None,
                       limit: int = 25, offset: int = 0) -> dict:
        """Work queue across shipments by status and origin airport.

        Args:
            status: draft / awb_issued / booked / tendered / in_transit / delivered / closed / cancelled.
            origin_airport: IATA origin filter.
            limit: Max rows.
            offset: Pagination offset.

        Returns:
            Matching shipment summaries.
        """
        rows = list(self.config.shipments.values())
        if status:
            rows = [r for r in rows if r.status == status]
        if origin_airport:
            filtered = []
            for r in rows:
                awbs = [a for a in self.config.waybills.values() if a.shipment_id == r.shipment_id]
                if any(a.origin_airport == origin_airport for a in awbs):
                    filtered.append(r)
            rows = filtered
        rows = sorted(rows, key=lambda r: r.shipment_id)
        total = len(rows)
        rows = rows[offset:offset + limit]
        data = [{"shipment_id": r.shipment_id, "commodity": r.commodity, "status": r.status,
                 "chargeable_weight_kg": r.chargeable_weight_kg} for r in rows]
        return {"data": data, "total": total, "limit": limit}

    @tool
    def add_cargo_line(self, shipment_id: str, description: str, hs_code: str = "",
                       units: int = 0, gross_weight_kg: float = 0.0,
                       volume_cbm: float = 0.0, value_usd: float = 0.0) -> dict:
        """Append a commodity line to a draft shipment.

        Args:
            shipment_id: Owning shipment.
            description: Commodity description.
            hs_code: Harmonized System code.
            units: Unit count.
            gross_weight_kg: Line gross weight.
            volume_cbm: Line volume.
            value_usd: Line value.

        Returns:
            Updated shipment cargo_lines.
        """
        shp = self._get_shipment(shipment_id)
        if shp is None:
            return self._err("NOT_FOUND", "Shipment not found.", {"shipment_id": shipment_id})
        if shp.status != "draft":
            return self._err("SHIPMENT_NOT_DRAFT", "Lines can only be added to a draft shipment.",
                             {"shipment_id": shipment_id, "status": shp.status})
        if gross_weight_kg < 0 or volume_cbm < 0 or value_usd < 0 or units < 0:
            return self._err("INVALID_LINE", "Line quantities must be non-negative.")
        ln_id = f"ln_{len(shp.cargo_lines) + 1:02d}"
        shp.cargo_lines.append(CargoLine(
            line_id=ln_id, shipment_id=shipment_id, description=description,
            hs_code=hs_code, units=units, gross_weight_kg=gross_weight_kg,
            volume_cbm=volume_cbm, value_usd=value_usd))
        self.config.shipments[shipment_id] = shp
        return {"data": {"shipment_id": shipment_id,
                         "cargo_lines": [c.model_dump() for c in shp.cargo_lines]}}

    @tool
    def issue_air_waybill(
            self, awb_type: str = "house", shipment_id: Optional[str] = None,
            issuing_carrier_id: Optional[str] = None, master_awb_id: Optional[str] = None,
            origin_airport: Optional[str] = None, destination_airport: Optional[str] = None,
            routing: Optional[list] = None, rate_class: str = "Q",
            rate_charge: Optional[float] = None, valuation_charge_usd: float = 0.0,
            other_charges_usd: float = 0.0, freight_terms: str = "prepaid",
            handling_information: Optional[str] = None, awb_id: Optional[str] = None) -> dict:
        """Issue a house or master air waybill.

        Args:
            awb_type: house / master.
            shipment_id: Shipment to draw data from.
            issuing_carrier_id: Airline counterparty.
            master_awb_id: Holding MAWB id for house AWBs.
            origin_airport: IATA origin.
            destination_airport: IATA destination.
            routing: Array of {carrier_code, first, second, third}.
            rate_class: M / R / Q / C / S.
            rate_charge: Per-kg rate.
            valuation_charge_usd: Valuation charge.
            other_charges_usd: Other charges.
            freight_terms: prepaid / collect.
            handling_information: Handling notes.
            awb_id: When amending an existing AWB.

        Returns:
            The full AWB record.
        """
        if awb_type not in ("house", "master"):
            return self._err("INVALID_AWB_TYPE", "awb_type must be house or master.", {"awb_type": awb_type})
        if rate_class not in RATE_CLASSES:
            return self._err("INVALID_RATE_CLASS", "Unsupported rate class.", {"rate_class": rate_class})
        if freight_terms not in ("prepaid", "collect"):
            return self._err("INVALID_FREIGHT_TERMS", "freight_terms must be prepaid or collect.",
                             {"freight_terms": freight_terms})
        if valuation_charge_usd < 0:
            return self._err("INVALID_CHARGE", "valuation_charge_usd must be >= 0.")
        if other_charges_usd < 0:
            return self._err("INVALID_CHARGE", "other_charges_usd must be >= 0.")
        for leg in routing or []:
            if not isinstance(leg, dict):
                return self._err("INVALID_ROUTING", "routing entries must be objects.",
                                 {"routing": routing})

        # Amendment mode
        if awb_id is not None:
            existing = self._get_awb(awb_id)
            if existing is None:
                return self._err("NOT_FOUND", "AWB not found.", {"awb_id": awb_id})
            if existing.status not in ("issued", "draft"):
                return self._err("INVALID_STATE", "AWB must be issued or draft to amend.",
                                 {"awb_id": awb_id, "status": existing.status})
            # Update mutable fields (retain id, number, message trail)
            if rate_charge is not None:
                existing.rate_charge = rate_charge
            existing.rate_class = rate_class
            existing.valuation_charge_usd = valuation_charge_usd
            existing.other_charges_usd = other_charges_usd
            existing.freight_terms = freight_terms
            if handling_information is not None:
                existing.handling_information = handling_information
            existing.weight_charge_usd = round(existing.chargeable_weight_kg * existing.rate_charge, 2)
            existing.total_charge_usd = round(
                existing.weight_charge_usd + existing.valuation_charge_usd + existing.other_charges_usd, 2)
            return {"data": self._awb_detail(self._get_cp(existing.issuing_carrier_id), existing)}

        # Create mode
        if not shipment_id:
            return self._err("SHIPMENT_REQUIRED", "shipment_id is required to issue an AWB.")
        shp = self._get_shipment(shipment_id)
        if shp is None:
            return self._err("NOT_FOUND", "Shipment not found.", {"shipment_id": shipment_id})
        if shp.status != "draft":
            return self._err("SHIPMENT_NOT_DRAFT", "AWB can only be issued from a draft shipment.",
                             {"shipment_id": shipment_id, "status": shp.status})
        if not issuing_carrier_id:
            return self._err("CARRIER_REQUIRED", "issuing_carrier_id is required.")
        carrier = self._get_cp(issuing_carrier_id)
        if carrier is None or carrier.role != "airline":
            return self._err("INVALID_CARRIER", "issuing_carrier_id must be an active airline counterparty.")
        if carrier.status != "active":
            return self._err("INVALID_CARRIER", "Issuing carrier is not active.", {"counterparty_id": issuing_carrier_id})
        if not origin_airport or not destination_airport:
            return self._err("ROUTE_REQUIRED", "origin_airport and destination_airport are required.")
        if origin_airport not in AIRPORTS or destination_airport not in AIRPORTS:
            return self._err("INVALID_AIRPORT", "Airport not in reference data.")

        if awb_type == "house":
            if not master_awb_id:
                return self._err("MASTER_REQUIRED", "A house AWB requires a holding MAWB.")
            master = self._get_awb(master_awb_id)
            if master is None or master.awb_type != "master":
                return self._err("INVALID_MASTER", "master_awb_id must reference an existing master AWB.",
                                 {"master_awb_id": master_awb_id})
            prefix = self.config.profile.cass_house_prefix
        else:
            prefix = carrier.awb_prefix or "020"
            master_awb_id = None

        if rate_charge is None or rate_charge <= 0:
            # default rate by class
            rate_charge = {
                "M": 90.0, "R": 4.5, "Q": 3.85, "C": 5.2, "S": 6.0
            }.get(rate_class, 3.85)

        chargeable = shp.chargeable_weight_kg
        if rate_class == "M":
            # Minimum charge applies at/below the minimum (~45kg)
            rate_charge_eff = rate_charge
            weight_charge = rate_charge_eff
        else:
            weight_charge = chargeable * rate_charge

        total = weight_charge + valuation_charge_usd + other_charges_usd
        serial = self._next_awb_serial()
        awb_number = f"{prefix}-{serial}"
        awb_id_new = f"awb_{awb_number.replace('-', '_')}"
        # ensure unique id
        if awb_id_new in self.config.waybills:
            awb_id_new = f"awb_{serial}"
        ridx = awb_id_new
        while ridx in self.config.waybills:
            ridx = ridx + "_x"
        awb_id_new = ridx

        legs = []
        for leg in routing or []:
            legs.append(RoutingLeg(carrier_code=leg.get("carrier_code", carrier.awb_prefix or "020"),
                                   first=leg.get("first", origin_airport),
                                   second=leg.get("second", ""),
                                   third=leg.get("third", destination_airport)))

        waybill = AirWaybill(
            awb_id=awb_id_new, awb_number=awb_number, awb_type=awb_type,
            master_awb_id=master_awb_id, shipment_id=shipment_id,
            issuing_carrier_id=issuing_carrier_id, origin_airport=origin_airport,
            destination_airport=destination_airport, routing=legs,
            pieces=shp.total_pieces, gross_weight_kg=shp.gross_weight_kg,
            chargeable_weight_kg=round(chargeable, 2), rate_class=rate_class,
            rate_charge=rate_charge, weight_charge_usd=round(weight_charge, 2),
            valuation_charge_usd=valuation_charge_usd, other_charges_usd=other_charges_usd,
            total_charge_usd=round(total, 2), freight_terms=freight_terms,
            handling_information=handling_information or "", dg_flag=shp.dg_flag,
            status="issued", messages_sent=["FWB"], issued_at=self._now())
        self.config.waybills[awb_id_new] = waybill
        shp.status = "awb_issued"
        self.config.shipments[shipment_id] = shp
        return {"data": self._awb_detail(carrier, waybill)}

    def _awb_record(self, awb: AirWaybill) -> dict:
        """Read-only AWB projection: references the issuing carrier by id only."""
        return awb.model_dump()

    def _awb_detail(self, carrier: Optional[Counterparty], awb: AirWaybill) -> dict:
        detail = awb.model_dump()
        if carrier is not None:
            detail["issuing_carrier"] = {
                "counterparty_id": carrier.counterparty_id,
                "iata_code": carrier.iata_code,
                "awb_prefix": carrier.awb_prefix,
            }
        else:
            detail["issuing_carrier"] = {"counterparty_id": awb.issuing_carrier_id}
        return detail

    @tool
    def get_air_waybill(self, awb_id: str) -> dict:
        """Read one AWB with routing, charges, and status.

        Args:
            awb_id: AWB id.

        Returns:
            The named AWB record. The issuing carrier is referenced only by
            issuing_carrier_id; resolve it with get_counterparty(counterparty_id)
            for the carrier's name, iata_code, and awb_prefix.
        """
        awb = self._get_awb(awb_id)
        if awb is None:
            return self._err("NOT_FOUND", "AWB not found.", {"awb_id": awb_id})
        return {"data": self._awb_record(awb)}

    @tool
    def list_air_waybills(self, awb_type: Optional[str] = None, status: Optional[str] = None,
                          origin_airport: Optional[str] = None, destination_airport: Optional[str] = None,
                          limit: int = 25, offset: int = 0) -> dict:
        """List AWB summaries with next derived deadline.

        Args:
            awb_type: house / master.
            status: AWB status filter.
            origin_airport: IATA origin filter.
            destination_airport: IATA destination filter.
            limit: Max rows.
            offset: Pagination offset.

        Returns:
            Matching AWB summaries.
        """
        rows = list(self.config.waybills.values())
        if awb_type:
            rows = [r for r in rows if r.awb_type == awb_type]
        if status:
            rows = [r for r in rows if r.status == status]
        if origin_airport:
            rows = [r for r in rows if r.origin_airport == origin_airport]
        if destination_airport:
            rows = [r for r in rows if r.destination_airport == destination_airport]
        rows = sorted(rows, key=lambda r: r.awb_id)
        total = len(rows)
        rows = rows[offset:offset + limit]
        data = []
        for r in rows:
            item = {
                "awb_id": r.awb_id, "awb_number": r.awb_number, "awb_type": r.awb_type,
                "status": r.status, "origin_airport": r.origin_airport,
                "destination_airport": r.destination_airport, "pieces": r.pieces,
                "total_charge_usd": r.total_charge_usd,
                "next_deadline": self._next_deadline_for_awb(r.awb_id),
            }
            data.append(item)
        return {"data": data, "total": total, "limit": limit}

    @tool
    def create_booking(self, awb_id: str, flight_id: str,
                       chargeable_weight_kg: Optional[float] = None) -> dict:
        """Request space for an issued AWB on a scheduled flight.

        Args:
            awb_id: AWB id.
            flight_id: Flight id.
            chargeable_weight_kg: Space to allocate; default AWB chargeable weight.

        Returns:
            The created booking with cutoff_met.
        """
        awb = self._get_awb(awb_id)
        if awb is None:
            return self._err("NOT_FOUND", "AWB not found.", {"awb_id": awb_id})
        if awb.status != "issued":
            return self._err("AWB_NOT_ISSUED", "Only issued AWBs can be booked.",
                             {"awb_id": awb_id, "status": awb.status})
        flight = self.config.flights.get(flight_id)
        if flight is None:
            return self._err("NOT_FOUND", "Flight not found.", {"flight_id": flight_id})
        if flight.status != "scheduled":
            return self._err("FLIGHT_NOT_AVAILABLE", "Flight is not scheduled.",
                             {"flight_id": flight_id, "status": flight.status})

        # Existing confirmed/rejected bookings for this AWB allowed on new flight.
        for b in self.config.bookings.values():
            if b.awb_id == awb_id and b.flight_id == flight_id and b.booking_status in ("requested", "confirmed"):
                return self._err("DUPLICATE_BOOKING", "AWB already booked on this flight.",
                                 {"awb_id": awb_id, "flight_id": flight_id})

        wt = chargeable_weight_kg if chargeable_weight_kg is not None else awb.chargeable_weight_kg
        if wt <= 0:
            return self._err("INVALID_WEIGHT", "chargeable_weight_kg must be > 0.")
        if wt > flight.capacity_kg:
            return self._err("CAPACITY_EXCEEDED", "Requested weight exceeds remaining capacity.",
                             {"flight_id": flight_id, "capacity_kg": flight.capacity_kg,
                              "requested_kg": wt})
        # Cut-off check
        now = _parse_dt(self.config.current_time)
        cutoff = _parse_dt(flight.cargo_receipt_cutoff)
        if now > cutoff:
            return self._err("CUTOFF_PASSED", f"Cargo acceptance for flight {flight.flight_number} has closed.",
                             {"flight_id": flight_id, "std": flight.std,
                              "cargo_receipt_cutoff": flight.cargo_receipt_cutoff,
                              "today": self.config.current_time},
                             suggestion="Book on a later flight or request a carrier acceptance waiver.")
        cutoff_met = now <= cutoff
        bk_id = self._next_id("bk_", "booking_seq")
        # Avoid duplicate booking id
        while bk_id in self.config.bookings:
            bk_id = self._next_id("bk_", "booking_seq")
        # Reserve capacity on the flight while the request is outstanding.
        flight.capacity_kg = round(flight.capacity_kg - wt, 2)
        self.config.flights[flight_id] = flight
        self.config.bookings[bk_id] = Booking(
            booking_id=bk_id, awb_id=awb_id, flight_id=flight_id,
            chargeable_weight_kg=wt, booking_status="requested",
            cutoff_met=cutoff_met)
        return {"data": self.config.bookings[bk_id].model_dump()}

    @tool
    def confirm_booking(self, booking_id: str, decision: str) -> dict:
        """Record the carrier's decision on a requested booking.

        Args:
            booking_id: Booking id.
            decision: confirmed / standby / rejected.

        Returns:
            The updated booking.
        """
        if decision not in ("confirmed", "standby", "rejected"):
            return self._err("INVALID_DECISION", "decision must be confirmed, standby, or rejected.",
                             {"decision": decision})
        booking = self.config.bookings.get(booking_id)
        if booking is None:
            return self._err("NOT_FOUND", "Booking not found.", {"booking_id": booking_id})
        if booking.booking_status != "requested":
            return self._err("INVALID_STATE", "Booking is not in requested state.",
                             {"booking_id": booking_id, "booking_status": booking.booking_status})
        flight = self.config.flights.get(booking.flight_id)
        if decision == "confirmed":
            booking.booking_status = "confirmed"
            booking.confirmed_at = self._now()
        elif decision == "rejected":
            booking.booking_status = "rejected"
            if flight:
                flight.capacity_kg = round(flight.capacity_kg + booking.chargeable_weight_kg, 2)
        else:
            booking.booking_status = "standby"
        self.config.bookings[booking_id] = booking
        if flight:
            self.config.flights[flight.flight_id] = flight
        return {"data": booking.model_dump()}

    @tool
    def add_dangerous_goods(
            self, awb_id: str, un_number: str, proper_shipping_name: str = "",
            dg_class: int = 0, subsidiary_risk: Optional[str] = None,
            packing_group: str = "II", net_qty_kg: float = 0.0,
            packaging_type: str = "FIB", limited_quantity_flag: bool = False) -> dict:
        """Attach an IATA DGR declaration to a DG-flagged AWB.

        Args:
            awb_id: Owning AWB.
            un_number: e.g. UN 3481.
            proper_shipping_name: Proper shipping name.
            dg_class: 1..9.
            subsidiary_risk: Subsidiary risk class.
            packing_group: I / II / III.
            net_qty_kg: Net quantity.
            packaging_type: Packaging type.
            limited_quantity_flag: LQ indication.

        Returns:
            The DG record with carrier acceptance.
        """
        awb = self._get_awb(awb_id)
        if awb is None:
            return self._err("NOT_FOUND", "AWB not found.", {"awb_id": awb_id})
        if awb.status in ("closed", "cancelled"):
            return self._err("AWB_CLOSED", "DG cannot be declared on a closed AWB.",
                             {"awb_id": awb_id, "status": awb.status})

        un = next((u for u in UN_NUMBERS if u["un_number"] == un_number), None)
        violations = []
        if un is None:
            violations.append(f"{un_number} not in DGR reference data.")
        if not 1 <= dg_class <= 9:
            violations.append("dg_class must be 1-9.")
        elif un is not None and un["class"] != dg_class:
            violations.append(f"{un_number} requires DG class {un['class']}, got {dg_class}.")
        if packing_group not in ("I", "II", "III"):
            violations.append("packing_group must be I, II, or III.")
        else:
            pg_map = {"I": 1, "II": 2, "III": 3}
            if un is not None and un.get("pg") is not None and pg_map[packing_group] < pg_map[un["pg"]]:
                violations.append(f"{un_number} requires PG {un['pg']} packaging.")
        if net_qty_kg < 0:
            violations.append("net_qty_kg must be non-negative.")
        elif net_qty_kg > 100:
            violations.append("net qty exceeds single-package limit.")
        if not packaging_type:
            violations.append("packaging_type is required.")
        if violations:
            return self._err("DGR_VIOLATION", "DGR packing/labelling/quantity rules not met.",
                             {"awb_id": awb_id, "violations": violations})

        dg_id = self._next_id("dg_", "dg_seq")
        while dg_id in self.config.dangerous_goods:
            dg_id = self._next_id("dg_", "dg_seq")

        dg = DangerousGoods(
            dg_id=dg_id, awb_id=awb_id, un_number=un_number,
            proper_shipping_name=proper_shipping_name or (un["name"] if un else ""),
            dg_class=dg_class, subsidiary_risk=subsidiary_risk, packing_group=packing_group,
            net_qty_kg=net_qty_kg, packaging_type=packaging_type,
            declared=True, carrier_acceptance="accepted",
            limited_quantity_flag=limited_quantity_flag, checked_rules=True)
        self.config.dangerous_goods[dg_id] = dg
        awb.dg_flag = True
        self.config.waybills[awb_id] = awb
        return {"data": dg.model_dump()}

    @tool
    def create_uld(self, awb_id: str, uld_code: str, uld_serial: str,
                   pieces: int, gross_weight_kg: float, tare_kg: float) -> dict:
        """Record a ULD build-up for an AWB.

        Args:
            awb_id: Owning AWB.
            uld_code: e.g. PMC.
            uld_serial: Serial number.
            pieces: Pieces loaded.
            gross_weight_kg: Loaded gross.
            tare_kg: ULD tare.

        Returns:
            The created ULD record.
        """
        awb = self._get_awb(awb_id)
        if awb is None:
            return self._err("NOT_FOUND", "AWB not found.", {"awb_id": awb_id})
        uld_ref = next((u for u in ULD_CODES if u["code"] == uld_code), None)
        if uld_ref is None:
            return self._err("UNKNOWN_ULD_CODE", "ULD code not in reference data.", {"uld_code": uld_code})
        if pieces < 0 or pieces > awb.pieces:
            return self._err("ULD_PIECES_EXCEEDED", "Pieces on ULD exceed AWB pieces.",
                             {"pieces": pieces, "awb_pieces": awb.pieces})
        if gross_weight_kg < 0 or tare_kg < 0:
            return self._err("INVALID_WEIGHT", "Weights must be non-negative.")
        uld_id = self._next_id("uld_", "uld_seq")
        while uld_id in self.config.ulds:
            uld_id = self._next_id("uld_", "uld_seq")
        self.config.ulds[uld_id] = Uld(
            uld_id=uld_id, uld_code=uld_code, uld_serial=uld_serial, awb_id=awb_id,
            pieces=pieces, gross_weight_kg=gross_weight_kg, tare_kg=tare_kg,
            built_at=self._now())
        return {"data": self.config.ulds[uld_id].model_dump()}

    @tool
    def record_cargo_milestone(self, awb_id: str, event_code: str, airport: str,
                               event_datetime: Optional[str] = None) -> dict:
        """Append an FSU tracking milestone in Cargo-IMP order.

        Args:
            awb_id: Owning AWB.
            event_code: RCS/DEP/ARR/RCF/DLV.
            airport: IATA airport of event.
            event_datetime: Event timestamp; must be after prior milestone and <= now.

        Returns:
            The created milestone.
        """
        if event_code not in FSU_CODES:
            return self._err("INVALID_EVENT_CODE", "Unknown FSU event code.", {"event_code": event_code})
        awb = self._get_awb(awb_id)
        if awb is None:
            return self._err("NOT_FOUND", "AWB not found.", {"awb_id": awb_id})

        order = ["RCS", "DEP", "ARR", "RCF", "DLV"]
        last = self._last_milestone(awb_id)
        last_code = last.event_code if last else None
        if event_code == "RCS":
            if last_code is not None:
                return self._err("MILESTONE_OUT_OF_ORDER", "RCS must be the first milestone.",
                                 {"awb_id": awb_id, "last_event": last_code, "attempted": "RCS"})
        else:
            if last_code is None:
                return self._err("MILESTONE_OUT_OF_ORDER", "FSU sequence requires RCS first.",
                                 {"awb_id": awb_id, "last_event": None, "attempted": event_code})
            if last_code not in order:
                return self._err("MILESTONE_OUT_OF_ORDER", "FSU sequence incomplete after terminal event.",
                                 {"awb_id": awb_id, "last_event": last_code, "attempted": event_code})
            idx = order.index(last_code)
            if idx + 1 >= len(order):
                return self._err("MILESTONE_OUT_OF_ORDER", "FSU sequence complete after DLV; no further events.",
                                 {"awb_id": awb_id, "last_event": last_code, "attempted": event_code})
            expected = order[idx + 1]
            if event_code != expected:
                return self._err("MILESTONE_OUT_OF_ORDER",
                                 f"FSU sequence requires {expected} before {event_code}.",
                                 {"awb_id": awb_id, "last_event": last_code, "attempted": event_code})

        # RCS tender gating
        if event_code == "RCS":
            gate = self._rcs_gate(awb)
            if gate is not None:
                return gate

        evt_dt = _parse_dt(event_datetime) if event_datetime else _parse_dt(self.config.current_time)
        now_dt = _parse_dt(self.config.current_time)
        if evt_dt is None:
            return self._err("INVALID_DATETIME", "event_datetime is not a valid timestamp.")
        if evt_dt > now_dt:
            return self._err("INVALID_DATETIME", "event_datetime cannot be in the future.",
                             {"event_datetime": event_datetime, "now": self._now()})
        if last is not None and evt_dt < _parse_dt(last.event_datetime):
            return self._err("INVALID_DATETIME", "event_datetime must be after prior milestone.",
                             {"event_datetime": event_datetime, "last_event": last.event_datetime})

        ms_id = self._next_id("ms_", "milestone_seq")
        while ms_id in self.config.milestones:
            ms_id = self._next_id("ms_", "milestone_seq")
        milestone = CargoMilestone(
            milestone_id=ms_id, awb_id=awb_id, airport=airport, event_code=event_code,
            event_datetime=_fmt(evt_dt), recorded_at=self._now())
        self.config.milestones[ms_id] = milestone
        if "FSU" not in awb.messages_sent:
            awb.messages_sent.append("FSU")
        self.config.waybills[awb_id] = awb

        # Status transitions
        if event_code == "RCS":
            awb.status = "accepted_by_carrier"
            self.config.waybills[awb_id] = awb
            shp = self._get_shipment(awb.shipment_id)
            if shp and shp.status in ("awb_issued", "booked"):
                shp.status = "tendered"
                self.config.shipments[awb.shipment_id] = shp
        elif event_code == "DEP":
            awb.status = "in_transit"
            self.config.waybills[awb_id] = awb
            shp = self._get_shipment(awb.shipment_id)
            if shp:
                shp.status = "in_transit"
                self.config.shipments[awb.shipment_id] = shp
        elif event_code == "ARR":
            awb.status = "in_transit"
            self.config.waybills[awb_id] = awb
        elif event_code == "RCF":
            awb.status = "in_transit"
            self.config.waybills[awb_id] = awb
        elif event_code == "DLV":
            awb.status = "in_transit"
            self.config.waybills[awb_id] = awb

        return {"data": milestone.model_dump()}

    def _rcs_gate(self, awb: AirWaybill) -> Optional[dict]:
        """Gate checks for the RCS tender milestone. Returns a refusal dict or None."""
        # Booking confirmed
        booking = None
        for b in self.config.bookings.values():
            if b.awb_id == awb.awb_id and b.booking_status in ("confirmed", "standby"):
                booking = b
                break
        if booking is None or booking.booking_status != "confirmed":
            return self._err("BOOKING_NOT_CONFIRMED", "RCS tender requires a confirmed booking.",
                             {"awb_id": awb.awb_id})
        flight = self.config.flights.get(booking.flight_id)
        if flight is None:
            return self._err("NO_FLIGHT", "Booking references an unknown flight.")
        # Cut-off met at tender time (now)
        now = _parse_dt(self.config.current_time)
        cutoff = _parse_dt(flight.cargo_receipt_cutoff)
        if now > cutoff:
            return self._err("CUTOFF_PASSED", "Tender after cargo receipt cutoff is refused.",
                             {"awb_id": awb.awb_id, "cargo_receipt_cutoff": flight.cargo_receipt_cutoff,
                              "now": self._now()})
        # DG accepted if flagged
        if awb.dg_flag:
            dgs = [d for d in self.config.dangerous_goods.values() if d.awb_id == awb.awb_id]
            dgs = sorted(dgs, key=lambda d: d.dg_id)
            if not dgs:
                return self._err("DG_NOT_DECLARED", "A DG-flagged AWB requires a DG declaration.",
                                 {"awb_id": awb.awb_id})
            dg = dgs[-1]
            if dg.carrier_acceptance != "accepted":
                return self._err("DG_REJECTED", "DG declaration must be accepted before tender.",
                                 {"awb_id": awb.awb_id, "dg_id": dg.dg_id,
                                  "carrier_acceptance": dg.carrier_acceptance})
        # MAWB for consolidation must exist and be accepted
        if awb.awb_type == "house" and awb.master_awb_id:
            master = self._get_awb(awb.master_awb_id)
            if master is None:
                return self._err("MASTER_MISSING", "Holding master AWB does not exist.",
                                 {"awb_id": awb.awb_id, "master_awb_id": awb.master_awb_id})
            if master.status != "accepted_by_carrier":
                return self._err("MASTER_NOT_ACCEPTED", "Holding master AWB must be accepted_by_carrier before tender.",
                                 {"awb_id": awb.awb_id, "master_awb_id": awb.master_awb_id,
                                  "master_status": master.status})
        return None

    @tool
    def list_cargo_milestones(self, awb_id: str) -> dict:
        """Audit the FSU tracking ledger for an AWB.

        Args:
            awb_id: AWB id.

        Returns:
            All milestones for the AWB ordered by event_datetime.
        """
        ms = [m for m in self.config.milestones.values() if m.awb_id == awb_id]
        ms = sorted(ms, key=lambda m: m.event_datetime)
        data = [{"milestone_id": m.milestone_id, "awb_id": m.awb_id, "airport": m.airport,
                 "event_code": m.event_code, "event_datetime": m.event_datetime} for m in ms]
        return {"data": data, "total": len(data)}

    @tool
    def record_delivery(self, awb_id: str, signer_name: str, signed_at: Optional[str] = None,
                        airport: Optional[str] = None) -> dict:
        """Record proof of delivery on the DLV milestone.

        For an in-transit AWB whose ledger already ends at DLV, the DLV milestone
        carrying the signature is appended and the AWB/shipment become delivered.
        For an already delivered AWB whose DLV milestone is still unsigned, the
        signer is attached to that existing milestone (no duplicate DLV event).

        Args:
            awb_id: Owning AWB.
            signer_name: Proof-of-delivery signer.
            signed_at: Delivery timestamp; must be after RCF.
            airport: IATA airport of delivery.

        Returns:
            The DLV milestone.
        """
        awb = self._get_awb(awb_id)
        if awb is None:
            return self._err("NOT_FOUND", "AWB not found.", {"awb_id": awb_id})
        if awb.status in ("closed", "cancelled"):
            return self._err("AWB_CLOSED",
                             "Proof of delivery cannot be recorded on a closed or cancelled AWB.",
                             {"awb_id": awb_id, "status": awb.status})
        if awb.status not in ("in_transit", "delivered"):
            return self._err("NOT_IN_TRANSIT", "AWB must be in_transit or delivered before delivery.",
                             {"awb_id": awb_id, "status": awb.status})

        # A proof of delivery always requires an existing DLV milestone (G2).
        dlv = self._latest_delivery_milestone(awb_id)
        if dlv is None:
            last = self._last_milestone(awb_id)
            return self._err("MILESTONE_OUT_OF_ORDER", "record_delivery requires a prior DLV milestone.",
                             {"awb_id": awb_id, "last_event": last.event_code if last else None})
        if dlv.signer_name:
            return self._err("POD_ALREADY_RECORDED",
                             "Proof of delivery has already been captured for this AWB.",
                             {"awb_id": awb_id, "milestone_id": dlv.milestone_id,
                              "signer_name": dlv.signer_name})

        evt_dt = _parse_dt(signed_at) if signed_at else _parse_dt(self.config.current_time)
        now_dt = _parse_dt(self.config.current_time)
        if evt_dt is None:
            return self._err("INVALID_DATETIME", "signed_at is not a valid timestamp.")
        if now_dt is not None and evt_dt > now_dt:
            return self._err("INVALID_DATETIME", "Delivery time cannot be in the future.")

        shp = self._get_shipment(awb.shipment_id)

        # Late POD capture: the AWB is already delivered and its DLV milestone is
        # unsigned; attach the signature to that milestone instead of duplicating it.
        if awb.status == "delivered":
            dlv.signer_name = signer_name
            self.config.milestones[dlv.milestone_id] = dlv
            if "FSU" not in awb.messages_sent:
                awb.messages_sent.append("FSU")
            self.config.waybills[awb_id] = awb
            return {"data": {
                "milestone_id": dlv.milestone_id, "awb_id": dlv.awb_id,
                "airport": dlv.airport, "event_code": dlv.event_code,
                "event_datetime": dlv.event_datetime,
                "recorded_at": dlv.recorded_at,
                "signer_name": dlv.signer_name,
                "consignee_id": shp.consignee_id if shp else awb.shipment_id,
            }}

        last = self._last_milestone(awb_id)
        if last is None or last.event_code != "DLV":
            return self._err("MILESTONE_OUT_OF_ORDER", "record_delivery requires a prior DLV milestone.",
                             {"awb_id": awb_id, "last_event": last.event_code if last else None})
        if _parse_dt(last.event_datetime) > evt_dt:
            return self._err("INVALID_DATETIME", "Delivery must be after the RCF milestone.",
                             {"last_event": last.event_datetime})
        if not airport:
            airport = awb.destination_airport

        ms_id = self._next_id("ms_", "milestone_seq")
        while ms_id in self.config.milestones:
            ms_id = self._next_id("ms_", "milestone_seq")
        milestone = CargoMilestone(
            milestone_id=ms_id, awb_id=awb_id, airport=airport, event_code="DLV",
            event_datetime=_fmt(evt_dt), recorded_at=self._now(), signer_name=signer_name)
        self.config.milestones[ms_id] = milestone
        if "FSU" not in awb.messages_sent:
            awb.messages_sent.append("FSU")
        awb.status = "delivered"
        self.config.waybills[awb_id] = awb
        if shp:
            shp.status = "delivered"
            self.config.shipments[awb.shipment_id] = shp

        return {"data": {
            "milestone_id": milestone.milestone_id, "awb_id": milestone.awb_id,
            "airport": milestone.airport, "event_code": milestone.event_code,
            "event_datetime": milestone.event_datetime,
            "recorded_at": milestone.recorded_at,
            "signer_name": milestone.signer_name,
            "consignee_id": shp.consignee_id if shp else awb.shipment_id,
        }}

    @tool
    def create_claim(self, awb_id: str, consignee_id: str, claim_type: str,
                     noticed_at: str, weight_kg: float, claimed_usd: float) -> dict:
        """Register the consignee's Montreal Convention notice of complaint.

        Args:
            awb_id: Owning delivered AWB.
            consignee_id: Claimant counterparty.
            claim_type: damage / loss / delay.
            noticed_at: When written notice was given.
            weight_kg: Claim basis weight.
            claimed_usd: Amount claimed.

        Returns:
            The full claim.
        """
        if claim_type not in ("damage", "loss", "delay"):
            return self._err("INVALID_CLAIM_TYPE", "claim_type must be damage, loss, or delay.",
                             {"claim_type": claim_type})
        awb = self._get_awb(awb_id)
        if awb is None:
            return self._err("NOT_FOUND", "AWB not found.", {"awb_id": awb_id})
        if awb.status != "delivered":
            return self._err("AWB_NOT_DELIVERED", "A claim requires a delivered AWB.",
                             {"awb_id": awb_id, "status": awb.status})
        shp = self._get_shipment(awb.shipment_id)
        if shp is None or shp.consignee_id != consignee_id:
            return self._err("INVALID_CONSIGNEE", "Claimant must be the AWB's consignee.")
        cp = self._get_cp(consignee_id)
        if cp is None or cp.status != "active":
            return self._err("INVALID_CONSIGNEE", "Consignee counterparty not active.")

        delivery = self._delivery_milestone(awb_id)
        if delivery is None:
            return self._err("NO_DELIVERY", "No delivery milestone exists for this AWB.",
                             {"awb_id": awb_id})
        dlv_time = delivery.event_datetime

        policy = self.config.profile.policy_windows
        # notice window
        if claim_type == "delay":
            notice_days = policy.notice_delay_days
        else:
            notice_days = policy.notice_damage_days
        notice_due_at = self._due_after(dlv_time, notice_days)
        action_deadline = self._action_deadline(dlv_time)

        notice_dt = _parse_dt(noticed_at)
        if notice_dt is None:
            return self._err("INVALID_DATETIME", "noticed_at is not a valid timestamp.")
        notice_timely = notice_dt <= _parse_dt(notice_due_at)
        if weight_kg < 0 or claimed_usd < 0:
            return self._err("INVALID_AMOUNT", "weight_kg and claimed_usd must be non-negative.")

        limit = weight_kg * 17.0 * self.config.profile.daily_sdr_rate_usd
        clm_id = self._next_id("clm_", "claim_seq")
        while clm_id in self.config.claims:
            clm_id = self._next_id("clm_", "claim_seq")
        self.config.claims[clm_id] = Claim(
            claim_id=clm_id, awb_id=awb_id, consignee_id=consignee_id,
            claim_type=claim_type, notice_due_at=notice_due_at, noticed_at=noticed_at,
            notice_timely=notice_timely, weight_kg=weight_kg, claimed_usd=claimed_usd,
            liability_limit_sdr_usd=round(limit, 2), outcome="pending", paid_usd=0.0,
            action_deadline=action_deadline)
        return {"data": self.config.claims[clm_id].model_dump()}

    @tool
    def get_claim(self, claim_id: str) -> dict:
        """Read one claim.

        Args:
            claim_id: Claim id.

        Returns:
            The named claim.
        """
        clm = self.config.claims.get(claim_id)
        if clm is None:
            return self._err("NOT_FOUND", "Claim not found.", {"claim_id": claim_id})
        return {"data": clm.model_dump()}

    @tool
    def list_claims(self, claim_type: Optional[str] = None, outcome: Optional[str] = None,
                    overdue: Optional[bool] = None) -> dict:
        """List claims filtered by type, outcome, and overdue status.

        Args:
            claim_type: damage / loss / delay.
            outcome: pending / acknowledged / paid / rejected / closed.
            overdue: Only outages where notice or action is overdue.

        Returns:
            Matching claims.
        """
        rows = list(self.config.claims.values())
        if claim_type:
            rows = [r for r in rows if r.claim_type == claim_type]
        if outcome:
            rows = [r for r in rows if r.outcome == outcome]
        if overdue:
            now = _parse_dt(self.config.current_time)
            filtered = []
            for r in rows:
                notice_ov = r.notice_timely and now > _parse_dt(r.notice_due_at)
                action_ov = now > _parse_dt(r.action_deadline)
                if notice_ov or action_ov:
                    filtered.append(r)
            rows = filtered
        rows = sorted(rows, key=lambda r: r.claim_id)
        data = [{"claim_id": r.claim_id, "awb_id": r.awb_id, "claim_type": r.claim_type,
                 "notice_timely": r.notice_timely, "claimed_usd": r.claimed_usd,
                 "liability_limit_sdr_usd": r.liability_limit_sdr_usd, "outcome": r.outcome}
                for r in rows]
        return {"data": data, "total": len(data), "limit": 25}

    @tool
    def respond_to_claim(self, claim_id: str, outcome: str,
                         paid_amount_usd: Optional[float] = None) -> dict:
        """Adjudicate a pending claim.

        Args:
            claim_id: Claim id.
            outcome: acknowledged / paid / rejected / closed.
            paid_amount_usd: Settlement amount; capped at liability limit.

        Returns:
            The updated claim.
        """
        if outcome not in ("acknowledged", "paid", "rejected", "closed"):
            return self._err("INVALID_OUTCOME", "outcome must be acknowledged, paid, rejected, or closed.",
                             {"outcome": outcome})
        clm = self.config.claims.get(claim_id)
        if clm is None:
            return self._err("NOT_FOUND", "Claim not found.", {"claim_id": claim_id})
        if clm.outcome != "pending":
            return self._err("CLAIM_NOT_PENDING", "Only pending claims can be adjudicated.",
                             {"claim_id": claim_id, "outcome": clm.outcome})

        # Action deadline passed -> cannot pay (G6)
        now = _parse_dt(self.config.current_time)
        if outcome in ("paid", "acknowledged") and now > _parse_dt(clm.action_deadline):
            return self._err("ACTION_DEADLINE_PASSED", "Claim action deadline has passed; cannot pay.",
                             {"claim_id": claim_id, "action_deadline": clm.action_deadline})

        if outcome == "paid":
            if paid_amount_usd is not None:
                paid = min(paid_amount_usd, clm.liability_limit_sdr_usd)
            else:
                paid = min(clm.claimed_usd, clm.liability_limit_sdr_usd)
            clm.paid_usd = round(paid, 2)
            clm.outcome = "paid"
            clm.resolved_at = self._now()
        elif outcome == "acknowledged":
            clm.outcome = "acknowledged"
            clm.resolved_at = None
        else:
            # rejected / closed
            clm.outcome = outcome
            clm.paid_usd = 0.0
            clm.resolved_at = self._now()

        self.config.claims[claim_id] = clm
        # Close AWB and shipment on terminal outcome (G9)
        if outcome in ("paid", "rejected", "closed"):
            self._close_awb_and_shipment(clm.awb_id)
        return {"data": clm.model_dump()}

    def _close_awb_and_shipment(self, awb_id: str):
        awb = self._get_awb(awb_id)
        if awb:
            awb.status = "closed"
            self.config.waybills[awb_id] = awb
            shp = self._get_shipment(awb.shipment_id)
            if shp:
                shp.status = "closed"
                self.config.shipments[awb.shipment_id] = shp

    @tool
    def list_deadlines(self, kind: Optional[str] = None, subject_id: Optional[str] = None,
                       horizon_hours: Optional[float] = None,
                       include_overdue: bool = True) -> dict:
        """Derive the dated-obligation inventory.

        Args:
            kind: cargo_receipt_cutoff / notice_damage / notice_delay / action_limit / claim_response.
            subject_id: flight_id / awb_id / claim_id.
            horizon_hours: Only show deadlines within this many hours.
            include_overdue: Include overdue rows.

        Returns:
            Deadline rows.
        """
        rows: List[dict] = []
        policy = self.config.profile.policy_windows

        # Cargo receipt cutoffs for each scheduled flight
        for flt in self.config.flights.values():
            if flt.status == "scheduled":
                rows.append({
                    "deadline_id": f"dlc_cutoff_{flt.flight_id}",
                    "kind": "cargo_receipt_cutoff", "subject_type": "flight",
                    "subject_id": flt.flight_id, "basis_at": flt.std,
                    "due_at": flt.cargo_receipt_cutoff,
                    "hours_remaining": self._hours_remaining(flt.cargo_receipt_cutoff),
                    "status": self._deadline_status(flt.cargo_receipt_cutoff),
                    "consequence": "Tender after this time blocks the flight."})

        # Notice damage/delay and action deadlines for delivered AWBs
        for awb in self.config.waybills.values():
            dlv = self._delivery_milestone(awb.awb_id)
            if dlv is None:
                continue
            dlv_time = dlv.event_datetime
            rows.append({
                "deadline_id": f"dlc_notice_damage_{awb.awb_id}",
                "kind": "notice_damage", "subject_type": "awb",
                "subject_id": awb.awb_id, "basis_at": dlv_time,
                "due_at": self._due_after(dlv_time, policy.notice_damage_days),
                "hours_remaining": self._hours_remaining(
                    self._due_after(dlv_time, policy.notice_damage_days)),
                "status": self._deadline_status(self._due_after(dlv_time, policy.notice_damage_days)),
                "consequence": "Damage notice after this time is untimely (Art. 31)."})
            rows.append({
                "deadline_id": f"dlc_notice_delay_{awb.awb_id}",
                "kind": "notice_delay", "subject_type": "awb",
                "subject_id": awb.awb_id, "basis_at": dlv_time,
                "due_at": self._due_after(dlv_time, policy.notice_delay_days),
                "hours_remaining": self._hours_remaining(
                    self._due_after(dlv_time, policy.notice_delay_days)),
                "status": self._deadline_status(self._due_after(dlv_time, policy.notice_delay_days)),
                "consequence": "Delay notice after this time is untimely (Art. 31)."})
            action = self._action_deadline(dlv_time)
            rows.append({
                "deadline_id": f"dlc_action_{awb.awb_id}",
                "kind": "action_limit", "subject_type": "awb",
                "subject_id": awb.awb_id, "basis_at": dlv_time,
                "due_at": action,
                "hours_remaining": self._hours_remaining(action),
                "status": self._deadline_status(action),
                "consequence": "No action may be commenced after this deadline (Art. 35)."})

        # Claim response deadlines for pending claims
        for clm in self.config.claims.values():
            if clm.outcome == "pending":
                due = self._due_after(clm.noticed_at, policy.claim_response_days)
                rows.append({
                    "deadline_id": f"dlc_claimresp_{clm.claim_id}",
                    "kind": "claim_response", "subject_type": "claim",
                    "subject_id": clm.claim_id, "basis_at": clm.noticed_at,
                    "due_at": due, "hours_remaining": self._hours_remaining(due),
                    "status": self._deadline_status(due),
                    "consequence": "Claim response beyond this window surfaces as overdue."})

        if kind:
            rows = [r for r in rows if r["kind"] == kind]
        if subject_id:
            rows = [r for r in rows if r["subject_id"] == subject_id]
        if horizon_hours is not None:
            rows = [r for r in rows
                    if r["hours_remaining"] is not None and r["hours_remaining"] <= horizon_hours]
        if not include_overdue:
            rows = [r for r in rows if r["status"] != "overdue"]
        rows = sorted(rows, key=lambda r: (r["kind"], r["subject_id"]))
        return {"data": rows, "total": len(rows), "limit": 25}

    @tool
    def check_compliance(self, as_of_date: Optional[str] = None, awb_id: str = "") -> dict:
        """Desk-wide compliance sweep for a given AWB.

        Args:
            as_of_date: Assessment date; must be >= issued_at and <= today.
            awb_id: AWB id.

        Returns:
            Compliance report with checks and violations.
        """
        awb = self._get_awb(awb_id)
        if awb is None:
            return self._err("NOT_FOUND", "AWB not found.", {"awb_id": awb_id})

        if as_of_date is None:
            as_of_date = self.config.profile.today
        issued_date = _parse_dt(awb.issued_at).strftime("%Y-%m-%d")
        if as_of_date < issued_date:
            return self._err("INVALID_DATE", "as_of_date must be >= AWB issued_at.",
                             {"as_of_date": as_of_date, "issued_at": issued_date})
        today = self.config.profile.today
        if as_of_date > today:
            return self._err("INVALID_DATE", "as_of_date cannot be after today.",
                             {"as_of_date": as_of_date, "today": today})

        checks = []
        violations = []
        now = _parse_dt(self.config.current_time)

        # DG accepted before tender
        if awb.dg_flag:
            dgs = [d for d in self.config.dangerous_goods.values() if d.awb_id == awb.awb_id]
            dgs = sorted(dgs, key=lambda d: d.dg_id)
            if not dgs:
                ok = False
                checks.append({"rule": "dg_accepted_before_tender", "status": "violated",
                               "detail": "DG declared but no DG record found."})
            else:
                dg = dgs[-1]
                ok = dg.carrier_acceptance == "accepted"
                checks.append({"rule": "dg_accepted_before_tender",
                               "status": "satisfied" if ok else "violated",
                               "detail": f"DG {dg.dg_id} acceptance={dg.carrier_acceptance}."})
            if not ok:
                violations.append("dg_accepted_before_tender")
        else:
            checks.append({"rule": "dg_accepted_before_tender", "status": "satisfied",
                           "detail": "No DG declared."})

        # Cargo receipt cutoff met (from booking flight)
        flight = self._flight_for_awb(awb_id)
        if flight is None:
            checks.append({"rule": "cargo_receipt_cutoff_met", "status": "violated",
                           "detail": "No booking/cut-off to evaluate."})
            violations.append("cargo_receipt_cutoff_met")
        else:
            cutoff = _parse_dt(flight.cargo_receipt_cutoff)
            met = now <= cutoff
            checks.append({"rule": "cargo_receipt_cutoff_met",
                           "status": "satisfied" if met else "violated",
                           "consequence": "Tender within cargo receipt window." if met else
                                          "Tender would be refused after cutoff.",
                           "detail": f"cutoff={flight.cargo_receipt_cutoff}"})
            if not met:
                violations.append("cargo_receipt_cutoff_met")

        # MAWB present for house
        if awb.awb_type == "house":
            master = self._get_awb(awb.master_awb_id) if awb.master_awb_id else None
            if master is not None:
                checks.append({"rule": "master_present", "status": "satisfied",
                               "detail": f"House riding {master.awb_id}."})
            else:
                checks.append({"rule": "master_present", "status": "violated",
                               "detail": "House AWB has no holding master."})
                violations.append("master_present")

        # DLV before notice due (for delivered AWBs)
        dlv = self._delivery_milestone(awb_id)
        if dlv is not None:
            notice_due_damage = self._due_after(dlv.event_datetime, self.config.profile.policy_windows.notice_damage_days)
            dlv_before = _parse_dt(dlv.event_datetime) <= _parse_dt(notice_due_damage)
            checks.append({"rule": "dlv_before_notice_due",
                           "status": "satisfied" if dlv_before else "violated",
                           "detail": f"DLV {dlv.event_datetime} vs damage notice due {notice_due_damage}."})
            if not dlv_before:
                violations.append("dlv_before_notice_due")
            action = self._action_deadline(dlv.event_datetime)
            action_ok = now <= _parse_dt(action)
            checks.append({"rule": "action_within_2years",
                           "status": "satisfied" if action_ok else "violated",
                           "detail": f"action_deadline={action}"})
            if not action_ok:
                violations.append("action_within_2years")
            # timely claim notices
            for clm in self.config.claims.values():
                if clm.awb_id == awb_id:
                    checks.append({"rule": "claim_notice_timely",
                                   "status": "satisfied" if clm.notice_timely else "violated",
                                   "detail": f"claim {clm.claim_id} noticed {clm.noticed_at} "
                                             f"due {clm.notice_due_at}."})
                    if not clm.notice_timely:
                        violations.append("claim_notice_timely")

        return {"data": {
            "awb_id": awb_id, "assessed_at": as_of_date,
            "violations": violations, "checks": checks,
        }}


# Authoring policy
AUTHORING_POLICY = {
    "seed": ["/profile", "/counterparties", "/flights", "/shipments", "/waybills",
             "/dangerous_goods", "/bookings", "/milestones", "/claims",
             "/shipment_seq", "/awb_seq", "/cp_seq"],
    "advance": ["/current_time", "/profile/today"],
    "protected": ["/waybills/*/awb_id", "/waybills/*/awb_number", "/waybills/*/awb_type",
                  "/waybills/*/master_awb_id", "/waybills/*/shipment_id",
                  "/milestones/*/milestone_id", "/bookings/*/booking_id",
                  "/shipments/*/shipment_id", "/claims/*/claim_id"],
    "collections": {
        "/counterparties": {"key": "counterparty_id", "counter": "/cp_seq"},
        "/flights": {"key": "flight_id"},
        "/bookings": {"key": "booking_id", "counter": "/booking_seq"},
        "/shipments": {"key": "shipment_id", "counter": "/shipment_seq"},
        "/waybills": {"key": "awb_id"},
        "/dangerous_goods": {"key": "dg_id", "counter": "/dg_seq"},
        "/ulds": {"key": "uld_id", "counter": "/uld_seq"},
        "/milestones": {"key": "milestone_id", "counter": "/milestone_seq"},
        "/claims": {"key": "claim_id", "counter": "/claim_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate authoring edits against domain invariants (no-op guard)."""
    _validate_authoring(before, after, mode)
    return None


def advance(state: dict, new_time: str) -> dict:
    """Advance the desk clock, applying time-driven flight transitions.

    Flights whose STD has passed move to departed/arrived, and any booking
    still in requested or standby is rejected with its capacity released
    (G8). The runtime owns this hook; ordinary tools never advance time.
    """
    old_today = state.get("profile", {}).get("today")
    state["current_time"] = new_time
    new_dt = _parse_dt(new_time)

    profile = state.get("profile", {})
    if new_dt is not None:
        profile["today"] = new_dt.strftime("%Y-%m-%d")
        state["profile"] = profile

    # Flight transitions and booking settlement.
    flights = state.get("flights", {})
    bookings = state.get("bookings", {})
    for fid, flt in list(flights.items()):
        if flt.get("status") not in ("scheduled",):
            continue
        std_dt = _parse_dt(flt.get("std"))
        sta_dt = _parse_dt(flt.get("sta"))
        if std_dt is not None and new_dt is not None and new_dt >= std_dt:
            flt["status"] = "arrived" if (sta_dt and new_dt >= sta_dt) else "departed"
            flights[fid] = flt
            # Reject unsettled bookings on this flight and release capacity.
            for bid, bk in list(bookings.items()):
                if bk.get("flight_id") == fid and bk.get("booking_status") in ("requested", "standby"):
                    bk["booking_status"] = "rejected"
                    flt["capacity_kg"] = round(
                        flt.get("capacity_kg", 0.0) + bk.get("chargeable_weight_kg", 0.0), 2)
                    bookings[bid] = bk
    state["flights"] = flights
    state["bookings"] = bookings
    return state


TOOL_CLASS = AirCargoForwardingDesk
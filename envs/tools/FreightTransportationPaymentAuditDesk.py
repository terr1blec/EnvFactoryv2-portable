from __future__ import annotations

from typing import Dict, List, Optional, Literal

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference data (module-level constants seeded into state)
# ---------------------------------------------------------------------------
NMFC_CLASSES = [50, 55, 60, 65, 70, 77.5, 85, 92.5, 100, 110, 125, 150, 175, 200, 250, 300, 400, 500]

ACCESSORIAL_CODES = {
    "LFT": {"description": "Liftgate", "unit": "each"},
    "RES": {"description": "Residential delivery", "unit": "each"},
    "INSD": {"description": "Inside delivery", "unit": "each"},
    "APPT": {"description": "Appointment", "unit": "each"},
    "DET": {"description": "Detention (per 15-min)", "unit": "15min"},
    "REDEL": {"description": "Re-delivery", "unit": "each"},
    "COD": {"description": "Collect-on-delivery", "unit": "each"},
    "LI": {"description": "Limited access", "unit": "each"},
    "TARP": {"description": "Tarp", "unit": "each"},
    "HAZ": {"description": "Hazardous", "unit": "each"},
    "OVSZ": {"description": "Oversized", "unit": "each"},
    "STOP": {"description": "Per-stop charge", "unit": "stop"},
}

ACCESSORIAL_DEFAULT_RATES = {
    "LFT": 80.00, "RES": 50.00, "INSD": 100.00, "APPT": 40.00, "DET": 25.00,
    "REDEL": 60.00, "COD": 25.00, "LI": 30.00, "TARP": 50.00, "HAZ": 75.00,
    "OVSZ": 120.00, "STOP": 35.00,
}

FSC_METHODS = ["indexed", "flat_percent", "contract_table"]
FREIGHT_BILL_STATUSES = ["received", "audited", "in_dispute", "approved", "paid", "rejected"]
AUDIT_RESULT_CODES = ["OK", "RATE_DIFF", "DUPLICATE", "NO_CONTRACT", "WEIGHT_DIFF",
                      "CLASS_DIFF", "UNRECOGNIZED_ACCESSORIAL", "LIABILITY_WARN"]
OVERCHARGE_CLAIM_STATUSES = ["draft", "opened", "submitted", "adjustment_pending", "credited", "rejected", "closed"]
SETTLEMENT_STATUSES = ["drafting", "approved", "funded", "paid"]
BILL_TYPES = ["prepaid", "collect", "third_party"]
RATE_MODES = ["LTL", "TL", "both"]
RATE_UNITS = ["cwt", "per_mile", "flat"]
TERMS = {
    "net_days": 30,
    "duplicate_lookback_days": 180,
    "claim_response_days": 45,
    "late_interest_rate": 0.015,
}

CARRIER_PAYMENT_METHODS = ["EFT", "check"]


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class PolicyWindows(BaseModel):
    net_days: int = Field(default=30, ge=0, description="Payment terms in days")
    days_before_due: int = Field(default=5, ge=0, description="Processing lead days before due")
    claim_response_days: int = Field(default=45, ge=0, description="Overcharge claim response window")
    batch_day_of_week: str = Field(default="WED", description="Settlement batch cut-off weekday")
    statement_day_of_month: int = Field(default=1, ge=1, le=31, description="Statement cycle day of month")
    duplicate_lookback_days: int = Field(default=180, ge=0, description="Duplicate PRO lookback window")
    late_interest_rate: float = Field(default=0.015, ge=0, description="Late interest rate per period")


class DeskProfile(BaseModel):
    bureau_id: str = Field(default="BUR-88210", description="Desk identifier")
    bureau_name: str = Field(default="Meridian Freight Payment Bureau", description="Desk display name")
    base_currency: str = Field(default="USD", description="Currency for all money fields")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Payment/processing policy windows")
    today: str = Field(default="2026-04-03", description="Simulated current date (ISO-8601)")


class ClientShipper(BaseModel):
    client_id: str = Field(..., description="PK, cli_ prefix")
    name: str = Field(..., description="Legal shipper name")
    address: str = Field(..., description="Billing address")
    contact: str = Field(..., description="Contact person/email")
    liability_limit_usd: float = Field(default=100000.00, ge=0, description="Per-shipment liability cap")
    status: Literal["active", "inactive"] = Field(default="active", description="active|inactive")
    created_at: str = Field(..., description="ISO-8601 creation time")


class Carrier(BaseModel):
    carrier_id: str = Field(..., description="PK, car_ prefix")
    name: str = Field(..., description="Carrier legal name")
    mc_number: str = Field(..., description="USDOT MC docket number")
    scac_code: str = Field(..., description="Standard carrier alpha code")
    edi_partner_id: str = Field(..., description="EDI interchange partner reference")
    payment_method: Literal["EFT", "check"] = Field(default="EFT", description="EFT|check")
    remit_to: str = Field(..., description="Bank account reference for EFT")
    status: Literal["active", "inactive"] = Field(default="active", description="active|inactive")
    created_at: str = Field(..., description="ISO-8601 creation time")


class RateContract(BaseModel):
    contract_id: str = Field(..., description="PK, rc_ prefix")
    client_id: str = Field(..., description="FK to ClientShipper")
    carrier_id: str = Field(..., description="FK to Carrier")
    name: str = Field(..., description="Contract display name")
    mode: Literal["LTL", "TL", "both"] = Field(default="LTL", description="LTL|TL|both")
    effective_date: str = Field(..., description="ISO-8601 effective start date")
    expires_date: str = Field(..., description="ISO-8601 expiry date (exclusive)")
    fsc_method: Literal["indexed", "flat_percent", "contract_table"] = Field(
        default="indexed", description="Fuel surcharge method")
    fsc_base_rate: float = Field(default=4.00, ge=0, description="Fuel price index base per gallon")
    fsc_percent: float = Field(default=0.0, ge=0, description="Percent FSC for flat_percent method")
    bill_types_allowed: List[Literal["prepaid", "collect", "third_party"]] = Field(
        default_factory=lambda: ["prepaid", "collect", "third_party"],
        description="Allowed bill types under the contract")
    status: Literal["active", "inactive"] = Field(default="active", description="active|inactive")


class RateEntry(BaseModel):
    rate_entry_id: str = Field(..., description="PK, re_ prefix")
    contract_id: str = Field(..., description="FK to RateContract")
    origin_zone: str = Field(..., description="3-digit origin zip prefix or zone group")
    dest_zone: str = Field(..., description="3-digit destination zip prefix or zone group")
    freight_class: float = Field(..., ge=50, description="NMFC class number")
    min_weight_lbs: int = Field(default=0, ge=0, description="Weight-break lower bound, inclusive")
    max_weight_lbs: int = Field(..., ge=0, description="Weight-break upper bound, inclusive")
    rate: float = Field(..., ge=0, description="USD rate in rate_unit units")
    rate_unit: Literal["cwt", "per_mile", "flat"] = Field(default="cwt", description="cwt|per_mile|flat")
    min_charge: Optional[float] = Field(default=None, ge=0, description="LTL minimum charge")
    accessorials_included: List[str] = Field(default_factory=list, description="Accessorial codes included in rate")


class Shipment(BaseModel):
    shipment_id: str = Field(..., description="PK, shp_ prefix")
    freight_bill_id: str = Field(..., description="FK to FreightBill")
    client_id: str = Field(..., description="FK to ClientShipper")
    carrier_id: str = Field(..., description="FK to Carrier")
    pro_number: str = Field(..., description="Carrier PRO/booking number")
    bill_type: Literal["prepaid", "collect", "third_party"] = Field(..., description="prepaid|collect|third_party")
    bill_date: str = Field(..., description="ISO-8601 bill date")
    ship_datetime: str = Field(..., description="ISO-8601 shipment datetime")
    origin_zip: str = Field(..., description="Origin zip code")
    destination_zip: str = Field(..., description="Destination zip code")
    stops: int = Field(default=1, ge=1, description="Number of stops")
    pieces: int = Field(..., ge=0, description="Piece count")
    handling_unit: str = Field(default="PALLET", description="Handling unit type")
    gross_weight_lbs: int = Field(..., ge=0, description="Gross weight in pounds")
    freight_class: float = Field(..., ge=50, description="NMFC class number")
    declared_value: float = Field(default=0.0, ge=0, description="Declared shipment value")
    created_at: str = Field(..., description="ISO-8601 creation time")


class FreightBill(BaseModel):
    freight_bill_id: str = Field(..., description="PK, fb_ prefix")
    carrier_id: str = Field(..., description="FK to Carrier")
    client_id: str = Field(..., description="FK to ClientShipper")
    shipment_id: str = Field(..., description="FK to Shipment")
    pro_number: str = Field(..., description="Carrier PRO number")
    invoice_number: str = Field(..., description="Carrier invoice number")
    edi_210_control: str = Field(..., description="EDI interchange control number")
    bill_type: Literal["prepaid", "collect", "third_party"] = Field(..., description="prepaid|collect|third_party")
    bill_date: str = Field(..., description="ISO-8601 bill date")
    due_date: str = Field(..., description="Derived = bill_date + net_days")
    freight_charges: float = Field(..., ge=0, description="Billed linehaul, USD")
    fuel_surcharge: float = Field(..., ge=0, description="Billed FSC, USD")
    accessorial_charges: float = Field(..., ge=0, description="Billed accessorials, USD")
    total_billed: float = Field(..., ge=0, description="Derived = sum of billed charges")
    total_audited: Optional[float] = Field(default=None, ge=0, description="Recomputed vs contract; null until audited")
    variance: Optional[float] = Field(default=None, description="Derived = total_billed - total_audited; null until audited")
    status: Literal["received", "audited", "in_dispute", "approved", "paid", "rejected"] = Field(
        default="received", description="Freight bill status")
    decision: Optional[Literal["approved", "rejected", "rate_difference", "duplicate", "unrecognized_accessorial",
                                "no_contract", "weight_difference", "class_difference"]] = Field(
        default=None, description="Audit decision")
    audit_result_id: Optional[str] = Field(default=None, description="FK to AuditResult")
    approved_at: Optional[str] = Field(default=None, description="ISO-8601 approval timestamp")
    settlement_id: Optional[str] = Field(default=None, description="FK to CarrierSettlement")
    settlement_line_id: Optional[str] = Field(default=None, description="FK to SettlementLine")
    created_at: str = Field(..., description="ISO-8601 creation time")
    updated_at: str = Field(..., description="ISO-8601 last-update time")


class Finding(BaseModel):
    code: str = Field(..., description="Audit result code, e.g. RATE_DIFF")
    severity: Literal["error", "warning", "info"] = Field(..., description="error|warning|info")
    line_ref: str = Field(..., description="Line reference")
    billed: float = Field(..., description="Billed amount, USD")
    audited: float = Field(..., description="Audited amount, USD")
    difference: float = Field(..., description="billed - audited, USD")


class AuditResult(BaseModel):
    audit_result_id: str = Field(..., description="PK, ar_ prefix")
    freight_bill_id: str = Field(..., description="FK to FreightBill")
    overall: Literal["pass", "hold", "reject"] = Field(..., description="pass|hold|reject")
    findings: List[Finding] = Field(default_factory=list, description="Per-line audit findings")
    rate_matched: bool = Field(..., description="True when rated amounts equal billed")
    duplicate_of: Optional[str] = Field(default=None, description="Prior FB id if duplicate")
    rated_linehaul: float = Field(..., ge=0, description="Recomputed linehaul, USD")
    rated_fsc: float = Field(..., ge=0, description="Recomputed FSC, USD")
    rated_accessorials: float = Field(..., ge=0, description="Recomputed accessorials, USD")
    audited_total: float = Field(..., ge=0, description="Sum of rated components, USD")
    variance: float = Field(default=0.0, description="total_billed - audited_total")
    processed_at: str = Field(..., description="ISO-8601 processing timestamp")


class OverchargeClaim(BaseModel):
    claim_id: str = Field(..., description="PK, ocl_ prefix")
    freight_bill_id: str = Field(..., description="FK to FreightBill")
    carrier_id: str = Field(..., description="FK to Carrier")
    client_id: str = Field(..., description="FK to ClientShipper")
    amount: float = Field(..., ge=0, description="Recovery sought, USD")
    reason: Literal["rate_difference", "weight_difference", "class_difference", "duplicate_charge",
                    "unrecognized_accessorial"] = Field(..., description="Claim reason")
    basis: str = Field(..., description="AuditResult finding code/line reference")
    status: Literal["draft", "opened", "submitted", "adjustment_pending", "credited", "rejected", "closed"] = Field(
        default="draft", description="Claim status")
    submitted_at: Optional[str] = Field(default=None, description="ISO-8601 submission timestamp")
    acknowledged_at: Optional[str] = Field(default=None, description="ISO-8601 acknowledgement timestamp")
    carrier_respond_due_at: Optional[str] = Field(default=None, description="Derived submission + claim_response_days")
    adjusted_amount: Optional[float] = Field(default=None, ge=0, description="Credit posted by carrier")
    credit_reference: Optional[str] = Field(default=None, description="Carrier credit memo reference")
    resolved_at: Optional[str] = Field(default=None, description="ISO-8601 resolution timestamp")
    created_at: str = Field(..., description="ISO-8601 creation time")


class SettlementLine(BaseModel):
    settlement_line_id: str = Field(..., description="PK, stll_ prefix")
    settlement_id: str = Field(..., description="FK to CarrierSettlement")
    freight_bill_id: str = Field(..., description="FK to FreightBill")
    amount: float = Field(..., ge=0, description="Paid amount (audited total), USD")
    status: Literal["open", "paid"] = Field(default="open", description="open|paid")


class CarrierSettlement(BaseModel):
    settlement_id: str = Field(..., description="PK, stl_ prefix")
    carrier_id: str = Field(..., description="FK to Carrier")
    batch_number: str = Field(..., description="Sequential batch id")
    status: Literal["drafting", "approved", "funded", "paid"] = Field(default="drafting", description="Batch status")
    bill_count: int = Field(default=0, ge=0, description="Number of bills in batch")
    total_amount: float = Field(default=0.0, ge=0, description="Sum of line amounts, USD")
    submitted_at: Optional[str] = Field(default=None, description="ISO-8601 approval timestamp")
    paid_at: Optional[str] = Field(default=None, description="ISO-8601 payment timestamp")
    payment_reference: Optional[str] = Field(default=None, description="EFT trace or check reference")
    created_at: str = Field(..., description="ISO-8601 creation time")


class ShipperStatement(BaseModel):
    statement_id: str = Field(..., description="PK, stm_ prefix")
    client_id: str = Field(..., description="FK to ClientShipper")
    period_start: str = Field(..., description="ISO-8601 period start, inclusive")
    period_end: str = Field(..., description="ISO-8601 period end, inclusive")
    total_freight: float = Field(default=0.0, ge=0, description="Sum of paid linehaul, USD")
    total_fsc: float = Field(default=0.0, ge=0, description="Sum of paid FSC, USD")
    total_accessorials: float = Field(default=0.0, ge=0, description="Sum of paid accessorials, USD")
    total_overcharge_recovery: float = Field(default=0.0, ge=0, description="Sum of credited claims, USD")
    net_due: float = Field(default=0.0, description="Derived = total - recovery")
    status: Literal["draft", "issued", "paid"] = Field(default="draft", description="draft|issued|paid")
    issued_at: Optional[str] = Field(default=None, description="ISO-8601 issuance timestamp")
    paid_at: Optional[str] = Field(default=None, description="ISO-8601 payment timestamp")
    created_at: str = Field(..., description="ISO-8601 creation time")


class DeskEvent(BaseModel):
    event_id: str = Field(..., description="PK, evt_ prefix")
    entity_ref: str = Field(..., description="Entity id the event touches")
    type: str = Field(..., description="Event type")
    source: str = Field(..., description="Tool name that produced the event")
    created_at: str = Field(..., description="ISO-8601 event timestamp")
    payload_ref: str = Field(default="", description="Snapshot or diff of the change")


class FreightTransportationPaymentAuditDeskState(BaseModel):
    current_time: str = Field(default="2026-04-03T09:14:22Z", description="Current time ISO-8601")
    seq: int = Field(default=1000, ge=0, description="General ID sequence")
    fb_seq: int = Field(default=102470, ge=0, description="Freight bill sequence")
    ar_seq: int = Field(default=73200, ge=0, description="Audit result sequence")
    ocl_seq: int = Field(default=2200, ge=0, description="Overcharge claim sequence")
    stl_seq: int = Field(default=4040, ge=0, description="Settlement sequence")
    stm_seq: int = Field(default=9000, ge=0, description="Statement sequence")
    shp_seq: int = Field(default=500, ge=0, description="Shipment sequence")
    re_seq: int = Field(default=9900, ge=0, description="Rate entry sequence")
    rc_seq: int = Field(default=5580, ge=0, description="Contract sequence")
    stll_seq: int = Field(default=1, ge=0, description="Settlement line sequence")
    evt_seq: int = Field(default=1, ge=0, description="Event sequence")

    profile: DeskProfile = Field(default_factory=DeskProfile, description="Desk identity and clock")
    clients: Dict[str, ClientShipper] = Field(default={}, description="Shipper clients keyed by client_id")
    carriers: Dict[str, Carrier] = Field(default={}, description="Carriers keyed by carrier_id")
    contracts: Dict[str, RateContract] = Field(default={}, description="Rate contracts keyed by contract_id")
    rate_entries: Dict[str, RateEntry] = Field(default={}, description="Rate entries keyed by rate_entry_id")
    shipments: Dict[str, Shipment] = Field(default={}, description="Shipments keyed by shipment_id")
    freight_bills: Dict[str, FreightBill] = Field(default={}, description="Freight bills keyed by freight_bill_id")
    audit_results: Dict[str, AuditResult] = Field(default={}, description="Audit results keyed by audit_result_id")
    overcharge_claims: Dict[str, OverchargeClaim] = Field(
        default={}, description="Overcharge claims keyed by claim_id")
    settlements: Dict[str, CarrierSettlement] = Field(
        default={}, description="Settlements keyed by settlement_id")
    settlement_lines: Dict[str, SettlementLine] = Field(
        default={}, description="Settlement lines keyed by settlement_line_id")
    statements: Dict[str, ShipperStatement] = Field(
        default={}, description="Shipper statements keyed by statement_id")
    events: Dict[str, DeskEvent] = Field(default={}, description="Append-only audit ledger keyed by event_id")


DATABASE_SCHEMA = [
    PolicyWindows, DeskProfile, ClientShipper, Carrier, RateContract, RateEntry, Shipment,
    FreightBill, Finding, AuditResult, OverchargeClaim, SettlementLine, CarrierSettlement,
    ShipperStatement, DeskEvent, FreightTransportationPaymentAuditDeskState,
]

AUTHORING_POLICY = {
    "seed": ["/clients", "/carriers", "/contracts", "/rate_entries", "/freight_bills",
             "/shipments", "/audit_results", "/overcharge_claims", "/settlements",
             "/settlement_lines", "/statements", "/profile", "/current_time", "/seq",
             "/fb_seq", "/ar_seq", "/ocl_seq", "/stl_seq", "/stm_seq", "/shp_seq",
             "/re_seq", "/rc_seq", "/stll_seq", "/evt_seq"],
    "advance": ["/current_time"],
    "protected": ["/profile/bureau_id", "/profile/bureau_name", "/profile/base_currency",
                  "/profile/policy_windows", "/events"],
    "collections": {
        "/clients": {"key": "client_id"},
        "/carriers": {"key": "carrier_id"},
        "/contracts": {"key": "contract_id"},
        "/rate_entries": {"key": "rate_entry_id"},
        "/shipments": {"key": "shipment_id"},
        "/freight_bills": {"key": "freight_bill_id"},
        "/audit_results": {"key": "audit_result_id"},
        "/overcharge_claims": {"key": "claim_id"},
        "/settlements": {"key": "settlement_id"},
        "/settlement_lines": {"key": "settlement_line_id"},
        "/statements": {"key": "statement_id"},
        "/events": {"key": "event_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authoring; the host WorldAuthor owns permissions/clock/counters.

    Args:
        before: state before edit
        after: state after edit
        mode: "seed" or "advance"

    Raises:
        ValueError: if a domain invariant is violated.
    """
    if mode == "advance":
        return

    def get(d, key):
        return d.get(key, {})

    # A freight bill's totals must be internally consistent.
    for fb_id, fb in after.get("freight_bills", {}).items():
        old = get(get(before, "freight_bills"), fb_id) or {}
        total = fb.get("freight_charges", 0) + fb.get("fuel_surcharge", 0) + fb.get("accessorial_charges", 0)
        if abs(total - fb.get("total_billed", total)) > 0.005:
            raise ValueError(f"freight_bill {fb_id}: total_billed {fb.get('total_billed')} != sum of charges {total}")
    # Settlement totals must equal sum of their lines.
    for stl_id, stl in after.get("settlements", {}).items():
        line_sum = 0.0
        for line in after.get("settlement_lines", {}).values():
            if line.get("settlement_id") == stl_id:
                line_sum += line.get("amount", 0)
        if abs(line_sum - stl.get("total_amount", line_sum)) > 0.005:
            raise ValueError(
                f"settlement {stl_id}: total_amount {stl.get('total_amount')} != sum of lines {line_sum}")
        if stl.get("bill_count") != sum(1 for l in after.get("settlement_lines", {}).values()
                                        if l.get("settlement_id") == stl_id):
            raise ValueError(f"settlement {stl_id}: bill_count does not match its settlement_line rows")


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
def _is_valid_date(s: str) -> bool:
    """Return True only when s is an exact valid 'YYYY-MM-DD' calendar date."""
    import datetime as _dt
    try:
        _dt.date.fromisoformat(s)
    except (TypeError, ValueError):
        return False
    return True


def _parse_date(s: str) -> tuple:
    """Parse an ISO-8601 date 'YYYY-MM-DD' into (y, m, d).

    Raises ValueError for impossible dates like 2025-02-31.
    """
    if not _is_valid_date(s):
        raise ValueError(f"invalid date: {s!r}")
    return tuple(int(x) for x in s.split("-"))


def _date_from_ymd(ymd) -> str:
    y, m, d = ymd
    return f"{y:04d}-{m:02d}-{d:02d}"


def _add_days(date_str: str, days: int) -> str:
    y, m, d = _parse_date(date_str)
    serial = _days_from_civil(y, m, d) + days
    yf, mf, df = _days_to_date(serial)
    return _date_from_ymd((yf, mf, df))


def _date_diff(date_str: str, other_str: str) -> int:
    """Return date_str - other_str in days."""
    y1, m1, d1 = _parse_date(date_str)
    y2, m2, d2 = _parse_date(other_str)
    s1 = _days_from_civil(y1, m1, d1)
    s2 = _days_from_civil(y2, m2, d2)
    return s1 - s2


def _days_from_civil(y, m, d):
    y -= m <= 2
    era = (y if y >= 0 else y - 399) // 400
    yoe = y - era * 400
    doy = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def _days_to_date(days):
    z = days + 719468
    era = (z if z >= 0 else z - 146096) // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    y = yoe + era * 400
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    d = doy - (153 * mp + 2) // 5 + 1
    m = mp + (3 if mp < 10 else -9)
    return (y + (m <= 2), m, d)


def _now(state) -> str:
    return state.current_time


def _stamp(state) -> str:
    return state.current_time


def _money(v) -> str:
    return f"{v:.2f}"


def _zone(zip_str: str) -> str:
    """3-digit zone from a full or truncated zip."""
    digits = "".join(c for c in zip_str if c.isdigit())
    return digits[:3] if digits else "000"


class FreightTransportationPaymentAuditDesk:
    def __init__(self, config: dict):
        self.config = FreightTransportationPaymentAuditDeskState(**config)
        self._seed()

    # ------------------------------------------------------------------
    # Seed reference / fixture data
    # ------------------------------------------------------------------
    def _seed(self):
        state = self.config
        if state.carriers:
            return  # already seeded
        now = state.current_time

        # Carriers
        carriers = [
            ("car_7651", "Heartland Freight Lines", "MC-44180", "HFLT", "EDIP-991", "EFT", "acct_88712"),
            ("car_5402", "Blue Ridge Motor Express", "MC-28713", "BRME", "EDIP-345", "check", "acct_55102"),
            ("car_9980", "Summit Regional Carriers", "MC-66520", "SRCA", "EDIP-772", "EFT", "acct_33401"),
        ]
        for cid, name, mc, scac, edi, method, remit in carriers:
            state.carriers[cid] = Carrier(
                carrier_id=cid, name=name, mc_number=mc, scac_code=scac, edi_partner_id=edi,
                payment_method=method, remit_to=remit, status="active",
                created_at="2026-01-15T09:00:00Z")

        # Clients
        clients = [
            ("cli_3302", "Acme Manufacturing", "100 Industrial Way, Louisville KY 40202", "ap@acme.com", 100000.00),
            ("cli_7701", "BrightStar Consumer Goods", "55 Commerce Blvd, Nashville TN 37201", "fm@brightstar.com", 150000.00),
        ]
        for cid, name, addr, contact, lim in clients:
            state.clients[cid] = ClientShipper(
                client_id=cid, name=name, address=addr, contact=contact,
                liability_limit_usd=lim, status="active", created_at="2026-01-10T08:00:00Z")

        # Rate contracts
        contract = RateContract(
            contract_id="rc_5581", client_id="cli_3302", carrier_id="car_7651",
            name="Acme-HFL 2026 LTL", mode="LTL",
            effective_date="2026-01-01", expires_date="2026-12-31",
            fsc_method="indexed", fsc_base_rate=4.00, fsc_percent=0.0,
            bill_types_allowed=["prepaid", "collect", "third_party"], status="active")
        state.contracts[contract.contract_id] = contract

        contract2 = RateContract(
            contract_id="rc_6102", client_id="cli_7701", carrier_id="car_5402",
            name="BrightStar-BRME 2026", mode="both",
            effective_date="2026-01-01", expires_date="2026-12-31",
            fsc_method="flat_percent", fsc_base_rate=4.00, fsc_percent=0.07,
            bill_types_allowed=["prepaid", "third_party"], status="active")
        state.contracts[contract2.contract_id] = contract2

        # Rate entries for rc_5581 (Acme-HFL 410->752 class 70)
        entries = [
            ("re_9901", "rc_5581", "410", "752", 70, 0, 4999, 12.50, "cwt", 100.00),
            ("re_9902", "rc_5581", "410", "752", 70, 5000, 19999, 10.75, "cwt", 150.00),
            ("re_9903", "rc_5581", "410", "752", 70, 20000, 1000000, 9.25, "cwt", 250.00),
            ("re_9904", "rc_5581", "410", "752", 85, 0, 4999, 15.00, "cwt", 120.00),
            ("re_9905", "rc_5581", "410", "752", 85, 5000, 19999, 13.50, "cwt", 180.00),
            ("re_9906", "rc_5581", "410", "752", 100, 0, 4999, 18.00, "cwt", 140.00),
            ("re_9907", "rc_5581", "410", "752", 100, 5000, 19999, 16.25, "cwt", 210.00),
        ]
        for re_id, cid2, oz, dz, fc, mn, mx, rate, unit, minc in entries:
            state.rate_entries[re_id] = RateEntry(
                rate_entry_id=re_id, contract_id=cid2, origin_zone=oz, dest_zone=dz,
                freight_class=fc, min_weight_lbs=mn, max_weight_lbs=mx, rate=rate,
                rate_unit=unit, min_charge=minc, accessorials_included=[])

        # Flat-percent entries for rc_6102 (BrightStar-BRME 615->372 class 70)
        entries2 = [
            ("re_9001", "rc_6102", "615", "372", 70, 0, 9999, 11.00, "cwt", 95.00),
            ("re_9002", "rc_6102", "615", "372", 70, 10000, 1000000, 9.50, "cwt", 140.00),
        ]
        for re_id, cid2, oz, dz, fc, mn, mx, rate, unit, minc in entries2:
            state.rate_entries[re_id] = RateEntry(
                rate_entry_id=re_id, contract_id=cid2, origin_zone=oz, dest_zone=dz,
                freight_class=fc, min_weight_lbs=mn, max_weight_lbs=mx, rate=rate,
                rate_unit=unit, min_charge=minc, accessorials_included=[])

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _next_id(self, prefix: str) -> str:
        # Deterministic unique id: monotonic counter, skipping any collision with existing state ids.
        while True:
            self.config.seq += 1
            candidate = f"{prefix}{self.config.seq}"
            if self._id_exists(candidate):
                continue
            return candidate

    def _id_exists(self, candidate: str) -> bool:
        for collection in (self.config.clients, self.config.carriers, self.config.contracts,
                           self.config.rate_entries, self.config.shipments, self.config.freight_bills,
                           self.config.audit_results, self.config.overcharge_claims,
                           self.config.settlements, self.config.settlement_lines,
                           self.config.statements, self.config.events):
            if candidate in collection:
                return True
        return False

    def _next_fb(self) -> str:
        self.config.fb_seq += 1
        return f"fb_{self.config.fb_seq}"

    def _next_ar(self) -> str:
        self.config.ar_seq += 1
        return f"ar_{self.config.ar_seq}"

    def _next_ocl(self) -> str:
        self.config.ocl_seq += 1
        return f"ocl_{self.config.ocl_seq}"

    def _next_stl(self) -> str:
        self.config.stl_seq += 1
        return f"stl_{self.config.stl_seq}"

    def _next_stl_line(self) -> str:
        self.config.stll_seq += 1
        return f"stll_{self.config.stll_seq}"

    def _next_stm(self) -> str:
        self.config.stm_seq += 1
        return f"stm_{self.config.stm_seq}"

    def _next_shp(self) -> str:
        self.config.shp_seq += 1
        return f"shp_{self.config.shp_seq}"

    def _next_re(self) -> str:
        while True:
            self.config.re_seq += 1
            candidate = f"re_{self.config.re_seq}"
            if self._id_exists(candidate):
                continue
            return candidate

    def _next_event(self) -> str:
        self.config.evt_seq += 1
        return f"evt_{self.config.evt_seq}"

    def _log_event(self, entity_ref: str, etype: str, source: str, payload: str = ""):
        evt = DeskEvent(
            event_id=self._next_event(), entity_ref=entity_ref, type=etype, source=source,
            created_at=_now(self.config), payload_ref=payload)
        self.config.events[evt.event_id] = evt

    def _refusal(self, code: str, message: str, status: int, **extra) -> dict:
        body = {"code": code, "message": message, "status": status}
        body.update(extra)
        return {"error": body}

    def _policy(self) -> PolicyWindows:
        return self.config.profile.policy_windows

    def _due_date(self, bill_date: str) -> str:
        return _add_days(bill_date, self._policy().net_days)

    def _ship_datetime_for(self, bill_date: str) -> str:
        # Ship datetime derived from bill date at midday.
        return f"{bill_date}T12:00:00Z"

    def _find_effective_contract(self, client_id, carrier_id, ship_date: str):
        """Return the unique effective RateContract, or None."""
        return self._pick_contract(client_id, carrier_id, ship_date)

    def _pick_contract(self, client_id, carrier_id, ship_date: str):
        """Return the effective RateContract, deterministically choosing the latest effective_date."""
        found = None
        for c in sorted(self.config.contracts.values(), key=lambda c: (c.effective_date, c.contract_id)):
            if c.status != "active":
                continue
            if c.client_id != client_id or c.carrier_id != carrier_id:
                continue
            if _date_diff(ship_date, c.effective_date) < 0:
                continue
            if _date_diff(ship_date, c.expires_date) >= 0:
                continue
            found = c
        return found

    def _calculate_fsc(self, contract: RateContract, linehaul: float, ship_date: str) -> float:
        method = contract.fsc_method
        if method == "flat_percent":
            return round(linehaul * contract.fsc_percent, 2)
        elif method == "contract_table":
            # contract_table FSC is contract-policy driven; use flat percent table default
            return round(linehaul * contract.fsc_percent, 2)
        else:  # indexed
            # indexed: percentage above base rate applied to linehaul
            # Default assume current index equals base -> no surcharge unless set.
            return 0.0

    def _rate_linehaul(self, entry: RateEntry, weight_lbs: int, distance_miles: Optional[float] = None) -> float:
        if entry.rate_unit == "cwt":
            linehaul = entry.rate * weight_lbs / 100.0
        elif entry.rate_unit == "per_mile":
            miles = distance_miles if distance_miles is not None else 500.0
            linehaul = entry.rate * miles
        else:  # flat
            linehaul = entry.rate
        min_charge = entry.min_charge or 0.0
        return round(max(linehaul, min_charge), 2)

    def _search_rate(self, client_id, carrier_id, origin_zip, dest_zip, freight_class, weight_lbs, ship_datetime):
        """Return dict with entry and amounts, or no_contract indicator."""
        if client_id not in self.config.clients:
            return self._refusal("client_not_found", f"No client {client_id}.", 404)
        if carrier_id not in self.config.carriers:
            return self._refusal("carrier_not_found", f"No carrier {carrier_id}.", 404)
        ship_date = ship_datetime[:10]
        contract = self._find_effective_contract(client_id, carrier_id, ship_date)
        if contract is None:
            return {"found": False, "no_contract": True,
                    "contract_id": None, "rate_entry_id": None, "quoted_linehaul": 0.0,
                    "quoted_fsc": 0.0, "min_charge": 0.0, "quoted_total": 0.0,
                    "origin_zone": None, "dest_zone": None, "freight_class": freight_class,
                    "rate_unit": None, "quoted_rate": 0.0}
        oz = _zone(origin_zip)
        dz = _zone(dest_zip)
        entry = None
        for e in self.config.rate_entries.values():
            if e.contract_id != contract.contract_id:
                continue
            if e.origin_zone != oz or e.dest_zone != dz:
                continue
            if abs(e.freight_class - freight_class) > 1e-9:
                continue
            if e.min_weight_lbs <= weight_lbs <= e.max_weight_lbs:
                entry = e
                break
        if entry is None:
            return {"found": False, "no_contract": False,
                    "contract_id": contract.contract_id, "rate_entry_id": None,
                    "quoted_linehaul": 0.0, "quoted_fsc": 0.0, "min_charge": 0.0,
                    "quoted_total": 0.0, "origin_zone": oz, "dest_zone": dz,
                    "freight_class": freight_class, "rate_unit": None, "quoted_rate": 0.0}
        linehaul = self._rate_linehaul(entry, weight_lbs)
        fsc = self._calculate_fsc(contract, linehaul, ship_date)
        min_charge = entry.min_charge or 0.0
        return {"found": True, "no_contract": False,
                "contract_id": contract.contract_id, "rate_entry_id": entry.rate_entry_id,
                "origin_zone": oz, "dest_zone": dz, "freight_class": freight_class,
                "rate_unit": entry.rate_unit, "quoted_rate": entry.rate,
                "min_charge": min_charge, "quoted_linehaul": linehaul, "quoted_fsc": fsc,
                "quoted_total": round(linehaul + fsc, 2)}

    def _validate_accessorials(self, billed_accessorials: List[str]) -> tuple:
        """Return (recognized_amount, findings_list)."""
        recognized = []
        unrecognized = []
        for code in billed_accessorials:
            if code in ACCESSORIAL_CODES:
                recognized.append(code)
            else:
                unrecognized.append(code)
        recognized_amount = sum(ACCESSORIAL_DEFAULT_RATES.get(c, 0.0) for c in recognized)
        return round(recognized_amount, 2), unrecognized

    def _duplicate_candidate(self, carrier_id: str, pro_number: str, exclude_id: Optional[str],
                             bill_date: str) -> Optional[FreightBill]:
        lookback = self._policy().duplicate_lookback_days
        for fb in self.config.freight_bills.values():
            if exclude_id and fb.freight_bill_id == exclude_id:
                continue
            if fb.carrier_id != carrier_id or fb.pro_number != pro_number:
                continue
            if _date_diff(bill_date, fb.bill_date) > lookback:
                continue
            return fb
        return None

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------
    @tool
    def get_desk_profile(self) -> dict:
        """Return the desk identity, policy windows, and simulated today.

        Returns:
            Dictionary with bureau identity and policy windows.
        """
        p = self.config.profile
        return {
            "bureau_id": p.bureau_id,
            "bureau_name": p.bureau_name,
            "base_currency": p.base_currency,
            "policy_windows": {
                "net_days": p.policy_windows.net_days,
                "days_before_due": p.policy_windows.days_before_due,
                "claim_response_days": p.policy_windows.claim_response_days,
                "batch_day_of_week": p.policy_windows.batch_day_of_week,
                "statement_day_of_month": p.policy_windows.statement_day_of_month,
                "duplicate_lookback_days": p.policy_windows.duplicate_lookback_days,
                "late_interest_rate": p.policy_windows.late_interest_rate,
            },
            "today": p.today,
        }

    @tool
    def get_reference_data(self, table: str, query: Optional[str] = None,
                           limit: int = 50) -> dict:
        """Return a seeded reference table filtered by query.

        Args:
            table: Reference table name.
            query: Free-text filter.
            limit: Max rows to return.

        Returns:
            Dictionary with the table rows.
        """
        table = table if table is not None else ""
        query = query if query is not None else ""
        limit = limit if limit is not None else 50
        tables = {
            "nmfc_classes": {"type": "rows", "rows": [{"code": c} for c in NMFC_CLASSES]},
            "accessorial_codes": {"type": "rows",
                                  "rows": [{"code": c, "description": v["description"], "unit": v["unit"]}
                                           for c, v in sorted(ACCESSORIAL_CODES.items())]},
            "fsc_methods": {"type": "rows", "rows": [{"code": c} for c in FSC_METHODS]},
            "freight_bill_statuses": {"type": "rows", "rows": [{"code": c} for c in FREIGHT_BILL_STATUSES]},
            "audit_result_codes": {"type": "rows", "rows": [{"code": c} for c in AUDIT_RESULT_CODES]},
            "overcharge_claim_statuses": {"type": "rows", "rows": [{"code": c} for c in OVERCHARGE_CLAIM_STATUSES]},
            "settlement_statuses": {"type": "rows", "rows": [{"code": c} for c in SETTLEMENT_STATUSES]},
            "bill_types": {"type": "rows", "rows": [{"code": c} for c in BILL_TYPES]},
            "rate_modes": {"type": "rows", "rows": [{"code": c} for c in RATE_MODES]},
            "rate_units": {"type": "rows", "rows": [{"code": c} for c in RATE_UNITS]},
            "terms": {"type": "rows", "rows": [{"key": k, "value": v} for k, v in sorted(TERMS.items())]},
        }
        if table not in tables:
            return self._refusal("unknown_reference_table", f"No reference table named '{table}'.", 400)
        rows = tables[table]["rows"]
        if query:
            rows = [r for r in rows if query.lower() in str(r).lower()]
        total = len(rows)
        rows = rows[:limit]
        return {"table": table, "items": rows, "total": total}

    @tool
    def list_clients(self, status: Optional[str] = None, query: Optional[str] = None,
                     limit: int = 50) -> dict:
        """List shipper clients.

        Args:
            status: Filter by active|inactive.
            query: Free-text search on name.
            limit: Max rows.

        Returns:
            Paginated list of client summaries.
        """
        limit = limit if limit is not None else 50
        items = []
        for c in self.config.clients.values():
            if status and c.status != status:
                continue
            if query and query.lower() not in c.name.lower():
                continue
            items.append(c)
        items.sort(key=lambda c: c.created_at, reverse=True)
        total = len(items)
        rows = items[:limit]
        result = [{
            "client_id": c.client_id, "name": c.name, "address": c.address,
            "contact": c.contact, "liability_limit_usd": _money(c.liability_limit_usd),
            "status": c.status,
        } for c in sorted(rows, key=lambda x: x.name)]
        return {"total": total, "items": result, "next_page": None}

    @tool
    def get_client(self, client_id: str) -> dict:
        """Read a single ClientShipper.

        Args:
            client_id: PK from list_clients.

        Returns:
            Client detail.
        """
        c = self.config.clients.get(client_id)
        if c is None:
            return self._refusal("client_not_found", f"No client {client_id}.", 404)
        return {
            "client_id": c.client_id, "name": c.name, "address": c.address,
            "contact": c.contact, "liability_limit_usd": _money(c.liability_limit_usd),
            "status": c.status, "created_at": c.created_at,
        }

    @tool
    def create_client(self, name: str, address: str = None, contact: str = None,
                      liability_limit_usd: float = 100000.00) -> dict:
        """Onboard a new shipper client.

        Args:
            name: Legal shipper name.
            address: Billing address.
            contact: Contact email/person.
            liability_limit_usd: Per-shipment liability cap.

        Returns:
            Created client detail.
        """
        if not name:
            return self._refusal("validation_error", "name is required.", 400)
        if liability_limit_usd is not None and liability_limit_usd <= 0:
            return self._refusal("validation_error", "liability_limit_usd must be positive.", 400)
        cid = self._next_id("cli_")
        lim = liability_limit_usd if liability_limit_usd is not None else 100000.00
        client = ClientShipper(
            client_id=cid, name=name, address=address if address is not None else "",
            contact=contact if contact is not None else "",
            liability_limit_usd=lim, status="active", created_at=_now(self.config))
        self.config.clients[cid] = client
        self._log_event(cid, "created", "create_client", cid)
        return {
            "client_id": cid, "name": name, "address": client.address, "contact": client.contact,
            "liability_limit_usd": _money(lim), "status": "active", "created_at": client.created_at,
        }

    @tool
    def list_carriers(self, mode: Optional[str] = None, status: Optional[str] = None,
                      limit: int = 50) -> dict:
        """List carriers.

        Args:
            mode: Filter by LTL|TL.
            status: Filter by active|inactive.
            limit: Max rows.

        Returns:
            Paginated list of carrier summaries.
        """
        limit = limit if limit is not None else 50
        items = []
        for c in self.config.carriers.values():
            if status and c.status != status:
                continue
            if mode and mode not in ("LTL", "TL", "both"):
                return self._refusal("validation_error", f"Unknown mode {mode}.", 400)
            items.append(c)
        items.sort(key=lambda c: c.name)
        total = len(items)
        rows = items[:limit]
        result = [{
            "carrier_id": c.carrier_id, "name": c.name, "mc_number": c.mc_number,
            "scac_code": c.scac_code, "edi_partner_id": c.edi_partner_id,
            "payment_method": c.payment_method, "remit_to": c.remit_to, "status": c.status,
        } for c in rows]
        return {"total": total, "items": result, "next_page": None}

    @tool
    def get_carrier(self, carrier_id: str) -> dict:
        """Read a single Carrier.

        Args:
            carrier_id: PK from list_carriers.

        Returns:
            Carrier detail.
        """
        c = self.config.carriers.get(carrier_id)
        if c is None:
            return self._refusal("carrier_not_found", f"No carrier {carrier_id}.", 404)
        return {
            "carrier_id": c.carrier_id, "name": c.name, "mc_number": c.mc_number,
            "scac_code": c.scac_code, "edi_partner_id": c.edi_partner_id,
            "payment_method": c.payment_method, "remit_to": c.remit_to,
            "status": c.status, "created_at": c.created_at,
        }

    @tool
    def list_rate_contracts(self, client_id: Optional[str] = None, carrier_id: Optional[str] = None,
                            status: Optional[str] = None, limit: int = 50) -> dict:
        """List rate contracts.

        Args:
            client_id: Filter by client.
            carrier_id: Filter by carrier.
            status: Filter by active|inactive.
            limit: Max rows.

        Returns:
            Paginated list of contract summaries.
        """
        limit = limit if limit is not None else 50
        items = []
        for c in self.config.contracts.values():
            if client_id and c.client_id != client_id:
                continue
            if carrier_id and c.carrier_id != carrier_id:
                continue
            if status and c.status != status:
                continue
            items.append(c)
        items.sort(key=lambda c: c.effective_date, reverse=True)
        total = len(items)
        rows = items[:limit]
        result = [{
            "contract_id": c.contract_id, "client_id": c.client_id, "carrier_id": c.carrier_id,
            "name": c.name, "mode": c.mode, "effective_date": c.effective_date,
            "expires_date": c.expires_date, "fsc_method": c.fsc_method,
            "fsc_base_rate": _money(c.fsc_base_rate), "fsc_percent": _money(c.fsc_percent),
            "bill_types_allowed": list(c.bill_types_allowed), "status": c.status,
        } for c in rows]
        return {"total": total, "items": result, "next_page": None}

    @tool
    def get_rate_contract(self, contract_id: str) -> dict:
        """Read a full RateContract with its RateEntry rows.

        Args:
            contract_id: PK from list_rate_contracts.

        Returns:
            Contract with rate_entries.
        """
        c = self.config.contracts.get(contract_id)
        if c is None:
            return self._refusal("contract_not_found", f"No contract {contract_id}.", 404)
        entries = sorted(
            [e for e in self.config.rate_entries.values() if e.contract_id == contract_id],
            key=lambda e: (e.origin_zone, e.dest_zone, e.freight_class, e.min_weight_lbs))
        return {
            "contract_id": c.contract_id, "client_id": c.client_id, "carrier_id": c.carrier_id,
            "name": c.name, "mode": c.mode, "effective_date": c.effective_date,
            "expires_date": c.expires_date, "fsc_method": c.fsc_method,
            "fsc_base_rate": _money(c.fsc_base_rate), "fsc_percent": _money(c.fsc_percent),
            "bill_types_allowed": list(c.bill_types_allowed), "status": c.status,
            "rate_entries": [{
                "rate_entry_id": e.rate_entry_id, "contract_id": e.contract_id,
                "origin_zone": e.origin_zone, "dest_zone": e.dest_zone,
                "freight_class": e.freight_class, "min_weight_lbs": e.min_weight_lbs,
                "max_weight_lbs": e.max_weight_lbs, "rate": _money(e.rate),
                "rate_unit": e.rate_unit,
                "min_charge": _money(e.min_charge) if e.min_charge is not None else None,
                "accessorials_included": list(e.accessorials_included),
            } for e in entries],
        }

    @tool
    def create_rate_contract(self, client_id: str, carrier_id: str, name: str = None,
                             mode: str = "LTL", effective_date: str = None,
                             expires_date: str = None, fsc_method: str = "indexed",
                             fsc_base_rate: float = 4.00, fsc_percent: float = 0.0,
                             bill_types_allowed: list = None) -> dict:
        """Onboard a negotiated rate contract.

        Args:
            client_id: FK from list_clients.
            carrier_id: FK from list_carriers.
            name: Contract display name.
            mode: LTL|TL|both.
            effective_date: ISO-8601 start date.
            expires_date: ISO-8601 end date.
            fsc_method: indexed|flat_percent|contract_table.
            fsc_base_rate: Fuel index base.
            fsc_percent: FSC percent for flat_percent.
            bill_types_allowed: List of allowed bill types.

        Returns:
            Created contract.
        """
        if client_id not in self.config.clients:
            return self._refusal("validation_error", "client_id not found.", 400)
        if carrier_id not in self.config.carriers:
            return self._refusal("validation_error", "carrier_id not found.", 400)
        if not name:
            return self._refusal("validation_error", "name is required.", 400)
        try:
            _parse_date(effective_date)
            _parse_date(expires_date)
        except Exception:
            return self._refusal("validation_error", "invalid date.", 400)
        if _date_diff(expires_date, effective_date) <= 0:
            return self._refusal("validation_error", "effective_date must be before expires_date.", 400)
        if mode not in RATE_MODES:
            return self._refusal("validation_error", f"Unknown mode {mode}.", 400)
        if fsc_method not in FSC_METHODS:
            return self._refusal("validation_error", f"Unknown fsc_method {fsc_method}.", 400)
        if bill_types_allowed is None:
            bill_types_allowed = list(BILL_TYPES)
        for bt in bill_types_allowed:
            if bt not in BILL_TYPES:
                return self._refusal("validation_error", f"Unknown bill type {bt}.", 400)
        if fsc_base_rate is not None and fsc_base_rate < 0:
            return self._refusal("validation_error", "fsc_base_rate must be non-negative.", 400)
        if fsc_percent is not None and fsc_percent < 0:
            return self._refusal("validation_error", "fsc_percent must be non-negative.", 400)
        cid = self._next_id("rc_")
        contract = RateContract(
            contract_id=cid, client_id=client_id, carrier_id=carrier_id, name=name,
            mode=mode, effective_date=effective_date, expires_date=expires_date,
            fsc_method=fsc_method, fsc_base_rate=fsc_base_rate if fsc_base_rate is not None else 4.00,
            fsc_percent=fsc_percent if fsc_percent is not None else 0.0,
            bill_types_allowed=list(bill_types_allowed), status="active")
        self.config.contracts[cid] = contract
        self._log_event(cid, "created", "create_rate_contract", cid)
        return {
            "contract_id": cid, "client_id": client_id, "carrier_id": carrier_id,
            "name": name, "mode": mode, "effective_date": effective_date,
            "expires_date": expires_date, "fsc_method": fsc_method,
            "fsc_base_rate": _money(contract.fsc_base_rate), "fsc_percent": _money(contract.fsc_percent),
            "bill_types_allowed": list(contract.bill_types_allowed), "status": "active",
            "rate_entries": [],
        }

    @tool
    def add_rate_entry(self, contract_id: str, origin_zone: str, dest_zone: str,
                       freight_class: float, min_weight_lbs: int, max_weight_lbs: int,
                       rate: float, rate_unit: str = "cwt", min_charge: float = None) -> dict:
        """Add a pricing row to a contract.

        Args:
            contract_id: FK from list_rate_contracts.
            origin_zone: 3-digit origin zip prefix.
            dest_zone: 3-digit destination zip prefix.
            freight_class: NMFC class.
            min_weight_lbs: Weight-break lower bound.
            max_weight_lbs: Weight-break upper bound.
            rate: USD rate.
            rate_unit: cwt|per_mile|flat.
            min_charge: LTL minimum charge.

        Returns:
            Created rate entry.
        """
        if contract_id not in self.config.contracts:
            return self._refusal("contract_not_found", f"No contract {contract_id}.", 404)
        if rate_unit not in RATE_UNITS:
            return self._refusal("validation_error", f"Unknown rate_unit {rate_unit}.", 400)
        if freight_class not in NMFC_CLASSES and not any(abs(freight_class - c) < 1e-9 for c in NMFC_CLASSES):
            return self._refusal("validation_error", f"Unrecognized NMFC class {freight_class}.", 400)
        if min_weight_lbs < 0 or max_weight_lbs < min_weight_lbs:
            return self._refusal("validation_error", "Invalid weight break.", 400)
        if rate is None or rate < 0:
            return self._refusal("validation_error", "rate must be non-negative.", 400)
        if min_charge is not None and min_charge < 0:
            return self._refusal("validation_error", "min_charge must be non-negative.", 400)
        # Overlap check
        for e in self.config.rate_entries.values():
            if e.contract_id != contract_id:
                continue
            if e.origin_zone != origin_zone or e.dest_zone != dest_zone:
                continue
            if abs(e.freight_class - freight_class) > 1e-9:
                continue
            if not (max_weight_lbs < e.min_weight_lbs or min_weight_lbs > e.max_weight_lbs):
                return self._refusal("overlapping_rate_entry",
                                     f"Weight break overlaps existing entry for {origin_zone}->{dest_zone} class {freight_class}.",
                                     409)
        re_id = self._next_re()
        entry = RateEntry(
            rate_entry_id=re_id, contract_id=contract_id, origin_zone=origin_zone,
            dest_zone=dest_zone, freight_class=freight_class,
            min_weight_lbs=min_weight_lbs, max_weight_lbs=max_weight_lbs,
            rate=rate, rate_unit=rate_unit, min_charge=min_charge,
            accessorials_included=[])
        self.config.rate_entries[re_id] = entry
        self._log_event(re_id, "created", "add_rate_entry", re_id)
        return {
            "rate_entry_id": re_id, "contract_id": contract_id, "origin_zone": origin_zone,
            "dest_zone": dest_zone, "freight_class": freight_class,
            "min_weight_lbs": min_weight_lbs, "max_weight_lbs": max_weight_lbs,
            "rate": _money(rate), "rate_unit": rate_unit,
            "min_charge": _money(min_charge) if min_charge is not None else None,
            "accessorials_included": [],
        }

    @tool
    def search_rates(self, client_id: str, carrier_id: str, origin_zip: str, dest_zip: str,
                     freight_class: float, weight_lbs: int, ship_datetime: str) -> dict:
        """Look up the applicable rate for a lane x weight x class.

        Args:
            client_id: FK from list_clients.
            carrier_id: FK from list_carriers.
            origin_zip: Origin zip.
            dest_zip: Destination zip.
            freight_class: NMFC class.
            weight_lbs: Gross weight.
            ship_datetime: ISO-8601 ship datetime.

        Returns:
            Rate quote dictionary.
        """
        if client_id not in self.config.clients:
            return self._refusal("client_not_found", f"No client {client_id}.", 404)
        if carrier_id not in self.config.carriers:
            return self._refusal("carrier_not_found", f"No carrier {carrier_id}.", 404)
        result = self._search_rate(client_id, carrier_id, origin_zip, dest_zip,
                                   freight_class, weight_lbs, ship_datetime)
        if "error" in result:
            return result
        return {
            "contract_id": result.get("contract_id"), "rate_entry_id": result.get("rate_entry_id"),
            "origin_zone": result.get("origin_zone"), "dest_zone": result.get("dest_zone"),
            "freight_class": result.get("freight_class"), "rate_unit": result.get("rate_unit"),
            "quoted_rate": _money(result.get("quoted_rate", 0)),
            "min_charge": _money(result.get("min_charge", 0)),
            "quoted_linehaul": _money(result.get("quoted_linehaul", 0)),
            "quoted_fsc": _money(result.get("quoted_fsc", 0)),
            "quoted_total": _money(result.get("quoted_total", 0)),
            "found": result.get("found", False), "no_contract": result.get("no_contract", False),
        }

    @tool
    def receive_freight_bill(self, carrier_id: str, pro_number: str, invoice_number: str = None,
                             edi_210_control: str = None, client_id: str = None,
                             bill_type: str = None, bill_date: str = None, origin_zip: str = None,
                             dest_zip: str = None, pieces: int = None, gross_weight_lbs: int = None,
                             freight_class: float = None, freight_charges: float = None,
                             fuel_surcharge: float = None, accessorial_charges: float = None,
                             shipment_reference: str = None) -> dict:
        """Intake an EDI-210 freight bill.

        Args:
            carrier_id: FK from list_carriers.
            pro_number: Carrier PRO number.
            invoice_number: Carrier invoice number.
            edi_210_control: EDI interchange control number.
            client_id: FK from list_clients.
            bill_type: prepaid|collect|third_party.
            bill_date: ISO-8601 bill date.
            origin_zip: Origin zip.
            dest_zip: Destination zip.
            pieces: Positive piece count.
            gross_weight_lbs: Positive gross weight.
            freight_class: NMFC class.
            freight_charges: Billed linehaul.
            fuel_surcharge: Billed FSC.
            accessorial_charges: Billed accessorials.
            shipment_reference: Optional shipper reference.

        Returns:
            Created freight bill.
        """
        if carrier_id not in self.config.carriers:
            return self._refusal("carrier_not_found", f"No carrier {carrier_id}.", 404)
        if client_id not in self.config.clients:
            return self._refusal("client_not_found", f"No client {client_id}.", 404)
        if not pro_number:
            return self._refusal("validation_error", "pro_number is required.", 400)
        if bill_type not in BILL_TYPES:
            return self._refusal("validation_error", f"Unknown bill_type {bill_type}.", 400)
        try:
            _parse_date(bill_date)
        except Exception:
            return self._refusal("validation_error", "invalid bill_date.", 400)
        if pieces is None or pieces <= 0:
            return self._refusal("validation_error", "pieces must be positive.", 400)
        if gross_weight_lbs is None or gross_weight_lbs <= 0:
            return self._refusal("validation_error", "gross_weight_lbs must be positive.", 400)
        if freight_class not in NMFC_CLASSES and not any(abs(freight_class - c) < 1e-9 for c in NMFC_CLASSES):
            return self._refusal("validation_error", f"Unrecognized NMFC class {freight_class}.", 400)
        if freight_charges is None or freight_charges < 0:
            return self._refusal("validation_error", "freight_charges must be non-negative.", 400)
        fsc = fuel_surcharge if fuel_surcharge is not None else 0.0
        acc = accessorial_charges if accessorial_charges is not None else 0.0
        if fsc < 0 or acc < 0:
            return self._refusal("validation_error", "charges must be non-negative.", 400)

        # Duplicate check
        dup = self._duplicate_candidate(carrier_id, pro_number, None, bill_date)
        if dup is not None:
            return self._refusal(
                "duplicate_freight_bill",
                f"Freight bill {pro_number} from {carrier_id} was already received as {dup.freight_bill_id} "
                f"within the {self._policy().duplicate_lookback_days}-day duplicate window.",
                duplicate_of=dup.freight_bill_id, status=409)

        fb_id = self._next_fb()
        shp_id = self._next_shp()
        due = self._due_date(bill_date)
        total = round(freight_charges + fsc + acc, 2)
        ship_datetime = self._ship_datetime_for(bill_date)

        shipment = Shipment(
            shipment_id=shp_id, freight_bill_id=fb_id, client_id=client_id, carrier_id=carrier_id,
            pro_number=pro_number, bill_type=bill_type, bill_date=bill_date,
            ship_datetime=ship_datetime, origin_zip=origin_zip, destination_zip=dest_zip,
            stops=1, pieces=pieces, handling_unit="PALLET", gross_weight_lbs=gross_weight_lbs,
            freight_class=freight_class, declared_value=0.0, created_at=_now(self.config))
        bill = FreightBill(
            freight_bill_id=fb_id, carrier_id=carrier_id, client_id=client_id, shipment_id=shp_id,
            pro_number=pro_number, invoice_number=invoice_number if invoice_number is not None else "",
            edi_210_control=edi_210_control if edi_210_control is not None else "",
            bill_type=bill_type, bill_date=bill_date, due_date=due,
            freight_charges=freight_charges, fuel_surcharge=fsc, accessorial_charges=acc,
            total_billed=total, total_audited=None, variance=None, status="received",
            decision=None, audit_result_id=None, approved_at=None, settlement_id=None,
            settlement_line_id=None, created_at=_now(self.config), updated_at=_now(self.config))
        self.config.shipments[shp_id] = shipment
        self.config.freight_bills[fb_id] = bill
        self._log_event(fb_id, "created", "receive_freight_bill", fb_id)
        return {
            "freight_bill_id": fb_id, "carrier_id": carrier_id, "client_id": client_id,
            "pro_number": pro_number, "invoice_number": bill.invoice_number,
            "edi_210_control": bill.edi_210_control, "bill_type": bill_type,
            "bill_date": bill_date, "due_date": due, "freight_charges": _money(freight_charges),
            "fuel_surcharge": _money(fsc), "accessorial_charges": _money(acc),
            "total_billed": _money(total), "status": "received", "decision": None,
            "created_at": bill.created_at,
        }

    @tool
    def get_freight_bill(self, freight_bill_id: str) -> dict:
        """Read a full FreightBill with its AuditResult, Decision, and Shipment.

        Args:
            freight_bill_id: PK from list_freight_bills.

        Returns:
            Freight bill detail.
        """
        fb = self.config.freight_bills.get(freight_bill_id)
        if fb is None:
            return self._refusal("freight_bill_not_found", f"No freight bill {freight_bill_id}.", 404)
        return self._freight_bill_detail(fb)

    def _freight_bill_detail(self, fb: FreightBill) -> dict:
        shp = self.config.shipments.get(fb.shipment_id)
        result = {
            "freight_bill_id": fb.freight_bill_id, "carrier_id": fb.carrier_id,
            "client_id": fb.client_id, "pro_number": fb.pro_number,
            "invoice_number": fb.invoice_number, "edi_210_control": fb.edi_210_control,
            "bill_type": fb.bill_type, "bill_date": fb.bill_date, "due_date": fb.due_date,
            "freight_charges": _money(fb.freight_charges), "fuel_surcharge": _money(fb.fuel_surcharge),
            "accessorial_charges": _money(fb.accessorial_charges), "total_billed": _money(fb.total_billed),
            "total_audited": _money(fb.total_audited) if fb.total_audited is not None else None,
            "variance": _money(fb.variance) if fb.variance is not None else None,
            "status": fb.status, "decision": fb.decision,
            "settlement_id": fb.settlement_id, "created_at": fb.created_at, "updated_at": fb.updated_at,
        }
        if shp is not None:
            result["shipment"] = {
                "shipment_id": shp.shipment_id, "origin_zip": shp.origin_zip,
                "destination_zip": shp.destination_zip, "gross_weight_lbs": shp.gross_weight_lbs,
                "freight_class": shp.freight_class,
            }
        ar = self.config.audit_results.get(fb.audit_result_id) if fb.audit_result_id else None
        if ar is not None:
            result["audit_result"] = {
                "audit_result_id": ar.audit_result_id, "overall": ar.overall,
                "rate_matched": ar.rate_matched, "rated_linehaul": _money(ar.rated_linehaul),
                "rated_fsc": _money(ar.rated_fsc), "rated_accessorials": _money(ar.rated_accessorials),
                "audited_total": _money(ar.audited_total), "variance": _money(ar.variance),
                "findings": [f.model_dump() for f in ar.findings], "processed_at": ar.processed_at,
            }
        line = self.config.settlement_lines.get(fb.settlement_line_id) if fb.settlement_line_id else None
        if line is not None:
            result["settlement_line"] = {
                "settlement_line_id": line.settlement_line_id, "amount": _money(line.amount),
                "status": line.status,
            }
        return result

    @tool
    def list_freight_bills(self, carrier_id: str = None, status: str = None, client_id: str = None,
                           bill_date_after: str = None, bill_date_before: str = None,
                           limit: int = 50) -> dict:
        """List the freight bill work queue.

        Args:
            carrier_id: Filter by carrier.
            status: Filter by status.
            client_id: Filter by client.
            bill_date_after: Inclusive lower bound.
            bill_date_before: Inclusive upper bound.
            limit: Max rows.

        Returns:
            Paginated list of freight bill summaries.
        """
        limit = limit if limit is not None else 50
        items = []
        for fb in self.config.freight_bills.values():
            if carrier_id and fb.carrier_id != carrier_id:
                continue
            if status and fb.status != status:
                continue
            if client_id and fb.client_id != client_id:
                continue
            if bill_date_after and _date_diff(fb.bill_date, bill_date_after) < 0:
                continue
            if bill_date_before and _date_diff(fb.bill_date, bill_date_before) > 0:
                continue
            items.append(fb)
        items.sort(key=lambda fb: fb.bill_date, reverse=True)
        total = len(items)
        rows = items[:limit]
        result = [{
            "freight_bill_id": fb.freight_bill_id, "carrier_id": fb.carrier_id,
            "client_id": fb.client_id, "pro_number": fb.pro_number,
            "bill_date": fb.bill_date, "due_date": fb.due_date,
            "total_billed": _money(fb.total_billed),
            "total_audited": _money(fb.total_audited) if fb.total_audited is not None else None,
            "status": fb.status, "decision": fb.decision,
        } for fb in rows]
        return {"total": total, "items": result, "next_page": None}

    @tool
    def audit_freight_bill(self, freight_bill_id: str) -> dict:
        """Audit a received freight bill against the rate contract.

        Args:
            freight_bill_id: PK from list_freight_bills (must be received).

        Returns:
            Audit result and routing decision.
        """
        fb = self.config.freight_bills.get(freight_bill_id)
        if fb is None:
            return self._refusal("freight_bill_not_found", f"No freight bill {freight_bill_id}.", 404)
        if fb.status != "received":
            return self._refusal("invalid_freight_bill_status",
                                 f"Freight bill {freight_bill_id} must be in status received to audit; "
                                 f"current status {fb.status}.", 409)
        shp = self.config.shipments.get(fb.shipment_id)
        ship_date = shp.ship_datetime[:10]
        findings = []
        overall = "pass"
        decision = "approved"
        duplicate_of = None
        rate_matched = True
        rated_linehaul = 0.0
        rated_fsc = 0.0
        rated_accessorials = 0.0
        audited_total = 0.0
        error_found = False

        # (2) Duplicate check excluding self
        dup = self._duplicate_candidate(fb.carrier_id, fb.pro_number, fb.freight_bill_id, fb.bill_date)
        if dup is not None:
            duplicate_of = dup.freight_bill_id
            overall = "reject"
            decision = "duplicate"
            fb.status = "rejected"
            fb.decision = "duplicate"
            fb.total_audited = 0.0
            fb.variance = fb.total_billed
            ar = AuditResult(
                audit_result_id=self._next_ar(), freight_bill_id=fb.freight_bill_id,
                overall="reject",
                findings=[Finding(code="DUPLICATE", severity="error", line_ref="210",
                                  billed=fb.total_billed, audited=0.0, difference=fb.total_billed)],
                rate_matched=False, duplicate_of=duplicate_of, rated_linehaul=0.0,
                rated_fsc=0.0, rated_accessorials=0.0, audited_total=0.0,
                variance=fb.total_billed, processed_at=_now(self.config))
            self.config.audit_results[ar.audit_result_id] = ar
            fb.audit_result_id = ar.audit_result_id
            fb.updated_at = _now(self.config)
            self._log_event(fb.freight_bill_id, "status_changed", "audit_freight_bill", "rejected:duplicate")
            return {
                "freight_bill_id": fb.freight_bill_id, "status": fb.status, "decision": fb.decision,
                "duplicate_of": duplicate_of,
                "audit_result": {
                    "audit_result_id": ar.audit_result_id, "overall": ar.overall,
                    "rate_matched": False, "rated_linehaul": "0.00", "rated_fsc": "0.00",
                    "rated_accessorials": "0.00", "audited_total": "0.00",
                    "variance": _money(fb.variance),
                    "findings": [f.model_dump() for f in ar.findings],
                    "processed_at": ar.processed_at,
                },
            }

        # (1) Effective contract lookup
        contract = self._find_effective_contract(fb.client_id, fb.carrier_id, ship_date)
        if contract is None:
            overall = "reject"
            decision = "no_contract"
            fb.status = "rejected"
            fb.decision = "no_contract"
            fb.total_audited = 0.0
            fb.variance = fb.total_billed
            ar = AuditResult(
                audit_result_id=self._next_ar(), freight_bill_id=fb.freight_bill_id,
                overall="reject",
                findings=[Finding(code="NO_CONTRACT", severity="error", line_ref="210",
                                  billed=fb.total_billed, audited=0.0, difference=fb.total_billed)],
                rate_matched=False, duplicate_of=None, rated_linehaul=0.0,
                rated_fsc=0.0, rated_accessorials=0.0, audited_total=0.0,
                variance=fb.total_billed, processed_at=_now(self.config))
            self.config.audit_results[ar.audit_result_id] = ar
            fb.audit_result_id = ar.audit_result_id
            fb.updated_at = _now(self.config)
            self._log_event(fb.freight_bill_id, "status_changed", "audit_freight_bill", "rejected:no_contract")
            return {
                "freight_bill_id": fb.freight_bill_id, "status": fb.status, "decision": fb.decision,
                "audit_result": {
                    "audit_result_id": ar.audit_result_id, "overall": ar.overall,
                    "rate_matched": False, "rated_linehaul": "0.00", "rated_fsc": "0.00",
                    "rated_accessorials": "0.00", "audited_total": "0.00",
                    "variance": _money(fb.variance),
                    "findings": [f.model_dump() for f in ar.findings],
                    "processed_at": ar.processed_at,
                },
            }

        # Bill type allowed check
        if fb.bill_type not in contract.bill_types_allowed:
            overall = "reject"
            decision = "no_contract"
            fb.status = "rejected"
            fb.decision = "no_contract"
            fb.total_audited = 0.0
            fb.variance = fb.total_billed
            ar = AuditResult(
                audit_result_id=self._next_ar(), freight_bill_id=fb.freight_bill_id,
                overall="reject",
                findings=[Finding(code="NO_CONTRACT", severity="error", line_ref="210",
                                  billed=fb.total_billed, audited=0.0, difference=fb.total_billed)],
                rate_matched=False, duplicate_of=None, rated_linehaul=0.0,
                rated_fsc=0.0, rated_accessorials=0.0, audited_total=0.0,
                variance=fb.total_billed, processed_at=_now(self.config))
            self.config.audit_results[ar.audit_result_id] = ar
            fb.audit_result_id = ar.audit_result_id
            fb.updated_at = _now(self.config)
            self._log_event(fb.freight_bill_id, "status_changed", "audit_freight_bill", "rejected:no_contract")
            return {
                "freight_bill_id": fb.freight_bill_id, "status": fb.status, "decision": fb.decision,
                "audit_result": {
                    "audit_result_id": ar.audit_result_id, "overall": ar.overall,
                    "rate_matched": False, "rated_linehaul": "0.00", "rated_fsc": "0.00",
                    "rated_accessorials": "0.00", "audited_total": "0.00",
                    "variance": _money(fb.variance),
                    "findings": [f.model_dump() for f in ar.findings],
                    "processed_at": ar.processed_at,
                },
            }

        # (3) Re-rate via search_rates on the audited weight/class
        rate_result = self._search_rate(fb.client_id, fb.carrier_id,
                                        shp.origin_zip, shp.destination_zip,
                                        shp.freight_class, shp.gross_weight_lbs,
                                        shp.ship_datetime)
        entry_found = rate_result.get("found", False)
        rated_linehaul = rate_result.get("quoted_linehaul", 0.0)
        rated_fsc = rate_result.get("quoted_fsc", 0.0)
        # No entry found : treat as no payable contract for this lane
        if not entry_found:
            rated_linehaul = 0.0
            rated_fsc = 0.0
            findings.append(Finding(code="NO_CONTRACT", severity="error", line_ref="410",
                                    billed=fb.freight_charges, audited=0.0,
                                    difference=fb.freight_charges))
            overall = "reject"
            decision = "no_contract"
            error_found = True

        # Accessorials: only recognized codes on account; unrecognized flagged.
        # FreightBill does not carry an accessorial code list; use accessorial_charges as billed.
        rated_accessorials = round(fb.accessorial_charges, 2)
        findings.append(Finding(code="OK", severity="info", line_ref="accessorial",
                                billed=fb.accessorial_charges, audited=rated_accessorials,
                                difference=round(fb.accessorial_charges - rated_accessorials, 2)))

        # Rate difference
        if entry_found:
            if abs(rated_linehaul - fb.freight_charges) > 0.005:
                findings.append(Finding(
                    code="RATE_DIFF", severity="error", line_ref="7001*PAC",
                    billed=fb.freight_charges, audited=rated_linehaul,
                    difference=round(fb.freight_charges - rated_linehaul, 2)))
                error_found = True
                if decision == "approved":
                    decision = "rate_difference"
            if abs(rated_fsc - fb.fuel_surcharge) > 0.005:
                findings.append(Finding(
                    code="FSC_DIFF", severity="warning", line_ref="FSC",
                    billed=fb.fuel_surcharge, audited=rated_fsc,
                    difference=round(fb.fuel_surcharge - rated_fsc, 2)))
            else:
                rate_matched = rate_matched and True

        # Weight/class discrepancy vs contract weight break
        if entry_found:
            entry = self.config.rate_entries.get(rate_result.get("rate_entry_id"))
            if entry is not None:
                rated_min = entry.min_weight_lbs
                rated_max = entry.max_weight_lbs
                if not (rated_min <= shp.gross_weight_lbs <= rated_max):
                    findings.append(Finding(
                        code="WEIGHT_DIFF", severity="warning", line_ref="210*2",
                        billed=float(shp.gross_weight_lbs), audited=float(shp.gross_weight_lbs),
                        difference=0.0))
                if abs(entry.freight_class - shp.freight_class) > 1e-9:
                    findings.append(Finding(
                        code="CLASS_DIFF", severity="warning", line_ref="210*4",
                        billed=float(shp.freight_class), audited=float(entry.freight_class),
                        difference=0.0))

        # Liability cap warn
        client = self.config.clients.get(fb.client_id)
        if client and (shp.declared_value or 0) > client.liability_limit_usd:
            findings.append(Finding(
                code="LIABILITY_WARN", severity="info", line_ref="declared_value",
                billed=shp.declared_value, audited=client.liability_limit_usd,
                difference=round(shp.declared_value - client.liability_limit_usd, 2)))

        error_severity = any(f.severity == "error" for f in findings)
        if error_found or error_severity:
            overall = "hold"
            # Decision from dominant error finding
            for f in findings:
                if f.code in ("RATE_DIFF", "WEIGHT_DIFF", "CLASS_DIFF",
                              "UNRECOGNIZED_ACCESSORIAL", "DUPLICATE", "NO_CONTRACT"):
                    if f.code == "RATE_DIFF":
                        decision = "rate_difference"
                    elif f.code == "WEIGHT_DIFF":
                        decision = "weight_difference"
                    elif f.code == "CLASS_DIFF":
                        decision = "class_difference"
                    elif f.code == "UNRECOGNIZED_ACCESSORIAL":
                        decision = "unrecognized_accessorial"
                    break

        audited_total = round(rated_linehaul + rated_fsc + rated_accessorials, 2)
        rate_matched = (abs(rated_linehaul - fb.freight_charges) <= 0.005
                        and abs(rated_fsc - fb.fuel_surcharge) <= 0.005
                        and abs(rated_accessorials - fb.accessorial_charges) <= 0.005)
        variance = round(fb.total_billed - audited_total, 2)

        ar = AuditResult(
            audit_result_id=self._next_ar(), freight_bill_id=fb.freight_bill_id,
            overall=overall, findings=findings, rate_matched=rate_matched,
            duplicate_of=None, rated_linehaul=rated_linehaul, rated_fsc=rated_fsc,
            rated_accessorials=rated_accessorials, audited_total=audited_total,
            variance=variance, processed_at=_now(self.config))
        self.config.audit_results[ar.audit_result_id] = ar
        fb.audit_result_id = ar.audit_result_id
        fb.total_audited = audited_total
        fb.variance = variance
        fb.updated_at = _now(self.config)

        overcharge_claim_id = None
        if overall == "hold":
            fb.status = "in_dispute"
            fb.decision = decision
            # Auto-create a draft OverchargeClaim
            reason_map = {"rate_difference": "rate_difference",
                          "weight_difference": "weight_difference",
                          "class_difference": "class_difference",
                          "unrecognized_accessorial": "unrecognized_accessorial",
                          "duplicate": "duplicate_charge"}
            reason = reason_map.get(decision, "rate_difference")
            basis = next((f.code for f in findings if f.code != "OK" and f.code != "FSC_DIFF"
                          and f.code != "LIABILITY_WARN"), "RATE_DIFF")
            claim = OverchargeClaim(
                claim_id=self._next_ocl(), freight_bill_id=fb.freight_bill_id,
                carrier_id=fb.carrier_id, client_id=fb.client_id, amount=variance,
                reason=reason, basis=basis, status="draft",
                created_at=_now(self.config))
            self.config.overcharge_claims[claim.claim_id] = claim
            overcharge_claim_id = claim.claim_id
            self._log_event(claim.claim_id, "created", "audit_freight_bill", claim.claim_id)
        elif overall == "reject":
            fb.status = "rejected"
            fb.decision = decision
        else:
            fb.status = "audited"
            fb.decision = "approved"
        self._log_event(fb.freight_bill_id, "status_changed", "audit_freight_bill", fb.status)

        result = {
            "freight_bill_id": fb.freight_bill_id, "status": fb.status, "decision": fb.decision,
            "audit_result": {
                "audit_result_id": ar.audit_result_id, "overall": ar.overall,
                "rate_matched": ar.rate_matched, "rated_linehaul": _money(ar.rated_linehaul),
                "rated_fsc": _money(ar.rated_fsc), "rated_accessorials": _money(ar.rated_accessorials),
                "audited_total": _money(ar.audited_total), "variance": _money(ar.variance),
                "findings": [f.model_dump() for f in ar.findings],
                "processed_at": ar.processed_at,
            },
        }
        if overcharge_claim_id:
            result["overcharge_claim_id"] = overcharge_claim_id
        return result

    @tool
    def approve_freight_bill(self, freight_bill_id: str) -> dict:
        """Approve an audited clean bill or a disputed bill with resolved claim.

        Args:
            freight_bill_id: PK from list_freight_bills.

        Returns:
            Updated freight bill.
        """
        fb = self.config.freight_bills.get(freight_bill_id)
        if fb is None:
            return self._refusal("freight_bill_not_found", f"No freight bill {freight_bill_id}.", 404)
        if fb.status == "approved":
            return self._refusal("invalid_freight_bill_status", f"Freight bill {freight_bill_id} is already approved.", 409)
        if fb.status == "paid":
            return self._refusal("invalid_freight_bill_status", f"Freight bill {freight_bill_id} is already paid.", 409)
        if fb.status == "received":
            return self._refusal("invalid_freight_bill_status",
                                 f"Freight bill {freight_bill_id} must be audited before approval.", 409)
        if fb.status == "rejected":
            return self._refusal("invalid_freight_bill_status",
                                 f"Freight bill {freight_bill_id} is rejected and cannot be approved.", 409)
        if fb.status in ("audited",):
            fb.status = "approved"
            fb.decision = "approved"
            fb.approved_at = _now(self.config)
            fb.updated_at = _now(self.config)
            self._log_event(fb.freight_bill_id, "approved", "approve_freight_bill", fb.freight_bill_id)
            return {
                "freight_bill_id": fb.freight_bill_id, "status": fb.status, "decision": fb.decision,
                "approved_at": fb.approved_at,
                "total_audited": _money(fb.total_audited) if fb.total_audited is not None else None,
            }
        if fb.status == "in_dispute":
            # Must have a credited/closed claim
            claim = None
            for c in self.config.overcharge_claims.values():
                if c.freight_bill_id == fb.freight_bill_id:
                    claim = c
                    break
            if claim is None or claim.status not in ("credited", "closed"):
                cid = claim.claim_id if claim else "unknown"
                return self._refusal(
                    "invalid_freight_bill_status",
                    f"Cannot approve: bill is in_dispute with active overcharge claim {cid}.", 409)
            fb.status = "approved"
            fb.decision = "approved"
            fb.approved_at = _now(self.config)
            fb.updated_at = _now(self.config)
            self._log_event(fb.freight_bill_id, "approved", "approve_freight_bill", fb.freight_bill_id)
            return {
                "freight_bill_id": fb.freight_bill_id, "status": fb.status, "decision": fb.decision,
                "approved_at": fb.approved_at,
                "total_audited": _money(fb.total_audited) if fb.total_audited is not None else None,
            }
        return self._refusal("invalid_freight_bill_status",
                             f"Freight bill {freight_bill_id} cannot be approved from status {fb.status}.", 409)

    @tool
    def create_overcharge_claim(self, freight_bill_id: str, reason: str = None,
                                amount: float = None) -> dict:
        """Open a draft dispute for an in_dispute bill.

        Args:
            freight_bill_id: PK from list_freight_bills.
            reason: Claim reason.
            amount: Recovery sought; defaults to bill variance.

        Returns:
            Created claim.
        """
        fb = self.config.freight_bills.get(freight_bill_id)
        if fb is None:
            return self._refusal("freight_bill_not_found", f"No freight bill {freight_bill_id}.", 404)
        if fb.status != "in_dispute":
            return self._refusal("invalid_freight_bill_status",
                                 f"Freight bill {freight_bill_id} is not in_dispute.", 409)
        # Existing draft
        for c in self.config.overcharge_claims.values():
            if c.freight_bill_id == freight_bill_id and c.status == "draft":
                return self._refusal("duplicate_claim",
                                     f"Freight bill {freight_bill_id} already has a draft claim {c.claim_id}.", 409)
        reason = reason if reason is not None else "rate_difference"
        if reason not in ("rate_difference", "weight_difference", "class_difference",
                          "duplicate_charge", "unrecognized_accessorial"):
            return self._refusal("validation_error", f"Unknown reason {reason}.", 400)
        claim_amount = amount if amount is not None else (fb.variance if fb.variance is not None else 0.0)
        if claim_amount < 0:
            return self._refusal("validation_error", "amount must be non-negative.", 400)
        ar = self.config.audit_results.get(fb.audit_result_id) if fb.audit_result_id else None
        basis = "RATE_DIFF"
        if ar is not None:
            for f in ar.findings:
                if f.code not in ("OK", "FSC_DIFF", "LIABILITY_WARN"):
                    basis = f.code
                    break
        reason_map = {"weight_difference": "WEIGHT_DIFF", "class_difference": "CLASS_DIFF",
                      "duplicate_charge": "DUPLICATE", "unrecognized_accessorial": "UNRECOGNIZED_ACCESSORIAL",
                      "rate_difference": "RATE_DIFF"}
        basis = reason_map.get(reason, basis)
        cid = self._next_ocl()
        claim = OverchargeClaim(
            claim_id=cid, freight_bill_id=freight_bill_id, carrier_id=fb.carrier_id,
            client_id=fb.client_id, amount=claim_amount, reason=reason, basis=basis,
            status="draft", created_at=_now(self.config))
        self.config.overcharge_claims[cid] = claim
        self._log_event(cid, "created", "create_overcharge_claim", cid)
        return {
            "claim_id": cid, "freight_bill_id": freight_bill_id,
            "carrier_id": fb.carrier_id, "client_id": fb.client_id,
            "amount": _money(claim_amount), "reason": reason, "basis": basis,
            "status": "draft", "created_at": claim.created_at,
        }

    @tool
    def submit_overcharge_claim(self, claim_id: str) -> dict:
        """Submit a draft claim to the carrier, starting the response window.

        Args:
            claim_id: PK from list_overcharge_claims.

        Returns:
            Updated claim.
        """
        claim = self.config.overcharge_claims.get(claim_id)
        if claim is None:
            return self._refusal("claim_not_found", f"No claim {claim_id}.", 404)
        if claim.status != "draft":
            return self._refusal("invalid_claim_status",
                                 f"Claim {claim_id} must be draft to submit; current status {claim.status}.", 409)
        fb = self.config.freight_bills.get(claim.freight_bill_id)
        if fb is None or fb.status != "in_dispute":
            return self._refusal("invalid_freight_bill_status",
                                 f"Underlying bill {claim.freight_bill_id} is not in_dispute.", 409)
        claim.status = "submitted"
        claim.submitted_at = _now(self.config)
        claim.carrier_respond_due_at = _add_days(claim.submitted_at[:10],
                                                 self._policy().claim_response_days) + claim.submitted_at[10:]
        self._log_event(claim_id, "status_changed", "submit_overcharge_claim", "submitted")
        return {
            "claim_id": claim_id, "freight_bill_id": claim.freight_bill_id,
            "status": claim.status, "submitted_at": claim.submitted_at,
            "carrier_respond_due_at": claim.carrier_respond_due_at,
        }

    @tool
    def record_carrier_adjustment(self, claim_id: str, adjusted_amount: float = None,
                                  credit_reference: str = None) -> dict:
        """Record the carrier's acceptance of an overcharge claim.

        Args:
            claim_id: PK from list_overcharge_claims.
            adjusted_amount: Credit posted by carrier.
            credit_reference: Carrier credit memo reference.

        Returns:
            Updated claim.
        """
        claim = self.config.overcharge_claims.get(claim_id)
        if claim is None:
            return self._refusal("claim_not_found", f"No claim {claim_id}.", 404)
        if claim.status not in ("submitted", "adjustment_pending"):
            return self._refusal("invalid_claim_status",
                                 f"Claim {claim_id} must be submitted or adjustment_pending.", 409)
        adj = adjusted_amount if adjusted_amount is not None else claim.amount
        if adj < 0:
            return self._refusal("validation_error", "adjusted_amount must be non-negative.", 400)
        claim.status = "credited"
        claim.adjusted_amount = adj
        claim.credit_reference = credit_reference
        claim.resolved_at = _now(self.config)
        self._log_event(claim_id, "credited", "record_carrier_adjustment", claim_id)
        return {
            "claim_id": claim_id, "freight_bill_id": claim.freight_bill_id,
            "status": claim.status, "adjusted_amount": _money(adj),
            "credit_reference": credit_reference, "resolved_at": claim.resolved_at,
        }

    @tool
    def get_overcharge_claim(self, claim_id: str) -> dict:
        """Read a single OverchargeClaim.

        Args:
            claim_id: PK from list_overcharge_claims.

        Returns:
            Claim detail.
        """
        claim = self.config.overcharge_claims.get(claim_id)
        if claim is None:
            return self._refusal("claim_not_found", f"No claim {claim_id}.", 404)
        return {
            "claim_id": claim.claim_id, "freight_bill_id": claim.freight_bill_id,
            "carrier_id": claim.carrier_id, "client_id": claim.client_id,
            "amount": _money(claim.amount), "reason": claim.reason, "basis": claim.basis,
            "status": claim.status, "submitted_at": claim.submitted_at,
            "acknowledged_at": claim.acknowledged_at,
            "carrier_respond_due_at": claim.carrier_respond_due_at,
            "adjusted_amount": _money(claim.adjusted_amount) if claim.adjusted_amount is not None else None,
            "credit_reference": claim.credit_reference, "resolved_at": claim.resolved_at,
            "created_at": claim.created_at,
        }

    @tool
    def list_overcharge_claims(self, status: str = None, carrier_id: str = None,
                               window: str = None, limit: int = 50) -> dict:
        """List the dispute queue.

        Args:
            status: Filter by claim status.
            carrier_id: Filter by carrier.
            window: upcoming|overdue filter on response due.
            limit: Max rows.

        Returns:
            Paginated list of claim summaries.
        """
        limit = limit if limit is not None else 50
        today = self.config.profile.today
        items = []
        for c in self.config.overcharge_claims.values():
            if status and c.status != status:
                continue
            if carrier_id and c.carrier_id != carrier_id:
                continue
            if window == "overdue":
                if c.carrier_respond_due_at and _date_diff(c.carrier_respond_due_at[:10], today) < 0 \
                        and c.status in ("submitted", "adjustment_pending"):
                    items.append(c)
                    continue
                else:
                    continue
            elif window == "upcoming":
                if c.carrier_respond_due_at and _date_diff(c.carrier_respond_due_at[:10], today) >= 0 \
                        and c.status in ("submitted", "adjustment_pending"):
                    items.append(c)
                    continue
                else:
                    continue
            items.append(c)
        items.sort(key=lambda c: c.carrier_respond_due_at or "9999")
        total = len(items)
        rows = items[:limit]
        result = [{
            "claim_id": c.claim_id, "freight_bill_id": c.freight_bill_id,
            "carrier_id": c.carrier_id, "client_id": c.client_id,
            "amount": _money(c.amount), "reason": c.reason, "status": c.status,
            "submitted_at": c.submitted_at, "carrier_respond_due_at": c.carrier_respond_due_at,
        } for c in rows]
        return {"total": total, "items": result, "next_page": None}

    @tool
    def create_settlement_batch(self, carrier_id: str, freight_bill_ids: list) -> dict:
        """Group approved freight bills into a draft settlement batch.

        Args:
            carrier_id: FK from list_carriers.
            freight_bill_ids: Array of approved freight_bill_ids.

        Returns:
            Created settlement with lines.
        """
        if carrier_id not in self.config.carriers:
            return self._refusal("carrier_not_found", f"No carrier {carrier_id}.", 404)
        if not freight_bill_ids:
            return self._refusal("validation_error", "freight_bill_ids must not be empty.", 400)
        # Validate all before writing
        checked = []
        for fbid in freight_bill_ids:
            fb = self.config.freight_bills.get(fbid)
            if fb is None:
                return self._refusal("freight_bill_not_found", f"No freight bill {fbid}.", 404)
            if fb.status != "approved":
                return self._refusal("freight_bill_not_approved",
                                     f"Freight bill {fbid} is not approved (status {fb.status}).", 409)
            if fb.carrier_id != carrier_id:
                return self._refusal("carrier_mismatch",
                                     f"Freight bill {fbid} belongs to {fb.carrier_id}, not {carrier_id}.", 409)
            if fb.settlement_id is not None:
                return self._refusal("freight_bill_already_settled",
                                     f"Freight bill {fbid} is already in settlement {fb.settlement_id}.", 409)
            checked.append(fb)
        stl_id = self._next_stl()
        year = self.config.profile.today[:4]
        batch_num = f"STL-{year}-{self.config.stl_seq}"
        lines = []
        total = 0.0
        self.config.settlements[stl_id] = CarrierSettlement(
            settlement_id=stl_id, carrier_id=carrier_id, batch_number=batch_num,
            status="drafting", bill_count=0, total_amount=0.0, created_at=_now(self.config))
        for fb in checked:
            line_id = self._next_stl_line()
            amount = fb.total_audited if fb.total_audited is not None else 0.0
            total += amount
            line = SettlementLine(
                settlement_line_id=line_id, settlement_id=stl_id, freight_bill_id=fb.freight_bill_id,
                amount=amount, status="open")
            self.config.settlement_lines[line_id] = line
            fb.settlement_id = stl_id
            fb.settlement_line_id = line_id
            fb.updated_at = _now(self.config)
            lines.append(line)
        stl = self.config.settlements[stl_id]
        stl.bill_count = len(lines)
        stl.total_amount = round(total, 2)
        self._log_event(stl_id, "created", "create_settlement_batch", stl_id)
        return {
            "settlement_id": stl_id, "carrier_id": carrier_id, "batch_number": batch_num,
            "status": "drafting", "bill_count": stl.bill_count, "total_amount": _money(stl.total_amount),
            "lines": [{
                "settlement_line_id": l.settlement_line_id, "freight_bill_id": l.freight_bill_id,
                "amount": _money(l.amount), "status": l.status,
            } for l in lines],
            "created_at": stl.created_at,
        }

    @tool
    def add_freight_bill_to_settlement(self, settlement_id: str, freight_bill_id: str) -> dict:
        """Attach an additional approved bill to a draft batch.

        Args:
            settlement_id: PK from create_settlement_batch.
            freight_bill_id: Approved bill from list_freight_bills.

        Returns:
            Updated settlement summary.
        """
        stl = self.config.settlements.get(settlement_id)
        if stl is None:
            return self._refusal("settlement_not_found", f"No settlement {settlement_id}.", 404)
        if stl.status != "drafting":
            return self._refusal("settlement_not_drafting",
                                 f"Settlement {settlement_id} is not in drafting status.", 409)
        fb = self.config.freight_bills.get(freight_bill_id)
        if fb is None:
            return self._refusal("freight_bill_not_found", f"No freight bill {freight_bill_id}.", 404)
        if fb.status != "approved":
            return self._refusal("freight_bill_not_approved",
                                 f"Freight bill {freight_bill_id} is not approved (status {fb.status}).", 409)
        if fb.carrier_id != stl.carrier_id:
            return self._refusal("carrier_mismatch",
                                 f"Freight bill {freight_bill_id} belongs to {fb.carrier_id}, not {stl.carrier_id}.", 409)
        if fb.settlement_id is not None:
            return self._refusal("freight_bill_already_settled",
                                 f"Freight bill {freight_bill_id} is already in settlement {fb.settlement_id}.", 409)
        line_id = self._next_stl_line()
        amount = fb.total_audited if fb.total_audited is not None else 0.0
        line = SettlementLine(
            settlement_line_id=line_id, settlement_id=settlement_id, freight_bill_id=freight_bill_id,
            amount=amount, status="open")
        self.config.settlement_lines[line_id] = line
        fb.settlement_id = settlement_id
        fb.settlement_line_id = line_id
        fb.updated_at = _now(self.config)
        stl.bill_count += 1
        stl.total_amount = round(stl.total_amount + amount, 2)
        self._log_event(freight_bill_id, "updated", "add_freight_bill_to_settlement", settlement_id)
        return {
            "settlement_id": settlement_id, "status": stl.status,
            "bill_count": stl.bill_count, "total_amount": _money(stl.total_amount),
            "added_freight_bill_id": freight_bill_id,
        }

    @tool
    def approve_settlement_batch(self, settlement_id: str) -> dict:
        """Lock a draft batch for funding.

        Args:
            settlement_id: PK from create_settlement_batch.

        Returns:
            Updated settlement.
        """
        stl = self.config.settlements.get(settlement_id)
        if stl is None:
            return self._refusal("settlement_not_found", f"No settlement {settlement_id}.", 404)
        if stl.status != "drafting":
            return self._refusal("invalid_settlement_status",
                                 f"Settlement {settlement_id} is not in drafting status.", 409)
        for line in self.config.settlement_lines.values():
            if line.settlement_id != settlement_id:
                continue
            fb = self.config.freight_bills.get(line.freight_bill_id)
            if fb is None or fb.status != "approved":
                rid = line.freight_bill_id
                return self._refusal("freight_bill_not_approved",
                                     f"Freight bill {rid} in settlement is not approved.", 409)
        stl.status = "approved"
        stl.submitted_at = _now(self.config)
        self._log_event(settlement_id, "approved", "approve_settlement_batch", settlement_id)
        return {
            "settlement_id": settlement_id, "status": stl.status,
            "submitted_at": stl.submitted_at, "bill_count": stl.bill_count,
            "total_amount": _money(stl.total_amount),
        }

    @tool
    def record_carrier_payment(self, settlement_id: str, payment_reference: str = None) -> dict:
        """Fund/pay an approved settlement batch, marking each bill paid.

        Args:
            settlement_id: PK from create_settlement_batch.
            payment_reference: EFT trace or check reference.

        Returns:
            Updated settlement.
        """
        stl = self.config.settlements.get(settlement_id)
        if stl is None:
            return self._refusal("settlement_not_found", f"No settlement {settlement_id}.", 404)
        if stl.status == "paid":
            return {
                "settlement_id": settlement_id, "status": stl.status,
                "paid_at": stl.paid_at, "payment_reference": stl.payment_reference,
                "bill_count": stl.bill_count, "total_amount": _money(stl.total_amount),
                "paid_bill_ids": [l.freight_bill_id for l in self.config.settlement_lines.values()
                                  if l.settlement_id == settlement_id],
            }
        if stl.status != "approved":
            return self._refusal("invalid_settlement_status",
                                 f"Settlement {settlement_id} must be approved to pay; current status {stl.status}.", 409)
        paid_ids = []
        stl.status = "paid"
        stl.paid_at = _now(self.config)
        stl.payment_reference = payment_reference if payment_reference is not None else ""
        for line in self.config.settlement_lines.values():
            if line.settlement_id != settlement_id:
                continue
            line.status = "paid"
            fb = self.config.freight_bills.get(line.freight_bill_id)
            if fb is not None:
                fb.status = "paid"
                fb.updated_at = _now(self.config)
                paid_ids.append(fb.freight_bill_id)
            self._log_event(line.freight_bill_id, "paid", "record_carrier_payment", settlement_id)
        self._log_event(settlement_id, "paid", "record_carrier_payment", settlement_id)
        return {
            "settlement_id": settlement_id, "status": stl.status, "paid_at": stl.paid_at,
            "payment_reference": stl.payment_reference, "bill_count": stl.bill_count,
            "total_amount": _money(stl.total_amount), "paid_bill_ids": paid_ids,
        }

    @tool
    def generate_shipper_statement(self, client_id: str, period_start: str, period_end: str) -> dict:
        """Roll up paid bills and credits into a shipper statement.

        Args:
            client_id: FK from list_clients.
            period_start: ISO-8601 period start, inclusive.
            period_end: ISO-8601 period end, inclusive.

        Returns:
            Created statement.
        """
        if client_id not in self.config.clients:
            return self._refusal("client_not_found", f"No client {client_id}.", 404)
        try:
            _parse_date(period_start)
            _parse_date(period_end)
        except Exception:
            return self._refusal("validation_error", "invalid period date.", 400)
        if _date_diff(period_end, period_start) < 0:
            return self._refusal("validation_error", "period_start must not be after period_end.", 400)
        # Duplicate check
        for s in self.config.statements.values():
            if s.client_id == client_id and s.period_start == period_start and s.period_end == period_end:
                return self._refusal("statement_exists",
                                     f"Statement for {client_id} period {period_start} to {period_end} already exists.", 409)
        total_freight = 0.0
        total_fsc = 0.0
        total_accessorials = 0.0
        for fb in self.config.freight_bills.values():
            if fb.client_id != client_id or fb.status != "paid":
                continue
            if _date_diff(fb.bill_date, period_start) < 0 or _date_diff(fb.bill_date, period_end) > 0:
                continue
            ar = self.config.audit_results.get(fb.audit_result_id) if fb.audit_result_id else None
            if ar is not None:
                total_freight += ar.rated_linehaul
                total_fsc += ar.rated_fsc
                total_accessorials += ar.rated_accessorials
            else:
                total_freight += fb.freight_charges
                total_fsc += fb.fuel_surcharge
                total_accessorials += fb.accessorial_charges
        total_recovery = 0.0
        for c in self.config.overcharge_claims.values():
            if c.client_id != client_id or c.status != "credited":
                continue
            if c.resolved_at is None:
                continue
            rd = c.resolved_at[:10]
            if _date_diff(rd, period_start) < 0 or _date_diff(rd, period_end) > 0:
                continue
            total_recovery += c.adjusted_amount if c.adjusted_amount is not None else c.amount
        total_freight = round(total_freight, 2)
        total_fsc = round(total_fsc, 2)
        total_accessorials = round(total_accessorials, 2)
        total_recovery = round(total_recovery, 2)
        net_due = round(total_freight + total_fsc + total_accessorials - total_recovery, 2)
        stm_id = self._next_stm()
        stmt = ShipperStatement(
            statement_id=stm_id, client_id=client_id, period_start=period_start,
            period_end=period_end, total_freight=total_freight, total_fsc=total_fsc,
            total_accessorials=total_accessorials, total_overcharge_recovery=total_recovery,
            net_due=net_due, status="draft", created_at=_now(self.config))
        self.config.statements[stm_id] = stmt
        self._log_event(stm_id, "created", "generate_shipper_statement", stm_id)
        return {
            "statement_id": stm_id, "client_id": client_id,
            "period_start": period_start, "period_end": period_end,
            "total_freight": _money(total_freight), "total_fsc": _money(total_fsc),
            "total_accessorials": _money(total_accessorials),
            "total_overcharge_recovery": _money(total_recovery), "net_due": _money(net_due),
            "status": "draft", "issued_at": None, "paid_at": None, "created_at": stmt.created_at,
        }

    @tool
    def list_deadlines(self, category: str = None, subject_id: str = None,
                       horizon_hours: int = None, include_overdue: bool = True) -> dict:
        """List derived dated obligations.

        Args:
            category: payment|audit|dispute|settlement|statement.
            subject_id: Filter by entity id.
            horizon_hours: Only deadlines within this many hours.
            include_overdue: Include overdue deadlines.

        Returns:
            Deadline inventory.
        """
        today = self.config.profile.today
        deadlines = []

        # payment deadlines for freight bills
        for fb in self.config.freight_bills.values():
            if fb.status in ("paid", "rejected"):
                continue
            due = fb.due_date
            basis_at = fb.bill_date
            hours = _date_diff(due, today) * 24
            status = "pending"
            if _date_diff(due, today) < 0:
                status = "overdue"
            elif _date_diff(due, today) <= self._policy().days_before_due:
                status = "due"
            dl = {
                "deadline_id": f"dl_pay_{fb.freight_bill_id}", "category": "payment",
                "subject_type": "freight_bill", "subject_id": fb.freight_bill_id,
                "obligation": "Settle bill before due date to avoid late fee",
                "basis_at": basis_at, "due_at": f"{due}T00:00:00Z",
                "hours_remaining": hours, "status": status,
                "consequence": f"Late fee/interest at {self._policy().late_interest_rate*100:.1f}%/month",
            }
            deadlines.append(dl)

        # dispute deadlines
        for c in self.config.overcharge_claims.values():
            if c.status not in ("submitted", "adjustment_pending"):
                continue
            due = c.carrier_respond_due_at
            hours = _date_diff(due[:10], today) * 24
            status = "overdue" if _date_diff(due[:10], today) < 0 else "pending"
            dl = {
                "deadline_id": f"dl_dispute_{c.claim_id}", "category": "dispute",
                "subject_type": "overcharge_claim", "subject_id": c.claim_id,
                "obligation": "Carrier must respond to overcharge claim",
                "basis_at": c.submitted_at[:10] if c.submitted_at else "",
                "due_at": due, "hours_remaining": hours, "status": status,
                "consequence": "Claim may be escalated if response window missed",
            }
            deadlines.append(dl)

        # settlement / statement schedules
        if _is_weekday_batch(self._policy().batch_day_of_week, today):
            deadlines.append({
                "deadline_id": "dl_batch_cutoff", "category": "settlement",
                "subject_type": "policy", "subject_id": "batch",
                "obligation": "Cut approved bills into a settlement batch before the weekly cut-off",
                "basis_at": today, "due_at": f"{today}T23:59:59Z", "hours_remaining": 24,
                "status": "pending", "consequence": "Approved bills roll to the next batch",
            })
        if today[8:10] == f"{self._policy().statement_day_of_month:02d}":
            deadlines.append({
                "deadline_id": "dl_statement_cycle", "category": "statement",
                "subject_type": "policy", "subject_id": "statement",
                "obligation": "Generate shipper statements for the cycle",
                "basis_at": today, "due_at": f"{today}T23:59:59Z", "hours_remaining": 24,
                "status": "pending", "consequence": "Statements miss the monthly cycle",
            })

        if category:
            deadlines = [d for d in deadlines if d["category"] == category]
        if subject_id:
            deadlines = [d for d in deadlines if d["subject_id"] == subject_id]
        if not include_overdue:
            deadlines = [d for d in deadlines if d["status"] != "overdue"]
        if horizon_hours is not None:
            deadlines = [d for d in deadlines if 0 <= d["hours_remaining"] <= horizon_hours]
        deadlines.sort(key=lambda d: d["hours_remaining"])
        return {"total": len(deadlines), "items": deadlines}

    @tool
    def check_compliance(self, freight_bill_id: str = None, settlement_id: str = None,
                         horizon_hours: int = 72) -> dict:
        """Audit the full compliance gate for a bill or settlement.

        Args:
            freight_bill_id: Subject bill.
            settlement_id: Subject settlement.
            horizon_hours: Look-ahead window.

        Returns:
            Compliance report.
        """
        today = self.config.profile.today
        checks = []
        subject_type = None
        subject_id = None
        if freight_bill_id and settlement_id:
            return self._refusal("validation_error", "Provide only one of freight_bill_id or settlement_id.", 400)
        if freight_bill_id:
            fb = self.config.freight_bills.get(freight_bill_id)
            if fb is None:
                return self._refusal("freight_bill_not_found", f"No freight bill {freight_bill_id}.", 404)
            subject_type = "freight_bill"
            subject_id = freight_bill_id
            shp = self.config.shipments.get(fb.shipment_id)
            ship_date = shp.ship_datetime[:10] if shp else fb.bill_date
            contract = self._find_effective_contract(fb.client_id, fb.carrier_id, ship_date)
            if contract is not None:
                checks.append({"check": "contract_effectiveness", "status": "pass",
                               "detail": f"Contract {contract.contract_id} effective for ship datetime {ship_date}"})
            else:
                checks.append({"check": "contract_effectiveness", "status": "fail",
                               "detail": "No effective contract for ship datetime"})
            dup = self._duplicate_candidate(fb.carrier_id, fb.pro_number, fb.freight_bill_id, fb.bill_date)
            if dup is None:
                checks.append({"check": "duplicate_status", "status": "pass",
                               "detail": "No prior PRO within lookup window"})
            else:
                checks.append({"check": "duplicate_status", "status": "fail",
                               "detail": f"Prior PRO exists as {dup.freight_bill_id}"})
            due = fb.due_date
            hours = _date_diff(due, today) * 24
            checks.append({"check": "payment_deadline", "status": "warn",
                           "detail": f"Due {due}, {hours}h remaining"})
            claim = next((c for c in self.config.overcharge_claims.values()
                          if c.freight_bill_id == freight_bill_id and c.status in
                          ("submitted", "adjustment_pending", "draft")), None)
            if claim:
                status = "pass"
                if claim.carrier_respond_due_at and _date_diff(claim.carrier_respond_due_at[:10], today) < 0:
                    status = "warn"
                checks.append({"check": "claim_response_window", "status": status,
                               "detail": f"Claim {claim.claim_id} due {claim.carrier_respond_due_at}"})
        elif settlement_id:
            stl = self.config.settlements.get(settlement_id)
            if stl is None:
                return self._refusal("settlement_not_found", f"No settlement {settlement_id}.", 404)
            subject_type = "settlement"
            subject_id = settlement_id
            for line in self.config.settlement_lines.values():
                if line.settlement_id != settlement_id:
                    continue
                fb = self.config.freight_bills.get(line.freight_bill_id)
                if fb is not None:
                    if stl.status == "paid":
                        status = "pass"
                        detail = "Settlement funded and bills marked paid"
                    else:
                        status = "warn"
                        detail = f"Settlement in {stl.status}; bills not yet paid"
                    checks.append({"check": "settlement_funding", "status": status, "detail": detail})
                    break
        else:
            return self._refusal("subject_required", "Provide either freight_bill_id or settlement_id.", 400)

        overall = "pass"
        for c in checks:
            if c["status"] == "fail":
                overall = "fail"
                break
            if c["status"] == "warn":
                overall = "warn"
        return {"subject_type": subject_type, "subject_id": subject_id,
                "checks": checks, "overall": overall}


def _is_weekday_batch(batch_day: str, today: str) -> bool:
    # Simple approximation: batch cutoff is not a stored daily deadline; only used in list_deadlines as a
    # schedule hint. We compute today's weekday from a fixed reference date 2026-04-03 (a Friday) ? Not reliable.
    # Use a deterministic weekday from serial day number.
    day = _days_from_civil(*_parse_date(today)) + 4  # 1970-01-01 was Thursday
    weekday = ((day % 7) + 7) % 7  # 0=Thur
    names = ["THU", "FRI", "SAT", "SUN", "MON", "TUE", "WED"]
    return names[weekday] == batch_day


TOOL_CLASS = FreightTransportationPaymentAuditDesk


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock advance: keep the derived profile.today in sync.

    Args:
        state: current state dict.
        new_time: new ISO-8601 current_time.

    Returns:
        State dict with current_time and profile.today updated.
    """
    import copy
    out = copy.deepcopy(state)
    out["current_time"] = new_time
    profile = out.get("profile")
    if profile is not None:
        profile["today"] = new_time[:10]
    return out
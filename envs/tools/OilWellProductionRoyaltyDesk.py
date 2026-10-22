import base64
import json
import re
from datetime import date, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------
# Database Schema
# --------------------------------------------------------------------------

class OperatorProfile(BaseModel):
    """Identity of the operator, and the policy windows that drive deadlines."""
    operator_id: str = Field(..., description="Internal operator identifier")
    operator_number: str = Field(..., description="RRC Operator Number, e.g. OPN-008776")
    legal_name: str = Field(..., description="Operator legal entity name")
    mailing_address: str = Field(..., description="Operator mailing address")
    district: str = Field(..., description="RRC district (01-10)")
    owner_name: str = Field(..., description="Signing officer name")
    policy_windows: Dict[str, int] = Field(
        default_factory=lambda: {
            "rrc_report_days": 25,
            "tax_report_days": 20,
            "tax_payment_days": 20,
            "royalty_days": 25,
            "completion_days": 30,
        },
        description="Reference offsets in days after month-end"
    )


class ReferenceTable(BaseModel):
    """A controlled vocabulary or statutory constant row."""
    table: str = Field(..., description="Reference table/category name")
    code: str = Field(..., description="Controlled code value within the table")
    description: str = Field(..., description="Human-readable description")
    attributes: Dict[str, float] = Field(default_factory=dict, description="Associated reference values")


class Lease(BaseModel):
    """The oil/gas leasehold; root of royalty ownership."""
    lease_id: str = Field(..., description="Internal lease identifier")
    lease_number: str = Field(..., description="Operator lease number")
    lease_name: str = Field(..., description="Lease name")
    county: str = Field(..., description="County where lease is located")
    state: str = Field(default="TX", description="State (always TX)")
    api_prefix: str = Field(..., description="API number prefix for wells in this lease")
    lease_type: str = Field(..., description="Lease type (oil, gas, dual)")
    tract_acres: float = Field(..., ge=0, description="Tract acreage")
    operating_interest_pct: float = Field(..., ge=0, le=1, description="Operator retained interest as decimal")
    royalty_owners: List[str] = Field(default_factory=list, description="Owner_id references on the lease")
    status: str = Field(default="Active", description="Lease status (Active, Inactive)")


class Well(BaseModel):
    """A physical production unit identified by API number."""
    well_id: str = Field(..., description="Internal well identifier")
    api_number: str = Field(..., description="14-digit API number")
    well_number: str = Field(..., description="Well number within the lease")
    lease_id: str = Field(..., description="Owning lease")
    lease_name: str = Field(..., description="Lease name (denormalized)")
    operator_number: str = Field(..., description="RRC Operator Number")
    well_type: str = Field(..., description="oil, gas, or dual")
    field_name: str = Field(..., description="Producing field name")
    field_code: str = Field(..., description="RRC field code")
    county: str = Field(..., description="County where well is located")
    district: str = Field(..., description="RRC district (01-10)")
    completion_date: str = Field(..., description="Completion date YYYY-MM-DD")
    completion_status: str = Field(default="Completed", description="Completion status")
    total_depth_ft: int = Field(..., ge=0, description="Total depth in feet")
    initial_production_date: str = Field(default="", description="First production date YYYY-MM-DD")
    meter_factor: float = Field(default=1.0, ge=0, description="Meter correction factor")
    well_status: str = Field(default="Drilling", description="Well status")
    proration_status: str = Field(default="Allowed", description="Allowed or prorated")
    disposal_method: str = Field(default="SWD", description="Water disposal method")
    last_production_month: Optional[str] = Field(default=None, description="Most recent production month YYYY-MM")


class ProductionRecord(BaseModel):
    """One well's monthly volumes."""
    production_id: str = Field(..., description="Internal production record identifier")
    well_id: str = Field(..., description="The producing well")
    lease_id: str = Field(..., description="Owning lease")
    production_month: str = Field(..., description="Production month YYYY-MM")
    oil_bbl: float = Field(..., ge=0, description="Oil volume in barrels")
    gas_mcf: float = Field(..., ge=0, description="Gas volume in MCF")
    water_bbl: float = Field(..., ge=0, description="Water volume in barrels")
    days_produced: int = Field(..., ge=0, le=31, description="Days the well produced")
    measurement_method: str = Field(..., description="Measurement method")
    oil_reported: bool = Field(..., description="Whether oil is included in P-2")
    gas_reported: bool = Field(..., description="Whether gas is included in P-2")
    status: str = Field(default="Pending", description="Pending, Reported, or Reopened")


class FieldTotal(BaseModel):
    """Aggregate P-2 total for one field."""
    field_code: str = Field(..., description="RRC field code")
    oil_bbl: float = Field(default=0.0, description="Total oil barrels")
    gas_mcf: float = Field(default=0.0, description="Total gas MCF")
    well_count: int = Field(default=0, description="Number of wells")


class MonthlyProductionReport(BaseModel):
    """The P-2 aggregate filed with the RRC for one production month."""
    report_id: str = Field(..., description="Internal report identifier")
    production_month: str = Field(..., description="Reported production month YYYY-MM")
    operator_number: str = Field(..., description="RRC Operator Number")
    due_date: str = Field(..., description="Derived P-2 due date")
    submission_status: str = Field(default="Draft", description="Draft, Submitted, Accepted, or Rejected")
    submitted_date: Optional[str] = Field(default=None, description="Date submitted")
    acceptance_number: Optional[str] = Field(default=None, description="RRC acceptance number")
    warnings: List[str] = Field(default_factory=list, description="Validation warnings")
    field_totals: List[FieldTotal] = Field(default_factory=list, description="Aggregated totals by field_code")
    well_records: List[str] = Field(default_factory=list, description="Production record ids included")


class SeveranceTaxLiability(BaseModel):
    """The computed production/sevarance tax obligation for one month/commodity."""
    liability_id: str = Field(..., description="Internal liability identifier")
    production_month: str = Field(..., description="Production month YYYY-MM")
    commodity: str = Field(..., description="oil or gas")
    gross_production_units: float = Field(..., ge=0, description="Reported units (bbl or mcf)")
    market_value_usd: float = Field(..., ge=0, description="Gross market value in USD")
    tax_rate_pct: float = Field(..., ge=0, description="Statutory tax rate percent")
    base_tax_usd: float = Field(..., ge=0, description="Market value x rate")
    low_producing_well_credit: float = Field(default=0.0, ge=0, description="Credit for low-producing wells")
    tax_due_usd: float = Field(..., ge=0, description="Base tax less credit")
    report_due_date: str = Field(..., description="Derived tax due date")
    report_status: str = Field(default="Open", description="Open, Reported, Paid, or Cited")
    submitted_date: Optional[str] = Field(default=None, description="Date the 01-117 was filed")
    payment_status: str = Field(default="Open", description="Open or Paid")
    late_filing: bool = Field(default=False, description="Whether the filing/payment is late")
    penalty_usd: float = Field(default=0.0, ge=0, description="Accrued late penalty")
    interest_usd: float = Field(default=0.0, ge=0, description="Accrued late interest")
    total_due_usd: float = Field(default=0.0, ge=0, description="tax_due + penalty + interest")


class TaxPayment(BaseModel):
    """Every tax remittance to the Comptroller."""
    payment_id: str = Field(..., description="Internal payment identifier")
    liability_id: str = Field(..., description="The liability being paid")
    production_month: str = Field(..., description="Production month YYYY-MM")
    commodity: str = Field(..., description="oil or gas")
    amount_usd: float = Field(..., ge=0, description="Remitted amount in USD")
    due_date: str = Field(..., description="Derived tax due date")
    paid_date: str = Field(..., description="Actual payment date")
    method: str = Field(default="EFT", description="EFT or Wire")
    confirmation_number: str = Field(default="", description="Comptroller confirmation number")
    penalty_usd: float = Field(default=0.0, ge=0, description="Penalty if late")
    interest_usd: float = Field(default=0.0, ge=0, description="Interest if late")
    status: str = Field(default="Paid", description="Paid or Late")


class RoyaltyOwner(BaseModel):
    """A mineral-interest owner with an ownership share on a lease."""
    owner_id: str = Field(..., description="Internal owner identifier")
    lease_id: str = Field(..., description="Lease on which the owner holds interest")
    owner_type: str = Field(..., description="Owner type")
    federal_tax_id: str = Field(..., description="Federal tax ID")
    name: str = Field(..., description="Owner legal name")
    address: str = Field(..., description="Owner address")
    ownership_interest_pct: float = Field(..., ge=0, le=1, description="Ownership share as decimal")
    payee_name: str = Field(..., description="Name on the royalty check")
    w9_on_file: bool = Field(default=True, description="Whether W-9 is on file")
    status: str = Field(default="Active", description="Active or Inactive")


class DivisionOrder(BaseModel):
    """Fixes each owner's payable decimal interest on a lease."""
    division_order_id: str = Field(..., description="Internal division order identifier")
    lease_id: str = Field(..., description="Lease the order applies to")
    owner_id: str = Field(..., description="Owner the order applies to")
    net_revenue_interest: float = Field(..., ge=0, le=1, description="Owner's NRI as decimal")
    gross_royalty_fraction: float = Field(..., ge=0, le=1, description="Gross royalty fraction as decimal")
    effective_date: str = Field(..., description="Date the order becomes effective")
    superseded_by: Optional[str] = Field(default=None, description="Superseding division_order_id, if any")
    status: str = Field(default="Active", description="Active or Superseded")


class StatementLine(BaseModel):
    """One itemized royalty statement line."""
    line: str = Field(..., description="Statement line text")
    amount: float = Field(..., description="Line amount")


class RoyaltySettlement(BaseModel):
    """One owner's royalty computation for one lease/month."""
    settlement_id: str = Field(..., description="Internal settlement identifier")
    lease_id: str = Field(..., description="Lease being settled")
    owner_id: str = Field(..., description="Owner being paid")
    production_month: str = Field(..., description="Production month being settled")
    oil_share_bbl: float = Field(..., ge=0, description="Owner's oil share in bbl")
    gas_share_mcf: float = Field(..., ge=0, description="Owner's gas share in mcf")
    gross_market_value_usd: float = Field(..., ge=0, description="Owner's gross share at market value")
    allowed_deductions_usd: float = Field(default=0.0, ge=0, description="Allowed deductions")
    royalty_amount_usd: float = Field(..., ge=0, description="NRI x (gross value - deductions)")
    tax_withheld_usd: float = Field(..., ge=0, description="Severance tax withheld")
    net_payable_usd: float = Field(..., ge=0, description="royalty_amount - tax_withheld")
    status: str = Field(default="Open", description="Open, Computed, Paid, or Late")
    check_number: Optional[str] = Field(default=None, description="Check number when paid")
    paid_date: Optional[str] = Field(default=None, description="Payment date")
    statement: List[StatementLine] = Field(default_factory=list, description="Itemized statement lines")


class RoyaltyPayment(BaseModel):
    """The money movement for one settlement."""
    payment_id: str = Field(..., description="Internal payment identifier")
    settlement_id: str = Field(..., description="Settlement being paid")
    owner_id: str = Field(..., description="Owner receiving payment")
    amount_usd: float = Field(..., ge=0, description="Payment amount")
    basis_month: str = Field(..., description="Production month being paid")
    due_date: str = Field(..., description="Derived royalty due date")
    paid_date: str = Field(..., description="Actual payment date")
    method: str = Field(default="Check", description="EFT, Wire, or Check")
    confirmation_reference: str = Field(default="", description="Payment confirmation reference")
    interest_usd: float = Field(default=0.0, ge=0, description="Accrued late interest")
    status: str = Field(default="Paid", description="Paid or Late")


def _default_references() -> Dict[str, ReferenceTable]:
    rows = []
    districts = {
        "01": "San Antonio", "02": "Corpus Christi", "03": "Houston",
        "04": "Corpus Christi/North", "05": "Kilgore", "06": "Mt. Pleasant",
        "07A": "Midland", "07B": "Abilene", "08": "Midland", "08A": "Lubbock",
        "09": "Wichita Falls", "10": "Pampa",
    }
    for code, desc in districts.items():
        rows.append(("districts", code, desc, {}))
    counties = [
        ("Midland", "08"), ("Reeves", "08"), ("Loving", "08"), ("Andrews", "08"),
        ("Ector", "08"), ("Ward", "08"), ("Upton", "08"), ("Martin", "08"),
        ("Crane", "08"), ("Winkler", "08"), ("Howard", "08"), ("Pecos", "08"),
        ("Gaines", "08"), ("Yoakum", "08"), ("Dawson", "08"),
    ]
    for name, district in counties:
        rows.append(("counties", name, name, {"district": float(district.replace("A", "10"))}))
    for wt in ["oil", "gas", "dual"]:
        rows.append(("well_types", wt, wt.title(), {}))
    for ws in ["Producing", "Shut-in", "Temporarily-Abandoned", "Plugged", "Drilling"]:
        rows.append(("well_statuses", ws, ws, {}))
    for mm in ["LACT", "Tank Gauge", "Meter", "Truck/Tank Gauge", "Gas Meter"]:
        rows.append(("measurement_methods", mm, mm, {}))
    for ot in ["Landowner", "MineralOwner", "OverridingRoyalty", "ForeignOwner", "WorkingInterest"]:
        rows.append(("ownership_types", ot, ot, {}))
    for lt in ["oil", "gas", "dual"]:
        rows.append(("lease_types", lt, lt.title(), {}))
    for dm in ["SWD", "EOR", "Evaporation", "Gas Disposal"]:
        rows.append(("disposal_methods", dm, dm, {}))
    rows.append(("tax_rates", "oil_production_tax", "Texas crude oil production tax rate", {"rate_pct": 4.6}))
    rows.append(("tax_rates", "gas_severance_tax", "Texas natural gas severance tax rate", {"rate_pct": 7.5}))
    rows.append(("tax_rates", "late_penalty_pct", "Late penalty percent of tax due", {"rate_pct": 5.0}))
    rows.append(("tax_rates", "interest_pct_per_month", "Monthly late interest percent", {"rate_pct": 1.0}))
    rows.append(("tax_rates", "interest_cap_pct", "Late interest cap percent of tax due", {"rate_pct": 10.0}))
    rows.append(("due_offsets", "p2_report_days", "Days after month-end for P-2", {"days": 25}))
    rows.append(("due_offsets", "tax_report_days", "Days after month-end for tax report", {"days": 20}))
    rows.append(("due_offsets", "tax_payment_days", "Days after month-end for tax payment", {"days": 20}))
    rows.append(("due_offsets", "royalty_days", "Days after month-end for royalty", {"days": 25}))
    rows.append(("due_offsets", "completion_days", "Days after completion for W-3", {"days": 30}))
    return {f"{t}|{c}": ReferenceTable(table=t, code=c, description=d, attributes=a) for t, c, d, a in rows}


class OilWellProductionRoyaltyDeskState(BaseModel):
    """Top-level scenario model holding the full desk state."""
    current_time: str = Field(default="2025-05-19T12:00:00Z", description="Current time as an ISO-8601 string")
    references: Dict[str, ReferenceTable] = Field(default_factory=_default_references, description="Reference data")
    operator: Optional[OperatorProfile] = Field(default=None, description="The operator profile")
    leases: Dict[str, Lease] = Field(default_factory=dict, description="Leases keyed by lease_id")
    wells: Dict[str, Well] = Field(default_factory=dict, description="Wells keyed by well_id")
    production_records: Dict[str, ProductionRecord] = Field(default_factory=dict, description="Production records keyed by production_id")
    production_reports: Dict[str, MonthlyProductionReport] = Field(default_factory=dict, description="P-2 reports keyed by report_id")
    tax_liabilities: Dict[str, SeveranceTaxLiability] = Field(default_factory=dict, description="Tax liabilities keyed by liability_id")
    tax_payments: Dict[str, TaxPayment] = Field(default_factory=dict, description="Tax payments keyed by payment_id")
    royalty_owners: Dict[str, RoyaltyOwner] = Field(default_factory=dict, description="Royalty owners keyed by owner_id")
    division_orders: Dict[str, DivisionOrder] = Field(default_factory=dict, description="Division orders keyed by division_order_id")
    royalty_settlements: Dict[str, RoyaltySettlement] = Field(default_factory=dict, description="Royalty settlements keyed by settlement_id")
    royalty_payments: Dict[str, RoyaltyPayment] = Field(default_factory=dict, description="Royalty payments keyed by payment_id")
    lease_seq: int = Field(default=0, description="Lease id counter")
    well_seq: int = Field(default=0, description="Well id counter")
    production_seq: int = Field(default=0, description="Production record id counter")
    report_seq: int = Field(default=0, description="Report id counter")
    tax_seq: int = Field(default=0, description="Tax liability id counter")
    tpay_seq: int = Field(default=0, description="Tax payment id counter")
    owner_seq: int = Field(default=0, description="Owner id counter")
    do_seq: int = Field(default=0, description="Division order id counter")
    settlement_seq: int = Field(default=0, description="Royalty settlement id counter")
    rpay_seq: int = Field(default=0, description="Royalty payment id counter")
    acceptance_seq: int = Field(default=0, description="RRC acceptance number counter")


def _seed_defaults(cfg: OilWellProductionRoyaltyDeskState) -> OilWellProductionRoyaltyDeskState:
    cfg.operator = OperatorProfile(
        operator_id="op_0001",
        operator_number="OPN-008776",
        legal_name="Permian Energy Operating LLC",
        mailing_address="100 Main St, Midland, TX 79701",
        district="08",
        owner_name="J. Doe",
    )
    cfg.royalty_owners["own_0001"] = RoyaltyOwner(
        owner_id="own_0001", lease_id="ls_0001", owner_type="Landowner",
        federal_tax_id="12-3456789", name="A. Smith", address="100 Main St, Midland, TX",
        ownership_interest_pct=0.125, payee_name="A. Smith", w9_on_file=True, status="Active",
    )
    cfg.royalty_owners["own_0002"] = RoyaltyOwner(
        owner_id="own_0002", lease_id="ls_0001", owner_type="WorkingInterest",
        federal_tax_id="98-7654321", name="Working Partner LLC", address="200 Oak Ave, Midland, TX",
        ownership_interest_pct=0.0, payee_name="Working Partner LLC", w9_on_file=True, status="Active",
    )
    cfg.leases["ls_0001"] = Lease(
        lease_id="ls_0001", lease_number="LN-001", lease_name="J. Smith Ranch",
        county="Midland", state="TX", api_prefix="42-317", lease_type="oil",
        tract_acres=640.0, operating_interest_pct=0.875,
        royalty_owners=["own_0001", "own_0002"], status="Active",
    )
    cfg.division_orders["do_0001"] = DivisionOrder(
        division_order_id="do_0001", lease_id="ls_0001", owner_id="own_0001",
        net_revenue_interest=0.125, gross_royalty_fraction=0.125,
        effective_date="2024-01-01", status="Active",
    )
    cfg.division_orders["do_0002"] = DivisionOrder(
        division_order_id="do_0002", lease_id="ls_0001", owner_id="own_0002",
        net_revenue_interest=0.0, gross_royalty_fraction=0.0,
        effective_date="2024-01-01", status="Active",
    )
    cfg.wells["wl_0001"] = Well(
        well_id="wl_0001", api_number="42-317-32145", well_number="1", lease_id="ls_0001",
        lease_name="J. Smith Ranch", operator_number="OPN-008776", well_type="oil",
        field_name="Spraberry (Trend Area)", field_code="00876400", county="Midland",
        district="08", completion_date="2025-04-20", completion_status="Completed",
        total_depth_ft=7392, initial_production_date="2025-04-22", meter_factor=1.0,
        well_status="Producing", proration_status="Allowed", disposal_method="SWD",
        last_production_month=None,
    )
    return cfg


DATABASE_SCHEMA = [
    OperatorProfile, ReferenceTable, Lease, Well, ProductionRecord, FieldTotal,
    MonthlyProductionReport, SeveranceTaxLiability, TaxPayment, RoyaltyOwner,
    DivisionOrder, StatementLine, RoyaltySettlement, RoyaltyPayment,
    OilWellProductionRoyaltyDeskState,
]

AUTHORING_POLICY = {
    "seed": [
        "/operator",
        "/references",
        "/leases",
        "/wells",
        "/royalty_owners",
        "/division_orders",
    ],
    "advance": ["/current_time"],
    "protected": [
        "/leases/*/lease_id",
        "/wells/*/well_id",
        "/wells/*/api_number",
        "/royalty_owners/*/owner_id",
        "/division_orders/*/division_order_id",
        "/operator/operator_id",
        "/operator/operator_number",
    ],
    "collections": {
        "/leases": {"key": "lease_id", "counter": "/lease_seq"},
        "/wells": {"key": "well_id", "counter": "/well_seq"},
        "/production_records": {"key": "production_id", "counter": "/production_seq"},
        "/production_reports": {"key": "report_id", "counter": "/report_seq"},
        "/tax_liabilities": {"key": "liability_id", "counter": "/tax_seq"},
        "/tax_payments": {"key": "payment_id", "counter": "/tpay_seq"},
        "/royalty_owners": {"key": "owner_id", "counter": "/owner_seq"},
        "/division_orders": {"key": "division_order_id", "counter": "/do_seq"},
        "/royalty_settlements": {"key": "settlement_id", "counter": "/settlement_seq"},
        "/royalty_payments": {"key": "payment_id", "counter": "/rpay_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants after an authoring edit. Raises ValueError on violation."""
    division_orders = after.get("division_orders", {})
    leases = after.get("leases", {})
    # G1: lease must not be unbalanced once it has active division orders.
    for lease_id, lease in leases.items():
        active_nri = 0.0
        for do in division_orders.values():
            if do.get("lease_id") == lease_id and do.get("status") == "Active":
                active_nri += do.get("net_revenue_interest", 0.0)
        operating = lease.get("operating_interest_pct", 0.0)
        total = round(active_nri + operating, 6)
        if abs(total - 1.0) > 1e-6 and active_nri > 0:
            raise ValueError(
                f"Lease {lease_id} division-of-interest imbalance: active NRI {active_nri} + "
                f"operating interest {operating} = {total}, expected 1.0."
            )
    # G8: field_totals must equal the sum of included well_reports.
    reports = after.get("production_reports", {})
    production_records = after.get("production_records", {})
    for report in reports.values():
        oil = round(sum([ft.get("oil_bbl", 0.0) for ft in report.get("field_totals", [])]), 6)
        gas = round(sum([ft.get("gas_mcf", 0.0) for ft in report.get("field_totals", [])]), 6)
        wells_oil = 0.0
        wells_gas = 0.0
        for pid in report.get("well_records", []):
            rec = production_records.get(pid)
            if rec:
                wells_oil += rec.get("oil_bbl", 0.0)
                wells_gas += rec.get("gas_mcf", 0.0)
        if abs(round(wells_oil, 6) - oil) > 1e-6 or abs(round(wells_gas, 6) - gas) > 1e-6:
            raise ValueError(
                f"Report {report.get('report_id')} field_totals do not equal the sum of its well_records."
            )


# --------------------------------------------------------------------------
# Environment Class
# --------------------------------------------------------------------------

class OilWellProductionRoyaltyDesk:
    def __init__(self, config: dict):
        cfg = OilWellProductionRoyaltyDeskState(**config)
        if cfg.operator is None:
            cfg = _seed_defaults(cfg)
        self.config = cfg

    # ---- helpers ----------------------------------------------------------
    def _today(self) -> str:
        return self.config.current_time[:10]

    def _to_date(self, d: str) -> date:
        return date.fromisoformat(d)

    def _valid_date(self, d: str) -> bool:
        try:
            date.fromisoformat(d)
        except ValueError:
            return False
        return True

    def _valid_month(self, m: str) -> bool:
        if not re.fullmatch(r"\d{4}-\d{2}", m):
            return False
        try:
            date.fromisoformat(m + "-01")
        except ValueError:
            return False
        return True

    def _days_between(self, a: str, b: str) -> int:
        return (self._to_date(b) - self._to_date(a)).days

    def _add_days(self, d: str, days: int) -> str:
        return (self._to_date(d) + timedelta(days=days)).isoformat()

    def _month_ym(self, m: str):
        y, mm = m.split("-")
        return int(y), int(mm)

    def _next_month(self, m: str) -> str:
        y, mm = self._month_ym(m)
        if mm == 12:
            return f"{y + 1}-01"
        return f"{y}-{mm + 1:02d}"

    def _prev_month(self, m: str) -> str:
        y, mm = self._month_ym(m)
        if mm == 1:
            return f"{y - 1}-12"
        return f"{y}-{mm - 1:02d}"

    def _day_in_next_month(self, m: str, day: int) -> str:
        nm = self._next_month(m)
        return f"{nm}-{day:02d}"

    def _months_between(self, a: str, b: str) -> int:
        ay, am = int(a[:4]), int(a[5:7])
        by, bm = int(b[:4]), int(b[5:7])
        return max(0, (by - ay) * 12 + (bm - am))

    def _ref(self, table: str, code: str) -> Optional[ReferenceTable]:
        return self.config.references.get(f"{table}|{code}")

    def _has_ref(self, table: str, code: str) -> bool:
        return self._ref(table, code) is not None

    def _county_district(self, county: str) -> Optional[str]:
        ref = self._ref("counties", county)
        if ref is None:
            return None
        d = ref.attributes.get("district")
        if d is None:
            return None
        return f"{int(d):02d}"

    def _next_id(self, prefix: str, seq_attr: str, collection: dict) -> str:
        while True:
            setattr(self.config, seq_attr, getattr(self.config, seq_attr) + 1)
            candidate = f"{prefix}{getattr(self.config, seq_attr):04d}"
            if candidate not in collection:
                return candidate

    def _page(self, items: list, limit: Optional[int], cursor: Optional[str], key: Optional[str] = None):
        if limit is None or limit < 1:
            limit = 50
        offset = 0
        if cursor:
            try:
                offset = int(json.loads(base64.b64decode(cursor).decode()).get("offset", 0))
            except Exception:
                offset = 0
        page = items[offset:offset + limit]
        next_offset = offset + limit
        has_more = next_offset < len(items)
        next_cursor = None
        if has_more:
            payload = json.dumps({"offset": next_offset}, sort_keys=True)
            next_cursor = base64.b64encode(payload.encode()).decode()
        return {"items": page, "next_cursor": next_cursor, "has_more": has_more}

    def _report_for_month(self, month: str) -> Optional[MonthlyProductionReport]:
        for r in self.config.production_reports.values():
            if r.production_month == month:
                return r
        return None

    def _month_locked(self, month: str) -> bool:
        return self._report_for_month(month) is not None

    def _tax_liabilities_for_month(self, month: str):
        return [l for l in self.config.tax_liabilities.values() if l.production_month == month]

    def _month_tax_reported_or_paid(self, month: str) -> bool:
        ls = self._tax_liabilities_for_month(month)
        if not ls:
            return False
        return all(l.report_status in ("Reported", "Paid") for l in ls)

    def _month_tax_paid(self, month: str) -> bool:
        return all(l.payment_status == "Paid" for l in self._tax_liabilities_for_month(month))

    def _lease_month_totals(self, lease_id: str, month: str):
        oil = 0.0
        gas = 0.0
        n = 0
        for rec in self.config.production_records.values():
            if rec.lease_id == lease_id and rec.production_month == month:
                oil += rec.oil_bbl
                gas += rec.gas_mcf
                n += 1
        return oil, gas, n

    # ---- discovery ---------------------------------------------------------
    @tool
    def get_operator_profile(self) -> dict:
        """Return the operator identity and the simulated current date.

        Returns:
            The OperatorProfile including today derived from the current clock.
        """
        op = self.config.operator
        d = op.model_dump()
        d["today"] = self._today()
        return d

    @tool
    def get_reference_data(self, table: str, query: Optional[str] = None, limit: int = 50) -> dict:
        """Resolve controlled codes or read statutory constants from reference data.

        Args:
            table: Reference table name (e.g. districts, counties, well_types, tax_rates, due_offsets).
            query: Optional filter on code or description.
            limit: Maximum rows to return.

        Returns:
            Matched reference rows.
        """
        matching = [r for k, r in self.config.references.items() if r.table == table]
        if not matching:
            return {"error": {"code": "UNKNOWN_TABLE", "message": f"Reference table '{table}' does not exist.",
                              "subject_id": None, "details": {}}}
        if query:
            q = query.lower()
            matching = [r for r in matching if q in r.code.lower() or q in r.description.lower()]
        matching = sorted(matching, key=lambda r: r.code)
        return self._page([r.model_dump() for r in matching], limit, None)

    @tool
    def list_leases(self, status: Optional[str] = None, owner_id: Optional[str] = None,
                    county: Optional[str] = None, limit: int = 50, cursor: Optional[str] = None) -> dict:
        """List leases filtered by status, owner, or county.

        Args:
            status: Filter by lease status.
            owner_id: Filter by an owner on the lease.
            county: Filter by county.
            limit: Page size.
            cursor: Pagination cursor.

        Returns:
            Pages of Lease rows.
        """
        leases = list(self.config.leases.values())
        if status:
            leases = [l for l in leases if l.status == status]
        if owner_id:
            leases = [l for l in leases if owner_id in l.royalty_owners]
        if county:
            leases = [l for l in leases if l.county == county]
        leases = sorted(leases, key=lambda l: l.lease_id)
        return self._page([l.model_dump() for l in leases], limit, cursor)

    @tool
    def get_lease(self, lease_id: str) -> dict:
        """Read one lease including its royalty owners and wells.

        Args:
            lease_id: Lease identifier.

        Returns:
            The Lease with nested royalty owners and wells.
        """
        lease = self.config.leases.get(lease_id)
        if lease is None:
            return {"error": {"code": "LEASE_NOT_FOUND", "message": f"Lease {lease_id} not found.",
                              "subject_id": lease_id, "details": {}}}
        owners = []
        for oid in lease.royalty_owners:
            o = self.config.royalty_owners.get(oid)
            if o:
                owners.append({"owner_id": o.owner_id, "name": o.name,
                               "ownership_interest_pct": o.ownership_interest_pct, "status": o.status})
        wells = [{"well_id": w.well_id, "api_number": w.api_number, "well_status": w.well_status}
                 for w in self.config.wells.values() if w.lease_id == lease_id]
        d = lease.model_dump()
        d["royalty_owners"] = owners
        d["wells"] = wells
        return d

    @tool
    def create_lease(self, lease_name: str, county: str, api_prefix: str, lease_type: str,
                     tract_acres: float, operating_interest_pct: float,
                     royalty_owners: list) -> dict:
        """Open a new lease record with initial royalty owners.

        Args:
            lease_name: Lease name.
            county: County (must be in reference data).
            api_prefix: API number prefix for wells in this lease.
            lease_type: oil, gas, or dual.
            tract_acres: Tract acreage.
            operating_interest_pct: Operator retained interest as decimal.
            royalty_owners: List of owner_id references.

        Returns:
            The created Lease.
        """
        if not self._has_ref("counties", county):
            return {"error": {"code": "INVALID_COUNTY", "message": f"County '{county}' is not in the reference data.",
                              "subject_id": None, "details": {}}}
        if not self._has_ref("lease_types", lease_type):
            return {"error": {"code": "INVALID_LEASE_TYPE", "message": f"Lease type '{lease_type}' is invalid.",
                              "subject_id": None, "details": {}}}
        for l in self.config.leases.values():
            if l.lease_name == lease_name and l.county == county:
                return {"error": {"code": "DUPLICATE_LEASE",
                                  "message": f"Lease {lease_name} in {county} already exists.",
                                  "subject_id": l.lease_id, "details": {}}}
        for oid in royalty_owners:
            o = self.config.royalty_owners.get(oid)
            if o is None or o.status != "Active":
                return {"error": {"code": "UNKNOWN_OWNER", "message": f"Owner {oid} does not exist or is inactive.",
                                  "subject_id": oid, "details": {}}}
        if not (0.0 <= operating_interest_pct <= 1.0):
            return {"error": {"code": "INVALID_INTEREST", "message": "operating_interest_pct must be between 0 and 1.",
                              "subject_id": None, "details": {}}}
        if tract_acres < 0:
            return {"error": {"code": "INVALID_ACREAGE", "message": "tract_acres must be non-negative.",
                              "subject_id": None, "details": {}}}
        lease_id = self._next_id("ls_", "lease_seq", self.config.leases)
        lease_number = f"LN-{self.config.lease_seq:03d}"
        lease = Lease(
            lease_id=lease_id, lease_number=lease_number, lease_name=lease_name, county=county,
            state="TX", api_prefix=api_prefix, lease_type=lease_type, tract_acres=tract_acres,
            operating_interest_pct=operating_interest_pct, royalty_owners=list(royalty_owners), status="Active",
        )
        self.config.leases[lease_id] = lease
        return lease.model_dump()

    @tool
    def list_wells(self, lease_id: Optional[str] = None, well_type: Optional[str] = None,
                   well_status: Optional[str] = None, county: Optional[str] = None,
                   limit: int = 50, cursor: Optional[str] = None) -> dict:
        """List wells filtered by lease, type, status, or county.

        Args:
            lease_id: Filter by lease.
            well_type: Filter by well type.
            well_status: Filter by well status.
            county: Filter by county.
            limit: Page size.
            cursor: Pagination cursor.

        Returns:
            Pages of Well rows.
        """
        wells = list(self.config.wells.values())
        if lease_id:
            wells = [w for w in wells if w.lease_id == lease_id]
        if well_type:
            wells = [w for w in wells if w.well_type == well_type]
        if well_status:
            wells = [w for w in wells if w.well_status == well_status]
        if county:
            wells = [w for w in wells if w.county == county]
        wells = sorted(wells, key=lambda w: w.well_id)
        result = []
        for w in wells:
            d = w.model_dump()
            d["is_plugged"] = w.well_status == "Plugged"
            result.append(d)
        return self._page(result, limit, cursor)

    @tool
    def get_well(self, well_id: str, include_production: bool = False) -> dict:
        """Read one well and optionally its production history.

        Args:
            well_id: Well identifier.
            include_production: Include nested production history.

        Returns:
            The Well, plus production history if requested.
        """
        well = self.config.wells.get(well_id)
        if well is None:
            return {"error": {"code": "WELL_NOT_FOUND", "message": f"Well {well_id} not found.",
                              "subject_id": well_id, "details": {}}}
        d = well.model_dump()
        d["is_plugged"] = well.well_status == "Plugged"
        if include_production:
            recs = [r for r in self.config.production_records.values() if r.well_id == well_id]
            recs = sorted(recs, key=lambda r: (r.production_month, r.production_id))
            d["production_history"] = [r.model_dump() for r in recs]
        return d

    @tool
    def file_well_completion(self, api_number: str, lease_id: str, well_number: str, well_name: str,
                             field_name: str, field_code: str, well_type: str, completion_date: str,
                             total_depth_ft: int, initial_production_date: str,
                             meter_factor: float = 1.0) -> dict:
        """Create a producing well record (the W-3 completion act).

        Args:
            api_number: 14-digit API number (format XX-XXX-XXXXX).
            lease_id: Owning lease.
            well_number: Well number within lease.
            well_name: Well name.
            field_name: Producing field name.
            field_code: RRC field code.
            well_type: oil, gas, or dual.
            completion_date: Completion date YYYY-MM-DD.
            total_depth_ft: Total depth in feet.
            initial_production_date: First production date YYYY-MM-DD.
            meter_factor: Meter factor.

        Returns:
            The created Well.
        """
        import re
        if not re.fullmatch(r"\d{2}-\d{3}-\d{5}", api_number):
            return {"error": {"code": "MALFORMED_API_NUMBER",
                              "message": f"API number {api_number} must match XX-XXX-XXXXX.",
                              "subject_id": None, "details": {}}}
        for w in self.config.wells.values():
            if w.api_number == api_number:
                return {"error": {"code": "DUPLICATE_API_NUMBER",
                                  "message": f"API number {api_number} already exists.",
                                  "subject_id": w.well_id, "details": {}}}
        lease = self.config.leases.get(lease_id)
        if lease is None:
            return {"error": {"code": "LEASE_NOT_FOUND", "message": f"Lease {lease_id} not found.",
                              "subject_id": lease_id, "details": {}}}
        if not self._has_ref("well_types", well_type):
            return {"error": {"code": "INVALID_WELL_TYPE", "message": f"Well type '{well_type}' is invalid.",
                              "subject_id": None, "details": {}}}
        if not self._has_ref("counties", lease.county):
            return {"error": {"code": "INVALID_COUNTY", "message": f"County '{lease.county}' not in reference data.",
                              "subject_id": None, "details": {}}}
        if not self._valid_date(completion_date):
            return {"error": {"code": "INVALID_DATE",
                              "message": f"completion_date '{completion_date}' is not a valid date.",
                              "subject_id": None, "details": {}}}
        if not self._valid_date(initial_production_date):
            return {"error": {"code": "INVALID_DATE",
                              "message": f"initial_production_date '{initial_production_date}' is not a valid date.",
                              "subject_id": None, "details": {}}}
        if total_depth_ft <= 0:
            return {"error": {"code": "INVALID_DEPTH", "message": "total_depth_ft must be positive.",
                              "subject_id": None, "details": {}}}
        if meter_factor < 0:
            return {"error": {"code": "INVALID_METER_FACTOR", "message": "meter_factor must be non-negative.",
                              "subject_id": None, "details": {}}}
        window = self.config.operator.policy_windows.get("completion_days", 30)
        if self._days_between(completion_date, self._today()) > window:
            return {"error": {"code": "COMPLETION_OUT_OF_WINDOW",
                              "message": f"Completion date {completion_date} is outside the {window}-day filing window.",
                              "subject_id": None, "details": {}}}
        well_id = self._next_id("wl_", "well_seq", self.config.wells)
        district = self._county_district(lease.county) or self.config.operator.district
        well = Well(
            well_id=well_id, api_number=api_number, well_number=well_number, lease_id=lease_id,
            lease_name=lease.lease_name, operator_number=self.config.operator.operator_number,
            well_type=well_type, field_name=field_name, field_code=field_code, county=lease.county,
            district=district, completion_date=completion_date, completion_status="Completed",
            total_depth_ft=total_depth_ft, initial_production_date=initial_production_date,
            meter_factor=meter_factor, well_status="Producing", proration_status="Allowed",
            disposal_method="SWD", last_production_month=None,
        )
        self.config.wells[well_id] = well
        d = well.model_dump()
        d["is_plugged"] = False
        return d

    @tool
    def update_well_status(self, well_id: str, well_status: str, effective_date: str, reason: str) -> dict:
        """Change a well's status (Shut-in, Temporarily-Abandoned, or Plugged).

        Args:
            well_id: Well identifier.
            well_status: Target status: Shut-in, Temporarily-Abandoned, or Plugged.
            effective_date: Effective date YYYY-MM-DD.
            reason: Reason for the status change.

        Returns:
            The updated Well.
        """
        well = self.config.wells.get(well_id)
        if well is None:
            return {"error": {"code": "WELL_NOT_FOUND", "message": f"Well {well_id} not found.",
                              "subject_id": well_id, "details": {}}}
        if not self._has_ref("well_statuses", well_status):
            return {"error": {"code": "INVALID_STATUS", "message": f"Well status '{well_status}' is invalid.",
                              "subject_id": well_id, "details": {}}}
        if well_status == "Producing":
            return {"error": {"code": "ILLEGAL_STATUS_TRANSITION",
                              "message": "Cannot transition to Producing via this tool; use file_well_completion.",
                              "subject_id": well_id, "details": {}}}
        if well.well_status == "Plugged":
            return {"error": {"code": "ILLEGAL_STATUS_TRANSITION",
                              "message": "Cannot transition a Plugged well.",
                              "subject_id": well_id, "details": {}}}
        if well_status == "Plugged":
            pending = [r for r in self.config.production_records.values()
                       if r.well_id == well_id and r.status in ("Pending", "Reopened")]
            unpaid_royalties = False
            for ws in self.config.royalty_settlements.values():
                if ws.lease_id == well.lease_id and ws.status in ("Open", "Computed"):
                    unpaid_royalties = True
            if pending or unpaid_royalties:
                return {"error": {"code": "OPEN_BALANCE",
                                  "message": "Cannot plug the well with an open production or royalty balance.",
                                  "subject_id": well_id, "details": {}}}
        well.well_status = well_status
        d = well.model_dump()
        d["effective_date"] = effective_date
        d["reason"] = reason
        d["is_plugged"] = well.well_status == "Plugged"
        return d

    @tool
    def record_monthly_production(self, well_id: str, production_month: str, oil_bbl: float = 0.0,
                                  gas_mcf: float = 0.0, water_bbl: float = 0.0, days_produced: int = None,
                                  measurement_method: str = None) -> dict:
        """Capture a well's monthly oil/gas/water volumes.

        Args:
            well_id: Producing well.
            production_month: Production month YYYY-MM (current or one-prior).
            oil_bbl: Oil volume in barrels.
            gas_mcf: Gas volume in mcf.
            water_bbl: Water volume in barrels.
            days_produced: Days the well produced.
            measurement_method: Measurement method.

        Returns:
            The ProductionRecord with status Pending.
        """
        well = self.config.wells.get(well_id)
        if well is None:
            return {"error": {"code": "WELL_NOT_FOUND", "message": f"Well {well_id} not found.",
                              "subject_id": well_id, "details": {}}}
        if well.well_status != "Producing":
            return {"error": {"code": "WELL_NOT_PRODUCING",
                              "message": f"Well {well_id} ({well.well_status}) cannot record production.",
                              "subject_id": well_id, "details": {}}}
        today_ym = self._today()[:7]
        allowed = {today_ym, self._prev_month(today_ym)}
        if production_month not in allowed:
            return {"error": {"code": "MONTH_OUT_OF_WINDOW",
                              "message": f"Production month {production_month} is outside the open window.",
                              "subject_id": None, "details": {}}}
        if self._month_locked(production_month):
            return {"error": {"code": "PRODUCTION_MONTH_LOCKED",
                              "message": f"Production month {production_month} is already reported and locked.",
                              "subject_id": self._report_for_month(production_month).report_id, "details": {}}}
        if measurement_method is None or not self._has_ref("measurement_methods", measurement_method):
            return {"error": {"code": "INVALID_MEASUREMENT_METHOD",
                              "message": f"Measurement method '{measurement_method}' is invalid.",
                              "subject_id": None, "details": {}}}
        if days_produced is None or not (0 <= days_produced <= 31):
            return {"error": {"code": "INVALID_DAYS", "message": "days_produced must be 0-31.", "subject_id": None, "details": {}}}
        if oil_bbl < 0 or gas_mcf < 0 or water_bbl < 0:
            return {"error": {"code": "INVALID_VOLUME", "message": "Volumes must be non-negative.", "subject_id": None, "details": {}}}
        if well.well_type == "oil":
            if oil_bbl <= 0:
                return {"error": {"code": "VOLUME_TYPE_MISMATCH", "message": "An oil well must report oil volume.",
                                  "subject_id": well_id, "details": {}}}
            if gas_mcf > 0:
                return {"error": {"code": "VOLUME_TYPE_MISMATCH", "message": "An oil well cannot report gas volume.",
                                  "subject_id": well_id, "details": {}}}
            oil_reported, gas_reported = True, False
        elif well.well_type == "gas":
            if gas_mcf <= 0:
                return {"error": {"code": "VOLUME_TYPE_MISMATCH", "message": "A gas well must report gas volume.",
                                  "subject_id": well_id, "details": {}}}
            if oil_bbl > 0:
                return {"error": {"code": "VOLUME_TYPE_MISMATCH", "message": "A gas well cannot report oil volume.",
                                  "subject_id": well_id, "details": {}}}
            oil_reported, gas_reported = False, True
        else:  # dual
            if oil_bbl <= 0 and gas_mcf <= 0:
                return {"error": {"code": "VOLUME_TYPE_MISMATCH",
                                  "message": "A dual well must report oil and/or gas volume.",
                                  "subject_id": well_id, "details": {}}}
            oil_reported, gas_reported = True, True
        pid = self._next_id("pr_", "production_seq", self.config.production_records)
        rec = ProductionRecord(
            production_id=pid, well_id=well_id, lease_id=well.lease_id, production_month=production_month,
            oil_bbl=oil_bbl, gas_mcf=gas_mcf, water_bbl=water_bbl, days_produced=days_produced,
            measurement_method=measurement_method, oil_reported=oil_reported, gas_reported=gas_reported,
            status="Pending",
        )
        self.config.production_records[pid] = rec
        well.last_production_month = production_month
        return rec.model_dump()

    @tool
    def list_production_records(self, well_id: Optional[str] = None, lease_id: Optional[str] = None,
                                production_month: Optional[str] = None, status: Optional[str] = None,
                                limit: int = 50, cursor: Optional[str] = None) -> dict:
        """Query captured volumes by well, lease, month, or status.

        Args:
            well_id: Filter by well.
            lease_id: Filter by lease.
            production_month: Filter by month.
            status: Filter by record status.
            limit: Page size.
            cursor: Pagination cursor.

        Returns:
            Pages of ProductionRecord rows.
        """
        recs = list(self.config.production_records.values())
        if well_id:
            recs = [r for r in recs if r.well_id == well_id]
        if lease_id:
            recs = [r for r in recs if r.lease_id == lease_id]
        if production_month:
            recs = [r for r in recs if r.production_month == production_month]
        if status:
            recs = [r for r in recs if r.status == status]
        recs = sorted(recs, key=lambda r: (r.production_month, r.production_id))
        return self._page([r.model_dump() for r in recs], limit, cursor)

    @tool
    def prepare_production_report(self, production_month: str, as_of: Optional[str] = None) -> dict:
        """Assemble the P-2 draft for a production month.

        Args:
            production_month: Production month YYYY-MM.
            as_of: Reference date (informational).

        Returns:
            The MonthlyProductionReport draft with field totals and warnings.
        """
        if not self._valid_month(production_month):
            return {"error": {"code": "INVALID_MONTH",
                              "message": f"Production month '{production_month}' is invalid.",
                              "subject_id": None, "details": {}}}
        existing = self._report_for_month(production_month)
        if existing and existing.submission_status in ("Submitted", "Accepted", "Rejected"):
            return {"error": {"code": "MONTH_ALREADY_SUBMITTED",
                              "message": f"Production month {production_month} is already submitted.",
                              "subject_id": existing.report_id, "details": {}}}
        recs = [r for r in self.config.production_records.values() if r.production_month == production_month]
        by_field = {}
        for r in recs:
            well = self.config.wells.get(r.well_id)
            fcode = well.field_code if well else "UNKNOWN"
            by_field.setdefault(fcode, {"field_code": fcode, "oil_bbl": 0.0, "gas_mcf": 0.0, "well_count": 0})
            by_field[fcode]["oil_bbl"] += r.oil_bbl
            by_field[fcode]["gas_mcf"] += r.gas_mcf
            by_field[fcode]["well_count"] += 1
        field_totals = [FieldTotal(**by_field[k]) for k in sorted(by_field)]
        # Missing-volume warnings: producing wells that existed in the month but have no record.
        warned = []
        for w in self.config.wells.values():
            if w.well_status == "Producing" and w.initial_production_date and self._to_date(w.initial_production_date) <= self._to_date(production_month + "-28"):
                if not any(r.well_id == w.well_id and r.production_month == production_month for r in recs):
                    warned.append(f"Well {w.well_id} has no reported volumes for {production_month}")
        due_date = self._day_in_next_month(production_month, self.config.operator.policy_windows.get("rrc_report_days", 25))
        if existing:
            existing.submission_status = "Draft"
            existing.due_date = due_date
            existing.warnings = warned
            existing.field_totals = field_totals
            existing.well_records = sorted(r.production_id for r in recs)
            return existing.model_dump()
        report = MonthlyProductionReport(
            report_id=self._next_id("rpr_", "report_seq", self.config.production_reports),
            production_month=production_month, operator_number=self.config.operator.operator_number,
            due_date=due_date, submission_status="Draft", warnings=warned,
            field_totals=field_totals, well_records=sorted(r.production_id for r in recs),
        )
        self.config.production_reports[report.report_id] = report
        return report.model_dump()

    @tool
    def submit_production_report(self, report_id: str, submitted_date: str, signer_name: str) -> dict:
        """Certify and file the P-2 with the RRC.

        Args:
            report_id: Draft report identifier.
            submitted_date: Date of submission YYYY-MM-DD.
            signer_name: Signing officer name.

        Returns:
            The submitted MonthlyProductionReport.
        """
        report = self.config.production_reports.get(report_id)
        if report is None:
            return {"error": {"code": "REPORT_NOT_FOUND", "message": f"Report {report_id} not found.",
                              "subject_id": report_id, "details": {}}}
        if not self._valid_date(submitted_date):
            return {"error": {"code": "INVALID_DATE",
                              "message": f"submitted_date '{submitted_date}' is not a valid date.",
                              "subject_id": None, "details": {}}}
        if report.submission_status in ("Submitted", "Accepted", "Rejected"):
            return {"error": {"code": "MONTH_ALREADY_SUBMITTED",
                              "message": f"Production month {report.production_month} is already submitted.",
                              "subject_id": report_id, "details": {}}}
        month = report.production_month
        recs = [r for r in self.config.production_records.values() if r.production_month == month]
        for w in self.config.wells.values():
            if w.well_status == "Producing" and w.initial_production_date \
                    and self._to_date(w.initial_production_date) <= self._to_date(month + "-28"):
                if not any(r.well_id == w.well_id and r.production_month == month for r in recs):
                    return {"error": {"code": "MISSING_VOLUMES",
                                      "message": f"Production month {month} has wells with un-reported volumes.",
                                      "subject_id": report_id, "details": {}}}
        # Lock production records as Reported.
        for r in recs:
            r.status = "Reported"
        self.config.acceptance_seq += 1
        report.submission_status = "Submitted"
        report.submitted_date = submitted_date
        report.acceptance_number = f"RRC-A-{self.config.acceptance_seq:06d}"
        if submitted_date > report.due_date:
            report.warnings.append(f"Filed late: due {report.due_date}, submitted {submitted_date}.")
        return report.model_dump()

    @tool
    def get_production_report(self, report_id: str) -> dict:
        """Read a filed P-2 aggregate.

        Args:
            report_id: Report identifier.

        Returns:
            The MonthlyProductionReport.
        """
        report = self.config.production_reports.get(report_id)
        if report is None:
            return {"error": {"code": "REPORT_NOT_FOUND", "message": f"Report {report_id} not found.",
                              "subject_id": report_id, "details": {}}}
        return report.model_dump()

    @tool
    def compute_severance_tax(self, production_month: str, oil_market_price_per_bbl: float = None,
                              gas_market_price_per_mcf: float = None, low_producing_well_credits: float = 0.0) -> dict:
        """Compute the oil and/or gas tax liability for a P-2-reported month.

        Args:
            production_month: Production month (must be P-2 reported).
            oil_market_price_per_bbl: Market price per barrel.
            gas_market_price_per_mcf: Market price per mcf.
            low_producing_well_credits: Credit for low-producing wells in USD.

        Returns:
            The SeveranceTaxLiability (single commodity) or an items list when both.
        """
        report = self._report_for_month(production_month)
        if report is None or report.submission_status != "Submitted":
            return {"error": {"code": "MONTH_NOT_REPORTED",
                              "message": f"Production month {production_month} has not been P-2 reported.",
                              "subject_id": None, "details": {}}}
        if low_producing_well_credits < 0:
            return {"error": {"code": "INVALID_CREDIT", "message": "low_producing_well_credits must be non-negative.",
                              "subject_id": None, "details": {}}}
        if oil_market_price_per_bbl is not None and oil_market_price_per_bbl < 0:
            return {"error": {"code": "INVALID_PRICE", "message": "oil_market_price_per_bbl must be non-negative.",
                              "subject_id": None, "details": {}}}
        if gas_market_price_per_mcf is not None and gas_market_price_per_mcf < 0:
            return {"error": {"code": "INVALID_PRICE", "message": "gas_market_price_per_mcf must be non-negative.",
                              "subject_id": None, "details": {}}}
        recs = [r for r in self.config.production_records.values() if r.production_month == production_month]
        oil_total = round(sum(r.oil_bbl for r in recs if r.oil_reported), 2)
        gas_total = round(sum(r.gas_mcf for r in recs if r.gas_reported), 2)
        oil_rate = self._ref("tax_rates", "oil_production_tax")
        gas_rate = self._ref("tax_rates", "gas_severance_tax")
        if oil_rate is None or gas_rate is None:
            return {"error": {"code": "RATE_TABLE_MISSING",
                              "message": "Tax rate reference data is missing.", "subject_id": None, "details": {}}}
        due = self._day_in_next_month(production_month, self.config.operator.policy_windows.get("tax_payment_days", 20))
        created = []
        if oil_total > 0:
            market = round(oil_total * (oil_market_price_per_bbl or 0.0), 2)
            base = round(market * oil_rate.attributes.get("rate_pct", 4.6) / 100.0, 2)
            tax_due = round(base - low_producing_well_credits, 2)
            if tax_due < 0:
                tax_due = 0.0
            liab = SeveranceTaxLiability(
                liability_id=self._next_id("tax_", "tax_seq", self.config.tax_liabilities),
                production_month=production_month, commodity="oil", gross_production_units=oil_total,
                market_value_usd=market, tax_rate_pct=oil_rate.attributes.get("rate_pct", 4.6),
                base_tax_usd=base, low_producing_well_credit=low_producing_well_credits,
                tax_due_usd=tax_due, report_due_date=due, report_status="Open", payment_status="Open",
                total_due_usd=tax_due,
            )
            self.config.tax_liabilities[liab.liability_id] = liab
            created.append(liab)
        if gas_total > 0:
            market = round(gas_total * (gas_market_price_per_mcf or 0.0), 2)
            base = round(market * gas_rate.attributes.get("rate_pct", 7.5) / 100.0, 2)
            tax_due = round(base - low_producing_well_credits, 2)
            if tax_due < 0:
                tax_due = 0.0
            liab = SeveranceTaxLiability(
                liability_id=self._next_id("tax_", "tax_seq", self.config.tax_liabilities),
                production_month=production_month, commodity="gas", gross_production_units=gas_total,
                market_value_usd=market, tax_rate_pct=gas_rate.attributes.get("rate_pct", 7.5),
                base_tax_usd=base, low_producing_well_credit=low_producing_well_credits,
                tax_due_usd=tax_due, report_due_date=due, report_status="Open", payment_status="Open",
                total_due_usd=tax_due,
            )
            self.config.tax_liabilities[liab.liability_id] = liab
            created.append(liab)
        if len(created) == 1:
            return created[0].model_dump()
        return {"items": [l.model_dump() for l in created], "has_more": False}

    @tool
    def list_tax_liabilities(self, production_month: Optional[str] = None, commodity: Optional[str] = None,
                             report_status: Optional[str] = None, payment_status: Optional[str] = None,
                             overdue_only: bool = False, limit: int = 50) -> dict:
        """List tax liabilities with optional overdue filtering.

        Args:
            production_month: Filter by month.
            commodity: Filter by commodity.
            report_status: Filter by report_status.
            payment_status: Filter by payment_status.
            overdue_only: Only overdue liabilities.
            limit: Page size.

        Returns:
            Pages of liabilities.
        """
        ls = list(self.config.tax_liabilities.values())
        if production_month:
            ls = [l for l in ls if l.production_month == production_month]
        if commodity:
            ls = [l for l in ls if l.commodity == commodity]
        if report_status:
            ls = [l for l in ls if l.report_status == report_status]
        if payment_status:
            ls = [l for l in ls if l.payment_status == payment_status]
        if overdue_only:
            ls = [l for l in ls if l.report_due_date < self._today() and l.payment_status != "Paid"]
        ls = sorted(ls, key=lambda l: (l.production_month, l.commodity, l.liability_id))
        return self._page([l.model_dump() for l in ls], limit, None)

    def _tax_penalty_interest(self, tax_due: float, due_date: str, paid_date: str) -> tuple:
        months = self._months_between(due_date, paid_date)
        penalty_rate = self._ref("tax_rates", "late_penalty_pct").attributes.get("rate_pct", 5.0) / 100.0
        interest_rate = self._ref("tax_rates", "interest_pct_per_month").attributes.get("rate_pct", 1.0) / 100.0
        cap_rate = self._ref("tax_rates", "interest_cap_pct").attributes.get("rate_pct", 10.0) / 100.0
        penalty = round(tax_due * penalty_rate, 2) if paid_date > due_date else 0.0
        interest = 0.0
        if paid_date > due_date and months > 0:
            interest = round(tax_due * interest_rate * months, 2)
            interest = min(interest, round(tax_due * cap_rate, 2))
        return penalty, interest

    @tool
    def file_tax_report(self, liability_id: str, submitted_date: str, signer_name: str) -> dict:
        """File Comptroller Form 01-117 agreeing a computed liability.

        Args:
            liability_id: Liability identifier.
            submitted_date: Filing date YYYY-MM-DD.
            signer_name: Signing officer name.

        Returns:
            The liability with report_status Reported.
        """
        liab = self.config.tax_liabilities.get(liability_id)
        if liab is None:
            return {"error": {"code": "LIABILITY_NOT_FOUND", "message": f"Liability {liability_id} not found.",
                              "subject_id": liability_id, "details": {}}}
        if liab.report_status != "Open":
            return {"error": {"code": "ALREADY_REPORTED", "message": f"Liability {liability_id} is already reported.",
                              "subject_id": liability_id, "details": {}}}
        if not self._valid_date(submitted_date):
            return {"error": {"code": "INVALID_DATE",
                              "message": f"submitted_date '{submitted_date}' is not a valid date.",
                              "subject_id": None, "details": {}}}
        penalty, interest = self._tax_penalty_interest(liab.tax_due_usd, liab.report_due_date, submitted_date)
        liab.report_status = "Reported"
        liab.submitted_date = submitted_date
        liab.late_filing = submitted_date > liab.report_due_date
        liab.penalty_usd = penalty
        liab.interest_usd = interest
        liab.total_due_usd = round(liab.tax_due_usd + penalty + interest, 2)
        return liab.model_dump()

    @tool
    def record_tax_payment(self, liability_id: str, amount_usd: float, paid_date: str,
                           method: str = "EFT", confirmation_reference: str = None) -> dict:
        """Remit tax to the Comptroller and mark a liability Paid.

        Args:
            liability_id: Liability identifier.
            amount_usd: Payment amount (must equal tax_due plus any penalty/interest).
            paid_date: Payment date YYYY-MM-DD.
            method: EFT or Wire.
            confirmation_reference: Comptroller confirmation number.

        Returns:
            The TaxPayment and updated liability.
        """
        liab = self.config.tax_liabilities.get(liability_id)
        if liab is None:
            return {"error": {"code": "LIABILITY_NOT_FOUND", "message": f"Liability {liability_id} not found.",
                              "subject_id": liability_id, "details": {}}}
        if liab.report_status not in ("Reported", "Open"):
            return {"error": {"code": "LIABILITY_NOT_REPORTED",
                              "message": f"Liability {liability_id} has not been computed/filed.",
                              "subject_id": liability_id, "details": {}}}
        if not self._valid_date(paid_date):
            return {"error": {"code": "INVALID_DATE",
                              "message": f"paid_date '{paid_date}' is not a valid date.",
                              "subject_id": None, "details": {}}}
        penalty, interest = self._tax_penalty_interest(liab.tax_due_usd, liab.report_due_date, paid_date)
        expected = round(liab.tax_due_usd + penalty + interest, 2)
        if round(amount_usd, 2) != expected:
            return {"error": {"code": "PAYMENT_AMOUNT_MISMATCH",
                              "message": f"Payment ${amount_usd:.2f} does not match expected ${expected:.2f}.",
                              "subject_id": liability_id, "details": {"tax_due_usd": liab.tax_due_usd,
                                                                      "penalty_usd": penalty, "interest_usd": interest,
                                                                      "expected_total": expected}}}
        self.config.tpay_seq += 1
        pid = f"tpay_{self.config.tpay_seq:04d}"
        late = paid_date > liab.report_due_date
        payment = TaxPayment(
            payment_id=pid, liability_id=liability_id, production_month=liab.production_month,
            commodity=liab.commodity, amount_usd=round(amount_usd, 2), due_date=liab.report_due_date,
            paid_date=paid_date, method=method,
            confirmation_number=confirmation_reference or f"TX-CONF-{90000 + self.config.tpay_seq}",
            penalty_usd=penalty, interest_usd=interest, status="Late" if late else "Paid",
        )
        self.config.tax_payments[pid] = payment
        liab.payment_status = "Paid"
        liab.report_status = "Paid"
        liab.penalty_usd = penalty
        liab.interest_usd = interest
        liab.total_due_usd = expected
        return {"payment": payment.model_dump(), "liability": liab.model_dump()}

    @tool
    def list_royalty_owners(self, lease_id: Optional[str] = None, owner_type: Optional[str] = None,
                            status: Optional[str] = None, limit: int = 50, cursor: Optional[str] = None) -> dict:
        """List royalty owners on a lease.

        Args:
            lease_id: Filter by lease.
            owner_type: Filter by owner type.
            status: Filter by status.
            limit: Page size.
            cursor: Pagination cursor.

        Returns:
            Pages of owners.
        """
        owners = list(self.config.royalty_owners.values())
        if lease_id:
            owners = [o for o in owners if o.lease_id == lease_id]
        if owner_type:
            owners = [o for o in owners if o.owner_type == owner_type]
        if status:
            owners = [o for o in owners if o.status == status]
        owners = sorted(owners, key=lambda o: o.owner_id)
        return self._page([o.model_dump() for o in owners], limit, cursor)

    @tool
    def get_royalty_owner(self, owner_id: str) -> dict:
        """Read an owner together with the ids of their division orders.

        Args:
            owner_id: Owner identifier.

        Returns:
            The owner with a division_order_ids list referencing each division order in
            division_order_id order; resolve an id with get_division_order.
        """
        owner = self.config.royalty_owners.get(owner_id)
        if owner is None:
            return {"error": {"code": "OWNER_NOT_FOUND", "message": f"Owner {owner_id} not found.",
                              "subject_id": owner_id, "details": {}}}
        dos = [d for d in self.config.division_orders.values() if d.owner_id == owner_id]
        dos = sorted(dos, key=lambda d: d.division_order_id)
        d = owner.model_dump()
        d["division_order_ids"] = [x.division_order_id for x in dos]
        return d

    @tool
    def get_division_order(self, division_order_id: str) -> dict:
        """Read one division order (division of interest) by its identifier.

        Args:
            division_order_id: Division order identifier, as returned in get_royalty_owner's
                division_order_ids list.

        Returns:
            The DivisionOrder record (division_order_id, lease_id, owner_id,
            net_revenue_interest, gross_royalty_fraction, effective_date, superseded_by,
            status), or a not-found error.
        """
        division_order = self.config.division_orders.get(division_order_id)
        if division_order is None:
            return {"error": {"code": "DIVISION_ORDER_NOT_FOUND",
                              "message": f"Division order {division_order_id} not found.",
                              "subject_id": division_order_id, "details": {}}}
        return division_order.model_dump()

    @tool
    def set_division_order(self, lease_id: str, owner_id: str, net_revenue_interest: float,
                           gross_royalty_fraction: float, effective_date: str) -> dict:
        """Record or fix an owner's division-of-interest (NRI) and supersede the prior order.

        Args:
            lease_id: Lease the order applies to.
            owner_id: Owner the order applies to; must be on the lease.
            net_revenue_interest: Owner's NRI as decimal.
            gross_royalty_fraction: Gross royalty fraction as decimal.
            effective_date: Effective date YYYY-MM-DD.

        Returns:
            The new DivisionOrder.
        """
        owner = self.config.royalty_owners.get(owner_id)
        if owner is None:
            return {"error": {"code": "OWNER_NOT_FOUND", "message": f"Owner {owner_id} not found.",
                              "subject_id": owner_id, "details": {}}}
        if owner.lease_id != lease_id:
            return {"error": {"code": "WRONG_LEASE",
                              "message": f"Owner {owner_id} is not on lease {lease_id}.",
                              "subject_id": owner_id, "details": {}}}
        if not (0.0 <= net_revenue_interest <= 1.0):
            return {"error": {"code": "NRI_OUT_OF_RANGE",
                              "message": "Net revenue interest must be between 0 and 1.",
                              "subject_id": None, "details": {}}}
        if not (0.0 <= gross_royalty_fraction <= 1.0):
            return {"error": {"code": "NRI_OUT_OF_RANGE",
                              "message": "Gross royalty fraction must be between 0 and 1.",
                              "subject_id": None, "details": {}}}
        if not self._valid_date(effective_date):
            return {"error": {"code": "INVALID_DATE",
                              "message": f"effective_date '{effective_date}' is not a valid date.",
                              "subject_id": None, "details": {}}}
        if net_revenue_interest > owner.ownership_interest_pct + 1e-6:
            return {"error": {"code": "NRI_MISMATCH",
                              "message": f"NRI {net_revenue_interest} cannot exceed the owner's ownership interest "
                                         f"{owner.ownership_interest_pct}.",
                              "subject_id": owner_id, "details": {}}}
        for do in self.config.division_orders.values():
            if do.owner_id == owner_id and do.lease_id == lease_id and do.status == "Active":
                if do.effective_date == effective_date:
                    return {"error": {"code": "DUPLICATE_DIVISION_ORDER",
                                      "message": f"Owner {owner_id} has an active division order effective on {effective_date}.",
                                      "subject_id": do.division_order_id, "details": {}}}
        do_id = self._next_id("do_", "do_seq", self.config.division_orders)
        do = DivisionOrder(
            division_order_id=do_id, lease_id=lease_id, owner_id=owner_id,
            net_revenue_interest=net_revenue_interest, gross_royalty_fraction=gross_royalty_fraction,
            effective_date=effective_date, superseded_by=None, status="Active",
        )
        # Supersede any prior active order for this owner/lease with an earlier effective date.
        for old in self.config.division_orders.values():
            if old.owner_id == owner_id and old.lease_id == lease_id and old.status == "Active" \
                    and old.effective_date < effective_date:
                old.status = "Superseded"
                old.superseded_by = do_id
        self.config.division_orders[do_id] = do
        return do.model_dump()

    @tool
    def compute_royalty_settlement(self, lease_id: str, owner_id: str, production_month: str,
                                   oil_market_price_per_bbl: float, gas_market_price_per_mcf: float,
                                   allowed_deductions_usd: float = 0.0, withholding_pct: float = None) -> dict:
        """Price one owner/lease month to the cent from reported production.

        Args:
            lease_id: Lease being settled.
            owner_id: Owner being paid.
            production_month: Production month YYYY-MM.
            oil_market_price_per_bbl: Market price per barrel.
            gas_market_price_per_mcf: Market price per mcf.
            allowed_deductions_usd: Allowed deductions.
            withholding_pct: Severance tax withholding as decimal.

        Returns:
            The RoyaltySettlement with statement lines.
        """
        owner = self.config.royalty_owners.get(owner_id)
        if owner is None or owner.lease_id != lease_id:
            return {"error": {"code": "OWNER_NOT_ON_LEASE", "message": f"Owner {owner_id} is not on lease {lease_id}.",
                              "subject_id": owner_id, "details": {}}}
        report = self._report_for_month(production_month)
        if report is None or report.submission_status != "Submitted":
            return {"error": {"code": "MONTH_NOT_REPORTED",
                              "message": f"Production month {production_month} has not been P-2 reported.",
                              "subject_id": None, "details": {}}}
        if not self._month_tax_reported_or_paid(production_month):
            return {"error": {"code": "MONTH_NOT_TAXED",
                              "message": f"Production month {production_month} has not been severance-taxed.",
                              "subject_id": None, "details": {}}}
        if oil_market_price_per_bbl < 0 or gas_market_price_per_mcf < 0:
            return {"error": {"code": "INVALID_PRICE",
                              "message": "oil_market_price_per_bbl and gas_market_price_per_mcf must be non-negative.",
                              "subject_id": None, "details": {}}}
        if allowed_deductions_usd < 0:
            return {"error": {"code": "INVALID_DEDUCTIONS", "message": "allowed_deductions_usd must be non-negative.",
                              "subject_id": None, "details": {}}}
        if withholding_pct is not None and withholding_pct < 0:
            return {"error": {"code": "INVALID_WITHHOLDING", "message": "withholding_pct must be non-negative.",
                              "subject_id": None, "details": {}}}
        # Active division order effective <= month.
        active = [d for d in self.config.division_orders.values()
                  if d.owner_id == owner_id and d.lease_id == lease_id and d.status == "Active"]
        month_end = production_month + "-28"
        eligible = [d for d in active if d.effective_date <= month_end]
        if not eligible:
            return {"error": {"code": "NO_EFFECTIVE_DIVISION_ORDER",
                              "message": f"Owner {owner_id} has no effective division order for {production_month}.",
                              "subject_id": owner_id, "details": {}}}
        do = max(eligible, key=lambda d: d.effective_date)
        # G1: lease NRI balance check.
        lease_nri = sum(d.net_revenue_interest for d in self.config.division_orders.values()
                        if d.lease_id == lease_id and d.status == "Active")
        lease = self.config.leases.get(lease_id)
        if abs(round(lease_nri + lease.operating_interest_pct, 6) - 1.0) > 1e-6:
            return {"error": {"code": "NRI_UNBALANCED",
                              "message": f"Lease {lease_id} division-of-interest is unbalanced (NRI sum {lease_nri}).",
                              "subject_id": lease_id, "details": {}}}
        oil_total, gas_total, _ = self._lease_month_totals(lease_id, production_month)
        oil_share = round(oil_total * do.net_revenue_interest, 2)
        gas_share = round(gas_total * do.net_revenue_interest, 2)
        gross = round(oil_share * (oil_market_price_per_bbl or 0.0) + gas_share * (gas_market_price_per_mcf or 0.0), 2)
        royalty = round(do.net_revenue_interest * (gross - allowed_deductions_usd), 2)
        if royalty < 0:
            royalty = 0.0
        withhold_rate = withholding_pct if withholding_pct is not None else 0.0
        tax_withheld = round(withhold_rate * royalty, 2)
        net = round(royalty - tax_withheld, 2)
        sid = self._next_id("rs_", "settlement_seq", self.config.royalty_settlements)
        statement = [
            StatementLine(line=f"Oil {oil_share:.2f} bbl @ ${oil_market_price_per_bbl:.2f}", amount=gross),
            StatementLine(line="Less allowed deductions", amount=-round(allowed_deductions_usd, 2)),
            StatementLine(line=f"Royalty @ {do.net_revenue_interest} NRI", amount=royalty),
            StatementLine(line="Less severance tax withhold", amount=-tax_withheld),
            StatementLine(line="Net payable", amount=net),
        ]
        settlement = RoyaltySettlement(
            settlement_id=sid, lease_id=lease_id, owner_id=owner_id, production_month=production_month,
            oil_share_bbl=oil_share, gas_share_mcf=gas_share, gross_market_value_usd=gross,
            allowed_deductions_usd=round(allowed_deductions_usd, 2), royalty_amount_usd=royalty,
            tax_withheld_usd=tax_withheld, net_payable_usd=net, status="Computed", statement=statement,
        )
        self.config.royalty_settlements[sid] = settlement
        return settlement.model_dump()

    @tool
    def get_royalty_settlement(self, settlement_id: str, include_statement: bool = True) -> dict:
        """Verify a computed settlement.

        Args:
            settlement_id: Settlement identifier.
            include_statement: Include itemized statement lines.

        Returns:
            The settlement.
        """
        settlement = self.config.royalty_settlements.get(settlement_id)
        if settlement is None:
            return {"error": {"code": "SETTLEMENT_NOT_FOUND", "message": f"Settlement {settlement_id} not found.",
                              "subject_id": settlement_id, "details": {}}}
        d = settlement.model_dump()
        if not include_statement:
            d["statement"] = []
        return d

    @tool
    def record_royalty_payment(self, settlement_id: str, amount_usd: float, paid_date: str,
                               method: str = "Check", confirmation_reference: str = None) -> dict:
        """Remit the net royalty to the owner and mark a settlement Paid.

        Args:
            settlement_id: Settlement identifier.
            amount_usd: Payment amount (must equal net_payable_usd).
            paid_date: Payment date YYYY-MM-DD.
            method: EFT, Wire, or Check.
            confirmation_reference: Payment confirmation reference.

        Returns:
            The RoyaltyPayment and updated settlement.
        """
        settlement = self.config.royalty_settlements.get(settlement_id)
        if settlement is None:
            return {"error": {"code": "SETTLEMENT_NOT_FOUND", "message": f"Settlement {settlement_id} not found.",
                              "subject_id": settlement_id, "details": {}}}
        if not self._month_tax_paid(settlement.production_month):
            return {"error": {"code": "TAX_NOT_PAID",
                              "message": "Royalty cannot be paid until the month's severance tax is Paid.",
                              "subject_id": settlement.production_month, "details": {}}}
        if not self._valid_date(paid_date):
            return {"error": {"code": "INVALID_DATE",
                              "message": f"paid_date '{paid_date}' is not a valid date.",
                              "subject_id": None, "details": {}}}
        if settlement.status != "Computed":
            return {"error": {"code": "SETTLEMENT_NOT_COMPUTED",
                              "message": f"Settlement {settlement_id} is not in Computed state.",
                              "subject_id": settlement_id, "details": {}}}
        if round(amount_usd, 2) != settlement.net_payable_usd:
            return {"error": {"code": "PAYMENT_AMOUNT_MISMATCH",
                              "message": f"Payment ${amount_usd:.2f} does not match net_payable_usd "
                                         f"${settlement.net_payable_usd:.2f}.",
                              "subject_id": settlement_id, "details": {"net_payable_usd": settlement.net_payable_usd}}}
        due_date = self._day_in_next_month(settlement.production_month, self.config.operator.policy_windows.get("royalty_days", 25))
        late = paid_date > due_date
        interest = 0.0
        if late:
            months = self._months_between(due_date, paid_date)
            rate = self._ref("tax_rates", "interest_pct_per_month").attributes.get("rate_pct", 1.0) / 100.0
            cap = self._ref("tax_rates", "interest_cap_pct").attributes.get("rate_pct", 10.0) / 100.0
            interest = min(round(settlement.net_payable_usd * rate * months, 2),
                           round(settlement.net_payable_usd * cap, 2))
        self.config.rpay_seq += 1
        pid = f"rpay_{self.config.rpay_seq:04d}"
        payment = RoyaltyPayment(
            payment_id=pid, settlement_id=settlement_id, owner_id=settlement.owner_id,
            amount_usd=round(amount_usd, 2), basis_month=settlement.production_month, due_date=due_date,
            paid_date=paid_date, method=method,
            confirmation_reference=confirmation_reference or f"RPY-{10000 + self.config.rpay_seq}",
            interest_usd=interest, status="Late" if late else "Paid",
        )
        self.config.royalty_payments[pid] = payment
        settlement.status = "Late" if late else "Paid"
        settlement.check_number = f"CHK-{50000 + self.config.rpay_seq}"
        settlement.paid_date = paid_date
        return {"payment": payment.model_dump(), "settlement": settlement.model_dump()}

    @tool
    def list_royalty_payments(self, settlement_id: Optional[str] = None, owner_id: Optional[str] = None,
                              month: Optional[str] = None, status: Optional[str] = None,
                              overdue_only: bool = False, limit: int = 50) -> dict:
        """Audit royalty payments by owner, month, or status.

        Args:
            settlement_id: Filter by settlement.
            owner_id: Filter by owner.
            month: Filter by basis_month.
            status: Filter by payment status.
            overdue_only: Only overdue payments.
            limit: Page size.

        Returns:
            Pages of payment rows.
        """
        pays = list(self.config.royalty_payments.values())
        if settlement_id:
            pays = [p for p in pays if p.settlement_id == settlement_id]
        if owner_id:
            pays = [p for p in pays if p.owner_id == owner_id]
        if month:
            pays = [p for p in pays if p.basis_month == month]
        if status:
            pays = [p for p in pays if p.status == status]
        if overdue_only:
            pays = [p for p in pays if p.due_date < self._today() and p.status != "Paid"]
        pays = sorted(pays, key=lambda p: (p.basis_month, p.payment_id))
        return self._page([p.model_dump() for p in pays], limit, None)

    def _derive_deadlines(self):
        rows = []
        today = self._today()
        windows = self.config.operator.policy_windows
        # RRC completion deadlines
        for w in self.config.wells.values():
            if w.well_status == "Plugged":
                continue
            due = self._add_days(w.completion_date, windows.get("completion_days", 30))
            dim = self._days_between(today, due)
            status = "Overdue" if dim < 0 else ("Due" if dim <= 7 else "Open")
            rows.append({
                "deadline_id": f"completion_{w.well_id}", "category": "RRC_Completion",
                "subject_type": "Well", "subject_id": w.well_id,
                "obligation": f"File W-3 completion for well {w.well_id}",
                "statute": "16 TAC §3.10", "basis_date": w.completion_date, "due_date": due,
                "days_remaining": dim, "status": status,
            })
        # RRC P-2 reports
        for r in self.config.production_reports.values():
            dim = self._days_between(today, r.due_date)
            status = "Overdue" if dim < 0 else ("Due" if dim <= 7 else "Open")
            rows.append({
                "deadline_id": f"rrc_{r.report_id}", "category": "RRC_Report",
                "subject_type": "MonthlyProductionReport", "subject_id": r.report_id,
                "obligation": f"File P-2 for {r.production_month}", "statute": "16 TAC §3.10",
                "basis_date": self._next_month(r.production_month) + "-01", "due_date": r.due_date,
                "days_remaining": dim, "status": status,
            })
        # Tax reports and payments
        for l in self.config.tax_liabilities.values():
            dim = self._days_between(today, l.report_due_date)
            status = "Overdue" if dim < 0 else ("Due" if dim <= 7 else "Open")
            rows.append({
                "deadline_id": f"taxr_{l.liability_id}", "category": "TaxReport",
                "subject_type": "SeveranceTaxLiability", "subject_id": l.liability_id,
                "obligation": f"File 01-117 for {l.production_month} {l.commodity}",
                "statute": "Tax Code §201.052/§202.052", "basis_date": self._next_month(l.production_month) + "-01",
                "due_date": l.report_due_date, "days_remaining": dim, "status": status,
            })
            dim = self._days_between(today, l.report_due_date)
            status = "Overdue" if dim < 0 else ("Due" if dim <= 7 else "Open")
            rows.append({
                "deadline_id": f"taxp_{l.liability_id}", "category": "TaxPayment",
                "subject_type": "SeveranceTaxLiability", "subject_id": l.liability_id,
                "obligation": f"Remit {l.production_month} {l.commodity} production tax",
                "statute": "Tax Code §111.060/§111.061", "basis_date": self._next_month(l.production_month) + "-01",
                "due_date": l.report_due_date, "days_remaining": dim, "status": status,
            })
        # Royalty deadlines
        for s in self.config.royalty_settlements.values():
            if s.status == "Paid":
                continue
            due = self._day_in_next_month(s.production_month, windows.get("royalty_days", 25))
            dim = self._days_between(today, due)
            status = "Overdue" if dim < 0 else ("Due" if dim <= 7 else "Open")
            rows.append({
                "deadline_id": f"roy_{s.settlement_id}", "category": "Royalty",
                "subject_type": "RoyaltySettlement", "subject_id": s.settlement_id,
                "obligation": f"Remit royalty for {s.production_month} to {s.owner_id}",
                "statute": "Texas Property Code §91.402", "basis_date": self._next_month(s.production_month) + "-01",
                "due_date": due, "days_remaining": dim, "status": status,
            })
        return rows

    @tool
    def list_deadlines(self, month: Optional[str] = None, category: Optional[str] = None,
                       subject_type: Optional[str] = None, horizon_days: Optional[int] = None,
                       include_overdue: bool = True) -> dict:
        """Present the derived dated inventory of every obligation clock.

        Args:
            month: Filter by obligation month.
            category: Filter by category.
            subject_type: Filter by subject entity type.
            horizon_days: Only show deadlines within this many days.
            include_overdue: Include overdue deadlines.

        Returns:
            Deadline rows.
        """
        rows = self._derive_deadlines()
        if month:
            rows = [r for r in rows if month in r["obligation"]]
        if category:
            rows = [r for r in rows if r["category"] == category]
        if subject_type:
            rows = [r for r in rows if r["subject_type"] == subject_type]
        if not include_overdue:
            rows = [r for r in rows if r["days_remaining"] >= 0]
        if horizon_days is not None:
            rows = [r for r in rows if 0 <= r["days_remaining"] <= horizon_days]
        rows = sorted(rows, key=lambda r: (r["due_date"], r["deadline_id"]))
        return self._page(rows, 100, None)

    @tool
    def check_compliance(self, month: Optional[str] = None, lease_id: Optional[str] = None,
                         owner_id: Optional[str] = None) -> dict:
        """Audit sweep recomputing every clock and returning violations/warnings.

        Args:
            month: Filter by production month.
            lease_id: Filter by lease.
            owner_id: Filter by owner.

        Returns:
            Compliance rows with severity ratings.
        """
        rows = []
        for dl in self._derive_deadlines():
            if dl["category"] in ("RRC_Completion", "TaxReport", "TaxPayment", "Royalty"):
                subject_id = dl["subject_id"]
                if month and month not in dl["obligation"]:
                    continue
                severity = "violation" if dl["days_remaining"] < 0 else \
                    ("warning" if dl["days_remaining"] <= 7 else "none")
                row = {
                    "category": dl["category"], "severity": severity, "subject_type": dl["subject_type"],
                    "subject_id": subject_id, "obligation": dl["obligation"], "statute": dl["statute"],
                    "due_date": dl["due_date"], "status": dl["status"], "days_remaining": dl["days_remaining"],
                }
                if owner_id and owner_id not in subject_id:
                    continue
                if severity != "none":
                    rows.append(row)
        # Royalty settlements unpaid and taxes overdue.
        for l in self.config.tax_liabilities.values():
            if l.payment_status != "Paid" and l.report_due_date < self._today():
                if month and l.production_month != month:
                    continue
                rows.append({
                    "category": "TaxPayment", "severity": "violation", "subject_type": "SeveranceTaxLiability",
                    "subject_id": l.liability_id,
                    "obligation": f"Remit {l.production_month} {l.commodity} production tax by {l.report_due_date}",
                    "statute": "Tax Code §202.052", "due_date": l.report_due_date, "status": "Overdue",
                })
        rows = sorted(rows, key=lambda r: (r["due_date"], r["subject_id"]))
        return self._page(rows, 200, None)


TOOL_CLASS = OilWellProductionRoyaltyDesk
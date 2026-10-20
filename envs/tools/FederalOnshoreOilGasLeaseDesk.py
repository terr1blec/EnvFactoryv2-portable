from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, List, Optional, Literal, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------


class ReferenceEntry(BaseModel):
    """One controlled-vocabulary entry in a reference table."""
    code: str = Field(..., description="Entry code, e.g. WY or 0.125")
    description: str = Field(..., description="Human-readable description")
    value: float = Field(default=0.0, description="Numeric value if applicable")
    text: str = Field(default="", description="String value for prefix-like entries")


class ReferenceTable(BaseModel):
    """A controlled vocabulary / statutory constants table."""
    table: str = Field(..., description="Reference table name")
    entries: List[ReferenceEntry] = Field(default=[], description="Valid entries")


class DeskProfile(BaseModel):
    """The operator's identity; ground truth for authoring."""
    operator_id: str = Field(..., description="Unique operator id, e.g. OP-0001")
    operator_name: str = Field(..., description="Legal name of the operator")
    address: str = Field(..., description="Operator street address")
    state: str = Field(..., description="Operator's state code, e.g. WY")
    contact_email: str = Field(..., description="Operator contact email")


class LeaseParcel(BaseModel):
    """One offering at a competitive sale."""
    parcel_id: str = Field(..., description="Unique parcel identifier")
    lease_sale_id: str = Field(..., description="Parent sale identifier")
    state: str = Field(..., description="State code")
    county: str = Field(..., description="County name")
    acres: float = Field(..., ge=0, description="Surface acres")
    minimum_bonus_usd: float = Field(..., ge=0, description="Minimum acceptable bonus bid")
    royalty_rate: float = Field(default=0.125, ge=0, le=1, description="Fractional royalty rate")
    lease_term_months: int = Field(default=120, ge=1, description="Primary term in months")
    stipulations: List[str] = Field(default=[], description="Stipulation codes")
    federal_surface_fee: float = Field(default=0.0, ge=0, description="Surface fee in USD")
    bidder: Optional[str] = Field(default=None, description="operator_id of winning bidder")
    bonus_bid_usd: Optional[float] = Field(default=None, description="Winning bonus bid")
    status: Literal["available", "sold", "unsold", "withdrawn"] = Field(default="available", description="Parcel status")
    noncompetitive_offer_deadline: Optional[str] = Field(default=None, description="2-year non-competitive offer deadline")


class LeaseSale(BaseModel):
    """A BLM competitive oil & gas lease sale."""
    sale_id: str = Field(..., description="Unique sale identifier")
    sale_date: str = Field(..., description="Date sale is held (ISO-8601)")
    notice_date: str = Field(..., description="sale_date minus 45 days")
    state: str = Field(..., description="State code")
    sale_type: Literal["competitive", "non-competitive"] = Field(default="competitive", description="Sale type")
    status: Literal["scheduled", "held", "closed"] = Field(default="scheduled", description="Sale status")
    parcel_ids: List[str] = Field(default=[], description="Parcel identifiers in this sale")


class Lease(BaseModel):
    """The root aggregate: the operator's federal onshore oil & gas lease."""
    lease_serial_number: str = Field(..., description="BLM serial: state-prefix + 5 digits")
    parcel_id: str = Field(..., description="Originating parcel identifier")
    state: str = Field(..., description="State code")
    county: str = Field(..., description="County name")
    acres: float = Field(..., ge=0, description="Surface acres")
    effective_date: str = Field(..., description="1st of month following issuance")
    primary_term_years: int = Field(default=10, ge=1, description="Primary term")
    primary_term_expiration_date: str = Field(..., description="effective + primary term - 1 day")
    term_extension: Literal["none", "production_in_paying_quantities", "drilling_operations"] = Field(default="none", description="Term extension")
    rental_per_acre: float = Field(..., ge=0, description="USD/acre/year")
    current_annual_rental_usd: float = Field(..., ge=0, description="rental_per_acre x acres")
    royalty_rate: float = Field(..., ge=0, le=1, description="Fractional royalty rate")
    stipulations: List[str] = Field(default=[], description="Stipulation codes")
    operator_id: str = Field(..., description="Current operator")
    bond_ids: List[str] = Field(default=[], description="Bonds covering this lease")
    status: Literal["issued", "producing", "expired", "terminated", "relinquished", "reinstated"] = Field(default="issued", description="Lease status")
    term_year_current: int = Field(default=1, ge=1, description="Current lease year")
    active: bool = Field(default=True, description="Held and not ended")


class RentalObligation(BaseModel):
    """Per-lease, per-lease-year rent duty."""
    rental_id: str = Field(..., description="Unique rental obligation id")
    lease_id: str = Field(..., description="Parent lease serial number")
    lease_year: int = Field(..., ge=1, description="1-indexed lease year")
    due_date: str = Field(..., description="Lease anniversary (ISO-8601)")
    rental_amount_usd: float = Field(..., ge=0, description="rental_per_acre x acres")
    late_penalty_usd: float = Field(default=0.0, ge=0, description="10% penalty if paid late")
    paid_date: Optional[str] = Field(default=None, description="ISO-8601 payment date")
    receipt_number: Optional[str] = Field(default=None, description="Receipt on payment")
    status: Literal["due", "paid", "late", "termination_risk"] = Field(default="due", description="Rental status")


class Bond(BaseModel):
    """Surety coverage required before lease issuance and drilling."""
    bond_id: str = Field(..., description="Unique bond id")
    bond_type: Literal["lease", "statewide", "nationwide"] = Field(..., description="Bond type")
    amount_usd: float = Field(..., ge=0, description="Bond amount")
    surety: str = Field(..., description="Surety company")
    coverage_basis: Literal["operator", "lease"] = Field(..., description="Coverage basis")
    effective_date: str = Field(..., description="Coverage start")
    expiration_date: str = Field(..., description="Coverage end")
    status: Literal["active", "expired"] = Field(default="active", description="Bond status")
    covered_leases: List[str] = Field(default=[], description="Covered lease serials")


class Apd(BaseModel):
    """Application for Permit to Drill (BLM Form 3160-3)."""
    apd_id: str = Field(..., description="Unique APD id")
    lease_id: str = Field(..., description="Parent lease serial number")
    well_name: str = Field(..., description="Proposed well name")
    surface_owner: str = Field(..., description="Surface owner name")
    proposed_total_depth_ft: float = Field(..., ge=0, description="Proposed total depth in feet")
    proposed_formation: str = Field(..., description="Target formation")
    bond_required_usd: float = Field(..., ge=0, description="Required bond coverage")
    submission_date: str = Field(..., description="Filed date (ISO-8601)")
    status: Literal["draft", "submitted", "under_review", "approved", "rejected_denied"] = Field(default="submitted", description="APD status")
    decision_date: Optional[str] = Field(default=None, description="BLM decision date")
    decision_type: Optional[Literal["approved", "approved_with_conditions", "rejected"]] = Field(default=None, description="Decision type")
    conditions: List[str] = Field(default=[], description="Decision conditions")
    drill_commence_deadline: Optional[str] = Field(default=None, description="Spud deadline after approval")


class Well(BaseModel):
    """A drilled well under a lease."""
    well_id: str = Field(..., description="Unique well id")
    lease_id: str = Field(..., description="Parent lease serial number")
    apd_id: str = Field(..., description="Originating APD id")
    api_number: Optional[str] = Field(default=None, description="API well number")
    well_name: str = Field(..., description="Well name")
    spud_date: Optional[str] = Field(default=None, description="Spud date")
    completion_date: Optional[str] = Field(default=None, description="Completion date")
    status: Literal["permitted", "spudded", "completed", "producing", "plugged_abandoned"] = Field(default="permitted", description="Well status")
    producing: bool = Field(default=False, description="True when producing")


class ProductionReport(BaseModel):
    """Monthly production & disposition report filed to BLM."""
    report_id: str = Field(..., description="Unique report id")
    lease_id: str = Field(..., description="Parent lease serial number")
    report_month: str = Field(..., pattern=r"^\d{4}-\d{2}$", description="YYYY-MM production month")
    oil_bbl: float = Field(default=0.0, ge=0, description="Barrels of oil")
    gas_mcf: float = Field(default=0.0, ge=0, description="Mcf of gas")
    condensate_bbl: float = Field(default=0.0, ge=0, description="Barrels of condensate")
    water_bbl: float = Field(default=0.0, ge=0, description="Barrels of water")
    disposition: Literal["sold_royalty_per_mcf_bbl", "transported/processing_treated", "used_on_lease", "flared/vented", "reinjected"] = Field(default="sold_royalty_per_mcf_bbl", description="Disposition code")
    due_date: str = Field(..., description="Monthly filing due date")
    filed_date: str = Field(..., description="ISO-8601 filed date")
    status: Literal["pending", "filed", "overdue"] = Field(default="filed", description="Report status")


class RoyaltyObligation(BaseModel):
    """Computed royalty on production payable to ONRR."""
    royalty_id: str = Field(..., description="Unique royalty id")
    lease_id: str = Field(..., description="Parent lease serial number")
    report_month: str = Field(..., pattern=r"^\d{4}-\d{2}$", description="YYYY-MM production month")
    product: Literal["oil", "gas", "condensate"] = Field(..., description="Product")
    volume: float = Field(..., ge=0, description="Volume (bbl or mcf)")
    valuation_price_usd: float = Field(..., ge=0, description="Price per unit")
    royalty_rate: float = Field(..., ge=0, le=1, description="Lease royalty rate")
    royalty_gross_usd: float = Field(..., ge=0, description="volume x price x rate")
    allowances_usd: float = Field(default=0.0, ge=0, description="Allowances subtracted")
    royalty_net_due_usd: float = Field(..., description="gross - allowances")
    due_date: str = Field(..., description="Monthly royalty due date")
    paid_date: Optional[str] = Field(default=None, description="Payment date")
    receipt_number: Optional[str] = Field(default=None, description="Receipt on payment")
    status: Literal["due", "paid", "late"] = Field(default="due", description="Royalty status")


class Assignment(BaseModel):
    """Lease interest transfer (BLM Form 3160-6)."""
    assignment_id: str = Field(..., description="Unique assignment id")
    lease_id: str = Field(..., description="Lease serial number")
    grantor_id: str = Field(..., description="Transferring operator")
    grantee_id: str = Field(..., description="Counterparty receiving interest")
    transferring_fraction: float = Field(..., gt=0, le=1, description="Fraction transferred")
    consideration_usd: float = Field(default=0.0, ge=0, description="Consideration paid")
    filed_date: str = Field(..., description="Filing date")
    decision_date: Optional[str] = Field(default=None, description="BLM decision date")
    status: Literal["draft", "filed", "approved", "rejected"] = Field(default="filed", description="Assignment status")
    effective_date: Optional[str] = Field(default=None, description="Effective date on approval")


class Relinquishment(BaseModel):
    """Voluntary surrender of a lease (43 CFR 3107)."""
    relinquishment_id: str = Field(..., description="Unique relinquishment id")
    lease_id: str = Field(..., description="Lease serial number")
    filed_date: str = Field(..., description="Filing date")
    effective_date: str = Field(..., description="Effective date (typically +90 days)")
    outstanding_obligations: List[dict] = Field(default=[], description="Obligations still due at filing")
    status: Literal["filed", "effective"] = Field(default="filed", description="Relinquishment status")


class TerminationRecord(BaseModel):
    """Loss of lease by expiry or default, and reinstatement."""
    termination_id: str = Field(..., description="Unique termination id")
    lease_id: str = Field(..., description="Lease serial number")
    reason: Literal["expiration_no_production", "nonpayment_of_rent", "relinquished_by_holder"] = Field(..., description="Termination reason")
    termination_date: str = Field(..., description="Termination date")
    reinstatement_eligible: bool = Field(default=False, description="Eligible for reinstatement")
    reinstatement_id: Optional[str] = Field(default=None, description="Set when reinstated")
    status: Literal["terminated", "under_reinstatement", "reinstated"] = Field(default="terminated", description="Termination status")


class FederalOnshoreOilGasLeaseDeskConfig(BaseModel):
    """Top-level scenario model holding the full desk state."""
    current_time: str = Field(default="2026-02-16", description="Current simulated date (ISO-8601)")
    operator: DeskProfile = Field(
        default=DeskProfile(
            operator_id="OP-0001",
            operator_name="Prairie Ridge Energy LLC",
            address="1000 Energy Lane, Casper, WY 82601",
            state="WY",
            contact_email="ops@prairieridge.example",
        ),
        description="Operator identity",
    )
    reference: Dict[str, ReferenceTable] = Field(default={}, description="Reference tables keyed by name")
    sales: Dict[str, LeaseSale] = Field(default={}, description="Lease sales keyed by sale_id")
    parcels: Dict[str, LeaseParcel] = Field(default={}, description="Parcels keyed by parcel_id")
    leases: Dict[str, Lease] = Field(default={}, description="Leases keyed by serial number")
    rentals: Dict[str, RentalObligation] = Field(default={}, description="Rental obligations keyed by rental_id")
    bonds: Dict[str, Bond] = Field(default={}, description="Bonds keyed by bond_id")
    apds: Dict[str, Apd] = Field(default={}, description="APDs keyed by apd_id")
    wells: Dict[str, Well] = Field(default={}, description="Wells keyed by well_id")
    production_reports: Dict[str, ProductionReport] = Field(default={}, description="Production reports keyed by report_id")
    royalties: Dict[str, RoyaltyObligation] = Field(default={}, description="Royalty obligations keyed by royalty_id")
    assignments: Dict[str, Assignment] = Field(default={}, description="Assignments keyed by assignment_id")
    relinquishments: Dict[str, Relinquishment] = Field(default={}, description="Relinquishments keyed by relinquishment_id")
    terminations: Dict[str, TerminationRecord] = Field(default={}, description="Termination records keyed by termination_id")

    # ID counters
    sale_seq: int = Field(default=0, description="Sale id counter")
    parcel_seq: int = Field(default=0, description="Parcel id counter")
    lease_seq: int = Field(default=0, description="Lease serial counter")
    rental_seq: int = Field(default=0, description="Rental id counter")
    bond_seq: int = Field(default=0, description="Bond id counter")
    apd_seq: int = Field(default=0, description="APD id counter")
    well_seq: int = Field(default=0, description="Well id counter")
    production_seq: int = Field(default=0, description="Production report id counter")
    royalty_seq: int = Field(default=0, description="Royalty id counter")
    assignment_seq: int = Field(default=0, description="Assignment id counter")
    relinquishment_seq: int = Field(default=0, description="Relinquishment id counter")
    termination_seq: int = Field(default=0, description="Termination id counter")
    receipt_seq: int = Field(default=0, description="Receipt id counter")
    reinstatement_seq: int = Field(default=0, description="Reinstatement id counter")


AUTHORING_POLICY = {
    "seed": [
        "/operator",
        "/reference",
        "/sales",
        "/parcels",
        "/leases",
        "/wells",
        "/bonds",
        "/rentals",
        "/production_reports",
    ],
    "advance": [
        "/apds",
        "/assignments",
        "/relinquishments",
        "/terminations",
        "/royalties",
        "/production_reports",
    ],
    "protected": [
        "/operator/operator_id",
        "/leases/*/lease_serial_number",
    ],
    "collections": {
        "/sales": {"key": "sale_id", "counter": "/sale_seq"},
        "/parcels": {"key": "parcel_id", "counter": "/parcel_seq"},
        "/leases": {"key": "lease_serial_number", "counter": "/lease_seq"},
        "/rentals": {"key": "rental_id", "counter": "/rental_seq"},
        "/bonds": {"key": "bond_id", "counter": "/bond_seq"},
        "/apds": {"key": "apd_id", "counter": "/apd_seq"},
        "/wells": {"key": "well_id", "counter": "/well_seq"},
        "/production_reports": {"key": "report_id", "counter": "/production_seq"},
        "/royalties": {"key": "royalty_id", "counter": "/royalty_seq"},
        "/assignments": {"key": "assignment_id", "counter": "/assignment_seq"},
        "/relinquishments": {"key": "relinquishment_id", "counter": "/relinquishment_seq"},
        "/terminations": {"key": "termination_id", "counter": "/termination_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for host authoring. Raises ValueError on violation."""
    leases_b = before.get("leases", {})
    leases_a = after.get("leases", {})
    for key, rec in leases_a.items():
        if rec.get("status") not in ("issued", "producing", "expired", "terminated", "relinquished", "reinstated"):
            raise ValueError(f"lease {key}: invalid status {rec.get('status')}")
    # rental obligations must match lease rental_per_acre schedule where possible
    rentals_a = after.get("rentals", {})
    for key, rec in rentals_a.items():
        lease = leases_a.get(rec.get("lease_id", ""))
        if lease:
            year = rec.get("lease_year", 1)
            expected_amount = round((_rental_per_acre(year)) * lease.get("acres", 0.0), 2)
            if abs(rec.get("rental_amount_usd", 0.0) - expected_amount) > 0.01:
                raise ValueError(
                    f"rental {key}: rental_amount_usd {rec.get('rental_amount_usd')} does not match "
                    f"schedule for year {year} on lease acres {lease.get('acres')} (expected {expected_amount})"
                )


def _rental_per_acre(year: int) -> float:
    """US$/acre/year: 1.50 for lease years 1-5, 2.00 thereafter."""
    return 1.50 if year <= 5 else 2.00


def _d(s: str) -> date:
    return date.fromisoformat(s)


def _iso(d: date) -> str:
    return d.isoformat()


def _safe_date(s: str, what="date") -> Optional[date]:
    """Parse an ISO date, returning None instead of raising on invalid input."""
    try:
        return _d(s)
    except ValueError:
        return None


def _add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    y = d.year + m // 12
    m = m % 12 + 1
    day = d.day
    while True:
        try:
            return d.replace(year=y, month=m, day=day)
        except ValueError:
            day -= 1


def _addyears(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # leap day
        return d.replace(year=d.year + years, day=28)


def _first_of_next(d: date) -> date:
    return _add_months(d.replace(day=1), 1)


def _add_days(d: date, days: int) -> date:
    return d + timedelta(days=days)


def _report_due(report_month: str) -> date:
    y = int(report_month[:4])
    m = int(report_month[5:7])
    return _add_days(_first_of_next(date(y, m, 1)), 9)


def _royalty_due(report_month: str) -> date:
    y = int(report_month[:4])
    m = int(report_month[5:7])
    return _add_days(_first_of_next(date(y, m, 1)), 10)


def _add_month_str(ym: str) -> str:
    d = _d(ym + "-01")
    n = _add_months(d, 1)
    return n.strftime("%Y-%m")


def _page(items: List[dict], limit: int) -> dict:
    limit = max(1, int(limit))
    total = len(items)
    return {"items": items[:limit], "page_info": {"total": total, "limit": limit, "offset": 0}}


DATABASE_SCHEMA = [
    ReferenceEntry, ReferenceTable, DeskProfile, LeaseParcel, LeaseSale, Lease,
    RentalObligation, Bond, Apd, Well, ProductionReport, RoyaltyObligation,
    Assignment, Relinquishment, TerminationRecord, FederalOnshoreOilGasLeaseDeskConfig,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class FederalOnshoreOilGasLeaseDesk:
    """Single federal onshore oil & gas lessee (operator) workspace."""

    def __init__(self, config: dict):
        self.config = FederalOnshoreOilGasLeaseDeskConfig(**config)
        if not self.config.reference:
            self.config.reference = self._seed_reference()
        if not self.config.sales:
            self._seed_portfolio()

    # ---------------------- helpers ----------------------

    def _seed_reference(self) -> Dict[str, ReferenceTable]:
        tables = {}
        tables["serial_prefixes"] = ReferenceTable(table="serial_prefixes", entries=[
            ReferenceEntry(code="AK", description="Alaska", text="AAK"),
            ReferenceEntry(code="AZ", description="Arizona", text="AZA"),
            ReferenceEntry(code="CA", description="California", text="CAC"),
            ReferenceEntry(code="CO", description="Colorado", text="COC"),
            ReferenceEntry(code="ID", description="Idaho", text="IDI"),
            ReferenceEntry(code="MT", description="Montana", text="MTM"),
            ReferenceEntry(code="NV", description="Nevada", text="NVN"),
            ReferenceEntry(code="NM", description="New Mexico", text="NMC"),
            ReferenceEntry(code="ND", description="North Dakota", text="NDM"),
            ReferenceEntry(code="OK", description="Oklahoma", text="OKO"),
            ReferenceEntry(code="OR", description="Oregon", text="ORW"),
            ReferenceEntry(code="SD", description="South Dakota", text="SDM"),
            ReferenceEntry(code="UT", description="Utah", text="UTU"),
            ReferenceEntry(code="WA", description="Washington", text="WAW"),
            ReferenceEntry(code="WY", description="Wyoming", text="WYW"),
        ])
        tables["royalty_rates"] = ReferenceTable(table="royalty_rates", entries=[
            ReferenceEntry(code="0.125", description="Standard onshore federal royalty rate", value=0.125),
            ReferenceEntry(code="0.16667", description="Higher-rate lease royalty in effect", value=0.16667),
        ])
        tables["rental_schedule"] = ReferenceTable(table="rental_schedule", entries=[
            ReferenceEntry(code="1-5", description="US$/acre/year lease years 1-5", value=1.50),
            ReferenceEntry(code="6+", description="US$/acre/year lease years 6+", value=2.00),
            ReferenceEntry(code="late_penalty", description="Late rental penalty percent", value=0.10),
        ])
        tables["bond_types"] = ReferenceTable(table="bond_types", entries=[
            ReferenceEntry(code="lease", description="Lease bond minimum", value=10000.0),
            ReferenceEntry(code="statewide", description="Statewide bond minimum", value=25000.0),
            ReferenceEntry(code="nationwide", description="Nationwide bond minimum", value=150000.0),
        ])
        tables["stipulations"] = ReferenceTable(table="stipulations", entries=[
            ReferenceEntry(code=c, description=c) for c in [
                "no_surface_occupancy", "lease_terms", "sensitive_resource", "cultural_resource",
                "communization_required", "surface_owner_consent", "seasonal_restriction", "reduced_royalty",
            ]
        ])
        tables["apd_decision_types"] = ReferenceTable(table="apd_decision_types", entries=[
            ReferenceEntry(code="approved", description="APD approved"),
            ReferenceEntry(code="approved_with_conditions", description="APD approved with conditions"),
            ReferenceEntry(code="rejected", description="APD rejected/denied"),
            ReferenceEntry(code="pending", description="APD pending"),
        ])
        tables["well_statuses"] = ReferenceTable(table="well_statuses", entries=[
            ReferenceEntry(code=c, description=c) for c in
            ["permitted", "spudded", "completed", "producing", "plugged_abandoned"]
        ])
        tables["lease_statuses"] = ReferenceTable(table="lease_statuses", entries=[
            ReferenceEntry(code=c, description=c) for c in
            ["issued", "producing", "expired", "terminated", "relinquished", "reinstated"]
        ])
        tables["termination_reasons"] = ReferenceTable(table="termination_reasons", entries=[
            ReferenceEntry(code="expiration_no_production", description="Term expired without production"),
            ReferenceEntry(code="nonpayment_of_rent", description="Rent non-payment default"),
            ReferenceEntry(code="relinquished_by_holder", description="Voluntary relinquishment"),
        ])
        tables["products_dispositions"] = ReferenceTable(table="products_dispositions", entries=[
            ReferenceEntry(code="oil", description="Crude oil"),
            ReferenceEntry(code="gas", description="Natural gas"),
            ReferenceEntry(code="condensate", description="Condensate"),
            ReferenceEntry(code="water", description="Water"),
            ReferenceEntry(code="sold_royalty_per_mcf_bbl", description="Sold; royalty per unit"),
            ReferenceEntry(code="transported/processing_treated", description="Transported/processed"),
            ReferenceEntry(code="used_on_lease", description="Used on lease"),
            ReferenceEntry(code="flared/vented", description="Flared or vented"),
            ReferenceEntry(code="reinjected", description="Reinjected"),
        ])
        tables["valuation_prices"] = ReferenceTable(table="valuation_prices", entries=[
            ReferenceEntry(code="oil", description="Market price for oil, USD/bbl", value=85.0),
            ReferenceEntry(code="gas", description="Market price for gas, USD/mcf", value=3.50),
            ReferenceEntry(code="condensate", description="Market price for condensate, USD/bbl", value=60.0),
        ])
        return tables

    def _serial_prefix(self, state: str) -> str:
        table = self.config.reference.get("serial_prefixes")
        prefix = "WYW"
        if table:
            for e in table.entries:
                if e.code == state and e.text:
                    prefix = e.text
        return prefix

    def _seed_portfolio(self):
        """Seed sales/parcels/bond/leases so every public tool is callable."""
        today = self._today()
        # Operator statewide bond (active)
        self.config.bond_seq = 1
        self.config.bonds["BND-001"] = Bond(
            bond_id="BND-001", bond_type="statewide", amount_usd=25000.0,
            surety="Surety Co", coverage_basis="operator",
            effective_date="2023-01-01", expiration_date="2027-12-31",
            status="active", covered_leases=[],
        )
        # Sales and parcels
        self.config.sale_seq = 12
        sales = {
            "SALE-2025-011": LeaseSale(
                sale_id="SALE-2025-011", sale_date="2026-01-15", notice_date="2025-12-01",
                state="WY", sale_type="competitive", status="held", parcel_ids=["PCL-2025-0147"],
            ),
            "SALE-2026-013": LeaseSale(
                sale_id="SALE-2026-013", sale_date="2026-06-01", notice_date="2026-04-17",
                state="WY", sale_type="competitive", status="scheduled", parcel_ids=["PCL-2026-0201"],
            ),
        }
        self.config.parcel_seq = 149
        parcels = {
            "PCL-2025-0147": LeaseParcel(
                parcel_id="PCL-2025-0147", lease_sale_id="SALE-2025-011", state="WY",
                county="Natrona", acres=640.0, minimum_bonus_usd=64000.0, royalty_rate=0.125,
                lease_term_months=120, stipulations=["lease_terms", "seasonal_restriction"],
                federal_surface_fee=5000.0, status="available",
            ),
            "PCL-2026-0201": LeaseParcel(
                parcel_id="PCL-2026-0201", lease_sale_id="SALE-2026-013", state="WY",
                county="Converse", acres=320.0, minimum_bonus_usd=32000.0, royalty_rate=0.125,
                lease_term_months=120, stipulations=["lease_terms"], federal_surface_fee=2500.0,
                status="available",
            ),
        }
        self.config.parcels.update(parcels)
        self.config.sales.update(sales)

        # Producing lease WYW182345
        self.config.lease_seq = 182346
        self.config.leases["WYW182345"] = Lease(
            lease_serial_number="WYW182345", parcel_id="PCL-2016-0001", state="WY",
            county="Natrona", acres=640.0, effective_date="2016-03-01",
            primary_term_years=10, primary_term_expiration_date="2026-02-28",
            term_extension="production_in_paying_quantities", rental_per_acre=2.00,
            current_annual_rental_usd=1280.0, royalty_rate=0.125,
            stipulations=["lease_terms", "seasonal_restriction"], operator_id="OP-0001",
            bond_ids=["BND-001"], status="producing", term_year_current=10, active=True,
        )
        # Terminated-by-expiration lease COC184210
        self.config.leases["COC184210"] = Lease(
            lease_serial_number="COC184210", parcel_id="PCL-2015-0001", state="CO",
            county="Weld", acres=640.0, effective_date="2015-01-01",
            primary_term_years=10, primary_term_expiration_date="2024-12-31",
            term_extension="none", rental_per_acre=2.00, current_annual_rental_usd=1280.0,
            royalty_rate=0.125, stipulations=["lease_terms"], operator_id="OP-0001",
            bond_ids=["BND-001"], status="terminated", term_year_current=10, active=False,
        )

        # Well and production history on producing lease
        self.config.well_seq = 4
        self.config.wells["WELL-0003"] = Well(
            well_id="WELL-0003", lease_id="WYW182345", apd_id="APD-0003",
            api_number="49-025-12345", well_name="Prairie 34-28",
            spud_date="2018-04-12", completion_date="2018-06-05",
            status="producing", producing=True,
        )
        self.config.apd_seq = 4
        self.config.apds["APD-0003"] = Apd(
            apd_id="APD-0003", lease_id="WYW182345", well_name="Prairie 34-28",
            surface_owner="John Public", proposed_total_depth_ft=12500.0,
            proposed_formation="Muddy", bond_required_usd=25000.0,
            submission_date="2017-11-01", status="approved",
            decision_date="2018-01-10", decision_type="approved_with_conditions",
            conditions=["cultural_resource_clearance"], drill_commence_deadline="2018-07-10",
        )
        # Rental obligation for current lease year
        self.config.rental_seq = 110
        self.config.rentals["RNT-0109"] = RentalObligation(
            rental_id="RNT-0109", lease_id="WYW182345", lease_year=10,
            due_date="2026-03-01", rental_amount_usd=1280.0, late_penalty_usd=0.0,
            paid_date=None, receipt_number=None, status="due",
        )
        # Filed production report for a past month
        self.config.production_seq = 441
        self.config.production_reports["PRD-0440"] = ProductionReport(
            report_id="PRD-0440", lease_id="WYW182345", report_month="2026-01",
            oil_bbl=1500.0, gas_mcf=3000.0, condensate_bbl=0.0, water_bbl=100.0,
            disposition="sold_royalty_per_mcf_bbl", due_date="2026-02-10",
            filed_date="2026-02-05", status="filed",
        )
        # Royalty paid for that month
        self.config.royalty_seq = 230
        self.config.royalties["ROY-0230"] = RoyaltyObligation(
            royalty_id="ROY-0230", lease_id="WYW182345", report_month="2026-01",
            product="oil", volume=1500.0, valuation_price_usd=82.0, royalty_rate=0.125,
            royalty_gross_usd=15375.0, allowances_usd=400.0, royalty_net_due_usd=14975.0,
            due_date="2026-02-11", paid_date="2026-02-05", receipt_number="RCPT-8890",
            status="paid",
        )

    def _today(self) -> date:
        return _d(self.config.current_time[:10])

    def _alloc(self, coll: dict, counter_attr: str, prefix: str, width: int) -> str:
        n = getattr(self.config, counter_attr)
        while True:
            candidate = f"{prefix}{n:0{width}d}"
            if candidate not in coll:
                break
            n += 1
        setattr(self.config, counter_attr, n + 1)
        return candidate

    def _alloc_serial(self, state: str) -> str:
        prefix = self._serial_prefix(state)
        coll = self.config.leases
        n = self.config.lease_seq
        while True:
            candidate = f"{prefix}{n:05d}"
            if candidate not in coll:
                break
            n += 1
        self.config.lease_seq = n + 1
        return candidate

    def _issue_receipt(self) -> str:
        n = self.config.receipt_seq + 1
        self.config.receipt_seq = n
        return f"RCPT-{n:04d}"

    def _term_year(self, effective: str, today: date) -> int:
        eff = _d(effective)
        y = today.year - eff.year
        if (today.month, today.day) < (eff.month, eff.day):
            y -= 1
        return y + 1

    def _rental_due(self, lease: Lease, lease_year: int) -> date:
        return _addyears(_d(lease.effective_date), lease_year - 1)

    def _bond_active(self, bond: Bond, today: date) -> bool:
        try:
            return (
                bond.status == "active"
                and _d(bond.effective_date) <= today
                and _d(bond.expiration_date) > today
            )
        except ValueError:
            return False

    def _bond_covers(self, bond: Bond, lease) -> bool:
        if bond.coverage_basis == "operator":
            return True
        return lease.lease_serial_number in bond.covered_leases

    def _has_active_bond(self, lease) -> bool:
        today = self._today()
        return any(
            self._bond_active(b, today) and self._bond_covers(b, lease)
            for b in self.config.bonds.values()
        )

    def _filed_report(self, lease_id: str, report_month: str) -> Optional[ProductionReport]:
        reports = [r for r in self.config.production_reports.values()
                   if r.lease_id == lease_id and r.report_month == report_month and r.status == "filed"]
        if not reports:
            return None
        return sorted(reports, key=lambda r: r.report_id)[-1]

    def _lease_payload(self, lease: Lease, today: date) -> dict:
        ty = self._term_year(lease.effective_date, today)
        rpa = _rental_per_acre(ty)
        d = lease.model_dump()
        d["term_year_current"] = ty
        d["rental_per_acre"] = rpa
        d["current_annual_rental_usd"] = round(rpa * lease.acres, 2)
        d["producing"] = lease.status == "producing"
        return d

    def _err(self, code: str, message: str, **details) -> dict:
        return {"error": {"code": code, "message": message, "details": details}}

    # ---------------------- tools ----------------------

    @tool
    def get_desk_profile(self) -> dict:
        """Return the operator's identity, bond posture, and current simulated date.

        Args:
            none

        Returns:
            DeskProfile including bond holdings rollup and today.
        """
        today = self.config.current_time
        op = self.config.operator
        holdings = []
        for b in self.config.bonds.values():
            covers = (b.coverage_basis == "operator") or any(
                l.operator_id == op.operator_id and self._bond_covers(b, l)
                for l in self.config.leases.values()
            )
            if covers:
                holdings.append({
                    "bond_id": b.bond_id,
                    "bond_type": b.bond_type,
                    "amount_usd": b.amount_usd,
                    "status": "active" if self._bond_active(b, self._today()) else b.status,
                })
        holdings.sort(key=lambda h: h["bond_id"])
        return {
            "operator_id": op.operator_id,
            "operator_name": op.operator_name,
            "address": op.address,
            "state": op.state,
            "contact_email": op.contact_email,
            "bond_holdings": holdings,
            "today": today,
        }

    @tool
    def get_reference_data(self, table: str, query: Optional[str] = None, limit: int = 50) -> dict:
        """Read a controlled-vocabulary or constants reference table before authoring.

        Args:
            table: Reference table name.
            query: Optional substring filter on code or description.
            limit: Maximum entries to return.

        Returns:
            The matching ReferenceTable entries.
        """
        rt = self.config.reference.get(table)
        if rt is None:
            return self._err("unknown_reference_table", f"No reference table named '{table}' exists.", table=table)
        entries = rt.entries
        if query:
            q = query.lower()
            entries = [e for e in entries if q in e.code.lower() or q in e.description.lower()]
        entries = entries[: limit]
        return {
            "table": table,
            "entries": [{"code": e.code, "description": e.description, "value": e.value, "text": e.text}
                        for e in entries],
        }

    @tool
    def list_lease_sales(self, state: Optional[str] = None, sale_type: Optional[str] = None,
                         status: Optional[str] = None, from_date: Optional[str] = None,
                         to_date: Optional[str] = None, limit: int = 50) -> dict:
        """Discover competitive sales and each sale's parcels and status.

        Args:
            state: Filter by state code.
            sale_type: competitive or non-competitive.
            status: scheduled, held, or closed.
            from_date: sales on/after this date.
            to_date: sales on/before this date.
            limit: page size.

        Returns:
            Paginated list of sale rollups with parcel summaries.
        """
        sales = []
        for s in sorted(self.config.sales.values(), key=lambda x: x.sale_id):
            if state and s.state != state:
                continue
            if sale_type and s.sale_type != sale_type:
                continue
            if status and s.status != status:
                continue
            if from_date and s.sale_date < from_date:
                continue
            if to_date and s.sale_date > to_date:
                continue
            parcels = []
            for pid in s.parcel_ids:
                p = self.config.parcels.get(pid)
                if p:
                    parcels.append({
                        "parcel_id": p.parcel_id, "state": p.state, "county": p.county,
                        "acres": p.acres, "minimum_bonus_usd": p.minimum_bonus_usd,
                        "royalty_rate": p.royalty_rate, "status": p.status,
                    })
            parcels.sort(key=lambda x: x["parcel_id"])
            sales.append({
                "sale_id": s.sale_id, "sale_date": s.sale_date, "notice_date": s.notice_date,
                "state": s.state, "sale_type": s.sale_type, "status": s.status, "parcels": parcels,
            })
        res = _page(sales, limit)
        return {"sales": res["items"], "page_info": res["page_info"]}

    @tool
    def get_lease_sale(self, sale_id: str) -> dict:
        """Read one sale's full detail including all parcel terms and stipulations.

        Args:
            sale_id: Sale identifier from list_lease_sales.

        Returns:
            Full LeaseSale aggregate with parcel objects.
        """
        s = self.config.sales.get(sale_id)
        if s is None:
            return self._err("sale_not_found", f"No lease sale with id {sale_id} exists.", sale_id=sale_id)
        parcels = []
        for pid in s.parcel_ids:
            p = self.config.parcels.get(pid)
            if p:
                parcels.append(p.model_dump())
        parcels.sort(key=lambda x: x["parcel_id"])
        d = s.model_dump()
        d["parcels"] = parcels
        return d

    @tool
    def bid_on_parcel(self, parcel_id: str, bonus_bid_usd: float, authorize_funds: bool) -> dict:
        """Win a competitive bonus bid on a parcel and issue a Lease.

        Args:
            parcel_id: Parcel identifier.
            bonus_bid_usd: Bonus bid amount in USD.
            authorize_funds: Acknowledges funds for the bonus payment.

        Returns:
            The issued Lease rollup.
        """
        for p in self.config.parcels.values():
            if p.parcel_id == parcel_id:
                parcel = p
                break
        else:
            return self._err("parcel_not_found", f"No parcel with id {parcel_id} exists.", parcel_id=parcel_id)
        if parcel.status != "available":
            return self._err("parcel_not_available", f"Parcel {parcel_id} is not available for bidding.",
                             parcel_id=parcel_id, status=parcel.status)
        sale = self.config.sales.get(parcel.lease_sale_id)
        if sale and sale.status == "closed":
            return self._err("sale_closed", f"Lease sale {sale.sale_id} is closed.", sale_id=sale.sale_id)
        if bonus_bid_usd < parcel.minimum_bonus_usd:
            return self._err(
                "bid_below_minimum",
                f"Bonus bid of {bonus_bid_usd:.2f} is below the parcel minimum of {parcel.minimum_bonus_usd:.2f}.",
                parcel_id=parcel_id, minimum_bonus_usd=parcel.minimum_bonus_usd,
                bonus_bid_usd=bonus_bid_usd,
            )
        if not authorize_funds:
            return self._err("funds_not_authorized", "Bonus payment is not authorized.", parcel_id=parcel_id)
        # verify bond coverage (caller needs an active bond) - none yet tied to a lease; operator bond seeded
        op = self.config.operator.operator_id
        if not any(
            self._bond_active(b, self._today()) and b.coverage_basis == "operator"
            for b in self.config.bonds.values()
        ):
            return self._err("no_bond_coverage", "No active bond coverage exists for the operator.",
                             operator_id=op)

        # Allocate lease
        serial = self._alloc_serial(parcel.state)
        eff = _first_of_next(self._today())
        exp = _add_days(_addyears(eff, parcel.lease_term_months // 12), -1)
        rpa = _rental_per_acre(1)
        lease = Lease(
            lease_serial_number=serial, parcel_id=parcel.parcel_id, state=parcel.state,
            county=parcel.county, acres=parcel.acres, effective_date=_iso(eff),
            primary_term_years=parcel.lease_term_months // 12,
            primary_term_expiration_date=_iso(exp), term_extension="none",
            rental_per_acre=rpa, current_annual_rental_usd=round(rpa * parcel.acres, 2),
            royalty_rate=parcel.royalty_rate, stipulations=list(parcel.stipulations),
            operator_id=op, bond_ids=[], status="issued", term_year_current=1, active=True,
        )
        # attach covering operator bond
        for b in self.config.bonds.values():
            if self._bond_active(b, self._today()) and b.coverage_basis == "operator":
                lease.bond_ids.append(b.bond_id)
        self.config.leases[serial] = lease
        parcel.bidder = op
        parcel.bonus_bid_usd = bonus_bid_usd
        parcel.status = "sold"

        today = self._today()
        payload = self._lease_payload(lease, today)
        payload["bonus_bid_usd"] = bonus_bid_usd
        payload["current_rental_per_acre_usd"] = rpa
        return payload

    @tool
    def list_leases(self, state: Optional[str] = None, status: Optional[str] = None,
                    active: Optional[bool] = None, term_expiring_before: Optional[str] = None,
                    producing: Optional[bool] = None, limit: int = 50) -> dict:
        """List the operator's leases with filters.

        Args:
            state: filter by state.
            status: filter by lease status.
            active: filter by active flag.
            term_expiring_before: only leases whose primary term expires before this date.
            producing: filter by producing status.
            limit: page size.

        Returns:
            Paginated list of lease rollups.
        """
        today = self._today()
        rows = []
        for lease in sorted(self.config.leases.values(), key=lambda x: x.lease_serial_number):
            if lease.operator_id != self.config.operator.operator_id:
                continue
            if state and lease.state != state:
                continue
            if status and lease.status != status:
                continue
            if active is not None and lease.active != active:
                continue
            if producing is not None and (lease.status == "producing") != producing:
                continue
            if term_expiring_before and lease.primary_term_expiration_date >= term_expiring_before:
                continue
            p = self._lease_payload(lease, today)
            rows.append({
                "lease_serial_number": lease.lease_serial_number, "state": lease.state,
                "county": lease.county, "status": lease.status, "active": lease.active,
                "producing": lease.status == "producing",
                "primary_term_expiration_date": lease.primary_term_expiration_date,
                "term_year_current": p["term_year_current"],
                "current_annual_rental_usd": p["current_annual_rental_usd"],
            })
        res = _page(rows, limit)
        return {"leases": res["items"], "page_info": res["page_info"]}

    @tool
    def get_lease(self, lease_serial_number: str) -> dict:
        """Return the full lease aggregate with nested rentals, wells, production, and bonds.

        Args:
            lease_serial_number: Lease serial number.

        Returns:
            Full lease detail.
        """
        lease = self.config.leases.get(lease_serial_number)
        if lease is None:
            return self._err("lease_not_found", f"No lease with serial number {lease_serial_number} exists.",
                             lease_serial_number=lease_serial_number)
        today = self._today()
        payload = self._lease_payload(lease, today)

        rentals = [
            {"rental_id": r.rental_id, "lease_year": r.lease_year, "due_date": r.due_date,
             "rental_amount_usd": r.rental_amount_usd, "late_penalty_usd": r.late_penalty_usd,
             "paid_date": r.paid_date, "receipt_number": r.receipt_number, "status": r.status}
            for r in self.config.rentals.values() if r.lease_id == lease_serial_number
        ]
        rentals.sort(key=lambda x: x["lease_year"])

        wells = [
            {"well_id": w.well_id, "api_number": w.api_number, "well_name": w.well_name,
             "status": w.status, "spud_date": w.spud_date, "completion_date": w.completion_date,
             "producing": w.producing}
            for w in self.config.wells.values() if w.lease_id == lease_serial_number
        ]
        wells.sort(key=lambda x: x["well_id"])

        production = [
            {"report_id": r.report_id, "report_month": r.report_month, "oil_bbl": r.oil_bbl,
             "gas_mcf": r.gas_mcf, "condensate_bbl": r.condensate_bbl, "water_bbl": r.water_bbl,
             "disposition": r.disposition, "due_date": r.due_date, "filed_date": r.filed_date,
             "status": r.status}
            for r in self.config.production_reports.values() if r.lease_id == lease_serial_number
        ]
        production.sort(key=lambda x: x["report_month"])

        assignments = [
            {"assignment_id": a.assignment_id, "grantor_id": a.grantor_id, "grantee_id": a.grantee_id,
             "transferring_fraction": a.transferring_fraction, "consideration_usd": a.consideration_usd,
             "filed_date": a.filed_date, "decision_date": a.decision_date, "status": a.status,
             "effective_date": a.effective_date}
            for a in self.config.assignments.values() if a.lease_id == lease_serial_number
        ]
        assignments.sort(key=lambda x: x["assignment_id"])

        bonds = [
            {"bond_id": b.bond_id, "bond_type": b.bond_type, "amount_usd": b.amount_usd,
             "surety": b.surety, "coverage_basis": b.coverage_basis, "status": b.status,
             "effective_date": b.effective_date, "expiration_date": b.expiration_date}
            for b in self.config.bonds.values()
            if b.bond_id in lease.bond_ids or self._bond_covers(b, lease)
        ]
        bonds.sort(key=lambda x: x["bond_id"])

        payload["rentals"] = rentals
        payload["wells"] = wells
        payload["production"] = production
        payload["assignments"] = assignments
        payload["bonds"] = bonds
        return payload

    @tool
    def set_lease_bond(self, operator_id: Optional[str] = None, lease_serial_number: Optional[str] = None,
                       bond_type: str = "lease", amount_usd: Optional[float] = None, surety: str = "",
                       effective_date: str = "", expiration_date: str = "") -> dict:
        """Put or verify surety coverage for an operator or a specific lease.

        Args:
            operator_id: Operator to bind (statewide/nationwide).
            lease_serial_number: Specific lease to bind (lease bond).
            bond_type: lease (10000), statewide (25000), or nationwide (150000).
            amount_usd: Bond amount; must match statutory minimum for the type.
            surety: Surety company name.
            effective_date: Coverage start.
            expiration_date: Coverage end.

        Returns:
            The created/updated Bond.
        """
        if operator_id is None and lease_serial_number is None:
            return self._err("missing_subject", "Provide operator_id or lease_serial_number to bind coverage.")
        min_amount = {"lease": 10000.0, "statewide": 25000.0, "nationwide": 150000.0}.get(bond_type)
        if min_amount is None:
            return self._err("unknown_bond_type", f"Unknown bond type '{bond_type}'.")
        if amount_usd is None:
            amount_usd = min_amount
        if amount_usd < min_amount:
            return self._err(
                "bond_type_amount_mismatch",
                f"{bond_type.capitalize()} bonds require a minimum of {min_amount:.0f} USD.",
                bond_type=bond_type, amount_usd=amount_usd, min_amount_usd=min_amount,
            )
        if not effective_date:
            effective_date = self.config.current_time
        if not expiration_date:
            expiration_date = _iso(_addyears(self._today(), 2))
        edate = _safe_date(effective_date)
        if edate is None:
            return self._err("invalid_date", f"Invalid effective date '{effective_date}'.",
                             effective_date=effective_date)
        xdate = _safe_date(expiration_date)
        if xdate is None:
            return self._err("invalid_date", f"Invalid expiration date '{expiration_date}'.",
                             expiration_date=expiration_date)
        if lease_serial_number is not None and lease_serial_number not in self.config.leases:
            return self._err("lease_not_found", f"No lease with serial number {lease_serial_number} exists.",
                             lease_serial_number=lease_serial_number)
        coverage_basis = "lease" if lease_serial_number is not None else "operator"
        all_ids = {b.bond_id for b in self.config.bonds.values()}
        n = self.config.bond_seq + 1
        bond_id = f"BND-{n:03d}"
        while bond_id in all_ids:
            n += 1
            bond_id = f"BND-{n:03d}"
        self.config.bond_seq = n
        status = "active"
        if self._today() >= xdate:
            status = "expired"
        covered = [lease_serial_number] if lease_serial_number else []
        bond = Bond(
            bond_id=bond_id, bond_type=bond_type, amount_usd=amount_usd, surety=surety,
            coverage_basis=coverage_basis, effective_date=effective_date,
            expiration_date=expiration_date, status=status, covered_leases=covered,
        )
        self.config.bonds[bond_id] = bond
        if lease_serial_number:
            self.config.leases[lease_serial_number].bond_ids.append(bond_id)
        return bond.model_dump()

    @tool
    def compute_rental_obligations(self, lease_serial_number: str, lease_year: Optional[int] = None) -> dict:
        """Generate or refresh the annual rental obligation for a lease year.

        Args:
            lease_serial_number: Lease serial number.
            lease_year: Lease year to compute; defaults to current.

        Returns:
            The RentalObligation.
        """
        lease = self.config.leases.get(lease_serial_number)
        if lease is None:
            return self._err("lease_not_found", f"No lease with serial number {lease_serial_number} exists.",
                             lease_serial_number=lease_serial_number)
        today = self._today()
        if lease_year is None:
            lease_year = max(1, self._term_year(lease.effective_date, today))
        if lease_year < 1:
            return self._err("invalid_lease_year", "lease_year must be >= 1.", lease_year=lease_year)
        rpa = _rental_per_acre(lease_year)
        amount = round(rpa * lease.acres, 2)
        due = self._rental_due(lease, lease_year)

        existing = [r for r in self.config.rentals.values()
                    if r.lease_id == lease_serial_number and r.lease_year == lease_year]
        rental = existing[0] if existing else None
        if rental is None:
            rid = self._alloc(self.config.rentals, "rental_seq", "RNT-", 4)
            rental = RentalObligation(
                rental_id=rid, lease_id=lease_serial_number, lease_year=lease_year,
                due_date=_iso(due), rental_amount_usd=amount, late_penalty_usd=0.0,
                status="due",
            )
            self.config.rentals[rid] = rental
        else:
            rental.rental_amount_usd = amount
            rental.due_date = _iso(due)

        # refresh status from dates unless paid
        if rental.status != "paid":
            if due < today:
                rental.late_penalty_usd = round(amount * 0.10, 2)
                if (today - due).days > 90:
                    rental.status = "termination_risk"
                else:
                    rental.status = "late"
            else:
                rental.late_penalty_usd = 0.0
                rental.status = "due"
        # keep lease derived fields in sync
        lease.rental_per_acre = rpa
        lease.current_annual_rental_usd = amount
        return {
            "rental_id": rental.rental_id, "lease_serial_number": lease_serial_number,
            "lease_year": rental.lease_year, "due_date": rental.due_date,
            "rental_amount_usd": rental.rental_amount_usd, "late_penalty_usd": rental.late_penalty_usd,
            "paid_date": rental.paid_date, "receipt_number": rental.receipt_number,
            "status": rental.status,
        }

    @tool
    def pay_rental(self, rental_id: str, payment_amount_usd: float, paid_date: str) -> dict:
        """Pay an annual rental before/on the anniversary (or late with penalty).

        Args:
            rental_id: Rental obligation identifier.
            payment_amount_usd: Amount paid.
            paid_date: Date of payment (ISO-8601).

        Returns:
            The updated RentalObligation.
        """
        rental = self.config.rentals.get(rental_id)
        if rental is None:
            return self._err("rental_not_found", f"No rental obligation with id {rental_id} exists.", rental_id=rental_id)
        if rental.status == "paid":
            return self._err("rental_already_paid", f"Rental {rental_id} is already paid.", rental_id=rental_id)
        pd = _safe_date(paid_date)
        if pd is None:
            return self._err("invalid_date", f"Invalid payment date '{paid_date}'.", paid_date=paid_date)
        due = _d(rental.due_date)
        penalty = round(rental.rental_amount_usd * 0.10, 2) if pd > due else 0.0
        amount_due = round(rental.rental_amount_usd + penalty, 2)
        if payment_amount_usd < amount_due:
            return self._err(
                "payment_insufficient",
                f"Payment of {payment_amount_usd:.2f} is less than the {amount_due:.2f} due.",
                rental_id=rental_id, amount_due_usd=amount_due, payment_amount_usd=payment_amount_usd,
            )
        rental.paid_date = _iso(pd)
        rental.late_penalty_usd = penalty
        rental.receipt_number = self._issue_receipt()
        rental.status = "paid"
        return {
            "rental_id": rental.rental_id, "lease_serial_number": rental.lease_id,
            "lease_year": rental.lease_year, "due_date": rental.due_date,
            "rental_amount_usd": rental.rental_amount_usd, "late_penalty_usd": rental.late_penalty_usd,
            "paid_date": rental.paid_date, "receipt_number": rental.receipt_number, "status": rental.status,
        }

    @tool
    def file_apd(self, lease_serial_number: str, well_name: str, surface_owner: str,
                 proposed_total_depth_ft: float, proposed_formation: str, bond_id: str) -> dict:
        """Submit an Application for Permit to Drill for an active lease with bond coverage.

        Args:
            lease_serial_number: Lease serial number.
            well_name: Proposed well name.
            surface_owner: Surface owner name.
            proposed_total_depth_ft: Proposed depth in feet.
            proposed_formation: Target formation.
            bond_id: Bond providing coverage.

        Returns:
            The submitted APD.
        """
        lease = self.config.leases.get(lease_serial_number)
        if lease is None:
            return self._err("lease_not_found", f"No lease with serial number {lease_serial_number} exists.",
                             lease_serial_number=lease_serial_number)
        if not lease.active:
            return self._err("lease_not_active", f"Lease {lease_serial_number} is not active.",
                             lease_serial_number=lease_serial_number, status=lease.status)
        if proposed_total_depth_ft < 0:
            return self._err("invalid_depth", "Proposed total depth must be non-negative.",
                             proposed_total_depth_ft=proposed_total_depth_ft)
        bond = self.config.bonds.get(bond_id)
        if bond is None:
            return self._err("bond_not_found", f"No bond with id {bond_id} exists.", bond_id=bond_id)
        if not self._bond_active(bond, self._today()) or not self._bond_covers(bond, lease):
            return self._err("no_bond_coverage",
                             f"No active bond coverage exists for lease {lease_serial_number}.",
                             lease_serial_number=lease_serial_number)
        # no conflicting active APD on same well name
        for apd in self.config.apds.values():
            if apd.lease_id == lease_serial_number and apd.well_name == well_name \
                    and apd.status in ("submitted", "under_review", "approved"):
                return self._err("apd_conflict", f"An active APD already exists for well '{well_name}' on this lease.",
                                 lease_serial_number=lease_serial_number, well_name=well_name)
        apd_id = self._alloc(self.config.apds, "apd_seq", "APD-", 4)
        apd = Apd(
            apd_id=apd_id, lease_id=lease_serial_number, well_name=well_name,
            surface_owner=surface_owner, proposed_total_depth_ft=proposed_total_depth_ft,
            proposed_formation=proposed_formation, bond_required_usd=bond.amount_usd,
            submission_date=self.config.current_time, status="submitted",
        )
        self.config.apds[apd_id] = apd
        return {
            "apd_id": apd.apd_id, "lease_serial_number": apd.lease_id, "well_name": apd.well_name,
            "surface_owner": apd.surface_owner, "proposed_total_depth_ft": apd.proposed_total_depth_ft,
            "proposed_formation": apd.proposed_formation, "bond_required_usd": apd.bond_required_usd,
            "submission_date": apd.submission_date, "status": apd.status,
            "decision_date": apd.decision_date, "decision_type": apd.decision_type,
            "drill_commence_deadline": apd.drill_commence_deadline,
        }

    @tool
    def get_apd(self, apd_id: str) -> dict:
        """Read one APD aggregate.

        Args:
            apd_id: APD identifier.

        Returns:
            The full APD detail.
        """
        apd = self.config.apds.get(apd_id)
        if apd is None:
            return self._err("apd_not_found", f"No APD with id {apd_id} exists.", apd_id=apd_id)
        return self._apd_payload(apd)

    def _apd_payload(self, apd: Apd) -> dict:
        return {
            "apd_id": apd.apd_id, "lease_serial_number": apd.lease_id, "well_name": apd.well_name,
            "surface_owner": apd.surface_owner, "proposed_total_depth_ft": apd.proposed_total_depth_ft,
            "proposed_formation": apd.proposed_formation, "bond_required_usd": apd.bond_required_usd,
            "submission_date": apd.submission_date, "status": apd.status,
            "decision_date": apd.decision_date, "decision_type": apd.decision_type,
            "conditions": list(apd.conditions), "drill_commence_deadline": apd.drill_commence_deadline,
        }

    @tool
    def list_apds(self, lease_serial_number: Optional[str] = None, status: Optional[str] = None,
                  decision_type: Optional[str] = None, limit: int = 50) -> dict:
        """List the APD queue with filters.

        Args:
            lease_serial_number: filter by lease.
            status: draft, submitted, under_review, approved, rejected_denied.
            decision_type: approved, approved_with_conditions, rejected.
            limit: page size.

        Returns:
            Paginated APD rollups.
        """
        rows = []
        for apd in sorted(self.config.apds.values(), key=lambda x: x.apd_id):
            if lease_serial_number and apd.lease_id != lease_serial_number:
                continue
            if status and apd.status != status:
                continue
            if decision_type and apd.decision_type != decision_type:
                continue
            rows.append({
                "apd_id": apd.apd_id, "lease_serial_number": apd.lease_id, "well_name": apd.well_name,
                "status": apd.status, "decision_type": apd.decision_type,
            })
        res = _page(rows, limit)
        return {"apds": res["items"], "page_info": res["page_info"]}

    @tool
    def receive_apd_decision(self, apd_id: str, decision_type: str, decision_date: str,
                             conditions: Optional[List[str]] = None) -> dict:
        """Record the BLM decision on a submitted APD, opening the commence window on approval.

        Args:
            apd_id: APD identifier.
            decision_type: approved, approved_with_conditions, or rejected.
            decision_date: Date of BLM decision.
            conditions: Optional conditions for approved_with_conditions.

        Returns:
            The updated APD.
        """
        apd = self.config.apds.get(apd_id)
        if apd is None:
            return self._err("apd_not_found", f"No APD with id {apd_id} exists.", apd_id=apd_id)
        if apd.status not in ("submitted", "under_review"):
            return self._err("apd_not_submitted",
                             f"APD {apd_id} is not in submitted status and cannot receive a decision.",
                             apd_id=apd_id, status=apd.status)
        if decision_type not in ("approved", "approved_with_conditions", "rejected"):
            return self._err("invalid_decision_type", f"Unknown decision type '{decision_type}'.")
        if not decision_date or _safe_date(decision_date) is None:
            return self._err("invalid_date", f"Invalid decision date '{decision_date}'.", decision_date=decision_date)
        apd.decision_date = decision_date
        apd.conditions = list(conditions or [])
        if decision_type in ("approved", "approved_with_conditions"):
            apd.status = "approved"
            apd.decision_type = decision_type
            apd.drill_commence_deadline = _iso(_add_months(_d(decision_date), 6))
            # create well in permitted status
            wid = None
            for w in self.config.wells.values():
                if w.apd_id == apd.apd_id:
                    wid = w.well_id
                    break
            if wid is None:
                wid = self._alloc(self.config.wells, "well_seq", "WELL-", 4)
                self.config.wells[wid] = Well(
                    well_id=wid, lease_id=apd.lease_id, apd_id=apd.apd_id,
                    well_name=apd.well_name, status="permitted", producing=False,
                )
        else:
            apd.status = "rejected_denied"
            apd.decision_type = "rejected"
        return self._apd_payload(apd)

    @tool
    def record_spud(self, apd_id: str, spud_date: str) -> dict:
        """Start drilling a well under an approved APD within its commence window.

        Args:
            apd_id: Approved APD identifier.
            spud_date: Date drilling begins (ISO-8601).

        Returns:
            The spudded well.
        """
        apd = self.config.apds.get(apd_id)
        if apd is None:
            return self._err("apd_not_found", f"No APD with id {apd_id} exists.", apd_id=apd_id)
        if apd.status != "approved":
            return self._err("apd_not_approved", f"APD {apd_id} is not approved and cannot spud.",
                             apd_id=apd_id, status=apd.status)
        sd = _safe_date(spud_date)
        if sd is None:
            return self._err("invalid_date", f"Invalid spud date '{spud_date}'.", spud_date=spud_date)
        if apd.drill_commence_deadline and sd > _d(apd.drill_commence_deadline):
            return self._err(
                "spud_outside_commence_window",
                f"Spud date {spud_date} is after the APD commence deadline {apd.drill_commence_deadline}.",
                apd_id=apd_id, spud_date=spud_date, drill_commence_deadline=apd.drill_commence_deadline,
            )
        well = None
        for w in self.config.wells.values():
            if w.apd_id == apd_id:
                well = w
                break
        if well is None:
            wid = self._alloc(self.config.wells, "well_seq", "WELL-", 4)
            well = Well(well_id=wid, lease_id=apd.lease_id, apd_id=apd.apd_id,
                        well_name=apd.well_name, status="spudded", producing=False)
            self.config.wells[wid] = well
        well.spud_date = spud_date
        well.status = "spudded"
        well.producing = False
        return self._well_payload(well)

    def _well_payload(self, well: Well) -> dict:
        return {
            "well_id": well.well_id, "lease_serial_number": well.lease_id, "apd_id": well.apd_id,
            "api_number": well.api_number, "well_name": well.well_name, "spud_date": well.spud_date,
            "completion_date": well.completion_date, "status": well.status, "producing": well.producing,
        }

    @tool
    def record_completion(self, apd_id: str, completion_date: str, api_number: str) -> dict:
        """Complete a spudded well, assigning an API number and transitioning to producing.

        Args:
            apd_id: APD whose well is being completed.
            completion_date: Date of completion.
            api_number: API well number.

        Returns:
            The completed/producing well.
        """
        well = None
        for w in self.config.wells.values():
            if w.apd_id == apd_id:
                well = w
                break
        if well is None:
            return self._err("well_not_found", f"No well under APD {apd_id} exists.", apd_id=apd_id)
        if well.status != "spudded":
            return self._err("well_not_spudded",
                             f"Well under APD {apd_id} has not been spudded.", apd_id=apd_id)
        cd = _safe_date(completion_date)
        if cd is None:
            return self._err("invalid_date", f"Invalid completion date '{completion_date}'.",
                             completion_date=completion_date)
        well.completion_date = completion_date
        well.api_number = api_number
        well.status = "producing"
        well.producing = True
        # extend lease term on production
        lease = self.config.leases.get(well.lease_id)
        if lease:
            lease.status = "producing"
            lease.term_extension = "production_in_paying_quantities"
            lease.active = True
        return self._well_payload(well)

    @tool
    def record_production(self, lease_serial_number: str, well_id: str, report_month: str,
                          oil_bbl: float = 0.0, gas_mcf: float = 0.0,
                          condensate_bbl: float = 0.0, water_bbl: float = 0.0,
                          disposition: str = "sold_royalty_per_mcf_bbl") -> dict:
        """File a monthly production report for a producing lease/well.

        Args:
            lease_serial_number: Lease serial number with producing well(s).
            well_id: Producing well identifier.
            report_month: YYYY-MM production month.
            oil_bbl: Barrels of oil.
            gas_mcf: Mcf of gas.
            condensate_bbl: Barrels of condensate.
            water_bbl: Barrels of water.
            disposition: Disposition code.

        Returns:
            The filed ProductionReport.
        """
        lease = self.config.leases.get(lease_serial_number)
        if lease is None:
            return self._err("lease_not_found", f"No lease with serial number {lease_serial_number} exists.",
                             lease_serial_number=lease_serial_number)
        if lease.status != "producing":
            return self._err("lease_not_producing",
                             f"Lease {lease_serial_number} has no producing wells and cannot report production.",
                             lease_serial_number=lease_serial_number)
        well = self.config.wells.get(well_id)
        if well is None or well.lease_id != lease_serial_number or not well.producing:
            return self._err("well_not_producing", f"Well {well_id} is not a producing well on this lease.",
                             well_id=well_id, lease_serial_number=lease_serial_number)
        for vol, vname in ((oil_bbl, "oil_bbl"), (gas_mcf, "gas_mcf"),
                           (condensate_bbl, "condensate_bbl"), (water_bbl, "water_bbl")):
            if vol < 0:
                return self._err("invalid_volume", f"{vname} must be non-negative.", **{vname: vol})
        valid_dispositions = ("sold_royalty_per_mcf_bbl", "transported/processing_treated",
                              "used_on_lease", "flared/vented", "reinjected")
        if disposition not in valid_dispositions:
            return self._err("invalid_disposition", f"Unknown disposition '{disposition}'.", disposition=disposition)
        try:
            report_due = _report_due(report_month)
        except ValueError:
            return self._err("invalid_month", f"Invalid report month '{report_month}'.",
                             report_month=report_month)
        existing = [r for r in self.config.production_reports.values()
                    if r.lease_id == lease_serial_number and r.report_month == report_month]
        if existing and all(e.status == "filed" for e in existing):
            return self._err("report_exists", f"A filed production report already exists for this month.",
                             lease_serial_number=lease_serial_number, report_month=report_month)
        rid = self._alloc(self.config.production_reports, "production_seq", "PRD-", 4)
        today = self._today()
        status = "filed" if today <= report_due else "overdue"
        report = ProductionReport(
            report_id=rid, lease_id=lease_serial_number, report_month=report_month,
            oil_bbl=oil_bbl, gas_mcf=gas_mcf, condensate_bbl=condensate_bbl, water_bbl=water_bbl,
            disposition=disposition, due_date=_iso(report_due), filed_date=self.config.current_time,
            status=status,
        )
        self.config.production_reports[rid] = report
        return {
            "report_id": report.report_id, "lease_serial_number": report.lease_id,
            "report_month": report.report_month, "oil_bbl": report.oil_bbl, "gas_mcf": report.gas_mcf,
            "condensate_bbl": report.condensate_bbl, "water_bbl": report.water_bbl,
            "disposition": report.disposition, "due_date": report.due_date,
            "filed_date": report.filed_date, "status": report.status,
        }

    @tool
    def compute_royalty_obligations(self, lease_serial_number: str, report_month: str, product: str,
                                    valuation_price_usd: Optional[float] = None,
                                    use_market_price: Optional[bool] = False,
                                    allowances_usd: float = 0.0) -> dict:
        """Compute royalty due for a production month's product at the lease rate.

        Args:
            lease_serial_number: Lease serial number.
            report_month: YYYY-MM month with a filed report.
            product: oil, gas, or condensate.
            valuation_price_usd: Price per unit.
            use_market_price: use current market reference price instead.
            allowances_usd: Transportation/processing allowances.

        Returns:
            The computed RoyaltyObligation.
        """
        report = self._filed_report(lease_serial_number, report_month)
        if report is None:
            return self._err(
                "royalty_not_computable",
                f"No filed production report exists for lease {lease_serial_number} in month {report_month}.",
                lease_serial_number=lease_serial_number, report_month=report_month,
                hint="Call record_production for the month before computing royalties.",
            )
        lease = self.config.leases.get(lease_serial_number)
        volumes = {"oil": report.oil_bbl, "gas": report.gas_mcf, "condensate": report.condensate_bbl}
        if product not in volumes:
            return self._err("unknown_product", f"Unknown product '{product}'.", product=product)
        volume = volumes[product]
        price = valuation_price_usd
        if price is None:
            if not use_market_price:
                return self._err("price_required", "Provide valuation_price_usd or set use_market_price=True.",
                                 lease_serial_number=lease_serial_number, report_month=report_month)
            price = 0.0
            table = self.config.reference.get("valuation_prices")
            if table:
                for e in table.entries:
                    if e.code == product:
                        price = e.value
                        break
        if price is None or price < 0:
            return self._err("invalid_price", "Invalid valuation price.", valuation_price_usd=valuation_price_usd)
        if allowances_usd < 0:
            return self._err("invalid_allowances", "Allowances must be non-negative.", allowances_usd=allowances_usd)
        rate = lease.royalty_rate if lease else 0.125
        gross = round(volume * price * rate, 2)
        net = round(gross - allowances_usd, 2)
        due = _royalty_due(report_month)
        rid = self._alloc(self.config.royalties, "royalty_seq", "ROY-", 4)
        today = self._today()
        status = "due" if due >= today else "late"
        royalty = RoyaltyObligation(
            royalty_id=rid, lease_id=lease_serial_number, report_month=report_month,
            product=product, volume=volume, valuation_price_usd=price, royalty_rate=rate,
            royalty_gross_usd=gross, allowances_usd=allowances_usd, royalty_net_due_usd=net,
            due_date=_iso(due), status=status,
        )
        self.config.royalties[rid] = royalty
        return {
            "royalty_id": royalty.royalty_id, "lease_serial_number": royalty.lease_id,
            "report_month": royalty.report_month, "product": royalty.product,
            "volume_bbl" if product != "gas" else "volume_mcf": royalty.volume,
            "valuation_price_usd": royalty.valuation_price_usd, "royalty_rate": royalty.royalty_rate,
            "royalty_gross_usd": royalty.royalty_gross_usd, "allowances_usd": royalty.allowances_usd,
            "royalty_net_due_usd": royalty.royalty_net_due_usd, "due_date": royalty.due_date,
            "status": royalty.status,
        }

    @tool
    def pay_royalty(self, royalty_id: str, payment_amount_usd: float, paid_date: str) -> dict:
        """Settle a royalty obligation to ONRR, marking it paid with a receipt.

        Args:
            royalty_id: Royalty obligation identifier.
            payment_amount_usd: Amount paid.
            paid_date: Payment date (ISO-8601).

        Returns:
            The updated RoyaltyObligation.
        """
        if _safe_date(paid_date) is None or not paid_date:
            return self._err("invalid_date", f"Invalid paid date '{paid_date}'.", paid_date=paid_date)
        royalty = self.config.royalties.get(royalty_id)
        if royalty is None:
            return self._err("royalty_not_found", f"No royalty obligation with id {royalty_id} exists.",
                             royalty_id=royalty_id)
        if royalty.status == "paid":
            return self._err("royalty_already_paid", f"Royalty {royalty_id} is already paid.",
                             royalty_id=royalty_id)
        if payment_amount_usd < royalty.royalty_net_due_usd:
            return self._err(
                "royalty_payment_insufficient",
                f"Payment of {payment_amount_usd:.2f} is less than the {royalty.royalty_net_due_usd:.2f} due.",
                royalty_id=royalty_id, amount_due_usd=royalty.royalty_net_due_usd,
                payment_amount_usd=payment_amount_usd,
            )
        royalty.paid_date = paid_date
        royalty.receipt_number = self._issue_receipt()
        royalty.status = "paid"
        return {
            "royalty_id": royalty.royalty_id, "lease_serial_number": royalty.lease_id,
            "report_month": royalty.report_month, "product": royalty.product,
            "royalty_net_due_usd": royalty.royalty_net_due_usd, "paid_date": royalty.paid_date,
            "receipt_number": royalty.receipt_number, "status": royalty.status,
        }

    @tool
    def file_assignment(self, lease_serial_number: str, grantee_id: str, transferring_fraction: float,
                        consideration_usd: float, filed_date: str,
                        decision_type: Optional[str] = None, decision_date: Optional[str] = None) -> dict:
        """File an assignment of lease interest and optionally record the BLM decision.

        Args:
            lease_serial_number: Lease being transferred.
            grantee_id: Counterparty receiving interest.
            transferring_fraction: Fraction (0,1].
            consideration_usd: Consideration paid.
            filed_date: Filing date.
            decision_type: Optional approval decision (approved/rejected).
            decision_date: Optional decision date.

        Returns:
            The Assignment record.
        """
        lease = self.config.leases.get(lease_serial_number)
        if lease is None:
            return self._err("lease_not_found", f"No lease with serial number {lease_serial_number} exists.",
                             lease_serial_number=lease_serial_number)
        if not 0 < transferring_fraction <= 1:
            return self._err("assignment_invalid_fraction", "Transferring fraction must be in (0, 1].",
                             transferring_fraction=transferring_fraction)
        if grantee_id == self.config.operator.operator_id:
            return self._err("assignment_same_party", "Grantee must differ from the current operator.",
                             grantee_id=grantee_id, grantor_id=self.config.operator.operator_id)
        if consideration_usd < 0:
            return self._err("invalid_consideration", "Consideration must be non-negative.",
                             consideration_usd=consideration_usd)
        if _safe_date(filed_date) is None:
            return self._err("invalid_date", f"Invalid filed date '{filed_date}'.", filed_date=filed_date)

        if decision_type is None:
            if not lease.active:
                return self._err("lease_not_active", f"Lease {lease_serial_number} is not active.",
                                 lease_serial_number=lease_serial_number, status=lease.status)
            aid = self._alloc(self.config.assignments, "assignment_seq", "ASN-", 4)
            assignment = Assignment(
                assignment_id=aid, lease_id=lease_serial_number,
                grantor_id=self.config.operator.operator_id, grantee_id=grantee_id,
                transferring_fraction=transferring_fraction, consideration_usd=consideration_usd,
                filed_date=filed_date, status="filed",
            )
            self.config.assignments[aid] = assignment
        else:
            if decision_type not in ("approved", "rejected"):
                return self._err("invalid_decision_type", f"Unknown decision type '{decision_type}'.")
            pending = [a for a in self.config.assignments.values()
                       if a.lease_id == lease_serial_number and a.grantee_id == grantee_id
                       and a.status == "filed"]
            if not pending:
                return self._err("assignment_not_found", "No pending filed assignment matches this lease and grantee.",
                                 lease_serial_number=lease_serial_number, grantee_id=grantee_id)
            assignment = sorted(pending, key=lambda a: a.filed_date)[-1]
            if decision_type == "approved":
                assignment.status = "approved"
                assignment.decision_date = decision_date or self.config.current_time
                assignment.effective_date = decision_date or self.config.current_time
                # update lease operator for the transferred fraction (single-operator simplification)
                lease.operator_id = grantee_id
            else:
                assignment.status = "rejected"
                assignment.decision_date = decision_date or self.config.current_time
        return {
            "assignment_id": assignment.assignment_id, "lease_serial_number": assignment.lease_id,
            "grantor_id": assignment.grantor_id, "grantee_id": assignment.grantee_id,
            "transferring_fraction": assignment.transferring_fraction,
            "consideration_usd": assignment.consideration_usd, "filed_date": assignment.filed_date,
            "decision_date": assignment.decision_date, "status": assignment.status,
            "effective_date": assignment.effective_date,
        }

    @tool
    def relinquish_lease(self, lease_serial_number: str, filed_date: str) -> dict:
        """Voluntarily surrender a lease, surfacing outstanding obligations.

        Args:
            lease_serial_number: Lease to surrender.
            filed_date: Filing date (ISO-8601).

        Returns:
            The Relinquishment record with outstanding obligations.
        """
        lease = self.config.leases.get(lease_serial_number)
        if lease is None:
            return self._err("lease_not_found", f"No lease with serial number {lease_serial_number} exists.",
                             lease_serial_number=lease_serial_number)
        if not lease.active:
            return self._err("lease_not_active", f"Lease {lease_serial_number} is not active and cannot be relinquished.",
                             lease_serial_number=lease_serial_number, status=lease.status)
        if _safe_date(filed_date) is None or not filed_date:
            return self._err("invalid_date", f"Invalid filed date '{filed_date}'.", filed_date=filed_date)
        rid = self._alloc(self.config.relinquishments, "relinquishment_seq", "RLQ-", 4)
        effective = _iso(_add_days(_d(filed_date), 90))
        outstanding = []
        for r in self.config.rentals.values():
            if r.lease_id == lease_serial_number and r.status != "paid":
                outstanding.append({"type": "rental", "id": r.rental_id,
                                    "amount_due_usd": r.rental_amount_usd, "status": r.status})
        for ro in self.config.royalties.values():
            if ro.lease_id == lease_serial_number and ro.status != "paid":
                outstanding.append({"type": "royalty", "id": ro.royalty_id,
                                    "amount_due_usd": ro.royalty_net_due_usd, "status": ro.status})
        outstanding.sort(key=lambda x: (x["type"], x["id"]))
        rel = Relinquishment(
            relinquishment_id=rid, lease_id=lease_serial_number, filed_date=filed_date,
            effective_date=effective, outstanding_obligations=outstanding, status="filed",
        )
        self.config.relinquishments[rid] = rel
        lease.status = "relinquished"
        lease.active = False
        return {
            "relinquishment_id": rel.relinquishment_id, "lease_serial_number": rel.lease_id,
            "filed_date": rel.filed_date, "effective_date": rel.effective_date,
            "outstanding_obligations": outstanding, "status": rel.status,
        }

    @tool
    def record_termination_or_reinstatement(self, lease_serial_number: str, action: str,
                                            reason: Optional[str] = None, date: str = "") -> dict:
        """Record lease termination or, where eligible, reinstatement.

        Args:
            lease_serial_number: Lease serial number.
            action: terminate or reinstate.
            reason: expiration_no_production or nonpayment_of_rent (terminate only).
            date: Event date (ISO-8601).

        Returns:
            The updated TerminationRecord and lease status.
        """
        lease = self.config.leases.get(lease_serial_number)
        if lease is None:
            return self._err("lease_not_found", f"No lease with serial number {lease_serial_number} exists.",
                             lease_serial_number=lease_serial_number)
        if date and _safe_date(date) is None:
            return self._err("invalid_date", f"Invalid event date '{date}'.", date=date)
        if action == "terminate":
            if reason not in ("expiration_no_production", "nonpayment_of_rent"):
                return self._err("invalid_reason", "Reason must be expiration_no_production or nonpayment_of_rent.",
                                 lease_serial_number=lease_serial_number)
            if reason == "nonpayment_of_rent":
                delinquent = any(
                    r.lease_id == lease_serial_number and r.status in ("late", "termination_risk")
                    for r in self.config.rentals.values()
                )
                if not delinquent:
                    return self._err(
                        "termination_invalid_for_state",
                        "Nonpayment termination requires an unpaid rental past the grace period.",
                        lease_serial_number=lease_serial_number, reason=reason, status=lease.status)
            elif reason == "expiration_no_production":
                if lease.term_extension != "none" or lease.primary_term_expiration_date >= self.config.current_time:
                    return self._err(
                        "termination_invalid_for_state",
                        "Expiration termination requires an unextended primary term that has passed.",
                        lease_serial_number=lease_serial_number, reason=reason, status=lease.status,
                        term_extension=lease.term_extension)
            tid = self._alloc(self.config.terminations, "termination_seq", "TRM-", 4)
            eligible = False
            if reason == "nonpayment_of_rent":
                eligible = self._has_active_bond(lease)
            rec = TerminationRecord(
                termination_id=tid, lease_id=lease_serial_number, reason=reason,
                termination_date=date or self.config.current_time,
                reinstatement_eligible=eligible, status="terminated",
            )
            self.config.terminations[tid] = rec
            lease.status = "terminated"
            lease.active = False
            return {
                "termination_id": rec.termination_id, "lease_serial_number": rec.lease_id,
                "reason": rec.reason, "termination_date": rec.termination_date,
                "reinstatement_eligible": rec.reinstatement_eligible,
                "reinstatement_id": rec.reinstatement_id, "status": rec.status,
                "lease_status": lease.status,
            }
        elif action == "reinstate":
            recs = [t for t in self.config.terminations.values()
                    if t.lease_id == lease_serial_number and t.status in ("terminated", "under_reinstatement")]
            if not recs:
                return self._err("termination_not_found", "No active termination record exists for reinstatement.",
                                 lease_serial_number=lease_serial_number)
            rec = sorted(recs, key=lambda t: t.termination_date)[-1]
            if not rec.reinstatement_eligible or rec.reason != "nonpayment_of_rent":
                return self._err("reinstatement_not_eligible",
                                 f"Lease {lease_serial_number} is not eligible for reinstatement.",
                                 lease_serial_number=lease_serial_number, reason=rec.reason)
            n = self.config.reinstatement_seq + 1
            self.config.reinstatement_seq = n
            rec.reinstatement_id = f"RIN-{n:04d}"
            rec.status = "reinstated"
            lease.status = "reinstated"
            lease.active = True
            # restore good standing: mark outstanding rentals/royalties paid as of reinstatement
            for r in self.config.rentals.values():
                if r.lease_id == lease_serial_number and r.status != "paid":
                    r.status = "paid"
                    r.late_penalty_usd = round(r.rental_amount_usd * 0.10, 2)
                    r.paid_date = date or self.config.current_time
                    r.receipt_number = self._issue_receipt()
            for ro in self.config.royalties.values():
                if ro.lease_id == lease_serial_number and ro.status != "paid":
                    ro.status = "paid"
                    ro.paid_date = date or self.config.current_time
                    ro.receipt_number = self._issue_receipt()
            return {
                "termination_id": rec.termination_id, "lease_serial_number": rec.lease_id,
                "reason": rec.reason, "termination_date": rec.termination_date,
                "reinstatement_eligible": rec.reinstatement_eligible,
                "reinstatement_id": rec.reinstatement_id, "status": rec.status,
                "lease_status": lease.status,
            }
        return self._err("invalid_action", "Action must be 'terminate' or 'reinstate'.", action=action)

    def _build_deadlines(self) -> List[dict]:
        today = self._today()
        rows = []
        for lease in sorted(self.config.leases.values(), key=lambda x: x.lease_serial_number):
            serial = lease.lease_serial_number
            # lease term
            if lease.active and lease.status in ("issued",) and lease.term_extension == "none":
                due = _d(lease.primary_term_expiration_date)
                if due >= today:
                    rows.append(self._deadline("lease_term", "lease", serial, "primary_term_expiration",
                                               "43 CFR 3103.2", _d(lease.effective_date), due, today))
            # rentals
            for r in self.config.rentals.values():
                if r.lease_id == serial and r.status != "paid":
                    rows.append(self._deadline("rental", "lease", serial,
                                               f"annual_rental_lease_year_{r.lease_year}",
                                               "FOOGLRA / 43 CFR 3103.2", _d(r.due_date), _d(r.due_date), today))
            # royalties
            for ro in self.config.royalties.values():
                if ro.lease_id == serial and ro.status != "paid":
                    rows.append(self._deadline("royalty", "lease", serial,
                                               f"royalty_{ro.product}_{ro.report_month}",
                                               "43 CFR 3162.7 / 3103.3", _d(ro.report_month + "-01"), _d(ro.due_date), today))
            # production reports
            if lease.status == "producing":
                cur_month = self._today().strftime("%Y-%m")
                if not self._filed_report(serial, cur_month):
                    due = _report_due(cur_month)
                    rows.append(self._deadline("production_report", "lease", serial,
                                               f"monthly_production_report_{cur_month}",
                                               "43 CFR 3162.7", _d(cur_month + "-01"), due, today))
            # APD commence windows
            for apd in self.config.apds.values():
                if apd.lease_id == serial and apd.status == "approved" and apd.drill_commence_deadline:
                    spudded = any(w.apd_id == apd.apd_id and w.spud_date for w in self.config.wells.values())
                    if not spudded:
                        rows.append(self._deadline("apd", "lease", serial,
                                                   f"apd_drill_commence_{apd.apd_id}",
                                                   "43 CFR 3162.7", _d(apd.decision_date or apd.submission_date),
                                                   _d(apd.drill_commence_deadline), today))
            # reinstatement windows
            for trm in self.config.terminations.values():
                if trm.lease_id == serial and trm.reinstatement_eligible and trm.status == "terminated":
                    win = _add_days(_d(trm.termination_date), 60)
                    rows.append(self._deadline("reinstatement", "lease", serial,
                                               f"reinstatement_window_{trm.termination_id}",
                                               "43 CFR 3108.2", _d(trm.termination_date), win, today))
        rows.sort(key=lambda x: (x["due_date"], x["category"], x["subject_id"]))
        for i, r in enumerate(rows, start=1):
            r["deadline_id"] = f"DL-{i:04d}"
        return rows

    def _deadline(self, category: str, subject_type: str, subject_id: str, obligation: str,
                  regulation: str, basis_date: date, due_date: date, today: date) -> dict:
        days = (due_date - today).days
        status = "overdue" if days < 0 else ("active" if days <= 12 else "upcoming")
        return {
            "deadline_id": "", "category": category, "subject_type": subject_type,
            "subject_id": subject_id, "obligation": obligation, "regulation": regulation,
            "basis_date": _iso(basis_date), "due_date": _iso(due_date),
            "days_remaining": days, "status": status,
        }

    @tool
    def list_deadlines(self, category: Optional[str] = None, subject_type: Optional[str] = None,
                       subject_id: Optional[str] = None, horizon_days: int = 90,
                       include_overdue: Optional[bool] = True, limit: int = 50) -> dict:
        """Return the derived dated-obligation inventory across every lease.

        Args:
            category: lease_term, rental, royalty, production_report, apd, or reinstatement.
            subject_type: lease, well, or rental.
            subject_id: subject identifier (e.g. lease serial).
            horizon_days: only deadlines with days_remaining <= horizon_days.
            include_overdue: include negative days_remaining entries.
            limit: page size.

        Returns:
            Paginated deadline inventory plus the as_of date.
        """
        rows = []
        for row in self._build_deadlines():
            if category and row["category"] != category:
                continue
            if subject_type and row["subject_type"] != subject_type:
                continue
            if subject_id and row["subject_id"] != subject_id:
                continue
            if row["days_remaining"] > horizon_days:
                continue
            if row["days_remaining"] < 0 and not include_overdue:
                continue
            rows.append(row)
        res = _page(rows, limit)
        return {"deadlines": res["items"], "as_of": self.config.current_time}

    @tool
    def check_compliance(self, lease_serial_number: Optional[str] = None, as_of: Optional[str] = None) -> dict:
        """Audit sweep recomputing clocks and cross-checking obligations.

        Args:
            lease_serial_number: Lease to audit; all leases if omitted.
            as_of: evaluation date (ISO-8601); defaults to DeskProfile.today.

        Returns:
            Every finding with severity, obligation, citation, and consequence.
        """
        if as_of:
            as_of_parsed = _safe_date(as_of)
            if as_of_parsed is None:
                return self._err("invalid_date", f"Invalid as_of date '{as_of}'.", as_of=as_of)
            as_of_date = as_of_parsed
        else:
            as_of_date = self._today()
        findings = []
        for lease in sorted(self.config.leases.values(), key=lambda x: x.lease_serial_number):
            if lease_serial_number and lease.lease_serial_number != lease_serial_number:
                continue
            serial = lease.lease_serial_number
            # lease term
            if lease.status in ("terminated",) and any(
                t.lease_id == serial and t.reason == "expiration_no_production"
                for t in self.config.terminations.values()
            ):
                findings.append(self._finding("critical", "lease", serial, "termination_by_expiration",
                                              "2025-12-31", "43 CFR 3103.4",
                                              "Lease terminated — no production in paying quantities"))
            elif lease.status == "terminated":
                findings.append(self._finding("critical", "lease", serial, "termination_by_nonpayment",
                                              lease.primary_term_expiration_date, "43 CFR 3103.2",
                                              "Lease terminated — rental default"))
            # bond sufficiency
            has_bond = self._has_active_bond(lease)
            if lease.active and not has_bond:
                findings.append(self._finding("critical", "lease", serial, "bond_coverage_missing",
                                              self.config.current_time, "43 CFR 3104",
                                              "No active bond; lease issuance and drilling gated"))
            elif lease.active:
                for b in self.config.bonds.values():
                    if (b.bond_id in lease.bond_ids or self._bond_covers(b, lease)) and b.status == "active":
                        if _d(b.expiration_date) <= as_of_date:
                            findings.append(self._finding("warn", "lease", serial, "bond_expired",
                                                          b.expiration_date, "43 CFR 3104",
                                                          f"Bond {b.bond_id} has lapsed"))
            # rentals
            for r in self.config.rentals.values():
                if r.lease_id != serial or r.status == "paid":
                    continue
                if r.status == "termination_risk" or (r.status == "late" and (as_of_date - _d(r.due_date)).days > 90):
                    findings.append(self._finding("critical", "lease", serial,
                                                  f"annual_rental_lease_year_{r.lease_year}",
                                                  r.due_date, "43 CFR 3103.2",
                                                  "Termination risk — rent unpaid past grace"))
                elif r.status == "late":
                    findings.append(self._finding("warn", "lease", serial,
                                                  f"annual_rental_lease_year_{r.lease_year}",
                                                  r.due_date, "43 CFR 3103.2",
                                                  "Late payment penalty; termination risk if unpaid past grace"))
            # royalties
            for ro in self.config.royalties.values():
                if ro.lease_id == serial and ro.status == "late":
                    findings.append(self._finding("warn", "lease", serial,
                                                  f"royalty_{ro.product}_{ro.report_month}",
                                                  ro.due_date, "43 CFR 3162.7",
                                                  "Royalty overdue to ONRR"))
            # production report filing
            if lease.status == "producing":
                cur = self.config.current_time[:7]
                if not self._filed_report(serial, cur):
                    findings.append(self._finding("warn", "lease", serial,
                                                  f"monthly_production_report_{cur}",
                                                  _iso(_report_due(cur)), "43 CFR 3162.7",
                                                  "Monthly production report not yet filed"))
            # APD before spud
            for apd in self.config.apds.values():
                if apd.lease_id == serial and apd.status == "approved" and apd.drill_commence_deadline:
                    spudded = any(w.apd_id == apd.apd_id and w.spud_date for w in self.config.wells.values())
                    if not spudded and as_of_date > _d(apd.drill_commence_deadline):
                        findings.append(self._finding("warn", "lease", serial,
                                                      f"apd_commence_expired_{apd.apd_id}",
                                                      apd.drill_commence_deadline, "43 CFR 3162.7",
                                                      "APD commence window lapsed without spud"))
            # assignment approval
            for a in self.config.assignments.values():
                if a.lease_id == serial and a.status == "filed":
                    recency = (as_of_date - _d(a.filed_date)).days
                    if recency > 30:
                        findings.append(self._finding("warn", "lease", serial,
                                                      f"assignment_pending_{a.assignment_id}",
                                                      a.filed_date, "43 CFR 3106",
                                                      "Filed assignment awaiting BLM approval"))
        findings.sort(key=lambda f: f["subject_id"])
        return {"as_of": _iso(as_of_date), "findings": findings}

    def _finding(self, severity: str, subject_type: str, subject_id: str, obligation: str,
                 due_date: str, citation: str, consequence: str) -> dict:
        return {
            "severity": severity, "subject_type": subject_type, "subject_id": subject_id,
            "obligation": obligation, "due_date": due_date, "citation": citation,
            "consequence": consequence,
        }


TOOL_CLASS = FederalOnshoreOilGasLeaseDesk
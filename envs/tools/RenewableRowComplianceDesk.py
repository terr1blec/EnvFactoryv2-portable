from datetime import date, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool


# ---------- Database Schema ----------

class GranteeProfile(BaseModel):
    """Singleton identity and the single simulated clock."""
    grantee_id: str = Field(default="GR-001", description="The developer's unique identifier.")
    legal_name: str = Field(default="Sierra Dawn Energy", description="Operating legal name.")
    state: str = Field(default="CA", description="Two-letter state code.")
    federal_tax_id: str = Field(default="12-3456789", description="EIN of the developer.")
    contact_email: str = Field(default="ops@sdenergy.example", description="Primary contact email.")
    policy_windows: Dict[str, int] = Field(default={
        "filing_fee_days": 90,
        "construction_start_years": 3,
        "cure_days": 30,
        "monitoring_years": 5,
        "grace_days_before_late": 30,
        "assignment_decision_days": 60,
        "reclamation_years": 2,
        "late_fee_rate": 5,
    }, description="Configured statutory/policy window offsets.")
    today: str = Field(default="2026-04-15", description="Simulated current date (ISO 8601).")


class ReferenceTable(BaseModel):
    """Controlled vocabularies and statutory constants."""
    table: str = Field(..., description="Controlled vocabulary table name.")
    code: str = Field(..., description="Individual code within the table.")
    description: str = Field(..., description="Human-readable meaning.")
    attributes: Dict[str, object] = Field(default={}, description="Key/value attributes.")


class LandParcel(BaseModel):
    """A public-land parcel on which a project sits."""
    parcel_id: str = Field(..., description="Unique parcel identifier.")
    state: str = Field(..., description="Two-letter state code.")
    county: str = Field(..., description="County name.")
    township_range_section: str = Field(..., description="Public-land survey legal description.")
    acres: float = Field(..., ge=0, description="Parcel area in acres.")
    land_status: str = Field(..., description="BLM or mixed.")
    segregated: bool = Field(default=False, description="Whether a segregation/withdrawal classifies the parcel.")
    solar_energy_zone: Optional[str] = Field(default=None, description="SEZ designation if applicable.")
    status: str = Field(default="available", description="available, under_application, granted, or closed.")


class RowApplication(BaseModel):
    """A right-of-way application (BLM Form 2800-18)."""
    application_id: str = Field(..., description="Unique application identifier.")
    project_name: str = Field(..., description="The name of the proposed project.")
    project_type: str = Field(..., description="solar, wind, geothermal, energy_storage, or transmission.")
    capacity_mw: float = Field(..., ge=0, description="Installed capacity in megawatts.")
    description_of_use: str = Field(default="", description="Free-form proposed project description.")
    parcel_ids: List[str] = Field(default=[], description="LandParcel identifiers.")
    plan_of_development: str = Field(default="", description="The 10-year plan of development.")
    filing_date: str = Field(..., description="The date the application was filed (ISO 8601).")
    filing_fee_usd: float = Field(default=14600, ge=0, description="Statutory filing fee amount in USD.")
    filing_fee_paid: bool = Field(default=False, description="Whether the filing fee has been paid.")
    filing_fee_due_date: str = Field(...,
        description="Derived: filing_date + filing_fee_days.")
    status: str = Field(default="pending_fee", description="Application status.")
    competitive: bool = Field(default=False, description="Whether BLM placed the application in a competitive process.")
    offer_expires_on: Optional[str] = Field(default=None, description="Offer expiry date for competitive applications.")
    created_at: str = Field(..., description="Record creation timestamp.")
    updated_at: str = Field(..., description="Record last-updated timestamp.")


class NepaRecord(BaseModel):
    """The BLM's environmental review and decision."""
    nepa_id: str = Field(..., description="Unique NEPA record identifier.")
    application_id: str = Field(..., description="The RowApplication this review pertains to.")
    review_type: str = Field(..., description="categorical_exclusion, environmental_assessment, or environmental_impact_statement.")
    started_at: str = Field(..., description="When the review started.")
    decision_type: str = Field(..., description="decision_record or record_of_decision.")
    decision_date: str = Field(..., description="The date of the NEPA decision.")
    finding: str = Field(..., description="fonsi or roe.")
    status: str = Field(default="decision_issued", description="pending, decision_issued, or rejected.")
    conditions: List[str] = Field(default=[], description="Mitigation measures folded into the grant's stipulations.")


class Stipulation(BaseModel):
    """A grant stipulation."""
    code: str = Field(..., description="Stipulation category code.")
    description: str = Field(..., description="Human-readable description.")
    status: str = Field(default="active", description="active or satisfied.")


class RowGrant(BaseModel):
    """The central aggregate: an issued right-of-way grant."""
    grant_id: str = Field(..., description="Unique grant identifier.")
    grant_number: str = Field(..., description="BLM-formatted grant number.")
    application_id: str = Field(..., description="The RowApplication from which the grant was issued.")
    project_name: str = Field(..., description="The project's name.")
    project_type: str = Field(..., description="solar, wind, geothermal, energy_storage, or transmission.")
    capacity_mw: float = Field(..., ge=0, description="Installed capacity in megawatts.")
    parcel_ids: List[str] = Field(default=[], description="LandParcel identifiers.")
    effective_date: str = Field(..., description="The date the grant takes effect (ISO 8601).")
    term_years: int = Field(default=30, ge=1, description="Grant term in years.")
    expiration_date: str = Field(..., description="Derived: effective_date + term_years - 1 day.")
    stipulations: List[Stipulation] = Field(default=[], description="Grant stipulations.")
    annual_capacity_rent_usd: float = Field(default=0, ge=0, description="Capacity rent = capacity x per-MW rate.")
    minimum_annual_rent_usd: float = Field(default=2500, ge=0, description="Minimum annual rent.")
    annual_rent_usd: float = Field(default=0, ge=0, description="Annual rent = max(capacity rent, minimum).")
    bond_required_usd: float = Field(default=0, ge=0, description="Required financial assurance before construction.")
    bond_placed: bool = Field(default=False, description="Whether a construction bond is in force.")
    construction_started: bool = Field(default=False, description="Whether construction_start has been recorded.")
    construction_start_deadline: str = Field(...,
        description="Derived: effective_date + construction_start_years.")
    commercial_operation_date: Optional[str] = Field(default=None, description="When commercial operation began.")
    status: str = Field(default="bond_pending", description="Grant status.")
    termination_risk: bool = Field(default=False, description="Whether termination risk is flagged.")
    created_at: str = Field(..., description="Record creation timestamp.")
    updated_at: str = Field(..., description="Record last-updated timestamp.")


class RentalObligation(BaseModel):
    """Per-grant annual rent duty."""
    rental_id: str = Field(..., description="Unique rental obligation identifier.")
    grant_id: str = Field(..., description="The RowGrant this rent is for.")
    rental_year: int = Field(..., ge=1, description="The rental year (1-based).")
    amount_usd: float = Field(..., ge=0, description="The annual rent amount due.")
    billing_date: str = Field(..., description="The anniversary billing date (advance payment).")
    due_date: str = Field(..., description="Equal to billing_date.")
    late_fee_usd: float = Field(default=0, ge=0, description="Computed late fee after the grace window.")
    paid_date: Optional[str] = Field(default=None, description="The date the obligation was paid.")
    receipt_ref: Optional[str] = Field(default=None, description="Payment receipt reference.")
    status: str = Field(default="open", description="open, over_due, late, or paid.")
    grace_days_before_late: int = Field(default=30, ge=0, description="Grace window before the obligation becomes late.")


class Bond(BaseModel):
    """Financial assurance for construction and reclamation."""
    bond_id: str = Field(..., description="Unique bond identifier.")
    grant_id: str = Field(..., description="The RowGrant this bond guarantees.")
    bond_type: str = Field(..., description="construction, reclamation, or commercial.")
    amount_usd: float = Field(..., ge=0, description="Bond amount in USD.")
    surety: str = Field(..., description="The surety provider.")
    effective_date: str = Field(..., description="When the bond takes effect.")
    expiration_date: Optional[str] = Field(default=None, description="When the bond expires.")
    status: str = Field(default="placed", description="required, placed, in_force, released, or defaulted.")
    release_date: Optional[str] = Field(default=None, description="When the bond was released.")


class ConstructionMilestone(BaseModel):
    """A construction/project milestone gate."""
    milestone_id: str = Field(..., description="Unique milestone identifier.")
    grant_id: str = Field(..., description="The RowGrant this milestone belongs to.")
    milestone_type: str = Field(..., description="construction_start, foundation, racking, module_installation, zero_energy_interconnection, commercial_operation.")
    scheduled_date: str = Field(..., description="The planned completion date.")
    completed_date: Optional[str] = Field(default=None, description="The actual completion date.")
    status: str = Field(default="scheduled", description="scheduled, completed, missed, or waived.")


class ComplianceInspection(BaseModel):
    """A BLM inspection of the project."""
    inspection_id: str = Field(..., description="Unique inspection identifier.")
    grant_id: str = Field(..., description="The RowGrant inspected.")
    inspection_date: str = Field(..., description="The date of the inspection.")
    inspector: str = Field(default="BLM Field Office", description="The inspector's identity.")
    finding: str = Field(..., description="compliant, minor_violation, or serious_violation.")
    notes: str = Field(default="", description="Free-form inspection notes.")
    status: str = Field(default="completed", description="scheduled or completed.")


class NoncomplianceNotice(BaseModel):
    """Written notice of noncompliance with a cure deadline."""
    notice_id: str = Field(..., description="Unique notice identifier.")
    grant_id: str = Field(..., description="The RowGrant this notice applies to.")
    issued_date: str = Field(..., description="The date the notice was issued.")
    grounds: List[str] = Field(default=[], description="Reasons for the noncompliance.")
    cure_deadline: str = Field(..., description="Derived: issued_date + cure_days.")
    cure_required: str = Field(default="", description="The cure action required.")
    status: str = Field(default="issued", description="issued, cured, or escalated_to_suspension.")
    resolved_date: Optional[str] = Field(default=None, description="The date the notice was resolved.")
    remediation_notes: Optional[str] = Field(default=None, description="Remediation notes.")


class Assignment(BaseModel):
    """Consent-based transfer of the grant."""
    assignment_id: str = Field(..., description="Unique assignment identifier.")
    grant_id: str = Field(..., description="The RowGrant being assigned.")
    transferor_id: str = Field(..., description="The current grantee_id.")
    transferee_id: str = Field(..., description="The proposed new grantee_id.")
    filed_date: str = Field(..., description="When the assignment was filed.")
    consent_status: str = Field(default="pending", description="pending, approved, denied, or void.")
    decision_date: Optional[str] = Field(default=None, description="The date of the BLM consent decision.")
    effective_date: Optional[str] = Field(default=None, description="The date the assignment takes effect.")


class Relinquishment(BaseModel):
    """Voluntary surrender of the grant."""
    relinquishment_id: str = Field(..., description="Unique relinquishment identifier.")
    grant_id: str = Field(..., description="The RowGrant being relinquished.")
    filed_date: str = Field(..., description="When the relinquishment was filed.")
    acceptance_date: Optional[str] = Field(default=None, description="When BLM accepted.")
    outstanding_obligations: bool = Field(default=False, description="Whether rent/bond remain outstanding.")
    status: str = Field(default="filed", description="filed, accepted, or withdrawn.")


class TerminationRecord(BaseModel):
    """Loss of the grant by BLM termination."""
    termination_id: str = Field(..., description="Unique termination identifier.")
    grant_id: str = Field(..., description="The RowGrant being terminated.")
    reason: str = Field(..., description="noncompliance, non_use, or expiry.")
    notice_date: str = Field(..., description="When the termination was noticed.")
    termination_date: str = Field(..., description="The actual termination date.")
    status: str = Field(default="terminated", description="proposed or terminated.")


class ReclamationPlan(BaseModel):
    """Decommissioning and reclamation obligations on an ended grant."""
    plan_id: str = Field(..., description="Unique reclamation plan identifier.")
    grant_id: str = Field(..., description="The RowGrant being reclaimed.")
    decommission_date: Optional[str] = Field(default=None, description="When decommissioning/reclamation began.")
    reclamation_due_date: Optional[str] = Field(default=None, description="The date by which reclamation must be complete.")
    status: str = Field(default="not_started", description="not_started, reclaiming, or reclaimed.")
    monitoring_id: Optional[str] = Field(default=None, description="The ReclamationMonitoring id, once open.")


class ReclamationMonitoring(BaseModel):
    """Post-reclamation monitoring period before bond release."""
    monitoring_id: str = Field(..., description="Unique monitoring record identifier.")
    plan_id: str = Field(..., description="The ReclamationPlan being monitored.")
    monitoring_start_date: str = Field(..., description="When monitoring began.")
    monitoring_end_date: str = Field(..., description="Derived: start + monitoring_years.")
    annual_reports: int = Field(default=0, ge=0, description="Number of annual reports filed.")
    success_criteria_met: bool = Field(default=False, description="Whether success criteria have been met.")
    status: str = Field(default="ongoing", description="ongoing or complete.")


class GrantEvent(BaseModel):
    """Append-only audit ledger."""
    event_id: str = Field(..., description="Unique event identifier.")
    kind: str = Field(..., description="The event kind.")
    subject_type: str = Field(..., description="The record type the event belongs to.")
    subject_id: str = Field(..., description="The subject record's id.")
    created_at: str = Field(..., description="The timestamp of the event.")
    payload: Dict[str, object] = Field(default={}, description="Event-specific payload.")


# ---------- Main Model ----------

PROJECT_TYPE_ORDER = {
    "construction_start": 1, "foundation": 2, "racking": 3,
    "module_installation": 4, "zero_energy_interconnection": 5, "commercial_operation": 6,
}
RENT_RATES = {
    "solar": 3520.0, "wind": 3000.0, "geothermal": 2800.0,
    "energy_storage": 2500.0, "transmission": 2200.0,
}
MINIMUM_ANNUAL_RENT = 2500.0
FILING_FEE = 14600.0


class RowComplianceDesk(BaseModel):
    """Top-level model holding the full right-of-way compliance state."""
    current_time: str = Field(default="2026-04-15T09:00:00Z", description="Current time as ISO-8601 string.")
    profile: GranteeProfile = Field(default=GranteeProfile(), description="The grantee identity and clock.")
    reference_tables: Dict[str, Dict[str, ReferenceTable]] = Field(
        default={}, description="ReferenceTable records keyed by table then code.")
    parcels: Dict[str, LandParcel] = Field(default={}, description="Land parcels keyed by parcel_id.")
    applications: Dict[str, RowApplication] = Field(default={}, description="Applications keyed by application_id.")
    nepa_records: Dict[str, NepaRecord] = Field(default={}, description="NEPA records keyed by nepa_id.")
    grants: Dict[str, RowGrant] = Field(default={}, description="Grants keyed by grant_id.")
    rentals: Dict[str, RentalObligation] = Field(default={}, description="Rental obligations keyed by rental_id.")
    bonds: Dict[str, Bond] = Field(default={}, description="Bonds keyed by bond_id.")
    milestones: Dict[str, ConstructionMilestone] = Field(default={}, description="Milestones keyed by milestone_id.")
    inspections: Dict[str, ComplianceInspection] = Field(default={}, description="Inspections keyed by inspection_id.")
    noncompliance_notices: Dict[str, NoncomplianceNotice] = Field(default={}, description="Notices keyed by notice_id.")
    assignments: Dict[str, Assignment] = Field(default={}, description="Assignments keyed by assignment_id.")
    relinquishments: Dict[str, Relinquishment] = Field(default={}, description="Relinquishments keyed by relinquishment_id.")
    terminations: Dict[str, TerminationRecord] = Field(default={}, description="Terminations keyed by termination_id.")
    reclamation_plans: Dict[str, ReclamationPlan] = Field(default={}, description="Reclamation plans keyed by plan_id.")
    reclamation_monitoring: Dict[str, ReclamationMonitoring] = Field(default={}, description="Monitoring records keyed by monitoring_id.")
    events: Dict[str, GrantEvent] = Field(default={}, description="Audit ledger keyed by event_id.")
    app_seq: int = Field(default=0, description="Application ID counter.")
    grant_seq: int = Field(default=0, description="Grant ID counter.")
    rental_seq: int = Field(default=0, description="Rental ID counter.")
    bond_seq: int = Field(default=0, description="Bond ID counter.")
    milestone_seq: int = Field(default=0, description="Milestone ID counter.")
    inspection_seq: int = Field(default=0, description="Inspection ID counter.")
    notice_seq: int = Field(default=0, description="Notice ID counter.")
    assignment_seq: int = Field(default=0, description="Assignment ID counter.")
    relinquishment_seq: int = Field(default=0, description="Relinquishment ID counter.")
    termination_seq: int = Field(default=0, description="Termination ID counter.")
    plan_seq: int = Field(default=0, description="Reclamation plan ID counter.")
    monitoring_seq: int = Field(default=0, description="Monitoring ID counter.")
    event_seq: int = Field(default=0, description="Event ID counter.")
    nepa_seq: int = Field(default=0, description="NEPA ID counter.")
    receipt_seq: int = Field(default=0, description="Receipt reference counter.")

    @field_validator("current_time")
    @classmethod
    def _validate_time(cls, v: str) -> str:
        return v


DATABASE_SCHEMA = [
    GranteeProfile, ReferenceTable, LandParcel, RowApplication, NepaRecord, Stipulation,
    RowGrant, RentalObligation, Bond, ConstructionMilestone, ComplianceInspection,
    NoncomplianceNotice, Assignment, Relinquishment, TerminationRecord, ReclamationPlan,
    ReclamationMonitoring, GrantEvent, RowComplianceDesk,
]

AUTHORING_POLICY = {
    "seed": ["/profile", "/parcels", "/reference_tables"],
    "advance": ["/current_time"],
    "protected": ["/profile/grantee_id"],
    "collections": {
        "/applications": {"key": "application_id"},
        "/grants": {"key": "grant_id", "counter": "/grant_seq"},
        "/rentals": {"key": "rental_id"},
        "/bonds": {"key": "bond_id"},
        "/milestones": {"key": "milestone_id"},
        "/inspections": {"key": "inspection_id"},
        "/noncompliance_notices": {"key": "notice_id"},
        "/assignments": {"key": "assignment_id"},
        "/relinquishments": {"key": "relinquishment_id"},
        "/terminations": {"key": "termination_id"},
        "/reclamation_plans": {"key": "plan_id"},
        "/reclamation_monitoring": {"key": "monitoring_id"},
        "/nepa_records": {"key": "nepa_id"},
        "/events": {"key": "event_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate seed/advance authoring domain invariants."""
    if mode == "seed":
        # Reference rent rates must cover all project types with correct constants.
        rt = after.get("reference_tables", {})
        crent = rt.get("capacity_rent_rates", {})
        for pt, rate in RENT_RATES.items():
            if pt not in crent:
                raise ValueError(f"capacity_rent_rates missing project type {pt!r}")
            attrs = crent[pt].get("attributes", {})
            if float(attrs.get("per_mw_annual_rent_usd")) != rate:
                raise ValueError(
                    f"capacity_rent_rates[{pt}].per_mw_annual_rent_usd must be {rate:g}, "
                    f"not {attrs.get('per_mw_annual_rent_usd')!r}")
        # Parcel ids unique and legal.
        parcels = after.get("parcels", {})
        statuses = {"available", "under_application", "granted", "closed"}
        for pid, p in parcels.items():
            if p["parcel_id"] != pid:
                raise ValueError(f"parcel {pid} stored under mismatched key {p['parcel_id']!r}")
            if p.get("status") not in statuses:
                raise ValueError(f"parcel {pid} has invalid status {p.get('status')!r}")
    if mode == "advance":
        # Clock advance may not go backwards.
        def _d(s: str):
            return date.fromisoformat(s[:10])
        before_today = before.get("profile", {}).get("today")
        after_today = after.get("profile", {}).get("today")
        if before_today and after_today and _d(after_today) < _d(before_today):
            raise ValueError(f"today must not move backwards: {before_today} -> {after_today}")


# ---------- Environment Class ----------

class RenewableRowComplianceDesk:
    """A renewable-energy developer's right-of-way grant compliance desk."""

    def __init__(self, config: dict):
        self.config = RowComplianceDesk(**config)
        if not self.config.reference_tables:
            self._seed_reference_tables()
            self._seed_parcels()

    # ---- helpers ----

    def _seed_reference_tables(self):
        tables = {
            "project_types": {pt: f"Per-MW annual rent for {pt}" for pt in RENT_RATES},
            "grant_statuses": ["issued", "bond_pending", "under_construction", "in_operation", "suspended", "terminated", "relinquished"],
            "application_statuses": ["draft", "submitted", "pending_fee", "fee_paid", "under_review", "competitive_offer", "accepted", "rejected", "withdrawn", "granted"],
            "milestone_types": list(PROJECT_TYPE_ORDER),
            "bond_types": ["construction", "reclamation", "commercial"],
            "stipulation_categories": ["DESIGN", "CULTURAL", "WILDLIFE", "WATER", "FIRE", "TRANSPORT", "HAZMAT", "RECLAMATION", "PUBLIC_ACCESS", "NOISE"],
            "noncompliance_types": ["untimely_rent", "unpermitted_construction", "bond_lapse", "vegetation_mortality", "cultural_disturbance", "water_violation", "public_access_denied", "missing_report"],
            "inspection_findings": ["compliant", "minor_violation", "serious_violation"],
        }
        data = {}
        for tname, entries in tables.items():
            data[tname] = {}
            if isinstance(entries, dict):
                for code, desc in entries.items():
                    data[tname][code] = ReferenceTable(table=tname, code=code, description=desc)
            else:
                for code in entries:
                    data[tname][code] = ReferenceTable(table=tname, code=code, description=code.replace("_", " "))
        # capacity_rent_rates
        data["capacity_rent_rates"] = {}
        for pt, rate in RENT_RATES.items():
            data["capacity_rent_rates"][pt] = ReferenceTable(
                table="capacity_rent_rates", code=pt, description=f"Per-MW annual rent for {pt}",
                attributes={"per_mw_annual_rent_usd": rate, "minimum_annual_rent_usd": MINIMUM_ANNUAL_RENT})
        # fee_constants
        data["fee_constants"] = {}
        for code, val, desc in [
            ("filing_fee_usd", FILING_FEE, "Statutory filing fee"),
            ("filing_fee_days", 90, "Days to pay filing fee"),
            ("construction_start_years", 3, "Years to begin construction"),
            ("cure_days", 30, "Days to cure noncompliance"),
            ("assignment_decision_days", 60, "Days for consent decision"),
            ("monitoring_years", 5, "Years of reclamation monitoring"),
            ("grace_days_before_late", 30, "Grace days before rent late"),
        ]:
            data["fee_constants"][code] = ReferenceTable(
                table="fee_constants", code=code, description=desc, attributes={"value": val})
        self.config.reference_tables = data

    def _seed_parcels(self):
        parcels = [
            ("CA-PARCEL-221", "CA", "San Bernardino", "T9N R5E S12", 1280.0, "BLM", "SEZ-05"),
            ("CA-PARCEL-223", "CA", "San Bernardino", "T9N R5E S14", 960.0, "BLM", "SEZ-05"),
            ("NV-PARCEL-331", "NV", "Nye", "T14S R48E S4", 2048.0, "BLM", None),
            ("NV-PARCEL-333", "NV", "Nye", "T14S R49E S9", 1536.0, "mixed", None),
            ("AZ-PARCEL-441", "AZ", "La Paz", "T6N R16W S21", 1120.0, "BLM", "SEZ-11"),
            ("NM-PARCEL-551", "NM", "Dona Ana", "T24S R1E S8", 880.0, "BLM", None),
        ]
        for pid, st, county, tns, acres, ls, sez in parcels:
            self.config.parcels[pid] = LandParcel(
                parcel_id=pid, state=st, county=county, township_range_section=tns,
                acres=acres, land_status=ls, solar_energy_zone=sez)

    def _d(self, s: str) -> date:
        return date.fromisoformat(s[:10])

    def _today(self) -> date:
        p = self.config.profile
        if p.today:
            return self._d(p.today)
        return self._d(self.config.current_time)

    def _now_ts(self) -> str:
        return self.config.current_time

    def _fwd(self, d: date, years: int) -> date:
        try:
            return d.replace(year=d.year + years)
        except ValueError:
            return d.replace(year=d.year + years, day=28)

    def _add_days(self, d: date, days: int) -> date:
        return d + timedelta(days=days)

    def _next_id(self, attr: str, prefix: str, year: int, width: int = 4) -> str:
        while True:
            seq = getattr(self.config, attr) + 1
            setattr(self.config, attr, seq)
            candidate = f"{prefix}{year}-{seq:0{width}d}"
            if not self._id_taken(candidate):
                return candidate

    def _id_taken(self, candidate: str) -> bool:
        for c in (self.config.applications, self.config.grants, self.config.rentals,
                  self.config.bonds, self.config.milestones, self.config.inspections,
                  self.config.noncompliance_notices, self.config.assignments,
                  self.config.relinquishments, self.config.terminations,
                  self.config.reclamation_plans, self.config.reclamation_monitoring,
                  self.config.events, self.config.nepa_records):
            if candidate in c:
                return True
        return False

    def _event(self, kind: str, subject_type: str, subject_id: str, payload: dict):
        eid = self._next_id("event_seq", "EVT-", self._today().year, 5)
        self.config.events[eid] = GrantEvent(
            event_id=eid, kind=kind, subject_type=subject_type, subject_id=subject_id,
            created_at=self._now_ts(), payload=payload)

    def _error(self, code: str, message: str, details: dict = None) -> dict:
        d = {"code": code, "message": message}
        if details:
            d["details"] = details
        return {"error": d}

    def _get_grant(self, grant_id: str):
        return self.config.grants.get(grant_id)

    def _get_app(self, app_id: str):
        return self.config.applications.get(app_id)

    def _next_rental_obligation(self, grant: RowGrant, rental_year: int) -> RentalObligation:
        # already exists? refresh an unpaid obligation's amount to the grant's
        # current annual_rent_usd so the posted invoice agrees with BLM.
        for r in self.config.rentals.values():
            if r.grant_id == grant.grant_id and r.rental_year == rental_year:
                if r.status != "paid" and abs(r.amount_usd - grant.annual_rent_usd) > 0.01:
                    r.amount_usd = grant.annual_rent_usd
                return r
        billing = self._fwd(self._d(grant.effective_date), rental_year - 1)
        rid = self._next_id("rental_seq", "RNT-", billing.year, 4)
        oblig = RentalObligation(
            rental_id=rid, grant_id=grant.grant_id, rental_year=rental_year,
            amount_usd=grant.annual_rent_usd, billing_date=billing.isoformat(),
            due_date=billing.isoformat(), grace_days_before_late=self._get_policy("grace_days_before_late", 30))
        self.config.rentals[rid] = oblig
        self._event("rental_obligation_created", "RowGrant", grant.grant_id,
                    {"rental_id": rid, "rental_year": rental_year, "amount_usd": grant.annual_rent_usd})
        return oblig

    def _get_policy(self, key: str, default) -> int:
        return self.config.profile.policy_windows.get(key, default)

    def _next_open_rental(self, grant_id: str) -> Optional[RentalObligation]:
        opens = [r for r in self.config.rentals.values()
                 if r.grant_id == grant_id and r.status != "paid"]
        if not opens:
            return None
        opens.sort(key=lambda r: (r.rental_year, r.billing_date))
        return opens[0]

    def _rent_status_today(self, oblig: RentalObligation, today: date) -> str:
        if oblig.status == "paid":
            return "paid"
        grace = oblig.grace_days_before_late
        due = self._d(oblig.due_date)
        if today > self._add_days(due, grace):
            return "late"
        if today > due:
            return "over_due"
        return "open"

    @staticmethod
    def _stable_hash(s: str) -> int:
        """Deterministic hash for deadline IDs (no builtin hash())."""
        h = 5381
        for ch in s:
            h = ((h * 33) + ord(ch)) & 0xFFFFFFFF
        return h

    def _rent_deadline(self, oblig: RentalObligation) -> dict:
        today = self._today()
        due = self._d(oblig.due_date)
        days = (due - today).days
        st = self._rent_status_today(oblig, today)
        return {
            "deadline_id": f"DL-{due.year}-{self._stable_hash(oblig.rental_id)%10000:04d}",
            "kind": "rent", "subject_type": "RowGrant", "subject_id": oblig.grant_id,
            "obligation": "Annual rent due",
            "regulation": "43 CFR 2885.16",
            "basis_date": oblig.billing_date, "due_date": oblig.due_date,
            "days_remaining": days, "status": "open" if st in ("open", "over_due", "late") else "paid",
            "consequence": "Non-payment escalates to suspension/termination (43 CFR 2887.10/.11)",
        }

    def _deadlines_for_grant(self, grant_id: str) -> List[dict]:
        result = []
        today = self._today()
        grant = self.config.grants.get(grant_id)
        if grant is None:
            return result
        # rent
        for r in self.config.rentals.values():
            if r.grant_id == grant_id and r.status != "paid":
                result.append(self._rent_deadline(r))
        # construction start
        if grant.status in ("bond_pending", "under_construction") and not grant.commercial_operation_date:
            csd = self._d(grant.construction_start_deadline)
            days = (csd - today).days
            result.append({
                "deadline_id": f"DL-CS-{csd.year}-{self._stable_hash(grant.grant_id + 'cs')%10000:04d}",
                "kind": "construction_start", "subject_type": "RowGrant", "subject_id": grant_id,
                "obligation": "Construction must begin within term",
                "regulation": "43 CFR 2887.11",
                "basis_date": grant.effective_date, "due_date": grant.construction_start_deadline,
                "days_remaining": days, "status": "overdue" if days < 0 else ("at_risk" if days <= 365 else "open"),
                "consequence": "BLM may terminate for non-use",
            })
        # noncompliance notices
        for n in self.config.noncompliance_notices.values():
            if n.grant_id == grant_id and n.status == "issued":
                cd = self._d(n.cure_deadline)
                days = (cd - today).days
                result.append({
                    "deadline_id": f"DL-NC-{cd.year}-{self._stable_hash(n.notice_id)%10000:04d}",
                    "kind": "cure", "subject_type": "NoncomplianceNotice", "subject_id": n.notice_id,
                    "obligation": "Cure noncompliance", "regulation": "43 CFR 2887.10",
                    "basis_date": n.issued_date, "due_date": n.cure_deadline,
                    "days_remaining": days, "status": "overdue" if days < 0 else "open",
                    "consequence": "Escalation to suspension, then termination",
                })
        # reclamation
        for p in self.config.reclamation_plans.values():
            if p.grant_id == grant_id and p.reclamation_due_date and p.status == "reclaiming":
                rd = self._d(p.reclamation_due_date)
                days = (rd - today).days
                result.append({
                    "deadline_id": f"DL-RC-{rd.year}-{self._stable_hash(p.plan_id)%10000:04d}",
                    "kind": "reclamation", "subject_type": "ReclamationPlan", "subject_id": p.plan_id,
                    "obligation": "Reclamation due", "regulation": "43 CFR 2886.22",
                    "basis_date": p.decommission_date, "due_date": p.reclamation_due_date,
                    "days_remaining": days, "status": "overdue" if days < 0 else ("at_risk" if days <= 365 else "open"),
                    "consequence": "Bond may be forfeited",
                })
        # monitoring
        for m in self.config.reclamation_monitoring.values():
            plan = self.config.reclamation_plans.get(m.plan_id)
            if plan and plan.grant_id == grant_id and m.status == "ongoing":
                md = self._d(m.monitoring_end_date)
                days = (md - today).days
                result.append({
                    "deadline_id": f"DL-MN-{md.year}-{self._stable_hash(m.monitoring_id)%10000:04d}",
                    "kind": "monitoring", "subject_type": "ReclamationMonitoring", "subject_id": m.monitoring_id,
                    "obligation": "Monitoring window", "regulation": "43 CFR 2886.30",
                    "basis_date": m.monitoring_start_date, "due_date": m.monitoring_end_date,
                    "days_remaining": days, "status": "open",
                    "consequence": "Bond release held until monitoring complete",
                })
        result.sort(key=lambda x: x["days_remaining"])
        return result

    def _next_deadline_for_grant(self, grant_id: str):
        ds = self._deadlines_for_grant(grant_id)
        active = [d for d in ds if d["days_remaining"] >= 0 and d["status"] != "overdue"]
        if active:
            return active[0]
        overdue = [d for d in ds if d["days_remaining"] < 0 or d["status"] == "overdue"]
        if overdue:
            return overdue[0]
        return None

    # ---- tools ----

    @tool
    def get_grantee_profile(self) -> dict:
        """Read the grantee identity, policy windows, and simulated clock (today).

        Returns:
            The full GranteeProfile including today and policy windows.
        """
        p = self.config.profile
        return {
            "grantee_id": p.grantee_id, "legal_name": p.legal_name, "state": p.state,
            "federal_tax_id": p.federal_tax_id, "contact_email": p.contact_email,
            "policy_windows": dict(p.policy_windows), "today": p.today,
        }

    @tool
    def get_reference_data(self, table: Optional[str] = None, query: Optional[str] = None,
                           limit: int = 50) -> dict:
        """Return a controlled vocabulary or constants table.

        Args:
            table: Reference table name.
            query: Optional substring filter on code or description.
            limit: Maximum records to return.

        Returns:
            Matching reference records.
        """
        rows = []
        if table:
            t = self.config.reference_tables.get(table)
            if t is None:
                valid_tables = sorted(self.config.reference_tables.keys())
                return self._error(
                    "invalid_table",
                    "Unknown table. Valid tables: " + ", ".join(valid_tables) + ".",
                    {"table": table, "valid_tables": valid_tables})
            rows = [r for r in t.values()]
        else:
            rows = [r for t in self.config.reference_tables.values() for r in t.values()]
        if query:
            q = query.lower()
            rows = [r for r in rows if q in r.code.lower() or q in r.description.lower()]
        rows.sort(key=lambda r: (r.table, r.code))
        data = [r.model_dump() for r in rows[:limit]]
        return {"data": data, "pagination": {"total": len(rows)}}

    @tool
    def search_land_parcels(self, state: Optional[str] = None, solar_energy_zone: Optional[str] = None,
                            status: Optional[str] = None, limit: int = 25) -> dict:
        """Discover qualifying public-land parcels.

        Args:
            state: Two-letter state code filter.
            solar_energy_zone: SEZ designation filter.
            status: Parcel status filter.
            limit: Maximum parcels to return.

        Returns:
            Matching parcels.
        """
        if state and (len(state) != 2 or not state.isalpha()):
            return self._error("invalid_state", "Invalid state code.", {"state": state})
        if status and status not in ("available", "under_application", "granted", "closed"):
            return self._error("invalid_status", "Unknown parcel status.", {"status": status})
        rows = []
        for p in self.config.parcels.values():
            if state and p.state != state:
                continue
            if solar_energy_zone and p.solar_energy_zone != solar_energy_zone:
                continue
            if status and p.status != status:
                continue
            rows.append(p)
        rows.sort(key=lambda p: p.parcel_id)
        data = [p.model_dump() for p in rows[:limit]]
        return {"data": data, "pagination": {"total": len(rows)}}

    @tool
    def create_row_application(self, project_name: str, project_type: str, capacity_mw: float,
                               description_of_use: Optional[str] = "", parcel_ids: Optional[list] = None,
                               plan_of_development: Optional[str] = "",
                               filing_date: Optional[str] = None) -> dict:
        """File a right-of-way application (BLM Form 2800-18).

        Args:
            project_name: The proposed project's name.
            project_type: solar, wind, geothermal, energy_storage, or transmission.
            capacity_mw: Installed capacity in megawatts.
            description_of_use: Proposed project description.
            parcel_ids: LandParcel identifiers to attach.
            plan_of_development: The 10-year plan of development.
            filing_date: Filing date (ISO 8601); defaults to today.

        Returns:
            The created RowApplication.
        """
        if project_type not in RENT_RATES:
            return self._error("invalid_project_type", "Unknown project type.",
                               {"project_types": sorted(RENT_RATES)})
        if capacity_mw is None or capacity_mw < 0:
            return self._error("invalid_request", "capacity_mw must be non-negative.")
        parcels = parcel_ids or []
        if not parcels:
            return self._error("invalid_parcel", "At least one parcel is required.")
        today = self._today()
        if filing_date:
            try:
                self._d(filing_date)
            except ValueError:
                return self._error("invalid_date", "filing_date is not a valid date.")
        fd = self._d(filing_date) if filing_date else today
        for pid in parcels:
            p = self.config.parcels.get(pid)
            if p is None:
                return self._error("invalid_parcel", "One or more parcels do not exist or are not available.",
                                   {"parcel_ids": parcels})
            if p.status == "under_application":
                return self._error("parcel_under_application",
                                   f"Parcel {pid} is already under another application.")
            if p.status == "granted":
                return self._error("invalid_parcel", f"Parcel {pid} is already granted.")
            if p.status == "closed":
                return self._error("invalid_parcel", f"Parcel {pid} is closed.")
        # allocate & validate all before first write
        for pid in parcels:
            self.config.parcels[pid].status = "under_application"
        fee_days = self._get_policy("filing_fee_days", 90)
        due = self._add_days(fd, fee_days)
        app_id = self._next_id("app_seq", "ROW-APP-", fd.year, 5)
        ts = self._now_ts()
        app = RowApplication(
            application_id=app_id, project_name=project_name, project_type=project_type,
            capacity_mw=capacity_mw, description_of_use=description_of_use,
            parcel_ids=parcels, plan_of_development=plan_of_development,
            filing_date=fd.isoformat(), filing_fee_usd=FILING_FEE,
            filing_fee_due_date=due.isoformat(), status="pending_fee",
            created_at=ts, updated_at=ts)
        self.config.applications[app_id] = app
        self._event("application_created", "RowApplication", app_id,
                    {"project_name": project_name, "project_type": project_type})
        return app.model_dump()

    @tool
    def get_row_application(self, application_id: str) -> dict:
        """Read one application aggregate.

        Args:
            application_id: The application identifier.

        Returns:
            The full RowApplication.
        """
        app = self._get_app(application_id)
        if app is None:
            return self._error("not_found", "Application not found.", {"application_id": application_id})
        return app.model_dump()

    @tool
    def list_row_applications(self, status: Optional[str] = None, project_type: Optional[str] = None,
                              fee_overdue_only: bool = False, limit: int = 25) -> dict:
        """List/filter the portfolio of applications.

        Args:
            status: Filter by application status.
            project_type: Filter by project type.
            fee_overdue_only: Filter to applications with an overdue filing fee.
            limit: Maximum applications to return.

        Returns:
            Matching applications.
        """
        valid = {"draft", "submitted", "pending_fee", "fee_paid", "under_review", "competitive_offer",
                 "accepted", "rejected", "withdrawn", "granted"}
        if status and status not in valid:
            return self._error("invalid_status", "Unknown application status.", {"status": status})
        today = self._today()
        rows = []
        for app in self.config.applications.values():
            if status and app.status != status:
                continue
            if project_type and app.project_type != project_type:
                continue
            if fee_overdue_only:
                if app.status != "pending_fee":
                    continue
                if self._d(app.filing_fee_due_date) >= today:
                    continue
            rows.append(app)
        rows.sort(key=lambda a: a.application_id)
        data = [{
            "application_id": a.application_id, "project_name": a.project_name,
            "project_type": a.project_type, "capacity_mw": a.capacity_mw,
            "status": a.status, "filing_fee_due_date": a.filing_fee_due_date,
            "filing_fee_paid": a.filing_fee_paid,
        } for a in rows[:limit]]
        return {"data": data, "pagination": {"total": len(rows)}}

    @tool
    def process_overdue_filing_fees(self, as_of_date: Optional[str] = None) -> dict:
        """Lapse applications with an overdue filing fee (past filing_fee_due_date) to withdrawn.

        Args:
            as_of_date: The date to evaluate against; defaults to today.

        Returns:
            The application ids lapsed to withdrawn.
        """
        if as_of_date:
            try:
                self._d(as_of_date)
            except ValueError:
                return self._error("invalid_date", "as_of_date is not a valid date.")
        today = self._d(as_of_date) if as_of_date else self._today()
        lapsed = []
        for app in self.config.applications.values():
            if app.status == "pending_fee" and self._d(app.filing_fee_due_date) < today:
                app.status = "withdrawn"
                app.updated_at = self._now_ts()
                self._release_parcels(app.parcel_ids)
                lapsed.append(app.application_id)
        for aid in lapsed:
            self._event("application_withdrawn", "RowApplication", aid, {"reason": "filing_fee_overdue"})
        return {"lapsed_application_ids": lapsed, "count": len(lapsed)}

    @tool
    def pay_filing_fee(self, application_id: str, amount_usd: float) -> dict:
        """Pay the filing fee, advancing the application to fee_paid.

        Args:
            application_id: The application identifier.
            amount_usd: The payment amount; must equal the filing fee.

        Returns:
            The updated application.
        """
        app = self._get_app(application_id)
        if app is None:
            return self._error("not_found", "Application not found.", {"application_id": application_id})
        if app.status != "pending_fee":
            return self._error("fee_not_due", "The filing fee is not currently due for this application.",
                               {"application_id": application_id, "status": app.status})
        if float(amount_usd) != app.filing_fee_usd:
            return self._error("amount_mismatch", "Payment amount must equal the filing fee.",
                               {"expected": app.filing_fee_usd, "received": amount_usd})
        app.filing_fee_paid = True
        app.status = "fee_paid"
        app.updated_at = self._now_ts()
        self._event("fee_paid", "RowApplication", application_id, {"amount_usd": amount_usd})
        return app.model_dump()

    @tool
    def record_blm_screening(self, application_id: str, outcome: str,
                             offer_expires_on: Optional[str] = None, notes: Optional[str] = None) -> dict:
        """Record the BLM's screening outcome.

        Args:
            application_id: The application identifier.
            outcome: standard, competitive, or rejected.
            offer_expires_on: Offer expiry date for competitive outcome.
            notes: Screening notes.

        Returns:
            The updated application.
        """
        app = self._get_app(application_id)
        if app is None:
            return self._error("not_found", "Application not found.", {"application_id": application_id})
        if app.status != "fee_paid":
            return self._error("wrong_status", "Screening can only be recorded on a fee_paid application.",
                               {"application_id": application_id, "current_status": app.status})
        if outcome not in ("standard", "competitive", "rejected"):
            return self._error("invalid_outcome", "outcome must be standard, competitive, or rejected.",
                               {"outcome": outcome})
        if outcome == "competitive":
            if not offer_expires_on:
                return self._error("invalid_request", "offer_expires_on is required for competitive screening.")
            try:
                self._d(offer_expires_on)
            except ValueError:
                return self._error("invalid_date", "offer_expires_on is not a valid date.")
            app.status = "competitive_offer"
            app.competitive = True
            app.offer_expires_on = offer_expires_on
        elif outcome == "standard":
            app.status = "under_review"
            app.competitive = False
        else:
            app.status = "rejected"
            self._release_parcels(app.parcel_ids)
        app.updated_at = self._now_ts()
        self._event("screening_recorded", "RowApplication", application_id,
                    {"outcome": outcome, "notes": notes or ""})
        return app.model_dump()

    def _release_parcels(self, parcel_ids):
        for pid in parcel_ids:
            p = self.config.parcels.get(pid)
            if p and p.status == "under_application":
                p.status = "available"

    def _grant_parcels(self, parcel_ids):
        for pid in parcel_ids:
            p = self.config.parcels.get(pid)
            if p:
                p.status = "granted"

    @tool
    def record_nepa_decision(self, application_id: str, review_type: str, decision_type: str,
                             decision_date: str, finding: str, conditions: Optional[list] = None,
                             started_at: Optional[str] = None) -> dict:
        """Record the BLM's NEPA decision, advancing the application to ready-to-issue.

        Args:
            application_id: The application identifier.
            review_type: categorical_exclusion, environmental_assessment, or environmental_impact_statement.
            decision_type: decision_record or record_of_decision.
            decision_date: The NEPA decision date.
            finding: fonsi or roe.
            conditions: Mitigation measures to fold into grant stipulations.
            started_at: When the review started.

        Returns:
            The created NepaRecord.
        """
        app = self._get_app(application_id)
        if app is None:
            return self._error("not_found", "Application not found.", {"application_id": application_id})
        if app.status not in ("under_review", "competitive_offer"):
            return self._error("not_under_review", "NEPA decision can only be recorded when the application status is under_review or competitive_offer.",
                               {"application_id": application_id, "current_status": app.status})
        if review_type not in ("categorical_exclusion", "environmental_assessment", "environmental_impact_statement"):
            return self._error("invalid_review_type", "Unknown review type.", {"review_type": review_type})
        if decision_type not in ("decision_record", "record_of_decision"):
            return self._error("invalid_decision_type", "Unknown decision type.", {"decision_type": decision_type})
        if finding not in ("fonsi", "roe"):
            return self._error("invalid_finding", "Unknown finding.", {"finding": finding})
        try:
            self._d(decision_date)
        except ValueError:
            return self._error("invalid_date", "decision_date is not a valid date.")
        if started_at:
            try:
                self._d(started_at)
            except ValueError:
                return self._error("invalid_date", "started_at is not a valid date.")
        sa = started_at or self._today().isoformat()
        nid = self._next_id("nepa_seq", "NEPA-", self._d(decision_date).year, 5)
        conds = conditions or []
        rec = NepaRecord(nepa_id=nid, application_id=application_id, review_type=review_type,
                         started_at=sa, decision_type=decision_type, decision_date=decision_date,
                         finding=finding, status="decision_issued", conditions=conds)
        self.config.nepa_records[nid] = rec
        app.status = "accepted"
        app.updated_at = self._now_ts()
        self._event("nepa_decision", "RowApplication", application_id,
                    {"nepa_id": nid, "finding": finding, "conditions": conds})
        return {"nepa_id": nid, "application_id": application_id, "review_type": review_type,
                "decision_type": decision_type, "finding": finding, "status": "decision_issued",
                "conditions": conds, "application_status": "accepted"}

    @tool
    def receive_grant_issuance(self, application_id: str, issue_date: str, term_years: int = 30) -> dict:
        """Record the BLM's issuance of the grant, creating the RowGrant.

        Args:
            application_id: The accepted application identifier.
            issue_date: The grant effective/issue date.
            term_years: Grant term in years (default 30).

        Returns:
            The created RowGrant summary.
        """
        app = self._get_app(application_id)
        if app is None:
            return self._error("not_found", "Application not found.", {"application_id": application_id})
        if app.status != "accepted":
            return self._error("not_ready", "The application is not ready for grant issuance.",
                               {"application_id": application_id, "current_status": app.status})
        if term_years < 1:
            return self._error("invalid_request", "term_years must be >= 1.")
        nepa = None
        for n in self.config.nepa_records.values():
            if n.application_id == application_id and n.status == "decision_issued":
                nepa = n
                break
        if nepa is None:
            return self._error("not_ready", "No issueable NEPA decision exists for this application.")
        try:
            eff = self._d(issue_date)
        except ValueError:
            return self._error("invalid_date", "issue_date is not a valid date.")
        # competitive gate: an expired offer means the competitive application is rejected
        if app.competitive and app.offer_expires_on and self._d(app.offer_expires_on) < eff:
            app.status = "rejected"
            app.updated_at = self._now_ts()
            self._release_parcels(app.parcel_ids)
            self._event("competitive_offer_rejected", "RowApplication", application_id,
                        {"offer_expires_on": app.offer_expires_on, "issue_date": issue_date})
            return {
                "application_id": application_id,
                "project_name": app.project_name,
                "project_type": app.project_type,
                "status": "rejected",
                "reason": "competitive_offer_expired",
                "offer_expires_on": app.offer_expires_on,
                "issue_date": issue_date,
            }
        rent_rate = RENT_RATES.get(app.project_type)
        if rent_rate is None:
            return self._error("invalid_project_type", "Unknown project type.")
        cap_rent = app.capacity_mw * rent_rate
        annual_rent = max(cap_rent, MINIMUM_ANNUAL_RENT)
        grant_seq = getattr(self.config, "grant_seq")
        gid = ""
        for cand_seq in range(grant_seq + 1, grant_seq + 100000):
            gid = f"ROW-GR-{eff.year}-{cand_seq:04d}"
            if gid not in self.config.grants:
                self.config.grant_seq = cand_seq
                break
        expires = self._add_days(self._fwd(eff, term_years), -1)
        csd = self._fwd(eff, self._get_policy("construction_start_years", 3))
        state = self.config.profile.state or "CA"
        shapes = ["018", "036", "042", "007", "011", "021", "004"]
        # build grant_number deterministically from state and grant sequence
        grant_number = f"{state}-69000-ROW-{shapes[self.config.grant_seq % len(shapes)]}"
        stip = []
        stip_codes = ["DESIGN", "CULTURAL", "WILDLIFE", "WATER", "FIRE", "TRANSPORT", "HAZMAT", "RECLAMATION", "PUBLIC_ACCESS", "NOISE"]
        for i, cond in enumerate(nepa.conditions):
            code = stip_codes[i % len(stip_codes)]
            stip.append(Stipulation(code=code, description=cond))
        if not stip:
            stip.append(Stipulation(code="DESIGN", description="Construction and operation per approved plan of development"))
        grant = RowGrant(
            grant_id=gid, grant_number=grant_number, application_id=application_id,
            project_name=app.project_name, project_type=app.project_type, capacity_mw=app.capacity_mw,
            parcel_ids=list(app.parcel_ids), effective_date=eff.isoformat(), term_years=term_years,
            expiration_date=expires.isoformat(), stipulations=stip,
            annual_capacity_rent_usd=round(cap_rent, 2), minimum_annual_rent_usd=MINIMUM_ANNUAL_RENT,
            annual_rent_usd=round(annual_rent, 2), bond_required_usd=round(annual_rent * 10, 2),
            construction_start_deadline=csd.isoformat(), status="bond_pending",
            created_at=self._now_ts(), updated_at=self._now_ts())
        self.config.grants[gid] = grant
        app.status = "granted"
        app.updated_at = self._now_ts()
        self._grant_parcels(app.parcel_ids)
        # first rental obligation
        oblig = self._next_rental_obligation(grant, 1)
        billing = self._fwd(eff, 1)
        self._event("grant_issued", "RowGrant", gid,
                    {"grant_number": grant_number, "annual_rent_usd": annual_rent,
                     "bond_required_usd": grant.bond_required_usd})
        return {
            "grant_id": gid, "grant_number": grant_number, "application_id": application_id,
            "project_name": app.project_name, "project_type": app.project_type,
            "capacity_mw": app.capacity_mw, "effective_date": eff.isoformat(),
            "term_years": term_years, "expiration_date": expires.isoformat(),
            "status": "bond_pending", "billing_date": eff.isoformat(),
            "next_rent_due_date": billing.isoformat(),
        }

    @tool
    def get_row_grant(self, grant_id: str) -> dict:
        """Read one grant aggregate with its next_deadline and related records.

        Related Bond, RentalObligation, and NoncomplianceNotice records are
        referenced by id only (bond_ids, rental_ids, notice_ids); resolve them
        with list_bonds(grant_id=...), get_rental(rental_id=...), and
        get_noncompliance_notice(notice_id=...).

        Args:
            grant_id: The grant identifier.

        Returns:
            The full RowGrant with derived next_deadline, rental_ids, bond_ids,
            milestones, inspection_ids, notice_ids, and assignment_ids. Resolve
            each id with list_bonds(grant_id=...), get_rental(rental_id=...),
            get_noncompliance_notice(notice_id=...),
            get_assignment(assignment_id=...), and
            get_inspection(inspection_id=...).
        """
        grant = self._get_grant(grant_id)
        if grant is None:
            return self._error("not_found", "Grant not found.", {"grant_id": grant_id})
        next_dl = self._next_deadline_for_grant(grant_id)
        return {
            **grant.model_dump(),
            "next_deadline": next_dl,
            "rental_ids": [r.rental_id for r in sorted(
                [x for x in self.config.rentals.values() if x.grant_id == grant_id],
                key=lambda r: (r.rental_year, r.rental_id))],
            "bond_ids": [b.bond_id for b in sorted(
                [x for x in self.config.bonds.values() if x.grant_id == grant_id],
                key=lambda b: (b.bond_type, b.bond_id))],
            "milestones": [m.model_dump() for m in sorted(
                [x for x in self.config.milestones.values() if x.grant_id == grant_id],
                key=lambda m: (PROJECT_TYPE_ORDER.get(m.milestone_type, 99), m.milestone_id))],
            "inspection_ids": [i.inspection_id for i in sorted(
                [x for x in self.config.inspections.values() if x.grant_id == grant_id],
                key=lambda i: i.inspection_date)],
            "notice_ids": [n.notice_id for n in sorted(
                [x for x in self.config.noncompliance_notices.values() if x.grant_id == grant_id],
                key=lambda n: (n.issued_date, n.notice_id))],
            "assignment_ids": [a.assignment_id for a in sorted(
                [x for x in self.config.assignments.values() if x.grant_id == grant_id],
                key=lambda a: (a.filed_date, a.assignment_id))],
        }

    @tool
    def get_inspection(self, inspection_id: str) -> dict:
        """Read one BLM inspection record by id (the ids listed in a grant's inspection_ids).

        Args:
            inspection_id: The compliance inspection identifier.

        Returns:
            The full ComplianceInspection (grant_id, inspection_date, inspector,
            finding, notes, status), or a not_found error envelope.
        """
        insp = self.config.inspections.get(inspection_id)
        if insp is None:
            return self._error("not_found", "Inspection not found.", {"inspection_id": inspection_id})
        return insp.model_dump()

    @tool
    def get_assignment(self, assignment_id: str) -> dict:
        """Read one assignment record by id (the ids listed in a grant's assignment_ids).

        Args:
            assignment_id: The assignment identifier.

        Returns:
            The full Assignment (transferor_id, transferee_id, filed_date,
            consent_status, decision_date, effective_date), or a not_found error.
        """
        assign = self.config.assignments.get(assignment_id)
        if assign is None:
            return self._error("not_found", "Assignment not found.", {"assignment_id": assignment_id})
        return assign.model_dump()

    @tool
    def get_noncompliance_notice(self, notice_id: str) -> dict:
        """Read one noncompliance notice record by id.

        Args:
            notice_id: The noncompliance notice identifier.

        Returns:
            The full NoncomplianceNotice with grounds, cure_deadline, cure_required,
            status, resolved_date, and remediation_notes.
        """
        notice = self.config.noncompliance_notices.get(notice_id)
        if notice is None:
            return self._error("not_found", "Noncompliance notice not found.", {"notice_id": notice_id})
        return notice.model_dump()

    @tool
    def list_row_grants(self, status: Optional[str] = None, project_type: Optional[str] = None,
                        rent_due_before: Optional[str] = None, limit: int = 25) -> dict:
        """Portfolio queue filtered by status, project type, or rent-due horizon.

        Args:
            status: Filter by grant status.
            project_type: Filter by project type.
            rent_due_before: Filter to grants with next rent due before this date.
            limit: Maximum grants to return.

        Returns:
            Matching grants with next rent due info.
        """
        valid = {"issued", "bond_pending", "under_construction", "in_operation", "suspended", "terminated", "relinquished"}
        if status and status not in valid:
            return self._error("invalid_status", "Unknown grant status.", {"status": status})
        today = self._today()
        rdb = None
        if rent_due_before:
            try:
                rdb = self._d(rent_due_before)
            except ValueError:
                return self._error("invalid_date", "rent_due_before is not a valid date.",
                                   {"rent_due_before": rent_due_before})
        rows = []
        for grant in self.config.grants.values():
            if status and grant.status != status:
                continue
            if project_type and grant.project_type != project_type:
                continue
            next_rent = self._next_open_rental(grant.grant_id)
            rdue = self._d(next_rent.due_date) if next_rent else None
            if rdb and (rdue is None or rdue >= rdb):
                continue
            days = (rdue - today).days if rdue else None
            rows.append({
                "grant_id": grant.grant_id, "grant_number": grant.grant_number,
                "project_name": grant.project_name, "project_type": grant.project_type,
                "capacity_mw": grant.capacity_mw, "status": grant.status,
                "annual_rent_usd": grant.annual_rent_usd,
                "next_rent_due_date": next_rent.due_date if next_rent else None,
                "days_until_rent_due": days,
            })
        rows.sort(key=lambda g: (g["days_until_rent_due"] if g["days_until_rent_due"] is not None else 10**9, g["grant_id"]))
        data = rows[:limit]
        return {"data": data, "pagination": {"cursor": "MTAw", "limit": limit, "total": len(rows)}}

    @tool
    def compute_rental_obligation(self, grant_id: str, rental_year: int) -> dict:
        """Generate or refresh the current rental-year obligation for a grant.

        If the rental-year obligation already exists and is unpaid, its amount is
        rebased to the grant's current annual_rent_usd (the BLM invoice amount).

        Args:
            grant_id: The grant identifier.
            rental_year: The rental year (1-based) to compute.

        Returns:
            The RentalObligation.
        """
        grant = self._get_grant(grant_id)
        if grant is None:
            return self._error("invalid_grant", "Grant not found.", {"grant_id": grant_id})
        if rental_year < 1:
            return self._error("invalid_request", "rental_year must be >= 1.")
        oblig = self._next_rental_obligation(grant, rental_year)
        out = oblig.model_dump()
        out["status"] = self._rent_status_today(oblig, self._today())
        return out

    @tool
    def get_rental(self, rental_id: str) -> dict:
        """Read one rental obligation by id (the ids listed in a grant's rental_ids).

        The status is recomputed against the simulated clock into the returned
        copy (open, over_due, late, or paid); no state is written or advanced.

        Args:
            rental_id: The rental obligation identifier.

        Returns:
            The full RentalObligation, or a not_found error envelope.
        """
        oblig = self.config.rentals.get(rental_id)
        if oblig is None:
            return self._error("not_found", "Rental obligation not found.", {"rental_id": rental_id})
        out = oblig.model_dump()
        out["status"] = self._rent_status_today(oblig, self._today())
        return out

    @tool
    def pay_rental(self, rental_id: str, amount_usd: float, paid_date: Optional[str] = None) -> dict:
        """Pay an open (or late) rental obligation.

        Args:
            rental_id: The rental obligation identifier.
            amount_usd: The payment amount (must equal amount due, plus late fee if applicable).
            paid_date: The date of payment; defaults to today.

        Returns:
            The updated RentalObligation.
        """
        oblig = self.config.rentals.get(rental_id)
        if oblig is None:
            return self._error("not_found", "Rental obligation not found.", {"rental_id": rental_id})
        today = self._today()
        if paid_date:
            try:
                self._d(paid_date)
            except ValueError:
                return self._error("invalid_date", "paid_date is not a valid date.")
        pd = self._d(paid_date) if paid_date else today
        st = self._rent_status_today(oblig, pd)
        if oblig.status == "paid":
            return self._error("rent_not_due", "This rental obligation is already paid.",
                               {"rental_id": rental_id, "obligation_status": "paid"})
        grant = self._get_grant(oblig.grant_id)
        expected = oblig.amount_usd
        late_fee = 0.0
        if st == "late":
            rate_pct = self._get_policy("late_fee_rate", 5)
            late_fee = round(oblig.amount_usd * rate_pct / 100.0, 2)
            expected += late_fee
        if abs(float(amount_usd) - expected) > 0.01:
            return self._error("amount_mismatch", "Payment amount must equal the amount due.",
                               {"expected_usd": expected, "received_usd": amount_usd,
                                "late_fee_usd": late_fee, "statute": "43 CFR 2885.16"})
        oblig.status = "paid"
        oblig.paid_date = pd.isoformat()
        oblig.late_fee_usd = late_fee
        if late_fee > 0 and grant:
            grant.termination_risk = False
        self.config.receipt_seq += 1
        oblig.receipt_ref = f"RCPT-{pd.strftime('%Y%m%d')}-{self.config.receipt_seq:03d}"
        # clear any rent-based notice if this was the cause
        for n in self.config.noncompliance_notices.values():
            if n.grant_id == oblig.grant_id and n.status == "issued" and "untimely_rent" in n.grounds:
                n.grounds = [g for g in n.grounds if g != "untimely_rent"]
        self._event("rent_paid", "RentalObligation", rental_id,
                    {"amount_usd": amount_usd, "late_fee_usd": late_fee, "receipt_ref": oblig.receipt_ref})
        return {
            "rental_id": oblig.rental_id, "grant_id": oblig.grant_id,
            "rental_year": oblig.rental_year, "amount_usd": oblig.amount_usd,
            "status": "paid", "paid_date": oblig.paid_date, "receipt_ref": oblig.receipt_ref,
            "late_fee_usd": late_fee,
        }

    @tool
    def place_bond(self, grant_id: str, bond_type: str, amount_usd: float, surety: str,
                   effective_date: str, expiration_date: Optional[str] = None) -> dict:
        """Place a construction or reclamation bond.

        Args:
            grant_id: The grant identifier.
            bond_type: construction, reclamation, or commercial.
            amount_usd: Bond amount; must meet bond_required_usd for construction.
            surety: Surety provider name.
            effective_date: Bond effective date.
            expiration_date: Bond expiration date.

        Returns:
            The created Bond.
        """
        grant = self._get_grant(grant_id)
        if grant is None:
            return self._error("not_found", "Grant not found.", {"grant_id": grant_id})
        if bond_type not in ("construction", "reclamation", "commercial"):
            return self._error("invalid_bond_type", "Unknown bond type.", {"bond_type": bond_type})
        try:
            eff = self._d(effective_date)
        except ValueError:
            return self._error("invalid_date", "effective_date is not a valid date.")
        if expiration_date:
            try:
                self._d(expiration_date)
            except ValueError:
                return self._error("invalid_date", "expiration_date is not a valid date.")
        # duplicate check done before write
        if bond_type == "construction":
            for b in self.config.bonds.values():
                if b.grant_id == grant_id and b.bond_type == "construction" and b.status in ("placed", "in_force"):
                    return self._error("bond_already_in_force", "A construction bond is already in force.")
            if float(amount_usd) < grant.bond_required_usd:
                return self._error("bond_amount_below_required", "The bond amount is below the required financial assurance.",
                                   {"grant_id": grant_id, "amount_usd": amount_usd,
                                    "bond_required_usd": grant.bond_required_usd, "statute": "43 CFR 2886.10"})
        if float(amount_usd) <= 0:
            return self._error("invalid_request", "amount_usd must be positive.")
        bid = self._next_id("bond_seq", "BND-", eff.year, 4)
        bond = Bond(bond_id=bid, grant_id=grant_id, bond_type=bond_type, amount_usd=amount_usd,
                    surety=surety, effective_date=eff.isoformat(),
                    expiration_date=expiration_date, status="in_force")
        self.config.bonds[bid] = bond
        if bond_type == "construction":
            grant.bond_placed = True
            if grant.status in ("issued", "bond_pending"):
                grant.status = "bond_pending"
            elif grant.status == "under_construction":
                pass
        grant.updated_at = self._now_ts()
        self._event("bond_placed", "Bond", bid,
                    {"grant_id": grant_id, "bond_type": bond_type, "amount_usd": amount_usd})
        return {"bond_id": bid, "grant_id": grant_id, "bond_type": bond_type, "amount_usd": amount_usd,
                "surety": surety, "effective_date": bond.effective_date, "expiration_date": bond.expiration_date,
                "status": "in_force", "grant_status": grant.status}

    @tool
    def list_bonds(self, grant_id: Optional[str] = None, bond_type: Optional[str] = None,
                   status: Optional[str] = None, limit: int = 25) -> dict:
        """Query bonds by grant, type, or status.

        Args:
            grant_id: Filter by grant.
            bond_type: Filter by bond type.
            status: Filter by bond status.
            limit: Maximum bonds to return.

        Returns:
            Matching bonds.
        """
        valid = {"required", "placed", "in_force", "released", "defaulted"}
        if status and status not in valid:
            valid_statuses = sorted(valid)
            return self._error(
                "invalid_status",
                f"Unknown bond status {status!r}. Valid statuses are: {', '.join(valid_statuses)}.",
                {"status": status, "valid_statuses": valid_statuses})
        if bond_type and bond_type not in ("construction", "reclamation", "commercial"):
            return self._error("invalid_bond_type", "Unknown bond type.", {"bond_type": bond_type})
        rows = []
        for b in self.config.bonds.values():
            if grant_id and b.grant_id != grant_id:
                continue
            if bond_type and b.bond_type != bond_type:
                continue
            if status and b.status != status:
                continue
            rows.append(b)
        rows.sort(key=lambda b: (b.bond_id,))
        data = [b.model_dump() for b in rows[:limit]]
        return {"data": data, "pagination": {"total": len(rows)}}

    def _has_construction_bond(self, grant_id: str) -> bool:
        for b in self.config.bonds.values():
            if b.grant_id == grant_id and b.bond_type == "construction" and b.status in ("placed", "in_force"):
                return True
        return False

    @tool
    def record_construction_milestone(self, grant_id: str, milestone_type: str,
                                      scheduled_date: str, completed_date: str) -> dict:
        """Record completion of a construction milestone.

        Args:
            grant_id: The grant identifier.
            milestone_type: One of the milestone types.
            scheduled_date: The planned completion date.
            completed_date: The actual completion date.

        Returns:
            The created milestone.
        """
        grant = self._get_grant(grant_id)
        if grant is None:
            return self._error("not_found", "Grant not found.", {"grant_id": grant_id})
        if milestone_type not in PROJECT_TYPE_ORDER:
            return self._error("invalid_milestone_type", "Unknown milestone type.",
                               {"milestone_types": sorted(PROJECT_TYPE_ORDER)})
        if milestone_type == "commercial_operation":
            # handled via record_commercial_operation
            return self._error("invalid_request", "Use record_commercial_operation for commercial_operation.")
        # duplicate check
        for m in self.config.milestones.values():
            if m.grant_id == grant_id and m.milestone_type == milestone_type and m.status == "completed":
                return self._error("milestone_already_completed", "Milestone already completed.",
                                   {"milestone_type": milestone_type})
        try:
            self._d(scheduled_date)
            self._d(completed_date)
        except ValueError:
            return self._error("invalid_date", "scheduled_date or completed_date is not a valid date.")
        # construction bond gate for construction_start
        if milestone_type == "construction_start" and not self._has_construction_bond(grant_id):
            return self._error("bond_required_for_construction",
                               "A construction milestone cannot be recorded before a construction bond is in force.",
                               {"grant_id": grant_id, "milestone_type": milestone_type,
                                "bond_placed": grant.bond_placed, "bond_required_usd": grant.bond_required_usd,
                                "statute": "43 CFR 2886.10"})
        order = PROJECT_TYPE_ORDER[milestone_type]
        if order > 1:
            prior_types = [t for t, o in PROJECT_TYPE_ORDER.items() if 1 <= o < order]
            missing = []
            for pt in prior_types:
                done = any(m.grant_id == grant_id and m.milestone_type == pt and m.status == "completed"
                           for m in self.config.milestones.values())
                if not done:
                    missing.append(pt)
            if missing:
                return self._error("milestone_out_of_order", "Prior milestones must be completed first.",
                                   {"grant_id": grant_id, "missing_milestones": missing})
        mid = self._next_id("milestone_seq", "MS-", self._d(completed_date).year, 4)
        ms = ConstructionMilestone(milestone_id=mid, grant_id=grant_id, milestone_type=milestone_type,
                                   scheduled_date=scheduled_date, completed_date=completed_date,
                                   status="completed")
        self.config.milestones[mid] = ms
        if milestone_type == "construction_start":
            grant.construction_started = True
            if grant.status in ("issued", "bond_pending"):
                grant.status = "under_construction"
        grant.updated_at = self._now_ts()
        self._event("milestone_completed", "ConstructionMilestone", mid,
                    {"grant_id": grant_id, "milestone_type": milestone_type})
        return {"milestone_id": mid, "grant_id": grant_id, "milestone_type": milestone_type,
                "scheduled_date": scheduled_date, "completed_date": completed_date,
                "status": "completed", "grant_status": grant.status}

    @tool
    def record_commercial_operation(self, grant_id: str, commercial_operation_date: str) -> dict:
        """Record the project's commercial-operation date, advancing to in_operation.

        Args:
            grant_id: The grant identifier.
            commercial_operation_date: The commercial operation date.

        Returns:
            The updated grant summary.
        """
        grant = self._get_grant(grant_id)
        if grant is None:
            return self._error("not_found", "Grant not found.", {"grant_id": grant_id})
        if grant.commercial_operation_date:
            return self._error("already_operating", "Commercial operation already recorded.",
                               {"grant_id": grant_id})
        try:
            cod = self._d(commercial_operation_date)
        except ValueError:
            return self._error("invalid_date", "commercial_operation_date is not a valid date.")
        if not self._has_construction_bond(grant_id):
            return self._error("not_authorized", "Commercial operation requires a construction bond in force.",
                               {"grant_id": grant_id, "statute": "43 CFR 2886.10"})
        if not grant.construction_started:
            return self._error("not_authorized", "Construction has not started.",
                               {"grant_id": grant_id})
        if self._d(grant.construction_start_deadline) < cod:
            return self._error("not_authorized", "Construction did not begin within the deadline.",
                               {"grant_id": grant_id, "construction_start_deadline": grant.construction_start_deadline,
                                "statute": "43 CFR 2887.11"})
        prior = [t for t, o in PROJECT_TYPE_ORDER.items() if 1 <= o < 6]
        missing = [pt for pt in prior if not any(
            m.grant_id == grant_id and m.milestone_type == pt and m.status == "completed"
            for m in self.config.milestones.values())]
        if missing:
            return self._error("not_authorized", "Commercial operation cannot be recorded until all construction milestones are complete.",
                               {"grant_id": grant_id, "missing_milestones": missing})
        grant.commercial_operation_date = cod.isoformat()
        grant.status = "in_operation"
        grant.updated_at = self._now_ts()
        # record commercial_operation milestone
        mid = self._next_id("milestone_seq", "MS-", cod.year, 4)
        self.config.milestones[mid] = ConstructionMilestone(
            milestone_id=mid, grant_id=grant_id, milestone_type="commercial_operation",
            scheduled_date=cod.isoformat(), completed_date=cod.isoformat(), status="completed")
        self._event("commercial_operation", "RowGrant", grant_id,
                    {"commercial_operation_date": cod.isoformat()})
        return {"grant_id": grant_id, "commercial_operation_date": cod.isoformat(),
                "status": "in_operation", "grant_number": grant.grant_number}

    @tool
    def record_inspection(self, grant_id: str, inspection_date: str, finding: str,
                          notes: Optional[str] = "") -> dict:
        """Record a BLM inspection finding.

        Args:
            grant_id: The grant identifier.
            inspection_date: The inspection date.
            finding: compliant, minor_violation, or serious_violation.
            notes: Inspection notes (grounds for serious findings).

        Returns:
            The inspection, with an auto-created notice for serious findings.
        """
        grant = self._get_grant(grant_id)
        if grant is None:
            return self._error("not_found", "Grant not found.", {"grant_id": grant_id})
        if finding not in ("compliant", "minor_violation", "serious_violation"):
            return self._error("invalid_finding", "Unknown inspection finding.", {"finding": finding})
        try:
            idate = self._d(inspection_date)
        except ValueError:
            return self._error("invalid_date", "inspection_date is not a valid date.")
        iid = self._next_id("inspection_seq", "INSP-", idate.year, 4)
        insp = ComplianceInspection(inspection_id=iid, grant_id=grant_id, inspection_date=inspection_date,
                                    finding=finding, notes=notes or "", status="completed")
        self.config.inspections[iid] = insp
        self._event("inspection_recorded", "ComplianceInspection", iid,
                    {"grant_id": grant_id, "finding": finding})
        result = {"inspection_id": iid, "grant_id": grant_id, "inspection_date": inspection_date,
                  "finding": finding, "status": "completed"}
        if finding == "serious_violation":
            cdays = self._get_policy("cure_days", 30)
            cdeadline = self._add_days(idate, cdays)
            nid = self._next_id("notice_seq", "NC-", idate.year, 4)
            grounds = self._parse_grounds(notes or "serious_violation")
            notice = NoncomplianceNotice(
                notice_id=nid, grant_id=grant_id, issued_date=inspection_date,
                grounds=grounds, cure_deadline=cdeadline.isoformat(),
                cure_required="Remedy the serious violation identified in the inspection.")
            self.config.noncompliance_notices[nid] = notice
            grant.updated_at = self._now_ts()
            self._event("noncompliance_notice_issued", "NoncomplianceNotice", nid,
                        {"grant_id": grant_id, "cure_deadline": cdeadline.isoformat()})
            result["notice_created"] = {"notice_id": nid, "cure_deadline": cdeadline.isoformat()}
        return result

    def _parse_grounds(self, notes: str) -> List[str]:
        valid = {"untimely_rent", "unpermitted_construction", "bond_lapse", "vegetation_mortality",
                 "cultural_disturbance", "water_violation", "public_access_denied", "missing_report"}
        found = [g for g in valid if g in notes]
        return found or ["serious_violation"]

    @tool
    def respond_to_noncompliance(self, notice_id: str, action: str, cure_date: Optional[str] = None,
                                 remediation_notes: Optional[str] = None) -> dict:
        """Cure a noncompliance notice or escalate to suspension.

        Args:
            notice_id: The noncompliance notice identifier.
            action: cure or no_cure.
            cure_date: The completed cure date, from notice issuance through today (only for action=cure).
            remediation_notes: Remediation notes.

        Returns:
            The updated notice.
        """
        notice = self.config.noncompliance_notices.get(notice_id)
        if notice is None:
            return self._error("not_found", "Noncompliance notice not found.", {"notice_id": notice_id})
        if notice.status != "issued":
            return self._error("already_resolved", "This notice is already resolved.",
                               {"notice_id": notice_id, "status": notice.status})
        if action not in ("cure", "no_cure"):
            return self._error("invalid_action", "action must be cure or no_cure.", {"action": action})
        today = self._today()
        if action == "cure":
            try:
                cd = self._d(cure_date) if cure_date else today
            except ValueError:
                return self._error("invalid_date", "cure_date is not a valid date.")
            if cd < self._d(notice.issued_date):
                return self._error("invalid_date", "cure_date must not precede the notice's issued_date.")
            if cd > today:
                return self._error("invalid_date", "cure_date must not be later than today; a planned cure is not complete.")
            if cd > self._d(notice.cure_deadline):
                # cure past deadline: escalate instead
                notice.status = "escalated_to_suspension"
                notice.resolved_date = today.isoformat()
                notice.remediation_notes = remediation_notes
                grant = self._get_grant(notice.grant_id)
                if grant:
                    grant.termination_risk = True
                self._event("noncompliance_escalated", "NoncomplianceNotice", notice_id,
                            {"grant_id": notice.grant_id, "reason": "cure past deadline"})
                return {"notice_id": notice_id, "grant_id": notice.grant_id, "status": "escalated_to_suspension",
                        "resolved_date": notice.resolved_date, "remediation_notes": remediation_notes}
            notice.status = "cured"
            notice.resolved_date = cd.isoformat()
            notice.remediation_notes = remediation_notes
            grant = self._get_grant(notice.grant_id)
            if grant:
                grant.termination_risk = False
            self._event("noncompliance_cured", "NoncomplianceNotice", notice_id,
                        {"grant_id": notice.grant_id, "cure_date": cd.isoformat()})
        else:
            notice.status = "escalated_to_suspension"
            notice.resolved_date = today.isoformat()
            notice.remediation_notes = remediation_notes
            grant = self._get_grant(notice.grant_id)
            if grant:
                grant.termination_risk = True
            self._event("noncompliance_escalated", "NoncomplianceNotice", notice_id,
                        {"grant_id": notice.grant_id, "reason": "no_cure"})
        return {"notice_id": notice_id, "grant_id": notice.grant_id, "status": notice.status,
                "resolved_date": notice.resolved_date, "remediation_notes": notice.remediation_notes}

    @tool
    def file_assignment(self, grant_id: str, transferee_id: str, filed_date: str) -> dict:
        """File an assignment of the grant to a successor for BLM consent.

        Args:
            grant_id: The grant identifier.
            transferee_id: The proposed new grantee identifier.
            filed_date: The filing date.

        Returns:
            The created Assignment.
        """
        grant = self._get_grant(grant_id)
        if grant is None:
            return self._error("not_found", "Grant not found.", {"grant_id": grant_id})
        if grant.status not in ("under_construction", "in_operation"):
            return self._error("grant_not_assignable", "The grant is not in an assignable status.",
                               {"grant_id": grant_id, "grant_status": grant.status})
        if not transferee_id:
            return self._error("invalid_request", "transferee_id is required.")
        try:
            fd = self._d(filed_date)
        except ValueError:
            return self._error("invalid_date", "filed_date is not a valid date.")
        for a in self.config.assignments.values():
            if a.grant_id == grant_id and a.consent_status == "pending":
                return self._error("assignment_pending", "An assignment is already pending for this grant.",
                                   {"assignment_id": a.assignment_id})
        aid = self._next_id("assignment_seq", "ASG-", fd.year, 4)
        assign = Assignment(assignment_id=aid, grant_id=grant_id, transferor_id=self.config.profile.grantee_id,
                            transferee_id=transferee_id, filed_date=filed_date, consent_status="pending")
        self.config.assignments[aid] = assign
        self._event("assignment_filed", "Assignment", aid,
                    {"grant_id": grant_id, "transferee_id": transferee_id})
        return {"assignment_id": aid, "grant_id": grant_id, "transferor_id": assign.transferor_id,
                "transferee_id": transferee_id, "filed_date": filed_date, "consent_status": "pending"}

    @tool
    def record_assignment_approval(self, assignment_id: str, decision: str, decision_date: str) -> dict:
        """Record BLM's consent decision; on approval the transferee becomes the grantee.

        Args:
            assignment_id: The assignment identifier.
            decision: approved or denied.
            decision_date: The date of the BLM decision.

        Returns:
            The updated Assignment.
        """
        assign = self.config.assignments.get(assignment_id)
        if assign is None:
            return self._error("not_found", "Assignment not found.", {"assignment_id": assignment_id})
        if assign.consent_status != "pending":
            return self._error("not_pending", "The assignment is not pending a decision.",
                               {"assignment_id": assignment_id, "consent_status": assign.consent_status})
        if decision not in ("approved", "denied"):
            return self._error("invalid_decision", "decision must be approved or denied.", {"decision": decision})
        try:
            dd = self._d(decision_date)
        except ValueError:
            return self._error("invalid_date", "decision_date is not a valid date.")
        assign.decision_date = decision_date
        if decision == "approved":
            assign.consent_status = "approved"
            assign.effective_date = decision_date
            grant = self._get_grant(assign.grant_id)
            if grant:
                # record transferee as grantee
                self.config.profile.grantee_id = assign.transferee_id
                self._event("assignment_approved", "Assignment", assignment_id,
                            {"grant_id": assign.grant_id, "new_grantee_id": assign.transferee_id,
                             "effective_date": decision_date})
                return {"assignment_id": assignment_id, "grant_id": assign.grant_id,
                        "transferor_id": assign.transferor_id, "transferee_id": assign.transferee_id,
                        "consent_status": "approved", "decision_date": decision_date,
                        "effective_date": decision_date, "grant_status": grant.status}
        else:
            assign.consent_status = "denied"
            assign.effective_date = None
            self._event("assignment_denied", "Assignment", assignment_id,
                        {"grant_id": assign.grant_id})
        return {"assignment_id": assignment_id, "grant_id": assign.grant_id,
                "transferor_id": assign.transferor_id, "transferee_id": assign.transferee_id,
                "consent_status": assign.consent_status, "decision_date": decision_date,
                "effective_date": assign.effective_date,
                "grant_status": self._get_grant(assign.grant_id).status if self._get_grant(assign.grant_id) else None}

    @tool
    def relinquish_grant(self, grant_id: str, filed_date: str) -> dict:
        """Voluntarily surrender the grant (43 CFR 2887.13).

        Args:
            grant_id: The grant identifier.
            filed_date: The relinquishment filing date.

        Returns:
            The created Relinquishment.
        """
        grant = self._get_grant(grant_id)
        if grant is None:
            return self._error("not_found", "Grant not found.", {"grant_id": grant_id})
        if grant.status in ("terminated", "relinquished"):
            return self._error("grant_in_terminal_state", "The grant is already in a terminal state.",
                               {"grant_id": grant_id, "grant_status": grant.status})
        try:
            fd = self._d(filed_date)
        except ValueError:
            return self._error("invalid_date", "filed_date is not a valid date.")
        for r in self.config.relinquishments.values():
            if r.grant_id == grant_id and r.status == "filed":
                return self._error("relinquishment_pending", "A relinquishment is already filed.")
        outstanding = False
        for r in self.config.rentals.values():
            if r.grant_id == grant_id and r.status != "paid":
                outstanding = True
                break
        for b in self.config.bonds.values():
            if b.grant_id == grant_id and b.status in ("placed", "in_force"):
                outstanding = True
                break
        rid = self._next_id("relinquishment_seq", "REL-", fd.year, 4)
        acpt = fd.isoformat()
        rel = Relinquishment(relinquishment_id=rid, grant_id=grant_id, filed_date=filed_date,
                             acceptance_date=acpt, outstanding_obligations=outstanding, status="accepted")
        self.config.relinquishments[rid] = rel
        grant.status = "relinquished"
        grant.updated_at = self._now_ts()
        plan = self._open_reclamation(grant_id)
        self._event("grant_relinquished", "Relinquishment", rid,
                    {"grant_id": grant_id, "outstanding_obligations": outstanding,
                     "reclamation_plan_id": plan.plan_id if plan else None})
        return {"relinquishment_id": rid, "grant_id": grant_id, "filed_date": filed_date,
                "acceptance_date": acpt, "outstanding_obligations": outstanding, "status": "accepted",
                "grant_status": "relinquished", "reclamation_plan_id": plan.plan_id if plan else None}

    def _open_reclamation(self, grant_id: str):
        pid = self._next_id("plan_seq", "RCL-", self._today().year, 4)
        plan = ReclamationPlan(plan_id=pid, grant_id=grant_id)
        self.config.reclamation_plans[pid] = plan
        return plan

    @tool
    def record_termination(self, grant_id: str, reason: str, termination_date: str,
                           notice_date: Optional[str] = None) -> dict:
        """Record BLM termination and open reclamation if owed.

        Args:
            grant_id: The grant identifier.
            reason: noncompliance, non_use, or expiry.
            termination_date: The termination date.
            notice_date: When the termination was noticed.

        Returns:
            The created TerminationRecord.
        """
        grant = self._get_grant(grant_id)
        if grant is None:
            return self._error("not_found", "Grant not found.", {"grant_id": grant_id})
        if reason not in ("noncompliance", "non_use", "expiry"):
            return self._error("invalid_reason", "Unknown termination reason.",
                               {"reason": reason})
        if grant.status in ("terminated", "relinquished"):
            return self._error("grant_in_terminal_state", "The grant is already in a terminal state.",
                               {"grant_id": grant_id, "grant_status": grant.status})
        try:
            td = self._d(termination_date)
        except ValueError:
            return self._error("invalid_date", "termination_date is not a valid date.")
        nd = notice_date or termination_date
        if notice_date:
            try:
                self._d(notice_date)
            except ValueError:
                return self._error("invalid_date", "notice_date is not a valid date.")
        tid = self._next_id("termination_seq", "TRM-", td.year, 4)
        term = TerminationRecord(termination_id=tid, grant_id=grant_id, reason=reason,
                                 notice_date=nd, termination_date=termination_date, status="terminated")
        self.config.terminations[tid] = term
        grant.status = "terminated"
        grant.updated_at = self._now_ts()
        plan = self._open_reclamation(grant_id)
        self._event("grant_terminated", "TerminationRecord", tid,
                    {"grant_id": grant_id, "reason": reason,
                     "reclamation_plan_id": plan.plan_id})
        return {"termination_id": tid, "grant_id": grant_id, "reason": reason,
                "termination_date": termination_date, "status": "terminated",
                "grant_status": "terminated", "reclamation_plan_id": plan.plan_id}

    @tool
    def commence_reclamation(self, plan_id: str, decommission_date: Optional[str] = None) -> dict:
        """Start decommissioning/reclamation on an ended grant.

        Args:
            plan_id: The reclamation plan identifier.
            decommission_date: The date decommissioning/reclamation began.

        Returns:
            The updated ReclamationPlan.
        """
        plan = self.config.reclamation_plans.get(plan_id)
        if plan is None:
            return self._error("not_found", "Reclamation plan not found.", {"plan_id": plan_id})
        if plan.status != "not_started":
            return self._error("already_started", "Reclamation is already in progress.",
                               {"plan_id": plan_id, "status": plan.status})
        if decommission_date:
            try:
                self._d(decommission_date)
            except ValueError:
                return self._error("invalid_date", "decommission_date is not a valid date.")
        dd = self._d(decommission_date) if decommission_date else self._today()
        reclamation_years = self._get_policy("reclamation_years", 2)
        due = self._fwd(dd, reclamation_years)
        plan.decommission_date = dd.isoformat()
        plan.reclamation_due_date = due.isoformat()
        plan.status = "reclaiming"
        self._event("reclamation_started", "ReclamationPlan", plan_id,
                    {"grant_id": plan.grant_id, "reclamation_due_date": due.isoformat()})
        return {"plan_id": plan_id, "grant_id": plan.grant_id, "decommission_date": dd.isoformat(),
                "reclamation_due_date": due.isoformat(), "status": "reclaiming"}

    @tool
    def record_reclamation_complete(self, plan_id: str, completion_date: Optional[str] = None) -> dict:
        """Mark a reclaiming reclamation plan complete and open post-reclamation monitoring.

        Args:
            plan_id: The reclamation plan identifier.
            completion_date: The date reclamation was completed (defaults to today).

        Returns:
            The reclaimed plan with its new monitoring record.
        """
        if completion_date:
            try:
                self._d(completion_date)
            except ValueError:
                return self._error("invalid_date", "completion_date is not a valid date.")
        plan = self.config.reclamation_plans.get(plan_id)
        if plan is None:
            return self._error("not_found", "Reclamation plan not found.", {"plan_id": plan_id})
        if plan.status != "reclaiming":
            return self._error("not_reclaiming", "Reclamation must be in progress before completion.",
                               {"plan_id": plan_id, "status": plan.status})
        self._complete_reclamation(plan_id, completion_date)
        plan = self.config.reclamation_plans[plan_id]
        mon = self.config.reclamation_monitoring.get(plan.monitoring_id) if plan.monitoring_id else None
        return {"plan_id": plan_id, "grant_id": plan.grant_id, "status": "reclaimed",
                "decommission_date": plan.decommission_date, "reclamation_due_date": plan.reclamation_due_date,
                "monitoring_id": plan.monitoring_id,
                "monitoring": mon.model_dump() if mon else None}

    def _complete_reclamation(self, plan_id: str, completion_date: Optional[str] = None):
        plan = self.config.reclamation_plans.get(plan_id)
        if not plan or plan.status == "reclaimed":
            return
        plan.status = "reclaimed"
        mid = self._next_id("monitoring_seq", "MON-", self._today().year, 4)
        start = self._d(completion_date) if completion_date else self._today()
        myears = self._get_policy("monitoring_years", 5)
        end = self._fwd(start, myears)
        mon = ReclamationMonitoring(monitoring_id=mid, plan_id=plan_id, monitoring_start_date=start.isoformat(),
                                    monitoring_end_date=end.isoformat())
        self.config.reclamation_monitoring[mid] = mon
        plan.monitoring_id = mid
        self._event("reclamation_completed", "ReclamationPlan", plan_id,
                    {"monitoring_id": mid, "monitoring_end_date": end.isoformat()})

    @tool
    def record_reclamation_monitoring(self, monitoring_id: str, annual_report: int,
                                      criteria_met: bool) -> dict:
        """Record annual monitoring success.

        Args:
            monitoring_id: The monitoring record identifier.
            annual_report: The annual report number being submitted.
            criteria_met: Whether the success criteria are met.

        Returns:
            The updated monitoring record.
        """
        mon = self.config.reclamation_monitoring.get(monitoring_id)
        if mon is None:
            return self._error("not_found", "Monitoring record not found.", {"monitoring_id": monitoring_id})
        if mon.status == "complete":
            return self._error("already_complete", "Monitoring is already complete.",
                               {"monitoring_id": monitoring_id, "status": "complete"})
        # must be next in sequence
        if annual_report != mon.annual_reports + 1:
            return self._error("out_of_order", f"Next annual report number is {mon.annual_reports+1}.",
                               {"monitoring_id": monitoring_id, "expected": mon.annual_reports + 1})
        if criteria_met:
            mon.success_criteria_met = True
        mon.annual_reports = annual_report
        today = self._today()
        # complete when criteria met and either window lapsed or enough reports (== monitoring years)
        myears = self._get_policy("monitoring_years", 5)
        window_lapsed = today >= self._d(mon.monitoring_end_date)
        enough_reports = mon.annual_reports >= myears
        if mon.success_criteria_met and (window_lapsed or enough_reports):
            mon.status = "complete"
        self._event("reclamation_monitoring_recorded", "ReclamationMonitoring", monitoring_id,
                    {"annual_report": annual_report, "criteria_met": criteria_met})
        return {"monitoring_id": monitoring_id, "plan_id": mon.plan_id,
                "annual_reports": mon.annual_reports, "success_criteria_met": mon.success_criteria_met,
                "status": mon.status, "monitoring_end_date": mon.monitoring_end_date}

    @tool
    def request_bond_release(self, bond_id: str, release_date: str) -> dict:
        """Request final bond release after reclamation success + monitoring.

        Args:
            bond_id: The bond identifier.
            release_date: The release date.

        Returns:
            The released bond.
        """
        bond = self.config.bonds.get(bond_id)
        if bond is None:
            return self._error("not_found", "Bond not found.", {"bond_id": bond_id})
        if bond.status == "released":
            return self._error("already_released", "Bond is already released.",
                               {"bond_id": bond_id, "status": "released"})
        try:
            rd = self._d(release_date)
        except ValueError:
            return self._error("invalid_date", "release_date is not a valid date.")
        # find monitoring for the grant
        monkey = None
        for plan in self.config.reclamation_plans.values():
            if plan.grant_id == bond.grant_id and plan.monitoring_id:
                monkey = self.config.reclamation_monitoring.get(plan.monitoring_id)
                if monkey:
                    break
        if monkey is None or monkey.status != "complete" or not monkey.success_criteria_met:
            mon_id = monkey.monitoring_id if monkey else None
            mon_st = monkey.status if monkey else "missing"
            crit = monkey.success_criteria_met if monkey else False
            return self._error("monitoring_incomplete", "Reclamation monitoring is not complete; bond release is not permitted.",
                               {"bond_id": bond_id, "monitoring_status": mon_st,
                                "success_criteria_met": crit, "statute": "43 CFR 2886.30"})
        bond.status = "released"
        bond.release_date = release_date
        self._event("bond_released", "Bond", bond_id,
                    {"grant_id": bond.grant_id, "release_date": release_date})
        return {"bond_id": bond_id, "grant_id": bond.grant_id, "bond_type": bond.bond_type,
                "status": "released", "release_date": release_date}

    @tool
    def list_deadlines(self, kind: Optional[str] = None, subject_id: Optional[str] = None,
                       horizon_days: int = 365, include_overdue: bool = True) -> dict:
        """Derived dated-obligation inventory computed against today.

        Args:
            kind: Filter by deadline kind.
            subject_id: Filter by subject record id.
            horizon_days: Include deadlines due within this many days.
            include_overdue: Include overdue deadlines.

        Returns:
            Computed deadlines.
        """
        valid_kinds = {"rent", "construction_start", "cure", "reclamation", "monitoring"}
        if kind and kind not in valid_kinds:
            return self._error("invalid_kind", "Unknown deadline kind.", {"kind": kind})
        deadlines = []
        for gid in self.config.grants:
            deadlines.extend(self._deadlines_for_grant(gid))
        # also application fee deadlines
        today = self._today()
        for app in self.config.applications.values():
            if app.status == "pending_fee":
                due = self._d(app.filing_fee_due_date)
                deadlines.append({
                    "deadline_id": f"DL-FEE-{due.year}-{self._stable_hash(app.application_id + 'fee')%10000:04d}",
                    "kind": "filing_fee", "subject_type": "RowApplication", "subject_id": app.application_id,
                    "obligation": "Filing fee due", "regulation": "43 CFR 2804.25",
                    "basis_date": app.filing_date, "due_date": app.filing_fee_due_date,
                    "days_remaining": (due - today).days,
                    "status": "overdue" if due < today else ("at_risk" if (due - today).days <= 30 else "open"),
                    "consequence": "Application lapses to withdrawn",
                })
        if kind:
            deadlines = [d for d in deadlines if d["kind"] == kind]
        if subject_id:
            deadlines = [d for d in deadlines if d["subject_id"] == subject_id]
        if not include_overdue:
            deadlines = [d for d in deadlines if d["days_remaining"] >= 0]
        else:
            # keep all
            pass
        deadlines = [d for d in deadlines if d["days_remaining"] <= horizon_days]
        deadlines.sort(key=lambda d: (d["days_remaining"], d["deadline_id"]))
        return {"data": deadlines, "pagination": {"total": len(deadlines)}}

    @tool
    def check_compliance(self, grant_id: str, horizon_days: int = 90) -> dict:
        """Audit sweep recomputing all clocks and flagging violations/warnings.

        Args:
            grant_id: The grant identifier to audit.
            horizon_days: Horizon for at-risk flags.

        Returns:
            Compliance report with flags and summary.
        """
        grant = self._get_grant(grant_id)
        if grant is None:
            return self._error("not_found", "Grant not found.", {"grant_id": grant_id})
        today = self._today()
        flags = []
        # rent
        for r in self.config.rentals.values():
            if r.grant_id == grant_id and r.status != "paid":
                st = self._rent_status_today(r, today)
                days = (self._d(r.due_date) - today).days
                if st == "late":
                    flags.append({"status": "violation", "type": "rent_overdue_late",
                                  "regulation": "43 CFR 2885.16", "obligation": "Annual rent late with fee due",
                                  "rental_id": r.rental_id, "due_date": r.due_date, "days_remaining": days,
                                  "consequence": "Late fee accrued; termination risk on continued non-payment"})
                elif st == "over_due":
                    flags.append({"status": "at_risk", "type": "rent_overdue",
                                  "regulation": "43 CFR 2885.16", "obligation": "Annual rent past due",
                                  "rental_id": r.rental_id, "due_date": r.due_date, "days_remaining": days,
                                  "consequence": "Late fee after grace; termination risk"})
                elif days <= horizon_days:
                    flags.append({"status": "at_risk", "type": "rent_due_soon",
                                  "regulation": "43 CFR 2885.16", "obligation": "Annual rent due",
                                  "rental_id": r.rental_id, "due_date": r.due_date, "days_remaining": days,
                                  "consequence": "Non-payment escalates to suspension/termination"})
        # construction
        if grant.status in ("bond_pending", "under_construction") and not grant.commercial_operation_date:
            csd = self._d(grant.construction_start_deadline)
            days = (csd - today).days
            if days < 0:
                flags.append({"status": "violation", "type": "construction_not_started",
                              "regulation": "43 CFR 2887.11", "obligation": "Construction not begun within deadline",
                              "due_date": grant.construction_start_deadline, "days_remaining": days,
                              "consequence": "BLM may terminate for non-use"})
            elif days <= horizon_days or days <= 365:
                flags.append({"status": "at_risk", "type": "construction_not_started",
                              "regulation": "43 CFR 2887.11", "obligation": "Construction must begin within 3 years of effective date",
                              "due_date": grant.construction_start_deadline, "days_remaining": days,
                              "consequence": "BLM may terminate for non-use"})
        # notices
        for n in self.config.noncompliance_notices.values():
            if n.grant_id == grant_id and n.status == "issued":
                days = (self._d(n.cure_deadline) - today).days
                flags.append({"status": "violation" if days < 0 else "at_risk",
                              "type": "noncompliance_notice",
                              "regulation": "43 CFR 2887.10", "obligation": "Cure noncompliance",
                              "notice_id": n.notice_id, "due_date": n.cure_deadline, "days_remaining": days,
                              "consequence": "Escalation to suspension, then termination"})
        if grant.termination_risk:
            flags.append({"status": "violation", "type": "termination_risk",
                          "regulation": "43 CFR 2887.11", "obligation": "Grant flagged for termination",
                          "due_date": None, "days_remaining": None,
                          "consequence": "BLM may proceed to termination"})
        # reclamation
        for p in self.config.reclamation_plans.values():
            if p.grant_id == grant_id and p.reclamation_due_date and p.status == "reclaiming":
                days = (self._d(p.reclamation_due_date) - today).days
                if days < 0:
                    flags.append({"status": "violation", "type": "reclamation_overdue",
                                  "regulation": "43 CFR 2886.22", "obligation": "Reclamation not complete by due date",
                                  "due_date": p.reclamation_due_date, "days_remaining": days,
                                  "consequence": "Bond may be forfeited"})
        # deadline consistency
        dl = self._deadlines_for_grant(grant_id)
        summary = {"compliant": 0, "at_risk": 0, "violation": 0}
        for f in flags:
            summary[f["status"]] = summary.get(f["status"], 0) + 1
        if not flags:
            summary["compliant"] = 1
        # dedupe by (type, due_date, notice_id) preserving first
        seen = set()
        unique = []
        for f in flags:
            key = (f["type"], f.get("due_date"), f.get("notice_id"), f.get("rental_id"))
            if key not in seen:
                seen.add(key)
                unique.append(f)
        unique.sort(key=lambda f: (0 if f["status"] == "violation" else 1, f.get("days_remaining") is not None and f.get("days_remaining") or 0))
        return {"grant_id": grant_id, "report_date": self._today().isoformat(),
                "flags": unique, "summary": summary}

TOOL_CLASS = RenewableRowComplianceDesk


def advance(state: dict, new_time: str) -> dict:
    """Advance the simulated clock (runtime-owned)."""
    state["profile"]["today"] = new_time[:10]
    state["current_time"] = new_time
    return state
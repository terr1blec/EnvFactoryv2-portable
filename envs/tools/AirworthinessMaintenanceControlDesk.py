"""AirworthinessMaintenanceControlDesk.

The maintenance-control / quality-control desk of Cactus Sky Aviation, LLC
(Part 135 certificate holder and Part 145 repair station, base KSDL).  The desk
owns the fleet airworthiness ledger: aircraft total times and utilization,
inspection-program due states, airworthiness-directive compliance, squawks and
MEL deferrals, work orders and signed tasks, installed life-limited and
shelf-life parts, maintenance records, tooling calibration and authorized
personnel -- all measured from one simulated clock.
"""

from __future__ import annotations

import copy
from datetime import date, timedelta
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

# --------------------------------------------------------------------------
# Closed vocabularies
# --------------------------------------------------------------------------
AircraftStatus = Literal["in_service", "in_maintenance", "aog", "out_of_service"]
ProgramType = Literal["aaip", "progressive", "manufacturer_chapter5"]
AccountType = Literal["part_135_carrier", "part_91_owner", "flight_school", "public_agency", "part_137_operator"]
ActiveStatus = Literal["active", "inactive"]
AircraftCategory = Literal["airplane", "rotorcraft"]
MaintenanceItemStatus = Literal["compliant", "due_soon", "overdue"]
AdApplicability = Literal["applicable", "not_applicable", "undetermined"]
AdStatus = Literal["not_complied", "complied", "overdue", "not_applicable"]
AdCategory = Literal["airframe", "powerplant", "propeller", "appliance", "avionics"]
ComplianceType = Literal["one_time", "repetitive"]
DiscrepancySeverity = Literal["minor", "major", "grounding"]
DiscrepancyStatus = Literal["open", "deferred", "corrected", "closed"]
ReporterRole = Literal["flight_crew", "mechanic", "inspection"]
MelCategory = Literal["A", "B", "C", "D"]
MelStatus = Literal["open", "closed", "expired"]
WorkOrderType = Literal["scheduled_inspection", "unscheduled_repair", "aog", "ad_compliance", "modification", "component_change"]
WorkOrderStatus = Literal["open", "in_progress", "awaiting_parts", "awaiting_inspection", "closed", "cancelled"]
TaskType = Literal["inspection", "ad_compliance", "repair", "replacement", "functional_check", "service"]
TaskStatus = Literal["open", "accomplished", "deferred", "not_applicable"]
SkillScope = Literal["airframe", "powerplant", "avionics", "propeller"]
CertificateKind = Literal["mechanic", "repairman", "inspection_authorization"]
PartCategory = Literal["life_limited", "shelf_life_limited", "standard", "expendable"]
PartCondition = Literal["new", "serviceable", "overhauled", "repaired", "as_removed", "unserviceable", "scrap"]
StatusWork = Literal["NEW", "OVERHAULED", "REPAIRED", "MODIFIED", "INSPECTED"]
CertificationType = Literal["FAA 8130-3", "EASA Form 1", "dual release 8130-3/EASA Form 1", "TSO marking", "PMA", "owner_produced"]
ComponentStatus = Literal["installed", "removed"]
EquipmentStatus = Literal["serviceable", "out_of_calibration", "in_repair"]
PersonRole = Literal["director_of_maintenance", "chief_inspector", "mechanic", "repairman", "avionics_technician", "quality_control"]
CertificateType = Literal["mechanic", "repairman", "none"]
RecordType = Literal["maintenance", "inspection", "return_to_service", "major_repair_alteration", "component_installation", "component_removal"]
Logbook = Literal["airframe", "engine_1", "propeller_1", "component"]

# --------------------------------------------------------------------------
# Authoring policy (Seed / Advance)
# --------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/desk_profile",
        "/reference_rows",
        "/customers",
        "/aircraft",
        "/flight_segments",
        "/inspection_program_items",
        "/aircraft_maintenance_items",
        "/airworthiness_directives",
        "/ad_compliance",
        "/discrepancies",
        "/mel_deferrals",
        "/work_orders",
        "/work_order_tasks",
        "/maintenance_records",
        "/parts",
        "/components",
        "/tool_equipment",
        "/personnel",
    ],
    "advance": [
        "/parts",
        "/tool_equipment",
        "/flight_segments",
        "/aircraft",
    ],
    "protected": [
        "/desk_profile",
        "/aircraft/*/aircraft_id",
        "/customers/*/customer_id",
        "/parts/*/part_id",
        "/components/*/component_id",
        "/work_orders/*/work_order_id",
        "/personnel/*/person_id",
    ],
    "collections": {
        "/customers": {"key": "customer_id"},
        "/aircraft": {"key": "aircraft_id"},
        "/flight_segments": {"key": "segment_id", "counter": "/segment_seq", "counter_prefix": "seg_"},
        "/inspection_program_items": {"key": "item_id"},
        "/aircraft_maintenance_items": {"key": "status_id", "counter": "/maintenance_item_seq", "counter_prefix": "amit_"},
        "/airworthiness_directives": {"key": "ad_id"},
        "/ad_compliance": {"key": "compliance_id"},
        "/discrepancies": {"key": "discrepancy_id", "counter": "/discrepancy_seq", "counter_prefix": "disc_"},
        "/mel_deferrals": {"key": "deferral_id", "counter": "/deferral_seq", "counter_prefix": "mel_"},
        "/work_orders": {"key": "work_order_id", "counter": "/work_order_seq", "counter_pattern": r"WO-\d{4}-(\d{5})"},
        "/work_order_tasks": {"key": "task_id", "counter": "/task_seq", "counter_prefix": "task_"},
        "/maintenance_records": {"key": "record_id", "counter": "/record_seq", "counter_prefix": "mrec_"},
        "/parts": {"key": "part_id", "counter": "/part_seq", "counter_prefix": "part_"},
        "/components": {"key": "component_id", "counter": "/component_seq", "counter_prefix": "comp_"},
        "/tool_equipment": {"key": "equipment_id"},
        "/personnel": {"key": "person_id"},
    },
}

# --------------------------------------------------------------------------
# Deterministic date helpers
# --------------------------------------------------------------------------
SEED_TODAY = "2026-03-09"
SEED_NOW_ISO = "2026-03-09T14:22:07Z"

_MONTH_LENGTHS = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]


def _parse_iso(value: Optional[str]) -> Optional[date]:
    """Parse the leading ISO date from a string; None when unparseable."""
    if not value or not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _add_months(day: date, months: int) -> date:
    """Add calendar months to a date, clamping the day of month."""
    total = (day.year * 12 + day.month - 1) + months
    year = total // 12
    month = total % 12 + 1
    if month == 2 and year % 4 == 0 and (year % 100 != 0 or year % 400 == 0):
        last = 29
    else:
        last = _MONTH_LENGTHS[month - 1]
    return date(year, month, min(day.day, last))


def _hr(value: Optional[float]) -> Optional[float]:
    """Round an hours value to one decimal, preserving None."""
    return None if value is None else round(float(value), 1)


_MEL_INTERVAL_DAYS: Dict[str, int] = {"B": 3, "C": 10, "D": 120}
_MEL_CATEGORY_TEXT: Dict[str, str] = {
    "A": "as specified in the operator's MEL, excluding the day of discovery (MMEL Policy Letter 25)",
    "B": "3 consecutive calendar days, excluding the day of discovery (MMEL Policy Letter 25)",
    "C": "10 consecutive calendar days, excluding the day of discovery (MMEL Policy Letter 25)",
    "D": "120 consecutive calendar days, excluding the day of discovery (MMEL Policy Letter 25)",
}
_SERVICEABLE_CONDITIONS = {"new", "serviceable", "overhauled", "repaired"}

_ITEM_CITATIONS: Dict[str, str] = {
    "05-10-00": "14 CFR 91.409(a)",
    "05-20-00": "14 CFR 91.409(b)",
    "34-10-00": "14 CFR 91.411(a)(1)",
    "34-50-00": "14 CFR 91.413(a)",
    "25-60-00": "14 CFR 91.207(d)",
    "34-30-00": "14 CFR 91.171(b)",
    "72-50-00": "ICA Airworthiness Limitations Section, 14 CFR 23.1529",
    "61-10-00": "14 CFR 135.419(a); ICA Ch. 61-10-00",
}

# ==========================================================================
# Database schema
# ==========================================================================


class DeskProfile(BaseModel):
    """Singleton desk identity, simulated clock and policy windows."""

    desk_id: str = Field(default="desk_ksdl_01", description="Stable desk identifier.")
    certificate_holder_name: str = Field(default="Cactus Sky Aviation, LLC", description="Legal certificate holder.")
    part_135_certificate_number: str = Field(default="CS9A123M", description="FAA Part 135 air-carrier certificate number.")
    part_145_certificate_number: str = Field(default="XRXR418Y", description="FAA Part 145 repair-station certificate number.")
    repair_station_ratings: List[str] = Field(
        default=["airframe", "powerplant", "propeller", "radio", "instrument", "accessory"],
        description="Section 145.59 ratings held by the repair station.",
    )
    quality_control_manual_revision: str = Field(default="QCM Rev 14", description="Current quality-control-manual revision (14 CFR 145.211).")
    primary_fsdo: str = Field(default="Scottsdale FSDO", description="Governing Flight Standards District Office.")
    operating_base: str = Field(default="KSDL", description="Home airport ICAO code.")
    time_zone: str = Field(default="America/Phoenix", description="IANA time zone the clock is expressed in.")
    today: str = Field(default=SEED_TODAY, description="Simulated current date (ISO); mirrors the main current_time clock.")
    due_soon_policy: Dict[str, int] = Field(
        default={"hours_pct": 10, "cycles_pct": 10, "calendar_days": 30},
        description="Desk due-soon thresholds: percent of an hour/cycle interval and calendar days.",
    )
    inspection_overrun_tolerance_hours: int = Field(default=10, ge=0, description="Hours a 100-hour inspection may overrun en route (14 CFR 91.409(b)).")
    record_retention_years: int = Field(default=2, ge=0, description="Minimum work-order and maintenance-record retention (14 CFR 145.219).")
    ad_status_transfer_required: bool = Field(default=True, description="Whether AD compliance status transfers with the aircraft (14 CFR 91.417(b)(2)).")


class ReferenceTable(BaseModel):
    """One read-only code-table row."""

    table: str = Field(default="", description="Table name, e.g. mel_items or ata_chapters.")
    code: str = Field(default="", description="Code value within the table.")
    description: str = Field(default="", description="Human-readable meaning.")
    attributes: Dict[str, str] = Field(default={}, description="Table-specific attributes rendered as strings.")


class Customer(BaseModel):
    """Owner/operator whose aircraft the station maintains."""

    customer_id: str = Field(default="", description="Customer identifier, e.g. cust_00100.")
    name: str = Field(default="", description="Operator name.")
    account_type: AccountType = Field(default="part_135_carrier", description="Account type of the customer.")
    certificate_number: Optional[str] = Field(default=None, description="Operating certificate number, or null.")
    base_airport: str = Field(default="", description="Home airport code.")
    contact_name: str = Field(default="", description="Primary contact.")
    contact_phone: str = Field(default="", description="Contact phone.")
    contact_email: str = Field(default="", description="Contact email.")
    billing_terms: str = Field(default="", description="Billing terms text.")
    status: ActiveStatus = Field(default="active", description="active | inactive.")
    notes: str = Field(default="", description="Free-form notes.")


class Aircraft(BaseModel):
    """Root aggregate; every obligation hangs off it."""

    aircraft_id: str = Field(default="", description="Aircraft identifier, e.g. acft_208B0723.")
    tail_number: str = Field(default="N00000", pattern=r"^N[0-9]{1,5}[A-Z]{0,2}$", description="Registration N-number.")
    make: str = Field(default="", description="Manufacturer.")
    model: str = Field(default="", description="Model designation.")
    series: str = Field(default="", description="Series/variant name.")
    serial_number: str = Field(default="", description="Manufacturer serial number.")
    year_manufactured: int = Field(default=2000, ge=1900, description="Year of manufacture.")
    category: AircraftCategory = Field(default="airplane", description="airplane | rotorcraft.")
    engine_make: str = Field(default="", description="Engine manufacturer.")
    engine_model: str = Field(default="", description="Engine model.")
    engine_count: int = Field(default=1, ge=0, description="Number of engines.")
    mtow_lbs: int = Field(default=0, ge=0, description="Maximum takeoff weight in pounds.")
    customer_id: str = Field(default="", description="Owning/operating customer.")
    inspection_program_type: ProgramType = Field(default="manufacturer_chapter5", description="Approved inspection program type.")
    inspection_program_code: str = Field(default="", description="Approved program code, e.g. CAMP-208B.")
    maintenance_program_revision: str = Field(default="", description="Current program revision.")
    status: AircraftStatus = Field(default="in_service", description="in_service | in_maintenance | aog | out_of_service.")
    base_airport: str = Field(default="", description="Base airport code.")
    total_hours: float = Field(default=0.0, ge=0, description="Airframe total time in service, one decimal.")
    total_cycles: int = Field(default=0, ge=0, description="Airframe total landings/cycles.")
    tach_hours: float = Field(default=0.0, ge=0, description="Latest recorded tachometer reading.")
    hobbs_hours: float = Field(default=0.0, ge=0, description="Latest recorded Hobbs meter reading.")
    last_flight_date: Optional[str] = Field(default=None, description="Date of the most recent recorded flight.")
    airworthy: bool = Field(default=False, description="Derived dispatch gate; false while any blocker exists.")
    open_discrepancy_count: int = Field(default=0, ge=0, description="Derived count of open/deferred squawks.")
    open_mel_count: int = Field(default=0, ge=0, description="Derived count of open MEL deferrals.")
    created_at: str = Field(default=SEED_NOW_ISO, description="ISO creation timestamp.")
    updated_at: str = Field(default=SEED_NOW_ISO, description="ISO last-update timestamp.")


class FlightSegment(BaseModel):
    """Utilization ledger row; the only record that advances hours/cycles."""

    segment_id: str = Field(default="", description="Segment identifier.")
    aircraft_id: str = Field(default="", description="Aircraft flown.")
    flight_date: str = Field(default="", description="Flight date (ISO).")
    departure_airport: str = Field(default="", description="Departure airport code.")
    arrival_airport: str = Field(default="", description="Arrival airport code.")
    hours_flown: float = Field(default=0.0, ge=0, description="Block/flight hours.")
    cycles: int = Field(default=0, ge=0, description="Landings/cycles added.")
    tach_start: Optional[float] = Field(default=None, description="Tachometer at start of segment.")
    tach_end: Optional[float] = Field(default=None, description="Tachometer at end of segment.")
    recorded_by_person_id: Optional[str] = Field(default=None, description="Person who posted the segment.")
    recorded_at: str = Field(default=SEED_NOW_ISO, description="ISO timestamp of posting.")


class InspectionProgramItem(BaseModel):
    """Reference-grade definition of one task in an approved inspection program."""

    item_id: str = Field(default="", description="Program item identifier.")
    program_code: str = Field(default="", description="Owning program code.")
    ata_chapter: str = Field(default="05", description="ATA iSpec 2200 chapter.")
    task_code: str = Field(default="", description="Program task code, e.g. 05-10-00.")
    title: str = Field(default="", description="Task title.")
    interval_hours: Optional[int] = Field(default=None, ge=0, description="Hours interval, or null.")
    interval_cycles: Optional[int] = Field(default=None, ge=0, description="Cycles interval, or null.")
    interval_months: Optional[int] = Field(default=None, ge=0, description="Calendar-month interval, or null.")
    initial_due_hours: Optional[int] = Field(default=None, ge=0, description="First-due hours for the item.")
    tolerance_hours: int = Field(default=0, ge=0, description="Allowed overrun hours; 0 for mandatory ALS items.")
    mandatory: bool = Field(default=True, description="True for airworthiness-limitation items.")
    reference: str = Field(default="", description="Source document, e.g. ICA Ch. 05-10-00.")


class AircraftMaintenanceItem(BaseModel):
    """Per-aircraft state of one inspection-program item."""

    status_id: str = Field(default="", description="Per-aircraft item state identifier.")
    aircraft_id: str = Field(default="", description="Owning aircraft.")
    item_id: str = Field(default="", description="Program item definition.")
    last_accomplished_date: Optional[str] = Field(default=None, description="Date last accomplished.")
    last_accomplished_hours: Optional[float] = Field(default=None, description="Airframe hours at last accomplishment.")
    last_accomplished_cycles: Optional[int] = Field(default=None, ge=0, description="Airframe cycles at last accomplishment.")
    next_due_hours: Optional[float] = Field(default=None, description="Derived hours due, or null.")
    next_due_cycles: Optional[int] = Field(default=None, ge=0, description="Derived cycles due, or null.")
    next_due_date: Optional[str] = Field(default=None, description="Derived calendar due, or null.")
    work_order_id: Optional[str] = Field(default=None, description="Work order that last accomplished it.")
    status: MaintenanceItemStatus = Field(default="compliant", description="compliant | due_soon | overdue.")


class AirworthinessDirective(BaseModel):
    """Seeded FAA AD catalog entry in standard AD format."""

    ad_id: str = Field(default="", description="AD catalog identifier.")
    ad_number: str = Field(default="", description="FAA AD number, YYYY-GG-NN.")
    federal_register_docket: str = Field(default="", description="Federal Register docket number.")
    effective_date: str = Field(default="", description="AD effective date (ISO).")
    category: AdCategory = Field(default="airframe", description="airframe | powerplant | propeller | appliance | avionics.")
    subject: str = Field(default="", description="Short subject line.")
    make: str = Field(default="*", description="Applicable make, or * for all.")
    model: str = Field(default="*", description="Applicable model list, or * for all.")
    applicability: str = Field(default="", description="Applicability text including serial ranges.")
    ata_chapter: str = Field(default="05", description="ATA chapter of the affected system.")
    compliance_type: ComplianceType = Field(default="one_time", description="one_time | repetitive.")
    interval_hours: Optional[int] = Field(default=None, ge=0, description="Repetitive hours TIS interval, or null.")
    interval_cycles: Optional[int] = Field(default=None, ge=0, description="Repetitive cycles interval, or null.")
    interval_months: Optional[int] = Field(default=None, ge=0, description="Repetitive calendar-month interval, or null.")
    initial_compliance: str = Field(default="", description="Initial compliance phrase.")
    required_action: str = Field(default="", description="Required action text.")
    referenced_document: str = Field(default="", description="Referenced SB/ICA.")
    supersedes: Optional[str] = Field(default=None, description="AD number this supersedes, or null.")
    superseded_by: Optional[str] = Field(default=None, description="AD number that supersedes this, or null.")
    emergency: bool = Field(default=False, description="Whether the AD was issued as an emergency AD.")


class AdCompliance(BaseModel):
    """Per-aircraft x AD compliance state (the transferable Part 39 record)."""

    compliance_id: str = Field(default="", description="Compliance record identifier.")
    aircraft_id: str = Field(default="", description="Aircraft.")
    ad_id: str = Field(default="", description="AD catalog entry.")
    applicability: AdApplicability = Field(default="applicable", description="applicable | not_applicable | undetermined.")
    status: AdStatus = Field(default="not_complied", description="not_complied | complied | overdue | not_applicable.")
    method_of_compliance: str = Field(default="", description="Narrative of how the AD was accomplished.")
    last_complied_date: Optional[str] = Field(default=None, description="Date of last compliance.")
    last_complied_hours: Optional[float] = Field(default=None, description="Airframe hours at last compliance.")
    last_complied_cycles: Optional[int] = Field(default=None, ge=0, description="Airframe cycles at last compliance.")
    next_due_date: Optional[str] = Field(default=None, description="Derived calendar due for repetitive AD, or null.")
    next_due_hours: Optional[float] = Field(default=None, description="Derived hours due, or null.")
    next_due_cycles: Optional[int] = Field(default=None, ge=0, description="Derived cycles due, or null.")
    terminating: bool = Field(default=False, description="True when a one-time AD is complied and has no further due.")
    approved_by_person_id: Optional[str] = Field(default=None, description="Authorized approver of the compliance.")
    work_order_id: Optional[str] = Field(default=None, description="Work order that accomplished the AD.")
    record_reference: Optional[str] = Field(default=None, description="Maintenance record reference.")
    notes: str = Field(default="", description="Notes; mandatory for not_applicable.")


class Discrepancy(BaseModel):
    """Squawk reported against an aircraft."""

    discrepancy_id: str = Field(default="", description="Squawk identifier.")
    aircraft_id: str = Field(default="", description="Aircraft.")
    reported_date: str = Field(default="", description="Report date (ISO).")
    reported_by_person_id: Optional[str] = Field(default=None, description="Reporting person, or null.")
    reported_by_role: ReporterRole = Field(default="flight_crew", description="flight_crew | mechanic | inspection.")
    reported_aircraft_hours: float = Field(default=0.0, ge=0, description="Aircraft hours at report.")
    reported_aircraft_cycles: int = Field(default=0, ge=0, description="Aircraft cycles at report.")
    ata_chapter: str = Field(default="", description="ATA chapter of the affected system.")
    description: str = Field(default="", description="Squawk description.")
    severity: DiscrepancySeverity = Field(default="minor", description="minor | major | grounding.")
    status: DiscrepancyStatus = Field(default="open", description="open | deferred | corrected | closed.")
    mel_deferral_id: Optional[str] = Field(default=None, description="Linked MEL deferral, or null.")
    correction_work_order_id: Optional[str] = Field(default=None, description="Work order that corrected it.")
    corrected_date: Optional[str] = Field(default=None, description="Date corrected.")
    correction_description: Optional[str] = Field(default=None, description="What was done to correct it.")
    closed_by_person_id: Optional[str] = Field(default=None, description="Person who closed it.")


class MelDeferral(BaseModel):
    """Minimum-Equipment-List deferral with its derived legal due date."""

    deferral_id: str = Field(default="", description="Deferral identifier, e.g. mel_0041.")
    discrepancy_id: str = Field(default="", description="Deferred squawk.")
    aircraft_id: str = Field(default="", description="Aircraft.")
    mel_reference: str = Field(default="", description="MMEL/operator MEL reference text.")
    mel_item_code: str = Field(default="", description="MEL item code validated against reference data.")
    mel_category: MelCategory = Field(default="C", description="A | B | C | D.")
    interval_specified_days: Optional[int] = Field(default=None, ge=0, description="Operator-specified interval, mandatory for Category A.")
    deferred_date: str = Field(default="", description="Date of deferral (day of discovery, excluded from the interval).")
    due_date: str = Field(default="", description="Derived last legal day.")
    days_remaining: int = Field(default=0, description="Derived days from desk today to due_date.")
    operational_restrictions: List[str] = Field(default=[], description="Restrictions that travel with the deferral.")
    placard_required: bool = Field(default=True, description="Whether a cockpit placard is required.")
    authorized_by_person_id: Optional[str] = Field(default=None, description="Authorizing person.")
    status: MelStatus = Field(default="open", description="open | closed | expired.")
    closed_date: Optional[str] = Field(default=None, description="Date closed.")
    closed_by_person_id: Optional[str] = Field(default=None, description="Person who closed it.")
    work_order_id: Optional[str] = Field(default=None, description="Work order that corrected the underlying defect.")


class WorkOrder(BaseModel):
    """The unit of maintenance execution."""

    work_order_id: str = Field(default="", description="Work order number, WO-YYYY-NNNNN.")
    customer_id: str = Field(default="", description="Billed customer.")
    aircraft_id: str = Field(default="", description="Aircraft worked on.")
    work_order_type: WorkOrderType = Field(default="scheduled_inspection", description="Work order type.")
    opened_date: str = Field(default="", description="Date opened.")
    opened_by_person_id: Optional[str] = Field(default=None, description="Person who opened it.")
    promised_date: Optional[str] = Field(default=None, description="Promised completion date, or null.")
    status: WorkOrderStatus = Field(default="open", description="open | in_progress | awaiting_parts | awaiting_inspection | closed | cancelled.")
    description: str = Field(default="", description="Work order description.")
    aircraft_hours_at_open: float = Field(default=0.0, ge=0, description="Aircraft hours snapshot at open.")
    aircraft_cycles_at_open: int = Field(default=0, ge=0, description="Aircraft cycles snapshot at open.")
    discrepancy_ids: List[str] = Field(default=[], description="Squawks this order addresses.")
    labor_hours_total: float = Field(default=0.0, ge=0, description="Summed task labor hours.")
    parts_cost_usd: float = Field(default=0.0, ge=0, description="Parts cost in USD.")
    labor_cost_usd: float = Field(default=0.0, ge=0, description="Labor cost in USD.")
    rts_record_id: Optional[str] = Field(default=None, description="Return-to-service maintenance record, or null.")
    closed_date: Optional[str] = Field(default=None, description="Date closed.")
    closed_by_person_id: Optional[str] = Field(default=None, description="Person who closed it.")


class WorkOrderTask(BaseModel):
    """A single inspect/repair/AD/replacement action with its signature content."""

    task_id: str = Field(default="", description="Task identifier.")
    work_order_id: str = Field(default="", description="Parent work order.")
    sequence: int = Field(default=1, ge=0, description="Ordering within the work order.")
    task_type: TaskType = Field(default="inspection", description="Task type.")
    description: str = Field(default="", description="Task description.")
    ata_chapter: str = Field(default="05", description="ATA chapter.")
    source_item_id: Optional[str] = Field(default=None, description="Originating inspection-program item, or null.")
    source_ad_id: Optional[str] = Field(default=None, description="Originating AD, or null.")
    required: bool = Field(default=True, description="Whether the task is mandatory.")
    status: TaskStatus = Field(default="open", description="open | accomplished | deferred | not_applicable.")
    performed_by_person_id: Optional[str] = Field(default=None, description="Signing person.")
    performed_date: Optional[str] = Field(default=None, description="Date performed.")
    aircraft_hours_at_accomplishment: Optional[float] = Field(default=None, description="Aircraft hours at accomplishment.")
    aircraft_cycles_at_accomplishment: Optional[int] = Field(default=None, ge=0, description="Aircraft cycles at accomplishment.")
    labor_hours: float = Field(default=0.0, ge=0, description="Labor hours charged.")
    certificate_number: Optional[str] = Field(default=None, description="Signer certificate number.")
    certificate_kind: Optional[CertificateKind] = Field(default=None, description="mechanic | repairman | inspection_authorization.")
    skill_scope: SkillScope = Field(default="airframe", description="Skill scope the signer must hold.")
    parts_used: List[Dict[str, str]] = Field(default=[], description="Parts consumed, each with part_id and quantity.")
    findings: str = Field(default="", description="Findings narrative.")


class MaintenanceRecord(BaseModel):
    """The Section 43.9/43.11 record written for every accomplishment."""

    record_id: str = Field(default="", description="Record identifier, e.g. mrec_000918.")
    aircraft_id: str = Field(default="", description="Aircraft.")
    component_id: Optional[str] = Field(default=None, description="Component for component records, else null.")
    work_order_id: Optional[str] = Field(default=None, description="Originating work order.")
    task_id: Optional[str] = Field(default=None, description="Originating task, or null.")
    record_type: RecordType = Field(default="maintenance", description="Record type.")
    description_of_work: str = Field(default="", description="Section 43.9(a)(1) work description.")
    completion_date: str = Field(default="", description="Section 43.9(a)(2) completion date.")
    aircraft_total_hours: float = Field(default=0.0, ge=0, description="Aircraft total hours at completion.")
    aircraft_total_cycles: int = Field(default=0, ge=0, description="Aircraft total cycles at completion.")
    performed_by_person_id: Optional[str] = Field(default=None, description="Person who performed the work.")
    approved_by_person_id: Optional[str] = Field(default=None, description="Person who approved/returned to service.")
    name_of_person: str = Field(default="", description="Section 43.9(a)(3) signer name.")
    certificate_number: str = Field(default="", description="Section 43.9(a)(3) certificate number.")
    kind_of_certificate: str = Field(default="", description="Kind of certificate held.")
    inspection_scope: Optional[str] = Field(default=None, description="Scope for inspection records.")
    inspection_items_checked: List[str] = Field(default=[], description="Items checked for inspection records.")
    rts_statement: str = Field(default="", description="Section 43.9(a)(4)/43.11(a)(6) certification text.")
    form_337_required: bool = Field(default=False, description="Whether a Form 337 is required.")
    form_337_reference: Optional[str] = Field(default=None, description="Form 337 reference when required.")
    logbook: Logbook = Field(default="airframe", description="airframe | engine_1 | propeller_1 | component.")
    regulatory_citations: List[str] = Field(default=[], description="Regulations cited by the record.")
    created_at: str = Field(default=SEED_NOW_ISO, description="ISO timestamp.")


class Part(BaseModel):
    """Stock article with certification, condition and life/shelf tracking."""

    part_id: str = Field(default="", description="Stock identifier.")
    part_number: str = Field(default="", description="Manufacturer part number.")
    serial_number: Optional[str] = Field(default=None, description="Serial number, or null for bulk.")
    description: str = Field(default="", description="Part description.")
    manufacturer: str = Field(default="", description="Manufacturer.")
    ata_chapter: str = Field(default="", description="ATA chapter.")
    part_category: PartCategory = Field(default="standard", description="life_limited | shelf_life_limited | standard | expendable.")
    condition: PartCondition = Field(default="new", description="Condition of the article.")
    quantity: int = Field(default=0, ge=0, description="On-hand quantity.")
    unit_of_measure: str = Field(default="EA", description="Unit, typically EA.")
    bin_location: str = Field(default="", description="Storage bin.")
    certification_type: CertificationType = Field(default="FAA 8130-3", description="Certification document type (AC 20-62E).")
    release_document_number: Optional[str] = Field(default=None, description="Release document tracking number.")
    approving_repair_station: str = Field(default="", description="Station that released the article.")
    status_work: StatusWork = Field(default="NEW", description="NEW | OVERHAULED | REPAIRED | MODIFIED | INSPECTED.")
    manufacture_date: Optional[str] = Field(default=None, description="Manufacture date.")
    cure_date: Optional[str] = Field(default=None, description="Cure/manufacture baseline for shelf life.")
    shelf_life_months: Optional[int] = Field(default=None, ge=0, description="Shelf life in months from cure_date.")
    expiration_date: Optional[str] = Field(default=None, description="Derived cure_date + shelf_life_months, or null.")
    life_limit_hours: Optional[int] = Field(default=None, ge=0, description="Hours life limit for life-limited articles.")
    life_limit_cycles: Optional[int] = Field(default=None, ge=0, description="Cycles life limit.")
    hours_since_new: float = Field(default=0.0, ge=0, description="Hours since new.")
    cycles_since_new: int = Field(default=0, ge=0, description="Cycles since new.")
    hours_since_overhaul: float = Field(default=0.0, ge=0, description="Hours since last overhaul.")
    cycles_since_overhaul: int = Field(default=0, ge=0, description="Cycles since last overhaul.")
    received_date: Optional[str] = Field(default=None, description="Date received into stock.")
    received_by_person_id: Optional[str] = Field(default=None, description="Receiver.")
    airworthiness_tag_verified: bool = Field(default=False, description="Whether the 8130-3/tag has been verified; unverified blocks installation.")
    quarantined: bool = Field(default=False, description="Whether the article is quarantined; blocks installation.")
    quarantine_reason: Optional[str] = Field(default=None, description="Reason for quarantine.")
    notes: str = Field(default="", description="Notes.")


class Component(BaseModel):
    """Installation-history record of one article on one aircraft."""

    component_id: str = Field(default="", description="Component identifier, e.g. comp_00318.")
    aircraft_id: str = Field(default="", description="Installed aircraft.")
    part_id: str = Field(default="", description="Source stock article.")
    part_number: str = Field(default="", description="Part number snapshot.")
    serial_number: Optional[str] = Field(default=None, description="Serial number snapshot.")
    description: str = Field(default="", description="Description.")
    ata_chapter: str = Field(default="", description="ATA chapter.")
    position: str = Field(default="", description="Installation position.")
    installation_date: str = Field(default="", description="Installation date.")
    installation_aircraft_hours: float = Field(default=0.0, ge=0, description="Aircraft hours at installation.")
    installation_aircraft_cycles: int = Field(default=0, ge=0, description="Aircraft cycles at installation.")
    installed_by_work_order_id: Optional[str] = Field(default=None, description="Work order of installation.")
    installed_by_person_id: Optional[str] = Field(default=None, description="Installer.")
    current_hours_since_new: float = Field(default=0.0, ge=0, description="Accrued hours since new.")
    current_cycles_since_new: int = Field(default=0, ge=0, description="Accrued cycles since new.")
    current_hours_since_overhaul: float = Field(default=0.0, ge=0, description="Accrued hours since overhaul.")
    current_cycles_since_overhaul: int = Field(default=0, ge=0, description="Accrued cycles since overhaul.")
    life_limit_hours: Optional[int] = Field(default=None, ge=0, description="Hours limit from the ALS.")
    life_limit_cycles: Optional[int] = Field(default=None, ge=0, description="Cycles limit from the ALS.")
    remaining_hours: Optional[float] = Field(default=None, description="Derived limit minus current hours.")
    remaining_cycles: Optional[int] = Field(default=None, description="Derived limit minus current cycles.")
    percent_life_remaining: float = Field(default=100.0, description="Derived percentage of life remaining.")
    status: ComponentStatus = Field(default="installed", description="installed | removed.")
    removal_date: Optional[str] = Field(default=None, description="Removal date.")
    removal_reason: Optional[str] = Field(default=None, description="Reason for removal.")
    removal_work_order_id: Optional[str] = Field(default=None, description="Work order of removal.")
    maintenance_record_id: Optional[str] = Field(default=None, description="Record documenting the installation/removal.")


class ToolEquipment(BaseModel):
    """Calibration-controlled test and measurement equipment."""

    equipment_id: str = Field(default="", description="Equipment identifier.")
    description: str = Field(default="", description="Equipment description.")
    manufacturer: str = Field(default="", description="Manufacturer.")
    model: str = Field(default="", description="Model.")
    serial_number: str = Field(default="", description="Serial number.")
    calibration_required: bool = Field(default=True, description="Whether calibration is required.")
    calibration_interval_months: int = Field(default=12, ge=0, description="Calibration interval per QCM, default 12.")
    last_calibration_date: Optional[str] = Field(default=None, description="Date last calibrated.")
    next_calibration_due: Optional[str] = Field(default=None, description="Derived next calibration date.")
    calibration_provider: str = Field(default="", description="Calibration provider.")
    certificate_reference: str = Field(default="", description="Calibration certificate reference.")
    tolerance: str = Field(default="", description="Stated tolerance.")
    status: EquipmentStatus = Field(default="serviceable", description="serviceable | out_of_calibration | in_repair.")
    location: str = Field(default="", description="Physical location.")


class AuthorizedPersonnel(BaseModel):
    """Certificated staff whose ratings and authorizations gate signatures."""

    person_id: str = Field(default="", description="Person identifier, e.g. per_0042.")
    full_name: str = Field(default="", description="Full name.")
    employee_number: str = Field(default="", description="Employee number.")
    role: PersonRole = Field(default="mechanic", description="Role within the organization.")
    certificate_type: CertificateType = Field(default="mechanic", description="mechanic | repairman | none.")
    certificate_number: Optional[str] = Field(default=None, description="Certificate number.")
    ratings: List[str] = Field(default=[], description="airframe | powerplant ratings held.")
    inspection_authorization: bool = Field(default=False, description="Whether the person holds an inspection authorization.")
    ia_expiration_date: Optional[str] = Field(default=None, description="IA expiration; recurs every 31 March (14 CFR 65.91(c)).")
    part_145_authorized_rts: bool = Field(default=False, description="Whether authorized to return to service under 14 CFR 145.157.")
    rts_scope: List[str] = Field(default=[], description="Scopes the person may return to service.")
    status: ActiveStatus = Field(default="active", description="active | inactive.")
    hire_date: Optional[str] = Field(default=None, description="Hire date.")


# --------------------------------------------------------------------------
# Deterministic fixture data
# --------------------------------------------------------------------------
_CUSTOMER_ROWS = [
    ("cust_00100", "Cactus Sky Aviation, LLC", "part_135_carrier", "CS9A123M", "KSDL", "Dana Whitfield", "+1-480-555-0100", "ops@cactussky.example", "Net 30"),
    ("cust_00101", "Sedona Air Tours, LLC", "part_135_carrier", "SR9A441K", "KSEZ", "Marta Lindqvist", "+1-928-555-0141", "ops@sedonaair.example", "Net 30"),
    ("cust_00102", "Grand Canyon Helicopters, Inc.", "part_135_carrier", "GC8A220J", "KGCN", "Hector Alvarez", "+1-928-555-0188", "mx@gcanlz.example", "Net 45"),
    ("cust_00103", "Desert Wings Flying Club", "flight_school", None, "KDVT", "Bonnie Tran", "+1-602-555-0113", "club@desertwings.example", "Net 15"),
    ("cust_00104", "Arizona DPS Air Rescue Unit", "public_agency", None, "KPHX", "Sgt. Ray Colvin", "+1-602-555-0199", "airrescue@azdps.example", "Government"),
    ("cust_00105", "Flagstaff MedFlight, LLC", "part_135_carrier", "MF3A778H", "KFLG", "Dr. Amanda Rosales", "+1-928-555-0177", "ops@flagmedflight.example", "Net 30"),
    ("cust_00106", "Sonoran Aerial Survey, Inc.", "part_91_owner", None, "KTUS", "Peter Nakamura", "+1-520-555-0155", "survey@sonoran.example", "Net 30"),
    ("cust_00107", "Mesa Aero Club", "flight_school", None, "KFFZ", "Karen Boatwright", "+1-480-555-0166", "club@mesaaero.example", "Net 15"),
    ("cust_00108", "Prescott Valley Skydiving, LLC", "part_135_carrier", "PV6A912D", "KPRC", "Wes Harlan", "+1-928-555-0122", "jump@pvskydive.example", "Net 30"),
    ("cust_00109", "Tucson Corporate Jet Management, LLC", "part_91_owner", None, "KTUS", "Ingrid Solberg", "+1-520-555-0133", "mx@tcjm.example", "Net 45"),
    ("cust_00110", "Yuma Agricultural Air, LLC", "part_137_operator", "YU1A305T", "KNYL", "Sal Galindo", "+1-928-555-0144", "dispatch@yumaag.example", "Net 30"),
    ("cust_00111", "Northern Arizona Charter, LLC", "part_135_carrier", "NA4A660L", "KFLG", "Cody Redhorse", "+1-928-555-0150", "ops@nazcharter.example", "Net 30"),
]

# aircraft_id, tail, make, model, series, sn, year, category, eng make, eng model, eng count, mtow,
# customer, program type, program code, revision, status, base, hours, cycles, hobbs, last flight
_AIRCRAFT_ROWS = [
    ("acft_208B0723", "N735TR", "Cessna", "208B", "Grand Caravan EX", "208B-0723", 2013, "airplane",
     "Pratt & Whitney Canada", "PT6A-140", 1, 8807, "cust_00100", "aaip", "CAMP-208B", "CAMP rev 27",
     "in_service", "KSDL", 7342.8, 6120, 9884.2, "2026-03-06"),
    ("acft_R44_10234", "N442RA", "Robinson", "R44", "Raven II", "10234", 2015, "rotorcraft",
     "Lycoming", "IO-540-AE1A5", 1, 2500, "cust_00102", "progressive", "PROG-R44", "PROG rev 9",
     "in_service", "KGCN", 3210.4, 4120, 4180.6, "2026-03-05"),
    ("acft_PC12_1745", "N585PC", "Pilatus", "PC-12/47E", "PC-12/47E", "1745", 2019, "airplane",
     "Pratt & Whitney Canada", "PT6A-67P", 1, 10450, "cust_00111", "manufacturer_chapter5", "CAMP-PC12", "CAMP rev 12",
     "in_service", "KFLG", 5120.6, 3980, 6012.4, "2026-03-07"),
    ("acft_B200_1412", "N220KA", "Beechcraft", "B200", "King Air B200", "BB-1412", 2008, "airplane",
     "Pratt & Whitney Canada", "PT6A-42", 2, 12500, "cust_00105", "aaip", "CAMP-B200", "CAMP rev 31",
     "in_maintenance", "KFLG", 10240.2, 8410, 12480.9, "2026-03-02"),
    ("acft_172S_8821", "N622DW", "Cessna", "172S", "Skyhawk SP", "172S-8821", 2011, "airplane",
     "Lycoming", "IO-360-L2A", 1, 2550, "cust_00103", "manufacturer_chapter5", "PROG-172S", "PROG rev 6",
     "in_service", "KDVT", 4120.9, 11230, 5220.1, "2026-03-08"),
    ("acft_PA31_7788", "N310PV", "Piper", "PA-31-350", "Chieftain", "31-7788", 1979, "airplane",
     "Lycoming", "TIO-540-J2BD", 2, 7000, "cust_00108", "manufacturer_chapter5", "PROG-PA31", "PROG rev 11",
     "in_service", "KPRC", 8890.1, 6120, 10044.5, "2026-03-04"),
    ("acft_CJ3_5234", "N525CJ", "Cessna", "525", "CJ3", "525-5234", 2016, "airplane",
     "Williams", "FJ44-3A", 2, 13870, "cust_00109", "manufacturer_chapter5", "CAMP-CJ3", "CAMP rev 8",
     "in_service", "KTUS", 2980.4, 1860, 3410.7, "2026-03-08"),
    ("acft_H125_3310", "N125GC", "Airbus Helicopters", "H125", "AS350B3e", "3310", 2017, "rotorcraft",
     "Safran", "Arriel 2D", 1, 4960, "cust_00102", "manufacturer_chapter5", "CAMP-H125", "CAMP rev 5",
     "aog", "KGCN", 4120.0, 5210, 4890.3, "2026-03-01"),
]

_PROGRAM_ITEM_SPECS = [
    ("annual", "05", "05-10-00", "Annual inspection", None, None, 12, 0, True, "ICA Ch. 05-10-00"),
    ("hundred_hour", "05", "05-20-00", "100-hour inspection", 100, None, None, 10, True, "ICA Ch. 05-20-00"),
    ("altimeter_static", "34", "34-10-00", "Altimeter and static system test", None, None, 24, 0, True, "ICA Ch. 34-10-00"),
    ("transponder", "34", "34-50-00", "Transponder test", None, None, 24, 0, True, "ICA Ch. 34-50-00"),
    ("elt_inspection", "25", "25-60-00", "ELT inspection", None, None, 12, 0, True, "ICA Ch. 25-60-00"),
    ("vor_check", "34", "34-30-00", "VOR operational check", None, None, 1, 0, False, "ICA Ch. 34-30-00"),
    ("hot_section", "72", "72-50-00", "Engine hot section inspection", 1800, None, None, 0, True, "ICA Ch. 72-50-00"),
    ("propeller_overhaul", "61", "61-10-00", "Propeller overhaul", 2400, None, None, 0, True, "ICA Ch. 61-10-00"),
]

# item code -> (basis kind, fraction of the interval already elapsed)
_ITEM_PROFILE = {
    "annual": ("months", 0.98),
    "hundred_hour": ("hours", 0.92),
    "altimeter_static": ("months", 0.93),
    "transponder": ("months", 0.90),
    "elt_inspection": ("months", 0.77),
    "vor_check": ("months", 0.50),
    "hot_section": ("hours", 0.45),
    "propeller_overhaul": ("hours", 0.92),
}

# ad_id, number, docket, effective, category, subject, make, model, applicability, ata,
# compliance_type, interval_hours, interval_cycles, interval_months, initial, action, document,
# supersedes, superseded_by, emergency
_AD_ROWS = [
    ("ad_2024_06_03", "2024-06-03", "FAA-2024-0521", "2024-08-15", "airframe",
     "Main rotor blade spar strap eddy-current inspection", "Robinson", "R44",
     "Robinson R44 helicopters, all serial numbers.", "62", "repetitive", 1200, None, None,
     "within 100 hours TIS after the effective date",
     "Perform an eddy-current inspection of the main rotor blade spar strap for cracks and corrosion.",
     "Robinson SB-74", None, None, False),
    ("ad_2023_21_12", "2023-21-12", "FAA-2023-1104", "2023-11-06", "appliance",
     "Pitot-static heating element bonding", "Pilatus", "PC-12/47E",
     "Pilatus PC-12/47E airplanes, s/n 545 through 1900.", "30", "one_time", None, None, None,
     "within 120 days after the effective date",
     "Bond the pitot-static heating element per the referenced service bulletin.",
     "Pilatus SB-30-012", None, None, False),
    ("ad_2023_14_05", "2023-14-05", "FAA-2023-0417", "2024-02-01", "airframe",
     "Fuselage skin lap-joint inspection", "Cessna", "208B",
     "Cessna 208B airplanes, s/n 208B-0001 through 208B-1200.", "53", "repetitive", 2400, None, 24,
     "within 100 hours TIS after the effective date",
     "Inspect the fuselage skin lap joints for cracking and corrosion; repair per the referenced bulletins.",
     "Cessna SB-208-53-06", None, None, False),
    ("ad_2022_09_11", "2022-09-11", "FAA-2022-0812", "2022-06-20", "airframe",
     "Fuel quantity indicating system wiring chafe", "Piper", "PA-31-350",
     "Piper PA-31-350 airplanes, all serial numbers.", "28", "repetitive", 500, None, None,
     "within 200 hours TIS after the effective date",
     "Inspect the fuel quantity indicating system wiring for chafing and replace damaged wiring.",
     "Piper SB-795", None, None, False),
    ("ad_2021_18_07", "2021-18-07", "FAA-2021-1510", "2021-10-04", "powerplant",
     "PT6A compressor turbine blade inspection", "Pratt & Whitney Canada", "208B,B200,1900D,PC-12/47E",
     "PT6A series engines installed on the listed models.", "72", "repetitive", 3000, None, None,
     "within 300 hours TSO after the effective date",
     "Borescope-inspect the compressor turbine blades for damage and replace the turbine as required.",
     "P&WC SB-14401", None, None, False),
    ("ad_2020_25_10", "2020-25-10", "FAA-2020-2007", "2020-12-14", "airframe",
     "Wing spar lower cap corrosion", "Piper", "PA-28-181,PA-31-350",
     "Piper PA-28-181 and PA-31-350 airplanes.", "57", "repetitive", 100, None, None,
     "within 100 hours TIS after the effective date",
     "Inspect the wing spar lower cap for corrosion; treat and refinish or replace.",
     "Piper SB-1012", None, None, False),
    ("ad_2020_04_02", "2020-04-02", "FAA-2020-0311", "2020-03-02", "appliance",
     "Seat rail track replacement", "*", "*",
     "All affected airplanes equipped with the listed seat rail tracks.", "25", "one_time", None, None, None,
     "within 24 months after the effective date",
     "Replace the affected seat rail track assemblies.", "FAA-approved seat rail kit", "2018-22-04", None, False),
    ("ad_2019_22_09", "2019-22-09", "FAA-2019-1810", "2019-11-18", "airframe",
     "Aileron cable turnbuckle inspection", "*", "*",
     "All airplanes with the affected aileron cable turnbuckles installed.", "27", "repetitive", 100, None, None,
     "within 100 hours TIS after the effective date",
     "Inspect the aileron cable turnbuckles for cracks and security.", "AC 43.13-1B Ch. 7", None, None, False),
    ("ad_2018_11_04", "2018-11-04", "FAA-2018-0933", "2018-06-05", "airframe",
     "Landing gear actuator seal replacement", "*", "208B,B200,1900D,525,PA-31-350,PC-12/47E",
     "Airplanes with the affected landing gear actuator assemblies.", "32", "repetitive", 1500, None, None,
     "within 500 hours TIS after the effective date",
     "Replace the landing gear actuator seals.", "SB 32-1188", None, None, False),
    ("ad_2017_05_09", "2017-05-09", "FAA-2017-0411", "2017-03-21", "powerplant",
     "Engine mount corrosion inspection", "*", "*",
     "All reciprocating and turbine engine installations on the affected models.", "71", "repetitive", 100, None, 12,
     "within 100 hours TIS or 12 months, whichever occurs first",
     "Inspect the engine mount for corrosion; refinish or replace.", "AC 43.13-1B Ch. 6", None, None, False),
    ("ad_2015_19_08", "2015-19-08", "FAA-2015-1102", "2015-10-07", "propeller",
     "Propeller blade eddy-current inspection", "*", "208B,B200,1900D,PA-31-350",
     "Propeller blades installed on the affected models.", "61", "repetitive", 1000, None, None,
     "within 200 hours TIS after the effective date",
     "Eddy-current inspect the propeller blades for cracks.", "Hartzell SB-61-118", None, None, False),
    ("ad_2012_07_03", "2012-07-03", "FAA-2012-0610", "2012-06-11", "appliance",
     "Static line chafing", "*", "*",
     "Airplanes with static lines routed through the affected fuselage stations.", "25", "repetitive", None, None, 24,
     "within 12 months after the effective date",
     "Inspect the static line for chafing and install protective grommets as required.",
     "FAA-approved repair", None, None, False),
    ("ad_2010_14_11", "2010-14-11", "FAA-2010-1004", "2010-08-02", "powerplant",
     "Oil cooler hose replacement", "*", "*",
     "Engine installations with the affected oil cooler hoses.", "79", "repetitive", 500, None, None,
     "within 100 hours TIS after the effective date",
     "Replace the oil cooler hoses.", "SB 79-0221", None, None, False),
    ("ad_2009_18_05", "2009-18-05", "FAA-2009-0911", "2009-10-01", "airframe",
     "Fuel bladder replacement", "*", "172S,PA-28-181,R44",
     "Airplanes and rotorcraft with the affected fuel bladders installed.", "28", "repetitive", None, None, 60,
     "within 60 months after the effective date",
     "Replace the fuel bladders.", "SB 28-0143", None, None, False),
]

# code, title, category, relief conditions, applicable models ("" means all models)
_MEL_ROWS = [
    ("21-31-01", "Pressurization system", "B", ["Cabin altitude must remain below 10,000 ft", "Flight above FL 250 prohibited"], "208B,PC-12/47E,525,B200,1900D"),
    ("22-11-01", "Autopilot", "C", ["Autopilot must be placarded inoperative", "Single-pilot IFR prohibited"], ""),
    ("23-11-01", "VHF comm #2", "C", ["Operations in Class B airspace prohibited"], ""),
    ("24-31-01", "DC generation", "C", ["Non-essential electrical loads shed"], ""),
    ("24-38-01", "Static inverter", "B", ["Standby instrument power verified before flight"], "PC-12/47E,525,B200,1900D"),
    ("25-60-01", "Emergency equipment", "B", ["Passenger briefing amended"], ""),
    ("26-20-01", "Engine fire detection", "A", ["Daily fire-detection functional check required"], "208B,B200,PC-12/47E,R44,H125"),
    ("28-20-01", "Fuel quantity indicating", "C", ["Fuel load verified by dipstick before each departure"], ""),
    ("30-31-01", "Pitot heat", "B", ["Flight into known icing prohibited"], ""),
    ("31-31-01", "Flight data / recording system", "A", ["Operations under Part 135 revenue flight prohibited"], "525,B200,1900D"),
    ("32-40-01", "Anti-skid system", "B", ["Flight into known icing prohibited", "Antiskid must be verified inoperative before each departure"], "208B,525,B200,PC-12/47E,H125"),
    ("33-40-01", "Landing / taxi lights", "D", ["Daylight operations only"], ""),
    ("34-20-01", "Weather radar", "D", ["Flight in known precipitation prohibited"], "PC-12/47E,525,B200,1900D"),
    ("35-10-01", "Oxygen system", "B", ["Flight above 12,500 ft MSL prohibited"], "PC-12/47E,525,B200,1900D,H125"),
]

_ATA_ROWS = [
    ("05", "Time Limits/Maintenance Checks"), ("11", "Placards"), ("21", "Air Conditioning"),
    ("22", "Auto Flight"), ("23", "Communications"), ("24", "Electrical Power"),
    ("25", "Equipment/Furnishings"), ("26", "Fire Protection"), ("27", "Flight Controls"),
    ("28", "Fuel"), ("29", "Hydraulic Power"), ("30", "Ice and Rain Protection"),
    ("31", "Indicating/Recording"), ("32", "Landing Gear"), ("33", "Lights"), ("34", "Navigation"),
    ("35", "Oxygen"), ("36", "Pneumatic"), ("51", "Standard Practices/Structures"),
    ("52", "Doors"), ("53", "Fuselage"), ("55", "Stabilizers"), ("56", "Windows"),
    ("57", "Wings"), ("61", "Propellers"), ("62", "Main Rotor"), ("64", "Tail Rotor"),
    ("65", "Tail Rotor Drive"), ("71", "Power Plant"), ("72", "Engine"),
    ("73", "Engine Fuel & Control"), ("79", "Oil"),
]

# person_id, name, employee, role, cert type, cert number, ratings, IA, IA expiry, 145 RTS, RTS scope, status, hire
_PERSON_ROWS = [
    ("per_0007", "Marcus Feld", "E-1007", "chief_inspector", "mechanic", "3982117", ["airframe", "powerplant"], True, "2026-03-31", True, ["airframe", "powerplant"], "active", "2011-06-01"),
    ("per_0011", "Dana Whitfield", "E-1011", "director_of_maintenance", "mechanic", "3760011", ["airframe", "powerplant"], False, None, True, ["airframe", "powerplant"], "active", "2009-02-17"),
    ("per_0018", "Luis Ortega", "E-1018", "mechanic", "mechanic", "4120876", ["airframe"], False, None, False, [], "active", "2016-08-22"),
    ("per_0023", "Priya Raman", "E-1023", "mechanic", "mechanic", "4298110", ["airframe", "powerplant"], True, "2026-03-31", True, ["airframe", "powerplant"], "active", "2014-03-03"),
    ("per_0031", "Tomas Reyes", "E-1031", "mechanic", "mechanic", "4412093", ["powerplant"], False, None, True, ["powerplant"], "active", "2018-10-15"),
    ("per_0042", "R. Delgado", "E-1042", "mechanic", "mechanic", "3761288", ["airframe", "powerplant"], True, "2026-03-31", True, ["airframe", "powerplant"], "active", "2013-01-07"),
    ("per_0055", "Asha Kapoor", "E-1055", "avionics_technician", "repairman", "CRS-55120", [], False, None, True, ["avionics"], "active", "2019-05-20"),
    ("per_0062", "Glen Mowry", "E-1062", "mechanic", "mechanic", "3510994", ["airframe", "powerplant"], True, "2025-03-31", False, ["airframe"], "active", "2007-09-04"),
    ("per_0071", "Sofia Marchetti", "E-1071", "quality_control", "mechanic", "3894002", ["airframe"], False, None, True, ["airframe"], "active", "2017-11-02"),
]

# part_id, part number, serial, description, manufacturer, ata, category, condition, qty,
# cert type, release doc, station, status_work, mfg date, cure date, shelf months,
# life hours, life cycles, tsn hours, tsn cycles, tso hours, tso cycles, bin, tag verified
_PART_ROWS = [
    ("part_005512", "3035643", "PCE-44120", "Compressor turbine disc", "Pratt & Whitney Canada", "72", "life_limited",
     "serviceable", 1, "FAA 8130-3", "8130-3-TR-88421", "StandardAero Scottsdale", "OVERHAULED", "2015-04-11", None, None,
     20000, 15000, 1204.3, 986, 1204.3, 986, "B-12-3", True),
    ("part_007744", "MS29513-012", None, "O-ring, fluorocarbon elastomer", "Parker Hannifin", "29", "shelf_life_limited",
     "new", 24, "PMA", "COC-2025-77120", "Parker Hannifin", "NEW", "2022-11-01", "2024-06-01", 48,
     None, None, 0.0, 0, 0.0, 0, "K-04-1", True),
    ("part_005501", "PS-8654-3", "FRP-2201", "Propeller blade assembly", "Hartzell", "61", "life_limited",
     "as_removed", 0, "FAA 8130-3", "8130-3-HZ-11807", "Hartzell Propeller", "OVERHAULED", "2014-02-18", None, None,
     5000, None, 5000.0, 3410, 2100.0, 1500, "B-02-4", True),
    ("part_006001", "PS-8654-3", "FRP-3188", "Propeller blade assembly", "Hartzell", "61", "life_limited",
     "overhauled", 1, "FAA 8130-3", "8130-3-HZ-20455", "Hartzell Propeller", "OVERHAULED", "2019-05-22", None, None,
     5000, None, 1900.0, 1420, 1900.0, 1420, "B-02-5", True),
    ("part_006120", "30-1199-1", "BRK-90218", "Brake assembly, main wheel", "Cleveland Wheels & Brakes", "32", "standard",
     "serviceable", 1, "FAA 8130-3", "8130-3-CW-4471", "Cleveland Wheels & Brakes", "INSPECTED", "2020-08-14", None, None,
     None, None, 0.0, 0, 0.0, 0, "C-03-1", True),
    ("part_006233", "32-40-01-01", "ASC-22771", "Anti-skid control unit", "Meggitt", "32", "standard",
     "serviceable", 1, "FAA 8130-3", "8130-3-MG-9042", "Meggitt Aircraft Braking", "REPAIRED", "2018-03-09", None, None,
     None, None, 0.0, 0, 0.0, 0, "C-05-2", True),
    ("part_006344", "28-0143-2", "FBL-1140", "Fuel bladder, inboard", "American Fuel Cell", "28", "shelf_life_limited",
     "new", 1, "FAA 8130-3", "8130-3-AF-2231", "American Fuel Cell", "NEW", "2022-03-01", "2022-03-01", 60,
     None, None, 0.0, 0, 0.0, 0, "D-01-2", True),
    ("part_006455", "MS29513-012", None, "O-ring, fluorocarbon elastomer (expired stock)", "Parker Hannifin", "29", "shelf_life_limited",
     "new", 10, "PMA", "COC-2019-33018", "Parker Hannifin", "NEW", "2018-11-01", "2019-01-01", 24,
     None, None, 0.0, 0, 0.0, 0, "K-04-2", True),
    ("part_006566", "79-0221-1", "OCH-44120", "Oil cooler hose assembly", "Aeroquip", "79", "standard",
     "new", 2, "FAA 8130-3", "8130-3-EA-5510", "Eaton Aeroquip", "NEW", "2025-02-11", None, None,
     None, None, 0.0, 0, 0.0, 0, "A-07-1", False),
    ("part_006677", "MS29512-04", None, "Gasket, fuel pump flange", "Lycoming", "73", "expendable",
     "as_removed", 4, "PMA", "COC-2025-12009", "Lycoming Engines", "MODIFIED", "2023-06-30", None, None,
     None, None, 0.0, 0, 0.0, 0, "K-09-3", False),
]

_EQUIPMENT_ROWS = [
    ("equip_0001", "Pitot-static test set", "Barfield", "DPS-450", "PS-33201", True, 12, "2025-08-20", "Transcat Phoenix", "CAL-2025-33201", "+/- 0.01 inHg", "serviceable", "Avionics bench"),
    ("equip_0002", "Torque wrench, 0-150 in-lb", "Snap-on", "TECH2FR100", "TW-11904", True, 12, "2025-09-02", "Snap-on Industrial", "CAL-2025-11904", "+/- 4% indicated", "serviceable", "Torque crib"),
    ("equip_0003", "Borescope, video", "Olympus", "IPLEX G Lite", "BS-77120", True, 12, "2025-07-11", "Olympus NDT", "CAL-2025-77120", "", "serviceable", "Powerplant shop"),
    ("equip_0004", "Cable tensiometer", "Jonard", "TW-10", "CT-33218", True, 12, "2024-11-05", "Transcat Phoenix", "CAL-2024-33218", "+/- 2 lbf", "out_of_calibration", "Airframe shop"),
    ("equip_0005", "Main rotor blade balancer", "Helitune", "RTB-200", "RB-51410", True, 12, "2025-06-18", "Helitune Service", "CAL-2025-51410", "+/- 0.1 IPS", "serviceable", "Rotor shop"),
    ("equip_0006", "Digital multimeter", "Fluke", "87V", "MM-91233", True, 12, "2025-10-04", "Fluke Calibration", "CAL-2025-91233", "+/- 0.05%", "serviceable", "Avionics bench"),
    ("equip_0007", "Transponder/datalink test set", "Aeroflex", "IFR-4000", "TS-77213", True, 12, "2025-04-15", "Aeroflex Service", "CAL-2025-77213", "", "serviceable", "Avionics bench"),
    ("equip_0008", "Hydraulic mule, 3000 psi", "Tronair", "02-7800C", "HY-40812", True, 12, "2025-05-30", "Tronair Service", "CAL-2025-40812", "+/- 50 psi", "in_repair", "Line shop"),
]

# component_id, aircraft, part_id, part number, serial, description, ata, position, install date,
# aircraft hours, aircraft cycles, installation WO, installer, hours since new, cycles since new,
# hours since overhaul, cycles since overhaul, life limit hours, life limit cycles, remaining hours,
# remaining cycles, percent remaining, maintenance record
_COMPONENT_ROWS = [
    ("comp_00318", "acft_PA31_7788", "part_005501", "PS-8654-3", "FRP-2201", "Propeller blade assembly", "61", "left",
     "2019-04-02", 3890.1, 2700, "WO-2025-00388", "per_0023", 5000.0, 3410, 2100.0, 1500, 5000, None, 0.0, None, 0.0, "mrec_000905"),
    ("comp_00302", "acft_208B0723", "part_005512", "3035643", "PCE-44120", "Compressor turbine disc", "72", "#1",
     "2023-11-14", 5290.5, 4410, "WO-2025-00388", "per_0031", 1204.3, 986, 1204.3, 986, 20000, 15000, 18795.7, 14014, 93.4, "mrec_000906"),
    ("comp_00311", "acft_R44_10234", "part_006120", "30-1199-1", "BRK-90218", "Brake assembly, main wheel", "32", "right",
     "2024-06-20", 2610.4, 3320, "WO-2025-00388", "per_0018", 0.0, 0, 0.0, 0, None, None, None, None, 100.0, "mrec_000907"),
]

_WORK_ORDER_ROWS = [
    ("WO-2026-00412", "cust_00100", "acft_208B0723", "scheduled_inspection", "2026-03-05", "per_0042", "2026-03-11",
     "in_progress", "100-hour inspection and AD 2023-14-05 lap-joint inspection.", 7340.2, 6116, ["disc_0193"], 6.0, 0.0, 0.0, None, None, None),
    ("WO-2025-00388", "cust_00108", "acft_PA31_7788", "unscheduled_repair", "2025-11-18", "per_0023", "2025-11-22",
     "closed", "Propeller blade replacement and brake inspection.", 8690.1, 5980, [], 9.5, 0.0, 0.0, "mrec_000905", "2025-11-22", "per_0007"),
]

_TASK_ROWS = [
    ("task_000771", "WO-2026-00412", 1, "inspection", "100-hour inspection", "05", "item_CAMP-208B_hundred_hour", None,
     True, "open", None, None, None, None, 0.0, None, None, "airframe", [], ""),
    ("task_000772", "WO-2026-00412", 2, "ad_compliance", "AD 2023-14-05 fuselage skin lap-joint inspection", "53", None,
     "ad_2023_14_05", True, "open", None, None, None, None, 0.0, None, None, "airframe", [], ""),
    ("task_000755", "WO-2025-00388", 1, "replacement", "Replace left propeller blade assembly", "61", None, None,
     True, "accomplished", "per_0023", "2025-11-21", 8690.1, 5980, 7.5, "4298110", "mechanic", "propeller",
     [{"part_id": "part_005501", "quantity": "1"}], "Blade removed at life limit; replacement installed and tracked."),
    ("task_000756", "WO-2025-00388", 2, "functional_check", "Operational check of main wheel brakes", "32", None, None,
     False, "accomplished", "per_0018", "2025-11-21", 8690.1, 5980, 2.0, "4120876", "mechanic", "airframe",
     [], "Brakes operate normally."),
]

_RECORD_ROWS = [
    ("mrec_000901", "acft_PA31_7788", None, "WO-2025-00388", None, "maintenance",
     "Work order WO-2025-00388 opened for scheduled propeller blade replacement.",
     "2025-11-18", 8690.1, 5980, "per_0023", "per_0007", "Priya Raman", "4298110", "mechanic", None, [],
     "", False, None, "airframe", ["14 CFR 43.9(a)(1)-(4)"], "2025-11-18T16:02:00Z"),
    ("mrec_000905", "acft_PA31_7788", "comp_00318", "WO-2025-00388", "task_000755", "component_removal",
     "Removed left propeller blade assembly s/n FRP-2201 at life limit.", "2025-11-21", 8690.1, 5980, "per_0023",
     "per_0007", "Priya Raman", "4298110", "mechanic", None, [],
     "Removed at life limit (5,000 hours TSN); article scrapped.", False, None, "propeller_1",
     ["14 CFR 43.9(a)(1)-(4)"], "2025-11-21T18:41:00Z"),
    ("mrec_000906", "acft_208B0723", "comp_00302", "WO-2025-00388", None, "component_installation",
     "Installed compressor turbine disc s/n PCE-44120 at position #1.", "2023-11-14", 5290.5, 4410, "per_0031",
     "per_0007", "Tomas Reyes", "4412093", "mechanic", None, [],
     "Installed and tracked for life-limited retirement.", False, None, "engine_1",
     ["14 CFR 43.9(a)(1)-(4)"], "2023-11-14T17:20:00Z"),
    ("mrec_000907", "acft_R44_10234", "comp_00311", "WO-2025-00388", None, "component_installation",
     "Installed main wheel brake assembly s/n BRK-90218 at position right.", "2024-06-20", 2610.4, 3320, "per_0018",
     "per_0007", "Luis Ortega", "4120876", "mechanic", None, [],
     "Installed serviceable brake assembly.", False, None, "airframe",
     ["14 CFR 43.9(a)(1)-(4)"], "2024-06-20T15:10:00Z"),
    ("mrec_000908", "acft_B200_1412", None, "WO-2025-00388", None, "inspection",
     "Annual inspection accomplished on N220KA.", "2025-03-01", 10002.4, 8200, "per_0007", "per_0007", "Marcus Feld",
     "3982117", "inspection_authorization", "annual", ["Annual inspection"],
     "I certify that this aircraft has been inspected in accordance with an annual inspection and was determined to be in airworthy condition.",
     False, None, "airframe", ["14 CFR 43.9(a)(1)-(4)", "14 CFR 43.11", "14 CFR 91.409(a)"], "2025-03-01T19:05:00Z"),
]

_FLIGHT_SEGMENT_ROWS = [
    ("seg_004510", "acft_208B0723", "2026-03-06", "KSDL", "KFLG", 1.4, 2, 7341.4, 7342.8, "per_0042", "2026-03-06T15:22:00Z"),
    ("seg_004511", "acft_PC12_1745", "2026-03-07", "KFLG", "KTUS", 2.3, 3, 5118.3, 5120.6, "per_0023", "2026-03-07T20:11:00Z"),
]

_DISCREPANCY_ROWS = [
    ("disc_0193", "acft_208B0723", "2026-03-08", "per_0042", "flight_crew", 7342.8, 6120, "32",
     "Antiskid control unit inoperative.", "major", "open", None, None, None, None, None),
    ("disc_0188", "acft_R44_10234", "2026-02-20", "per_0018", "flight_crew", 3190.2, 4090, "34",
     "Weather radar intermittent in heavy precipitation.", "minor", "deferred", "mel_0041", None, None, None, None),
    ("disc_0175", "acft_H125_3310", "2026-03-01", "per_0042", "inspection", 4120.0, 5210, "62",
     "Main rotor track and balance out of limits.", "grounding", "open", None, None, None, None, None),
    ("disc_0180", "acft_PA31_7788", "2026-03-04", "per_0018", "mechanic", 8890.1, 6120, "32",
     "Left main wheel brake dragging.", "major", "open", None, None, None, None, None),
]

_MEL_SEED_ROWS = [
    ("mel_0041", "disc_0188", "acft_R44_10234", "MMEL 34-20-01 / operator MEL item 34-20-01", "34-20-01", "D", None,
     "2026-02-20", "2026-06-20", 0, ["Flight in known precipitation prohibited"],
     False, "per_0042", "open", None, None, None),
]

_CLEAN_AIRCRAFT = {"acft_172S_8821", "acft_CJ3_5234"}


def _seed_customers() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for customer_id, name, account, cert, base, contact, phone, email, terms in _CUSTOMER_ROWS:
        out[customer_id] = {
            "customer_id": customer_id, "name": name, "account_type": account, "certificate_number": cert,
            "base_airport": base, "contact_name": contact, "contact_phone": phone,
            "contact_email": email, "billing_terms": terms, "status": "active", "notes": "",
        }
    return out


def _seed_aircraft() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for (aircraft_id, tail, make, model, series, sn, year, category, emake, emodel, ecount, mtow,
         cust, ptype, pcode, rev, status, base, hours, cycles, hobbs, last_flight) in _AIRCRAFT_ROWS:
        out[aircraft_id] = {
            "aircraft_id": aircraft_id, "tail_number": tail, "make": make, "model": model, "series": series,
            "serial_number": sn, "year_manufactured": year, "category": category, "engine_make": emake,
            "engine_model": emodel, "engine_count": ecount, "mtow_lbs": mtow, "customer_id": cust,
            "inspection_program_type": ptype, "inspection_program_code": pcode,
            "maintenance_program_revision": rev, "status": status, "base_airport": base,
            "total_hours": hours, "total_cycles": cycles, "tach_hours": hours, "hobbs_hours": hobbs,
            "last_flight_date": last_flight, "airworthy": False, "open_discrepancy_count": 0,
            "open_mel_count": 0, "created_at": "2019-05-02T15:04:00Z", "updated_at": SEED_NOW_ISO,
        }
    return out


def _seed_inspection_program_items() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for program_code in sorted({row[14] for row in _AIRCRAFT_ROWS}):
        for code, ata, task_code, title, ih, ic, im, tol, mandatory, reference in _PROGRAM_ITEM_SPECS:
            item_id = f"item_{program_code}_{code}"
            out[item_id] = {
                "item_id": item_id, "program_code": program_code, "ata_chapter": ata,
                "task_code": task_code, "title": title, "interval_hours": ih, "interval_cycles": ic,
                "interval_months": im, "initial_due_hours": None, "tolerance_hours": tol,
                "mandatory": mandatory, "reference": reference,
            }
    return out


def _seed_aircraft_maintenance_items() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    today = _parse_iso(SEED_TODAY)
    for acft in sorted(_seed_aircraft().values(), key=lambda a: a["aircraft_id"]):
        program_code = acft["inspection_program_code"]
        for code, ata, task_code, title, ih, ic, im, tol, mandatory, reference in _PROGRAM_ITEM_SPECS:
            item_id = f"item_{program_code}_{code}"
            kind, frac = _ITEM_PROFILE[code]
            last_date = None
            last_hours = None
            last_cycles = None
            next_due_date = None
            next_due_hours = None
            next_due_cycles = None
            if code == "annual" and acft["aircraft_id"] == "acft_B200_1412":
                base_day = today - timedelta(days=400)
                last_date = base_day.isoformat()
                next_due_date = _add_months(base_day, 12).isoformat()
            elif kind == "months" and im:
                base_day = today - timedelta(days=int(round(im * frac * 30.44)))
                last_date = base_day.isoformat()
                next_due_date = _add_months(base_day, im).isoformat()
            if ih:
                last_hours = round(acft["total_hours"] - ih * frac, 1)
                next_due_hours = round(last_hours + ih, 1)
            if ic:
                last_cycles = max(0, acft["total_cycles"] - int(round(ic * frac)))
                next_due_cycles = last_cycles + ic
            out[f"amit_{acft['aircraft_id']}_{code}"] = {
                "status_id": f"amit_{acft['aircraft_id']}_{code}", "aircraft_id": acft["aircraft_id"],
                "item_id": item_id, "last_accomplished_date": last_date,
                "last_accomplished_hours": last_hours, "last_accomplished_cycles": last_cycles,
                "next_due_hours": next_due_hours, "next_due_cycles": next_due_cycles,
                "next_due_date": next_due_date, "work_order_id": None, "status": "compliant",
            }
    return out


def _seed_airworthiness_directives() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for row in _AD_ROWS:
        (ad_id, number, docket, effective, category, subject, make, model, applicability, ata,
         ctype, ih, ic, im, initial, action, document, supersedes, superseded_by, emergency) = row
        out[ad_id] = {
            "ad_id": ad_id, "ad_number": number, "federal_register_docket": docket,
            "effective_date": effective, "category": category, "subject": subject, "make": make,
            "model": model, "applicability": applicability, "ata_chapter": ata,
            "compliance_type": ctype, "interval_hours": ih, "interval_cycles": ic,
            "interval_months": im, "initial_compliance": initial, "required_action": action,
            "referenced_document": document, "supersedes": supersedes,
            "superseded_by": superseded_by, "emergency": emergency,
        }
    return out


def _ad_applies(ad: dict, acft: dict) -> bool:
    model = ad.get("model") or "*"
    make = ad.get("make") or "*"
    if model == "*":
        return True
    if acft["model"] in [m.strip() for m in model.split(",")]:
        return True
    if make != "*" and make == acft["make"]:
        return True
    return False


def _seed_ad_compliance() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    today = _parse_iso(SEED_TODAY)
    aircraft = _seed_aircraft()
    ads = _seed_airworthiness_directives()
    for acft in sorted(aircraft.values(), key=lambda a: a["aircraft_id"]):
        for ad in sorted(ads.values(), key=lambda a: a["ad_id"]):
            cid = f"adc_{acft['aircraft_id'][5:]}_{ad['ad_number']}"
            if not _ad_applies(ad, acft):
                out[cid] = {
                    "compliance_id": cid, "aircraft_id": acft["aircraft_id"], "ad_id": ad["ad_id"],
                    "applicability": "not_applicable", "status": "not_applicable",
                    "method_of_compliance": "", "last_complied_date": None, "last_complied_hours": None,
                    "last_complied_cycles": None, "next_due_date": None, "next_due_hours": None,
                    "next_due_cycles": None, "terminating": False,
                    "approved_by_person_id": "per_0007", "work_order_id": None, "record_reference": None,
                    "notes": "Not applicable to this make/model.",
                }
                continue
            hours = float(acft["total_hours"])
            cycles = int(acft["total_cycles"])
            if ad["compliance_type"] == "one_time":
                eff = _parse_iso(ad["effective_date"]) or today
                if acft["aircraft_id"] == "acft_PC12_1745" and ad["ad_number"] == "2023-21-12":
                    out[cid] = {
                        "compliance_id": cid, "aircraft_id": acft["aircraft_id"], "ad_id": ad["ad_id"],
                        "applicability": "applicable", "status": "not_complied", "method_of_compliance": "",
                        "last_complied_date": None, "last_complied_hours": None, "last_complied_cycles": None,
                        "next_due_date": (eff + timedelta(days=120)).isoformat(), "next_due_hours": None,
                        "next_due_cycles": None, "terminating": False, "approved_by_person_id": None,
                        "work_order_id": None, "record_reference": None,
                        "notes": "One-time AD; initial compliance was within 120 days after the effective date.",
                    }
                    continue
                out[cid] = {
                    "compliance_id": cid, "aircraft_id": acft["aircraft_id"], "ad_id": ad["ad_id"],
                    "applicability": "applicable", "status": "complied",
                    "method_of_compliance": f"Accomplished per {ad['referenced_document']}; no defects found.",
                    "last_complied_date": (eff + timedelta(days=60)).isoformat(),
                    "last_complied_hours": round(hours * 0.4, 1), "last_complied_cycles": int(cycles * 0.4),
                    "next_due_date": None, "next_due_hours": None, "next_due_cycles": None,
                    "terminating": True, "approved_by_person_id": "per_0007", "work_order_id": None,
                    "record_reference": None, "notes": "One-time AD complied; no further action.",
                }
                continue
            frac = 0.5 if acft["aircraft_id"] in _CLEAN_AIRCRAFT else 0.5 + 0.12 * (int(ad["ad_id"].split("_")[-1]) % 4)
            last_hours = None
            next_due_hours = None
            last_cycles = None
            next_due_cycles = None
            last_date = None
            next_due_date = None
            if ad["interval_hours"]:
                last_hours = round(hours - ad["interval_hours"] * frac, 1)
                next_due_hours = round(last_hours + ad["interval_hours"], 1)
            if ad["interval_cycles"]:
                last_cycles = max(0, cycles - int(round(ad["interval_cycles"] * frac)))
                next_due_cycles = last_cycles + ad["interval_cycles"]
            if ad["interval_months"]:
                base_day = today - timedelta(days=int(round(ad["interval_months"] * frac * 30.44)))
                last_date = base_day.isoformat()
                next_due_date = _add_months(base_day, ad["interval_months"]).isoformat()
            if acft["aircraft_id"] == "acft_208B0723" and ad["ad_number"] == "2023-14-05":
                last_hours = 4900.0
                next_due_hours = 7300.0
                last_date = "2024-02-01"
                next_due_date = "2026-02-01"
            if acft["aircraft_id"] == "acft_R44_10234" and ad["ad_number"] == "2024-06-03":
                last_hours = round(hours - 1300.0, 1)
                next_due_hours = round(hours - 100.0, 1)
                last_date = "2025-06-02"
                next_due_date = None
            out[cid] = {
                "compliance_id": cid, "aircraft_id": acft["aircraft_id"], "ad_id": ad["ad_id"],
                "applicability": "applicable", "status": "complied",
                "method_of_compliance": f"Accomplished per {ad['referenced_document']}.",
                "last_complied_date": last_date, "last_complied_hours": last_hours,
                "last_complied_cycles": last_cycles, "next_due_date": next_due_date,
                "next_due_hours": next_due_hours, "next_due_cycles": next_due_cycles,
                "terminating": False, "approved_by_person_id": "per_0007", "work_order_id": None,
                "record_reference": None,
                "notes": "Repetitive AD; next due on the earliest applicable basis.",
            }
    return out


def _seed_parts() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for (part_id, pn, sn, desc, mfr, ata, cat, cond, qty, cert, doc, station, work, mfg, cure, shelf,
         lh, lc, tsn, csn, tso, cso, bin_loc, verified) in _PART_ROWS:
        expiration = None
        cure_day = _parse_iso(cure)
        if cure_day is not None and shelf:
            expiration = _add_months(cure_day, shelf).isoformat()
        out[part_id] = {
            "part_id": part_id, "part_number": pn, "serial_number": sn, "description": desc,
            "manufacturer": mfr, "ata_chapter": ata, "part_category": cat, "condition": cond,
            "quantity": qty, "unit_of_measure": "EA", "bin_location": bin_loc,
            "certification_type": cert, "release_document_number": doc, "approving_repair_station": station,
            "status_work": work, "manufacture_date": mfg, "cure_date": cure, "shelf_life_months": shelf,
            "expiration_date": expiration, "life_limit_hours": lh, "life_limit_cycles": lc,
            "hours_since_new": tsn, "cycles_since_new": csn, "hours_since_overhaul": tso,
            "cycles_since_overhaul": cso, "received_date": "2025-11-14", "received_by_person_id": "per_0071",
            "airworthiness_tag_verified": verified,
            "quarantined": not verified,
            "quarantine_reason": None if verified else "Awaiting airworthiness tag verification",
            "notes": "",
        }
    return out


def _seed_components() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for (cid, aid, pid, pn, sn, desc, ata, pos, idate, ih, ic, iwo, iperson, chn, ccn, cho, cco,
         lh, lc, rh, rc, pct, mrec) in _COMPONENT_ROWS:
        out[cid] = {
            "component_id": cid, "aircraft_id": aid, "part_id": pid, "part_number": pn,
            "serial_number": sn, "description": desc, "ata_chapter": ata, "position": pos,
            "installation_date": idate, "installation_aircraft_hours": ih, "installation_aircraft_cycles": ic,
            "installed_by_work_order_id": iwo, "installed_by_person_id": iperson,
            "current_hours_since_new": chn, "current_cycles_since_new": ccn,
            "current_hours_since_overhaul": cho, "current_cycles_since_overhaul": cco,
            "life_limit_hours": lh, "life_limit_cycles": lc, "remaining_hours": rh,
            "remaining_cycles": rc, "percent_life_remaining": pct, "status": "installed",
            "removal_date": None, "removal_reason": None, "removal_work_order_id": None,
            "maintenance_record_id": mrec,
        }
    return out


def _seed_tool_equipment() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for (eid, desc, mfr, model, sn, required, months, last, provider, cert, tol, status, loc) in _EQUIPMENT_ROWS:
        last_day = _parse_iso(last)
        out[eid] = {
            "equipment_id": eid, "description": desc, "manufacturer": mfr, "model": model,
            "serial_number": sn, "calibration_required": required, "calibration_interval_months": months,
            "last_calibration_date": last,
            "next_calibration_due": _add_months(last_day, months).isoformat() if last_day else None,
            "calibration_provider": provider, "certificate_reference": cert, "tolerance": tol,
            "status": status, "location": loc,
        }
    return out


def _seed_personnel() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for (pid, name, emp, role, ctype, cnum, ratings, ia, iaexp, rts, scope, status, hire) in _PERSON_ROWS:
        out[pid] = {
            "person_id": pid, "full_name": name, "employee_number": emp, "role": role,
            "certificate_type": ctype, "certificate_number": cnum, "ratings": list(ratings),
            "inspection_authorization": ia, "ia_expiration_date": iaexp,
            "part_145_authorized_rts": rts, "rts_scope": list(scope), "status": status, "hire_date": hire,
        }
    return out


def _seed_work_orders() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for (wid, cust, aid, wtype, opened, by, promised, status, desc, hours, cycles, discs,
         labor, parts_cost, labor_cost, rts, closed, closed_by) in _WORK_ORDER_ROWS:
        out[wid] = {
            "work_order_id": wid, "customer_id": cust, "aircraft_id": aid, "work_order_type": wtype,
            "opened_date": opened, "opened_by_person_id": by, "promised_date": promised, "status": status,
            "description": desc, "aircraft_hours_at_open": hours, "aircraft_cycles_at_open": cycles,
            "discrepancy_ids": list(discs), "labor_hours_total": labor, "parts_cost_usd": parts_cost,
            "labor_cost_usd": labor_cost, "rts_record_id": rts, "closed_date": closed,
            "closed_by_person_id": closed_by,
        }
    return out


def _seed_work_order_tasks() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for (tid, wid, seq, ttype, desc, ata, src_item, src_ad, required, status, by, pdate, ah, ac,
         labor, cnum, ckind, scope, parts, findings) in _TASK_ROWS:
        out[tid] = {
            "task_id": tid, "work_order_id": wid, "sequence": seq, "task_type": ttype,
            "description": desc, "ata_chapter": ata, "source_item_id": src_item, "source_ad_id": src_ad,
            "required": required, "status": status, "performed_by_person_id": by, "performed_date": pdate,
            "aircraft_hours_at_accomplishment": ah, "aircraft_cycles_at_accomplishment": ac,
            "labor_hours": labor, "certificate_number": cnum, "certificate_kind": ckind,
            "skill_scope": scope, "parts_used": list(parts), "findings": findings,
        }
    return out


def _seed_maintenance_records() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for (rid, aid, cid, wid, tid, rtype, desc, cdate, hours, cycles, by, approved, name, cnum,
         kind, scope, items, statement, f337, f337ref, logbook, cites, created) in _RECORD_ROWS:
        out[rid] = {
            "record_id": rid, "aircraft_id": aid, "component_id": cid, "work_order_id": wid,
            "task_id": tid, "record_type": rtype, "description_of_work": desc, "completion_date": cdate,
            "aircraft_total_hours": hours, "aircraft_total_cycles": cycles, "performed_by_person_id": by,
            "approved_by_person_id": approved, "name_of_person": name, "certificate_number": cnum,
            "kind_of_certificate": kind, "inspection_scope": scope, "inspection_items_checked": list(items),
            "rts_statement": statement, "form_337_required": f337, "form_337_reference": f337ref,
            "logbook": logbook, "regulatory_citations": list(cites), "created_at": created,
        }
    return out


def _seed_flight_segments() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for (sid, aid, fdate, dep, arr, hours, cycles, tstart, tend, by, recorded) in _FLIGHT_SEGMENT_ROWS:
        out[sid] = {
            "segment_id": sid, "aircraft_id": aid, "flight_date": fdate, "departure_airport": dep,
            "arrival_airport": arr, "hours_flown": hours, "cycles": cycles, "tach_start": tstart,
            "tach_end": tend, "recorded_by_person_id": by, "recorded_at": recorded,
        }
    return out


def _seed_discrepancies() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for (did, aid, rdate, by, role, hours, cycles, ata, desc, sev, status, mel, wo, cdate,
         cdesc, closed_by) in _DISCREPANCY_ROWS:
        out[did] = {
            "discrepancy_id": did, "aircraft_id": aid, "reported_date": rdate, "reported_by_person_id": by,
            "reported_by_role": role, "reported_aircraft_hours": hours, "reported_aircraft_cycles": cycles,
            "ata_chapter": ata, "description": desc, "severity": sev, "status": status,
            "mel_deferral_id": mel, "correction_work_order_id": wo, "corrected_date": cdate,
            "correction_description": cdesc, "closed_by_person_id": closed_by,
        }
    return out


def _seed_mel_deferrals() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for (mid, did, aid, ref, code, cat, spec, ddate, due, days, restrictions, placard, by,
         status, closed, closed_by, wo) in _MEL_SEED_ROWS:
        out[mid] = {
            "deferral_id": mid, "discrepancy_id": did, "aircraft_id": aid, "mel_reference": ref,
            "mel_item_code": code, "mel_category": cat, "interval_specified_days": spec,
            "deferred_date": ddate, "due_date": due, "days_remaining": days,
            "operational_restrictions": list(restrictions), "placard_required": placard,
            "authorized_by_person_id": by, "status": status, "closed_date": closed,
            "closed_by_person_id": closed_by, "work_order_id": wo,
        }
    return out


def _seed_reference_rows() -> Dict[str, dict]:
    rows: Dict[str, dict] = {}

    def add(table: str, code: str, description: str, attributes: Dict[str, object]) -> None:
        rows[f"{table}::{code}"] = {
            "table": table, "code": code, "description": description,
            "attributes": {key: str(value) for key, value in attributes.items()},
        }

    for customer_id, name, account, cert, base, *_rest in _CUSTOMER_ROWS:
        add("customers", customer_id, name,
            {"account_type": account, "certificate_number": cert or "", "base_airport": base})

    make_model = [
        ("172S", "Cessna 172S Skyhawk", "Lycoming IO-360-L2A", "PROG-172S"),
        ("182T", "Cessna 182T Skylane", "Lycoming IO-540-AB1A5", "PROG-182T"),
        ("208B", "Cessna 208B Grand Caravan EX", "Pratt & Whitney Canada PT6A-140", "CAMP-208B"),
        ("525", "Cessna 525 CJ3", "Williams FJ44-3A", "CAMP-CJ3"),
        ("414A", "Cessna 414A Chancellor", "Continental TSIO-520-NB", "PROG-414A"),
        ("PA-28-181", "Piper PA-28-181 Archer III", "Lycoming O-360-A4M", "PROG-PA28"),
        ("PA-31-350", "Piper PA-31-350 Chieftain", "Lycoming TIO-540-J2BD", "PROG-PA31"),
        ("B200", "Beechcraft B200 King Air", "Pratt & Whitney Canada PT6A-42", "CAMP-B200"),
        ("1900D", "Beechcraft 1900D", "Pratt & Whitney Canada PT6A-67D", "CAMP-1900D"),
        ("58", "Beechcraft 58 Baron", "Continental IO-550-C", "PROG-58"),
        ("PC-12/47E", "Pilatus PC-12/47E", "Pratt & Whitney Canada PT6A-67P", "CAMP-PC12"),
        ("E55P", "Embraer EMB-505 Phenom 300", "Pratt & Whitney PW535E", "CAMP-E55P"),
        ("LJ45", "Learjet 45", "Honeywell TFE731-20AR", "CAMP-LJ45"),
        ("R44", "Robinson R44 Raven II", "Lycoming IO-540-AE1A5", "PROG-R44"),
        ("206B", "Bell 206B-3 JetRanger III", "Rolls-Royce 250-C20B", "CAMP-206B"),
        ("H125", "Airbus Helicopters H125", "Safran Arriel 2D", "CAMP-H125"),
    ]
    for model, desc, engine, program in make_model:
        add("aircraft_make_model", model, desc, {"engine": engine, "program_code": program})

    intervals = [
        ("annual_inspection", "12 calendar months", "14 CFR 91.409(a)", {"months": 12}),
        ("hundred_hour_inspection", "100 hours TIS", "14 CFR 91.409(b)", {"hours": 100, "overrun_hours": 10}),
        ("aaip_progressive", "per approved inspection program", "14 CFR 91.409(d)-(f); 14 CFR 135.419", {}),
        ("altimeter_static_test", "24 calendar months", "14 CFR 91.411", {"months": 24}),
        ("transponder_test", "24 calendar months", "14 CFR 91.413", {"months": 24}),
        ("elt_inspection", "12 calendar months", "14 CFR 91.207(d)", {"months": 12}),
        ("elt_battery", "50% useful life or 1 cumulative hour of use", "14 CFR 91.207(c)", {}),
        ("vor_check", "30 days for IFR operations", "14 CFR 91.171(b)", {"days": 30}),
        ("engine_hot_section_inspection", "per ICA", "14 CFR 23.1529; 14 CFR 25.1529", {}),
        ("propeller_overhaul", "per ICA/ALS", "14 CFR 43.9; ICA Ch. 61-10-00", {}),
        ("life_limited_part_retirement", "per ALS", "14 CFR 23.1529; 14 CFR 25.1529", {}),
        ("repetitive_ad", "per AD", "14 CFR Part 39", {}),
        ("equipment_calibration", "per QCM interval", "14 CFR 145.109(c)", {"months": 12}),
        ("inspection_authorization_renewal", "31 March each year", "14 CFR 65.91(c)", {}),
        ("maintenance_record_retention", "2 years", "14 CFR 145.219", {"years": 2}),
    ]
    for code, desc, citation, attrs in intervals:
        add("inspection_interval_catalog", code, desc, {"citation": citation, **attrs})

    for row in _AD_ROWS:
        add("ad_catalog", row[1], row[5], {
            "docket": row[2], "effective_date": row[3], "category": row[4], "make": row[6],
            "model": row[7], "compliance_type": row[10], "ata_chapter": row[9],
            "interval_hours": row[11] or "", "interval_cycles": row[12] or "",
            "interval_months": row[13] or "", "referenced_document": row[16],
        })

    for code, title, category, relief, models in _MEL_ROWS:
        add("mel_items", code, title, {
            "category": category, "relief_conditions": " | ".join(relief), "applicable_models": models,
        })

    for code, desc in _ATA_ROWS:
        add("ata_chapters", code, desc, {})

    for code in ["new", "serviceable", "overhauled", "repaired", "as_removed", "unserviceable", "scrap", "quarantine"]:
        add("part_condition_codes", code, code.replace("_", " ").title(), {})
    for code in ["NEW", "OVERHAULED", "REPAIRED", "MODIFIED", "INSPECTED"]:
        add("status_work_codes", code, code.title(), {})
    for code in ["FAA 8130-3", "EASA Form 1", "dual release 8130-3/EASA Form 1", "TSO marking", "PMA", "owner_produced"]:
        add("certification_types", code, code, {"approved_under": "14 CFR 21; AC 20-62E"})
    for code in ["Scottsdale FSDO", "Van Nuys FSDO", "Denver FSDO", "Albuquerque FSDO", "Seattle FSDO",
                 "Portland FSDO", "Dallas FSDO", "Fort Worth FSDO", "Kansas City FSDO", "Orlando FSDO"]:
        add("fsdo_offices", code, code, {})
    for code in ["scheduled_inspection", "unscheduled_repair", "aog", "ad_compliance", "modification", "component_change"]:
        add("work_order_types", code, code.replace("_", " ").title(), {})
    for code in ["minor", "major", "grounding"]:
        add("discrepancy_severities", code, code.title(), {})
    for code in ["inspection", "ad_compliance", "repair", "replacement", "functional_check", "service"]:
        add("work_order_task_types", code, code.replace("_", " ").title(), {})
    for code in ["airframe", "powerplant", "avionics", "propeller"]:
        add("skill_scopes", code, code.title(), {})
    for code in ["A", "B", "C", "D"]:
        add("mel_categories", code, _MEL_CATEGORY_TEXT[code], {})
    for code in ["life_limited", "shelf_life_limited", "standard", "expendable"]:
        add("part_categories", code, code.replace("_", " ").title(), {})
    for code in ["airframe", "powerplant", "propeller", "radio", "instrument", "accessory", "limited"]:
        add("repair_station_ratings", code, code.title(), {"citation": "14 CFR 145.59"})
    for code in ["director_of_maintenance", "chief_inspector", "mechanic", "repairman", "avionics_technician", "quality_control"]:
        add("personnel_roles", code, code.replace("_", " ").title(), {})
    for code in ["maintenance", "inspection", "return_to_service", "major_repair_alteration",
                 "component_installation", "component_removal"]:
        add("record_types", code, code.replace("_", " ").title(), {"citation": "14 CFR 43.9; 14 CFR 43.11"})
    return rows


def _build_models(factory, model_cls):
    """Wrap a raw dict-seed factory so the default is built as typed model instances."""
    def build() -> Dict[str, BaseModel]:
        return {key: model_cls(**value) for key, value in factory().items()}
    return build


# ==========================================================================
# Main model
# ==========================================================================
class MainModel(BaseModel):
    """Complete maintenance-control desk state."""

    current_time: str = Field(default=SEED_NOW_ISO, description="Current simulated timestamp (ISO-8601); the runtime advances only this clock.")
    desk_profile: DeskProfile = Field(default_factory=DeskProfile, description="Singleton desk identity, clock and policy windows.")
    reference_rows: Dict[str, ReferenceTable] = Field(default_factory=_build_models(_seed_reference_rows, ReferenceTable), description="Read-only code tables keyed by table::code.")
    customers: Dict[str, Customer] = Field(default_factory=_build_models(_seed_customers, Customer), description="Customers/operators keyed by customer_id.")
    aircraft: Dict[str, Aircraft] = Field(default_factory=_build_models(_seed_aircraft, Aircraft), description="Fleet keyed by aircraft_id.")
    flight_segments: Dict[str, FlightSegment] = Field(default_factory=_build_models(_seed_flight_segments, FlightSegment), description="Utilization ledger keyed by segment_id.")
    inspection_program_items: Dict[str, InspectionProgramItem] = Field(default_factory=_build_models(_seed_inspection_program_items, InspectionProgramItem), description="Approved inspection program tasks keyed by item_id.")
    aircraft_maintenance_items: Dict[str, AircraftMaintenanceItem] = Field(default_factory=_build_models(_seed_aircraft_maintenance_items, AircraftMaintenanceItem), description="Per-aircraft item state keyed by status_id.")
    airworthiness_directives: Dict[str, AirworthinessDirective] = Field(default_factory=_build_models(_seed_airworthiness_directives, AirworthinessDirective), description="FAA AD catalog keyed by ad_id.")
    ad_compliance: Dict[str, AdCompliance] = Field(default_factory=_build_models(_seed_ad_compliance, AdCompliance), description="Per-aircraft AD compliance keyed by compliance_id.")
    discrepancies: Dict[str, Discrepancy] = Field(default_factory=_build_models(_seed_discrepancies, Discrepancy), description="Squawks keyed by discrepancy_id.")
    mel_deferrals: Dict[str, MelDeferral] = Field(default_factory=_build_models(_seed_mel_deferrals, MelDeferral), description="MEL deferrals keyed by deferral_id.")
    work_orders: Dict[str, WorkOrder] = Field(default_factory=_build_models(_seed_work_orders, WorkOrder), description="Work orders keyed by work_order_id.")
    work_order_tasks: Dict[str, WorkOrderTask] = Field(default_factory=_build_models(_seed_work_order_tasks, WorkOrderTask), description="Work-order tasks keyed by task_id.")
    maintenance_records: Dict[str, MaintenanceRecord] = Field(default_factory=_build_models(_seed_maintenance_records, MaintenanceRecord), description="Section 43.9/43.11 records keyed by record_id.")
    parts: Dict[str, Part] = Field(default_factory=_build_models(_seed_parts, Part), description="Stock articles keyed by part_id.")
    components: Dict[str, Component] = Field(default_factory=_build_models(_seed_components, Component), description="Installation history keyed by component_id.")
    tool_equipment: Dict[str, ToolEquipment] = Field(default_factory=_build_models(_seed_tool_equipment, ToolEquipment), description="Calibration-controlled equipment keyed by equipment_id.")
    personnel: Dict[str, AuthorizedPersonnel] = Field(default_factory=_build_models(_seed_personnel, AuthorizedPersonnel), description="Authorized personnel keyed by person_id.")

    segment_seq: int = Field(default=4512, ge=0, description="Last-issued flight segment counter.")
    discrepancy_seq: int = Field(default=200, ge=0, description="Last-issued discrepancy counter.")
    deferral_seq: int = Field(default=42, ge=0, description="Last-issued MEL deferral counter.")
    work_order_seq: int = Field(default=418, ge=0, description="Last-issued work-order counter.")
    task_seq: int = Field(default=780, ge=0, description="Last-issued task counter.")
    record_seq: int = Field(default=911, ge=0, description="Last-issued maintenance-record counter.")
    part_seq: int = Field(default=9000, ge=0, description="Last-issued part counter.")
    component_seq: int = Field(default=320, ge=0, description="Last-issued component counter.")
    maintenance_item_seq: int = Field(default=0, ge=0, description="Last-issued per-aircraft maintenance-item counter.")

    @model_validator(mode="after")
    def _sync_clock(self) -> "MainModel":
        stamp = self.current_time or ""
        if len(stamp) >= 10:
            self.desk_profile.today = stamp[:10]
        return self


DATABASE_SCHEMA = [
    DeskProfile,
    ReferenceTable,
    Customer,
    Aircraft,
    FlightSegment,
    InspectionProgramItem,
    AircraftMaintenanceItem,
    AirworthinessDirective,
    AdCompliance,
    Discrepancy,
    MelDeferral,
    WorkOrder,
    WorkOrderTask,
    MaintenanceRecord,
    Part,
    Component,
    ToolEquipment,
    AuthorizedPersonnel,
    MainModel,
]


# ==========================================================================
# Authoring hooks
# ==========================================================================
def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate a Seed/Advance authoring pass without mutating either state."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance', got {mode!r}")

    def table(state: dict, name: str) -> dict:
        value = state.get(name)
        return value if isinstance(value, dict) else {}

    def fail(message: str) -> None:
        raise ValueError(message)

    def check_ref(record_id: str, field: str, value, known: set, kind: str) -> None:
        if value in (None, ""):
            return
        if value not in known:
            fail(f"{record_id}.{field} is {value!r} which is not a known {kind}; "
                 f"accepted values are existing {kind} ids such as {sorted(known)[:3]}")

    aircraft_ids = set(table(after, "aircraft").keys())
    customer_ids = set(table(after, "customers").keys())
    part_ids = set(table(after, "parts").keys())
    component_ids = set(table(after, "components").keys())
    work_order_ids = set(table(after, "work_orders").keys())
    task_ids = set(table(after, "work_order_tasks").keys())
    ad_ids = set(table(after, "airworthiness_directives").keys())
    discrepancy_ids = set(table(after, "discrepancies").keys())
    deferral_ids = set(table(after, "mel_deferrals").keys())
    item_ids = set(table(after, "inspection_program_items").keys())
    person_ids = set(table(after, "personnel").keys())

    for rid in sorted(table(after, "aircraft")):
        rec = table(after, "aircraft")[rid]
        check_ref(f"aircraft {rid}", "customer_id", rec.get("customer_id"), customer_ids, "customer")
        status = rec.get("status")
        if status not in ("in_service", "in_maintenance", "aog", "out_of_service"):
            fail(f"aircraft {rid}.status is {status!r}; accepted values are "
                 f"in_service, in_maintenance, aog, out_of_service")

    for rid in sorted(table(after, "components")):
        rec = table(after, "components")[rid]
        check_ref(f"component {rid}", "aircraft_id", rec.get("aircraft_id"), aircraft_ids, "aircraft")
        check_ref(f"component {rid}", "part_id", rec.get("part_id"), part_ids, "part")
        part = table(after, "parts").get(rec.get("part_id") or "")
        if part is not None and part.get("part_number") != rec.get("part_number"):
            fail(f"component {rid}.part_number is {rec.get('part_number')!r} but part "
                 f"{part.get('part_id')}.part_number is {part.get('part_number')!r}; "
                 f"the component snapshot must match its stock article")
        if rec.get("status") == "installed" and rec.get("removal_date"):
            fail(f"component {rid} is installed but carries removal_date {rec.get('removal_date')!r}; "
                 f"installed components must have removal_date null")

    for rid in sorted(table(after, "ad_compliance")):
        rec = table(after, "ad_compliance")[rid]
        check_ref(f"ad_compliance {rid}", "aircraft_id", rec.get("aircraft_id"), aircraft_ids, "aircraft")
        check_ref(f"ad_compliance {rid}", "ad_id", rec.get("ad_id"), ad_ids, "AD")
        if rec.get("status") == "not_applicable" and rec.get("applicability") == "applicable":
            fail(f"ad_compliance {rid}.status is 'not_applicable' while applicability is 'applicable'; "
                 f"set applicability to 'not_applicable' or record a compliance status of complied")

    for rid in sorted(table(after, "discrepancies")):
        rec = table(after, "discrepancies")[rid]
        check_ref(f"discrepancy {rid}", "aircraft_id", rec.get("aircraft_id"), aircraft_ids, "aircraft")
        check_ref(f"discrepancy {rid}", "mel_deferral_id", rec.get("mel_deferral_id"), deferral_ids, "MEL deferral")
        if rec.get("status") == "deferred" and not rec.get("mel_deferral_id"):
            fail(f"discrepancy {rid}.status is 'deferred' without a mel_deferral_id; "
                 f"a deferred squawk must link its MEL deferral")

    for rid in sorted(table(after, "mel_deferrals")):
        rec = table(after, "mel_deferrals")[rid]
        check_ref(f"mel_deferral {rid}", "aircraft_id", rec.get("aircraft_id"), aircraft_ids, "aircraft")
        check_ref(f"mel_deferral {rid}", "discrepancy_id", rec.get("discrepancy_id"), discrepancy_ids, "discrepancy")
        check_ref(f"mel_deferral {rid}", "authorized_by_person_id", rec.get("authorized_by_person_id"),
                  person_ids, "person")
        if rec.get("mel_category") == "A" and not rec.get("interval_specified_days"):
            fail(f"mel_deferral {rid} is category A without interval_specified_days; "
                 f"category A requires an operator-specified interval in days")

    for rid in sorted(table(after, "work_orders")):
        rec = table(after, "work_orders")[rid]
        check_ref(f"work_order {rid}", "aircraft_id", rec.get("aircraft_id"), aircraft_ids, "aircraft")
        check_ref(f"work_order {rid}", "customer_id", rec.get("customer_id"), customer_ids, "customer")
        for did in rec.get("discrepancy_ids") or []:
            check_ref(f"work_order {rid}", "discrepancy_ids", did, discrepancy_ids, "discrepancy")

    for rid in sorted(table(after, "work_order_tasks")):
        rec = table(after, "work_order_tasks")[rid]
        check_ref(f"task {rid}", "work_order_id", rec.get("work_order_id"), work_order_ids, "work order")
        if rec.get("status") == "accomplished" and not rec.get("performed_by_person_id"):
            fail(f"task {rid} is accomplished without a performed_by_person_id; "
                 f"an accomplished task must carry its Section 43.9 signature")

    for rid in sorted(table(after, "aircraft_maintenance_items")):
        rec = table(after, "aircraft_maintenance_items")[rid]
        check_ref(f"aircraft_maintenance_item {rid}", "aircraft_id", rec.get("aircraft_id"), aircraft_ids, "aircraft")
        check_ref(f"aircraft_maintenance_item {rid}", "item_id", rec.get("item_id"), item_ids, "program item")

    for rid in sorted(table(after, "maintenance_records")):
        rec = table(after, "maintenance_records")[rid]
        check_ref(f"maintenance_record {rid}", "aircraft_id", rec.get("aircraft_id"), aircraft_ids, "aircraft")
        check_ref(f"maintenance_record {rid}", "work_order_id", rec.get("work_order_id"), work_order_ids, "work order")
        check_ref(f"maintenance_record {rid}", "task_id", rec.get("task_id"), task_ids, "task")
        check_ref(f"maintenance_record {rid}", "component_id", rec.get("component_id"), component_ids, "component")
        if rec.get("form_337_required") and not rec.get("form_337_reference"):
            fail(f"maintenance_record {rid}.form_337_required is true without a form_337_reference; "
                 f"supply the Form 337 tracking reference")

    for rid in sorted(table(after, "flight_segments")):
        rec = table(after, "flight_segments")[rid]
        check_ref(f"flight_segment {rid}", "aircraft_id", rec.get("aircraft_id"), aircraft_ids, "aircraft")

    # committed history is immutable
    before_records = table(before, "maintenance_records")
    after_records = table(after, "maintenance_records")
    for rid in sorted(before_records):
        if rid in after_records and after_records[rid] != before_records[rid]:
            fail(f"maintenance_record {rid} is committed legal history and must not be edited; "
                 f"write a new record instead")

    before_wos = table(before, "work_orders")
    after_wos = table(after, "work_orders")
    for rid in sorted(before_wos):
        if before_wos[rid].get("status") == "closed" and rid in after_wos and after_wos[rid] != before_wos[rid]:
            fail(f"work_order {rid} is closed and immutable; open a new work order instead of editing it")

    if mode == "seed":
        items_by_aircraft = {value.get("aircraft_id")
                             for value in table(after, "aircraft_maintenance_items").values()}
        for rid in sorted(table(after, "aircraft")):
            if rid not in items_by_aircraft:
                fail(f"aircraft {rid} has no aircraft_maintenance_items rows; every aircraft needs at least one "
                     f"per-aircraft inspection item state")
        for rid in sorted(table(after, "aircraft")):
            rec = table(after, "aircraft")[rid]
            if not rec.get("inspection_program_code"):
                fail(f"aircraft {rid}.inspection_program_code is empty; every aircraft must reference an "
                     f"approved inspection program")


def advance(state: dict, new_time: str) -> dict:
    """Apply the runtime clock advance and every time-driven state transition."""
    new_state = copy.deepcopy(state)
    new_state["current_time"] = new_time
    today = _parse_iso(new_time)
    profile = new_state.get("desk_profile")
    if isinstance(profile, dict):
        profile["today"] = new_time[:10]
    if today is None:
        return new_state

    for deferral in (new_state.get("mel_deferrals") or {}).values():
        due = _parse_iso(deferral.get("due_date"))
        if due is None:
            continue
        deferral["days_remaining"] = (due - today).days
        if deferral.get("status") == "open" and today > due:
            deferral["status"] = "expired"

    for equipment in (new_state.get("tool_equipment") or {}).values():
        due = _parse_iso(equipment.get("next_calibration_due"))
        if due is not None and today > due and equipment.get("status") == "serviceable":
            equipment["status"] = "out_of_calibration"

    return new_state


# ==========================================================================
# Environment
# ==========================================================================
class AirworthinessMaintenanceControlDesk:
    """Maintenance-control / quality-control desk of Cactus Sky Aviation, LLC."""

    _STATUS_RANK = {"expired": 0, "overdue": 0, "due": 1, "due_soon": 2, "compliant": 3}

    def __init__(self, config: dict):
        """Initialise the desk; ALL state lives in self.config."""
        self.config = MainModel(**config)
        today = self._today()
        for deferral in self.config.mel_deferrals.values():
            due = _parse_iso(deferral.due_date)
            if due is not None:
                deferral.days_remaining = (due - today).days
        for acft in sorted(self.config.aircraft.values(), key=lambda a: a.aircraft_id):
            self._refresh_aircraft(acft)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------
    def _today(self) -> date:
        parsed = _parse_iso(self.config.current_time) or _parse_iso(self.config.desk_profile.today)
        return parsed or date(2026, 3, 9)

    def _today_iso(self) -> str:
        return self._today().isoformat()

    def _now(self) -> str:
        return self.config.current_time

    def _err(self, code: str, message: str, status: int = 400, details: Optional[dict] = None) -> dict:
        stamp = "".join(ch for ch in self.config.current_time if ch.isdigit())[:14] or "0"
        error: dict = {"code": code, "message": message, "status": status}
        if details:
            error["details"] = details
        error["request_id"] = f"req_{stamp}_{code[:12]}"
        return {"error": error}

    @staticmethod
    def _page_slice(rows: List[dict], limit: Optional[int], offset: Optional[int]) -> dict:
        size = limit if isinstance(limit, int) and limit > 0 else 50
        start = offset if isinstance(offset, int) and offset >= 0 else 0
        total = len(rows)
        return {
            "rows": rows[start:start + size],
            "pagination": {
                "page": (start // size) + 1,
                "per_page": size,
                "total_count": total,
                "has_more": start + size < total,
            },
        }

    def _alloc(self, counter_attr: str, prefix: str, width: int, collection: dict) -> str:
        value = getattr(self.config, counter_attr)
        while True:
            value += 1
            candidate = f"{prefix}{value:0{width}d}"
            if candidate not in collection:
                setattr(self.config, counter_attr, value)
                return candidate

    def _alloc_work_order_id(self) -> str:
        year = self._today().year
        value = self.config.work_order_seq
        while True:
            value += 1
            candidate = f"WO-{year}-{value:05d}"
            if candidate not in self.config.work_orders:
                self.config.work_order_seq = value
                return candidate

    def _alloc_record_id(self) -> str:
        return self._alloc("record_seq", "mrec_", 6, self.config.maintenance_records)

    def _ref(self, table: str) -> List[ReferenceTable]:
        return sorted((row for row in self.config.reference_rows.values() if row.table == table),
                      key=lambda row: row.code)

    def _ref_codes(self, table: str) -> List[str]:
        return [row.code for row in self._ref(table)]

    def _ref_row(self, table: str, code: str) -> Optional[ReferenceTable]:
        return self.config.reference_rows.get(f"{table}::{code}")

    def _person(self, person_id: Optional[str]) -> Optional[AuthorizedPersonnel]:
        if not person_id:
            return None
        return self.config.personnel.get(person_id)

    @staticmethod
    def _as_float(value) -> Optional[float]:
        """Coerce a caller-supplied number to float; None when it is not numeric."""
        if value is None or isinstance(value, bool):
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def _ia_current(self, person: AuthorizedPersonnel, today: Optional[date] = None) -> bool:
        if not person.inspection_authorization:
            return False
        expiry = _parse_iso(person.ia_expiration_date)
        if expiry is None:
            return False
        return expiry >= (today or self._today())

    def _scope_ok(self, person: AuthorizedPersonnel, scope: Optional[str]) -> bool:
        if not scope:
            return True
        return scope in person.ratings or scope in person.rts_scope

    def _signer_authorized(self, person_id: Optional[str], scope: Optional[str] = None) -> bool:
        person = self._person(person_id)
        if person is None or person.status != "active":
            return False
        if person.certificate_type == "none" and not person.part_145_authorized_rts:
            return False
        return self._scope_ok(person, scope)

    # ------------------------------------------------------------------
    # derived due-state machinery
    # ------------------------------------------------------------------
    def _due_state(self, today: date, cur_hours: Optional[float] = None,
                   due_hours: Optional[float] = None, cur_cycles: Optional[int] = None,
                   due_cycles: Optional[int] = None, due_date: Optional[str] = None,
                   tolerance_hours: int = 0, interval_hours: Optional[int] = None,
                   interval_cycles: Optional[int] = None) -> dict:
        policy = self.config.desk_profile.due_soon_policy or {}
        remaining_hours = None if (due_hours is None or cur_hours is None) else round(due_hours - cur_hours, 1)
        remaining_cycles = None if (due_cycles is None or cur_cycles is None) else due_cycles - cur_cycles
        remaining_days = None
        parsed_due = _parse_iso(due_date)
        if parsed_due is not None:
            remaining_days = (parsed_due - today).days

        overdue = False
        if remaining_hours is not None and remaining_hours < -abs(tolerance_hours):
            overdue = True
        if remaining_cycles is not None and remaining_cycles < 0:
            overdue = True
        if remaining_days is not None and remaining_days < 0:
            overdue = True

        due = False
        if not overdue:
            if remaining_hours is not None and remaining_hours <= 0:
                due = True
            if remaining_cycles is not None and remaining_cycles <= 0:
                due = True
            if remaining_days is not None and remaining_days == 0:
                due = True

        due_soon = False
        if not overdue and not due:
            hours_pct = policy.get("hours_pct", 10)
            cycles_pct = policy.get("cycles_pct", 10)
            calendar_days = policy.get("calendar_days", 30)
            if remaining_hours is not None and interval_hours:
                if remaining_hours <= interval_hours * hours_pct / 100.0:
                    due_soon = True
            if remaining_cycles is not None and interval_cycles:
                if remaining_cycles <= interval_cycles * cycles_pct / 100.0:
                    due_soon = True
            if remaining_days is not None and remaining_days <= calendar_days:
                due_soon = True

        status = "overdue" if overdue else ("due" if due else ("due_soon" if due_soon else "compliant"))
        return {
            "status": status,
            "remaining_hours": remaining_hours,
            "remaining_cycles": remaining_cycles,
            "remaining_days": remaining_days,
        }

    def _mel_status(self, deferral: MelDeferral, today: Optional[date] = None) -> str:
        today = today or self._today()
        if deferral.status == "closed":
            return "closed"
        due = _parse_iso(deferral.due_date)
        if due is not None and today > due:
            return "expired"
        return deferral.status

    def _component_remaining(self, component: Component) -> dict:
        remaining_hours = None
        remaining_cycles = None
        percentages: List[float] = []
        if component.life_limit_hours:
            remaining_hours = round(component.life_limit_hours - component.current_hours_since_new, 1)
            percentages.append(max(0.0, remaining_hours / component.life_limit_hours * 100.0))
        if component.life_limit_cycles:
            remaining_cycles = component.life_limit_cycles - component.current_cycles_since_new
            percentages.append(max(0.0, remaining_cycles / component.life_limit_cycles * 100.0))
        percent = round(min(percentages), 1) if percentages else 100.0
        at_limit = False
        if remaining_hours is not None and remaining_hours <= 0:
            at_limit = True
        if remaining_cycles is not None and remaining_cycles <= 0:
            at_limit = True
        return {
            "remaining_hours": remaining_hours,
            "remaining_cycles": remaining_cycles,
            "percent_life_remaining": percent,
            "at_limit": at_limit,
        }

    def _equipment_state(self, equipment: ToolEquipment, today: Optional[date] = None) -> dict:
        today = today or self._today()
        due = _parse_iso(equipment.next_calibration_due)
        days = (due - today).days if due is not None else None
        status = equipment.status
        if equipment.calibration_required and days is not None and days < 0 and status == "serviceable":
            status = "out_of_calibration"
        return {"status": status, "remaining_days": days}

    def _blockers(self, acft: Aircraft, today: Optional[date] = None) -> List[dict]:
        today = today or self._today()
        out: List[dict] = []

        for compliance in sorted(self.config.ad_compliance.values(), key=lambda c: c.compliance_id):
            if compliance.aircraft_id != acft.aircraft_id or compliance.applicability != "applicable":
                continue
            if compliance.status == "not_applicable":
                continue
            ad = self.config.airworthiness_directives.get(compliance.ad_id)
            if ad is None:
                continue
            if compliance.terminating and compliance.status == "complied":
                continue
            state = self._due_state(today, acft.total_hours, compliance.next_due_hours, acft.total_cycles,
                                    compliance.next_due_cycles, compliance.next_due_date)
            if state["status"] != "overdue":
                continue
            out.append({
                "type": "airworthiness_directive",
                "reference": f"AD {ad.ad_number}",
                "subject": ad.subject,
                "regulation": "14 CFR Part 39; 14 CFR 91.417(b)(2)",
                "overdue_hours": None if (state["remaining_hours"] is None or state["remaining_hours"] >= 0)
                else round(abs(state["remaining_hours"]), 1),
                "overdue_days": None if (state["remaining_days"] is None or state["remaining_days"] >= 0)
                else abs(state["remaining_days"]),
                "required_before_next_flight": True,
                "recovery": f"record_ad_compliance(compliance_id={compliance.compliance_id})",
            })

        for state_row in sorted(self.config.aircraft_maintenance_items.values(), key=lambda m: m.status_id):
            if state_row.aircraft_id != acft.aircraft_id:
                continue
            item = self.config.inspection_program_items.get(state_row.item_id)
            if item is None or not item.mandatory:
                continue
            state = self._due_state(today, acft.total_hours, state_row.next_due_hours, acft.total_cycles,
                                    state_row.next_due_cycles, state_row.next_due_date,
                                    tolerance_hours=item.tolerance_hours, interval_hours=item.interval_hours,
                                    interval_cycles=item.interval_cycles)
            if state["status"] != "overdue":
                continue
            out.append({
                "type": "inspection",
                "reference": item.title,
                "item_id": item.item_id,
                "regulation": _ITEM_CITATIONS.get(item.task_code, "14 CFR 91.409"),
                "overdue_hours": None if (state["remaining_hours"] is None or state["remaining_hours"] >= 0)
                else round(abs(state["remaining_hours"]), 1),
                "overdue_days": None if (state["remaining_days"] is None or state["remaining_days"] >= 0)
                else abs(state["remaining_days"]),
                "required_before_next_flight": True,
                "recovery": (f"return_to_service(aircraft_id={acft.aircraft_id}, work_order_id=<open work order>) "
                             f"with a task sourced from {item.item_id}"),
            })

        for deferral in sorted(self.config.mel_deferrals.values(), key=lambda m: m.deferral_id):
            if deferral.aircraft_id != acft.aircraft_id:
                continue
            if self._mel_status(deferral, today) != "expired":
                continue
            out.append({
                "type": "mel_deferral",
                "reference": deferral.mel_reference,
                "regulation": "14 CFR 91.213; 14 CFR 135.179; MMEL Policy Letter 25",
                "deferral_id": deferral.deferral_id,
                "due_date": deferral.due_date,
                "required_before_next_flight": True,
                "recovery": (f"correct_discrepancy(discrepancy_id={deferral.discrepancy_id}, "
                             f"work_order_id=<open work order>)"),
            })

        for component in sorted(self.config.components.values(), key=lambda c: c.component_id):
            if component.aircraft_id != acft.aircraft_id or component.status != "installed":
                continue
            remaining = self._component_remaining(component)
            if not remaining["at_limit"]:
                continue
            out.append({
                "type": "life_limited_component",
                "reference": f"{component.component_id} {component.description} s/n {component.serial_number}",
                "regulation": "ICA Airworthiness Limitations Section, 14 CFR 23.1529",
                "remaining_hours": remaining["remaining_hours"],
                "remaining_cycles": remaining["remaining_cycles"],
                "required_before_next_flight": True,
                "recovery": (f"remove_part(component_id={component.component_id}, work_order_id=<open work order>) "
                             f"then install_part with a serviceable article"),
            })

        for disc in sorted(self.config.discrepancies.values(), key=lambda d: d.discrepancy_id):
            if disc.aircraft_id != acft.aircraft_id or disc.severity != "grounding":
                continue
            if disc.status not in ("open", "deferred"):
                continue
            out.append({
                "type": "grounding_discrepancy",
                "reference": f"{disc.discrepancy_id} ATA {disc.ata_chapter} {disc.description}",
                "regulation": "14 CFR 91.7; 14 CFR 43.13(a)",
                "discrepancy_id": disc.discrepancy_id,
                "required_before_next_flight": True,
                "recovery": (f"open_work_order(aircraft_id={acft.aircraft_id}, "
                             f"discrepancy_ids=['{disc.discrepancy_id}']) then correct_discrepancy"),
            })

        if acft.status == "out_of_service":
            out.append({
                "type": "aircraft_status",
                "reference": acft.tail_number,
                "regulation": "14 CFR 91.7(b); 14 CFR 135.65",
                "status": acft.status,
                "required_before_next_flight": True,
                "recovery": "an out_of_service aircraft is terminal for this scenario",
            })
        return out

    def _state_row_for_item(self, aircraft_id: str, item_id: Optional[str]) -> Optional[AircraftMaintenanceItem]:
        """Resolve a per-aircraft maintenance-item row by its item_id, never by rebuilding its ids."""
        if not item_id:
            return None
        for state_row in sorted(self.config.aircraft_maintenance_items.values(),
                                key=lambda m: m.status_id):
            if state_row.aircraft_id == aircraft_id and state_row.item_id == item_id:
                return state_row
        return None

    def _item_blocker_cleared(self, blocker: dict, acft: Aircraft, today: date) -> bool:
        """True only when the blocker's maintenance item re-derives to non-overdue."""
        item_id = blocker.get("item_id")
        if not item_id:
            return False
        item = self.config.inspection_program_items.get(item_id)
        state_row = self._state_row_for_item(acft.aircraft_id, item_id)
        if item is None or state_row is None:
            return False
        state = self._due_state(today, acft.total_hours, state_row.next_due_hours, acft.total_cycles,
                                state_row.next_due_cycles, state_row.next_due_date,
                                tolerance_hours=item.tolerance_hours, interval_hours=item.interval_hours,
                                interval_cycles=item.interval_cycles)
        return state["status"] != "overdue" and state_row.status != "overdue"

    def _credit_source_item(self, task: WorkOrderTask, wo: WorkOrder, acft: Aircraft,
                            performed: str) -> None:
        """Apply a signed task's accomplishment to its source inspection-program item."""
        if not task.source_item_id:
            return
        item = self.config.inspection_program_items.get(task.source_item_id)
        if item is None:
            return
        state_row = self._state_row_for_item(acft.aircraft_id, task.source_item_id)
        if state_row is None or state_row.item_id != item.item_id:
            return
        performed_day = _parse_iso(performed)
        state_row.last_accomplished_date = performed
        state_row.last_accomplished_hours = _hr(acft.total_hours)
        state_row.last_accomplished_cycles = acft.total_cycles
        state_row.next_due_hours = (round(acft.total_hours + item.interval_hours, 1)
                                    if item.interval_hours else None)
        state_row.next_due_cycles = (acft.total_cycles + item.interval_cycles
                                     if item.interval_cycles else None)
        state_row.next_due_date = (_add_months(performed_day, item.interval_months).isoformat()
                                   if (performed_day is not None and item.interval_months) else None)
        state_row.work_order_id = wo.work_order_id
        state = self._due_state(self._today(), acft.total_hours, state_row.next_due_hours,
                                acft.total_cycles, state_row.next_due_cycles, state_row.next_due_date,
                                tolerance_hours=item.tolerance_hours, interval_hours=item.interval_hours,
                                interval_cycles=item.interval_cycles)
        state_row.status = "overdue" if state["status"] == "overdue" else (
            "due_soon" if state["status"] in ("due", "due_soon") else "compliant")

    def _refresh_aircraft(self, acft: Aircraft) -> None:
        today = self._today()
        acft.open_discrepancy_count = sum(
            1 for d in self.config.discrepancies.values()
            if d.aircraft_id == acft.aircraft_id and d.status in ("open", "deferred")
        )
        acft.open_mel_count = sum(
            1 for m in self.config.mel_deferrals.values()
            if m.aircraft_id == acft.aircraft_id and self._mel_status(m, today) == "open"
        )
        acft.airworthy = len(self._blockers(acft, today)) == 0
        acft.updated_at = self._now()

    # ------------------------------------------------------------------
    # deadline inventory
    # ------------------------------------------------------------------
    def _deadline_rows(self, today: Optional[date] = None,
                       aircraft_id: Optional[str] = None) -> List[dict]:
        today = today or self._today()
        rows: List[dict] = []

        for state_row in sorted(self.config.aircraft_maintenance_items.values(), key=lambda m: m.status_id):
            if aircraft_id and state_row.aircraft_id != aircraft_id:
                continue
            acft = self.config.aircraft.get(state_row.aircraft_id)
            item = self.config.inspection_program_items.get(state_row.item_id)
            if acft is None or item is None:
                continue
            state = self._due_state(today, acft.total_hours, state_row.next_due_hours, acft.total_cycles,
                                    state_row.next_due_cycles, state_row.next_due_date,
                                    tolerance_hours=item.tolerance_hours, interval_hours=item.interval_hours,
                                    interval_cycles=item.interval_cycles)
            rows.append({
                "deadline_id": f"dl_{state_row.status_id}",
                "category": "inspection",
                "subject_type": "aircraft",
                "subject_id": acft.aircraft_id,
                "reference": item.title,
                "item_id": item.item_id,
                "obligation": f"Accomplish {item.title}",
                "regulation": _ITEM_CITATIONS.get(item.task_code, "14 CFR 91.409"),
                "basis_date": state_row.last_accomplished_date,
                "basis_hours": state_row.last_accomplished_hours,
                "due_date": state_row.next_due_date,
                "due_hours": state_row.next_due_hours,
                "due_cycles": state_row.next_due_cycles,
                "remaining_days": state["remaining_days"],
                "remaining_hours": state["remaining_hours"],
                "remaining_cycles": state["remaining_cycles"],
                "status": state["status"],
                "blocking_dispatch": bool(item.mandatory) and state["status"] == "overdue",
                "consequence": "Aircraft may not be operated until the required inspection is accomplished.",
            })

        for compliance in sorted(self.config.ad_compliance.values(), key=lambda c: c.compliance_id):
            if aircraft_id and compliance.aircraft_id != aircraft_id:
                continue
            if compliance.applicability != "applicable" or compliance.status == "not_applicable":
                continue
            acft = self.config.aircraft.get(compliance.aircraft_id)
            ad = self.config.airworthiness_directives.get(compliance.ad_id)
            if acft is None or ad is None:
                continue
            if compliance.terminating and compliance.status == "complied":
                continue
            state = self._due_state(today, acft.total_hours, compliance.next_due_hours, acft.total_cycles,
                                    compliance.next_due_cycles, compliance.next_due_date)
            rows.append({
                "deadline_id": f"dl_{compliance.aircraft_id}_{compliance.ad_id}",
                "category": "airworthiness_directive",
                "subject_type": "aircraft",
                "subject_id": acft.aircraft_id,
                "reference": f"AD {ad.ad_number}",
                "compliance_id": compliance.compliance_id,
                "obligation": f"Comply with AD {ad.ad_number} ({ad.subject})",
                "regulation": "14 CFR Part 39",
                "basis_date": compliance.last_complied_date,
                "basis_hours": compliance.last_complied_hours,
                "due_date": compliance.next_due_date,
                "due_hours": compliance.next_due_hours,
                "due_cycles": compliance.next_due_cycles,
                "remaining_days": state["remaining_days"],
                "remaining_hours": state["remaining_hours"],
                "remaining_cycles": state["remaining_cycles"],
                "status": state["status"],
                "blocking_dispatch": state["status"] == "overdue",
                "consequence": "Aircraft may not be operated; AD non-compliance invalidates airworthiness.",
            })

        for deferral in sorted(self.config.mel_deferrals.values(), key=lambda m: m.deferral_id):
            if aircraft_id and deferral.aircraft_id != aircraft_id:
                continue
            status = self._mel_status(deferral, today)
            if status == "closed":
                continue
            due = _parse_iso(deferral.due_date)
            remaining_days = (due - today).days if due is not None else None
            if status == "expired":
                derived = "expired"
            elif remaining_days is not None and remaining_days == 0:
                derived = "due"
            elif remaining_days is not None and remaining_days <= 30:
                derived = "due_soon"
            else:
                derived = "compliant"
            rows.append({
                "deadline_id": f"dl_{deferral.deferral_id}",
                "category": "mel_deferral",
                "subject_type": "aircraft",
                "subject_id": deferral.aircraft_id,
                "reference": deferral.mel_reference,
                "obligation": f"Correct MEL item {deferral.mel_item_code} (category {deferral.mel_category})",
                "regulation": "14 CFR 91.213; 14 CFR 135.179; MMEL Policy Letter 25",
                "basis_date": deferral.deferred_date,
                "basis_hours": None,
                "due_date": deferral.due_date,
                "due_hours": None,
                "due_cycles": None,
                "remaining_days": remaining_days,
                "remaining_hours": None,
                "remaining_cycles": None,
                "status": derived,
                "blocking_dispatch": status == "expired",
                "consequence": "An expired MEL deferral is a hard airworthiness blocker until the defect is corrected.",
            })

        for component in sorted(self.config.components.values(), key=lambda c: c.component_id):
            if component.status != "installed":
                continue
            if aircraft_id and component.aircraft_id != aircraft_id:
                continue
            remaining = self._component_remaining(component)
            pct = remaining["percent_life_remaining"]
            if remaining["at_limit"]:
                derived = "overdue"
            elif pct <= 10.0:
                derived = "due_soon"
            else:
                derived = "compliant"
            rows.append({
                "deadline_id": f"dl_{component.component_id}_llp",
                "category": "life_limited_component",
                "subject_type": "component",
                "subject_id": component.component_id,
                "reference": f"{component.description} s/n {component.serial_number}",
                "obligation": "Retire or replace the life-limited article at its ALS limit",
                "regulation": "ICA Airworthiness Limitations Section, 14 CFR 23.1529",
                "basis_date": component.installation_date,
                "basis_hours": component.installation_aircraft_hours,
                "due_date": None,
                "due_hours": component.life_limit_hours,
                "due_cycles": component.life_limit_cycles,
                "remaining_days": None,
                "remaining_hours": remaining["remaining_hours"],
                "remaining_cycles": remaining["remaining_cycles"],
                "status": derived,
                "blocking_dispatch": remaining["at_limit"],
                "consequence": ("A life-limited article beyond its limit grounds the aircraft and must be scrapped "
                                "on removal."),
            })

        if not aircraft_id:
            for part in sorted(self.config.parts.values(), key=lambda p: p.part_id):
                if not part.expiration_date or part.quantity <= 0:
                    continue
                due = _parse_iso(part.expiration_date)
                if due is None:
                    continue
                remaining_days = (due - today).days
                if remaining_days < 0:
                    derived = "expired"
                elif remaining_days == 0:
                    derived = "due"
                elif remaining_days <= 30:
                    derived = "due_soon"
                else:
                    derived = "compliant"
                rows.append({
                    "deadline_id": f"dl_{part.part_id}_shelf",
                    "category": "shelf_life_part",
                    "subject_type": "part",
                    "subject_id": part.part_id,
                    "reference": f"{part.part_number} {part.description}",
                    "obligation": "Shelf life expiry (cure date plus shelf-life months)",
                    "regulation": "AC 20-62E; 14 CFR 43.13(a)",
                    "basis_date": part.cure_date,
                    "basis_hours": None,
                    "due_date": part.expiration_date,
                    "due_hours": None,
                    "due_cycles": None,
                    "remaining_days": remaining_days,
                    "remaining_hours": None,
                    "remaining_cycles": None,
                    "status": derived,
                    "blocking_dispatch": False,
                    "consequence": "Expired shelf-life stock may not be installed on an aircraft.",
                })

        for equipment in sorted(self.config.tool_equipment.values(), key=lambda e: e.equipment_id):
            if not equipment.calibration_required:
                continue
            state = self._equipment_state(equipment, today)
            remaining_days = state["remaining_days"]
            if remaining_days is not None and remaining_days < 0:
                derived = "overdue"
            elif remaining_days is not None and remaining_days == 0:
                derived = "due"
            elif remaining_days is not None and remaining_days <= 30:
                derived = "due_soon"
            else:
                derived = "compliant"
            rows.append({
                "deadline_id": f"dl_{equipment.equipment_id}_cal",
                "category": "equipment_calibration",
                "subject_type": "equipment",
                "subject_id": equipment.equipment_id,
                "reference": equipment.description,
                "obligation": f"Calibration of {equipment.description}",
                "regulation": "14 CFR 145.109(c); QCM Rev 14 Section 5.4",
                "basis_date": equipment.last_calibration_date,
                "basis_hours": None,
                "due_date": equipment.next_calibration_due,
                "due_hours": None,
                "due_cycles": None,
                "remaining_days": remaining_days,
                "remaining_hours": None,
                "remaining_cycles": None,
                "status": derived,
                "blocking_dispatch": False,
                "consequence": ("Out-of-calibration equipment may not be used for regulated tests such as "
                                "14 CFR 91.413."),
                "equipment_status": state["status"],
            })

        for person in sorted(self.config.personnel.values(), key=lambda p: p.person_id):
            if not person.inspection_authorization:
                continue
            expiry = _parse_iso(person.ia_expiration_date)
            if expiry is None:
                continue
            remaining_days = (expiry - today).days
            if remaining_days < 0:
                derived = "expired"
            elif remaining_days == 0:
                derived = "due"
            elif remaining_days <= 30:
                derived = "due_soon"
            else:
                derived = "compliant"
            rows.append({
                "deadline_id": f"dl_person_{person.person_id}_ia",
                "category": "personnel_authorization",
                "subject_type": "person",
                "subject_id": person.person_id,
                "reference": f"IA {person.person_id}",
                "obligation": "Inspection authorization expires",
                "regulation": "14 CFR 65.91(c)",
                "basis_date": person.hire_date,
                "basis_hours": None,
                "due_date": person.ia_expiration_date,
                "due_hours": None,
                "due_cycles": None,
                "remaining_days": remaining_days,
                "remaining_hours": None,
                "remaining_cycles": None,
                "status": derived,
                "blocking_dispatch": False,
                "consequence": ("No holder may approve annual/progressive inspections or return them to service."),
            })
        return rows

    def _nearest_due(self, acft: Aircraft, today: Optional[date] = None) -> Optional[dict]:
        rows = self._deadline_rows(today, aircraft_id=acft.aircraft_id)
        if not rows:
            return None
        rows.sort(key=lambda row: (self._STATUS_RANK.get(row["status"], 4), row["deadline_id"]))
        row = rows[0]
        basis = "calendar"
        if row["due_hours"] is not None:
            basis = "hours"
        elif row["due_cycles"] is not None:
            basis = "cycles"
        return {
            "category": row["category"],
            "reference": row["reference"],
            "basis": basis,
            "deadline_id": row["deadline_id"],
            "due_date": row["due_date"],
            "due_hours": row["due_hours"],
            "due_cycles": row["due_cycles"],
            "current_hours": _hr(acft.total_hours),
            "current_cycles": acft.total_cycles,
            "remaining_days": row["remaining_days"],
            "remaining_hours": row["remaining_hours"],
            "remaining_cycles": row["remaining_cycles"],
            "status": row["status"],
            "blocking_dispatch": row["blocking_dispatch"],
        }

    def _compliance_view(self, compliance: AdCompliance, ad: AirworthinessDirective,
                         person: Optional[AuthorizedPersonnel], acft: Aircraft) -> dict:
        return {
            "compliance_id": compliance.compliance_id,
            "aircraft_id": compliance.aircraft_id,
            "tail_number": acft.tail_number,
            "ad_id": compliance.ad_id,
            "ad_number": ad.ad_number,
            "status": compliance.status,
            "applicability": compliance.applicability,
            "method_of_compliance": compliance.method_of_compliance,
            "last_complied_date": compliance.last_complied_date,
            "last_complied_hours": compliance.last_complied_hours,
            "last_complied_cycles": compliance.last_complied_cycles,
            "terminating": compliance.terminating,
            "next_due_hours": compliance.next_due_hours,
            "next_due_cycles": compliance.next_due_cycles,
            "next_due_date": compliance.next_due_date,
            "approved_by_person_id": compliance.approved_by_person_id,
            "name_of_person": person.full_name if person else "",
            "certificate_number": person.certificate_number if person else "",
            "kind_of_certificate": person.certificate_type if person else "",
            "work_order_id": compliance.work_order_id,
            "record_reference": compliance.record_reference,
            "notes": compliance.notes,
        }

    # ------------------------------------------------------------------
    # 1. get_desk_profile
    # ------------------------------------------------------------------
    @tool
    def get_desk_profile(self) -> dict:
        """Read the singleton desk identity, simulated clock and policy windows.

        Returns:
            Dictionary whose data holds the desk profile, the clock and the due-soon policy.
        """
        data = self.config.desk_profile.model_dump()
        data["today"] = self._today_iso()
        data["current_time"] = self.config.current_time
        return {"data": data}

    # ------------------------------------------------------------------
    # 2. get_reference_data
    # ------------------------------------------------------------------
    @tool
    def get_reference_data(self, table: Optional[str] = None, query: Optional[str] = None,
                           limit: int = 50) -> dict:
        """Serve the code tables that validate enumerations and drive due dates.

        Args:
            table: Reference table to read; None lists every available table.
            query: Case-insensitive substring filter over code and description.
            limit: Maximum rows to return.

        Returns:
            Dictionary whose data holds the table listing or the matching rows.
        """
        names = sorted({row.table for row in self.config.reference_rows.values()})
        if not table:
            listing = [
                {"table": name,
                 "row_count": sum(1 for row in self.config.reference_rows.values() if row.table == name)}
                for name in names
            ]
            return {"data": listing, "desk_today": self._today_iso()}
        if table not in names:
            return self._err("unknown_reference_table", f"No reference table named '{table}'.", 404,
                             {"table": table, "available_tables": names})
        rows = self._ref(table)
        if query:
            needle = query.lower()
            rows = [row for row in rows if needle in row.code.lower() or needle in row.description.lower()]
        size = limit if isinstance(limit, int) and limit > 0 else 50
        data = [
            {"table": row.table, "code": row.code, "description": row.description, "attributes": row.attributes}
            for row in rows[:size]
        ]
        return {"data": data, "desk_today": self._today_iso()}

    # ------------------------------------------------------------------
    # 3. list_aircraft
    # ------------------------------------------------------------------
    @tool
    def list_aircraft(self, status: Optional[str] = None, customer_id: Optional[str] = None,
                      model: Optional[str] = None, due_within_days: Optional[int] = None,
                      limit: int = 50, offset: int = 0) -> dict:
        """List fleet aircraft with their dispatch posture and nearest due item.

        Args:
            status: Filter by aircraft status.
            customer_id: Filter by owning customer.
            model: Filter by model.
            due_within_days: Only aircraft with a due or critical item within this many calendar days.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary whose data holds the matching aircraft rows plus pagination.
        """
        today = self._today()
        rows: List[dict] = []
        for acft in sorted(self.config.aircraft.values(), key=lambda a: a.aircraft_id):
            if status and acft.status != status:
                continue
            if customer_id and acft.customer_id != customer_id:
                continue
            if model and model not in (acft.model, acft.series):
                continue
            deadlines = self._deadline_rows(today, aircraft_id=acft.aircraft_id)
            if due_within_days is not None:
                critical = False
                for row in deadlines:
                    if row["status"] in ("overdue", "expired", "due"):
                        critical = True
                        break
                    if row["remaining_days"] is not None and row["remaining_days"] <= due_within_days:
                        critical = True
                        break
                    if row["remaining_hours"] is not None and row["remaining_hours"] <= due_within_days:
                        critical = True
                        break
                if not critical:
                    continue
            rows.append({
                "aircraft_id": acft.aircraft_id,
                "tail_number": acft.tail_number,
                "make": acft.make,
                "model": acft.model,
                "customer_id": acft.customer_id,
                "status": acft.status,
                "total_hours": _hr(acft.total_hours),
                "total_cycles": acft.total_cycles,
                "airworthy": len(self._blockers(acft, today)) == 0,
                "open_discrepancy_count": sum(
                    1 for d in self.config.discrepancies.values()
                    if d.aircraft_id == acft.aircraft_id and d.status in ("open", "deferred")),
                "open_mel_count": sum(
                    1 for m in self.config.mel_deferrals.values()
                    if m.aircraft_id == acft.aircraft_id and self._mel_status(m, today) == "open"),
                "nearest_due_item": self._nearest_due(acft, today),
            })
        sliced = self._page_slice(rows, limit, offset)
        return {"data": sliced["rows"], "pagination": sliced["pagination"], "desk_today": self._today_iso()}

    # ------------------------------------------------------------------
    # 4. get_aircraft
    # ------------------------------------------------------------------
    @tool
    def get_aircraft(self, aircraft_id: Optional[str] = None) -> dict:
        """Read the full aircraft aggregate with its nested current state.

        Args:
            aircraft_id: Aircraft to read.

        Returns:
            Dictionary whose data holds the aircraft, its MELs, open squawks and installed components.
        """
        acft = self.config.aircraft.get(aircraft_id or "")
        if acft is None:
            return self._err("aircraft_not_found", f"No aircraft with id {aircraft_id}.", 404,
                             {"aircraft_id": aircraft_id})
        today = self._today()
        customer = self.config.customers.get(acft.customer_id)
        data = acft.model_dump()
        data["customer_name"] = customer.name if customer else ""
        data["airworthy"] = len(self._blockers(acft, today)) == 0
        data["nearest_due_item"] = self._nearest_due(acft, today)
        data["mel_deferrals"] = [
            {
                "deferral_id": m.deferral_id,
                "mel_reference": m.mel_reference,
                "mel_item_code": m.mel_item_code,
                "mel_category": m.mel_category,
                "deferred_date": m.deferred_date,
                "due_date": m.due_date,
                "days_remaining": (lambda due: (due - today).days if due else None)(_parse_iso(m.due_date)),
                "status": self._mel_status(m, today),
                "operational_restrictions": list(m.operational_restrictions),
            }
            for m in sorted(self.config.mel_deferrals.values(), key=lambda x: x.deferral_id)
            if m.aircraft_id == acft.aircraft_id
        ]
        data["discrepancies"] = [
            d.model_dump() for d in sorted(self.config.discrepancies.values(), key=lambda x: x.discrepancy_id)
            if d.aircraft_id == acft.aircraft_id and d.status in ("open", "deferred", "corrected")
        ]
        data["components"] = [
            {
                "component_id": c.component_id,
                "description": c.description,
                "part_number": c.part_number,
                "serial_number": c.serial_number,
                "position": c.position,
                "status": c.status,
                "remaining_hours": self._component_remaining(c)["remaining_hours"],
                "remaining_cycles": self._component_remaining(c)["remaining_cycles"],
                "percent_life_remaining": self._component_remaining(c)["percent_life_remaining"],
            }
            for c in sorted(self.config.components.values(), key=lambda x: x.component_id)
            if c.aircraft_id == acft.aircraft_id and c.status == "installed"
        ]
        data["maintenance_items"] = [
            {
                "status_id": m.status_id,
                "item_id": m.item_id,
                "title": (self.config.inspection_program_items[m.item_id].title
                          if m.item_id in self.config.inspection_program_items else ""),
                "status": m.status,
                "next_due_hours": m.next_due_hours,
                "next_due_cycles": m.next_due_cycles,
                "next_due_date": m.next_due_date,
                "work_order_id": m.work_order_id,
            }
            for m in sorted(self.config.aircraft_maintenance_items.values(), key=lambda x: x.status_id)
            if m.aircraft_id == acft.aircraft_id
        ]
        return {"data": data}

    # ------------------------------------------------------------------
    # 5. update_aircraft_status
    # ------------------------------------------------------------------
    @tool
    def update_aircraft_status(self, aircraft_id: Optional[str] = None, status: Optional[str] = None,
                               reason: Optional[str] = None, effective_date: Optional[str] = None) -> dict:
        """Move an aircraft into a non-dispatchable status.

        Args:
            aircraft_id: Aircraft to move.
            status: Target status: in_maintenance | aog | out_of_service.
            reason: Reason for the status change.
            effective_date: Effective date (ISO); defaults to desk today.

        Returns:
            Dictionary whose data holds the updated aircraft summary.
        """
        acft = self.config.aircraft.get(aircraft_id or "")
        if acft is None:
            return self._err("aircraft_not_found", f"No aircraft with id {aircraft_id}.", 404,
                             {"aircraft_id": aircraft_id})
        if status == "in_service":
            return self._err("invalid_status_transition",
                             "Use return_to_service to place an aircraft back in service.", 409,
                             {"aircraft_id": acft.aircraft_id, "requested_status": "in_service",
                              "current_status": acft.status})
        if status not in ("in_maintenance", "aog", "out_of_service"):
            return self._err("invalid_status_transition",
                             f"Status {status!r} is not a valid target; use in_maintenance, aog or out_of_service.",
                             409, {"aircraft_id": acft.aircraft_id, "requested_status": status,
                                   "accepted": ["in_maintenance", "aog", "out_of_service"]})
        if not reason:
            return self._err("reason_required", "A reason is required for an aircraft status change.", 422,
                             {"aircraft_id": acft.aircraft_id})
        effective = effective_date or self._today_iso()
        if _parse_iso(effective) is None:
            return self._err("invalid_date", f"effective_date {effective!r} is not a valid ISO date.", 422,
                             {"effective_date": effective})
        if acft.status == "out_of_service":
            return self._err("invalid_status_transition",
                             f"{acft.tail_number} is out_of_service and that status is terminal.", 409,
                             {"aircraft_id": acft.aircraft_id, "current_status": acft.status,
                              "requested_status": status})
        open_wos = sorted(
            w.work_order_id for w in self.config.work_orders.values()
            if w.aircraft_id == acft.aircraft_id and w.status not in ("closed", "cancelled")
        )
        if status == "out_of_service" and open_wos:
            return self._err("aircraft_has_open_maintenance",
                             f"{acft.tail_number} has open work orders {open_wos} and cannot be retired.", 409,
                             {"aircraft_id": acft.aircraft_id, "open_work_order_ids": open_wos})
        acft.status = status
        self._refresh_aircraft(acft)
        return {"data": {
            "aircraft_id": acft.aircraft_id,
            "tail_number": acft.tail_number,
            "status": acft.status,
            "reason": reason,
            "airworthy": acft.airworthy,
            "effective_date": effective,
            "updated_at": acft.updated_at,
        }}

    # ------------------------------------------------------------------
    # 6. record_aircraft_time
    # ------------------------------------------------------------------
    @tool
    def record_aircraft_time(self, aircraft_id: Optional[str] = None, flight_date: Optional[str] = None,
                             hours_flown: Optional[float] = None, cycles: int = 1,
                             tach_end: Optional[float] = None, departure_airport: Optional[str] = None,
                             arrival_airport: Optional[str] = None) -> dict:
        """Post a flight, advance the aircraft's hours/cycles and re-derive every due.

        Args:
            aircraft_id: Aircraft flown.
            flight_date: Flight date (ISO); may not be in the future.
            hours_flown: Hours to add; must be greater than zero.
            cycles: Cycles/landings to add.
            tach_end: Ending tachometer reading; drives tach_hours when supplied.
            departure_airport: Departure airport code.
            arrival_airport: Arrival airport code.

        Returns:
            Dictionary whose data holds the segment, the new totals and any newly overdue items.
        """
        acft = self.config.aircraft.get(aircraft_id or "")
        if acft is None:
            return self._err("aircraft_not_found", f"No aircraft with id {aircraft_id}.", 404,
                             {"aircraft_id": aircraft_id})
        hours_value = self._as_float(hours_flown)
        if hours_value is None or hours_value <= 0:
            return self._err("hours_non_positive", "hours_flown must be greater than zero.", 422,
                             {"aircraft_id": acft.aircraft_id, "hours_flown": hours_flown})
        today = self._today()
        flown = _parse_iso(flight_date or "")
        if flown is None:
            return self._err("invalid_flight_date", f"flight_date {flight_date!r} is not a valid ISO date.", 422,
                             {"flight_date": flight_date})
        if flown > today:
            return self._err("flight_date_in_future",
                             f"flight_date {flight_date} is after the desk clock {self._today_iso()}.", 422,
                             {"aircraft_id": acft.aircraft_id, "flight_date": flight_date,
                              "desk_today": self._today_iso()})
        if acft.status == "out_of_service":
            return self._err("aircraft_out_of_service",
                             f"Aircraft {acft.aircraft_id} is out_of_service; time cannot be recorded.", 409,
                             {"aircraft_id": acft.aircraft_id, "status": acft.status})
        if not isinstance(cycles, int) or cycles < 0:
            return self._err("invalid_cycles", "cycles must be a non-negative integer.", 422,
                             {"cycles": cycles})
        tach_value = self._as_float(tach_end)
        if tach_end is not None and (tach_value is None or tach_value < acft.tach_hours):
            return self._err("invalid_tach_reading",
                             f"tach_end {tach_end} is below the current tachometer {acft.tach_hours}.", 422,
                             {"aircraft_id": acft.aircraft_id, "tach_end": tach_end,
                              "current_tach_hours": acft.tach_hours})

        before_status = {m.status_id: m.status for m in self.config.aircraft_maintenance_items.values()
                         if m.aircraft_id == acft.aircraft_id}
        before_ad = {c.compliance_id: c.status for c in self.config.ad_compliance.values()
                     if c.aircraft_id == acft.aircraft_id}
        before_llp = {c.component_id for c in self.config.components.values()
                      if c.aircraft_id == acft.aircraft_id and c.status == "installed"
                      and self._component_remaining(c)["at_limit"]}

        delta_hours = round(hours_value, 1)
        delta_cycles = int(cycles)
        segment_id = self._alloc("segment_seq", "seg_", 6, self.config.flight_segments)
        segment = FlightSegment(
            segment_id=segment_id,
            aircraft_id=acft.aircraft_id,
            flight_date=flown.isoformat(),
            departure_airport=departure_airport or acft.base_airport,
            arrival_airport=arrival_airport or acft.base_airport,
            hours_flown=delta_hours,
            cycles=delta_cycles,
            tach_start=_hr(acft.tach_hours),
            tach_end=_hr(tach_value) if tach_value is not None else _hr(acft.tach_hours + delta_hours),
            recorded_by_person_id=None,
            recorded_at=self._now(),
        )
        self.config.flight_segments[segment_id] = segment

        acft.total_hours = round(acft.total_hours + delta_hours, 1)
        acft.total_cycles += delta_cycles
        acft.tach_hours = _hr(tach_value) if tach_value is not None else round(acft.tach_hours + delta_hours, 1)
        acft.hobbs_hours = round(acft.hobbs_hours + delta_hours, 1)
        if acft.last_flight_date is None or flown.isoformat() > acft.last_flight_date:
            acft.last_flight_date = flown.isoformat()

        for component in self.config.components.values():
            if component.aircraft_id != acft.aircraft_id or component.status != "installed":
                continue
            component.current_hours_since_new = round(component.current_hours_since_new + delta_hours, 1)
            component.current_cycles_since_new += delta_cycles
            component.current_hours_since_overhaul = round(component.current_hours_since_overhaul + delta_hours, 1)
            component.current_cycles_since_overhaul += delta_cycles
            remaining = self._component_remaining(component)
            component.remaining_hours = remaining["remaining_hours"]
            component.remaining_cycles = remaining["remaining_cycles"]
            component.percent_life_remaining = remaining["percent_life_remaining"]

        for state_row in self.config.aircraft_maintenance_items.values():
            if state_row.aircraft_id != acft.aircraft_id:
                continue
            item = self.config.inspection_program_items.get(state_row.item_id)
            if item is None:
                continue
            state = self._due_state(today, acft.total_hours, state_row.next_due_hours, acft.total_cycles,
                                    state_row.next_due_cycles, state_row.next_due_date,
                                    tolerance_hours=item.tolerance_hours, interval_hours=item.interval_hours,
                                    interval_cycles=item.interval_cycles)
            state_row.status = "overdue" if state["status"] == "overdue" else (
                "due_soon" if state["status"] in ("due", "due_soon") else "compliant")

        for compliance in self.config.ad_compliance.values():
            if compliance.aircraft_id != acft.aircraft_id:
                continue
            if compliance.applicability != "applicable" or compliance.status == "not_applicable":
                continue
            state = self._due_state(today, acft.total_hours, compliance.next_due_hours, acft.total_cycles,
                                    compliance.next_due_cycles, compliance.next_due_date)
            if state["status"] == "overdue":
                compliance.status = "overdue"
            elif compliance.status == "overdue":
                compliance.status = "complied"

        self._refresh_aircraft(acft)

        newly_overdue: List[dict] = []
        for row in self._deadline_rows(today, aircraft_id=acft.aircraft_id):
            if row["status"] != "overdue":
                continue
            if row["category"] == "inspection":
                if before_status.get(row["deadline_id"][3:]) != "overdue":
                    newly_overdue.append(row)
            elif row["category"] == "airworthiness_directive":
                if before_ad.get(row.get("compliance_id")) != "overdue":
                    newly_overdue.append(row)
            elif row["category"] == "life_limited_component":
                if row["subject_id"] not in before_llp:
                    newly_overdue.append(row)

        return {"data": {
            "segment_id": segment_id,
            "aircraft_id": acft.aircraft_id,
            "flight_date": segment.flight_date,
            "hours_flown": segment.hours_flown,
            "cycles": segment.cycles,
            "total_hours": _hr(acft.total_hours),
            "total_cycles": acft.total_cycles,
            "tach_hours": _hr(acft.tach_hours),
            "newly_overdue": newly_overdue,
        }}

    # ------------------------------------------------------------------
    # 7. list_airworthiness_directives
    # ------------------------------------------------------------------
    @tool
    def list_airworthiness_directives(self, aircraft_id: Optional[str] = None, ad_number: Optional[str] = None,
                                      model: Optional[str] = None, category: Optional[str] = None,
                                      ata_chapter: Optional[str] = None, status: Optional[str] = None,
                                      limit: int = 50, offset: int = 0) -> dict:
        """List the AD catalog joined to per-aircraft compliance.

        Args:
            aircraft_id: Scope to one aircraft's compliance rows.
            ad_number: Filter by AD number.
            model: Filter by applicable model.
            category: Filter by AD category.
            ata_chapter: Filter by ATA chapter.
            status: not_complied | complied | overdue | not_applicable.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary whose data holds the joined AD/compliance rows plus pagination.
        """
        today = self._today()
        rows: List[dict] = []
        if aircraft_id:
            acft = self.config.aircraft.get(aircraft_id)
            if acft is None:
                return self._err("aircraft_not_found", f"No aircraft with id {aircraft_id}.", 404,
                                 {"aircraft_id": aircraft_id})
            for compliance in sorted(self.config.ad_compliance.values(), key=lambda c: c.compliance_id):
                if compliance.aircraft_id != acft.aircraft_id:
                    continue
                ad = self.config.airworthiness_directives.get(compliance.ad_id)
                if ad is None:
                    continue
                derived = compliance.status
                if compliance.applicability == "applicable" and compliance.status != "not_applicable":
                    state = self._due_state(today, acft.total_hours, compliance.next_due_hours, acft.total_cycles,
                                            compliance.next_due_cycles, compliance.next_due_date)
                    if state["status"] == "overdue":
                        derived = "overdue"
                    elif compliance.status == "overdue":
                        derived = "complied"
                if ad_number and ad.ad_number != ad_number:
                    continue
                if model and not (ad.model == "*" or model in ad.model.split(",") or model == ad.make):
                    continue
                if category and ad.category != category:
                    continue
                if ata_chapter and ad.ata_chapter != ata_chapter:
                    continue
                if status and derived != status:
                    continue
                rows.append({
                    "ad_id": ad.ad_id,
                    "ad_number": ad.ad_number,
                    "compliance_id": compliance.compliance_id,
                    "aircraft_id": compliance.aircraft_id,
                    "category": ad.category,
                    "ata_chapter": ad.ata_chapter,
                    "subject": ad.subject,
                    "compliance_type": ad.compliance_type,
                    "interval_hours": ad.interval_hours,
                    "interval_cycles": ad.interval_cycles,
                    "interval_months": ad.interval_months,
                    "status": derived,
                    "applicability": compliance.applicability,
                    "terminating": compliance.terminating,
                    "last_complied_date": compliance.last_complied_date,
                    "last_complied_hours": compliance.last_complied_hours,
                    "next_due_date": compliance.next_due_date,
                    "next_due_hours": compliance.next_due_hours,
                    "next_due_cycles": compliance.next_due_cycles,
                    "method_of_compliance": compliance.method_of_compliance,
                    "notes": compliance.notes,
                })
        else:
            fleet_statuses: Dict[str, List[str]] = {}
            for compliance in self.config.ad_compliance.values():
                acft = self.config.aircraft.get(compliance.aircraft_id)
                if acft is None:
                    continue
                derived = compliance.status
                if compliance.applicability == "applicable" and compliance.status != "not_applicable":
                    state = self._due_state(today, acft.total_hours, compliance.next_due_hours, acft.total_cycles,
                                            compliance.next_due_cycles, compliance.next_due_date)
                    if state["status"] == "overdue":
                        derived = "overdue"
                bucket = fleet_statuses.setdefault(compliance.ad_id, [])
                if derived not in bucket:
                    bucket.append(derived)
            for ad in sorted(self.config.airworthiness_directives.values(), key=lambda a: a.ad_id):
                if ad_number and ad.ad_number != ad_number:
                    continue
                if model and not (ad.model == "*" or model in ad.model.split(",") or model == ad.make):
                    continue
                if category and ad.category != category:
                    continue
                if ata_chapter and ad.ata_chapter != ata_chapter:
                    continue
                if status and status not in fleet_statuses.get(ad.ad_id, []):
                    continue
                rows.append({
                    "ad_id": ad.ad_id, "ad_number": ad.ad_number, "category": ad.category,
                    "ata_chapter": ad.ata_chapter, "subject": ad.subject, "make": ad.make,
                    "model": ad.model, "applicability": ad.applicability,
                    "compliance_type": ad.compliance_type, "interval_hours": ad.interval_hours,
                    "interval_cycles": ad.interval_cycles, "interval_months": ad.interval_months,
                    "initial_compliance": ad.initial_compliance, "required_action": ad.required_action,
                    "referenced_document": ad.referenced_document, "effective_date": ad.effective_date,
                    "federal_register_docket": ad.federal_register_docket, "emergency": ad.emergency,
                    "supersedes": ad.supersedes, "superseded_by": ad.superseded_by,
                    "fleet_statuses": fleet_statuses.get(ad.ad_id, []),
                })
        sliced = self._page_slice(rows, limit, offset)
        return {"data": sliced["rows"], "pagination": sliced["pagination"], "desk_today": self._today_iso()}

    # ------------------------------------------------------------------
    # 8. record_ad_compliance
    # ------------------------------------------------------------------
    @tool
    def record_ad_compliance(self, compliance_id: Optional[str] = None, aircraft_id: Optional[str] = None,
                             ad_id: Optional[str] = None, status: Optional[str] = None,
                             method_of_compliance: Optional[str] = None, complied_date: Optional[str] = None,
                             aircraft_hours: Optional[float] = None, aircraft_cycles: Optional[int] = None,
                             work_order_id: Optional[str] = None, approved_by_person_id: Optional[str] = None,
                             record_reference: Optional[str] = None, notes: Optional[str] = None) -> dict:
        """Record accomplishment or non-applicability of an AD on an aircraft.

        Args:
            compliance_id: Compliance row to update (preferred).
            aircraft_id: Aircraft when addressing by aircraft and AD.
            ad_id: AD when addressing by aircraft and AD.
            status: complied | not_applicable.
            method_of_compliance: How the AD was accomplished.
            complied_date: Compliance date (ISO); defaults to desk today.
            aircraft_hours: Aircraft hours at compliance; defaults to the current total.
            aircraft_cycles: Aircraft cycles at compliance; defaults to the current total.
            work_order_id: Work order performing the AD.
            approved_by_person_id: Authorized approver.
            record_reference: Maintenance record reference.
            notes: Notes; required when status is not_applicable.

        Returns:
            Dictionary whose data holds the updated compliance row with derived next dues.
        """
        compliance: Optional[AdCompliance] = None
        if compliance_id:
            compliance = self.config.ad_compliance.get(compliance_id)
            if compliance is None:
                return self._err("compliance_not_found", f"No AD compliance record {compliance_id}.", 404,
                                 {"compliance_id": compliance_id})
        elif aircraft_id and ad_id:
            matches = [c for c in self.config.ad_compliance.values()
                       if c.aircraft_id == aircraft_id and c.ad_id == ad_id]
            if not matches:
                return self._err("compliance_not_found",
                                 f"No AD compliance row for aircraft {aircraft_id} and AD {ad_id}.", 404,
                                 {"aircraft_id": aircraft_id, "ad_id": ad_id})
            compliance = sorted(matches, key=lambda c: c.compliance_id)[0]
        else:
            return self._err("missing_identifier",
                             "Supply compliance_id, or aircraft_id together with ad_id.", 422, {})

        acft = self.config.aircraft.get(compliance.aircraft_id)
        ad = self.config.airworthiness_directives.get(compliance.ad_id)
        if acft is None or ad is None:
            return self._err("compliance_not_found",
                             f"Compliance record {compliance.compliance_id} references unknown aircraft or AD.", 404,
                             {"compliance_id": compliance.compliance_id})
        if compliance.applicability != "applicable":
            return self._err("ad_not_applicable_to_aircraft",
                             f"AD {ad.ad_number} is not applicable to {acft.aircraft_id}.", 422,
                             {"aircraft_id": acft.aircraft_id, "ad_id": ad.ad_id,
                              "applicability": compliance.applicability})
        if status not in ("complied", "not_applicable"):
            return self._err("invalid_status", "status must be complied or not_applicable.", 422,
                             {"status": status, "accepted": ["complied", "not_applicable"]})
        if status == "not_applicable" and not notes:
            return self._err("notes_required_for_not_applicable",
                             "notes are required when a compliance record is marked not_applicable.", 422,
                             {"compliance_id": compliance.compliance_id})
        if not approved_by_person_id:
            return self._err("signer_not_authorized",
                             "approved_by_person_id is required to record AD compliance.", 403,
                             {"compliance_id": compliance.compliance_id,
                              "accepted": sorted(p for p, v in self.config.personnel.items()
                                                 if v.status == "active" and v.certificate_type != "none")[:4]})
        person = self._person(approved_by_person_id)
        if not self._signer_authorized(approved_by_person_id):
            return self._err("signer_not_authorized",
                             f"{approved_by_person_id} is not an active authorized approver.", 403,
                             {"approved_by_person_id": approved_by_person_id,
                              "accepted": sorted(p for p, v in self.config.personnel.items()
                                                 if v.status == "active" and v.certificate_type != "none")[:4]})
        complied = complied_date or self._today_iso()
        complied_day = _parse_iso(complied)
        if complied_day is None:
            return self._err("invalid_date", f"complied_date {complied!r} is not a valid ISO date.", 422,
                             {"complied_date": complied})
        effective = _parse_iso(ad.effective_date)
        if effective is not None and complied_day < effective:
            return self._err("complied_date_before_effective_date",
                             f"complied_date {complied} precedes AD {ad.ad_number} effective date "
                             f"{ad.effective_date}.", 422,
                             {"complied_date": complied, "effective_date": ad.effective_date})
        if work_order_id:
            wo = self.config.work_orders.get(work_order_id)
            if wo is None:
                return self._err("work_order_not_found", f"No work order {work_order_id}.", 404,
                                 {"work_order_id": work_order_id})
            if wo.status in ("closed", "cancelled"):
                return self._err("work_order_closed",
                                 f"Work order {work_order_id} is {wo.status} and immutable.", 409,
                                 {"work_order_id": work_order_id, "status": wo.status})
        hours_override = self._as_float(aircraft_hours)
        cycles_override = self._as_float(aircraft_cycles)
        if aircraft_hours is not None and hours_override is None:
            return self._err("invalid_aircraft_time", "aircraft_hours must be numeric.", 422,
                             {"aircraft_hours": aircraft_hours})
        if aircraft_cycles is not None and cycles_override is None:
            return self._err("invalid_aircraft_time", "aircraft_cycles must be numeric.", 422,
                             {"aircraft_cycles": aircraft_cycles})
        hours = _hr(hours_override) if hours_override is not None else _hr(acft.total_hours)
        cycles = int(cycles_override) if cycles_override is not None else acft.total_cycles
        if hours is None or hours < 0 or cycles < 0:
            return self._err("invalid_aircraft_time",
                             "aircraft_hours and aircraft_cycles must be non-negative.", 422,
                             {"aircraft_hours": aircraft_hours, "aircraft_cycles": aircraft_cycles})

        if status == "not_applicable":
            compliance.status = "not_applicable"
            compliance.applicability = "not_applicable"
            compliance.notes = notes or ""
            compliance.terminating = False
            compliance.next_due_date = None
            compliance.next_due_hours = None
            compliance.next_due_cycles = None
            compliance.approved_by_person_id = approved_by_person_id
            compliance.record_reference = record_reference
            self._refresh_aircraft(acft)
            return {"data": self._compliance_view(compliance, ad, person, acft)}

        compliance.status = "complied"
        compliance.applicability = "applicable"
        compliance.method_of_compliance = method_of_compliance or ""
        compliance.last_complied_date = complied
        compliance.last_complied_hours = hours
        compliance.last_complied_cycles = cycles
        compliance.approved_by_person_id = approved_by_person_id
        compliance.work_order_id = work_order_id
        compliance.record_reference = record_reference
        if notes is not None:
            compliance.notes = notes
        if ad.compliance_type == "one_time":
            compliance.terminating = True
            compliance.next_due_date = None
            compliance.next_due_hours = None
            compliance.next_due_cycles = None
            if not compliance.notes:
                compliance.notes = "One-time AD complied; no further due."
        else:
            compliance.terminating = False
            compliance.next_due_hours = None if ad.interval_hours is None else round(hours + ad.interval_hours, 1)
            compliance.next_due_cycles = None if ad.interval_cycles is None else cycles + ad.interval_cycles
            compliance.next_due_date = (_add_months(complied_day, ad.interval_months).isoformat()
                                        if ad.interval_months else None)
            if not compliance.notes:
                compliance.notes = "Repetitive AD; next due on the earliest applicable basis."
        self._refresh_aircraft(acft)
        return {"data": self._compliance_view(compliance, ad, person, acft)}

    # ------------------------------------------------------------------
    # 9. get_airworthiness_status
    # ------------------------------------------------------------------
    @tool
    def get_airworthiness_status(self, aircraft_id: Optional[str] = None, horizon_days: int = 90) -> dict:
        """Report whether an aircraft is airworthy and enumerate every blocker and due item.

        Args:
            aircraft_id: Aircraft to evaluate.
            horizon_days: Days ahead for the due-items list.

        Returns:
            Dictionary whose data holds the determination, blockers, due items, MELs and life-limited parts.
        """
        acft = self.config.aircraft.get(aircraft_id or "")
        if acft is None:
            return self._err("aircraft_not_found", f"No aircraft with id {aircraft_id}.", 404,
                             {"aircraft_id": aircraft_id})
        today = self._today()
        horizon = horizon_days if isinstance(horizon_days, int) and horizon_days > 0 else 90
        blockers = self._blockers(acft, today)
        deadlines = self._deadline_rows(today, aircraft_id=acft.aircraft_id)
        due_items = [
            row for row in deadlines
            if row["category"] in ("inspection", "airworthiness_directive")
            and (row["status"] in ("overdue", "due")
                 or (row["remaining_days"] is not None and row["remaining_days"] <= horizon))
        ]
        due_items.sort(key=lambda row: (self._STATUS_RANK.get(row["status"], 4), row["deadline_id"]))
        mel_deferrals = []
        for deferral in sorted(self.config.mel_deferrals.values(), key=lambda m: m.deferral_id):
            if deferral.aircraft_id != acft.aircraft_id:
                continue
            status = self._mel_status(deferral, today)
            due = _parse_iso(deferral.due_date)
            mel_deferrals.append({
                "deferral_id": deferral.deferral_id,
                "mel_reference": deferral.mel_reference,
                "mel_item_code": deferral.mel_item_code,
                "mel_category": deferral.mel_category,
                "deferred_date": deferral.deferred_date,
                "due_date": deferral.due_date,
                "days_remaining": (due - today).days if due else None,
                "status": status,
                "operational_restrictions": list(deferral.operational_restrictions),
                "blocking_dispatch": status == "expired",
            })
        components = []
        for component in sorted(self.config.components.values(), key=lambda c: c.component_id):
            if component.aircraft_id != acft.aircraft_id or component.status != "installed":
                continue
            remaining = self._component_remaining(component)
            components.append({
                "component_id": component.component_id,
                "description": component.description,
                "part_number": component.part_number,
                "serial_number": component.serial_number,
                "position": component.position,
                "life_limit_hours": component.life_limit_hours,
                "life_limit_cycles": component.life_limit_cycles,
                "current_hours_since_new": _hr(component.current_hours_since_new),
                "current_cycles_since_new": component.current_cycles_since_new,
                "remaining_hours": remaining["remaining_hours"],
                "remaining_cycles": remaining["remaining_cycles"],
                "percent_life_remaining": remaining["percent_life_remaining"],
                "status": component.status,
            })
        airworthy = not blockers
        return {"data": {
            "aircraft_id": acft.aircraft_id,
            "tail_number": acft.tail_number,
            "as_of": self._today_iso(),
            "aircraft_status": acft.status,
            "current_hours": _hr(acft.total_hours),
            "current_cycles": acft.total_cycles,
            "airworthy": airworthy,
            "determination": "AIRWORTHY" if airworthy else "NOT AIRWORTHY - DO NOT DISPATCH",
            "blockers": blockers,
            "due_items": due_items,
            "mel_deferrals": mel_deferrals,
            "life_limited_components": components,
        }}

    # ------------------------------------------------------------------
    # 10. report_discrepancy
    # ------------------------------------------------------------------
    @tool
    def report_discrepancy(self, aircraft_id: Optional[str] = None, description: Optional[str] = None,
                           ata_chapter: Optional[str] = None, severity: Optional[str] = None,
                           reported_date: Optional[str] = None, reported_by_person_id: Optional[str] = None,
                           reported_by_role: Optional[str] = None) -> dict:
        """Report a squawk against an aircraft.

        Args:
            aircraft_id: Aircraft.
            description: Squawk description.
            ata_chapter: ATA chapter validated against the reference table.
            severity: minor | major | grounding.
            reported_date: Report date (ISO); defaults to desk today.
            reported_by_person_id: Reporting person, or null.
            reported_by_role: flight_crew | mechanic | inspection.

        Returns:
            Dictionary whose data holds the new open discrepancy and the aircraft status.
        """
        acft = self.config.aircraft.get(aircraft_id or "")
        if acft is None:
            return self._err("aircraft_not_found", f"No aircraft with id {aircraft_id}.", 404,
                             {"aircraft_id": aircraft_id})
        known_ata = self._ref_codes("ata_chapters")
        ata = (ata_chapter or "").strip()
        if ata not in known_ata:
            return self._err("invalid_ata_chapter", f"ATA chapter {ata_chapter!r} is not a known chapter.", 422,
                             {"ata_chapter": ata_chapter, "known_chapters": known_ata[:10]})
        if severity not in ("minor", "major", "grounding"):
            return self._err("invalid_severity", f"severity {severity!r} must be minor, major or grounding.", 422,
                             {"severity": severity, "accepted": ["minor", "major", "grounding"]})
        role = reported_by_role or "flight_crew"
        if role not in ("flight_crew", "mechanic", "inspection"):
            return self._err("invalid_reporter_role",
                             f"reported_by_role {role!r} must be flight_crew, mechanic or inspection.", 422,
                             {"reported_by_role": role})
        if not description:
            return self._err("description_required", "A description is required for a discrepancy.", 422,
                             {"aircraft_id": acft.aircraft_id})
        reported = reported_date or self._today_iso()
        if _parse_iso(reported) is None:
            return self._err("invalid_date", f"reported_date {reported!r} is not a valid ISO date.", 422,
                             {"reported_date": reported})
        if reported_by_person_id:
            person = self._person(reported_by_person_id)
            if person is None or person.status != "active":
                return self._err("person_not_found",
                                 f"{reported_by_person_id} is not an active authorized person.", 404,
                                 {"reported_by_person_id": reported_by_person_id,
                                  "accepted": sorted(p for p, v in self.config.personnel.items()
                                                     if v.status == "active")[:4]})
        discrepancy_id = self._alloc("discrepancy_seq", "disc_", 4, self.config.discrepancies)
        record = Discrepancy(
            discrepancy_id=discrepancy_id,
            aircraft_id=acft.aircraft_id,
            reported_date=reported,
            reported_by_person_id=reported_by_person_id,
            reported_by_role=role,
            reported_aircraft_hours=_hr(acft.total_hours),
            reported_aircraft_cycles=acft.total_cycles,
            ata_chapter=ata,
            description=description,
            severity=severity,
            status="open",
        )
        self.config.discrepancies[discrepancy_id] = record
        if severity == "grounding" and acft.status == "in_service":
            acft.status = "aog"
        self._refresh_aircraft(acft)
        return {"data": {
            "discrepancy_id": record.discrepancy_id,
            "aircraft_id": record.aircraft_id,
            "tail_number": acft.tail_number,
            "reported_date": record.reported_date,
            "reported_by_person_id": record.reported_by_person_id,
            "reported_by_role": record.reported_by_role,
            "reported_aircraft_hours": record.reported_aircraft_hours,
            "reported_aircraft_cycles": record.reported_aircraft_cycles,
            "ata_chapter": record.ata_chapter,
            "description": record.description,
            "severity": record.severity,
            "status": record.status,
            "mel_deferral_id": record.mel_deferral_id,
            "aircraft_status": acft.status,
        }}

    # ------------------------------------------------------------------
    # 11. list_discrepancies
    # ------------------------------------------------------------------
    @tool
    def list_discrepancies(self, aircraft_id: Optional[str] = None, status: Optional[str] = None,
                           severity: Optional[str] = None, ata_chapter: Optional[str] = None,
                           reported_from: Optional[str] = None, reported_to: Optional[str] = None,
                           limit: int = 50, offset: int = 0) -> dict:
        """Search squawks so operators can find the discrepancy_id to defer or correct.

        Args:
            aircraft_id: Filter by aircraft.
            status: open | deferred | corrected | closed.
            severity: minor | major | grounding.
            ata_chapter: Filter by ATA chapter.
            reported_from: Earliest report date (inclusive).
            reported_to: Latest report date (inclusive).
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary whose data holds the matching squawks plus pagination.
        """
        today = self._today()
        rows: List[dict] = []
        for disc in sorted(self.config.discrepancies.values(), key=lambda d: d.discrepancy_id):
            if aircraft_id and disc.aircraft_id != aircraft_id:
                continue
            if status and disc.status != status:
                continue
            if severity and disc.severity != severity:
                continue
            if ata_chapter and disc.ata_chapter != ata_chapter:
                continue
            if reported_from and disc.reported_date < reported_from:
                continue
            if reported_to and disc.reported_date > reported_to:
                continue
            deferral = self.config.mel_deferrals.get(disc.mel_deferral_id or "")
            rows.append({
                "discrepancy_id": disc.discrepancy_id,
                "aircraft_id": disc.aircraft_id,
                "reported_date": disc.reported_date,
                "reported_by_person_id": disc.reported_by_person_id,
                "reported_by_role": disc.reported_by_role,
                "ata_chapter": disc.ata_chapter,
                "description": disc.description,
                "severity": disc.severity,
                "status": disc.status,
                "mel_deferral_id": disc.mel_deferral_id,
                "mel_status": self._mel_status(deferral, today) if deferral else None,
                "mel_due_date": deferral.due_date if deferral else None,
                "correction_work_order_id": disc.correction_work_order_id,
                "corrected_date": disc.corrected_date,
            })
        sliced = self._page_slice(rows, limit, offset)
        return {"data": sliced["rows"], "pagination": sliced["pagination"], "desk_today": self._today_iso()}

    # ------------------------------------------------------------------
    # 12. defer_discrepancy
    # ------------------------------------------------------------------
    @tool
    def defer_discrepancy(self, discrepancy_id: Optional[str] = None, mel_item_code: Optional[str] = None,
                          authorized_by_person_id: Optional[str] = None,
                          operational_restrictions: Optional[List[str]] = None,
                          interval_specified_days: Optional[int] = None,
                          deferred_date: Optional[str] = None) -> dict:
        """Defer a non-grounding squawk under the MEL and derive its legal due date.

        Args:
            discrepancy_id: Squawk to defer.
            mel_item_code: MEL item code validated against the mel_items reference table.
            authorized_by_person_id: Authorizing person.
            operational_restrictions: Restrictions that travel with the deferral.
            interval_specified_days: Operator-specified interval; required for Category A.
            deferred_date: Deferral date (ISO); defaults to desk today.

        Returns:
            Dictionary whose data holds the new deferral with its derived due date.
        """
        disc = self.config.discrepancies.get(discrepancy_id or "")
        if disc is None:
            return self._err("discrepancy_not_found", f"No discrepancy {discrepancy_id}.", 404,
                             {"discrepancy_id": discrepancy_id})
        if disc.severity == "grounding":
            return self._err("grounding_discrepancy_cannot_be_deferred",
                             "A grounding discrepancy may not be deferred under the MEL.", 422,
                             {"discrepancy_id": disc.discrepancy_id, "severity": disc.severity})
        if disc.status == "deferred":
            return self._err("discrepancy_already_deferred",
                             f"Discrepancy {disc.discrepancy_id} is already deferred as {disc.mel_deferral_id}.",
                             409, {"discrepancy_id": disc.discrepancy_id,
                                   "mel_deferral_id": disc.mel_deferral_id})
        if disc.status != "open":
            return self._err("invalid_discrepancy_state",
                             f"Discrepancy {disc.discrepancy_id} is {disc.status} and cannot be deferred.", 409,
                             {"discrepancy_id": disc.discrepancy_id, "status": disc.status})
        acft = self.config.aircraft.get(disc.aircraft_id)
        if acft is None:
            return self._err("aircraft_not_found", f"No aircraft {disc.aircraft_id}.", 404,
                             {"aircraft_id": disc.aircraft_id})
        item = self._ref_row("mel_items", mel_item_code or "")
        if item is None:
            return self._err("mel_item_not_authorized_for_model",
                             f"MEL item {mel_item_code!r} is not in the operator MEL.", 422,
                             {"mel_item_code": mel_item_code, "aircraft_id": acft.aircraft_id,
                              "known_items": self._ref_codes("mel_items")[:8]})
        applicable_models = item.attributes.get("applicable_models", "")
        if applicable_models:
            allowed = [m.strip() for m in applicable_models.split(",") if m.strip()]
            if allowed and acft.model not in allowed:
                return self._err("mel_item_not_authorized_for_model",
                                 f"MEL item {mel_item_code} is not authorized for model {acft.model}.", 422,
                                 {"mel_item_code": mel_item_code, "model": acft.model,
                                  "authorized_models": allowed})
        category = item.attributes.get("category", "C")
        specified = self._as_float(interval_specified_days)
        if interval_specified_days is not None and (specified is None or specified < 0):
            return self._err("mel_category_a_requires_interval",
                             "interval_specified_days must be a non-negative number of calendar days.", 422,
                             {"mel_item_code": mel_item_code,
                              "interval_specified_days": interval_specified_days})
        if category == "A" and not interval_specified_days:
            return self._err("mel_category_a_requires_interval",
                             "Category A MEL items require interval_specified_days.", 422,
                             {"mel_item_code": mel_item_code, "mel_category": "A"})
        person = self._person(authorized_by_person_id)
        if person is None or person.status != "active" or not (
                person.inspection_authorization or person.part_145_authorized_rts
                or person.role in ("director_of_maintenance", "chief_inspector", "quality_control")):
            return self._err("authorizer_not_current",
                             f"{authorized_by_person_id} is not currently authorized to defer a MEL item.", 403,
                             {"authorized_by_person_id": authorized_by_person_id,
                              "accepted": sorted(p for p, v in self.config.personnel.items()
                                                 if v.status == "active"
                                                 and (v.inspection_authorization or v.part_145_authorized_rts))})
        deferred = deferred_date or self._today_iso()
        deferred_day = _parse_iso(deferred)
        if deferred_day is None:
            return self._err("invalid_date", f"deferred_date {deferred!r} is not a valid ISO date.", 422,
                             {"deferred_date": deferred})
        if category == "A":
            interval_days = int(specified or 0)
        else:
            interval_days = _MEL_INTERVAL_DAYS.get(category)
        if interval_days is None:
            return self._err("mel_item_not_authorized_for_model",
                             f"MEL item {mel_item_code} has no usable category interval.", 422,
                             {"mel_item_code": mel_item_code, "mel_category": category})
        due_date = (deferred_day + timedelta(days=interval_days)).isoformat()
        restrictions = list(operational_restrictions) if operational_restrictions else [
            r.strip() for r in item.attributes.get("relief_conditions", "").split("|") if r.strip()
        ]
        deferral_id = self._alloc("deferral_seq", "mel_", 4, self.config.mel_deferrals)
        deferral = MelDeferral(
            deferral_id=deferral_id,
            discrepancy_id=disc.discrepancy_id,
            aircraft_id=disc.aircraft_id,
            mel_reference=f"MMEL {mel_item_code} / operator MEL item {mel_item_code}",
            mel_item_code=mel_item_code or "",
            mel_category=category,
            interval_specified_days=int(specified or 0) if category == "A" else None,
            deferred_date=deferred,
            due_date=due_date,
            days_remaining=(_parse_iso(due_date) - self._today()).days,
            operational_restrictions=restrictions,
            placard_required=category in ("A", "B", "C"),
            authorized_by_person_id=authorized_by_person_id,
            status="open",
        )
        self.config.mel_deferrals[deferral_id] = deferral
        disc.status = "deferred"
        disc.mel_deferral_id = deferral_id
        self._refresh_aircraft(acft)
        return {"data": {
            "deferral_id": deferral.deferral_id,
            "discrepancy_id": deferral.discrepancy_id,
            "aircraft_id": deferral.aircraft_id,
            "tail_number": acft.tail_number,
            "mel_reference": deferral.mel_reference,
            "mel_item_code": deferral.mel_item_code,
            "mel_category": deferral.mel_category,
            "mel_category_definition": _MEL_CATEGORY_TEXT.get(category, ""),
            "interval_specified_days": deferral.interval_specified_days,
            "deferred_date": deferral.deferred_date,
            "due_date": deferral.due_date,
            "days_remaining": deferral.days_remaining,
            "operational_restrictions": list(deferral.operational_restrictions),
            "placard_required": deferral.placard_required,
            "authorized_by_person_id": deferral.authorized_by_person_id,
            "status": deferral.status,
            "regulation": "14 CFR 135.179; MMEL Policy Letter 25",
        }}

    # ------------------------------------------------------------------
    # 13. correct_discrepancy
    # ------------------------------------------------------------------
    @tool
    def correct_discrepancy(self, discrepancy_id: Optional[str] = None, work_order_id: Optional[str] = None,
                            correction_description: Optional[str] = None,
                            corrected_date: Optional[str] = None,
                            performed_by_person_id: Optional[str] = None) -> dict:
        """Record the correction of a squawk against an open work order.

        Args:
            discrepancy_id: Squawk being corrected.
            work_order_id: Open work order performing the correction.
            correction_description: What was done.
            corrected_date: Correction date (ISO); defaults to desk today.
            performed_by_person_id: Person who performed the correction.

        Returns:
            Dictionary whose data holds the corrected squawk and any closed MEL deferral.
        """
        disc = self.config.discrepancies.get(discrepancy_id or "")
        if disc is None:
            return self._err("discrepancy_not_found", f"No discrepancy {discrepancy_id}.", 404,
                             {"discrepancy_id": discrepancy_id})
        wo = self.config.work_orders.get(work_order_id or "")
        if wo is None:
            return self._err("work_order_not_found", f"No open work order {work_order_id}.", 404,
                             {"work_order_id": work_order_id,
                              "open_work_orders": sorted(
                                  w.work_order_id for w in self.config.work_orders.values()
                                  if w.status not in ("closed", "cancelled"))[:8]})
        if wo.status in ("closed", "cancelled"):
            return self._err("work_order_not_found",
                             f"Work order {wo.work_order_id} is {wo.status}; corrections need an open work order.",
                             404, {"work_order_id": wo.work_order_id, "status": wo.status})
        if wo.aircraft_id != disc.aircraft_id:
            return self._err("work_order_not_found",
                             f"Work order {wo.work_order_id} is for {wo.aircraft_id}, not {disc.aircraft_id}.",
                             404, {"work_order_id": wo.work_order_id, "aircraft_id": disc.aircraft_id})
        if disc.status not in ("open", "deferred"):
            return self._err("invalid_discrepancy_state",
                             f"Discrepancy {disc.discrepancy_id} is {disc.status} and cannot be corrected.", 409,
                             {"discrepancy_id": disc.discrepancy_id, "status": disc.status})
        deferral = self.config.mel_deferrals.get(disc.mel_deferral_id or "")
        deferral_was_expired = False
        if deferral is not None and deferral.status != "closed":
            due = _parse_iso(deferral.due_date)
            if due is not None and self._today() > due:
                deferral_was_expired = True
        corrected = corrected_date or self._today_iso()
        if _parse_iso(corrected) is None:
            return self._err("invalid_date", f"corrected_date {corrected!r} is not a valid ISO date.", 422,
                             {"corrected_date": corrected})
        if performed_by_person_id:
            person = self._person(performed_by_person_id)
            if person is None or person.status != "active":
                return self._err("person_not_found",
                                 f"{performed_by_person_id} is not an active authorized person.", 404,
                                 {"performed_by_person_id": performed_by_person_id})
        disc.status = "corrected"
        disc.correction_work_order_id = wo.work_order_id
        disc.corrected_date = corrected
        disc.correction_description = correction_description or ""
        if deferral_was_expired and deferral is not None and not disc.correction_description:
            disc.correction_description = (
                f"Corrected after MEL deferral {deferral.deferral_id} expired on {deferral.due_date}; the affected "
                f"system was inspected and returned to a serviceable condition."
            )
        if performed_by_person_id:
            disc.closed_by_person_id = performed_by_person_id
        if disc.discrepancy_id not in wo.discrepancy_ids:
            wo.discrepancy_ids.append(disc.discrepancy_id)
        if deferral is not None and deferral.status != "closed":
            deferral.status = "closed"
            deferral.closed_date = corrected
            deferral.closed_by_person_id = performed_by_person_id
            deferral.work_order_id = wo.work_order_id
        acft = self.config.aircraft.get(disc.aircraft_id)
        if acft is not None:
            self._refresh_aircraft(acft)
        return {"data": {
            "discrepancy_id": disc.discrepancy_id,
            "aircraft_id": disc.aircraft_id,
            "status": disc.status,
            "severity": disc.severity,
            "correction_work_order_id": disc.correction_work_order_id,
            "correction_description": disc.correction_description,
            "corrected_date": disc.corrected_date,
            "mel_deferral_id": disc.mel_deferral_id,
            "mel_status": deferral.status if deferral else None,
            "mel_closed_date": deferral.closed_date if deferral else None,
            "expired_deferral_recovered": deferral_was_expired,
        }}

    # ------------------------------------------------------------------
    # 14. open_work_order
    # ------------------------------------------------------------------
    @tool
    def open_work_order(self, aircraft_id: Optional[str] = None, customer_id: Optional[str] = None,
                        work_order_type: Optional[str] = None, description: Optional[str] = None,
                        promised_date: Optional[str] = None, discrepancy_ids: Optional[List[str]] = None,
                        opened_by_person_id: Optional[str] = None) -> dict:
        """Open a work order for an aircraft and snapshot its utilization.

        Args:
            aircraft_id: Aircraft to work on.
            customer_id: Billed customer.
            work_order_type: scheduled_inspection | unscheduled_repair | aog | ad_compliance | modification | component_change.
            description: Work order description.
            promised_date: Promised completion date, or null.
            discrepancy_ids: Squawks this order addresses.
            opened_by_person_id: Person opening the order.

        Returns:
            Dictionary whose data holds the new work order.
        """
        acft = self.config.aircraft.get(aircraft_id or "")
        if acft is None:
            return self._err("aircraft_not_found", f"No aircraft with id {aircraft_id}.", 404,
                             {"aircraft_id": aircraft_id})
        customer = self.config.customers.get(customer_id or "")
        if customer is None:
            return self._err("customer_not_found", f"No customer {customer_id}.", 404,
                             {"customer_id": customer_id, "known_customers": sorted(self.config.customers)[:6]})
        valid_types = self._ref_codes("work_order_types")
        if work_order_type not in valid_types:
            return self._err("invalid_work_order_type", f"Work order type {work_order_type!r} is not valid.", 422,
                             {"work_order_type": work_order_type, "accepted": valid_types})
        if promised_date and _parse_iso(promised_date) is None:
            return self._err("invalid_date", f"promised_date {promised_date!r} is not a valid ISO date.", 422,
                             {"promised_date": promised_date})
        if opened_by_person_id:
            person = self._person(opened_by_person_id)
            if person is None or person.status != "active":
                return self._err("person_not_found",
                                 f"{opened_by_person_id} is not an active authorized person.", 404,
                                 {"opened_by_person_id": opened_by_person_id})
        discs: List[str] = []
        for did in (discrepancy_ids or []):
            disc = self.config.discrepancies.get(did)
            if disc is None:
                return self._err("discrepancy_not_found", f"No discrepancy {did}.", 404,
                                 {"discrepancy_id": did})
            if disc.aircraft_id != acft.aircraft_id:
                return self._err("discrepancy_not_found",
                                 f"Discrepancy {did} belongs to {disc.aircraft_id}, not {acft.aircraft_id}.", 404,
                                 {"discrepancy_id": did, "aircraft_id": acft.aircraft_id})
            if did not in discs:
                discs.append(did)
        work_order_id = self._alloc_work_order_id()
        record = WorkOrder(
            work_order_id=work_order_id,
            customer_id=customer.customer_id,
            aircraft_id=acft.aircraft_id,
            work_order_type=work_order_type,
            opened_date=self._today_iso(),
            opened_by_person_id=opened_by_person_id,
            promised_date=promised_date,
            status="open",
            description=description or "",
            aircraft_hours_at_open=_hr(acft.total_hours),
            aircraft_cycles_at_open=acft.total_cycles,
            discrepancy_ids=discs,
        )
        self.config.work_orders[work_order_id] = record
        if acft.status == "in_service":
            acft.status = "in_maintenance"
        self._refresh_aircraft(acft)
        return {"data": {
            "work_order_id": record.work_order_id,
            "aircraft_id": record.aircraft_id,
            "customer_id": record.customer_id,
            "work_order_type": record.work_order_type,
            "status": record.status,
            "opened_date": record.opened_date,
            "opened_by_person_id": record.opened_by_person_id,
            "promised_date": record.promised_date,
            "description": record.description,
            "aircraft_hours_at_open": record.aircraft_hours_at_open,
            "aircraft_cycles_at_open": record.aircraft_cycles_at_open,
            "discrepancy_ids": list(record.discrepancy_ids),
            "aircraft_status": acft.status,
        }}

    # ------------------------------------------------------------------
    # 15. get_work_order
    # ------------------------------------------------------------------
    @tool
    def get_work_order(self, work_order_id: Optional[str] = None) -> dict:
        """Read a work order in full with its tasks, parts, findings and records.

        Args:
            work_order_id: Work order to read.

        Returns:
            Dictionary whose data holds the work order and its nested detail.
        """
        wo = self.config.work_orders.get(work_order_id or "")
        if wo is None:
            return self._err("work_order_not_found", f"No work order {work_order_id}.", 404,
                             {"work_order_id": work_order_id})
        acft = self.config.aircraft.get(wo.aircraft_id)
        customer = self.config.customers.get(wo.customer_id)
        tasks = [t for t in sorted(self.config.work_order_tasks.values(), key=lambda x: (x.sequence, x.task_id))
                 if t.work_order_id == wo.work_order_id]
        records = [r for r in sorted(self.config.maintenance_records.values(), key=lambda x: x.record_id)
                   if r.work_order_id == wo.work_order_id]
        parts_used: List[dict] = []
        for task in tasks:
            for entry in task.parts_used:
                parts_used.append({
                    "task_id": task.task_id,
                    "part_id": entry.get("part_id"),
                    "quantity": entry.get("quantity"),
                })
        rts_record = self.config.maintenance_records.get(wo.rts_record_id or "")
        data = wo.model_dump()
        data["tail_number"] = acft.tail_number if acft else ""
        data["customer_name"] = customer.name if customer else ""
        data["tasks"] = [t.model_dump() for t in tasks]
        data["parts_used"] = parts_used
        data["maintenance_records"] = [
            {
                "record_id": r.record_id,
                "record_type": r.record_type,
                "description_of_work": r.description_of_work,
                "completion_date": r.completion_date,
                "name_of_person": r.name_of_person,
                "certificate_number": r.certificate_number,
                "kind_of_certificate": r.kind_of_certificate,
            }
            for r in records
        ]
        data["rts_record"] = rts_record.model_dump() if rts_record else None
        return {"data": data}

    # ------------------------------------------------------------------
    # 16. list_work_orders
    # ------------------------------------------------------------------
    @tool
    def list_work_orders(self, aircraft_id: Optional[str] = None, customer_id: Optional[str] = None,
                         status: Optional[str] = None, work_order_type: Optional[str] = None,
                         opened_from: Optional[str] = None, opened_to: Optional[str] = None,
                         limit: int = 50, offset: int = 0) -> dict:
        """Search work orders by aircraft, customer, status, type and open date.

        Args:
            aircraft_id: Filter by aircraft.
            customer_id: Filter by customer.
            status: Filter by status.
            work_order_type: Filter by type.
            opened_from: Earliest opened date (inclusive).
            opened_to: Latest opened date (inclusive).
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary whose data holds the matching work orders plus pagination.
        """
        rows: List[dict] = []
        for wo in sorted(self.config.work_orders.values(), key=lambda x: x.work_order_id):
            if aircraft_id and wo.aircraft_id != aircraft_id:
                continue
            if customer_id and wo.customer_id != customer_id:
                continue
            if status and wo.status != status:
                continue
            if work_order_type and wo.work_order_type != work_order_type:
                continue
            if opened_from and wo.opened_date < opened_from:
                continue
            if opened_to and wo.opened_date > opened_to:
                continue
            tasks = [t for t in self.config.work_order_tasks.values() if t.work_order_id == wo.work_order_id]
            rows.append({
                "work_order_id": wo.work_order_id,
                "aircraft_id": wo.aircraft_id,
                "customer_id": wo.customer_id,
                "work_order_type": wo.work_order_type,
                "status": wo.status,
                "opened_date": wo.opened_date,
                "promised_date": wo.promised_date,
                "closed_date": wo.closed_date,
                "labor_hours_total": _hr(wo.labor_hours_total),
                "open_task_count": sum(1 for t in tasks if t.status == "open"),
                "rts_record_id": wo.rts_record_id,
            })
        sliced = self._page_slice(rows, limit, offset)
        return {"data": sliced["rows"], "pagination": sliced["pagination"], "desk_today": self._today_iso()}

    # ------------------------------------------------------------------
    # 17. add_work_order_task
    # ------------------------------------------------------------------
    @tool
    def add_work_order_task(self, work_order_id: Optional[str] = None, task_type: Optional[str] = None,
                            description: Optional[str] = None, ata_chapter: Optional[str] = None,
                            source_item_id: Optional[str] = None, source_ad_id: Optional[str] = None,
                            required: bool = True, skill_scope: Optional[str] = None,
                            sequence: Optional[int] = None) -> dict:
        """Add a task to an open work order.

        Args:
            work_order_id: Parent work order.
            task_type: inspection | ad_compliance | repair | replacement | functional_check | service.
            description: Task description.
            ata_chapter: ATA chapter.
            source_item_id: Originating program item, or null.
            source_ad_id: Originating AD, or null.
            required: Whether the task is mandatory.
            skill_scope: airframe | powerplant | avionics | propeller.
            sequence: Explicit sequence; auto-assigned when null.

        Returns:
            Dictionary whose data holds the new task.
        """
        wo = self.config.work_orders.get(work_order_id or "")
        if wo is None:
            return self._err("work_order_not_found", f"No work order {work_order_id}.", 404,
                             {"work_order_id": work_order_id})
        if wo.status in ("closed", "cancelled"):
            return self._err("work_order_closed",
                             f"Work order {wo.work_order_id} is {wo.status} and immutable.", 409,
                             {"work_order_id": wo.work_order_id, "status": wo.status})
        valid_types = self._ref_codes("work_order_task_types")
        if task_type not in valid_types:
            return self._err("invalid_task_type", f"Task type {task_type!r} is not valid.", 422,
                             {"task_type": task_type, "accepted": valid_types})
        scope = skill_scope or "airframe"
        if scope not in self._ref_codes("skill_scopes"):
            return self._err("invalid_skill_scope", f"skill_scope {skill_scope!r} is not valid.", 422,
                             {"skill_scope": skill_scope, "accepted": self._ref_codes("skill_scopes")})
        ata = ata_chapter or "05"
        if ata not in self._ref_codes("ata_chapters"):
            return self._err("invalid_ata_chapter", f"ATA chapter {ata_chapter!r} is not a known chapter.", 422,
                             {"ata_chapter": ata_chapter, "known_chapters": self._ref_codes("ata_chapters")[:10]})
        if not description:
            return self._err("description_required", "A task description is required.", 422,
                             {"work_order_id": wo.work_order_id})
        if source_item_id and source_item_id not in self.config.inspection_program_items:
            return self._err("program_item_not_found", f"No inspection program item {source_item_id}.", 404,
                             {"source_item_id": source_item_id,
                              "accepted": sorted(self.config.inspection_program_items)[:5]})
        if source_ad_id and source_ad_id not in self.config.airworthiness_directives:
            return self._err("ad_not_found", f"No airworthiness directive {source_ad_id}.", 404,
                             {"source_ad_id": source_ad_id,
                              "accepted": sorted(self.config.airworthiness_directives)[:5]})
        existing = [t.sequence for t in self.config.work_order_tasks.values()
                    if t.work_order_id == wo.work_order_id]
        if sequence is None:
            next_sequence = (max(existing) + 1) if existing else 1
        else:
            if not isinstance(sequence, int) or sequence < 0:
                return self._err("invalid_sequence", "sequence must be a non-negative integer.", 422,
                                 {"sequence": sequence})
            next_sequence = sequence
        task_id = self._alloc("task_seq", "task_", 6, self.config.work_order_tasks)
        task = WorkOrderTask(
            task_id=task_id,
            work_order_id=wo.work_order_id,
            sequence=next_sequence,
            task_type=task_type,
            description=description,
            ata_chapter=ata,
            source_item_id=source_item_id,
            source_ad_id=source_ad_id,
            required=bool(required),
            status="open",
            skill_scope=scope,
        )
        self.config.work_order_tasks[task_id] = task
        if wo.status == "open":
            wo.status = "in_progress"
        return {"data": task.model_dump()}

    # ------------------------------------------------------------------
    # 18. record_task_accomplishment
    # ------------------------------------------------------------------
    @tool
    def record_task_accomplishment(self, task_id: Optional[str] = None,
                                   performed_by_person_id: Optional[str] = None,
                                   performed_date: Optional[str] = None, labor_hours: Optional[float] = None,
                                   findings: Optional[str] = None, parts_used: Optional[List[dict]] = None,
                                   certificate_kind: Optional[str] = None,
                                   inspection_scope: Optional[str] = None) -> dict:
        """Sign off a task, consume parts and write the Section 43.9 maintenance record.

        Args:
            task_id: Task being accomplished.
            performed_by_person_id: Signing person.
            performed_date: Date performed (ISO); defaults to desk today.
            labor_hours: Labor hours charged.
            findings: Findings narrative.
            parts_used: Parts consumed as dicts with part_id and quantity.
            certificate_kind: mechanic | repairman | inspection_authorization.
            inspection_scope: Inspection scope for inspection/AD tasks.

        Returns:
            Dictionary whose data holds the signed task and the record it produced.
        """
        task = self.config.work_order_tasks.get(task_id or "")
        if task is None:
            return self._err("task_not_found", f"No work-order task {task_id}.", 404, {"task_id": task_id})
        if task.status != "open":
            return self._err("task_already_accomplished", f"Task {task.task_id} is already {task.status}.", 409,
                             {"task_id": task.task_id, "status": task.status})
        wo = self.config.work_orders.get(task.work_order_id)
        if wo is None:
            return self._err("work_order_not_found", f"No work order {task.work_order_id}.", 404,
                             {"work_order_id": task.work_order_id})
        if wo.status in ("closed", "cancelled"):
            return self._err("work_order_closed",
                             f"Work order {wo.work_order_id} is {wo.status} and immutable.", 409,
                             {"work_order_id": wo.work_order_id, "status": wo.status})
        acft = self.config.aircraft.get(wo.aircraft_id)
        if acft is None:
            return self._err("aircraft_not_found", f"No aircraft {wo.aircraft_id}.", 404,
                             {"aircraft_id": wo.aircraft_id})
        person = self._person(performed_by_person_id)
        if person is None or person.status != "active":
            return self._err("signer_lacks_rating_for_scope",
                             f"{performed_by_person_id} is not an active certificated person for scope "
                             f"{task.skill_scope}.", 403,
                             {"task_id": task.task_id, "performed_by_person_id": performed_by_person_id,
                              "skill_scope": task.skill_scope,
                              "accepted": sorted(p for p, v in self.config.personnel.items() if v.status == "active")[:5]})
        if not self._scope_ok(person, task.skill_scope):
            return self._err("signer_lacks_rating_for_scope",
                             f"{person.person_id} holds {person.ratings or person.rts_scope} which does not cover "
                             f"scope {task.skill_scope}.", 403,
                             {"task_id": task.task_id, "performed_by_person_id": person.person_id,
                              "skill_scope": task.skill_scope, "ratings": person.ratings,
                              "rts_scope": person.rts_scope})
        kind = certificate_kind or person.certificate_type or "mechanic"
        if kind not in ("mechanic", "repairman", "inspection_authorization"):
            return self._err("invalid_certificate_kind",
                             f"certificate_kind {certificate_kind!r} must be mechanic, repairman or "
                             f"inspection_authorization.", 422, {"certificate_kind": certificate_kind})
        needs_ia = kind == "inspection_authorization" or (
            task.task_type in ("inspection", "ad_compliance")
            and any(word in (task.description or "").lower() for word in ("annual", "progressive"))
        )
        if needs_ia and not self._ia_current(person):
            return self._err("inspection_authorization_expired",
                             f"{person.person_id} inspection authorization expired "
                             f"{person.ia_expiration_date} cannot approve this inspection.", 403,
                             {"task_id": task.task_id, "performed_by_person_id": person.person_id,
                              "ia_expiration_date": person.ia_expiration_date, "desk_today": self._today_iso()})
        performed = performed_date or self._today_iso()
        if _parse_iso(performed) is None:
            return self._err("invalid_date", f"performed_date {performed!r} is not a valid ISO date.", 422,
                             {"performed_date": performed})
        labor_value = self._as_float(labor_hours)
        labor = 0.0 if labor_value is None else labor_value
        if labor < 0:
            return self._err("invalid_labor_hours", "labor_hours must be non-negative.", 422,
                             {"labor_hours": labor_hours})

        consumed: List[Dict[str, str]] = []
        for entry in (parts_used or []):
            if not isinstance(entry, dict):
                return self._err("invalid_parts_used",
                                 "Each parts_used entry must be a dict with part_id and quantity.", 422,
                                 {"entry": str(entry)})
            part_id = entry.get("part_id")
            quantity = entry.get("quantity", 1)
            try:
                quantity_int = int(quantity)
            except (TypeError, ValueError):
                return self._err("invalid_parts_used",
                                 f"parts_used quantity {quantity!r} is not an integer.", 422,
                                 {"part_id": part_id, "quantity": quantity})
            part = self.config.parts.get(part_id or "")
            if part is None:
                return self._err("part_not_found", f"No stock article {part_id}.", 404,
                                 {"part_id": part_id, "accepted": sorted(self.config.parts)[:5]})
            if quantity_int < 1:
                return self._err("invalid_parts_used", "parts_used quantity must be at least 1.", 422,
                                 {"part_id": part_id, "quantity": quantity})
            if quantity_int > part.quantity:
                return self._err("insufficient_part_quantity",
                                 f"Part {part.part_id} has {part.quantity} on hand, {quantity_int} requested.", 422,
                                 {"part_id": part.part_id, "on_hand": part.quantity, "requested": quantity_int})
            consumed.append({"part_id": part.part_id, "quantity": str(quantity_int)})

        record_id = self._alloc_record_id()
        record_type: RecordType = "inspection" if task.task_type == "inspection" else "maintenance"
        statement = ""
        if record_type == "inspection":
            statement = ("I certify that this aircraft has been inspected in accordance with the approved inspection "
                         "program and was determined to be in airworthy condition.")
        record = MaintenanceRecord(
            record_id=record_id,
            aircraft_id=acft.aircraft_id,
            work_order_id=wo.work_order_id,
            task_id=task.task_id,
            record_type=record_type,
            description_of_work=task.description,
            completion_date=performed,
            aircraft_total_hours=_hr(acft.total_hours),
            aircraft_total_cycles=acft.total_cycles,
            performed_by_person_id=person.person_id,
            approved_by_person_id=person.person_id,
            name_of_person=person.full_name,
            certificate_number=person.certificate_number or "",
            kind_of_certificate=kind,
            inspection_scope=inspection_scope if record_type == "inspection" else None,
            inspection_items_checked=[],
            rts_statement=statement,
            logbook="airframe",
            regulatory_citations=["14 CFR 43.9(a)(1)-(4)"] + (["14 CFR 43.11"] if record_type == "inspection" else []),
            created_at=self._now(),
        )
        self.config.maintenance_records[record_id] = record

        task.status = "accomplished"
        task.performed_by_person_id = person.person_id
        task.performed_date = performed
        task.aircraft_hours_at_accomplishment = _hr(acft.total_hours)
        task.aircraft_cycles_at_accomplishment = acft.total_cycles
        task.labor_hours = round(labor, 1)
        task.certificate_number = person.certificate_number
        task.certificate_kind = kind
        task.parts_used = consumed
        task.findings = findings or ""
        wo.labor_hours_total = round(wo.labor_hours_total + labor, 1)
        if wo.status == "open":
            wo.status = "in_progress"
        self._credit_source_item(task, wo, acft, performed)
        for entry in consumed:
            part = self.config.parts.get(entry["part_id"])
            if part is not None:
                part.quantity = max(0, part.quantity - int(entry["quantity"]))

        return {"data": {
            "task_id": task.task_id,
            "work_order_id": task.work_order_id,
            "status": task.status,
            "performed_by_person_id": task.performed_by_person_id,
            "performed_date": task.performed_date,
            "aircraft_hours_at_accomplishment": task.aircraft_hours_at_accomplishment,
            "aircraft_cycles_at_accomplishment": task.aircraft_cycles_at_accomplishment,
            "labor_hours": task.labor_hours,
            "certificate_number": task.certificate_number,
            "certificate_kind": task.certificate_kind,
            "skill_scope": task.skill_scope,
            "findings": task.findings,
            "parts_used": consumed,
            "maintenance_record_id": record.record_id,
            "record_type": record.record_type,
        }}

    # ------------------------------------------------------------------
    # 19. close_work_order
    # ------------------------------------------------------------------
    @tool
    def close_work_order(self, work_order_id: Optional[str] = None, closed_date: Optional[str] = None) -> dict:
        """Close a work order once all work, parts and signatures are complete.

        Args:
            work_order_id: Work order to close.
            closed_date: Close date (ISO); defaults to desk today.

        Returns:
            Dictionary whose data holds the closed work order summary and its retention date.
        """
        wo = self.config.work_orders.get(work_order_id or "")
        if wo is None:
            return self._err("work_order_not_found", f"No work order {work_order_id}.", 404,
                             {"work_order_id": work_order_id})
        if wo.status == "closed":
            return self._err("work_order_already_closed",
                             f"Work order {wo.work_order_id} is already closed.", 409,
                             {"work_order_id": wo.work_order_id, "status": wo.status})
        if wo.status == "cancelled":
            return self._err("work_order_closed", f"Work order {wo.work_order_id} is cancelled.", 409,
                             {"work_order_id": wo.work_order_id, "status": wo.status})
        tasks = [t for t in self.config.work_order_tasks.values() if t.work_order_id == wo.work_order_id]
        open_tasks = sorted(t.task_id for t in tasks if t.status == "open")
        if open_tasks:
            return self._err("open_tasks_remain",
                             f"{len(open_tasks)} task(s) are still open and unsigned.", 409,
                             {"work_order_id": wo.work_order_id, "open_task_ids": open_tasks})
        missing_signature = sorted(t.task_id for t in tasks
                                   if t.status == "accomplished" and not t.performed_by_person_id)
        if missing_signature:
            return self._err("open_tasks_remain",
                             f"{len(missing_signature)} accomplished task(s) are missing a required signature.", 409,
                             {"work_order_id": wo.work_order_id, "unsigned_task_ids": missing_signature})
        deferrals_needing_wo = sorted(
            t.task_id for t in tasks
            if t.status == "deferred" and not t.source_item_id
        )
        if deferrals_needing_wo:
            return self._err("open_tasks_remain",
                             f"{len(deferrals_needing_wo)} deferred task(s) are not linked to a squawk.", 409,
                             {"work_order_id": wo.work_order_id, "unlinked_deferred_task_ids": deferrals_needing_wo})
        unresolved: List[str] = []
        for component in sorted(self.config.components.values(), key=lambda c: c.component_id):
            if component.installed_by_work_order_id != wo.work_order_id:
                continue
            if component.status != "installed":
                continue
            clashes = [
                other.component_id for other in self.config.components.values()
                if other.status == "installed" and other.component_id != component.component_id
                and other.aircraft_id == component.aircraft_id and other.position == component.position
                and other.serial_number and other.installed_by_work_order_id != wo.work_order_id
            ]
            if clashes:
                unresolved.append(component.component_id)
        if unresolved:
            return self._err("unresolved_component_activity",
                             f"{len(unresolved)} component installation(s) supersede an article that was never "
                             f"removed.", 409,
                             {"work_order_id": wo.work_order_id, "unresolved_component_ids": sorted(unresolved)})
        open_removals = sorted(
            r.record_id for r in self.config.maintenance_records.values()
            if r.work_order_id == wo.work_order_id and r.record_type == "component_removal"
            and r.component_id and (r.component_id in self.config.components)
            and self.config.components[r.component_id].installed_by_work_order_id == wo.work_order_id
            and self.config.components[r.component_id].status == "installed"
        )
        if open_removals:
            return self._err("unresolved_component_activity",
                             f"{len(open_removals)} component removal record(s) leave the article installed.", 409,
                             {"work_order_id": wo.work_order_id, "unresolved_record_ids": open_removals})

        closed = closed_date or self._today_iso()
        closed_day = _parse_iso(closed)
        if closed_day is None:
            return self._err("invalid_date", f"closed_date {closed!r} is not a valid ISO date.", 422,
                             {"closed_date": closed})
        closers = sorted(p.person_id for p in self.config.personnel.values()
                         if p.role == "chief_inspector" and p.status == "active")
        closer = closers[0] if closers else None
        retention_years = self.config.desk_profile.record_retention_years
        acft = self.config.aircraft.get(wo.aircraft_id)
        record_id = self._alloc_record_id()
        record = MaintenanceRecord(
            record_id=record_id,
            aircraft_id=wo.aircraft_id,
            work_order_id=wo.work_order_id,
            record_type="maintenance",
            description_of_work=f"Work order {wo.work_order_id} summary: {wo.description}",
            completion_date=closed,
            aircraft_total_hours=_hr(acft.total_hours) if acft else 0.0,
            aircraft_total_cycles=acft.total_cycles if acft else 0,
            performed_by_person_id=wo.opened_by_person_id,
            approved_by_person_id=closer,
            name_of_person=(self.config.personnel[closer].full_name if closer else ""),
            certificate_number=(self.config.personnel[closer].certificate_number or "" if closer else ""),
            kind_of_certificate=(self.config.personnel[closer].certificate_type if closer else ""),
            rts_statement="Work order work summary retained per 14 CFR 145.219.",
            logbook="airframe",
            regulatory_citations=["14 CFR 43.9(a)(1)-(4)", "14 CFR 145.219"],
            created_at=self._now(),
        )
        self.config.maintenance_records[record_id] = record
        wo.status = "closed"
        wo.closed_date = closed
        wo.closed_by_person_id = closer
        retained_until = _add_months(closed_day, retention_years * 12).isoformat()
        return {"data": {
            "work_order_id": wo.work_order_id,
            "status": wo.status,
            "closed_date": wo.closed_date,
            "closed_by_person_id": wo.closed_by_person_id,
            "labor_hours_total": _hr(wo.labor_hours_total),
            "parts_cost_usd": wo.parts_cost_usd,
            "summary_record_id": record.record_id,
            "retained_until": retained_until,
        }}

    # ------------------------------------------------------------------
    # 20. list_parts
    # ------------------------------------------------------------------
    @tool
    def list_parts(self, part_number: Optional[str] = None, description: Optional[str] = None,
                   condition: Optional[str] = None, ata_chapter: Optional[str] = None,
                   part_category: Optional[str] = None, serial_number: Optional[str] = None,
                   bin_location: Optional[str] = None, serviceable_only: bool = False,
                   limit: int = 50, offset: int = 0) -> dict:
        """List stock availability including shelf-life expiry and remaining life.

        Args:
            part_number: Filter by part number.
            description: Substring filter on description.
            condition: Filter by condition.
            ata_chapter: Filter by ATA chapter.
            part_category: life_limited | shelf_life_limited | standard | expendable.
            serial_number: Filter by serial number.
            bin_location: Filter by bin.
            serviceable_only: Restrict to conditions that may be installed.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary whose data holds the matching stock rows plus pagination.
        """
        today = self._today()
        rows: List[dict] = []
        for part in sorted(self.config.parts.values(), key=lambda p: p.part_id):
            if part_number and part.part_number != part_number:
                continue
            if description and description.lower() not in part.description.lower():
                continue
            if condition and part.condition != condition:
                continue
            if ata_chapter and part.ata_chapter != ata_chapter:
                continue
            if part_category and part.part_category != part_category:
                continue
            if serial_number and part.serial_number != serial_number:
                continue
            if bin_location and part.bin_location != bin_location:
                continue
            if serviceable_only and (part.condition not in _SERVICEABLE_CONDITIONS or part.quarantined):
                continue
            remaining_hours = None
            remaining_cycles = None
            if part.life_limit_hours is not None:
                remaining_hours = round(part.life_limit_hours - part.hours_since_new, 1)
            if part.life_limit_cycles is not None:
                remaining_cycles = part.life_limit_cycles - part.cycles_since_new
            expiry = _parse_iso(part.expiration_date) if part.expiration_date else None
            rows.append({
                "part_id": part.part_id,
                "part_number": part.part_number,
                "serial_number": part.serial_number,
                "description": part.description,
                "manufacturer": part.manufacturer,
                "ata_chapter": part.ata_chapter,
                "part_category": part.part_category,
                "condition": part.condition,
                "quantity": part.quantity,
                "unit_of_measure": part.unit_of_measure,
                "bin_location": part.bin_location,
                "certification_type": part.certification_type,
                "release_document_number": part.release_document_number,
                "approving_repair_station": part.approving_repair_station,
                "status_work": part.status_work,
                "life_limit_hours": part.life_limit_hours,
                "life_limit_cycles": part.life_limit_cycles,
                "hours_since_new": _hr(part.hours_since_new),
                "cycles_since_new": part.cycles_since_new,
                "hours_since_overhaul": _hr(part.hours_since_overhaul),
                "cycles_since_overhaul": part.cycles_since_overhaul,
                "remaining_hours": remaining_hours,
                "remaining_cycles": remaining_cycles,
                "cure_date": part.cure_date,
                "shelf_life_months": part.shelf_life_months,
                "expiration_date": part.expiration_date,
                "shelf_life_expired": bool(expiry is not None and expiry < today),
                "airworthiness_tag_verified": part.airworthiness_tag_verified,
                "quarantined": part.quarantined,
                "received_date": part.received_date,
            })
        sliced = self._page_slice(rows, limit, offset)
        return {"data": sliced["rows"], "pagination": sliced["pagination"], "desk_today": self._today_iso()}

    # ------------------------------------------------------------------
    # 21. receive_part
    # ------------------------------------------------------------------
    @tool
    def receive_part(self, part_number: Optional[str] = None, description: Optional[str] = None,
                     serial_number: Optional[str] = None, manufacturer: Optional[str] = None,
                     ata_chapter: Optional[str] = None, part_category: Optional[str] = None,
                     condition: Optional[str] = None, quantity: int = 1,
                     certification_type: Optional[str] = None, release_document_number: Optional[str] = None,
                     approving_repair_station: Optional[str] = None, status_work: Optional[str] = None,
                     manufacture_date: Optional[str] = None, cure_date: Optional[str] = None,
                     shelf_life_months: Optional[int] = None, life_limit_hours: Optional[int] = None,
                     life_limit_cycles: Optional[int] = None, hours_since_new: float = 0.0,
                     hours_since_overhaul: float = 0.0, bin_location: Optional[str] = None,
                     airworthiness_tag_verified: bool = False,
                     received_by_person_id: Optional[str] = None) -> dict:
        """Receive a stock article, capturing certification, condition and life/shelf data.

        Args:
            part_number: Manufacturer part number.
            description: Description.
            serial_number: Serial number, or null for bulk.
            manufacturer: Manufacturer.
            ata_chapter: ATA chapter.
            part_category: life_limited | shelf_life_limited | standard | expendable.
            condition: new | serviceable | overhauled | repaired | as_removed | unserviceable.
            quantity: Quantity received.
            certification_type: Certification document type.
            release_document_number: Release document tracking number.
            approving_repair_station: Releasing station.
            status_work: NEW | OVERHAULED | REPAIRED | MODIFIED | INSPECTED.
            manufacture_date: Manufacture date.
            cure_date: Cure/manufacture baseline for shelf life.
            shelf_life_months: Shelf life in months.
            life_limit_hours: Hours life limit.
            life_limit_cycles: Cycles life limit.
            hours_since_new: Hours since new.
            hours_since_overhaul: Hours since overhaul.
            bin_location: Storage bin.
            airworthiness_tag_verified: Whether the airworthiness tag has been verified.
            received_by_person_id: Receiver.

        Returns:
            Dictionary whose data holds the new stock record.
        """
        if not part_number or not description:
            return self._err("invalid_request", "part_number and description are required.", 422,
                             {"part_number": part_number, "description": description})
        if not ata_chapter or ata_chapter not in self._ref_codes("ata_chapters"):
            return self._err("invalid_ata_chapter", f"ATA chapter {ata_chapter!r} is not a known chapter.", 422,
                             {"ata_chapter": ata_chapter, "known_chapters": self._ref_codes("ata_chapters")[:10]})
        if part_category not in self._ref_codes("part_categories"):
            return self._err("invalid_part_category", f"part_category {part_category!r} is not valid.", 422,
                             {"part_category": part_category, "accepted": self._ref_codes("part_categories")})
        if condition not in ("new", "serviceable", "overhauled", "repaired", "as_removed", "unserviceable", "scrap"):
            return self._err("invalid_condition", f"condition {condition!r} is not valid.", 422,
                             {"condition": condition,
                              "accepted": ["new", "serviceable", "overhauled", "repaired", "as_removed",
                                           "unserviceable", "scrap"]})
        if certification_type not in self._ref_codes("certification_types") or not release_document_number:
            return self._err("certification_document_required",
                             "A certification document is required to receive this part.", 422,
                             {"part_number": part_number, "certification_type": certification_type,
                              "release_document_number": release_document_number,
                              "accepted": self._ref_codes("certification_types")})
        work = status_work or "NEW"
        if work not in self._ref_codes("status_work_codes"):
            return self._err("invalid_status_work", f"status_work {status_work!r} is not valid.", 422,
                             {"status_work": status_work, "accepted": self._ref_codes("status_work_codes")})
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            return self._err("invalid_quantity", "quantity must be a positive integer.", 422,
                             {"quantity": quantity})
        for label, value in (("manufacture_date", manufacture_date), ("cure_date", cure_date)):
            if value and _parse_iso(value) is None:
                return self._err("invalid_date", f"{label} {value!r} is not a valid ISO date.", 422,
                                 {label: value})
        if shelf_life_months is not None and (not isinstance(shelf_life_months, int) or shelf_life_months < 0):
            return self._err("invalid_shelf_life", "shelf_life_months must be a non-negative integer.", 422,
                             {"shelf_life_months": shelf_life_months})
        limit_hours = self._as_float(life_limit_hours)
        limit_cycles = self._as_float(life_limit_cycles)
        if life_limit_hours is not None and (limit_hours is None or limit_hours < 0):
            return self._err("invalid_life_limit", "life_limit_hours must be a non-negative number.", 422,
                             {"life_limit_hours": life_limit_hours})
        if life_limit_cycles is not None and (limit_cycles is None or limit_cycles < 0):
            return self._err("invalid_life_limit", "life_limit_cycles must be a non-negative number.", 422,
                             {"life_limit_cycles": life_limit_cycles})
        hours_new_value = self._as_float(hours_since_new)
        if hours_new_value is None or hours_new_value < 0:
            return self._err("invalid_hours_since_new",
                             "hours_since_new must be a number greater than or equal to 0.", 422,
                             {"hours_since_new": hours_since_new,
                              "accepted": "a non-negative number of hours"})
        hours_overhaul_value = self._as_float(hours_since_overhaul)
        if hours_overhaul_value is None or hours_overhaul_value < 0:
            return self._err("invalid_hours_since_overhaul",
                             "hours_since_overhaul must be a number greater than or equal to 0.", 422,
                             {"hours_since_overhaul": hours_since_overhaul,
                              "accepted": "a non-negative number of hours"})
        if serial_number:
            duplicates = [p.part_id for p in self.config.parts.values()
                          if p.serial_number == serial_number and p.condition != "scrap"]
            if duplicates:
                return self._err("duplicate_serial_in_stock",
                                 f"Serial {serial_number} is already represented in stock by {duplicates[0]}.", 422,
                                 {"serial_number": serial_number, "existing_part_ids": duplicates})
        if received_by_person_id:
            person = self._person(received_by_person_id)
            if person is None or person.status != "active":
                return self._err("person_not_found",
                                 f"{received_by_person_id} is not an active authorized person.", 404,
                                 {"received_by_person_id": received_by_person_id})
        expiration = None
        cure_day = _parse_iso(cure_date)
        if cure_day is not None and shelf_life_months:
            expiration = _add_months(cure_day, shelf_life_months).isoformat()
        part = Part(
            part_id="",
            part_number=part_number,
            serial_number=serial_number,
            description=description,
            manufacturer=manufacturer or "",
            ata_chapter=ata_chapter,
            part_category=part_category,
            condition=condition,
            quantity=quantity,
            bin_location=bin_location or "",
            certification_type=certification_type,
            release_document_number=release_document_number,
            approving_repair_station=approving_repair_station or "",
            status_work=work,
            manufacture_date=manufacture_date,
            cure_date=cure_date,
            shelf_life_months=shelf_life_months,
            expiration_date=expiration,
            life_limit_hours=None if limit_hours is None else int(limit_hours),
            life_limit_cycles=None if limit_cycles is None else int(limit_cycles),
            hours_since_new=round(hours_new_value, 1),
            hours_since_overhaul=round(hours_overhaul_value, 1),
            received_date=self._today_iso(),
            received_by_person_id=received_by_person_id,
            airworthiness_tag_verified=bool(airworthiness_tag_verified),
            quarantined=not bool(airworthiness_tag_verified),
            quarantine_reason=None if airworthiness_tag_verified else "Awaiting airworthiness tag verification",
        )
        part_id = self._alloc("part_seq", "part_", 6, self.config.parts)
        part.part_id = part_id
        self.config.parts[part_id] = part
        return {"data": {
            "part_id": part.part_id,
            "part_number": part.part_number,
            "serial_number": part.serial_number,
            "description": part.description,
            "part_category": part.part_category,
            "condition": part.condition,
            "quantity": part.quantity,
            "certification_type": part.certification_type,
            "release_document_number": part.release_document_number,
            "status_work": part.status_work,
            "expiration_date": part.expiration_date,
            "airworthiness_tag_verified": part.airworthiness_tag_verified,
            "quarantined": part.quarantined,
            "quarantine_reason": part.quarantine_reason,
            "received_date": part.received_date,
        }}

    # ------------------------------------------------------------------
    # 22. install_part
    # ------------------------------------------------------------------
    @tool
    def install_part(self, part_id: Optional[str] = None, aircraft_id: Optional[str] = None,
                     position: Optional[str] = None, work_order_id: Optional[str] = None,
                     installed_by_person_id: Optional[str] = None, installation_date: Optional[str] = None,
                     hours_since_new_at_install: Optional[float] = None,
                     hours_since_overhaul_at_install: Optional[float] = None) -> dict:
        """Install a serviceable stock article onto an aircraft.

        Args:
            part_id: Stock article to install.
            aircraft_id: Receiving aircraft.
            position: Installation position.
            work_order_id: Open work order authorizing the installation.
            installed_by_person_id: Installer.
            installation_date: Installation date (ISO); defaults to desk today.
            hours_since_new_at_install: TSN at install; defaults to the part's recorded value.
            hours_since_overhaul_at_install: TSO at install; defaults to the part's recorded value.

        Returns:
            Dictionary whose data holds the new component and the installation record.
        """
        part = self.config.parts.get(part_id or "")
        if part is None:
            return self._err("part_not_found", f"No stock article {part_id}.", 404, {"part_id": part_id})
        acft = self.config.aircraft.get(aircraft_id or "")
        if acft is None:
            return self._err("aircraft_not_found", f"No aircraft with id {aircraft_id}.", 404,
                             {"aircraft_id": aircraft_id})
        wo = self.config.work_orders.get(work_order_id or "")
        if wo is None:
            return self._err("work_order_not_found", f"No work order {work_order_id}.", 404,
                             {"work_order_id": work_order_id})
        if wo.status in ("closed", "cancelled"):
            return self._err("work_order_closed", f"Work order {wo.work_order_id} is {wo.status}.", 409,
                             {"work_order_id": wo.work_order_id, "status": wo.status})
        if wo.aircraft_id != acft.aircraft_id:
            return self._err("work_order_not_found",
                             f"Work order {wo.work_order_id} is for {wo.aircraft_id}, not {acft.aircraft_id}.", 404,
                             {"work_order_id": wo.work_order_id, "aircraft_id": acft.aircraft_id})
        if part.quantity < 1:
            return self._err("part_not_serviceable",
                             f"Part {part.part_id} is out of stock (quantity 0).", 422,
                             {"part_id": part.part_id, "quantity": part.quantity})
        if part.condition not in _SERVICEABLE_CONDITIONS:
            return self._err("part_not_serviceable",
                             f"Part {part.part_id} condition {part.condition} may not be installed.", 422,
                             {"part_id": part.part_id, "condition": part.condition,
                              "accepted": sorted(_SERVICEABLE_CONDITIONS)})
        if part.quarantined or not part.airworthiness_tag_verified:
            reason = part.quarantine_reason or ("airworthiness tag not verified"
                                                if not part.airworthiness_tag_verified else "quarantined")
            return self._err("part_quarantined", f"Part {part.part_id} is not releasable to service: {reason}.", 422,
                             {"part_id": part.part_id, "quarantined": part.quarantined,
                              "airworthiness_tag_verified": part.airworthiness_tag_verified})
        if part.expiration_date:
            expiry = _parse_iso(part.expiration_date)
            if expiry is not None and expiry < self._today():
                return self._err("shelf_life_expired",
                                 f"Part {part.part_id} shelf life expired {part.expiration_date}.", 422,
                                 {"part_id": part.part_id, "expiration_date": part.expiration_date,
                                  "desk_today": self._today_iso()})
        tsn_override = self._as_float(hours_since_new_at_install)
        tso_override = self._as_float(hours_since_overhaul_at_install)
        if hours_since_new_at_install is not None and tsn_override is None:
            return self._err("invalid_life_values", "hours_since_new_at_install must be numeric.", 422,
                             {"hours_since_new_at_install": hours_since_new_at_install})
        if hours_since_overhaul_at_install is not None and tso_override is None:
            return self._err("invalid_life_values", "hours_since_overhaul_at_install must be numeric.", 422,
                             {"hours_since_overhaul_at_install": hours_since_overhaul_at_install})
        tsn = round(tsn_override, 1) if tsn_override is not None else round(part.hours_since_new, 1)
        tso = round(tso_override, 1) if tso_override is not None else round(part.hours_since_overhaul, 1)
        if tsn < 0 or tso < 0:
            return self._err("invalid_life_values", "hours since new/overhaul must be non-negative.", 422,
                             {"hours_since_new_at_install": tsn, "hours_since_overhaul_at_install": tso})
        if part.life_limit_hours is not None and tsn >= part.life_limit_hours:
            return self._err("life_limit_reached",
                             f"Part {part.part_id} has {tsn} hours since new against a "
                             f"{part.life_limit_hours}-hour limit.", 422,
                             {"part_id": part.part_id, "hours_since_new": tsn,
                              "life_limit_hours": part.life_limit_hours})
        if part.life_limit_cycles is not None and part.cycles_since_new >= part.life_limit_cycles:
            return self._err("life_limit_reached",
                             f"Part {part.part_id} has {part.cycles_since_new} cycles since new against a "
                             f"{part.life_limit_cycles}-cycle limit.", 422,
                             {"part_id": part.part_id, "cycles_since_new": part.cycles_since_new,
                              "life_limit_cycles": part.life_limit_cycles})
        if part.serial_number:
            clashes = [c.component_id for c in self.config.components.values()
                       if c.status == "installed" and c.serial_number == part.serial_number]
            if clashes:
                return self._err("serial_already_installed",
                                 f"Serial {part.serial_number} is already installed as {clashes[0]}.", 422,
                                 {"part_id": part.part_id, "serial_number": part.serial_number,
                                  "installed_component_ids": clashes})
        already = [c.component_id for c in self.config.components.values()
                   if c.status == "installed" and c.part_id == part.part_id]
        if already:
            return self._err("duplicate_installation",
                             f"Part {part.part_id} is already installed as {already[0]}.", 422,
                             {"part_id": part.part_id, "installed_component_ids": already})
        installed = installation_date or self._today_iso()
        if _parse_iso(installed) is None:
            return self._err("invalid_date", f"installation_date {installed!r} is not a valid ISO date.", 422,
                             {"installation_date": installed})
        if installed_by_person_id:
            person = self._person(installed_by_person_id)
            if person is None or person.status != "active":
                return self._err("person_not_found",
                                 f"{installed_by_person_id} is not an active authorized person.", 404,
                                 {"installed_by_person_id": installed_by_person_id})

        component_id = self._alloc("component_seq", "comp_", 5, self.config.components)
        record_id = self._alloc_record_id()
        installer = self.config.personnel.get(installed_by_person_id or "")
        record = MaintenanceRecord(
            record_id=record_id,
            aircraft_id=acft.aircraft_id,
            component_id=component_id,
            work_order_id=wo.work_order_id,
            record_type="component_installation",
            description_of_work=(f"Installed {part.description} p/n {part.part_number} s/n {part.serial_number} "
                                 f"at position {position or 'unspecified'}."),
            completion_date=installed,
            aircraft_total_hours=_hr(acft.total_hours),
            aircraft_total_cycles=acft.total_cycles,
            performed_by_person_id=installed_by_person_id,
            approved_by_person_id=installed_by_person_id,
            name_of_person=installer.full_name if installer else "",
            certificate_number=(installer.certificate_number or "") if installer else "",
            kind_of_certificate=installer.certificate_type if installer else "",
            rts_statement="Component installed and recorded per 14 CFR 43.9.",
            logbook="component",
            regulatory_citations=["14 CFR 43.9(a)(1)-(4)", "AC 20-62E"],
            created_at=self._now(),
        )
        self.config.maintenance_records[record_id] = record
        component = Component(
            component_id=component_id,
            aircraft_id=acft.aircraft_id,
            part_id=part.part_id,
            part_number=part.part_number,
            serial_number=part.serial_number,
            description=part.description,
            ata_chapter=part.ata_chapter,
            position=position or "unspecified",
            installation_date=installed,
            installation_aircraft_hours=_hr(acft.total_hours),
            installation_aircraft_cycles=acft.total_cycles,
            installed_by_work_order_id=wo.work_order_id,
            installed_by_person_id=installed_by_person_id,
            current_hours_since_new=tsn,
            current_cycles_since_new=part.cycles_since_new,
            current_hours_since_overhaul=tso,
            current_cycles_since_overhaul=part.cycles_since_overhaul,
            life_limit_hours=part.life_limit_hours,
            life_limit_cycles=part.life_limit_cycles,
            status="installed",
            maintenance_record_id=record_id,
        )
        remaining = self._component_remaining(component)
        component.remaining_hours = remaining["remaining_hours"]
        component.remaining_cycles = remaining["remaining_cycles"]
        component.percent_life_remaining = remaining["percent_life_remaining"]
        self.config.components[component_id] = component
        part.quantity = max(0, part.quantity - 1)
        self._refresh_aircraft(acft)
        return {"data": {
            "component_id": component.component_id,
            "aircraft_id": component.aircraft_id,
            "part_id": component.part_id,
            "part_number": component.part_number,
            "serial_number": component.serial_number,
            "description": component.description,
            "position": component.position,
            "installation_date": component.installation_date,
            "installation_aircraft_hours": component.installation_aircraft_hours,
            "installation_aircraft_cycles": component.installation_aircraft_cycles,
            "installed_by_work_order_id": component.installed_by_work_order_id,
            "current_hours_since_new": _hr(component.current_hours_since_new),
            "current_cycles_since_new": component.current_cycles_since_new,
            "life_limit_hours": component.life_limit_hours,
            "life_limit_cycles": component.life_limit_cycles,
            "remaining_hours": component.remaining_hours,
            "remaining_cycles": component.remaining_cycles,
            "percent_life_remaining": component.percent_life_remaining,
            "status": component.status,
            "part_quantity_remaining": part.quantity,
            "maintenance_record_id": component.maintenance_record_id,
        }}

    # ------------------------------------------------------------------
    # 23. remove_part
    # ------------------------------------------------------------------
    @tool
    def remove_part(self, component_id: Optional[str] = None, work_order_id: Optional[str] = None,
                    removal_reason: Optional[str] = None, removal_date: Optional[str] = None,
                    condition_after_removal: Optional[str] = None,
                    release_document_number: Optional[str] = None,
                    performed_by_person_id: Optional[str] = None) -> dict:
        """Remove an installed component, accrue its life and return the article to stock or scrap.

        Args:
            component_id: Installed component to remove.
            work_order_id: Open work order authorizing the removal.
            removal_reason: Reason for removal.
            removal_date: Removal date (ISO); defaults to desk today.
            condition_after_removal: Resulting condition; forced to scrap at or over life limit.
            release_document_number: Release document; required when returning serviceable/overhauled.
            performed_by_person_id: Person performing the removal.

        Returns:
            Dictionary whose data holds the closed component and the resulting stock article.
        """
        component = self.config.components.get(component_id or "")
        if component is None:
            return self._err("component_not_found", f"No component {component_id}.", 404,
                             {"component_id": component_id})
        if component.status != "installed":
            return self._err("component_not_installed",
                             f"Component {component.component_id} is {component.status}.", 409,
                             {"component_id": component.component_id, "status": component.status})
        wo = self.config.work_orders.get(work_order_id or "")
        if wo is None:
            return self._err("work_order_not_found", f"No work order {work_order_id}.", 404,
                             {"work_order_id": work_order_id})
        if wo.status in ("closed", "cancelled"):
            return self._err("work_order_closed", f"Work order {wo.work_order_id} is {wo.status}.", 409,
                             {"work_order_id": wo.work_order_id, "status": wo.status})
        if wo.aircraft_id != component.aircraft_id:
            return self._err("work_order_not_found",
                             f"Work order {wo.work_order_id} is for {wo.aircraft_id}, not "
                             f"{component.aircraft_id}.", 404,
                             {"work_order_id": wo.work_order_id, "aircraft_id": component.aircraft_id})
        removed = removal_date or self._today_iso()
        if _parse_iso(removed) is None:
            return self._err("invalid_date", f"removal_date {removed!r} is not a valid ISO date.", 422,
                             {"removal_date": removed})
        remaining = self._component_remaining(component)
        requested = condition_after_removal or "as_removed"
        valid_conditions = ["new", "serviceable", "overhauled", "repaired", "as_removed", "unserviceable", "scrap"]
        if requested not in valid_conditions:
            return self._err("invalid_condition", f"condition_after_removal {requested!r} is not valid.", 422,
                             {"condition_after_removal": requested, "accepted": valid_conditions})
        part = self.config.parts.get(component.part_id)
        if part is not None and part.condition == "scrap" and requested != "scrap":
            return self._err("scrap_part_cannot_be_stocked",
                             f"Article {part.part_id} is scrapped and may not be returned to stock as {requested}.",
                             422, {"part_id": part.part_id, "condition": requested})
        condition = "scrap" if remaining["at_limit"] else requested
        if condition in ("serviceable", "overhauled", "repaired") and not release_document_number:
            return self._err("release_document_required",
                             "A release document is required to return this article to stock as serviceable.", 422,
                             {"component_id": component.component_id, "condition_after_removal": condition})
        if performed_by_person_id:
            person = self._person(performed_by_person_id)
            if person is None or person.status != "active":
                return self._err("person_not_found",
                                 f"{performed_by_person_id} is not an active authorized person.", 404,
                                 {"performed_by_person_id": performed_by_person_id})
        acft = self.config.aircraft.get(component.aircraft_id)
        remover = self.config.personnel.get(performed_by_person_id or "")
        record_id = self._alloc_record_id()
        record = MaintenanceRecord(
            record_id=record_id,
            aircraft_id=component.aircraft_id,
            component_id=component.component_id,
            work_order_id=wo.work_order_id,
            record_type="component_removal",
            description_of_work=(f"Removed {component.description} p/n {component.part_number} "
                                 f"s/n {component.serial_number} from position {component.position}: "
                                 f"{removal_reason or 'not stated'}."),
            completion_date=removed,
            aircraft_total_hours=_hr(acft.total_hours) if acft else 0.0,
            aircraft_total_cycles=acft.total_cycles if acft else 0,
            performed_by_person_id=performed_by_person_id,
            approved_by_person_id=performed_by_person_id,
            name_of_person=remover.full_name if remover else "",
            certificate_number=(remover.certificate_number or "") if remover else "",
            kind_of_certificate=remover.certificate_type if remover else "",
            rts_statement="Component removed and recorded per 14 CFR 43.9.",
            logbook="component",
            regulatory_citations=["14 CFR 43.9(a)(1)-(4)", "AC 20-62E"],
            created_at=self._now(),
        )
        self.config.maintenance_records[record_id] = record
        component.status = "removed"
        component.removal_date = removed
        component.removal_reason = removal_reason or ""
        component.removal_work_order_id = wo.work_order_id
        component.maintenance_record_id = record_id

        if part is None:
            new_part_id = self._alloc("part_seq", "part_", 6, self.config.parts)
            part = Part(
                part_id=new_part_id,
                part_number=component.part_number,
                serial_number=component.serial_number,
                description=component.description,
                ata_chapter=component.ata_chapter,
                part_category="standard",
                condition=condition,
                quantity=1,
                certification_type="FAA 8130-3",
                release_document_number=release_document_number,
                status_work="INSPECTED",
                received_date=removed,
                airworthiness_tag_verified=condition != "scrap",
                quarantined=condition == "scrap",
                quarantine_reason="Scrapped at life limit" if condition == "scrap" else None,
            )
            self.config.parts[new_part_id] = part
        else:
            part.condition = condition
            part.quantity = part.quantity + 1
            part.hours_since_new = _hr(component.current_hours_since_new)
            part.cycles_since_new = component.current_cycles_since_new
            part.hours_since_overhaul = _hr(component.current_hours_since_overhaul)
            part.cycles_since_overhaul = component.current_cycles_since_overhaul
            if release_document_number:
                part.release_document_number = release_document_number
            if condition == "scrap":
                part.airworthiness_tag_verified = False
                part.quarantined = True
                part.quarantine_reason = "Scrapped at life limit"
            elif condition in _SERVICEABLE_CONDITIONS:
                part.quarantined = False
                part.quarantine_reason = None
        if acft is not None:
            self._refresh_aircraft(acft)
        return {"data": {
            "component_id": component.component_id,
            "aircraft_id": component.aircraft_id,
            "status": component.status,
            "removal_date": component.removal_date,
            "removal_reason": component.removal_reason,
            "removal_work_order_id": component.removal_work_order_id,
            "current_hours_since_new": _hr(component.current_hours_since_new),
            "current_cycles_since_new": component.current_cycles_since_new,
            "current_hours_since_overhaul": _hr(component.current_hours_since_overhaul),
            "current_cycles_since_overhaul": component.current_cycles_since_overhaul,
            "remaining_hours": component.remaining_hours,
            "remaining_cycles": component.remaining_cycles,
            "condition_after_removal": condition,
            "forced_scrap": remaining["at_limit"],
            "returned_part_id": part.part_id,
            "maintenance_record_id": component.maintenance_record_id,
        }}

    # ------------------------------------------------------------------
    # 24. list_components
    # ------------------------------------------------------------------
    @tool
    def list_components(self, aircraft_id: Optional[str] = None, ata_chapter: Optional[str] = None,
                        status: Optional[str] = None, life_limited_only: bool = False,
                        remaining_life_below_percent: Optional[float] = None,
                        limit: int = 50, offset: int = 0) -> dict:
        """List installed and removed components with derived remaining life.

        Args:
            aircraft_id: Filter by aircraft.
            ata_chapter: Filter by ATA chapter.
            status: installed | removed.
            life_limited_only: Restrict to life-limited articles.
            remaining_life_below_percent: Only components with percent life remaining below this value.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary whose data holds the matching components plus pagination.
        """
        rows: List[dict] = []
        for component in sorted(self.config.components.values(), key=lambda c: c.component_id):
            if aircraft_id and component.aircraft_id != aircraft_id:
                continue
            if ata_chapter and component.ata_chapter != ata_chapter:
                continue
            if status and component.status != status:
                continue
            limited = component.life_limit_hours is not None or component.life_limit_cycles is not None
            if life_limited_only and not limited:
                continue
            remaining = self._component_remaining(component)
            threshold = self._as_float(remaining_life_below_percent)
            if threshold is not None:
                if remaining["percent_life_remaining"] >= threshold:
                    continue
            rows.append({
                "component_id": component.component_id,
                "aircraft_id": component.aircraft_id,
                "part_id": component.part_id,
                "part_number": component.part_number,
                "serial_number": component.serial_number,
                "description": component.description,
                "ata_chapter": component.ata_chapter,
                "position": component.position,
                "installation_date": component.installation_date,
                "removal_date": component.removal_date,
                "status": component.status,
                "life_limited": limited,
                "life_limit_hours": component.life_limit_hours,
                "life_limit_cycles": component.life_limit_cycles,
                "current_hours_since_new": _hr(component.current_hours_since_new),
                "current_cycles_since_new": component.current_cycles_since_new,
                "current_hours_since_overhaul": _hr(component.current_hours_since_overhaul),
                "current_cycles_since_overhaul": component.current_cycles_since_overhaul,
                "remaining_hours": remaining["remaining_hours"],
                "remaining_cycles": remaining["remaining_cycles"],
                "percent_life_remaining": remaining["percent_life_remaining"],
                "at_life_limit": remaining["at_limit"],
                "maintenance_record_id": component.maintenance_record_id,
            })
        sliced = self._page_slice(rows, limit, offset)
        return {"data": sliced["rows"], "pagination": sliced["pagination"], "desk_today": self._today_iso()}

    # ------------------------------------------------------------------
    # 25. list_authorized_personnel
    # ------------------------------------------------------------------
    @tool
    def list_authorized_personnel(self, role: Optional[str] = None, ratings: Optional[str] = None,
                                  rts_scope: Optional[str] = None, ia_current_only: bool = False,
                                  status: Optional[str] = None, limit: int = 50, offset: int = 0) -> dict:
        """List authorized personnel by role, rating, RTS scope and current inspection authorization.

        Args:
            role: Filter by role.
            ratings: Filter to persons holding this rating (airframe or powerplant).
            rts_scope: Filter to persons authorized to return this scope to service.
            ia_current_only: Only persons with an unexpired inspection authorization.
            status: active | inactive.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary whose data holds the matching personnel plus pagination.
        """
        today = self._today()
        rows: List[dict] = []
        for person in sorted(self.config.personnel.values(), key=lambda p: p.person_id):
            if role and person.role != role:
                continue
            if ratings and ratings not in person.ratings:
                continue
            if rts_scope and rts_scope not in person.rts_scope:
                continue
            if status and person.status != status:
                continue
            ia_current = self._ia_current(person, today)
            if ia_current_only and not ia_current:
                continue
            rows.append({
                "person_id": person.person_id,
                "full_name": person.full_name,
                "employee_number": person.employee_number,
                "role": person.role,
                "certificate_type": person.certificate_type,
                "certificate_number": person.certificate_number,
                "ratings": list(person.ratings),
                "inspection_authorization": person.inspection_authorization,
                "ia_expiration_date": person.ia_expiration_date,
                "ia_current": ia_current,
                "part_145_authorized_rts": person.part_145_authorized_rts,
                "rts_scope": list(person.rts_scope),
                "status": person.status,
                "hire_date": person.hire_date,
            })
        sliced = self._page_slice(rows, limit, offset)
        return {"data": sliced["rows"], "pagination": sliced["pagination"], "desk_today": self._today_iso()}

    # ------------------------------------------------------------------
    # 26. list_equipment
    # ------------------------------------------------------------------
    @tool
    def list_equipment(self, status: Optional[str] = None, calibration_due_within_days: Optional[int] = None,
                       overdue_only: bool = False, limit: int = 50, offset: int = 0) -> dict:
        """Report tooling calibration posture.

        Args:
            status: serviceable | out_of_calibration | in_repair.
            calibration_due_within_days: Only equipment whose calibration is due within this many days.
            overdue_only: Only equipment past its calibration due date.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary whose data holds the matching equipment plus pagination.
        """
        today = self._today()
        rows: List[dict] = []
        for equipment in sorted(self.config.tool_equipment.values(), key=lambda e: e.equipment_id):
            state = self._equipment_state(equipment, today)
            days = state["remaining_days"]
            if status and state["status"] != status:
                continue
            if overdue_only and not (days is not None and days < 0):
                continue
            if calibration_due_within_days is not None:
                if days is None or days > calibration_due_within_days:
                    continue
            rows.append({
                "equipment_id": equipment.equipment_id,
                "description": equipment.description,
                "manufacturer": equipment.manufacturer,
                "model": equipment.model,
                "serial_number": equipment.serial_number,
                "calibration_required": equipment.calibration_required,
                "calibration_interval_months": equipment.calibration_interval_months,
                "last_calibration_date": equipment.last_calibration_date,
                "next_calibration_due": equipment.next_calibration_due,
                "calibration_provider": equipment.calibration_provider,
                "certificate_reference": equipment.certificate_reference,
                "tolerance": equipment.tolerance,
                "status": state["status"],
                "days_to_calibration": days,
                "location": equipment.location,
            })
        sliced = self._page_slice(rows, limit, offset)
        return {"data": sliced["rows"], "pagination": sliced["pagination"], "desk_today": self._today_iso()}

    # ------------------------------------------------------------------
    # 27. return_to_service
    # ------------------------------------------------------------------
    @tool
    def return_to_service(self, aircraft_id: Optional[str] = None, component_id: Optional[str] = None,
                          work_order_id: Optional[str] = None, approved_by_person_id: Optional[str] = None,
                          signature_kind: Optional[str] = None, completed_date: Optional[str] = None,
                          scope: Optional[str] = None, major_repair_or_alteration: bool = False,
                          form_337_reference: Optional[str] = None, statement: Optional[str] = None) -> dict:
        """Evaluate the airworthiness gate and return an aircraft or component to service.

        Args:
            aircraft_id: Aircraft to return to service (or null when returning a component).
            component_id: Component to return to service, when applicable.
            work_order_id: Work order documenting the work.
            approved_by_person_id: Signer approving the return to service.
            signature_kind: mechanic | repairman | inspection_authorization.
            completed_date: Completion date (ISO); defaults to desk today.
            scope: airframe | powerplant | avionics | propeller.
            major_repair_or_alteration: Whether a major repair/alteration requiring a Form 337 was performed.
            form_337_reference: Form 337 reference; required when major_repair_or_alteration is true.
            statement: Override of the default RTS certification text.

        Returns:
            Dictionary whose data holds the return-to-service record and the new aircraft status.
        """
        acft: Optional[Aircraft] = None
        component: Optional[Component] = None
        if aircraft_id:
            acft = self.config.aircraft.get(aircraft_id)
            if acft is None:
                return self._err("aircraft_not_found", f"No aircraft with id {aircraft_id}.", 404,
                                 {"aircraft_id": aircraft_id})
        elif component_id:
            component = self.config.components.get(component_id)
            if component is None:
                return self._err("component_not_found", f"No component {component_id}.", 404,
                                 {"component_id": component_id})
            acft = self.config.aircraft.get(component.aircraft_id)
            if acft is None:
                return self._err("aircraft_not_found", f"No aircraft {component.aircraft_id}.", 404,
                                 {"aircraft_id": component.aircraft_id})
        else:
            return self._err("missing_identifier", "Supply aircraft_id or component_id.", 422, {})

        if aircraft_id and acft.status not in ("in_maintenance", "aog"):
            return self._err("aircraft_not_in_maintenance_status",
                             f"{acft.tail_number} is {acft.status}; only an aircraft in in_maintenance or aog can "
                             f"be returned to service.", 409,
                             {"aircraft_id": acft.aircraft_id, "status": acft.status,
                              "accepted": ["in_maintenance", "aog"]})
        sign_scope = scope or "airframe"
        if sign_scope not in self._ref_codes("skill_scopes"):
            return self._err("signer_not_authorized_for_scope",
                             f"scope {sign_scope!r} is not a valid scope.", 403,
                             {"scope": sign_scope, "accepted": self._ref_codes("skill_scopes")})
        person = self._person(approved_by_person_id)
        if person is None or person.status != "active" or not self._scope_ok(person, sign_scope):
            return self._err("signer_not_authorized_for_scope",
                             f"{approved_by_person_id} is not authorized to approve scope {sign_scope}.", 403,
                             {"aircraft_id": acft.aircraft_id, "approved_by_person_id": approved_by_person_id,
                              "scope": sign_scope,
                              "accepted": sorted(p for p, v in self.config.personnel.items()
                                                 if v.status == "active"
                                                 and sign_scope in (v.ratings + v.rts_scope))})
        kind = signature_kind or person.certificate_type or "mechanic"
        if kind not in ("mechanic", "repairman", "inspection_authorization"):
            return self._err("signer_not_authorized_for_scope",
                             f"signature_kind {signature_kind!r} must be mechanic, repairman or "
                             f"inspection_authorization.", 403, {"signature_kind": signature_kind})
        wo: Optional[WorkOrder] = None
        if work_order_id:
            wo = self.config.work_orders.get(work_order_id)
            if wo is None:
                return self._err("work_order_not_found", f"No work order {work_order_id}.", 404,
                                 {"work_order_id": work_order_id})
            if wo.aircraft_id != acft.aircraft_id:
                return self._err("work_order_not_found",
                                 f"Work order {wo.work_order_id} is for {wo.aircraft_id}, not {acft.aircraft_id}.",
                                 404, {"work_order_id": wo.work_order_id, "aircraft_id": acft.aircraft_id})
        accomplished: List[WorkOrderTask] = []
        if wo is not None:
            accomplished = [t for t in sorted(self.config.work_order_tasks.values(), key=lambda x: x.task_id)
                            if t.work_order_id == wo.work_order_id and t.status == "accomplished"]
        needs_ia = kind == "inspection_authorization" or any(
            t.task_type in ("inspection", "ad_compliance")
            and any(word in (t.description or "").lower() for word in ("annual", "progressive"))
            for t in accomplished
        )
        if needs_ia and not self._ia_current(person):
            return self._err("inspection_authorization_expired",
                             f"{person.person_id} inspection authorization expired {person.ia_expiration_date} "
                             f"cannot approve this return to service.", 403,
                             {"aircraft_id": acft.aircraft_id, "approved_by_person_id": person.person_id,
                              "ia_expiration_date": person.ia_expiration_date, "desk_today": self._today_iso()})
        completed = completed_date or self._today_iso()
        completed_day = _parse_iso(completed)
        if completed_day is None:
            return self._err("invalid_date", f"completed_date {completed!r} is not a valid ISO date.", 422,
                             {"completed_date": completed})
        if major_repair_or_alteration and not form_337_reference:
            return self._err("form_337_reference_required",
                             "major_repair_or_alteration requires a form_337_reference.", 422,
                             {"aircraft_id": acft.aircraft_id, "major_repair_or_alteration": True})

        today = self._today()
        blockers = [
            blocker for blocker in self._blockers(acft, today)
            if not (blocker["type"] == "inspection"
                    and self._item_blocker_cleared(blocker, acft, today))
        ]
        if blockers:
            expiries = [b for b in blockers if b["type"] == "mel_deferral"]
            if expiries and len(expiries) == len(blockers):
                return self._err("expired_mel_deferral",
                                 f"Return to service rejected: {len(expiries)} MEL deferral(s) expired.", 409,
                                 {"aircraft_id": acft.aircraft_id, "tail_number": acft.tail_number,
                                  "desk_today": self._today_iso(), "blockers": blockers})
            return self._err("aircraft_not_airworthy",
                             f"Return to service rejected: {acft.tail_number} is not airworthy. "
                             f"{len(blockers)} blocking condition(s) remain.", 409,
                             {"aircraft_id": acft.aircraft_id, "tail_number": acft.tail_number,
                              "desk_today": self._today_iso(), "blockers": blockers,
                              "recovery": [b.get("recovery", "") for b in blockers]})

        record_type: RecordType = "major_repair_alteration" if major_repair_or_alteration else "return_to_service"
        if wo is not None and accomplished:
            work = ", ".join(t.description for t in accomplished)
            description_of_work = f"{wo.description} Accomplished: {work}."
        elif wo is not None:
            description_of_work = wo.description
        else:
            description_of_work = f"Return to service of {acft.tail_number}."
        default_statement = (
            "I certify that this aircraft has been inspected in accordance with an approved aircraft inspection "
            "program and was determined to be in airworthy condition, and that the maintenance, preventive "
            "maintenance and alterations performed were accomplished in accordance with the applicable regulations."
        )
        major_statement = (
            "I certify that the major repair or alteration was accomplished in accordance with the applicable "
            "regulations and is airworthy."
        )
        statement_text = statement or (major_statement if major_repair_or_alteration else default_statement)
        citations = ["14 CFR 43.9(a)(1)-(4)", "14 CFR 43.11"]
        if any(t.task_type == "ad_compliance" for t in accomplished):
            citations.append("14 CFR Part 39")
        if any("100-hour" in (t.description or "").lower() for t in accomplished):
            citations.append("14 CFR 91.409(b)")
        else:
            citations.append("14 CFR 91.409(a)")
        citations.append("14 CFR 135.443")

        record_id = self._alloc_record_id()
        record = MaintenanceRecord(
            record_id=record_id,
            aircraft_id=acft.aircraft_id,
            component_id=component.component_id if component else None,
            work_order_id=wo.work_order_id if wo else None,
            task_id=None,
            record_type=record_type,
            description_of_work=description_of_work,
            completion_date=completed,
            aircraft_total_hours=_hr(acft.total_hours),
            aircraft_total_cycles=acft.total_cycles,
            performed_by_person_id=person.person_id,
            approved_by_person_id=person.person_id,
            name_of_person=person.full_name,
            certificate_number=person.certificate_number or "",
            kind_of_certificate=kind,
            inspection_scope=sign_scope,
            inspection_items_checked=[t.description for t in accomplished if t.task_type == "inspection"],
            rts_statement=statement_text,
            form_337_required=bool(major_repair_or_alteration),
            form_337_reference=form_337_reference,
            logbook="airframe",
            regulatory_citations=citations,
            created_at=self._now(),
        )
        self.config.maintenance_records[record_id] = record

        updated_items: List[dict] = []
        closed_discrepancies: List[str] = []
        if aircraft_id:
            for task in accomplished:
                if not task.source_item_id:
                    continue
                item = self.config.inspection_program_items.get(task.source_item_id)
                if item is None:
                    continue
                state_row = self._state_row_for_item(acft.aircraft_id, task.source_item_id)
                if state_row is None:
                    continue
                state_row.last_accomplished_date = completed
                state_row.last_accomplished_hours = _hr(acft.total_hours)
                state_row.last_accomplished_cycles = acft.total_cycles
                state_row.next_due_hours = (round(acft.total_hours + item.interval_hours, 1)
                                            if item.interval_hours else None)
                state_row.next_due_cycles = (acft.total_cycles + item.interval_cycles
                                             if item.interval_cycles else None)
                state_row.next_due_date = (_add_months(completed_day, item.interval_months).isoformat()
                                           if item.interval_months else None)
                state_row.work_order_id = wo.work_order_id if wo else None
                state = self._due_state(today, acft.total_hours, state_row.next_due_hours, acft.total_cycles,
                                        state_row.next_due_cycles, state_row.next_due_date,
                                        tolerance_hours=item.tolerance_hours, interval_hours=item.interval_hours,
                                        interval_cycles=item.interval_cycles)
                state_row.status = "overdue" if state["status"] == "overdue" else (
                    "due_soon" if state["status"] in ("due", "due_soon") else "compliant")
                updated_items.append({
                    "category": "inspection",
                    "reference": item.title,
                    "item_id": item.item_id,
                    "due_hours": state_row.next_due_hours,
                    "due_date": state_row.next_due_date,
                    "status": state_row.status,
                })

            for disc in sorted(self.config.discrepancies.values(), key=lambda d: d.discrepancy_id):
                if disc.aircraft_id != acft.aircraft_id or disc.status != "corrected":
                    continue
                disc.status = "closed"
                disc.closed_by_person_id = person.person_id
                closed_discrepancies.append(disc.discrepancy_id)

            acft.status = "in_service"
            if wo is not None and wo.status != "closed":
                wo.rts_record_id = record_id
            self._refresh_aircraft(acft)
        elif component is not None:
            component.maintenance_record_id = record_id

        return {"data": {
            "record_id": record.record_id,
            "record_type": record.record_type,
            "aircraft_id": acft.aircraft_id,
            "tail_number": acft.tail_number,
            "component_id": record.component_id,
            "work_order_id": record.work_order_id,
            "description_of_work": record.description_of_work,
            "completion_date": record.completion_date,
            "aircraft_total_hours": record.aircraft_total_hours,
            "aircraft_total_cycles": record.aircraft_total_cycles,
            "name_of_person": record.name_of_person,
            "certificate_number": record.certificate_number,
            "kind_of_certificate": record.kind_of_certificate,
            "inspection_scope": record.inspection_scope,
            "rts_statement": record.rts_statement,
            "logbook": record.logbook,
            "form_337_required": record.form_337_required,
            "form_337_reference": record.form_337_reference,
            "regulatory_citations": record.regulatory_citations,
            "aircraft_status": acft.status,
            "closed_discrepancy_ids": closed_discrepancies,
            "next_due_items": updated_items,
            "created_at": record.created_at,
        }}

    # ------------------------------------------------------------------
    # 28. list_deadlines
    # ------------------------------------------------------------------
    @tool
    def list_deadlines(self, category: Optional[str] = None, subject_type: Optional[str] = None,
                       subject_id: Optional[str] = None, aircraft_id: Optional[str] = None,
                       hours_horizon: Optional[int] = None, horizon_days: Optional[int] = 90,
                       include_overdue: bool = True, limit: int = 50, offset: int = 0) -> dict:
        """List the fleet-wide derived inventory of every dated obligation.

        Args:
            category: Filter by deadline category.
            subject_type: aircraft | part | component | equipment | person.
            subject_id: Filter to one subject.
            aircraft_id: Filter to one aircraft's obligations.
            hours_horizon: Only obligations due within this many hours.
            horizon_days: Only obligations due within this many calendar days.
            include_overdue: Whether overdue rows are included.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary whose data holds the deadline rows plus pagination.
        """
        if aircraft_id and aircraft_id not in self.config.aircraft:
            return self._err("aircraft_not_found", f"No aircraft with id {aircraft_id}.", 404,
                             {"aircraft_id": aircraft_id})
        today = self._today()
        rows = self._deadline_rows(today, aircraft_id=aircraft_id)
        if category:
            rows = [row for row in rows if row["category"] == category]
        if subject_type:
            rows = [row for row in rows if row["subject_type"] == subject_type]
        if subject_id:
            rows = [row for row in rows if row["subject_id"] == subject_id]
        if hours_horizon is not None:
            rows = [row for row in rows
                    if row["remaining_hours"] is not None and row["remaining_hours"] <= hours_horizon]
        if horizon_days is not None:
            rows = [
                row for row in rows
                if row["status"] in ("overdue", "expired", "due")
                or row["remaining_days"] is None
                or row["remaining_days"] <= horizon_days
            ]
        if not include_overdue:
            rows = [row for row in rows if row["status"] not in ("overdue", "expired")]
        rows.sort(key=lambda row: (self._STATUS_RANK.get(row["status"], 4), row["deadline_id"]))
        sliced = self._page_slice(rows, limit, offset)
        return {"data": sliced["rows"], "pagination": sliced["pagination"],
                "desk_today": self._today_iso(), "generated_at": self._now()}

    # ------------------------------------------------------------------
    # 29. check_compliance
    # ------------------------------------------------------------------
    @tool
    def check_compliance(self, aircraft_id: Optional[str] = None, as_of_date: Optional[str] = None) -> dict:
        """Run a per-aircraft or fleet compliance sweep.

        Args:
            aircraft_id: Aircraft to check; null checks the fleet.
            as_of_date: Evaluation date (ISO); defaults to desk today.

        Returns:
            Dictionary whose data holds the determinations, gaps and the fleet pass flag.
        """
        as_of = _parse_iso(as_of_date) if as_of_date else self._today()
        if as_of is None:
            return self._err("invalid_date", f"as_of_date {as_of_date!r} is not a valid ISO date.", 422,
                             {"as_of_date": as_of_date})
        if aircraft_id:
            acft = self.config.aircraft.get(aircraft_id)
            if acft is None:
                return self._err("aircraft_not_found", f"No aircraft with id {aircraft_id}.", 404,
                                 {"aircraft_id": aircraft_id})
            targets = [acft]
        else:
            targets = sorted(self.config.aircraft.values(), key=lambda a: a.aircraft_id)

        aircraft_rows: List[dict] = []
        for acft in targets:
            blockers = self._blockers(acft, as_of)
            deadlines = self._deadline_rows(as_of, aircraft_id=acft.aircraft_id)
            blocking_obligations = [
                {"category": row["category"], "reference": row["reference"], "regulation": row["regulation"],
                 "consequence": row["consequence"]}
                for row in deadlines if row["blocking_dispatch"]
            ]
            for blocker in blockers:
                if blocker["type"] in ("inspection", "airworthiness_directive", "mel_deferral",
                                       "life_limited_component"):
                    continue
                blocking_obligations.append({
                    "category": blocker["type"],
                    "reference": blocker["reference"],
                    "regulation": blocker["regulation"],
                    "consequence": "Aircraft may not be dispatched while this condition remains.",
                })
            expiring = [
                {"category": row["category"], "reference": row["reference"], "regulation": row["regulation"],
                 "due_date": row["due_date"], "due_hours": row["due_hours"]}
                for row in deadlines
                if row["status"] in ("due_soon", "due") and not row["blocking_dispatch"]
            ]
            aircraft_rows.append({
                "aircraft_id": acft.aircraft_id,
                "tail_number": acft.tail_number,
                "status": acft.status,
                "airworthy": not blockers,
                "blocking_obligations": blocking_obligations,
                "expiring_obligations": expiring,
            })

        personnel_gaps: List[dict] = []
        for person in sorted(self.config.personnel.values(), key=lambda p: p.person_id):
            if person.inspection_authorization and person.status == "active" and not self._ia_current(person, as_of):
                personnel_gaps.append({
                    "person_id": person.person_id,
                    "gap": f"inspection authorization expires {person.ia_expiration_date}",
                })
        calibration_gaps: List[dict] = []
        for equipment in sorted(self.config.tool_equipment.values(), key=lambda e: e.equipment_id):
            state = self._equipment_state(equipment, as_of)
            if state["status"] == "out_of_calibration":
                calibration_gaps.append({
                    "equipment_id": equipment.equipment_id,
                    "gap": f"calibration overdue since {equipment.next_calibration_due}",
                })
        current_ia = sorted(p.person_id for p in self.config.personnel.values()
                            if p.status == "active" and self._ia_current(p, as_of))
        fleet_pass = (all(row["airworthy"] for row in aircraft_rows)
                      and not calibration_gaps
                      and not personnel_gaps
                      and bool(current_ia))
        return {"data": {
            "as_of": as_of.isoformat(),
            "fleet_pass": fleet_pass,
            "aircraft": aircraft_rows,
            "personnel_gaps": personnel_gaps,
            "calibration_gaps": calibration_gaps,
            "current_ia_holders": current_ia,
        }}


TOOL_CLASS = AirworthinessMaintenanceControlDesk

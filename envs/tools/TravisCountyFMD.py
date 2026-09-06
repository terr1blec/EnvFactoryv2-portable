"""Travis County FMD — Building & Fire Alarm Records Environment.

Records-only reproduction of the Travis County Facilities Management
Department (FMD) building inventory, PDC floor-plan drawing archive, NFPA 72
fire alarm system coverage, and NFPA 72 / IFC inspection, deficiency, and
work-order maintenance history for county facilities.
"""

import calendar
from datetime import date
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Enumerations / reference data
# ---------------------------------------------------------------------------
BUILDING_STATUSES = {"active", "inactive", "under_construction"}
OCCUPANCY_CLASSIFICATIONS = {
    "Assembly (A)", "Business (B)", "Educational (E)", "Institutional (I)",
    "Mercantile (M)", "Storage (S)",
}
DRAWING_TYPES = {
    "architectural_floor_plan", "life_safety_plan", "reflected_ceiling_plan",
    "mep_plan", "site_plan",
}
DRAWING_STATUSES = {"as_built", "issued_for_construction", "preliminary", "archived"}
DRAWING_FORMATS = {"DWG", "PDF", "RVT"}
SYSTEM_TYPES = {"addressable", "conventional"}
TRANSMISSION_TYPES = {"DACT", "IP", "cellular"}
SYSTEM_STATUSES = {"active", "out_of_service", "decommissioned"}
DEVICE_TYPES = {
    "smoke_detector_photoelectric", "smoke_detector_ionization",
    "heat_detector_fixed_temp", "heat_detector_rate_of_rise",
    "duct_smoke_detector", "beam_smoke_detector", "air_sampling_detector",
    "manual_pull_station", "waterflow_switch", "valve_tamper_switch",
    "horn_strobe", "speaker_strobe", "strobe_only", "remote_annunciator",
    "monitor_module", "control_relay_module", "nac_power_extender",
}
DEVICE_STATUSES = {"active", "inactive", "removed", "trouble"}
COVERAGE_STATUSES = {"protected", "partial", "none"}
ACTIVITY_TYPES = {
    "inspection", "test", "sensitivity_test", "battery_load_test",
    "off_premises_transmission_test",
}
SCOPES = {"component", "floor", "full_system"}
FREQUENCIES = {"monthly", "quarterly", "semiannual", "annual", "5_year"}
RESULTS = {"pass", "pass_with_deficiency", "fail"}
SEVERITIES = {"critical", "high", "medium", "low"}
WO_TYPES = {"preventive", "corrective", "emergency", "predictive"}
WO_PRIORITIES = {"critical", "high", "medium", "low"}
WO_STATUSES = {"open", "in_progress", "on_hold", "completed", "cancelled"}
DEFICIENCY_STATUSES = {"open", "in_progress", "closed"}

OPEN_WO_STATUSES = {"open", "in_progress", "on_hold"}
OPEN_DEF_STATUSES = {"open", "in_progress"}

# NFPA 72 Ch. 14 cadence by activity type.
FREQ_BY_ACTIVITY = {
    "inspection": {"monthly", "semiannual", "annual"},
    "test": {"semiannual", "annual", "5_year"},
    "sensitivity_test": {"annual"},
    "battery_load_test": {"annual"},
    "off_premises_transmission_test": {"quarterly"},
}
FREQ_MONTHS = {"monthly": 1, "quarterly": 3, "semiannual": 6, "annual": 12, "5_year": 60}

# CMMS work-order lifecycle transitions.
WO_TRANSITIONS = {
    "open": {"open", "in_progress", "on_hold", "completed", "cancelled"},
    "in_progress": {"in_progress", "on_hold", "completed", "cancelled"},
    "on_hold": {"on_hold", "in_progress", "completed", "cancelled"},
    "completed": {"completed"},
    "cancelled": {"cancelled"},
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _is_iso_date(value):
    """Return True when value is an ISO-8601 date string (YYYY-MM-DD)."""
    if not isinstance(value, str):
        return False
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _add_months(value, months):
    """Add a number of months to an ISO date string, clamping day overflow."""
    d = date.fromisoformat(value)
    month_index = d.month - 1 + months
    year = d.year + month_index // 12
    month = month_index % 12 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day).isoformat()


class ToolError(Exception):
    """Controlled tool refusal carrying an error code and message."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _default_service_contracts():
    """Seed the FMD service contracts (internal reference data)."""
    return {
        "sc_fac": ServiceContract(
            id="sc_fac",
            contract_number="FMD-FAC-2019-01",
            title="Facility Fire Alarm Systems Contract",
            vendor="County Fire Alarm Systems Service Vendor",
            scope=("Maintenance, remodel, upgrade, and emergency service to "
                   "County facilities' fire alarm systems."),
            start_date="2019-01-01",
            end_date="2026-12-31",
            status="active",
            renewal_terms="Multi-year renewal options available per county RFP.",
        ),
        "sc_fsp": ServiceContract(
            id="sc_fsp",
            contract_number="FMD-FSP-2019-02",
            title="Facility Fire Sprinkler Protection Contract",
            vendor="County Fire Sprinkler Protection Service Vendor",
            scope="Inspection, testing, and maintenance of fire sprinkler systems.",
            start_date="2019-01-01",
            end_date="2026-12-31",
            status="active",
            renewal_terms="Multi-year renewal options available per county RFP.",
        ),
        "sc_hvac": ServiceContract(
            id="sc_hvac",
            contract_number="FMD-HVAC-2020-03",
            title="HVAC Service Contract",
            vendor="County HVAC Service Vendor",
            scope="Supplemental chiller and boiler service work.",
            start_date="2020-01-01",
            end_date="2026-12-31",
            status="active",
            renewal_terms="Multi-year renewal options available per county RFP.",
        ),
    }


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2 models)
# ---------------------------------------------------------------------------
class Building(BaseModel):
    """Top-level inventory record and anchor for all downstream records."""

    id: str = Field(..., description="Environment-generated unique building ID")
    fmd_id: Optional[int] = Field(
        default=None, ge=0,
        description="FMD dashboard facility number; null when not on the public dashboard")
    facility_code: str = Field(..., description="Unique internal facility code, e.g. ADM-700LAV")
    name: str = Field(..., description="Building name")
    address: str = Field(..., description="Street address")
    city: str = Field(default="Austin", description="City")
    state: str = Field(default="TX", description="State")
    zip: str = Field(default="", description="ZIP code")
    year_built: int = Field(..., description="Year built")
    total_square_feet: int = Field(..., ge=0, description="Total building square footage")
    floor_count: int = Field(..., ge=1, description="Number of above-grade floors")
    basement: bool = Field(default=False, description="True when below-grade levels exist")
    height_ft: Optional[float] = Field(default=None, ge=0, description="Building height in feet")
    occupancy_classification: str = Field(..., description="2021 IFC occupancy group")
    primary_tenants: List[str] = Field(default_factory=list, description="Primary county departments/operators")
    fm_division: str = Field(
        default="Maintenance & Repairs Division (MRD)",
        description="Responsible FMD division")
    status: str = Field(default="active", description="active, inactive, or under_construction")
    notes: str = Field(default="", description="Free-text notes")


class Floor(BaseModel):
    """Level record under a building for plans, devices, and zones."""

    id: str = Field(..., description="Environment-generated unique floor ID")
    building_id: str = Field(..., description="Owning building ID")
    level: str = Field(..., description="Level label unique per building, e.g. B, 1, M")
    name: str = Field(default="", description="Human-readable floor name")
    occupancy_use: str = Field(default="", description="Occupancy use of the floor")
    area_sf: Optional[float] = Field(default=None, ge=0, description="Floor area in square feet")
    alarm_coverage_status: str = Field(
        default="none", description="Recomputed coverage state: full, partial, or none")
    sort_order: int = Field(default=0, ge=0, description="Display ordering")


class FloorPlan(BaseModel):
    """Metadata record of a drawing in the FMD/PDC drawing archive."""

    id: str = Field(..., description="Environment-generated unique floor-plan ID")
    building_id: str = Field(..., description="Owning building ID")
    floor_id: Optional[str] = Field(default=None, description="Associated floor ID; null for whole-building/site drawings")
    drawing_number: str = Field(..., description="Unique CSI-style sheet number, e.g. L-301")
    title: str = Field(..., description="Drawing title")
    drawing_type: str = Field(..., description="Drawing type enum")
    format: str = Field(..., description="DWG, PDF, or RVT")
    revision: str = Field(default="A", description="Revision letter")
    revision_date: Optional[str] = Field(default=None, description="Revision date (ISO date)")
    status: str = Field(default="as_built", description="Drawing status enum")
    file_reference: Optional[str] = Field(default=None, description="Archive path reference")
    notes: str = Field(default="", description="Free-text notes")


class FireAlarmSystem(BaseModel):
    """FACP and monitoring record per building with NFPA 72 impairment flags."""

    id: str = Field(..., description="Environment-generated unique system ID")
    building_id: str = Field(..., description="Owning building ID")
    system_name: str = Field(..., description="System name, e.g. Main Fire Alarm System")
    panel_manufacturer: str = Field(..., description="FACP manufacturer")
    panel_model: str = Field(..., description="FACP model")
    panel_location: str = Field(..., description="Physical panel location")
    system_type: str = Field(..., description="addressable or conventional")
    monitoring_company: Optional[str] = Field(default=None, description="Central station / supervising station company")
    central_station_transmission: str = Field(default="DACT", description="DACT, IP, or cellular")
    install_date: str = Field(..., description="Installation date (ISO date)")
    record_of_completion_ref: Optional[str] = Field(default=None, description="NFPA 72 Record of Completion form reference")
    battery_capacity_ah: Optional[float] = Field(default=None, ge=0, description="Recorded battery capacity in amp-hours")
    standby_duration_hours: int = Field(default=24, ge=0, description="Secondary-power standby duration in hours")
    alarm_duration_minutes: int = Field(default=5, ge=0, description="Alarm duration in minutes")
    status: str = Field(default="active", description="active, out_of_service, or decommissioned")
    last_full_functional_test: Optional[str] = Field(default=None, description="Derived date of last performed annual full_system test")
    next_full_functional_test: Optional[str] = Field(default=None, description="Derived last_full_functional_test plus 12 months")
    ahj_notification_required: bool = Field(default=False, description="AHJ/Fire Marshal notification obligation flag")
    fire_watch: Optional[str] = Field(default=None, description="Free-text fire-watch record required after 4 hours out of service")


class AlarmDevice(BaseModel):
    """NFPA 72 initiating device or notification appliance in current coverage."""

    id: str = Field(..., description="Environment-generated unique device ID")
    building_id: str = Field(..., description="Owning building ID")
    system_id: str = Field(..., description="Owning fire alarm system ID")
    floor_id: Optional[str] = Field(default=None, description="Floor ID; nullable")
    device_type: str = Field(..., description="NFPA 72 device class")
    manufacturer: str = Field(..., description="Manufacturer")
    model: str = Field(..., description="Model")
    device_address: str = Field(..., description="Address unique per system")
    loop: Optional[str] = Field(default=None, description="SLC loop id for addressable systems; null for conventional")
    zone_number: str = Field(..., description="Detection zone this device reports to")
    location: str = Field(..., description="Room/area location")
    status: str = Field(default="active", description="active, inactive, removed, or trouble")
    install_date: str = Field(..., description="Installation date (ISO date)")
    last_tested_date: Optional[str] = Field(default=None, description="Set from the performed_date of tests")
    notes: str = Field(default="", description="Free-text notes")


class DetectionZone(BaseModel):
    """Named coverage area per floor; the unit of current alarm coverage."""

    id: str = Field(..., description="Environment-generated unique zone ID")
    building_id: str = Field(..., description="Owning building ID")
    floor_id: str = Field(..., description="Owning floor ID")
    zone_number: str = Field(..., description="Zone number unique per floor, e.g. Z1")
    area_description: str = Field(..., description="Area covered")
    coverage_status: str = Field(default="none", description="protected, partial, or none")
    device_count: int = Field(default=0, ge=0, description="Derived count of alarm_devices in this zone")
    notes: str = Field(default="", description="Free-text notes")


class Inspection(BaseModel):
    """NFPA 72 Chapter 14 inspection/test record for a fire alarm system."""

    id: str = Field(..., description="Environment-generated unique inspection ID")
    building_id: str = Field(..., description="Owning building ID")
    system_id: str = Field(..., description="Owning fire alarm system ID")
    report_number: str = Field(..., description="Unique report number, e.g. INSP-2025-041")
    activity_type: str = Field(..., description="inspection, test, sensitivity_test, battery_load_test, or off_premises_transmission_test")
    scope: str = Field(..., description="component, floor, or full_system")
    frequency: str = Field(..., description="monthly, quarterly, semiannual, annual, or 5_year")
    scheduled_date: str = Field(..., description="Scheduled date (ISO date)")
    performed_date: Optional[str] = Field(default=None, description="Date actually performed")
    technician_name: Optional[str] = Field(default=None, description="Qualified technician name")
    technician_company: Optional[str] = Field(default=None, description="Technician company")
    result: Optional[str] = Field(default=None, description="pass, pass_with_deficiency, or fail")
    next_due_date: Optional[str] = Field(default=None, description="Computed performed_date plus frequency interval")
    notes: str = Field(default="", description="Free-text notes")


class Deficiency(BaseModel):
    """NFPA 72 / IFC finding requiring corrective work."""

    id: str = Field(..., description="Environment-generated unique deficiency ID")
    building_id: str = Field(..., description="Owning building ID")
    inspection_id: Optional[str] = Field(default=None, description="Inspection ID, nullable for field-identified findings")
    device_id: Optional[str] = Field(default=None, description="Device ID, nullable")
    severity: str = Field(..., description="critical, high, medium, or low")
    code_ref: str = Field(..., description="Code reference, e.g. NFPA 72 §14.4.3.2")
    description: str = Field(..., description="Finding description")
    status: str = Field(default="open", description="open, in_progress, or closed")
    work_order_id: Optional[str] = Field(default=None, description="Linked work order ID, nullable")
    created_date: str = Field(..., description="Creation date (ISO date)")
    resolved_date: Optional[str] = Field(default=None, description="Resolution date (ISO date), set when closed")
    resolution_notes: Optional[str] = Field(default=None, description="Free-text resolution notes")


class WorkOrder(BaseModel):
    """MRD CMMS maintenance work-order record."""

    id: str = Field(..., description="Environment-generated unique work-order ID")
    wo_number: str = Field(..., description="Unique work-order number, e.g. WO-2025-1024")
    building_id: str = Field(..., description="Owning building ID")
    system_id: Optional[str] = Field(default=None, description="Fire alarm system ID, nullable")
    device_id: Optional[str] = Field(default=None, description="Device ID, nullable")
    wo_type: str = Field(..., description="preventive, corrective, emergency, or predictive")
    priority: str = Field(..., description="critical, high, medium, or low")
    status: str = Field(default="open", description="open, in_progress, on_hold, completed, or cancelled")
    requester: Optional[str] = Field(default=None, description="Requester or request source")
    assigned_technician: Optional[str] = Field(default=None, description="Technician name")
    contractor: Optional[str] = Field(default=None, description="Service-contract vendor label")
    description: str = Field(..., description="Work description")
    labor_hours: Optional[float] = Field(default=None, ge=0, description="Labor hours")
    opened_date: str = Field(..., description="Open date (ISO date), set at creation")
    scheduled_date: Optional[str] = Field(default=None, description="Scheduled date (ISO date)")
    completed_date: Optional[str] = Field(default=None, description="Completion date (ISO date), required for completed status")
    related_inspection_id: Optional[str] = Field(default=None, description="Inspection ID, nullable")
    related_deficiency_id: Optional[str] = Field(default=None, description="Deficiency ID, nullable; completion closes this deficiency")


class ServiceContract(BaseModel):
    """Seeded vendor context from FMD service contracts."""

    id: str = Field(..., description="Environment-generated unique contract ID")
    contract_number: str = Field(..., description="Unique contract number")
    title: str = Field(..., description="Contract title")
    vendor: str = Field(..., description="Vendor name")
    scope: Optional[str] = Field(default=None, description="Scope of services")
    start_date: Optional[str] = Field(default=None, description="Contract start date")
    end_date: Optional[str] = Field(default=None, description="Contract end date")
    status: str = Field(default="active", description="active, expired, or pending")
    renewal_terms: Optional[str] = Field(default=None, description="Renewal option terms")


class TravisCountyFMDState(BaseModel):
    """Top-level state model holding the complete facilities-records state."""

    current_date: str = Field(
        default="2025-08-01",
        description="Environment reference date used for overdue calculations")
    buildings: Dict[str, Building] = Field(default_factory=dict, description="Buildings keyed by ID")
    floors: Dict[str, Floor] = Field(default_factory=dict, description="Floors keyed by ID")
    floor_plans: Dict[str, FloorPlan] = Field(default_factory=dict, description="Floor plans keyed by ID")
    fire_alarm_systems: Dict[str, FireAlarmSystem] = Field(default_factory=dict, description="Fire alarm systems keyed by ID")
    alarm_devices: Dict[str, AlarmDevice] = Field(default_factory=dict, description="Alarm devices keyed by ID")
    detection_zones: Dict[str, DetectionZone] = Field(default_factory=dict, description="Detection zones keyed by ID")
    inspections: Dict[str, Inspection] = Field(default_factory=dict, description="Inspections keyed by ID")
    deficiencies: Dict[str, Deficiency] = Field(default_factory=dict, description="Deficiencies keyed by ID")
    work_orders: Dict[str, WorkOrder] = Field(default_factory=dict, description="Work orders keyed by ID")
    service_contracts: Dict[str, ServiceContract] = Field(
        default_factory=_default_service_contracts,
        description="Seeded FMD service contracts keyed by ID")
    next_building_id: int = Field(default=1, ge=1, description="Deterministic ID counter")
    next_floor_id: int = Field(default=1, ge=1, description="Deterministic ID counter")
    next_floor_plan_id: int = Field(default=1, ge=1, description="Deterministic ID counter")
    next_system_id: int = Field(default=1, ge=1, description="Deterministic ID counter")
    next_device_id: int = Field(default=1, ge=1, description="Deterministic ID counter")
    next_zone_id: int = Field(default=1, ge=1, description="Deterministic ID counter")
    next_inspection_id: int = Field(default=1, ge=1, description="Deterministic ID counter")
    next_deficiency_id: int = Field(default=1, ge=1, description="Deterministic ID counter")
    next_wo_id: int = Field(default=1, ge=1, description="Deterministic ID counter")
    next_report_seq: int = Field(default=1, ge=1, description="Deterministic report-number sequence")
    next_wo_seq: int = Field(default=1, ge=1, description="Deterministic work-order-number sequence")


DATABASE_SCHEMA = [
    Building,
    Floor,
    FloorPlan,
    FireAlarmSystem,
    AlarmDevice,
    DetectionZone,
    Inspection,
    Deficiency,
    WorkOrder,
    ServiceContract,
    TravisCountyFMDState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class TravisCountyFMD:
    """Travis County FMD building & fire alarm records environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = TravisCountyFMDState(**config)

    # ---------------- helpers ----------------
    def _err(self, code, message):
        return {"error": code, "message": message}

    def _paginate(self, items, limit, offset):
        try:
            limit = int(limit) if limit is not None else 20
        except (TypeError, ValueError):
            limit = 20
        try:
            offset = int(offset) if offset is not None else 0
        except (TypeError, ValueError):
            offset = 0
        limit = max(1, min(limit, 100))
        offset = max(0, offset)
        return items[offset:offset + limit]

    def _require_building(self, building_id):
        b = self.config.buildings.get(building_id)
        if b is None:
            raise ToolError("not_found", "Building not found")
        return b

    def _require_floor(self, floor_id, building_id=None):
        f = self.config.floors.get(floor_id)
        if f is None:
            raise ToolError("not_found", "Floor not found")
        if building_id is not None and f.building_id != building_id:
            raise ToolError("validation_error", "Floor does not belong to the building")
        return f

    def _require_system(self, system_id, building_id=None):
        s = self.config.fire_alarm_systems.get(system_id)
        if s is None:
            raise ToolError("not_found", "Fire alarm system not found")
        if building_id is not None and s.building_id != building_id:
            raise ToolError("validation_error", "Fire alarm system does not belong to the building")
        return s

    def _require_device(self, device_id, building_id=None):
        d = self.config.alarm_devices.get(device_id)
        if d is None:
            raise ToolError("not_found", "Alarm device not found")
        if building_id is not None and d.building_id != building_id:
            raise ToolError("validation_error", "Alarm device does not belong to the building")
        return d

    def _require_zone(self, zone_id):
        z = self.config.detection_zones.get(zone_id)
        if z is None:
            raise ToolError("not_found", "Detection zone not found")
        return z

    def _require_inspection(self, inspection_id, building_id=None):
        i = self.config.inspections.get(inspection_id)
        if i is None:
            raise ToolError("not_found", "Inspection not found")
        if building_id is not None and i.building_id != building_id:
            raise ToolError("validation_error", "Inspection does not belong to the building")
        return i

    def _require_deficiency(self, deficiency_id, building_id=None):
        d = self.config.deficiencies.get(deficiency_id)
        if d is None:
            raise ToolError("not_found", "Deficiency not found")
        if building_id is not None and d.building_id != building_id:
            raise ToolError("validation_error", "Deficiency does not belong to the building")
        return d

    def _require_wo(self, wo_id):
        w = self.config.work_orders.get(wo_id)
        if w is None:
            raise ToolError("not_found", "Work order not found")
        return w

    def _building_out(self, b):
        """Full building record dict for search/create/update outputs."""
        return b.model_dump()

    def _devices_in_zone(self, zone):
        return [
            d for d in self.config.alarm_devices.values()
            if d.building_id == zone.building_id
            and d.floor_id == zone.floor_id
            and d.zone_number == zone.zone_number
        ]

    def _recompute_zone(self, zone_id):
        """Recompute a zone's device_count and coverage_status from devices."""
        zone = self.config.detection_zones[zone_id]
        devices = self._devices_in_zone(zone)
        active = [d for d in devices if d.status == "active"]
        zone.device_count = len(devices)
        if not active:
            zone.coverage_status = "none"
        elif zone.coverage_status == "none":
            zone.coverage_status = "partial"
        self._recompute_floor(zone.floor_id)

    def _recompute_zone_by(self, building_id, floor_id, zone_number):
        for z in self.config.detection_zones.values():
            if (z.building_id == building_id and z.floor_id == floor_id
                    and z.zone_number == zone_number):
                self._recompute_zone(z.id)
                return

    def _recompute_floor(self, floor_id):
        """Recompute a floor's alarm_coverage_status from devices/zones."""
        floor = self.config.floors[floor_id]
        floor_devices = [
            d for d in self.config.alarm_devices.values()
            if d.building_id == floor.building_id and d.floor_id == floor_id
        ]
        active = [d for d in floor_devices if d.status == "active"]
        if not active:
            floor.alarm_coverage_status = "none"
            return
        zones_on_floor = [
            z for z in self.config.detection_zones.values()
            if z.building_id == floor.building_id and z.floor_id == floor_id
        ]
        if any(z.coverage_status in ("none", "partial") for z in zones_on_floor):
            floor.alarm_coverage_status = "partial"
        else:
            floor.alarm_coverage_status = "full"

    def _make_wo(self, building_id, wo_type, priority, description, opened_date,
                 system_id=None, device_id=None, related_deficiency_id=None,
                 related_inspection_id=None, requester=None, contractor=None,
                 assigned_technician=None, scheduled_date=None):
        wo_id = f"wo_{self.config.next_wo_id}"
        self.config.next_wo_id += 1
        seq = self.config.next_wo_seq
        self.config.next_wo_seq += 1
        wo_number = f"WO-{opened_date[:4]}-{seq:04d}"
        wo = WorkOrder(
            id=wo_id,
            wo_number=wo_number,
            building_id=building_id,
            system_id=system_id,
            device_id=device_id,
            wo_type=wo_type,
            priority=priority,
            description=description,
            opened_date=opened_date,
            related_deficiency_id=related_deficiency_id,
            related_inspection_id=related_inspection_id,
            requester=requester,
            contractor=contractor,
            assigned_technician=assigned_technician,
            scheduled_date=scheduled_date,
            status="open",
        )
        self.config.work_orders[wo_id] = wo
        if related_deficiency_id is not None and related_deficiency_id in self.config.deficiencies:
            self.config.deficiencies[related_deficiency_id].work_order_id = wo_id
        return wo

    def _inspection_result_response(self, insp):
        defs = sorted(
            [d for d in self.config.deficiencies.values() if d.inspection_id == insp.id],
            key=lambda x: x.id)
        wos = sorted(
            [w for w in self.config.work_orders.values() if w.related_inspection_id == insp.id],
            key=lambda x: x.wo_number)
        return {
            "inspection": insp.model_dump(),
            "deficiencies_created": [d.model_dump() for d in defs],
            "work_orders_created": [w.model_dump() for w in wos],
        }

    def _validate_deficiency_items(self, items, building_id):
        for item in items:
            if not isinstance(item, dict):
                raise ToolError(
                    "validation_error",
                    "each deficiency must be an object with severity, code_ref, and description")
            if item.get("severity") not in SEVERITIES:
                raise ToolError("validation_error", "severity must be critical, high, medium, or low")
            code_ref = item.get("code_ref")
            if not isinstance(code_ref, str) or not code_ref.strip():
                raise ToolError("validation_error", "code_ref is required for each deficiency")
            description = item.get("description")
            if not isinstance(description, str) or not description.strip():
                raise ToolError("validation_error", "description is required for each deficiency")
            device_id = item.get("device_id")
            if device_id is not None:
                dev = self.config.alarm_devices.get(device_id)
                if dev is None:
                    raise ToolError("not_found", f"Alarm device not found: {device_id}")
                if dev.building_id != building_id:
                    raise ToolError("validation_error", "deficiency device must belong to the same building")

    # ---------------- tools ----------------
    @tool
    def search_buildings(self, query: Optional[str] = None, status: Optional[str] = None,
                         occupancy_classification: Optional[str] = None,
                         limit: int = 20, offset: int = 0) -> dict:
        """Search the FMD building inventory.

        Args:
            query: Free-text match against name, address, or facility_code.
            status: Filter by active, inactive, or under_construction.
            occupancy_classification: Filter by IFC occupancy classification.
            limit: Maximum rows to return (default 20, max 100).
            offset: Pagination offset.

        Returns:
            Dictionary with a "buildings" list.
        """
        try:
            if query is not None and not isinstance(query, str):
                raise ToolError("validation_error", "query must be a string")
            if status is not None and status not in BUILDING_STATUSES:
                raise ToolError("validation_error", "Invalid status filter")
            if occupancy_classification is not None and occupancy_classification not in OCCUPANCY_CLASSIFICATIONS:
                raise ToolError("validation_error", "Invalid occupancy_classification")
            results = []
            for b in self.config.buildings.values():
                if status is not None and b.status != status:
                    continue
                if occupancy_classification is not None and b.occupancy_classification != occupancy_classification:
                    continue
                if query:
                    q = query.lower()
                    if (q not in b.name.lower() and q not in b.address.lower()
                            and q not in b.facility_code.lower()):
                        continue
                results.append(self._building_out(b))
            results.sort(key=lambda x: x["id"])
            return {"buildings": self._paginate(results, limit, offset)}
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def get_building(self, building_id: str) -> dict:
        """Read a building with its derived summary and floor coverage.

        Args:
            building_id: Building UUID to fetch.

        Returns:
            Dictionary with building identity, derived summary, and floors.
        """
        try:
            b = self._require_building(building_id)
            floors = sorted(
                [f for f in self.config.floors.values() if f.building_id == building_id],
                key=lambda x: (x.sort_order, x.level))
            systems = [s for s in self.config.fire_alarm_systems.values() if s.building_id == building_id]
            devices = [d for d in self.config.alarm_devices.values() if d.building_id == building_id]
            wos = [w for w in self.config.work_orders.values() if w.building_id == building_id]
            defs = [d for d in self.config.deficiencies.values() if d.building_id == building_id]
            insp = [i for i in self.config.inspections.values() if i.building_id == building_id]
            summary = {
                "floor_count": len(floors),
                "system_count": len(systems),
                "active_device_count": sum(1 for d in devices if d.status == "active"),
                "open_work_order_count": sum(1 for w in wos if w.status in OPEN_WO_STATUSES),
                "open_deficiency_count": sum(1 for d in defs if d.status in OPEN_DEF_STATUSES),
                "overdue_inspection_count": sum(
                    1 for i in insp
                    if i.next_due_date and i.next_due_date < self.config.current_date),
            }
            return {
                "id": b.id,
                "name": b.name,
                "fmd_id": b.fmd_id,
                "summary": summary,
                "floors": [
                    {
                        "level": f.level,
                        "name": f.name,
                        "alarm_coverage_status": f.alarm_coverage_status,
                    }
                    for f in floors
                ],
            }
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def create_building(self, facility_code: str, name: str, address: str,
                        year_built: int, total_square_feet: int, floor_count: int,
                        occupancy_classification: str, fmd_id: Optional[int] = None,
                        city: str = "Austin", state: str = "TX", zip: Optional[str] = None,
                        basement: bool = False, height_ft: Optional[float] = None,
                        primary_tenants: Optional[list] = None,
                        fm_division: str = "Maintenance & Repairs Division (MRD)",
                        status: str = "active", notes: Optional[str] = None) -> dict:
        """Create a new building inventory record and auto-seed its floors.

        Args:
            facility_code: Required unique internal facility code.
            name: Required building name.
            address: Required street address.
            year_built: Required year built.
            total_square_feet: Required total square footage.
            floor_count: Required number of above-grade floors to seed.
            occupancy_classification: Required IFC occupancy classification.
            fmd_id: FMD dashboard facility number; null when absent.
            city: City, defaults to Austin.
            state: State, defaults to TX.
            zip: ZIP code.
            basement: Whether to add a B floor, defaults false.
            height_ft: Building height in feet.
            primary_tenants: Primary tenants/operators.
            fm_division: Responsible FMD division.
            status: Initial status, defaults to active.
            notes: Free-text notes.

        Returns:
            Dictionary with the new building and its seeded floors.
        """
        try:
            if not isinstance(facility_code, str) or not facility_code.strip():
                raise ToolError("validation_error", "facility_code is required")
            if not isinstance(name, str) or not name.strip():
                raise ToolError("validation_error", "name is required")
            if not isinstance(address, str) or not address.strip():
                raise ToolError("validation_error", "address is required")
            if not isinstance(year_built, int):
                raise ToolError("validation_error", "year_built must be an integer")
            if not isinstance(total_square_feet, int) or total_square_feet < 0:
                raise ToolError("validation_error", "total_square_feet must be a non-negative integer")
            if not isinstance(floor_count, int) or floor_count < 1:
                raise ToolError("validation_error", "floor_count must be a positive integer")
            if occupancy_classification not in OCCUPANCY_CLASSIFICATIONS:
                raise ToolError("validation_error", "Invalid occupancy_classification")
            if status not in BUILDING_STATUSES:
                raise ToolError("validation_error", "status must be active, inactive, or under_construction")
            if height_ft is not None and (not isinstance(height_ft, (int, float)) or height_ft < 0):
                raise ToolError("validation_error", "height_ft must be a non-negative number")
            if fmd_id is not None and (not isinstance(fmd_id, int) or fmd_id < 0):
                raise ToolError("validation_error", "fmd_id must be a non-negative integer")
            if primary_tenants is not None:
                if not isinstance(primary_tenants, list) or not all(
                        isinstance(t, str) for t in primary_tenants):
                    raise ToolError("validation_error", "primary_tenants must be a list of strings")
            for b in self.config.buildings.values():
                if b.facility_code.lower() == facility_code.lower():
                    raise ToolError("conflict", "facility_code already exists")
                if fmd_id is not None and b.fmd_id == fmd_id:
                    raise ToolError("conflict", "fmd_id already exists")
            bid = f"b_{self.config.next_building_id}"
            self.config.next_building_id += 1
            b = Building(
                id=bid,
                fmd_id=fmd_id,
                facility_code=facility_code,
                name=name,
                address=address,
                city=city or "Austin",
                state=state or "TX",
                zip=zip or "",
                year_built=year_built,
                total_square_feet=total_square_feet,
                floor_count=floor_count,
                basement=basement,
                height_ft=height_ft,
                occupancy_classification=occupancy_classification,
                primary_tenants=list(primary_tenants or []),
                fm_division=fm_division or "Maintenance & Repairs Division (MRD)",
                status=status,
                notes=notes or "",
            )
            self.config.buildings[bid] = b
            seeded = []
            order = 0
            if basement:
                fid = f"fl_{self.config.next_floor_id}"
                self.config.next_floor_id += 1
                floor = Floor(id=fid, building_id=bid, level="B", name="Basement",
                              sort_order=order)
                self.config.floors[fid] = floor
                seeded.append(floor)
                order += 1
            for i in range(1, floor_count + 1):
                fid = f"fl_{self.config.next_floor_id}"
                self.config.next_floor_id += 1
                level = str(i)
                floor = Floor(id=fid, building_id=bid, level=level,
                              name=f"Level {level}", sort_order=order)
                self.config.floors[fid] = floor
                seeded.append(floor)
                order += 1
            out = self._building_out(b)
            out["floors"] = [f.model_dump() for f in seeded]
            return out
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def update_building(self, building_id: str, status: Optional[str] = None,
                        primary_tenants: Optional[list] = None,
                        total_square_feet: Optional[int] = None,
                        notes: Optional[str] = None) -> dict:
        """Advance a building's state, including lifecycle transitions.

        Args:
            building_id: Building UUID to update.
            status: active, inactive, or under_construction.
            primary_tenants: Replacement primary tenant list.
            total_square_feet: Replacement total square footage.
            notes: Replacement notes text.

        Returns:
            Dictionary with the updated building record.
        """
        try:
            b = self._require_building(building_id)
            if status is not None and status not in BUILDING_STATUSES:
                raise ToolError("validation_error", "status must be active, inactive, or under_construction")
            if total_square_feet is not None and (not isinstance(total_square_feet, int) or total_square_feet < 0):
                raise ToolError("validation_error", "total_square_feet must be a non-negative integer")
            if primary_tenants is not None:
                if not isinstance(primary_tenants, list) or not all(
                        isinstance(t, str) for t in primary_tenants):
                    raise ToolError("validation_error", "primary_tenants must be a list of strings")
            if status == "inactive" and b.status != "inactive":
                systems = [s for s in self.config.fire_alarm_systems.values()
                           if s.building_id == building_id]
                wos = [w for w in self.config.work_orders.values()
                       if w.building_id == building_id]
                defs = [d for d in self.config.deficiencies.values()
                        if d.building_id == building_id]
                if any(s.status != "decommissioned" for s in systems):
                    raise ToolError(
                        "state_error",
                        "Cannot deactivate building with active systems or open maintenance records")
                if any(w.status in OPEN_WO_STATUSES for w in wos):
                    raise ToolError(
                        "state_error",
                        "Cannot deactivate building with active systems or open maintenance records")
                if any(d.status in OPEN_DEF_STATUSES for d in defs):
                    raise ToolError(
                        "state_error",
                        "Cannot deactivate building with active systems or open maintenance records")
            if status is not None:
                b.status = status
            if primary_tenants is not None:
                b.primary_tenants = list(primary_tenants)
            if total_square_feet is not None:
                b.total_square_feet = total_square_feet
            if notes is not None:
                b.notes = notes
            return self._building_out(b)
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def list_floors(self, building_id: str, limit: int = 20, offset: int = 0) -> dict:
        """List floors for a building.

        Args:
            building_id: Building UUID whose floors to list.
            limit: Maximum rows (default 20, max 100).
            offset: Pagination offset.

        Returns:
            Dictionary with a "floors" list.
        """
        try:
            self._require_building(building_id)
            floors = sorted(
                [f for f in self.config.floors.values() if f.building_id == building_id],
                key=lambda x: (x.sort_order, x.level))
            return {"floors": self._paginate([f.model_dump() for f in floors], limit, offset)}
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def list_floor_plans(self, building_id: Optional[str] = None,
                         floor_id: Optional[str] = None,
                         drawing_type: Optional[str] = None,
                         status: Optional[str] = None,
                         limit: int = 20, offset: int = 0) -> dict:
        """List PDC drawing records by building, floor, type, or status.

        Args:
            building_id: Filter by building UUID.
            floor_id: Filter by floor UUID.
            drawing_type: Filter by drawing type.
            status: Filter by drawing status.
            limit: Maximum rows (default 20, max 100).
            offset: Pagination offset.

        Returns:
            Dictionary with a "floor_plans" list.
        """
        try:
            if building_id is not None:
                self._require_building(building_id)
            if floor_id is not None:
                self._require_floor(floor_id, building_id)
            if drawing_type is not None and drawing_type not in DRAWING_TYPES:
                raise ToolError("validation_error", "Invalid drawing_type")
            if status is not None and status not in DRAWING_STATUSES:
                raise ToolError("validation_error", "Invalid status")
            results = []
            for fp in self.config.floor_plans.values():
                if building_id is not None and fp.building_id != building_id:
                    continue
                if floor_id is not None and fp.floor_id != floor_id:
                    continue
                if drawing_type is not None and fp.drawing_type != drawing_type:
                    continue
                if status is not None and fp.status != status:
                    continue
                results.append(fp.model_dump())
            results.sort(key=lambda x: x["drawing_number"])
            return {"floor_plans": self._paginate(results, limit, offset)}
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def add_floor_plan(self, building_id: str, drawing_number: str, title: str,
                       drawing_type: str, format: str,
                       floor_id: Optional[str] = None, revision: str = "A",
                       status: str = "as_built",
                       file_reference: Optional[str] = None) -> dict:
        """Register a new or as-built drawing record in the PDC archive.

        Args:
            building_id: Owning building UUID.
            drawing_number: Required unique CSI-style sheet number.
            title: Required drawing title.
            drawing_type: Required drawing type enum.
            format: Required DWG, PDF, or RVT.
            floor_id: Floor UUID; null for whole-building or site plan.
            revision: Revision letter, defaults to A.
            status: Drawing status, defaults to as_built.
            file_reference: Archive path reference.

        Returns:
            Dictionary with the created floor plan record.
        """
        try:
            b = self._require_building(building_id)
            if floor_id is not None:
                self._require_floor(floor_id, building_id)
            if not isinstance(drawing_number, str) or not drawing_number.strip():
                raise ToolError("validation_error", "drawing_number is required")
            if not isinstance(title, str) or not title.strip():
                raise ToolError("validation_error", "title is required")
            if drawing_type not in DRAWING_TYPES:
                raise ToolError("validation_error", "Invalid drawing_type")
            if format not in DRAWING_FORMATS:
                raise ToolError("validation_error", "Invalid format")
            if status not in DRAWING_STATUSES:
                raise ToolError("validation_error", "Invalid status")
            if any(fp.drawing_number == drawing_number for fp in self.config.floor_plans.values()):
                raise ToolError("conflict", "drawing_number already exists")
            fpid = f"fp_{self.config.next_floor_plan_id}"
            self.config.next_floor_plan_id += 1
            plan = FloorPlan(
                id=fpid,
                building_id=building_id,
                floor_id=floor_id,
                drawing_number=drawing_number,
                title=title,
                drawing_type=drawing_type,
                format=format,
                revision=revision or "A",
                revision_date=self.config.current_date,
                status=status,
                file_reference=file_reference,
                notes="",
            )
            self.config.floor_plans[fpid] = plan
            return plan.model_dump()
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def list_alarm_systems(self, building_id: Optional[str] = None,
                           limit: int = 20, offset: int = 0) -> dict:
        """List fire alarm systems, optionally filtered by building.

        Args:
            building_id: Filter by building UUID.
            limit: Maximum rows (default 20, max 100).
            offset: Pagination offset.

        Returns:
            Dictionary with a "fire_alarm_systems" list.
        """
        try:
            if building_id is not None:
                self._require_building(building_id)
            results = []
            for s in self.config.fire_alarm_systems.values():
                if building_id is not None and s.building_id != building_id:
                    continue
                results.append(s.model_dump())
            results.sort(key=lambda x: x["id"])
            return {"fire_alarm_systems": self._paginate(results, limit, offset)}
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def create_alarm_system(self, building_id: str, system_name: str,
                            panel_manufacturer: str, panel_model: str,
                            panel_location: str, system_type: str,
                            install_date: str,
                            monitoring_company: Optional[str] = None,
                            central_station_transmission: str = "DACT",
                            record_of_completion_ref: Optional[str] = None) -> dict:
        """Create a fire alarm system record for a building.

        Args:
            building_id: Owning building UUID.
            system_name: Required system name.
            panel_manufacturer: Required panel manufacturer.
            panel_model: Required panel model.
            panel_location: Required panel location.
            system_type: Required addressable or conventional.
            install_date: Required install date (ISO date).
            monitoring_company: Central station company.
            central_station_transmission: DACT, IP, or cellular; defaults to DACT.
            record_of_completion_ref: NFPA 72 Record of Completion reference.

        Returns:
            Dictionary with the created fire alarm system.
        """
        try:
            b = self._require_building(building_id)
            if not isinstance(system_name, str) or not system_name.strip():
                raise ToolError("validation_error", "system_name is required")
            if not isinstance(panel_manufacturer, str) or not panel_manufacturer.strip():
                raise ToolError("validation_error", "panel_manufacturer is required")
            if not isinstance(panel_model, str) or not panel_model.strip():
                raise ToolError("validation_error", "panel_model is required")
            if not isinstance(panel_location, str) or not panel_location.strip():
                raise ToolError("validation_error", "panel_location is required")
            if system_type not in SYSTEM_TYPES:
                raise ToolError("validation_error", "system_type must be addressable or conventional")
            if central_station_transmission not in TRANSMISSION_TYPES:
                raise ToolError("validation_error", "central_station_transmission must be DACT, IP, or cellular")
            if not _is_iso_date(install_date):
                raise ToolError("validation_error", "install_date must be a valid ISO date (YYYY-MM-DD)")
            sid = f"sys_{self.config.next_system_id}"
            self.config.next_system_id += 1
            system = FireAlarmSystem(
                id=sid,
                building_id=building_id,
                system_name=system_name,
                panel_manufacturer=panel_manufacturer,
                panel_model=panel_model,
                panel_location=panel_location,
                system_type=system_type,
                monitoring_company=monitoring_company,
                central_station_transmission=central_station_transmission,
                install_date=install_date,
                record_of_completion_ref=record_of_completion_ref,
                status="active",
            )
            self.config.fire_alarm_systems[sid] = system
            return system.model_dump()
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def update_alarm_system(self, system_id: str, status: Optional[str] = None,
                            monitoring_company: Optional[str] = None,
                            central_station_transmission: Optional[str] = None,
                            panel_location: Optional[str] = None,
                            record_of_completion_ref: Optional[str] = None,
                            out_of_service_hours: Optional[float] = None,
                            fire_watch: Optional[str] = None) -> dict:
        """Update system state; model IFC impairment obligations.

        Args:
            system_id: System UUID to update.
            status: active, out_of_service, or decommissioned.
            monitoring_company: Central station company.
            central_station_transmission: DACT, IP, or cellular.
            panel_location: Panel location.
            record_of_completion_ref: NFPA 72 Record of Completion reference.
            out_of_service_hours: Reported hours the system has been out of service.
            fire_watch: Free-text fire-watch record required after 4 hours.

        Returns:
            Dictionary with the updated fire alarm system.
        """
        try:
            system = self._require_system(system_id)
            if status is not None and status not in SYSTEM_STATUSES:
                raise ToolError("validation_error", "status must be active, out_of_service, or decommissioned")
            if central_station_transmission is not None and central_station_transmission not in TRANSMISSION_TYPES:
                raise ToolError("validation_error", "central_station_transmission must be DACT, IP, or cellular")
            if out_of_service_hours is not None and (
                    not isinstance(out_of_service_hours, (int, float)) or out_of_service_hours < 0):
                raise ToolError("validation_error", "out_of_service_hours must be a non-negative number")
            if status == "out_of_service":
                has_wo = any(
                    w.system_id == system.id
                    and w.wo_type == "corrective"
                    and w.priority in ("high", "critical")
                    and w.status in OPEN_WO_STATUSES
                    for w in self.config.work_orders.values()
                )
                if not has_wo:
                    raise ToolError(
                        "state_error",
                        "Out-of-service system requires an open corrective work order with priority high or critical")
                effective_fire_watch = fire_watch if fire_watch is not None else system.fire_watch
                if (out_of_service_hours is not None and out_of_service_hours >= 4
                        and (not effective_fire_watch or not str(effective_fire_watch).strip())):
                    raise ToolError(
                        "validation_error",
                        "fire_watch is required once a system has been out of service for 4 or more hours")
                system.ahj_notification_required = True
            elif status == "active":
                system.ahj_notification_required = False
            if monitoring_company is not None:
                system.monitoring_company = monitoring_company
            if central_station_transmission is not None:
                system.central_station_transmission = central_station_transmission
            if panel_location is not None:
                system.panel_location = panel_location
            if record_of_completion_ref is not None:
                system.record_of_completion_ref = record_of_completion_ref
            if status is not None:
                system.status = status
            if fire_watch is not None:
                system.fire_watch = fire_watch
            return system.model_dump()
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def list_alarm_devices(self, building_id: Optional[str] = None,
                           floor_id: Optional[str] = None,
                           system_id: Optional[str] = None,
                           device_type: Optional[str] = None,
                           status: Optional[str] = None,
                           zone_number: Optional[str] = None,
                           limit: int = 20, offset: int = 0) -> dict:
        """List the current device inventory and coverage.

        Args:
            building_id: Filter by building UUID.
            floor_id: Filter by floor UUID.
            system_id: Filter by system UUID.
            device_type: Filter by device_type.
            status: Filter by device status.
            zone_number: Filter by zone number.
            limit: Maximum rows (default 20, max 100).
            offset: Pagination offset.

        Returns:
            Dictionary with an "alarm_devices" list.
        """
        try:
            if building_id is not None:
                self._require_building(building_id)
            if floor_id is not None:
                self._require_floor(floor_id, building_id)
            if system_id is not None:
                self._require_system(system_id, building_id)
            if device_type is not None and device_type not in DEVICE_TYPES:
                raise ToolError("validation_error", "Invalid device_type")
            if status is not None and status not in DEVICE_STATUSES:
                raise ToolError("validation_error", "Invalid status")
            results = []
            for d in self.config.alarm_devices.values():
                if building_id is not None and d.building_id != building_id:
                    continue
                if floor_id is not None and d.floor_id != floor_id:
                    continue
                if system_id is not None and d.system_id != system_id:
                    continue
                if device_type is not None and d.device_type != device_type:
                    continue
                if status is not None and d.status != status:
                    continue
                if zone_number is not None and d.zone_number != zone_number:
                    continue
                results.append(d.model_dump())
            results.sort(key=lambda x: x["id"])
            return {"alarm_devices": self._paginate(results, limit, offset)}
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def add_alarm_device(self, building_id: str, system_id: str, device_type: str,
                         manufacturer: str, model: str, device_address: str,
                         zone_number: str, location: str, install_date: str,
                         floor_id: Optional[str] = None,
                         loop: Optional[str] = None,
                         notes: Optional[str] = None) -> dict:
        """Add an NFPA 72 device to the current coverage inventory.

        Args:
            building_id: Owning building UUID.
            system_id: Owning system UUID.
            device_type: Required device_type enum.
            manufacturer: Required manufacturer.
            model: Required model.
            device_address: Required address unique per system.
            zone_number: Required zone this device reports to.
            location: Required room/area location.
            install_date: Required install date (ISO date).
            floor_id: Floor UUID; nullable.
            loop: SLC loop id for addressable systems.
            notes: Free-text notes.

        Returns:
            Dictionary with the created alarm device.
        """
        try:
            b = self._require_building(building_id)
            system = self._require_system(system_id, building_id)
            if floor_id is not None:
                self._require_floor(floor_id, building_id)
            if device_type not in DEVICE_TYPES:
                raise ToolError("validation_error", "Invalid device_type")
            if not isinstance(manufacturer, str) or not manufacturer.strip():
                raise ToolError("validation_error", "manufacturer is required")
            if not isinstance(model, str) or not model.strip():
                raise ToolError("validation_error", "model is required")
            if not isinstance(device_address, str) or not device_address.strip():
                raise ToolError("validation_error", "device_address is required")
            if not isinstance(zone_number, str) or not zone_number.strip():
                raise ToolError("validation_error", "zone_number is required")
            if not isinstance(location, str) or not location.strip():
                raise ToolError("validation_error", "location is required")
            if not _is_iso_date(install_date):
                raise ToolError("validation_error", "install_date must be a valid ISO date (YYYY-MM-DD)")
            if any(d.system_id == system_id and d.device_address == device_address
                   for d in self.config.alarm_devices.values()):
                raise ToolError("conflict", "device_address already exists in this system")
            zone = None
            for z in self.config.detection_zones.values():
                if (z.building_id == building_id and z.floor_id == floor_id
                        and z.zone_number == zone_number):
                    zone = z
                    break
            if zone is None:
                raise ToolError("validation_error", "target detection zone not found for the given floor and zone_number")
            did = f"dev_{self.config.next_device_id}"
            self.config.next_device_id += 1
            device = AlarmDevice(
                id=did,
                building_id=building_id,
                system_id=system_id,
                floor_id=floor_id,
                device_type=device_type,
                manufacturer=manufacturer,
                model=model,
                device_address=device_address,
                loop=loop,
                zone_number=zone_number,
                location=location,
                status="active",
                install_date=install_date,
                last_tested_date=None,
                notes=notes or "",
            )
            self.config.alarm_devices[did] = device
            self._recompute_zone_by(building_id, floor_id, zone_number)
            return device.model_dump()
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def update_alarm_device(self, device_id: str, status: Optional[str] = None,
                            location: Optional[str] = None,
                            zone_number: Optional[str] = None,
                            last_tested_date: Optional[str] = None,
                            notes: Optional[str] = None) -> dict:
        """Update device status, location, zone, or test date.

        Args:
            device_id: Device UUID to update.
            status: active, inactive, removed, or trouble.
            location: Replacement location.
            zone_number: Replacement zone number.
            last_tested_date: Replacement last tested date (ISO date).
            notes: Replacement notes.

        Returns:
            Dictionary with the updated alarm device.
        """
        try:
            device = self._require_device(device_id)
            if status is not None and status not in DEVICE_STATUSES:
                raise ToolError("validation_error", "status must be active, inactive, removed, or trouble")
            if last_tested_date is not None and not _is_iso_date(last_tested_date):
                raise ToolError("validation_error", "last_tested_date must be a valid ISO date (YYYY-MM-DD)")
            old_zone = (device.floor_id, device.zone_number)
            if zone_number is not None and zone_number != device.zone_number:
                target = None
                for z in self.config.detection_zones.values():
                    if (z.building_id == device.building_id and z.floor_id == device.floor_id
                            and z.zone_number == zone_number):
                        target = z
                        break
                if target is None:
                    raise ToolError("validation_error", "target detection zone not found for the given floor and zone_number")
                device.zone_number = zone_number
            if status is not None:
                device.status = status
            if location is not None:
                device.location = location
            if last_tested_date is not None:
                device.last_tested_date = last_tested_date
            if notes is not None:
                device.notes = notes
            self._recompute_zone_by(device.building_id, old_zone[0], old_zone[1])
            self._recompute_zone_by(device.building_id, device.floor_id, device.zone_number)
            return device.model_dump()
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def list_detection_zones(self, building_id: Optional[str] = None,
                             floor_id: Optional[str] = None,
                             coverage_status: Optional[str] = None,
                             limit: int = 20, offset: int = 0) -> dict:
        """List detection zones with derived device counts.

        Args:
            building_id: Filter by building UUID.
            floor_id: Filter by floor UUID.
            coverage_status: Filter by protected, partial, or none.
            limit: Maximum rows (default 20, max 100).
            offset: Pagination offset.

        Returns:
            Dictionary with a "detection_zones" list.
        """
        try:
            if building_id is not None:
                self._require_building(building_id)
            if floor_id is not None:
                self._require_floor(floor_id, building_id)
            if coverage_status is not None and coverage_status not in COVERAGE_STATUSES:
                raise ToolError("validation_error", "Invalid coverage_status")
            results = []
            for z in self.config.detection_zones.values():
                if building_id is not None and z.building_id != building_id:
                    continue
                if floor_id is not None and z.floor_id != floor_id:
                    continue
                if coverage_status is not None and z.coverage_status != coverage_status:
                    continue
                results.append(z.model_dump())
            results.sort(key=lambda x: (x["building_id"], x["floor_id"], x["zone_number"]))
            return {"detection_zones": self._paginate(results, limit, offset)}
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def create_detection_zone(self, building_id: str, floor_id: str,
                              zone_number: str, area_description: str,
                              notes: Optional[str] = None) -> dict:
        """Create a named coverage area for a floor.

        Args:
            building_id: Owning building UUID.
            floor_id: Owning floor UUID.
            zone_number: Required zone number, unique per floor.
            area_description: Required area description.
            notes: Free-text notes.

        Returns:
            Dictionary with the created detection zone.
        """
        try:
            self._require_building(building_id)
            self._require_floor(floor_id, building_id)
            if not isinstance(zone_number, str) or not zone_number.strip():
                raise ToolError("validation_error", "zone_number is required")
            if not isinstance(area_description, str) or not area_description.strip():
                raise ToolError("validation_error", "area_description is required")
            for z in self.config.detection_zones.values():
                if (z.building_id == building_id and z.floor_id == floor_id
                        and z.zone_number == zone_number):
                    raise ToolError("conflict", "zone_number already exists on this floor")
            zid = f"dz_{self.config.next_zone_id}"
            self.config.next_zone_id += 1
            zone = DetectionZone(
                id=zid,
                building_id=building_id,
                floor_id=floor_id,
                zone_number=zone_number,
                area_description=area_description,
                coverage_status="none",
                device_count=0,
                notes=notes or "",
            )
            self.config.detection_zones[zid] = zone
            self._recompute_floor(floor_id)
            return zone.model_dump()
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def update_detection_zone(self, zone_id: str,
                              coverage_status: Optional[str] = None,
                              area_description: Optional[str] = None,
                              notes: Optional[str] = None) -> dict:
        """Update a zone's coverage status or description.

        Args:
            zone_id: Zone UUID to update.
            coverage_status: protected, partial, or none.
            area_description: Replacement area description.
            notes: Replacement notes.

        Returns:
            Dictionary with the updated detection zone.
        """
        try:
            zone = self._require_zone(zone_id)
            if coverage_status is not None and coverage_status not in COVERAGE_STATUSES:
                raise ToolError("validation_error", "coverage_status must be protected, partial, or none")
            active = [d for d in self._devices_in_zone(zone) if d.status == "active"]
            if coverage_status == "protected" and not active:
                raise ToolError(
                    "validation_error",
                    "coverage_status=protected requires at least one active device in the zone")
            if coverage_status == "partial" and not active:
                raise ToolError(
                    "validation_error",
                    "coverage_status=partial requires at least one active device in the zone")
            if coverage_status == "none" and active:
                raise ToolError(
                    "validation_error",
                    "coverage_status=none requires zero active devices in the zone")
            if coverage_status is not None:
                zone.coverage_status = coverage_status
            if area_description is not None:
                zone.area_description = area_description
            if notes is not None:
                zone.notes = notes
            self._recompute_floor(zone.floor_id)
            return zone.model_dump()
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def create_inspection(self, building_id: str, system_id: str,
                          activity_type: str, scope: str, frequency: str,
                          scheduled_date: str, report_number: Optional[str] = None,
                          notes: Optional[str] = None) -> dict:
        """Schedule NFPA 72 inspection/test work for a fire alarm system.

        Args:
            building_id: Owning building UUID.
            system_id: Owning system UUID.
            activity_type: inspection, test, sensitivity_test, battery_load_test, or off_premises_transmission_test.
            scope: component, floor, or full_system.
            frequency: monthly, quarterly, semiannual, annual, or 5_year.
            scheduled_date: Required scheduled date (ISO date).
            report_number: Unique report number; auto-generated when omitted.
            notes: Free-text notes.

        Returns:
            Dictionary with the created inspection.
        """
        try:
            b = self._require_building(building_id)
            self._require_system(system_id, building_id)
            if b.status == "under_construction":
                raise ToolError("state_error", "Cannot schedule inspections while building is under_construction")
            if activity_type not in ACTIVITY_TYPES:
                raise ToolError("validation_error", "Invalid activity_type")
            if scope not in SCOPES:
                raise ToolError("validation_error", "scope must be component, floor, or full_system")
            if frequency not in FREQUENCIES:
                raise ToolError("validation_error", "Invalid frequency")
            if frequency not in FREQ_BY_ACTIVITY[activity_type]:
                raise ToolError("validation_error", "frequency does not match activity_type")
            if not _is_iso_date(scheduled_date):
                raise ToolError("validation_error", "scheduled_date must be a valid ISO date (YYYY-MM-DD)")
            if report_number is not None and (not isinstance(report_number, str) or report_number.strip() == ""):
                raise ToolError("validation_error", "report_number must be a non-empty string when provided")
            if report_number is not None:
                if any(i.report_number == report_number for i in self.config.inspections.values()):
                    raise ToolError("conflict", "report_number already exists")
            else:
                seq = self.config.next_report_seq
                self.config.next_report_seq += 1
                report_number = f"INSP-{scheduled_date[:4]}-{seq:03d}"
            iid = f"insp_{self.config.next_inspection_id}"
            self.config.next_inspection_id += 1
            inspection = Inspection(
                id=iid,
                building_id=building_id,
                system_id=system_id,
                report_number=report_number,
                activity_type=activity_type,
                scope=scope,
                frequency=frequency,
                scheduled_date=scheduled_date,
                performed_date=None,
                technician_name=None,
                technician_company=None,
                result=None,
                next_due_date=None,
                notes=notes or "",
            )
            self.config.inspections[iid] = inspection
            return inspection.model_dump()
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def record_inspection_result(self, inspection_id: str, result: str,
                                 performed_date: str, technician_name: str,
                                 deficiencies: Optional[list] = None,
                                 technician_company: Optional[str] = None,
                                 tested_device_ids: Optional[list] = None,
                                 notes: Optional[str] = None) -> dict:
        """Record the performed result of an inspection.

        Args:
            inspection_id: Inspection UUID being recorded.
            result: pass, pass_with_deficiency, or fail.
            performed_date: Required performed date (ISO date).
            technician_name: Required technician name.
            deficiencies: Required for pass_with_deficiency/fail; each item has severity, code_ref, description, and optional device_id.
            technician_company: Technician company.
            tested_device_ids: Optional device UUIDs actually tested.
            notes: Free-text notes.

        Returns:
            Dictionary with the inspection plus auto-created deficiencies and work orders.
        """
        try:
            insp = self._require_inspection(inspection_id)
            if insp.result is not None:
                return self._inspection_result_response(insp)
            if result not in RESULTS:
                raise ToolError("validation_error", "result must be pass, pass_with_deficiency, or fail")
            if not _is_iso_date(performed_date):
                raise ToolError("validation_error", "performed_date must be a valid ISO date (YYYY-MM-DD)")
            if not isinstance(technician_name, str) or not technician_name.strip():
                raise ToolError("validation_error", "technician_name is required")
            needs_deficiencies = result in ("pass_with_deficiency", "fail")
            if needs_deficiencies:
                if not deficiencies or not isinstance(deficiencies, list):
                    raise ToolError(
                        "validation_error",
                        "pass_with_deficiency and fail results require at least one deficiency")
                self._validate_deficiency_items(deficiencies, insp.building_id)
            else:
                if deficiencies:
                    raise ToolError(
                        "validation_error",
                        "deficiencies are only accepted for pass_with_deficiency or fail results")
            tested = []
            if tested_device_ids is not None:
                if not isinstance(tested_device_ids, list):
                    raise ToolError("validation_error", "tested_device_ids must be a list")
                for did in tested_device_ids:
                    dev = self.config.alarm_devices.get(did)
                    if dev is None:
                        raise ToolError("not_found", f"Alarm device not found: {did}")
                    if dev.system_id != insp.system_id:
                        raise ToolError("validation_error", "tested device must belong to the inspection's system")
                    tested.append(dev)
            elif insp.scope == "full_system":
                tested = [d for d in self.config.alarm_devices.values()
                          if d.system_id == insp.system_id and d.status == "active"]

            next_due = _add_months(performed_date, FREQ_MONTHS[insp.frequency])
            insp.performed_date = performed_date
            insp.result = result
            insp.technician_name = technician_name
            insp.technician_company = technician_company
            insp.next_due_date = next_due
            insp.notes = notes or ""

            created_defs = []
            created_wos = []
            for item in (deficiencies or []):
                df_id = f"df_{self.config.next_deficiency_id}"
                self.config.next_deficiency_id += 1
                df = Deficiency(
                    id=df_id,
                    building_id=insp.building_id,
                    inspection_id=insp.id,
                    device_id=item.get("device_id"),
                    severity=item["severity"],
                    code_ref=item["code_ref"],
                    description=item["description"],
                    status="open",
                    created_date=performed_date,
                )
                self.config.deficiencies[df_id] = df
                created_defs.append(df)
                if item["severity"] in ("high", "critical"):
                    wo = self._make_wo(
                        building_id=insp.building_id,
                        wo_type="corrective",
                        priority=item["severity"],
                        description=item["description"],
                        opened_date=performed_date,
                        system_id=insp.system_id,
                        related_deficiency_id=df.id,
                        related_inspection_id=insp.id,
                        requester="Inspection follow-up",
                    )
                    created_wos.append(wo)

            if result == "fail":
                has_critical = any(
                    w.system_id == insp.system_id
                    and w.wo_type == "corrective"
                    and w.priority == "critical"
                    and w.status in OPEN_WO_STATUSES
                    for w in self.config.work_orders.values()
                )
                if not has_critical:
                    wo = self._make_wo(
                        building_id=insp.building_id,
                        wo_type="corrective",
                        priority="critical",
                        description="Critical corrective work required following failed fire alarm inspection",
                        opened_date=performed_date,
                        system_id=insp.system_id,
                        related_inspection_id=insp.id,
                        requester="Inspection follow-up",
                    )
                    created_wos.append(wo)

            for dev in tested:
                dev.last_tested_date = performed_date

            system = self.config.fire_alarm_systems[insp.system_id]
            if (insp.activity_type == "test" and insp.scope == "full_system"
                    and insp.frequency == "annual"):
                if (system.last_full_functional_test is None
                        or performed_date > system.last_full_functional_test):
                    system.last_full_functional_test = performed_date
                    system.next_full_functional_test = _add_months(performed_date, 12)

            created_defs.sort(key=lambda x: x.id)
            created_wos.sort(key=lambda x: x.wo_number)
            return {
                "inspection": insp.model_dump(),
                "deficiencies_created": [d.model_dump() for d in created_defs],
                "work_orders_created": [w.model_dump() for w in created_wos],
            }
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def list_inspections(self, building_id: Optional[str] = None,
                         system_id: Optional[str] = None,
                         result: Optional[str] = None,
                         activity_type: Optional[str] = None,
                         from_date: Optional[str] = None,
                         to: Optional[str] = None,
                         limit: int = 20, offset: int = 0) -> dict:
        """List inspection records by building, system, result, type, or date range.

        Args:
            building_id: Filter by building UUID.
            system_id: Filter by system UUID.
            result: Filter by pass, pass_with_deficiency, or fail.
            activity_type: Filter by activity_type.
            from_date: Earliest scheduled_date inclusive.
            to: Latest scheduled_date inclusive.
            limit: Maximum rows (default 20, max 100).
            offset: Pagination offset.

        Returns:
            Dictionary with an "inspections" list.
        """
        try:
            if building_id is not None:
                self._require_building(building_id)
            if system_id is not None:
                self._require_system(system_id, building_id)
            if result is not None and result not in RESULTS:
                raise ToolError("validation_error", "Invalid result")
            if activity_type is not None and activity_type not in ACTIVITY_TYPES:
                raise ToolError("validation_error", "Invalid activity_type")
            if from_date is not None and not _is_iso_date(from_date):
                raise ToolError("validation_error", "from_date must be a valid ISO date (YYYY-MM-DD)")
            if to is not None and not _is_iso_date(to):
                raise ToolError("validation_error", "to must be a valid ISO date (YYYY-MM-DD)")
            results = []
            for i in self.config.inspections.values():
                if building_id is not None and i.building_id != building_id:
                    continue
                if system_id is not None and i.system_id != system_id:
                    continue
                if result is not None and i.result != result:
                    continue
                if activity_type is not None and i.activity_type != activity_type:
                    continue
                if from_date is not None and i.scheduled_date < from_date:
                    continue
                if to is not None and i.scheduled_date > to:
                    continue
                results.append(i.model_dump())
            results.sort(key=lambda x: (x["scheduled_date"], x["id"]))
            return {"inspections": self._paginate(results, limit, offset)}
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def list_deficiencies(self, building_id: Optional[str] = None,
                          severity: Optional[str] = None,
                          status: Optional[str] = None,
                          inspection_id: Optional[str] = None,
                          limit: int = 20, offset: int = 0) -> dict:
        """List inspection findings by building, severity, status, or inspection.

        Args:
            building_id: Filter by building UUID.
            severity: Filter by critical, high, medium, or low.
            status: Filter by open, in_progress, or closed.
            inspection_id: Filter by inspection UUID.
            limit: Maximum rows (default 20, max 100).
            offset: Pagination offset.

        Returns:
            Dictionary with a "deficiencies" list.
        """
        try:
            if building_id is not None:
                self._require_building(building_id)
            if inspection_id is not None:
                self._require_inspection(inspection_id, building_id)
            if severity is not None and severity not in SEVERITIES:
                raise ToolError("validation_error", "Invalid severity")
            if status is not None and status not in DEFICIENCY_STATUSES:
                raise ToolError("validation_error", "Invalid status")
            results = []
            for d in self.config.deficiencies.values():
                if building_id is not None and d.building_id != building_id:
                    continue
                if severity is not None and d.severity != severity:
                    continue
                if status is not None and d.status != status:
                    continue
                if inspection_id is not None and d.inspection_id != inspection_id:
                    continue
                results.append(d.model_dump())
            results.sort(key=lambda x: (x["created_date"], x["id"]))
            return {"deficiencies": self._paginate(results, limit, offset)}
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def create_deficiency(self, building_id: str, severity: str, code_ref: str,
                          description: str, inspection_id: Optional[str] = None,
                          device_id: Optional[str] = None) -> dict:
        """Log a standalone inspection finding or field report as a deficiency.

        Args:
            building_id: Owning building UUID.
            severity: Required critical, high, medium, or low.
            code_ref: Required code reference.
            description: Required finding description.
            inspection_id: Inspection UUID, nullable.
            device_id: Device UUID, nullable.

        Returns:
            Dictionary with the created deficiency.
        """
        try:
            self._require_building(building_id)
            if severity not in SEVERITIES:
                raise ToolError("validation_error", "severity must be critical, high, medium, or low")
            if not isinstance(code_ref, str) or not code_ref.strip():
                raise ToolError("validation_error", "code_ref is required")
            if not isinstance(description, str) or not description.strip():
                raise ToolError("validation_error", "description is required")
            if inspection_id is not None:
                self._require_inspection(inspection_id, building_id)
            if device_id is not None:
                self._require_device(device_id, building_id)
            df_id = f"df_{self.config.next_deficiency_id}"
            self.config.next_deficiency_id += 1
            df = Deficiency(
                id=df_id,
                building_id=building_id,
                inspection_id=inspection_id,
                device_id=device_id,
                severity=severity,
                code_ref=code_ref,
                description=description,
                status="open",
                created_date=self.config.current_date,
            )
            self.config.deficiencies[df_id] = df
            return df.model_dump()
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def resolve_deficiency(self, deficiency_id: str,
                           work_order_id: Optional[str] = None,
                           resolution_notes: Optional[str] = None) -> dict:
        """Close an open deficiency after corrective work.

        Args:
            deficiency_id: Deficiency UUID to resolve.
            work_order_id: Optional work order that resolved the deficiency.
            resolution_notes: Free-text resolution notes.

        Returns:
            Dictionary with the updated deficiency.
        """
        try:
            df = self._require_deficiency(deficiency_id)
            if df.status == "closed":
                raise ToolError("state_error", "Deficiency is already closed")
            if work_order_id is not None:
                wo = self._require_wo(work_order_id)
                if wo.building_id != df.building_id:
                    raise ToolError("validation_error", "work order must belong to the same building")
                df.work_order_id = work_order_id
            df.status = "closed"
            df.resolved_date = self.config.current_date
            if resolution_notes is not None:
                df.resolution_notes = resolution_notes
            return df.model_dump()
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def create_work_order(self, building_id: str, wo_type: str, priority: str,
                          description: str, requester: Optional[str] = None,
                          system_id: Optional[str] = None,
                          device_id: Optional[str] = None,
                          related_deficiency_id: Optional[str] = None,
                          related_inspection_id: Optional[str] = None,
                          contractor: Optional[str] = None,
                          assigned_technician: Optional[str] = None,
                          scheduled_date: Optional[str] = None) -> dict:
        """Create an MRD CMMS work order for fire alarm work.

        Args:
            building_id: Owning building UUID.
            wo_type: Required preventive, corrective, emergency, or predictive.
            priority: Required critical, high, medium, or low.
            description: Required work description.
            requester: Requester or request source.
            system_id: System UUID, nullable.
            device_id: Device UUID, nullable.
            related_deficiency_id: Deficiency UUID, nullable.
            related_inspection_id: Inspection UUID, nullable.
            contractor: Service-contract vendor label.
            assigned_technician: Assigned technician.
            scheduled_date: Scheduled date (ISO date).

        Returns:
            Dictionary with the created work order.
        """
        try:
            self._require_building(building_id)
            if wo_type not in WO_TYPES:
                raise ToolError("validation_error", "wo_type must be preventive, corrective, emergency, or predictive")
            if priority not in WO_PRIORITIES:
                raise ToolError("validation_error", "priority must be critical, high, medium, or low")
            if not isinstance(description, str) or not description.strip():
                raise ToolError("validation_error", "description is required")
            if scheduled_date is not None and not _is_iso_date(scheduled_date):
                raise ToolError("validation_error", "scheduled_date must be a valid ISO date (YYYY-MM-DD)")
            if system_id is not None:
                self._require_system(system_id, building_id)
            if device_id is not None:
                self._require_device(device_id, building_id)
            if related_deficiency_id is not None:
                self._require_deficiency(related_deficiency_id, building_id)
            if related_inspection_id is not None:
                self._require_inspection(related_inspection_id, building_id)
            wo = self._make_wo(
                building_id=building_id,
                wo_type=wo_type,
                priority=priority,
                description=description,
                opened_date=self.config.current_date,
                system_id=system_id,
                device_id=device_id,
                related_deficiency_id=related_deficiency_id,
                related_inspection_id=related_inspection_id,
                requester=requester,
                contractor=contractor,
                assigned_technician=assigned_technician,
                scheduled_date=scheduled_date,
            )
            return wo.model_dump()
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def update_work_order(self, wo_id: str, status: Optional[str] = None,
                          priority: Optional[str] = None,
                          labor_hours: Optional[float] = None,
                          scheduled_date: Optional[str] = None,
                          completed_date: Optional[str] = None,
                          assigned_technician: Optional[str] = None,
                          contractor: Optional[str] = None) -> dict:
        """Advance the work-order lifecycle and auto-close linked deficiencies.

        Args:
            wo_id: Work-order UUID to update.
            status: open, in_progress, on_hold, completed, or cancelled.
            priority: Replacement priority.
            labor_hours: Replacement labor hours.
            scheduled_date: Replacement scheduled date.
            completed_date: Required when transitioning to completed.
            assigned_technician: Replacement technician.
            contractor: Replacement contractor.

        Returns:
            Dictionary with the updated work order.
        """
        try:
            wo = self._require_wo(wo_id)
            if status is not None and status not in WO_STATUSES:
                raise ToolError("validation_error", "status must be open, in_progress, on_hold, completed, or cancelled")
            if priority is not None and priority not in WO_PRIORITIES:
                raise ToolError("validation_error", "priority must be critical, high, medium, or low")
            if labor_hours is not None and (not isinstance(labor_hours, (int, float)) or labor_hours < 0):
                raise ToolError("validation_error", "labor_hours must be a non-negative number")
            if scheduled_date is not None and not _is_iso_date(scheduled_date):
                raise ToolError("validation_error", "scheduled_date must be a valid ISO date (YYYY-MM-DD)")
            if completed_date is not None and not _is_iso_date(completed_date):
                raise ToolError("validation_error", "completed_date must be a valid ISO date (YYYY-MM-DD)")

            target = status if status is not None else wo.status
            if target not in WO_TRANSITIONS.get(wo.status, set()):
                raise ToolError("state_error", f"Cannot transition work order from {wo.status} to {target}")

            if target == "completed":
                if wo.status != "completed" and completed_date is None:
                    raise ToolError("validation_error", "Work order completed requires completed_date")
                wo.status = "completed"
                if completed_date is not None:
                    wo.completed_date = completed_date
                if (wo.related_deficiency_id
                        and wo.related_deficiency_id in self.config.deficiencies):
                    df = self.config.deficiencies[wo.related_deficiency_id]
                    df.status = "closed"
                    df.resolved_date = wo.completed_date
            elif target == "cancelled":
                wo.status = "cancelled"
                wo.completed_date = None
            else:
                wo.status = target

            if priority is not None:
                wo.priority = priority
            if labor_hours is not None:
                wo.labor_hours = labor_hours
            if scheduled_date is not None:
                wo.scheduled_date = scheduled_date
            if completed_date is not None and target != "cancelled":
                wo.completed_date = completed_date
            if assigned_technician is not None:
                wo.assigned_technician = assigned_technician
            if contractor is not None:
                wo.contractor = contractor
            return wo.model_dump()
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def list_work_orders(self, building_id: Optional[str] = None,
                         status: Optional[str] = None,
                         wo_type: Optional[str] = None,
                         priority: Optional[str] = None,
                         from_date: Optional[str] = None,
                         to: Optional[str] = None,
                         limit: int = 20, offset: int = 0) -> dict:
        """List CMMS work orders by building, status, type, priority, or date range.

        Args:
            building_id: Filter by building UUID.
            status: Filter by status.
            wo_type: Filter by work-order type.
            priority: Filter by priority.
            from_date: Earliest opened_date inclusive.
            to: Latest opened_date inclusive.
            limit: Maximum rows (default 20, max 100).
            offset: Pagination offset.

        Returns:
            Dictionary with a "work_orders" list.
        """
        try:
            if building_id is not None:
                self._require_building(building_id)
            if status is not None and status not in WO_STATUSES:
                raise ToolError("validation_error", "Invalid status filter")
            if wo_type is not None and wo_type not in WO_TYPES:
                raise ToolError("validation_error", "Invalid wo_type")
            if priority is not None and priority not in WO_PRIORITIES:
                raise ToolError("validation_error", "Invalid priority")
            if from_date is not None and not _is_iso_date(from_date):
                raise ToolError("validation_error", "from_date must be a valid ISO date (YYYY-MM-DD)")
            if to is not None and not _is_iso_date(to):
                raise ToolError("validation_error", "to must be a valid ISO date (YYYY-MM-DD)")
            results = []
            for w in self.config.work_orders.values():
                if building_id is not None and w.building_id != building_id:
                    continue
                if status is not None and w.status != status:
                    continue
                if wo_type is not None and w.wo_type != wo_type:
                    continue
                if priority is not None and w.priority != priority:
                    continue
                if from_date is not None and w.opened_date < from_date:
                    continue
                if to is not None and w.opened_date > to:
                    continue
                results.append(w.model_dump())
            results.sort(key=lambda x: (x["opened_date"], x["wo_number"]))
            return {"work_orders": self._paginate(results, limit, offset)}
        except ToolError as e:
            return self._err(e.code, e.message)

    @tool
    def get_building_alarm_report(self, building_id: str) -> dict:
        """Produce the current alarm coverage and maintenance-history view.

        Args:
            building_id: Building UUID for the report.

        Returns:
            Dictionary with systems, coverage summary, and compliance summary.
        """
        try:
            b = self._require_building(building_id)
            systems = sorted(
                [s for s in self.config.fire_alarm_systems.values()
                 if s.building_id == building_id],
                key=lambda x: x.id)
            devices = [d for d in self.config.alarm_devices.values()
                       if d.building_id == building_id]
            by_type = {}
            for d in devices:
                by_type[d.device_type] = by_type.get(d.device_type, 0) + 1
            by_type = {k: by_type[k] for k in sorted(by_type)}
            zones = sorted(
                [z for z in self.config.detection_zones.values()
                 if z.building_id == building_id],
                key=lambda x: (
                    self.config.floors.get(x.floor_id).sort_order
                    if self.config.floors.get(x.floor_id) else 0,
                    x.zone_number))
            system_ids = {s.id for s in systems}
            inspections = [i for i in self.config.inspections.values()
                           if i.system_id in system_ids]
            overdue = sorted(
                [i for i in inspections
                 if i.next_due_date and i.next_due_date < self.config.current_date],
                key=lambda x: (x.next_due_date, x.report_number))
            open_defs = sorted(
                [d for d in self.config.deficiencies.values()
                 if d.building_id == building_id and d.status in OPEN_DEF_STATUSES],
                key=lambda x: x.id)
            open_wos = sorted(
                [w for w in self.config.work_orders.values()
                 if w.building_id == building_id and w.status in OPEN_WO_STATUSES],
                key=lambda x: x.wo_number)
            return {
                "building_id": b.id,
                "building_name": b.name,
                "systems": [
                    {
                        "system_name": s.system_name,
                        "panel": f"{s.panel_manufacturer} {s.panel_model} ({s.system_type})",
                        "panel_location": s.panel_location,
                        "monitoring_company": s.monitoring_company,
                        "transmission": s.central_station_transmission,
                        "install_date": s.install_date,
                        "status": s.status,
                        "next_full_functional_test": s.next_full_functional_test,
                    }
                    for s in systems
                ],
                "coverage": {
                    "total_devices": len(devices),
                    "by_type": by_type,
                    "zones": [
                        {
                            "zone_number": z.zone_number,
                            "area": z.area_description,
                            "coverage_status": z.coverage_status,
                            "device_count": z.device_count,
                        }
                        for z in zones
                    ],
                },
                "compliance": {
                    "inspections_overdue": [
                        {
                            "report_number": i.report_number,
                            "activity_type": i.activity_type,
                            "frequency": i.frequency,
                            "next_due_date": i.next_due_date,
                            "scope": i.scope,
                        }
                        for i in overdue
                    ],
                    "open_deficiencies": [
                        {
                            "id": d.id,
                            "severity": d.severity,
                            "code_ref": d.code_ref,
                            "description": d.description,
                            "status": d.status,
                        }
                        for d in open_defs
                    ],
                    "open_work_orders": [
                        {
                            "wo_number": w.wo_number,
                            "wo_type": w.wo_type,
                            "priority": w.priority,
                            "status": w.status,
                            "description": w.description,
                            "contractor": w.contractor,
                        }
                        for w in open_wos
                    ],
                },
            }
        except ToolError as e:
            return self._err(e.code, e.message)


TOOL_CLASS = TravisCountyFMD


"""
GridFlow — Distributed Energy Resource Management (DERM) Platform
===================================================================
Pydantic v2 state schema + environment class with all agent-facing tools.
"""

from typing import Any, Dict, List, Optional, Annotated, Union, Literal

from pydantic import BaseModel, Field, computed_field, model_validator

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Helper: ISO‑8601 parsing (deterministic, no real clock)
# ---------------------------------------------------------------------------
def _parse_iso(dt: str) -> tuple[int, int, int, int, int, int]:
    """Parse 'YYYY-MM-DDTHH:MM:SS[Z]' → (Y, M, D, h, m, s)."""
    ds, ts = dt.replace("Z", "").split("T")
    parts = ds.split("-") + ts.split(":")
    return tuple(int(p) for p in parts)  # type: ignore[return-value]

def _datetime_str(year: int, mon: int, day: int, h: int, m: int, s: int) -> str:
    return f"{year:04d}-{mon:02d}-{day:02d}T{h:02d}:{m:02d}:{s:02d}Z"

def _time_to_minutes(dt: str) -> int:
    y, mo, d, h, mi, s = _parse_iso(dt)
    return (y * 525600 + mo * 43200 + d * 1440 + h * 60 + mi)

def _minutes_from_current(dt: str, cur: str) -> int:
    return _time_to_minutes(dt) - _time_to_minutes(cur)

# ---------------------------------------------------------------------------
# 1  Schema — Pydantic v2 models
# ---------------------------------------------------------------------------

# ------- PeakPeriod (embedded in Tariff) -------
class PeakPeriod(BaseModel):
    days: str = Field(..., description="Day pattern e.g. 'Mon-Fri'")
    start_hour: int = Field(..., ge=0, le=23)
    end_hour: int = Field(..., ge=0, le=23)

# ------- DispatchSlot (embedded in DispatchSchedule) -------
class DispatchSlot(BaseModel):
    start_time: str = Field(..., description="ISO 8601")
    end_time: Optional[str] = Field(None, description="ISO 8601, nullable")
    command: str = Field(..., pattern=r"^(charge|discharge|idle|auto)$")
    power_kw: Optional[float] = Field(None, ge=0)
    target_soc_pct: Optional[float] = Field(None, ge=0, le=100)

# ------- Site -------
class Site(BaseModel):
    site_id: str = Field(..., description="Unique identifier, prefix 'site_'")
    name: str = Field(..., min_length=1, max_length=200, description="Customer-facing site name")
    address: str = Field(..., min_length=1, max_length=500, description="Physical address")
    utility_id: str = Field(..., min_length=1, max_length=100, description="Utility identifier")
    tariff_id: Optional[str] = Field(None, description="FK to Tariff")
    capacity_kw: float = Field(..., ge=1.0, le=10000.0, description="Grid interconnection capacity in kW")
    net_metering_enabled: bool = Field(False, description="Whether net metering credits are active")
    status: str = Field("pending_commissioning", pattern=r"^(active|inactive|pending_commissioning|decommissioned)$")
    timezone: str = Field(..., min_length=1, description="IANA timezone")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")

# ------- EnergyAsset common fields (base for discriminated union) -------
class EnergyAssetBase(BaseModel):
    asset_id: str = Field(..., description="Unique identifier, prefix 'asset_'")
    site_id: str = Field(..., description="FK to Site")
    name: str = Field(..., min_length=1, max_length=200, description="Display name")
    manufacturer: str = Field(..., min_length=1, max_length=100, description="OEM name")
    model: str = Field(..., min_length=1, max_length=100, description="Model number")
    status: str = Field("commissioning", pattern=r"^(online|offline|faulted|maintenance|commissioning)$")
    firmware_version: str = Field("1.0.0", max_length=50)
    last_telemetry_at: Optional[str] = Field(None, description="ISO 8601")
    settings: Dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(..., description="ISO 8601")

class BatteryAsset(EnergyAssetBase):
    type: Literal["battery"] = "battery"
    capacity_kwh: float = Field(..., ge=1.0, le=100000.0)
    usable_capacity_kwh: float = Field(..., ge=1.0, le=100000.0)
    min_soc_pct: float = Field(5.0, ge=0.0, le=20.0)
    max_charge_power_kw: float = Field(..., ge=0.1, le=10000.0)
    max_discharge_power_kw: float = Field(..., ge=0.1, le=10000.0)
    round_trip_efficiency_pct: float = Field(90.0, ge=70.0, le=99.0)
    soc_pct: float = Field(50.0, ge=0.0, le=100.0)
    current_power_kw: float = Field(0.0)
    charge_discharge_cycles: int = Field(0, ge=0, le=999999)

class SolarInverterAsset(EnergyAssetBase):
    type: Literal["solar_inverter"] = "solar_inverter"
    peak_power_kw: float = Field(..., ge=0.1, le=10000.0)
    current_production_kw: float = Field(0.0, ge=0.0)
    daily_yield_kwh: float = Field(0.0, ge=0.0)
    total_yield_kwh: float = Field(0.0, ge=0.0)
    mppt_strings: int = Field(2, ge=1, le=12)
    is_read_only: bool = Field(True)

class EVChargerAsset(EnergyAssetBase):
    type: Literal["ev_charger"] = "ev_charger"
    max_power_kw: float = Field(..., ge=1.0, le=350.0)
    connector_type: str = Field(..., pattern=r"^(J1772|CCS|CHAdeMO|NACS|Type2)$")
    charging_status: str = Field("idle", pattern=r"^(idle|charging|scheduled|complete|faulted)$")
    session_power_kw: float = Field(0.0, ge=0.0)
    session_energy_kwh: float = Field(0.0, ge=0.0)

class HvacAsset(EnergyAssetBase):
    type: Literal["hvac"] = "hvac"
    mode: str = Field("off", pattern=r"^(off|heat|cool|auto|emergency_heat)$")
    setpoint_celsius: float = Field(21.0, ge=10.0, le=35.0)
    ambient_temp_celsius: float = Field(21.0, ge=-10.0, le=55.0)
    outdoor_temp_celsius: Optional[float] = Field(None, ge=-30.0, le=55.0)

EnergyAsset = Annotated[
    Union[BatteryAsset, SolarInverterAsset, EVChargerAsset, HvacAsset],
    Field(discriminator="type"),
]

# ------- Meter -------
class Meter(BaseModel):
    meter_id: str = Field(..., description="Unique identifier, prefix 'meter_'")
    site_id: str = Field(..., description="FK to Site")
    utility_meter_id: Optional[str] = Field(None, max_length=50)
    direction: str = Field("net", pattern=r"^(net|production_only|consumption_only)$")
    interval_minutes: int = Field(15, ge=1)
    status: str = Field("active", pattern=r"^(active|inactive|faulted)$")
    reading: float = Field(0.0)

# ------- MeterReading -------
class MeterReading(BaseModel):
    reading_id: str = Field(..., description="Unique identifier, prefix 'rdg_'")
    meter_id: str = Field(..., description="FK to Meter")
    start_time: str = Field(..., description="ISO 8601")
    end_time: str = Field(..., description="ISO 8601")
    import_kwh: float = Field(..., ge=0.0)
    export_kwh: float = Field(..., ge=0.0)
    quality: str = Field("valid", pattern=r"^(valid|estimated|invalid|substituted)$")

    @computed_field
    @property
    def net_kwh(self) -> float:
        return self.import_kwh - self.export_kwh

# ------- Tariff -------
class Tariff(BaseModel):
    tariff_id: str = Field(..., description="Unique identifier, prefix 'tar_'")
    name: str = Field(..., min_length=1, max_length=200)
    utility_id: str = Field(..., min_length=1, max_length=100)
    customer_class: str = Field("residential", pattern=r"^(residential|commercial|industrial)$")
    currency: str = Field("USD", min_length=3, max_length=3)
    peak_kwh_rate: float = Field(..., ge=0.0)
    off_peak_kwh_rate: float = Field(..., ge=0.0)
    partial_peak_kwh_rate: float = Field(..., ge=0.0)
    peak_periods: List[PeakPeriod] = Field(default_factory=list)
    demand_charge_kw: float = Field(0.0, ge=0.0)
    net_export_rate: float = Field(..., ge=0.0)
    monthly_fee: float = Field(0.0, ge=0.0)
    effective_date: str = Field(..., description="ISO 8601 date")
    expiration_date: Optional[str] = Field(None, description="ISO 8601 date, nullable")

# ------- DemandResponseProgram -------
class DemandResponseProgram(BaseModel):
    program_id: str = Field(..., description="Unique identifier, prefix 'drp_'")
    name: str = Field(..., min_length=1, max_length=200)
    utility_id: str = Field(..., min_length=1, max_length=100)
    program_type: str = Field(..., pattern=r"^(price_based|incentive_based|emergency|capacity_bidding)$")
    status: str = Field("active", pattern=r"^(active|inactive|pending_approval|retired)$")
    min_reduction_kw: float = Field(..., ge=0.0)
    max_events_per_year: int = Field(..., ge=1, le=365)
    max_event_duration_hours: float = Field(..., ge=0.5, le=24.0)
    notification_lead_minutes: int = Field(..., ge=5, le=1440)
    penalty_for_non_compliance: float = Field(..., ge=0.0, le=100.0)
    incentive_rate: float = Field(..., ge=0.0)
    created_at: str = Field(..., description="ISO 8601")

# ------- DREvent -------
class DREvent(BaseModel):
    event_id: str = Field(..., description="Unique identifier, prefix 'dre_'")
    program_id: str = Field(..., description="FK to DemandResponseProgram")
    site_ids: List[str] = Field(..., min_length=1)
    status: str = Field("scheduled", pattern=r"^(scheduled|active|completed|cancelled|expired)$")
    start_time: str = Field(..., description="ISO 8601")
    end_time: str = Field(..., description="ISO 8601")
    target_reduction_kw: float = Field(..., ge=0.0)
    actual_reduction_kw: Optional[float] = Field(None, ge=0.0)
    payload_type: str = Field("LOAD_SHED", pattern=r"^(PRICE|LOAD_SHED|CAPACITY)$")
    payload_value: float = Field(..., description="Price or load value")
    opt_status: str = Field("pending", pattern=r"^(opt_in|opt_out|pending|not_applicable)$")
    created_at: str = Field(..., description="ISO 8601")

# ------- DispatchSchedule -------
class DispatchSchedule(BaseModel):
    schedule_id: str = Field(..., description="Unique identifier, prefix 'sch_'")
    asset_id: str = Field(..., description="FK to BatteryAsset")
    status: str = Field("active", pattern=r"^(active|completed|cancelled|failed)$")
    slots: List[DispatchSlot] = Field(..., min_length=1, max_length=96)
    created_at: str = Field(..., description="ISO 8601")

# ------- DRAction -------
class DRAction(BaseModel):
    action_id: str = Field(..., description="Unique identifier, prefix 'act_'")
    event_id: str = Field(..., description="FK to DREvent")
    asset_id: str = Field(..., description="FK to EnergyAsset")
    command: str = Field(..., description="Device-specific command")
    parameters: Dict[str, Any] = Field(default_factory=dict)
    status: str = Field("pending", pattern=r"^(pending|acknowledged|completed|failed|skipped)$")
    started_at: Optional[str] = Field(None, description="ISO 8601")
    completed_at: Optional[str] = Field(None, description="ISO 8601")

# ------- MeterAlert -------
class MeterAlert(BaseModel):
    alert_id: str = Field(..., description="Unique identifier, prefix 'alert_'")
    site_id: str = Field(..., description="FK to Site")
    asset_type: Optional[str] = Field(None)
    severity: str = Field(..., pattern=r"^(info|warning|critical)$")
    alert_type: str = Field(..., description="Alert category")
    message: str = Field(..., min_length=1, max_length=500)
    value: float = Field(...)
    threshold: float = Field(...)
    acknowledged: bool = Field(False)
    created_at: str = Field(..., description="ISO 8601")
    resolved_at: Optional[str] = Field(None, description="ISO 8601")

# ------- Enrollment record (internal) -------
class EnrollmentRecord(BaseModel):
    site_id: str
    program_id: str
    enrollment_date: str
    status: str = "active"

# ===================================================================
# Main state model
# ===================================================================

class GridFlowState(BaseModel):
    """Complete state of the GridFlow environment."""

    # Counters for auto-generation
    site_counter: int = Field(5, ge=0)  # starts at 5 because 5 pre-populated
    asset_counter: int = Field(10, ge=0)
    meter_counter: int = Field(5, ge=0)
    reading_counter: int = Field(0, ge=0)
    tariff_counter: int = Field(4, ge=0)
    program_counter: int = Field(3, ge=0)
    event_counter: int = Field(1, ge=0)
    schedule_counter: int = Field(0, ge=0)
    action_counter: int = Field(0, ge=0)
    alert_counter: int = Field(0, ge=0)
    enrollment_counter: int = Field(3, ge=0)

    current_time: str = Field("2024-07-15T10:00:00Z", description="Simulation time, ISO 8601")

    # Data stores
    sites: Dict[str, Site] = Field(default_factory=dict)
    assets: Dict[str, EnergyAsset] = Field(default_factory=dict)
    meters: Dict[str, Meter] = Field(default_factory=dict)
    meter_readings: Dict[str, MeterReading] = Field(default_factory=dict)
    tariffs: Dict[str, Tariff] = Field(default_factory=dict)
    dr_programs: Dict[str, DemandResponseProgram] = Field(default_factory=dict)
    dr_events: Dict[str, DREvent] = Field(default_factory=dict)
    dispatch_schedules: Dict[str, DispatchSchedule] = Field(default_factory=dict)
    dr_actions: Dict[str, DRAction] = Field(default_factory=dict)
    alerts: Dict[str, MeterAlert] = Field(default_factory=dict)

    # Enrollments: program_id -> { site_id: enrollment_date }
    enrollments: Dict[str, Dict[str, str]] = Field(default_factory=dict)
    # Event counters per site per program: site_id -> { program_id: count }
    event_counts: Dict[str, Dict[str, int]] = Field(default_factory=dict)
    # Monthly net metering tracking: site_id -> {month: str, import_kwh: float, export_kwh: float}
    monthly_net_metering: Dict[str, Dict[str, float]] = Field(default_factory=dict)

    # Pre-populated data — loaded once via model defaults builder
    # We use model_validator to fill initial data if empty
    _initialized: bool = False

    @model_validator(mode="after")
    def _load_reference_data(self) -> "GridFlowState":
        if self._initialized:
            return self
        if self.sites:
            # Already populated (e.g. from serialisation); skip
            object.__setattr__(self, "_initialized", True)
            return self

        ct = self.current_time  # "2024-07-15T10:00:00Z"
        # --- Tariffs ---
        tariffs = {
            "tar_pge_tou_c": Tariff(
                tariff_id="tar_pge_tou_c", name="PG&E E-TOU-C", utility_id="PGE",
                customer_class="residential", peak_kwh_rate=0.42, off_peak_kwh_rate=0.28,
                partial_peak_kwh_rate=0.32, peak_periods=[PeakPeriod(days="Mon-Fri", start_hour=16, end_hour=21)],
                net_export_rate=0.05, effective_date="2024-01-01", monthly_fee=10.0,
            ),
            "tar_pge_e19": Tariff(
                tariff_id="tar_pge_e19", name="PG&E E-19", utility_id="PGE",
                customer_class="commercial", peak_kwh_rate=0.18, off_peak_kwh_rate=0.12,
                partial_peak_kwh_rate=0.15, peak_periods=[PeakPeriod(days="Mon-Fri", start_hour=12, end_hour=18)],
                demand_charge_kw=15.25, net_export_rate=0.04, effective_date="2024-01-01", monthly_fee=25.0,
            ),
            "tar_sce_tou_8": Tariff(
                tariff_id="tar_sce_tou_8", name="SCE TOU-8", utility_id="SCE",
                customer_class="commercial", peak_kwh_rate=0.20, off_peak_kwh_rate=0.14,
                partial_peak_kwh_rate=0.16, peak_periods=[PeakPeriod(days="Mon-Fri", start_hour=14, end_hour=20)],
                demand_charge_kw=18.50, net_export_rate=0.06, effective_date="2024-01-01", monthly_fee=30.0,
            ),
            "tar_ladwp_r1": Tariff(
                tariff_id="tar_ladwp_r1", name="LADWP R-1", utility_id="LADWP",
                customer_class="residential", peak_kwh_rate=0.15, off_peak_kwh_rate=0.11,
                partial_peak_kwh_rate=0.13, peak_periods=[PeakPeriod(days="Mon-Fri", start_hour=13, end_hour=17)],
                net_export_rate=0.03, effective_date="2024-01-01", monthly_fee=5.0,
            ),
        }
        self.tariffs = tariffs

        # --- Sites ---
        sites = {
            "site_demo_home": Site(
                site_id="site_demo_home", name="Green Home Solar", address="123 Oak St, Sacramento, CA",
                utility_id="PGE", tariff_id="tar_pge_tou_c", capacity_kw=10.0,
                net_metering_enabled=True, status="active", timezone="America/Los_Angeles", created_at="2024-01-15T08:00:00Z",
            ),
            "site_demo_warehouse": Site(
                site_id="site_demo_warehouse", name="Acme Warehouse", address="456 Industrial Blvd, Los Angeles, CA",
                utility_id="SCE", tariff_id="tar_sce_tou_8", capacity_kw=500.0,
                net_metering_enabled=False, status="active", timezone="America/Los_Angeles", created_at="2024-02-01T09:00:00Z",
            ),
            "site_demo_office": Site(
                site_id="site_demo_office", name="Bright Office Park", address="789 Commerce Dr, San Jose, CA",
                utility_id="PGE", tariff_id="tar_pge_e19", capacity_kw=150.0,
                net_metering_enabled=False, status="active", timezone="America/Los_Angeles", created_at="2024-03-10T10:00:00Z",
            ),
            "site_pending": Site(
                site_id="site_pending", name="New Build Solar", address="321 Elm St, Fresno, CA",
                utility_id="PGE", tariff_id=None, capacity_kw=8.0,
                net_metering_enabled=False, status="pending_commissioning", timezone="America/Los_Angeles", created_at="2024-06-01T12:00:00Z",
            ),
            "site_retired": Site(
                site_id="site_retired", name="Old Factory Site", address="555 Industrial Way, Los Angeles, CA",
                utility_id="LADWP", tariff_id=None, capacity_kw=1000.0,
                net_metering_enabled=False, status="decommissioned", timezone="America/Los_Angeles", created_at="2023-01-01T00:00:00Z",
            ),
        }
        self.sites = sites

        # --- Assets ---
        assets: Dict[str, EnergyAsset] = {
            "asset_bat_1": BatteryAsset(
                asset_id="asset_bat_1", site_id="site_demo_home", name="Garage Tesla PW2",
                manufacturer="Tesla", model="Powerwall 2", status="online",
                capacity_kwh=13.5, usable_capacity_kwh=13.5, max_charge_power_kw=5.0,
                max_discharge_power_kw=5.0, soc_pct=75.0, current_power_kw=0.0,
                created_at="2024-01-15T09:00:00Z",
            ),
            "asset_sol_1": SolarInverterAsset(
                asset_id="asset_sol_1", site_id="site_demo_home", name="Roof Array 1",
                manufacturer="Enphase", model="IQ7+", status="online",
                peak_power_kw=5.2, current_production_kw=3.1, daily_yield_kwh=12.4, total_yield_kwh=4520.0,
                created_at="2024-01-15T09:00:00Z",
            ),
            "asset_ev_1": EVChargerAsset(
                asset_id="asset_ev_1", site_id="site_demo_home", name="Driveway Charger",
                manufacturer="ChargePoint", model="CPH50", status="online",
                max_power_kw=7.2, connector_type="J1772",
                created_at="2024-01-20T10:00:00Z",
            ),
            "asset_hvac_1": HvacAsset(
                asset_id="asset_hvac_1", site_id="site_demo_home", name="Upstairs Thermostat",
                manufacturer="Nest", model="Learning T4", status="online",
                mode="cool", setpoint_celsius=22.0, ambient_temp_celsius=24.5, outdoor_temp_celsius=32.0,
                created_at="2024-01-15T09:00:00Z",
            ),
            "asset_bat_2": BatteryAsset(
                asset_id="asset_bat_2", site_id="site_demo_warehouse", name="Battery Bank A",
                manufacturer="LG", model="RESU Prime", status="online",
                capacity_kwh=200.0, usable_capacity_kwh=190.0, max_charge_power_kw=100.0,
                max_discharge_power_kw=100.0, soc_pct=60.0, current_power_kw=0.0,
                created_at="2024-02-01T10:00:00Z",
            ),
            "asset_sol_2": SolarInverterAsset(
                asset_id="asset_sol_2", site_id="site_demo_warehouse", name="Roof Array South",
                manufacturer="SolarEdge", model="SE100K", status="online",
                peak_power_kw=150.0, current_production_kw=85.0, daily_yield_kwh=340.0, total_yield_kwh=52000.0,
                created_at="2024-02-01T10:00:00Z",
            ),
            "asset_sol_3": SolarInverterAsset(
                asset_id="asset_sol_3", site_id="site_demo_warehouse", name="Roof Array North",
                manufacturer="SolarEdge", model="SE66.6K", status="online",
                peak_power_kw=100.0, current_production_kw=40.0, daily_yield_kwh=160.0, total_yield_kwh=24000.0,
                created_at="2024-02-01T10:00:00Z",
            ),
            "asset_ev_2": EVChargerAsset(
                asset_id="asset_ev_2", site_id="site_demo_office", name="Fleet Charger 1",
                manufacturer="Tesla", model="Wall Connector", status="online",
                max_power_kw=11.5, connector_type="NACS",
                created_at="2024-03-10T11:00:00Z",
            ),
            "asset_ev_3": EVChargerAsset(
                asset_id="asset_ev_3", site_id="site_demo_office", name="Fleet Charger 2",
                manufacturer="Tesla", model="Wall Connector", status="online",
                max_power_kw=11.5, connector_type="NACS",
                created_at="2024-03-10T11:00:00Z",
            ),
            "asset_bat_3": BatteryAsset(
                asset_id="asset_bat_3", site_id="site_demo_office", name="Basement UPS",
                manufacturer="Tesla", model="Powerpack", status="online",
                capacity_kwh=27.0, usable_capacity_kwh=25.0, max_charge_power_kw=10.0,
                max_discharge_power_kw=10.0, soc_pct=95.0, current_power_kw=0.0,
                created_at="2024-03-10T11:00:00Z",
            ),
        }
        self.assets = assets

        # --- Meters ---
        meters = {
            "meter_home": Meter(
                meter_id="meter_home", site_id="site_demo_home", utility_meter_id="1000123456",
                direction="net", interval_minutes=15, status="active",
            ),
            "meter_wh": Meter(
                meter_id="meter_wh", site_id="site_demo_warehouse", utility_meter_id="2000789012",
                direction="net", interval_minutes=15, status="active",
            ),
            "meter_off": Meter(
                meter_id="meter_off", site_id="site_demo_office", utility_meter_id="2000345678",
                direction="net", interval_minutes=15, status="active",
            ),
            "meter_new": Meter(
                meter_id="meter_new", site_id="site_pending", utility_meter_id=None,
                direction="net", interval_minutes=15, status="inactive",
            ),
            "meter_old": Meter(
                meter_id="meter_old", site_id="site_retired", utility_meter_id="1000987654",
                direction="production_only", interval_minutes=60, status="inactive",
            ),
        }
        self.meters = meters

        # --- DR Programs ---
        drp_summer = DemandResponseProgram(
            program_id="drp_summer", name="Summer Peak Saver", utility_id="PGE",
            program_type="price_based", min_reduction_kw=3.0, max_events_per_year=15,
            max_event_duration_hours=4.0, notification_lead_minutes=30,
            penalty_for_non_compliance=2.0, incentive_rate=0.50,
            created_at="2024-01-01T00:00:00Z",
        )
        drp_capacity = DemandResponseProgram(
            program_id="drp_capacity", name="Capacity Bidding Program", utility_id="SCE",
            program_type="capacity_bidding", min_reduction_kw=50.0, max_events_per_year=30,
            max_event_duration_hours=6.0, notification_lead_minutes=60,
            penalty_for_non_compliance=5.0, incentive_rate=0.75,
            created_at="2024-01-01T00:00:00Z",
        )
        drp_emergency = DemandResponseProgram(
            program_id="drp_emergency", name="Emergency Load Response", utility_id="PGE",
            program_type="emergency", min_reduction_kw=5.0, max_events_per_year=10,
            max_event_duration_hours=2.0, notification_lead_minutes=15,
            penalty_for_non_compliance=10.0, incentive_rate=1.25,
            created_at="2024-01-01T00:00:00Z",
        )
        self.dr_programs = {
            "drp_summer": drp_summer,
            "drp_capacity": drp_capacity,
            "drp_emergency": drp_emergency,
        }

        # --- Enrollments ---
        three_months_ago = "2024-04-15T10:00:00Z"
        six_months_ago = "2024-01-15T10:00:00Z"
        two_months_ago = "2024-05-15T10:00:00Z"
        self.enrollments = {
            "drp_summer": {
                "site_demo_home": three_months_ago,
                "site_demo_office": two_months_ago,
            },
            "drp_capacity": {
                "site_demo_warehouse": six_months_ago,
            },
        }

        # --- Event counts ---
        self.event_counts = {
            "site_demo_home": {"drp_summer": 2},
            "site_demo_office": {"drp_summer": 1},
            "site_demo_warehouse": {"drp_capacity": 5},
        }

        # --- Pre-created DR Event ---
        # T+45min = 10:45, T+3h45min = 13:45
        dre_upcoming = DREvent(
            event_id="dre_upcoming", program_id="drp_summer",
            site_ids=["site_demo_home", "site_demo_office"],
            status="scheduled",
            start_time="2024-07-15T10:45:00Z",
            end_time="2024-07-15T13:45:00Z",
            target_reduction_kw=5.0,
            payload_type="LOAD_SHED", payload_value=5.0,
            opt_status="pending",
            created_at="2024-07-15T09:00:00Z",
        )
        self.dr_events = {"dre_upcoming": dre_upcoming}

        object.__setattr__(self, "_initialized", True)
        return self


DATABASE_SCHEMA = [
    PeakPeriod, DispatchSlot, Site, EnergyAssetBase,
    BatteryAsset, SolarInverterAsset, EVChargerAsset, HvacAsset,
    Meter, MeterReading, Tariff, DemandResponseProgram, DREvent,
    DispatchSchedule, DRAction, MeterAlert, EnrollmentRecord,
    GridFlowState,
]

# ===================================================================
# 2  Environment class
# ===================================================================

VALID_ASSET_TYPES = {"battery", "solar_inverter", "ev_charger", "hvac"}
VALID_DR_PROGRAM_TYPES = {"price_based", "incentive_based", "emergency", "capacity_bidding"}
BATTERY_COMMANDS = {"charge", "discharge", "idle", "auto"}

# Sentinel to distinguish "not passed" from "explicit None" for tariff_id
_TARIFF_UNCHANGED = "___TARIFF_UNCHANGED___"

# Read-only setting keys per asset type (internal)
READ_ONLY_KEYS: Dict[str, set] = {
    "battery": {"soc_pct", "current_power_kw", "charge_discharge_cycles", "type", "asset_id", "site_id", "created_at", "status", "last_telemetry_at"},
    "solar_inverter": {"current_production_kw", "daily_yield_kwh", "total_yield_kwh", "is_read_only", "type", "asset_id", "site_id", "created_at", "status", "last_telemetry_at"},
    "ev_charger": {"charging_status", "session_power_kw", "session_energy_kwh", "type", "asset_id", "site_id", "created_at", "status", "last_telemetry_at"},
    "hvac": {"ambient_temp_celsius", "outdoor_temp_celsius", "type", "asset_id", "site_id", "created_at", "status", "last_telemetry_at"},
}


class GridFlow:
    """GridFlow — Distributed Energy Resource Management (DERM) Platform.

    All state lives in ``self.config`` (a ``GridFlowState`` instance).
    """

    def __init__(self, config: dict):
        self.config = GridFlowState(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _update_event_statuses(self) -> None:
        """Auto-transition DR events and timeout EV charger sessions."""
        ct = self.config.current_time
        ct_min = _time_to_minutes(ct)
        events_to_update: Dict[str, DREvent] = {}
        for eid, ev in self.config.dr_events.items():
            updated = ev.model_copy()
            start_min = _time_to_minutes(ev.start_time)
            end_min = _time_to_minutes(ev.end_time)
            if ev.status == "scheduled" and ct_min >= start_min and end_min > start_min:
                updated.status = "active"
            if ev.status == "active" and ct_min >= end_min:
                updated.status = "completed"
            if updated.status != ev.status:
                events_to_update[eid] = updated
        for eid, ev in events_to_update.items():
            self.config.dr_events[eid] = ev

        # G46: Auto-stop EV charger sessions after 8 hours of continuous charging
        for aid in list(self.config.assets.keys()):
            asset = self.config.assets[aid]
            if asset.type != "ev_charger":
                continue
            ev = asset  # type: ignore[assignment]
            if ev.charging_status != "charging":
                continue
            session_start = ev.settings.get("session_start_time")
            if session_start is None:
                continue
            elapsed = _minutes_from_current(ct, session_start)
            if elapsed >= 480:
                # Timeout — automatically stop the session and set faulted
                ev.charging_status = "faulted"
                ev.session_power_kw = 0.0
                new_settings = dict(ev.settings)
                new_settings["fault_reason"] = "session_timeout"
                new_settings.pop("session_start_time", None)
                ev.settings = new_settings
                self.config.assets[aid] = ev

    def _next_id(self, prefix: str, counter_attr: str) -> str:
        c = getattr(self.config, counter_attr) + 1
        setattr(self.config, counter_attr, c)
        return f"{prefix}{c}"

    def _get_site(self, site_id: str) -> Site:
        s = self.config.sites.get(site_id)
        if s is None:
            raise ValueError("SiteNotFound")
        return s

    def _get_asset(self, asset_id: str) -> EnergyAsset:
        a = self.config.assets.get(asset_id)
        if a is None:
            raise ValueError("AssetNotFound")
        return a

    def _get_meter(self, meter_id: str) -> Meter:
        m = self.config.meters.get(meter_id)
        if m is None:
            raise ValueError("MeterNotFound")
        return m

    def _get_tariff(self, tariff_id: str) -> Tariff:
        t = self.config.tariffs.get(tariff_id)
        if t is None:
            raise ValueError("TariffNotFound")
        return t

    def _get_program(self, program_id: str) -> DemandResponseProgram:
        p = self.config.dr_programs.get(program_id)
        if p is None:
            raise ValueError("ProgramNotFound")
        return p

    def _get_event(self, event_id: str) -> DREvent:
        e = self.config.dr_events.get(event_id)
        if e is None:
            raise ValueError("EventNotFound")
        return e

    def _has_dispatchable_assets(self, site_id: str) -> bool:
        """Check if a site has dispatchable assets (battery or EV charger)."""
        for a in self.config.assets.values():
            if a.site_id == site_id and a.type in ("battery", "ev_charger"):
                return True
        return False

    def _site_asset_count(self, site_id: str) -> int:
        return sum(1 for a in self.config.assets.values() if a.site_id == site_id)

    def _find_default_tariff(self, utility_id: str, customer_class: str = "residential") -> Optional[str]:
        for tid, t in self.config.tariffs.items():
            if t.utility_id == utility_id and t.customer_class == customer_class:
                return tid
        return None

    def _auto_transition_site_tariff(self, site: Site) -> None:
        """Auto-assign default tariff when transitioning to active."""
        if site.tariff_id is not None:
            return
        default = self._find_default_tariff(site.utility_id)
        if default is not None:
            site.tariff_id = default
            self.config.sites[site.site_id] = site

    def _paginate(self, items: list, page: int, per_page: int) -> dict:
        """Return dict with 'items', 'total', 'page'."""
        total = len(items)
        start = (page - 1) * per_page
        end = start + per_page
        return {"items": items[start:end], "total": total, "page": page}

    def _enabled_site_ids(self, site_id: str) -> list:
        """Return site_ids that are targeted AND enrolled in the event's program."""
        # Used for overlap checks
        return [site_id]

    def _get_asset_type(self, asset: EnergyAsset) -> str:
        return asset.type  # type: ignore[return-value]

    def _asset_as_dict(self, asset: EnergyAsset) -> dict:
        return asset.model_dump()

    def _check_name_uniqueness(self, name: str, exclude_site_id: Optional[str] = None) -> None:
        for sid, s in self.config.sites.items():
            if sid == exclude_site_id:
                continue
            if s.name == name:
                raise ValueError("DuplicateName")

    def _check_tariff_name_uniqueness(self, name: str, utility_id: str, exclude_id: Optional[str] = None) -> None:
        for tid, t in self.config.tariffs.items():
            if tid == exclude_id:
                continue
            if t.name == name and t.utility_id == utility_id:
                raise ValueError("DuplicateTariffName")

    def _count_active_events_for_site(self, site_id: str) -> int:
        count = 0
        for ev in self.config.dr_events.values():
            if site_id in ev.site_ids and ev.status in ("scheduled", "active"):
                count += 1
        return count

    def _count_events_this_year(self, site_id: str, program_id: str) -> int:
        return self.config.event_counts.get(site_id, {}).get(program_id, 0)

    def _increment_event_count(self, site_id: str, program_id: str) -> None:
        if site_id not in self.config.event_counts:
            self.config.event_counts[site_id] = {}
        self.config.event_counts[site_id][program_id] = self.config.event_counts[site_id].get(program_id, 0) + 1

    def _get_asset_site(self, asset: EnergyAsset) -> Site:
        return self._get_site(asset.site_id)

    def _get_active_schedule(self, asset_id: str) -> Optional[DispatchSchedule]:
        for sch in self.config.dispatch_schedules.values():
            if sch.asset_id == asset_id and sch.status == "active":
                return sch
        return None

    def _cancel_schedule(self, schedule_id: str) -> None:
        s = self.config.dispatch_schedules[schedule_id]
        s.status = "cancelled"
        self.config.dispatch_schedules[schedule_id] = s

    def _resolve_ev_charger_timeout(self) -> None:
        """Check and auto-stop EV chargers that have been charging > 8 hours."""
        # Delegate to _update_event_statuses which handles this check.
        self._update_event_statuses()

    def _validate_slots(self, slots: List[dict]) -> List[DispatchSlot]:
        """Validate schedule slots."""
        if len(slots) > 96:
            raise ValueError("TooManySlots")
        parsed: List[DispatchSlot] = []
        for i, s in enumerate(slots):
            cmd = s.get("command", "")
            if cmd not in ("charge", "discharge", "idle", "auto"):
                raise ValueError(f"InvalidSlot: invalid command '{cmd}'")
            if cmd in ("charge", "discharge"):
                # Can't have both charge and discharge in same slot
                pass  # That's per slot, already validated
            try:
                slot = DispatchSlot(**s)
            except Exception as e:
                raise ValueError(f"InvalidSlot: {e}")
            parsed.append(slot)
        # Check no overlapping time periods with conflicting commands
        # A simplified check: ensure no two slots overlap with charge+discharge
        for i in range(len(parsed)):
            for j in range(i + 1, len(parsed)):
                si = parsed[i]
                sj = parsed[j]
                # Check overlap
                si_start = _time_to_minutes(si.start_time)
                si_end = _time_to_minutes(si.end_time) if si.end_time else si_start + 1
                sj_start = _time_to_minutes(sj.start_time)
                sj_end = _time_to_minutes(sj.end_time) if sj.end_time else sj_start + 1
                if si_start < sj_end and sj_start < si_end:
                    # Overlap: check for charge+discharge conflict (G44)
                    commands = {si.command, sj.command}
                    if "charge" in commands and "discharge" in commands:
                        raise ValueError("InvalidSlot: conflicting charge/discharge commands in overlapping slots")
        return parsed

    # ------------------------------------------------------------------
    # Site Management
    # ------------------------------------------------------------------

    @tool
    def create_site(
        self,
        name: str,
        address: str,
        utility_id: str,
        capacity_kw: float,
        timezone: str,
        net_metering_enabled: bool = False,
        tariff_id: Optional[str] = None,
    ) -> dict:
        """Create a new site in 'pending_commissioning' status.

        Args:
            name: Customer-facing site name (1-200 chars, must be unique).
            address: Physical street address (1-500 chars).
            utility_id: Utility company identifier (1-100 chars).
            capacity_kw: Grid interconnection capacity in kW (1.0-10000.0).
            timezone: IANA timezone string (e.g. 'America/Los_Angeles').
            net_metering_enabled: Whether net metering credits are active.
            tariff_id: Initial tariff assignment (nullable).

        Returns:
            The created Site as a dict.
        """
        # Validate name uniqueness (G2)
        self._check_name_uniqueness(name)

        # Validate tariff if provided (G1)
        if tariff_id is not None and tariff_id not in self.config.tariffs:
            raise ValueError("TariffNotFound")

        # Validate capacity (G1 - InvalidCapacity)
        if not (1.0 <= capacity_kw <= 10000.0):
            raise ValueError("InvalidCapacity")

        sid = self._next_id("site_", "site_counter")
        ct = self.config.current_time
        site = Site(
            site_id=sid,
            name=name,
            address=address,
            utility_id=utility_id,
            tariff_id=tariff_id,
            capacity_kw=capacity_kw,
            net_metering_enabled=net_metering_enabled,
            status="pending_commissioning",
            timezone=timezone,
            created_at=ct,
        )
        self.config.sites[sid] = site
        return site.model_dump()

    @tool
    def get_site(self, site_id: str) -> dict:
        """Retrieve full site details with asset summary.

        Args:
            site_id: Unique site identifier.

        Returns:
            Site dict with computed asset summary fields.
        """
        self._update_event_statuses()
        site = self._get_site(site_id)
        result = site.model_dump()
        # Compute asset summary
        asset_types: Dict[str, int] = {}
        total_capacity = 0.0
        for a in self.config.assets.values():
            if a.site_id == site_id:
                t = a.type
                asset_types[t] = asset_types.get(t, 0) + 1
                if t == "battery":
                    total_capacity += a.capacity_kwh  # type: ignore[attr-defined]
                elif t == "solar_inverter":
                    total_capacity += a.peak_power_kw  # type: ignore[attr-defined]
        result["asset_summary"] = {
            "counts": asset_types,
            "total_capacity_kw_or_kwh": total_capacity,
            "total_assets": sum(asset_types.values()),
        }
        return result

    @tool
    def update_site(
        self,
        site_id: str,
        name: Optional[str] = None,
        address: Optional[str] = None,
        utility_id: Optional[str] = None,
        capacity_kw: Optional[float] = None,
        tariff_id: Optional[str] = _TARIFF_UNCHANGED,
        net_metering_enabled: Optional[bool] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Update mutable fields of a site.

        Args:
            site_id: Site to update.
            name: New name (nullable).
            address: New address (nullable).
            utility_id: New utility (nullable).
            capacity_kw: New capacity (nullable).
            tariff_id: New tariff assignment (nullable, null clears).
            net_metering_enabled: New net metering flag (nullable).
            status: New status (nullable, validated against state machine).

        Returns:
            Updated Site dict.
        """
        self._update_event_statuses()
        site = self._get_site(site_id)

        # Terminal state check (G39)
        if site.status == "decommissioned":
            if status is not None and status != "decommissioned":
                raise ValueError("InvalidStateTransition")
            # Can still update other fields
            raise ValueError("InvalidStateTransition")

        # Status transition validation
        if status is not None and status != site.status:
            valid_transitions = {
                "pending_commissioning": {"active", "inactive", "decommissioned"},
                "active": {"inactive", "decommissioned"},
                "inactive": {"active", "decommissioned"},
                "decommissioned": set(),
            }
            allowed = valid_transitions.get(site.status, set())
            if status not in allowed:
                raise ValueError("InvalidStateTransition")

            if status == "active" and self._site_asset_count(site_id) == 0:
                raise ValueError("SiteRequiresAssets")  # G4/G49

            if status == "decommissioned":
                # Check active DREvents (G5)
                for ev in self.config.dr_events.values():
                    if site_id in ev.site_ids and ev.status in ("scheduled", "active"):
                        raise ValueError("SiteHasActiveEvents")
                # Check active DispatchSchedules (G6)
                for sch in self.config.dispatch_schedules.values():
                    if sch.status == "active":
                        a = self.config.assets.get(sch.asset_id)
                        if a is not None and a.site_id == site_id:
                            raise ValueError("SiteHasActiveSchedules")

        # Validate name uniqueness
        if name is not None and name != site.name:
            self._check_name_uniqueness(name, exclude_site_id=site_id)

        # Validate tariff (handle sentinel for "unchanged")
        if tariff_id is not _TARIFF_UNCHANGED:
            if tariff_id is not None and tariff_id not in self.config.tariffs:
                raise ValueError("TariffNotFound")

        # Apply updates
        update_map: Dict[str, Any] = {}
        if name is not None:
            update_map["name"] = name
        if address is not None:
            update_map["address"] = address
        if utility_id is not None:
            update_map["utility_id"] = utility_id
        if capacity_kw is not None:
            if not (1.0 <= capacity_kw <= 10000.0):
                raise ValueError("InvalidCapacity")
            update_map["capacity_kw"] = capacity_kw
        if tariff_id is not _TARIFF_UNCHANGED:
            if tariff_id is not None:
                update_map["tariff_id"] = tariff_id
            else:
                # Explicit None was passed — clear the tariff
                update_map["tariff_id"] = None
        if net_metering_enabled is not None:
            update_map["net_metering_enabled"] = net_metering_enabled
        if status is not None:
            update_map["status"] = status

        updated = site.model_copy(update=update_map)
        self.config.sites[site_id] = updated

        # Auto-assign tariff on transition to active (G33)
        if status == "active" and updated.tariff_id is None:
            self._auto_transition_site_tariff(updated)

        return self.config.sites[site_id].model_dump()

    @tool
    def list_sites(
        self,
        status: Optional[str] = None,
        utility_id: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Paginated list of sites with optional filters.

        Args:
            status: Filter by site status (nullable).
            utility_id: Filter by utility (nullable).
            page: Page number.
            per_page: Items per page.

        Returns:
            Dict with 'items', 'total', 'page'.
        """
        self._update_event_statuses()
        items = list(self.config.sites.values())
        if status is not None:
            items = [s for s in items if s.status == status]
        if utility_id is not None:
            items = [s for s in items if s.utility_id == utility_id]
        items_sorted = sorted(items, key=lambda s: s.site_id)
        return self._paginate([s.model_dump() for s in items_sorted], page, per_page)

    @tool
    def delete_site(self, site_id: str) -> dict:
        """Soft-delete a site (set to 'decommissioned').

        Args:
            site_id: Site to delete.

        Returns:
            {'deleted': true}
        """
        self._update_event_statuses()
        site = self._get_site(site_id)
        if site.status == "decommissioned":
            return {"deleted": True}  # Already decommissioned, idempotent

        # Check active DREvents (G7)
        for ev in self.config.dr_events.values():
            if site_id in ev.site_ids and ev.status in ("scheduled", "active"):
                raise ValueError("SiteHasActiveEvents")
        # Check active DispatchSchedules (G7)
        for sch in self.config.dispatch_schedules.values():
            if sch.status == "active":
                a = self.config.assets.get(sch.asset_id)
                if a is not None and a.site_id == site_id:
                    raise ValueError("SiteHasActiveSchedules")

        site.status = "decommissioned"
        self.config.sites[site_id] = site
        return {"deleted": True}

    # ------------------------------------------------------------------
    # Energy Asset Management
    # ------------------------------------------------------------------

    @tool
    def register_asset(
        self,
        site_id: str,
        type: str,
        name: str,
        manufacturer: str,
        model: str,
        capacity_kwh: Optional[float] = None,
        peak_power_kw: Optional[float] = None,
        max_power_kw: Optional[float] = None,
        connector_type: Optional[str] = None,
        mppt_strings: int = 2,
        min_soc_pct: float = 5.0,
        usable_capacity_kwh: Optional[float] = None,
        max_charge_power_kw: Optional[float] = None,
        max_discharge_power_kw: Optional[float] = None,
    ) -> dict:
        """Register a new energy asset at a site.

        Args:
            site_id: Parent site ID.
            type: Asset type ('battery', 'solar_inverter', 'ev_charger', 'hvac').
            name: Asset display name (1-200 chars).
            manufacturer: OEM name (1-100 chars).
            model: Device model (1-100 chars).
            capacity_kwh: For batteries: total energy capacity in kWh.
            peak_power_kw: For solar_inverters: DC peak power in kW.
            max_power_kw: For EV chargers: max charging power in kW.
            connector_type: For EV chargers: connector standard.
            mppt_strings: For solar: number of MPPT inputs (default 2).
            min_soc_pct: For batteries: min SOC % (default 5.0).
            usable_capacity_kwh: For batteries: usable capacity (defaults to capacity_kwh).
            max_charge_power_kw: For batteries: max charge rate.
            max_discharge_power_kw: For batteries: max discharge rate.

        Returns:
            Created EnergyAsset as dict.
        """
        self._update_event_statuses()
        site = self._get_site(site_id)

        # Site must be active or pending_commissioning (G10)
        if site.status not in ("active", "pending_commissioning"):
            raise ValueError("SiteNotActive")

        # Validate type (G32)
        if type not in VALID_ASSET_TYPES:
            raise ValueError("InvalidAssetType")

        # Max 5 assets per site (G8)
        if self._site_asset_count(site_id) >= 5:
            raise ValueError("MaxAssetsExceeded")

        ct = self.config.current_time
        aid = self._next_id("asset_", "asset_counter")

        if type == "battery":
            if capacity_kwh is None or max_charge_power_kw is None or max_discharge_power_kw is None:
                raise ValueError("MissingRequiredFields: capacity_kwh, max_charge_power_kw, max_discharge_power_kw required")
            usable = usable_capacity_kwh if usable_capacity_kwh is not None else capacity_kwh
            asset = BatteryAsset(
                asset_id=aid, site_id=site_id, name=name, manufacturer=manufacturer, model=model,
                capacity_kwh=capacity_kwh, usable_capacity_kwh=usable,
                min_soc_pct=min_soc_pct, max_charge_power_kw=max_charge_power_kw,
                max_discharge_power_kw=max_discharge_power_kw, soc_pct=50.0, current_power_kw=0.0,
                created_at=ct,
            )
        elif type == "solar_inverter":
            if peak_power_kw is None:
                raise ValueError("MissingRequiredFields: peak_power_kw required")
            asset = SolarInverterAsset(
                asset_id=aid, site_id=site_id, name=name, manufacturer=manufacturer, model=model,
                peak_power_kw=peak_power_kw, mppt_strings=mppt_strings,
                current_production_kw=0.0, daily_yield_kwh=0.0, total_yield_kwh=0.0,
                created_at=ct,
            )
        elif type == "ev_charger":
            if max_power_kw is None or connector_type is None:
                raise ValueError("MissingRequiredFields: max_power_kw, connector_type required")
            if connector_type not in ("J1772", "CCS", "CHAdeMO", "NACS", "Type2"):
                raise ValueError("MissingRequiredFields: invalid connector_type")
            asset = EVChargerAsset(
                asset_id=aid, site_id=site_id, name=name, manufacturer=manufacturer, model=model,
                max_power_kw=max_power_kw, connector_type=connector_type,
                created_at=ct,
            )
        elif type == "hvac":
            asset = HvacAsset(
                asset_id=aid, site_id=site_id, name=name, manufacturer=manufacturer, model=model,
                created_at=ct,
            )
        else:
            raise ValueError("InvalidAssetType")

        self.config.assets[aid] = asset
        return self._asset_as_dict(asset)

    @tool
    def get_asset(self, asset_id: str) -> dict:
        """Return full device state including live telemetry.

        Args:
            asset_id: Asset identifier.

        Returns:
            Type-specific asset dict.
        """
        self._update_event_statuses()
        asset = self._get_asset(asset_id)
        return self._asset_as_dict(asset)

    @tool
    def update_asset_settings(self, asset_id: str, settings: dict) -> dict:
        """Write sparse device settings.

        Args:
            asset_id: Asset to update.
            settings: Dictionary of writable settings to apply.

        Returns:
            Updated EnergyAsset dict.
        """
        self._update_event_statuses()
        asset = self._get_asset(asset_id)
        atype = asset.type
        ro_keys = READ_ONLY_KEYS.get(atype, set())

        # Check for read-only keys
        for k in settings:
            if k in ro_keys:
                raise ValueError(f"ReadOnlySetting: '{k}' is read-only for {atype}")

        # Apply settings to the settings dict
        current_settings = dict(asset.settings)
        current_settings.update(settings)
        # Update the asset - reconstructing
        asset_dict = asset.model_dump()
        asset_dict["settings"] = current_settings

        # Reconstruct the proper type
        if atype == "battery":
            new_asset = BatteryAsset(**asset_dict)
        elif atype == "solar_inverter":
            new_asset = SolarInverterAsset(**asset_dict)
        elif atype == "ev_charger":
            new_asset = EVChargerAsset(**asset_dict)
        elif atype == "hvac":
            new_asset = HvacAsset(**asset_dict)
        else:
            raise ValueError("InvalidAssetType")

        self.config.assets[asset_id] = new_asset
        return self._asset_as_dict(new_asset)

    @tool
    def list_assets(
        self,
        site_id: Optional[str] = None,
        type: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """List assets with optional filters.

        Args:
            site_id: Filter by site (nullable).
            type: Filter by asset type (nullable).
            status: Filter by device status (nullable).
            page: Page number.
            per_page: Items per page.

        Returns:
            Dict with 'items', 'total', 'page'.
        """
        self._update_event_statuses()
        items = list(self.config.assets.values())
        if site_id is not None:
            items = [a for a in items if a.site_id == site_id]
        if type is not None:
            items = [a for a in items if a.type == type]
        if status is not None:
            items = [a for a in items if a.status == status]
        items_sorted = sorted(items, key=lambda a: a.asset_id)
        return self._paginate([self._asset_as_dict(a) for a in items_sorted], page, per_page)

    @tool
    def remove_asset(self, asset_id: str) -> dict:
        """Remove an asset.

        Args:
            asset_id: Asset to remove.

        Returns:
            {'deleted': true}
        """
        self._update_event_statuses()
        asset = self._get_asset(asset_id)

        # Check for active DispatchSchedule on battery (G50)
        if asset.type == "battery":
            active = self._get_active_schedule(asset_id)
            if active is not None:
                raise ValueError("AssetHasActiveSchedule")

        del self.config.assets[asset_id]
        return {"deleted": True}

    # ------------------------------------------------------------------
    # Battery Dispatch
    # ------------------------------------------------------------------

    @tool
    def get_battery_state(self, asset_id: str) -> dict:
        """Return current battery state.

        Args:
            asset_id: Battery asset ID.

        Returns:
            Battery state dict {soc_pct, current_power_kw, capacity_kwh, ...}.
        """
        self._update_event_statuses()
        asset = self._get_asset(asset_id)
        if asset.type != "battery":
            raise ValueError("WrongAssetType")
        bat = asset  # type: ignore  # type is battery
        return {
            "soc_pct": bat.soc_pct,
            "current_power_kw": bat.current_power_kw,
            "capacity_kwh": bat.capacity_kwh,
            "usable_capacity_kwh": bat.usable_capacity_kwh,
            "min_soc_pct": bat.min_soc_pct,
            "max_charge_power_kw": bat.max_charge_power_kw,
            "max_discharge_power_kw": bat.max_discharge_power_kw,
            "charge_discharge_cycles": bat.charge_discharge_cycles,
            "status": bat.status,
        }

    @tool
    def dispatch_battery(
        self,
        asset_id: str,
        command: str,
        power_kw: Optional[float] = None,
        target_soc_pct: Optional[float] = None,
        duration_minutes: Optional[int] = None,
        on_conflict: str = "cancel_and_replace",
    ) -> dict:
        """Send an immediate command to a battery (async; returns action_id).

        Args:
            asset_id: Battery asset ID.
            command: 'charge', 'discharge', 'idle', or 'auto'.
            power_kw: Power rate in kW (null = device max for that direction).
            target_soc_pct: Target SOC % (null = no target).
            duration_minutes: Duration in minutes (null = indefinite).
            on_conflict: Conflict strategy: 'cancel_and_replace', 'queue_after', 'raise'.

        Returns:
            {'action_id': ..., 'status': 'acknowledged'}
        """
        self._update_event_statuses()
        asset = self._get_asset(asset_id)
        if asset.type != "battery":
            raise ValueError("WrongAssetType")

        bat = asset  # type: ignore[assignment]
        # Must be online (G11)
        if bat.status != "online":
            raise ValueError("DeviceOffline")

        if command not in BATTERY_COMMANDS:
            raise ValueError("CommandUnsupported")

        # Validate power against limits (G12)
        if command == "charge":
            max_p = bat.max_charge_power_kw
            if power_kw is not None and power_kw > max_p:
                raise ValueError("InvalidParameter: power exceeds max_charge_power_kw")
            if power_kw is None:
                power_kw = max_p
        elif command == "discharge":
            max_p = bat.max_discharge_power_kw
            if power_kw is not None and power_kw > max_p:
                raise ValueError("InvalidParameter: power exceeds max_discharge_power_kw")
            if power_kw is None:
                power_kw = max_p
        elif command == "idle":
            power_kw = 0.0
        elif command == "auto":
            power_kw = 0.0  # auto ignores power

        # Validate target_soc_pct (G13)
        if command == "discharge" and target_soc_pct is not None and target_soc_pct < bat.min_soc_pct:
            raise ValueError("InvalidParameter: target_soc_pct below min_soc_pct")
        if command == "charge" and target_soc_pct is not None and target_soc_pct > 100.0:
            raise ValueError("InvalidParameter: target_soc_pct above 100")

        # Apply ramp rate (G45)
        current_power = abs(bat.current_power_kw)
        target_power = power_kw if power_kw else 0.0
        max_ramp = max(bat.max_charge_power_kw, bat.max_discharge_power_kw) * 0.5
        if abs(target_power - current_power) > max_ramp:
            # Clamp
            sign = 1 if target_power >= current_power else -1
            target_power = current_power + sign * max_ramp

        # Check for existing pending/acknowledged actions (G14, G36)
        existing: Optional[DRAction] = None
        for act in self.config.dr_actions.values():
            if act.asset_id == asset_id and act.status in ("pending", "acknowledged"):
                existing = act
                break

        if existing is not None:
            if on_conflict == "raise":
                raise ValueError("Conflict")
            elif on_conflict == "queue_after":
                raise ValueError("Conflict")
            # cancel_and_replace: cancel existing
            existing.status = "skipped"
            self.config.dr_actions[existing.action_id] = existing

        # Create action
        aid = self._next_id("act_", "action_counter")
        ct = self.config.current_time
        params: Dict[str, Any] = {}
        if power_kw is not None:
            params["power_kw"] = target_power
        if target_soc_pct is not None:
            params["target_soc_pct"] = target_soc_pct
        if duration_minutes is not None:
            params["duration_minutes"] = duration_minutes

        action = DRAction(
            action_id=aid,
            event_id="direct_dispatch",
            asset_id=asset_id,
            command=command,
            parameters=params,
            status="acknowledged",
            started_at=ct,
        )
        self.config.dr_actions[aid] = action

        # Update battery state
        if command == "charge":
            bat.current_power_kw = -target_power
        elif command == "discharge":
            bat.current_power_kw = target_power
        else:  # idle or auto
            bat.current_power_kw = 0.0

        # Update SOC approximately for deterministic behavior
        if command == "charge" and target_soc_pct is not None:
            bat.soc_pct = min(target_soc_pct, 100.0)
        elif command == "discharge" and target_soc_pct is not None:
            bat.soc_pct = max(target_soc_pct, bat.min_soc_pct)

        self.config.assets[asset_id] = bat
        return {"action_id": aid, "status": "acknowledged"}

    @tool
    def set_battery_schedule(
        self,
        asset_id: str,
        slots: list,
        on_conflict: str = "cancel_and_replace",
    ) -> dict:
        """Set or replace a battery's dispatch schedule.

        Args:
            asset_id: Battery asset ID.
            slots: List of slot dicts with start_time, end_time?, command, power_kw?, target_soc_pct?.
            on_conflict: 'cancel_and_replace' or 'queue_after'.

        Returns:
            DispatchSchedule dict.
        """
        self._update_event_statuses()
        asset = self._get_asset(asset_id)
        if asset.type != "battery":
            raise ValueError("WrongAssetType")

        # Validate slots
        parsed = self._validate_slots(slots)

        # Check existing active schedule (G17)
        existing = self._get_active_schedule(asset_id)
        if existing is not None:
            if on_conflict == "queue_after":
                raise ValueError("Conflict")
            # cancel_and_replace
            self._cancel_schedule(existing.schedule_id)

        # Create schedule
        sid = self._next_id("sch_", "schedule_counter")
        ct = self.config.current_time
        schedule = DispatchSchedule(
            schedule_id=sid,
            asset_id=asset_id,
            status="active",
            slots=parsed,
            created_at=ct,
        )
        self.config.dispatch_schedules[sid] = schedule

        # Check if any slots overlap with DR events (G35) - mark them skipped for now
        # Actually, we handle this during DR event processing
        return schedule.model_dump()

    @tool
    def get_battery_schedule(self, asset_id: str) -> dict:
        """Return the currently active dispatch schedule for a battery.

        Args:
            asset_id: Battery asset ID.

        Returns:
            DispatchSchedule dict, or {} if none active.
        """
        self._update_event_statuses()
        asset = self._get_asset(asset_id)
        if asset.type != "battery":
            raise ValueError("WrongAssetType")

        active = self._get_active_schedule(asset_id)
        if active is None:
            return {}
        return active.model_dump()

    @tool
    def clear_battery_schedule(self, asset_id: str) -> dict:
        """Cancel and remove the current active schedule for a battery.

        Args:
            asset_id: Battery asset ID.

        Returns:
            {'cleared': true}
        """
        self._update_event_statuses()
        asset = self._get_asset(asset_id)
        if asset.type != "battery":
            raise ValueError("WrongAssetType")

        active = self._get_active_schedule(asset_id)
        if active is not None:
            self._cancel_schedule(active.schedule_id)
        return {"cleared": True}

    @tool
    def get_action_status(self, action_id: str) -> dict:
        """Poll the status of an async dispatch action.

        Args:
            action_id: Action identifier.

        Returns:
            Action details dict.
        """
        self._update_event_statuses()
        action = self.config.dr_actions.get(action_id)
        if action is None:
            raise ValueError("ActionNotFound")
        result = action.model_dump()
        if action.status == "failed":
            result["error"] = "Action failed"
        return result

    @tool
    def list_actions(
        self,
        asset_id: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Paginated list of dispatch actions.

        Args:
            asset_id: Filter by asset (nullable).
            status: Filter by action status (nullable).
            page: Page number.
            per_page: Items per page.

        Returns:
            Dict with 'items', 'total', 'page'.
        """
        self._update_event_statuses()
        items = list(self.config.dr_actions.values())
        if asset_id is not None:
            items = [a for a in items if a.asset_id == asset_id]
        if status is not None:
            items = [a for a in items if a.status == status]
        items_sorted = sorted(items, key=lambda a: a.action_id)
        return self._paginate([a.model_dump() for a in items_sorted], page, per_page)

    # ------------------------------------------------------------------
    # Solar Monitoring
    # ------------------------------------------------------------------

    @tool
    def get_solar_state(self, asset_id: str) -> dict:
        """Return current solar production state.

        Args:
            asset_id: Solar inverter asset ID.

        Returns:
            Solar state dict.
        """
        self._update_event_statuses()
        asset = self._get_asset(asset_id)
        if asset.type != "solar_inverter":
            raise ValueError("WrongAssetType")
        sol = asset  # type: ignore[assignment]
        return {
            "current_production_kw": sol.current_production_kw,
            "daily_yield_kwh": sol.daily_yield_kwh,
            "total_yield_kwh": sol.total_yield_kwh,
            "peak_power_kw": sol.peak_power_kw,
        }

    @tool
    def list_solar_assets(self, site_id: Optional[str] = None) -> dict:
        """List all solar inverter assets.

        Args:
            site_id: Filter by site (nullable).

        Returns:
            List of SolarInverterAsset dicts.
        """
        self._update_event_statuses()
        items = [a for a in self.config.assets.values() if a.type == "solar_inverter"]
        if site_id is not None:
            items = [a for a in items if a.site_id == site_id]
        items_sorted = sorted(items, key=lambda a: a.asset_id)
        return {"items": [self._asset_as_dict(a) for a in items_sorted]}

    # ------------------------------------------------------------------
    # EV Charger Control
    # ------------------------------------------------------------------

    @tool
    def get_ev_charger_state(self, asset_id: str) -> dict:
        """Return EV charger state.

        Args:
            asset_id: EV charger asset ID.

        Returns:
            EV charger state dict.
        """
        self._update_event_statuses()
        asset = self._get_asset(asset_id)
        if asset.type != "ev_charger":
            raise ValueError("WrongAssetType")
        ev = asset  # type: ignore[assignment]
        return {
            "charging_status": ev.charging_status,
            "session_power_kw": ev.session_power_kw,
            "session_energy_kwh": ev.session_energy_kwh,
            "connector_type": ev.connector_type,
            "max_power_kw": ev.max_power_kw,
        }

    @tool
    def set_ev_charger(
        self,
        asset_id: str,
        command: str,
        power_kw: Optional[float] = None,
    ) -> dict:
        """Start or stop EV charging.

        Args:
            asset_id: EV charger asset ID.
            command: 'charge' or 'idle'.
            power_kw: Charging power cap (nullable, default to max).

        Returns:
            {'action_id': ..., 'status': 'acknowledged'}
        """
        self._update_event_statuses()
        asset = self._get_asset(asset_id)
        if asset.type != "ev_charger":
            raise ValueError("WrongAssetType")
        if asset.status != "online":
            raise ValueError("DeviceOffline")

        if command not in ("charge", "idle"):
            raise ValueError("InvalidCommand")

        ev = asset  # type: ignore[assignment]

        # G46: Check for session timeout before processing command
        # (auto-stop handled by _update_event_statuses called above;
        #  here we also check so a new 'charge' on a timed-out session works)

        if command == "charge":
            p = power_kw if power_kw is not None else ev.max_power_kw
            if p > ev.max_power_kw:
                raise ValueError("InvalidParameter: power exceeds max")
            ev.charging_status = "charging"
            ev.session_power_kw = p
            ev.session_energy_kwh = 0.0
            # Record session start time for 8-hour timeout tracking
            new_settings = dict(ev.settings)
            new_settings["session_start_time"] = self.config.current_time
            new_settings.pop("fault_reason", None)
            ev.settings = new_settings
        else:  # idle
            ev.charging_status = "idle"
            ev.session_power_kw = 0.0
            # Clear session tracking
            new_settings = dict(ev.settings)
            new_settings.pop("session_start_time", None)
            new_settings.pop("fault_reason", None)
            ev.settings = new_settings

        self.config.assets[asset_id] = ev

        aid = self._next_id("act_", "action_counter")
        ct = self.config.current_time
        params = {"command": command}
        if power_kw is not None:
            params["power_kw"] = power_kw
        action = DRAction(
            action_id=aid,
            event_id="ev_charger_control",
            asset_id=asset_id,
            command=command,
            parameters=params,
            status="acknowledged",
            started_at=ct,
        )
        self.config.dr_actions[aid] = action

        return {"action_id": aid, "status": "acknowledged"}

    # ------------------------------------------------------------------
    # Metering & Energy Data
    # ------------------------------------------------------------------

    @tool
    def get_meter(self, meter_id: str) -> dict:
        """Return meter details and latest reading.

        Args:
            meter_id: Meter identifier.

        Returns:
            Meter dict.
        """
        self._update_event_statuses()
        meter = self._get_meter(meter_id)
        return meter.model_dump()

    @tool
    def list_meters(
        self,
        site_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """List meters with optional filters.

        Args:
            site_id: Filter by site (nullable).
            status: Filter by meter status (nullable).

        Returns:
            Dict with 'items'.
        """
        self._update_event_statuses()
        items = list(self.config.meters.values())
        if site_id is not None:
            items = [m for m in items if m.site_id == site_id]
        if status is not None:
            items = [m for m in items if m.status == status]
        items_sorted = sorted(items, key=lambda m: m.meter_id)
        return {"items": [m.model_dump() for m in items_sorted]}

    @tool
    def get_meter_readings(
        self,
        meter_id: str,
        start_time: str,
        end_time: str,
        granularity_minutes: Optional[int] = None,
    ) -> dict:
        """Return interval reading data for a time range (max 90 days).

        Args:
            meter_id: Meter identifier.
            start_time: Interval start (ISO 8601).
            end_time: Interval end (ISO 8601).
            granularity_minutes: Reading granularity (must match meter interval).

        Returns:
            Dict with 'items' (list of MeterReading), 'total_kwh_import', 'total_kwh_export'.
        """
        self._update_event_statuses()
        meter = self._get_meter(meter_id)

        # Meter must be active (G18)
        if meter.status != "active":
            raise ValueError("MeterNotActive")

        # Validate time range (G20)
        start_min = _time_to_minutes(start_time)
        end_min = _time_to_minutes(end_time)
        if start_min >= end_min:
            raise ValueError("InvalidTimeRange")
        if end_min - start_min > 90 * 24 * 60:
            raise ValueError("InvalidTimeRange")

        # Validate granularity (G19)
        if granularity_minutes is not None and granularity_minutes != meter.interval_minutes:
            raise ValueError("GranularityMismatch")

        # Filter readings for this meter in the time range
        readings = [
            r for r in self.config.meter_readings.values()
            if r.meter_id == meter_id
            and _time_to_minutes(r.start_time) >= start_min
            and _time_to_minutes(r.end_time) <= end_min
        ]
        readings_sorted = sorted(readings, key=lambda r: r.start_time)

        total_import = sum(r.import_kwh for r in readings_sorted)
        total_export = sum(r.export_kwh for r in readings_sorted)

        return {
            "items": [r.model_dump() for r in readings_sorted],
            "total_kwh_import": total_import,
            "total_kwh_export": total_export,
        }

    @tool
    def get_site_energy_summary(self, site_id: str, date: str) -> dict:
        """Daily energy summary for a site.

        Args:
            site_id: Site ID.
            date: Date in YYYY-MM-DD format.

        Returns:
            EnergySummary dict with totals, peaks, estimated_cost.
        """
        self._update_event_statuses()
        site = self._get_site(site_id)

        # Find meters for this site
        site_meters = [m for m in self.config.meters.values() if m.site_id == site_id and m.status == "active"]

        # Get readings for the date
        date_start = f"{date}T00:00:00Z"
        date_end = f"{date}T23:59:59Z"
        ds_min = _time_to_minutes(date_start)
        de_min = _time_to_minutes(date_end)

        readings = [
            r for r in self.config.meter_readings.values()
            if r.meter_id in {m.meter_id for m in site_meters}
            and _time_to_minutes(r.start_time) >= ds_min
            and _time_to_minutes(r.end_time) <= de_min
        ]

        total_import = sum(r.import_kwh for r in readings)
        total_export = sum(r.export_kwh for r in readings)
        net_kwh = total_import - total_export

        # Peak import/export (max power in any interval, converted to kW assuming 1hr rate)
        peak_import = max((r.import_kwh for r in readings), default=0.0)
        peak_export = max((r.export_kwh for r in readings), default=0.0)

        # Estimated cost
        estimated_cost: Optional[float] = None
        no_tariff_warning = None
        if site.tariff_id is not None:
            tariff = self.config.tariffs.get(site.tariff_id)
            if tariff is not None:
                # Simple estimate: use weighted rates
                # Find peak/off-peak split - simplified
                peak_hours = 0
                for p in tariff.peak_periods:
                    peak_hours += max(0, p.end_hour - p.start_hour)
                if peak_hours > 0:
                    peak_ratio = min(1.0, peak_hours / 24.0)
                else:
                    peak_ratio = 0.0
                off_peak_ratio = 1.0 - peak_ratio
                # Net metering cap (G34): if cumulative monthly export > 110% of import,
                # excess export credits paid at 50% of net_export_rate
                net_export_credits = total_export * tariff.net_export_rate
                if site.net_metering_enabled and tariff.net_export_rate > 0:
                    month_key = date[:7]
                    if site_id not in self.config.monthly_net_metering:
                        self.config.monthly_net_metering[site_id] = {"import": 0.0, "export": 0.0}
                    mnm = self.config.monthly_net_metering[site_id]
                    cum_import = mnm["import"] + total_import
                    cum_export = mnm["export"] + total_export
                    if cum_export > cum_import * 1.1 and total_export > 0:
                        daily_excess_ratio = max(0, (cum_export - cum_import * 1.1) / max(1, cum_export))
                        capped_part = total_export * (1 - daily_excess_ratio)
                        excess_part = total_export * daily_excess_ratio
                        net_export_credits = capped_part * tariff.net_export_rate + excess_part * tariff.net_export_rate * 0.5
                    mnm["import"] = cum_import
                    mnm["export"] = cum_export
                    self.config.monthly_net_metering[site_id] = mnm
                energy_cost = (
                    total_import * (peak_ratio * tariff.peak_kwh_rate + off_peak_ratio * tariff.off_peak_kwh_rate)
                    - net_export_credits
                )
                demand_cost = tariff.demand_charge_kw * peak_import
                monthly_fee_prorated = tariff.monthly_fee / 30.0
                estimated_cost = round(energy_cost + demand_cost + monthly_fee_prorated, 4)
            else:
                no_tariff_warning = "NoTariffAssigned"
        else:
            no_tariff_warning = "NoTariffAssigned"

        result: Dict[str, Any] = {
            "site_id": site_id,
            "date": date,
            "total_import_kwh": total_import,
            "total_export_kwh": total_export,
            "net_kwh": net_kwh,
            "peak_import_kw": peak_import,
            "peak_export_kw": peak_export,
        }
        if estimated_cost is not None:
            result["estimated_cost"] = estimated_cost
        else:
            result["estimated_cost"] = None
        if no_tariff_warning:
            result["warning"] = no_tariff_warning

        return result

    @tool
    def get_live_site_flow(self, site_id: str) -> dict:
        """Real-time snapshot of site energy flow.

        Args:
            site_id: Site ID.

        Returns:
            SiteFlow dict with grid_import_kw, grid_export_kw, solar_production_kw,
            battery_power_kw, consumption_kw, net_load_kw.
        """
        self._update_event_statuses()
        self._get_site(site_id)  # validate site exists

        solar_production = 0.0
        battery_power = 0.0
        ev_power = 0.0
        hvac_power = 0.0  # estimated

        for a in self.config.assets.values():
            if a.site_id != site_id:
                continue
            if a.type == "solar_inverter":
                solar_production += a.current_production_kw  # type: ignore[attr-defined]
            elif a.type == "battery":
                battery_power += a.current_power_kw  # type: ignore[attr-defined]
            elif a.type == "ev_charger":
                if a.charging_status == "charging":  # type: ignore[attr-defined]
                    ev_power += a.session_power_kw  # type: ignore[attr-defined]

        # Get meter reading
        meter_reading = 0.0
        for m in self.config.meters.values():
            if m.site_id == site_id and m.status == "active":
                meter_reading = m.reading
                break

        # net_load_kw = grid_import - grid_export
        # If meter reading is positive = import, negative = export
        grid_import = meter_reading if meter_reading > 0 else 0.0
        grid_export = -meter_reading if meter_reading < 0 else 0.0

        # consumption = solar_production + grid_import - battery_power(discharge=positive) - ev_power
        # battery_power positive = discharge (supplying load)
        net_load = meter_reading  # grid net
        # consumption = solar + grid_import - (battery discharge) - ev_power
        consumption = max(0, solar_production + grid_import - max(0, battery_power) - ev_power)

        return {
            "site_id": site_id,
            "grid_import_kw": grid_import,
            "grid_export_kw": grid_export,
            "solar_production_kw": solar_production,
            "battery_power_kw": battery_power,
            "ev_charger_power_kw": ev_power,
            "consumption_kw": consumption,
            "net_load_kw": net_load,
        }

    # ------------------------------------------------------------------
    # Demand Response
    # ------------------------------------------------------------------

    @tool
    def create_dr_program(
        self,
        name: str,
        utility_id: str,
        program_type: str,
        min_reduction_kw: float,
        max_events_per_year: int,
        max_event_duration_hours: float,
        notification_lead_minutes: int,
        penalty_for_non_compliance: float,
        incentive_rate: float,
    ) -> dict:
        """Create a new DR program.

        Args:
            name: Program name (1-200 chars).
            utility_id: Operating utility.
            program_type: One of 'price_based','incentive_based','emergency','capacity_bidding'.
            min_reduction_kw: Min load reduction required per event.
            max_events_per_year: Max events per site per year (1-365).
            max_event_duration_hours: Max event duration (0.5-24.0).
            notification_lead_minutes: Min advance notice (5-1440).
            penalty_for_non_compliance: Penalty per kWh shortfall (0-100).
            incentive_rate: Incentive per kWh reduced.

        Returns:
            DemandResponseProgram dict.
        """
        if program_type not in VALID_DR_PROGRAM_TYPES:
            raise ValueError("InvalidProgramType")
        if not (1 <= max_events_per_year <= 365):
            raise ValueError("InvalidParameters: max_events_per_year out of range")
        if not (0.5 <= max_event_duration_hours <= 24.0):
            raise ValueError("InvalidParameters: max_event_duration_hours out of range")
        if not (5 <= notification_lead_minutes <= 1440):
            raise ValueError("InvalidParameters: notification_lead_minutes out of range")
        if not (0.0 <= penalty_for_non_compliance <= 100.0):
            raise ValueError("InvalidParameters: penalty_for_non_compliance out of range")

        pid = self._next_id("drp_", "program_counter")
        ct = self.config.current_time
        program = DemandResponseProgram(
            program_id=pid,
            name=name,
            utility_id=utility_id,
            program_type=program_type,
            min_reduction_kw=min_reduction_kw,
            max_events_per_year=max_events_per_year,
            max_event_duration_hours=max_event_duration_hours,
            notification_lead_minutes=notification_lead_minutes,
            penalty_for_non_compliance=penalty_for_non_compliance,
            incentive_rate=incentive_rate,
            created_at=ct,
        )
        self.config.dr_programs[pid] = program
        return program.model_dump()

    @tool
    def list_dr_programs(
        self,
        utility_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """List available DR programs.

        Args:
            utility_id: Filter by utility (nullable).
            status: Filter by status (nullable).

        Returns:
            Dict with 'items'.
        """
        self._update_event_statuses()
        items = list(self.config.dr_programs.values())
        if utility_id is not None:
            items = [p for p in items if p.utility_id == utility_id]
        if status is not None:
            items = [p for p in items if p.status == status]
        items_sorted = sorted(items, key=lambda p: p.program_id)
        return {"items": [p.model_dump() for p in items_sorted]}

    @tool
    def get_dr_program(self, program_id: str) -> dict:
        """Get full DR program details.

        Args:
            program_id: Program ID.

        Returns:
            DemandResponseProgram dict.
        """
        self._update_event_statuses()
        program = self._get_program(program_id)
        return program.model_dump()

    @tool
    def enroll_site_in_program(self, site_id: str, program_id: str) -> dict:
        """Enroll a site in a DR program.

        Args:
            site_id: Site to enroll.
            program_id: Program to enroll in.

        Returns:
            {'enrollment_id': ..., 'status': 'active'}
        """
        self._update_event_statuses()
        site = self._get_site(site_id)
        program = self._get_program(program_id)

        # Site must be active
        if site.status != "active":
            raise ValueError("SiteNotFound")

        # Program must not be retired (G40)
        if program.status == "retired":
            raise ValueError("ProgramRetired")

        # Check already enrolled
        enrollments = self.config.enrollments.get(program_id, {})
        if site_id in enrollments:
            raise ValueError("AlreadyEnrolled")

        # Check capacity (min_reduction_kw)
        dispatchable_capacity = 0.0
        for a in self.config.assets.values():
            if a.site_id == site_id:
                if a.type == "battery":
                    dispatchable_capacity += a.max_discharge_power_kw  # type: ignore[attr-defined]
                elif a.type == "ev_charger":
                    dispatchable_capacity += a.max_power_kw  # type: ignore[attr-defined]
        if dispatchable_capacity < program.min_reduction_kw:
            raise ValueError("SiteInsufficientCapacity")

        # Check solar-only (G41)
        if not self._has_dispatchable_assets(site_id):
            raise ValueError("SolarOnlySite")

        # Check max programs per site (G42)
        enrolled_count = sum(1 for p_id, sites in self.config.enrollments.items() if site_id in sites)
        if enrolled_count >= 10:
            raise ValueError("MaxProgramsPerSite")

        # Create enrollment
        ct = self.config.current_time
        if program_id not in self.config.enrollments:
            self.config.enrollments[program_id] = {}
        self.config.enrollments[program_id][site_id] = ct

        eid = self._next_id("enr_", "enrollment_counter")
        return {"enrollment_id": eid, "status": "active"}

    @tool
    def unenroll_site_from_program(self, site_id: str, program_id: str) -> dict:
        """Remove a site's enrollment from a DR program.

        Args:
            site_id: Site to unenroll.
            program_id: Program to unenroll from.

        Returns:
            {'unenrolled': true}
        """
        self._update_event_statuses()
        enrollments = self.config.enrollments.get(program_id, {})
        if site_id not in enrollments:
            raise ValueError("NotEnrolled")

        # Check for active events (G51)
        for ev in self.config.dr_events.values():
            if ev.program_id == program_id and site_id in ev.site_ids and ev.status in ("scheduled", "active"):
                raise ValueError("SiteHasActiveEvents")

        del enrollments[site_id]
        return {"unenrolled": True}

    @tool
    def list_enrolled_sites(self, program_id: str) -> dict:
        """List sites enrolled in a program.

        Args:
            program_id: Program ID.

        Returns:
            Dict with 'items' list of {site_id, enrollment_date, status}.
        """
        self._get_program(program_id)  # validates program exists
        enrollments = self.config.enrollments.get(program_id, {})
        items = [
            {"site_id": sid, "enrollment_date": date, "status": "active"}
            for sid, date in enrollments.items()
        ]
        items_sorted = sorted(items, key=lambda x: x["site_id"])
        return {"items": items_sorted}

    @tool
    def create_dr_event(
        self,
        program_id: str,
        site_ids: list,
        start_time: str,
        end_time: str,
        target_reduction_kw: float,
        payload_type: str = "LOAD_SHED",
        payload_value: Optional[float] = None,
    ) -> dict:
        """Create a DR event targeting enrolled sites.

        Args:
            program_id: Parent program ID.
            site_ids: List of site IDs to target.
            start_time: Event start (ISO 8601).
            end_time: Event end (ISO 8601).
            target_reduction_kw: Load reduction target per site.
            payload_type: 'PRICE', 'LOAD_SHED', or 'CAPACITY'.
            payload_value: Price or load value.

        Returns:
            DREvent dict.
        """
        self._update_event_statuses()
        program = self._get_program(program_id)

        if program.status != "active":
            raise ValueError("ProgramNotFound")

        if payload_type not in ("PRICE", "LOAD_SHED", "CAPACITY"):
            raise ValueError("InvalidTimeRange")

        if payload_value is None:
            payload_value = target_reduction_kw

        ct = self.config.current_time
        ct_min = _time_to_minutes(ct)
        start_min = _time_to_minutes(start_time)
        end_min = _time_to_minutes(end_time)

        # Validate times (G22, G23)
        if start_min >= end_min:
            raise ValueError("InvalidTimeRange")

        # Lead time check (G22)
        lead_minutes = (start_min - ct_min)
        if lead_minutes < program.notification_lead_minutes:
            raise ValueError("LeadTimeTooShort")

        # Duration check (G23)
        duration_hours = (end_min - start_min) / 60.0
        if duration_hours > program.max_event_duration_hours:
            raise ValueError("DurationExceedsMax")

        # Validate all sites enrolled (G24)
        enrollments = self.config.enrollments.get(program_id, {})
        unenrolled = [sid for sid in site_ids if sid not in enrollments]
        if unenrolled:
            raise ValueError(f"SiteNotEnrolled: {unenrolled}")

        # Check max events per year (G25)
        for sid in site_ids:
            count = self._count_events_this_year(sid, program_id)
            if count >= program.max_events_per_year:
                raise ValueError(f"EventsPerYearExceeded for site {sid}")

        # Check concurrent events limit (G43) - max 3
        for sid in site_ids:
            concurrent = 0
            for ev in self.config.dr_events.values():
                if sid not in ev.site_ids:
                    continue
                if ev.status not in ("scheduled", "active"):
                    continue
                ev_s = _time_to_minutes(ev.start_time)
                ev_e = _time_to_minutes(ev.end_time)
                # Check overlap
                if start_min < ev_e and ev_s < end_min:
                    concurrent += 1
            if concurrent >= 3:
                raise ValueError(f"Too many concurrent events for site {sid}")

        # Check dispatchable assets (G41)
        for sid in site_ids:
            if not self._has_dispatchable_assets(sid):
                raise ValueError(f"SolarOnlySite: {sid}")

        # Create event
        eid = self._next_id("dre_", "event_counter")
        event = DREvent(
            event_id=eid,
            program_id=program_id,
            site_ids=sorted(site_ids),
            status="scheduled",
            start_time=start_time,
            end_time=end_time,
            target_reduction_kw=target_reduction_kw,
            payload_type=payload_type,
            payload_value=payload_value,
            opt_status="pending",
            created_at=ct,
        )
        self.config.dr_events[eid] = event

        # Increment event counts
        for sid in site_ids:
            self._increment_event_count(sid, program_id)

        # G35: Mark overlapping dispatch schedule slots as skipped when DR event takes priority
        for sch_id, sch in list(self.config.dispatch_schedules.items()):
            if sch.status != "active":
                continue
            asset = self.config.assets.get(sch.asset_id)
            if asset is None or asset.site_id not in site_ids:
                continue
            new_slots = []
            modified = False
            for slot in sch.slots:
                slot_start = _time_to_minutes(slot.start_time)
                slot_end = _time_to_minutes(slot.end_time) if slot.end_time else slot_start + 15
                if slot_start < end_min and start_min < slot_end and slot.command == "discharge":
                    # DR event takes priority — mark as idle
                    new_slots.append(DispatchSlot(
                        start_time=slot.start_time,
                        end_time=slot.end_time,
                        command="idle",
                        power_kw=0.0,
                        target_soc_pct=slot.target_soc_pct,
                    ))
                    modified = True
                else:
                    new_slots.append(slot)
            if modified:
                self.config.dispatch_schedules[sch_id] = sch.model_copy(update={"slots": new_slots})
        return event.model_dump()

    @tool
    def get_dr_event(self, event_id: str) -> dict:
        """Get DR event details.

        Args:
            event_id: Event ID.

        Returns:
            DREvent dict.
        """
        self._update_event_statuses()
        event = self._get_event(event_id)
        return event.model_dump()

    @tool
    def list_dr_events(
        self,
        program_id: Optional[str] = None,
        site_id: Optional[str] = None,
        status: Optional[str] = None,
        from_time: Optional[str] = None,
        to_time: Optional[str] = None,
    ) -> dict:
        """List DR events with filters.

        Args:
            program_id: Filter by program (nullable).
            site_id: Filter by site (nullable).
            status: Filter by status (nullable).
            from_time: Start of time range (nullable).
            to_time: End of time range (nullable).

        Returns:
            Dict with 'items'.
        """
        self._update_event_statuses()
        items = list(self.config.dr_events.values())
        if program_id is not None:
            items = [e for e in items if e.program_id == program_id]
        if site_id is not None:
            items = [e for e in items if site_id in e.site_ids]
        if status is not None:
            items = [e for e in items if e.status == status]
        if from_time is not None:
            f_min = _time_to_minutes(from_time)
            items = [e for e in items if _time_to_minutes(e.start_time) >= f_min]
        if to_time is not None:
            t_min = _time_to_minutes(to_time)
            items = [e for e in items if _time_to_minutes(e.end_time) <= t_min]
        items_sorted = sorted(items, key=lambda e: e.created_at)
        return {"items": [e.model_dump() for e in items_sorted]}

    @tool
    def opt_site_in_event(self, event_id: str, site_id: str) -> dict:
        """Site voluntarily opts into a DR event.

        Args:
            event_id: Event ID.
            site_id: Site ID.

        Returns:
            {'opt_status': 'opt_in'}
        """
        self._update_event_statuses()
        event = self._get_event(event_id)

        if event.status != "scheduled":
            raise ValueError("EventNotSchedulable")  # G26

        if site_id not in event.site_ids:
            raise ValueError("SiteNotEnrolled")

        # Check enrollment
        enrollments = self.config.enrollments.get(event.program_id, {})
        if site_id not in enrollments:
            raise ValueError("SiteNotEnrolled")

        event.opt_status = "opt_in"
        self.config.dr_events[event_id] = event
        return {"opt_status": "opt_in"}

    @tool
    def opt_site_out_event(self, event_id: str, site_id: str) -> dict:
        """Site opts out of a DR event.

        Args:
            event_id: Event ID.
            site_id: Site ID.

        Returns:
            {'opt_status': 'opt_out'}
        """
        self._update_event_statuses()
        event = self._get_event(event_id)

        if site_id not in event.site_ids:
            raise ValueError("SiteNotEnrolled")

        # Check enrollment
        enrollments = self.config.enrollments.get(event.program_id, {})
        if site_id not in enrollments:
            raise ValueError("SiteNotEnrolled")

        event.opt_status = "opt_out"
        self.config.dr_events[event_id] = event
        return {"opt_status": "opt_out"}

    @tool
    def cancel_dr_event(self, event_id: str) -> dict:
        """Cancel a DR event.

        Args:
            event_id: Event ID.

        Returns:
            DREvent dict with status='cancelled'.
        """
        self._update_event_statuses()
        event = self._get_event(event_id)

        if event.status != "scheduled":
            raise ValueError("EventNotSchedulable")  # G27

        event.status = "cancelled"
        self.config.dr_events[event_id] = event
        return event.model_dump()

    @tool
    def report_event_results(self, event_id: str) -> dict:
        """Calculate DR event results per site.

        Args:
            event_id: Event ID.

        Returns:
            Dict with 'site_results' list.
        """
        self._update_event_statuses()
        event = self._get_event(event_id)

        if event.status not in ("active", "completed"):
            raise ValueError("EventNotStarted")  # G28

        program = self._get_program(event.program_id)
        site_results = []

        for sid in event.site_ids:
            site = self.config.sites.get(sid)
            if site is None:
                continue

            # Find meter for this site
            meter = None
            for m in self.config.meters.values():
                if m.site_id == sid and m.status == "active":
                    meter = m
                    break

            if meter is None:
                site_results.append({
                    "site_id": sid,
                    "baseline_kw": 0.0,
                    "actual_kw": 0.0,
                    "reduction_kw": 0.0,
                    "target_kw": event.target_reduction_kw,
                    "compliance_pct": 0.0,
                    "error": "No active meter",
                })
                continue

            # Get meter readings during event window
            ev_start_min = _time_to_minutes(event.start_time)
            ev_end_min = _time_to_minutes(event.end_time)
            ev_duration = ev_end_min - ev_start_min

            readings = [
                r for r in self.config.meter_readings.values()
                if r.meter_id == meter.meter_id
                and _time_to_minutes(r.start_time) >= ev_start_min
                and _time_to_minutes(r.end_time) <= ev_end_min
            ]

            # Check data coverage (G29) - at least 80% of duration
            covered_minutes = sum(
                _time_to_minutes(r.end_time) - _time_to_minutes(r.start_time)
                for r in readings
            )
            if covered_minutes < ev_duration * 0.8:
                site_results.append({
                    "site_id": sid,
                    "error": "InsufficientMeterData",
                })
                continue

            # Baseline: average consumption during same time-of-day on non-event days
            # Simplified: use average of available readings' import as baseline
            if readings:
                actual_import = sum(r.import_kwh for r in readings)
                actual_export = sum(r.export_kwh for r in readings)
                actual_net = actual_import - actual_export
                # Baseline estimate: assume normal consumption = import (simplified)
                baseline_load = actual_import / max(1, len(readings)) * (ev_duration / 15.0)  # rough
            else:
                baseline_load = 0.0

            actual_kw = actual_import / max(1, ev_duration / 60.0) if ev_duration > 0 else 0.0
            baseline_kw = baseline_load / max(1, ev_duration / 60.0) if ev_duration > 0 else 0.0
            reduction_kw = max(0, baseline_kw - actual_kw)
            compliance_pct = (reduction_kw / event.target_reduction_kw * 100) if event.target_reduction_kw > 0 else 0

            penalty_amount = None
            if compliance_pct < 80:
                shortfall_kw = event.target_reduction_kw - reduction_kw
                duration_hours = ev_duration / 60.0
                penalty_amount = program.penalty_for_non_compliance * shortfall_kw * duration_hours

            site_results.append({
                "site_id": sid,
                "baseline_kw": round(baseline_kw, 4),
                "actual_kw": round(actual_kw, 4),
                "reduction_kw": round(reduction_kw, 4),
                "target_kw": event.target_reduction_kw,
                "compliance_pct": round(compliance_pct, 2),
            })
            if penalty_amount is not None:
                site_results[-1]["penalty_amount"] = round(penalty_amount, 4)

        # Update event with aggregated actual reduction
        total_actual = sum(r.get("reduction_kw", 0) for r in site_results if "reduction_kw" in r)
        event.actual_reduction_kw = total_actual
        self.config.dr_events[event_id] = event

        return {"site_results": site_results}

    # ------------------------------------------------------------------
    # Tariff Management
    # ------------------------------------------------------------------

    @tool
    def create_tariff(
        self,
        name: str,
        utility_id: str,
        customer_class: str = "residential",
        peak_kwh_rate: float = 0.0,
        off_peak_kwh_rate: float = 0.0,
        partial_peak_kwh_rate: float = 0.0,
        peak_periods: Optional[list] = None,
        demand_charge_kw: float = 0.0,
        net_export_rate: float = 0.0,
        monthly_fee: float = 0.0,
        effective_date: str = "",
        expiration_date: Optional[str] = None,
    ) -> dict:
        """Create a new tariff.

        Args:
            name: Tariff name (unique per utility).
            utility_id: Issuing utility.
            customer_class: 'residential', 'commercial', or 'industrial'.
            peak_kwh_rate: Peak period kWh rate.
            off_peak_kwh_rate: Off-peak kWh rate.
            partial_peak_kwh_rate: Partial-peak kWh rate.
            peak_periods: List of period dicts.
            demand_charge_kw: Demand charge per kW.
            net_export_rate: Export rate.
            monthly_fee: Monthly service fee.
            effective_date: Start date (ISO 8601).
            expiration_date: End date (nullable).

        Returns:
            Tariff dict.
        """
        if customer_class not in ("residential", "commercial", "industrial"):
            raise ValueError("InvalidPeakPeriods")

        # Check name uniqueness per utility (G37)
        self._check_tariff_name_uniqueness(name, utility_id)

        # Validate dates (G38)
        if expiration_date is not None:
            eff = _parse_iso(effective_date + "T00:00:00Z")
            exp = _parse_iso(expiration_date + "T00:00:00Z")
            if eff > exp:
                raise ValueError("InvalidDateRange")

        # Validate peak periods
        parsed_periods: List[PeakPeriod] = []
        if peak_periods:
            for pp in peak_periods:
                try:
                    parsed = PeakPeriod(**pp)
                except Exception as e:
                    raise ValueError(f"InvalidPeakPeriods: {e}")
                parsed_periods.append(parsed)

        tid = self._next_id("tar_", "tariff_counter")
        tariff = Tariff(
            tariff_id=tid,
            name=name,
            utility_id=utility_id,
            customer_class=customer_class,
            peak_kwh_rate=peak_kwh_rate,
            off_peak_kwh_rate=off_peak_kwh_rate,
            partial_peak_kwh_rate=partial_peak_kwh_rate,
            peak_periods=parsed_periods,
            demand_charge_kw=demand_charge_kw,
            net_export_rate=net_export_rate,
            monthly_fee=monthly_fee,
            effective_date=effective_date,
            expiration_date=expiration_date,
        )
        self.config.tariffs[tid] = tariff
        return tariff.model_dump()

    @tool
    def get_tariff(self, tariff_id: str) -> dict:
        """Get tariff details.

        Args:
            tariff_id: Tariff ID.

        Returns:
            Tariff dict.
        """
        tariff = self._get_tariff(tariff_id)
        return tariff.model_dump()

    @tool
    def list_tariffs(
        self,
        utility_id: Optional[str] = None,
        customer_class: Optional[str] = None,
    ) -> dict:
        """List available tariffs.

        Args:
            utility_id: Filter by utility (nullable).
            customer_class: Filter by customer class (nullable).

        Returns:
            Dict with 'items'.
        """
        items = list(self.config.tariffs.values())
        if utility_id is not None:
            items = [t for t in items if t.utility_id == utility_id]
        if customer_class is not None:
            items = [t for t in items if t.customer_class == customer_class]
        items_sorted = sorted(items, key=lambda t: t.tariff_id)
        return {"items": [t.model_dump() for t in items_sorted]}

    # ------------------------------------------------------------------
    # Alert Management
    # ------------------------------------------------------------------

    @tool
    def list_alerts(
        self,
        site_id: Optional[str] = None,
        severity: Optional[str] = None,
        alert_type: Optional[str] = None,
        resolved: bool = False,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """List alerts with filters.

        Args:
            site_id: Filter by site (nullable).
            severity: Filter by severity (nullable).
            alert_type: Filter by alert type (nullable).
            resolved: If False (default), returns only unresolved alerts (G47).
            page: Page number.
            per_page: Items per page.

        Returns:
            Dict with 'items', 'total', 'page'.
        """
        items = list(self.config.alerts.values())
        if site_id is not None:
            items = [a for a in items if a.site_id == site_id]
        if severity is not None:
            items = [a for a in items if a.severity == severity]
        if alert_type is not None:
            items = [a for a in items if a.alert_type == alert_type]
        if not resolved:  # G47: unresolved = acknowledged=false
            items = [a for a in items if not a.acknowledged]
        items_sorted = sorted(items, key=lambda a: a.created_at)
        return self._paginate([a.model_dump() for a in items_sorted], page, per_page)

    @tool
    def acknowledge_alert(self, alert_id: str) -> dict:
        """Mark an alert as acknowledged.

        Args:
            alert_id: Alert ID.

        Returns:
            Updated MeterAlert dict.
        """
        alert = self.config.alerts.get(alert_id)
        if alert is None:
            raise ValueError("AlertNotFound")
        alert.acknowledged = True  # G48: idempotent
        self.config.alerts[alert_id] = alert
        return alert.model_dump()


TOOL_CLASS = GridFlow

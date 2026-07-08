import re
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------


class PeakPeriod(BaseModel):
    """A daily peak-period window."""
    days: str = Field(..., pattern=r"^(weekdays|weekends|all)$",
                      description="Which days the period applies to")
    start_hour: int = Field(..., ge=0, le=23, description="Hour period starts (inclusive)")
    end_hour: int = Field(..., ge=0, le=23, description="Hour period ends (inclusive)")


class ScheduleSlot(BaseModel):
    """A single battery schedule slot."""
    start_time: str = Field(..., description="Slot start (ISO 8601)")
    end_time: str = Field(..., description="Slot end (ISO 8601)")
    command: str = Field(..., pattern=r"^(charge|discharge|idle|auto)$",
                         description="Action for this slot")
    power_kw: Optional[float] = Field(default=None, ge=0.0, description="Power limit (null = device max)")
    target_soc_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0,
                                            description="Target SOC percentage at slot end")
    skipped: bool = Field(default=False, description="Whether this slot has been skipped (e.g. due to DR event overlap)")


class Site(BaseModel):
    """A customer site (building, home, facility)."""
    site_id: str = Field(..., pattern=r"^site_\d+$", description="Unique site identifier")
    name: str = Field(..., min_length=1, max_length=200, description="Site display name")
    address: str = Field(..., min_length=1, max_length=500, description="Physical address")
    utility_id: str = Field(..., min_length=1, max_length=100, description="Serving utility ID")
    tariff_id: Optional[str] = Field(default=None, description="Assigned tariff ID")
    capacity_kw: float = Field(..., ge=1.0, le=10000.0, description="Interconnect capacity kW")
    net_metering_enabled: bool = Field(default=False, description="Net metering flag")
    status: str = Field(
        default="pending_commissioning",
        pattern=r"^(pending_commissioning|active|inactive|decommissioned)$",
        description="Lifecycle status",
    )
    timezone: str = Field(default="US/Eastern", description="IANA timezone")
    created_at: str = Field(..., description="Creation timestamp (ISO 8601)")


class EnergyAsset(BaseModel):
    """A registered energy device at a site.

    All type-specific fields are optional; validation occurs at registration time.
    """
    asset_id: str = Field(..., pattern=r"^asset_\d+$", description="Unique asset identifier")
    site_id: str = Field(..., description="FK to Site")
    type: str = Field(
        ..., pattern=r"^(battery|solar_inverter|ev_charger|hvac)$",
        description="Device type",
    )
    name: str = Field(..., min_length=1, max_length=200, description="Asset display name")
    manufacturer: str = Field(..., min_length=1, max_length=100, description="OEM name")
    model: str = Field(..., min_length=1, max_length=100, description="Device model number")
    status: str = Field(
        default="commissioning",
        pattern=r"^(online|offline|faulted|maintenance|commissioning)$",
        description="Connectivity/health status",
    )
    firmware_version: str = Field(default="1.0.0", min_length=1, max_length=50, description="Current firmware")
    last_telemetry_at: Optional[str] = Field(default=None, description="Timestamp of last data received")
    settings: dict = Field(default={}, description="Writable device settings (type-specific)")
    created_at: str = Field(..., description="Installation/creation timestamp")

    # ---- Battery fields ----
    capacity_kwh: Optional[float] = Field(default=None, ge=1.0, le=100000.0, description="Total energy capacity kWh")
    usable_capacity_kwh: Optional[float] = Field(default=None, ge=1.0, le=100000.0, description="Usable energy capacity kWh")
    min_soc_pct: Optional[float] = Field(default=None, ge=0.0, le=20.0, description="Minimum allowed SOC %")
    max_charge_power_kw: Optional[float] = Field(default=None, ge=0.1, le=10000.0, description="Max charge rate kW")
    max_discharge_power_kw: Optional[float] = Field(default=None, ge=0.1, le=10000.0, description="Max discharge rate kW")
    round_trip_efficiency_pct: Optional[float] = Field(default=None, ge=70.0, le=99.0, description="Round-trip efficiency %")
    soc_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0, description="Current state of charge %")
    current_power_kw: Optional[float] = Field(default=None, description="Current power flow (+discharge, -charge)")
    charge_discharge_cycles: Optional[int] = Field(default=None, ge=0, le=999999, description="Accumulated cycle count")

    # ---- Solar inverter fields ----
    peak_power_kw: Optional[float] = Field(default=None, ge=0.1, le=10000.0, description="DC peak power kW")
    current_production_kw: Optional[float] = Field(default=None, ge=0.0, description="Current AC output kW")
    daily_yield_kwh: Optional[float] = Field(default=None, ge=0.0, description="Today's energy production kWh")
    total_yield_kwh: Optional[float] = Field(default=None, ge=0.0, description="Lifetime energy production kWh")
    mppt_strings: Optional[int] = Field(default=None, ge=1, le=12, description="Number of MPPT inputs")
    is_read_only: Optional[bool] = Field(default=None, description="Always true for solar inverters")

    # ---- EV charger fields ----
    max_power_kw: Optional[float] = Field(default=None, ge=1.0, le=350.0, description="Max charging power kW")
    connector_type: Optional[str] = Field(
        default=None,
        pattern=r"^(J1772|CCS|CHAdeMO|NACS|Type2)$",
        description="Connector standard",
    )
    charging_status: Optional[str] = Field(
        default=None,
        pattern=r"^(idle|charging|scheduled|complete|faulted)$",
        description="Session state",
    )
    session_power_kw: Optional[float] = Field(default=None, ge=0.0, description="Current charging power kW")
    session_energy_kwh: Optional[float] = Field(default=None, ge=0.0, description="Energy delivered in current session kWh")
    session_start_time: Optional[str] = Field(default=None, description="ISO 8601 timestamp when charging session started")


class Meter(BaseModel):
    """An energy meter at a customer site."""
    meter_id: str = Field(..., pattern=r"^meter_\d+$", description="Unique meter identifier")
    site_id: str = Field(..., description="FK to Site")
    utility_meter_id: Optional[str] = Field(default=None, description="Utility-assigned meter number")
    direction: str = Field(
        default="net",
        pattern=r"^(net|consumption_only|production_only)$",
        description="Measurement direction",
    )
    interval_minutes: int = Field(default=15, ge=1, le=60, description="Reading interval in minutes")

    @field_validator("interval_minutes")
    @classmethod
    def _check_interval(cls, v: int) -> int:
        if v not in (1, 5, 15, 30, 60):
            raise ValueError("interval_minutes must be one of: 1, 5, 15, 30, 60")
        return v

    status: str = Field(
        default="active",
        pattern=r"^(active|inactive|failed)$",
        description="Operational status",
    )
    reading: float = Field(default=0.0, description="Latest cumulative reading kWh")


class MeterReading(BaseModel):
    """An interval meter reading record."""
    reading_id: str = Field(..., pattern=r"^rdg_\d+$", description="Unique reading identifier")
    meter_id: str = Field(..., description="FK to Meter")
    start_time: str = Field(..., description="Interval start (ISO 8601)")
    end_time: str = Field(..., description="Interval end (must be after start)")
    import_kwh: float = Field(default=0.0, ge=0.0, description="Energy imported from grid kWh")
    export_kwh: float = Field(default=0.0, ge=0.0, description="Energy exported to grid kWh")
    net_kwh: float = Field(default=0.0, description="import - export")
    quality: str = Field(default="good", pattern=r"^(good|estimated|invalid)$", description="Data quality flag")


class Tariff(BaseModel):
    """A time-of-use rate tariff."""
    tariff_id: str = Field(..., pattern=r"^tariff_\d+$", description="Unique tariff identifier")
    name: str = Field(..., min_length=1, max_length=200, description="Tariff name")
    utility_id: str = Field(..., description="Issuing utility")
    customer_class: str = Field(..., pattern=r"^(residential|commercial|industrial)$",
                                description="Customer classification")
    peak_kwh_rate: float = Field(..., ge=0.0, description="Peak energy rate $/kWh")
    off_peak_kwh_rate: float = Field(..., ge=0.0, description="Off-peak energy rate $/kWh")
    partial_peak_kwh_rate: float = Field(..., ge=0.0, description="Partial-peak energy rate $/kWh")
    peak_periods: List[PeakPeriod] = Field(default=[], description="Peak period definitions")
    demand_charge_kw: float = Field(default=0.0, ge=0.0, description="Demand charge $/kW")
    net_export_rate: float = Field(default=0.0, ge=0.0, description="Net export credit rate $/kWh")
    monthly_fee: float = Field(default=0.0, ge=0.0, description="Monthly service fee")
    effective_date: str = Field(..., description="Effective date (ISO 8601 date)")
    expiration_date: Optional[str] = Field(default=None, description="Expiration date (ISO 8601 date), nullable")


class DemandResponseProgram(BaseModel):
    """A demand response program definition."""
    program_id: str = Field(..., pattern=r"^drprog_\d+$", description="Unique program identifier")
    name: str = Field(..., min_length=1, max_length=200, description="Program name")
    utility_id: str = Field(..., description="Sponsoring utility")
    program_type: str = Field(..., pattern=r"^(price|incentive|capacity|reserve)$",
                              description="Program type")
    status: str = Field(default="draft", pattern=r"^(draft|active|retired)$",
                        description="Program lifecycle status")
    min_reduction_kw: float = Field(..., ge=0.0, description="Minimum load reduction kW")
    max_events_per_year: int = Field(..., ge=1, le=365, description="Max events per site per year")
    max_event_duration_hours: float = Field(..., ge=0.5, le=24.0, description="Max event duration hours")
    notification_lead_minutes: int = Field(..., ge=1, le=1440,
                                           description="Minimum advance notice minutes")
    penalty_for_non_compliance: float = Field(..., ge=0.0, description="Penalty $/kWh shortfall")
    incentive_rate: float = Field(..., ge=0.0, description="Incentive $/kWh reduced")
    created_at: str = Field(..., description="Creation timestamp (ISO 8601)")


class DREvent(BaseModel):
    """A demand response event."""
    event_id: str = Field(..., pattern=r"^drevent_\d+$", description="Unique event identifier")
    program_id: str = Field(..., description="FK to DemandResponseProgram")
    site_ids: List[str] = Field(..., description="List of participating site IDs")
    status: str = Field(
        default="scheduled",
        pattern=r"^(scheduled|active|completed|expired|cancelled)$",
        description="Event lifecycle status",
    )
    start_time: str = Field(..., description="Event start (ISO 8601)")
    end_time: str = Field(..., description="Event end (ISO 8601)")
    target_reduction_kw: float = Field(..., ge=0.0, description="Load reduction target per site")
    actual_reduction_kw: Optional[float] = Field(default=None, description="Actual reduction measured")
    payload_type: str = Field(default="LOAD_SHED",
                              pattern=r"^(PRICE|LOAD_SHED|CAPACITY)$",
                              description="Payload signal type")
    payload_value: float = Field(default=0.0, description="Payload numeric value")
    opt_status: str = Field(default="pending",
                            pattern=r"^(pending|opted_in|opted_out)$",
                            description="Overall event opt status")
    created_at: str = Field(..., description="Creation timestamp (ISO 8601)")


class DispatchSchedule(BaseModel):
    """A battery dispatch schedule."""
    schedule_id: str = Field(..., pattern=r"^sch_\d+$", description="Unique schedule identifier")
    asset_id: str = Field(..., description="FK to EnergyAsset (battery)")
    status: str = Field(default="active", pattern=r"^(active|queued|cancelled|completed)$",
                        description="Schedule status")
    slots: List[ScheduleSlot] = Field(default=[], description="Time-ordered list of command slots")
    created_at: str = Field(..., description="Creation timestamp (ISO 8601)")


class BatteryAction(BaseModel):
    """An async battery dispatch action."""
    action_id: str = Field(..., pattern=r"^act_\d+$", description="Unique action identifier")
    asset_id: str = Field(..., description="FK to EnergyAsset (battery)")
    status: str = Field(
        default="pending",
        pattern=r"^(pending|acknowledged|completed|failed|skipped)$",
        description="Action lifecycle status",
    )
    command: str = Field(..., pattern=r"^(charge|discharge|idle|auto)$", description="Command issued")
    power_kw: Optional[float] = Field(default=None, ge=0.0, description="Power rate")
    target_soc_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0, description="Target SOC")
    duration_minutes: Optional[int] = Field(default=None, ge=1, description="Duration")
    created_at: str = Field(..., description="Creation timestamp (ISO 8601)")


class Alert(BaseModel):
    """A system alert or notification."""
    alert_id: str = Field(..., pattern=r"^alert_\d+$", description="Unique alert identifier")
    site_id: str = Field(..., description="FK to Site")
    asset_id: Optional[str] = Field(default=None, description="FK to EnergyAsset (optional)")
    severity: str = Field(..., pattern=r"^(info|warning|critical)$", description="Severity level")
    alert_type: str = Field(..., pattern=r"^(hardware|communication|performance|safety|compliance)$",
                            description="Alert category")
    message: str = Field(..., min_length=1, max_length=2000, description="Human-readable message")
    resolved: bool = Field(default=False, description="Whether the alert has been resolved")
    acknowledged: bool = Field(default=False, description="Whether the alert has been acknowledged")
    created_at: str = Field(..., description="Creation timestamp (ISO 8601)")


class GridFlowScenario(BaseModel):
    """Top-level scenario model holding the full platform state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current simulation time (ISO 8601)")

    # -- Counters --
    site_counter: int = Field(default=0, ge=0)
    asset_counter: int = Field(default=0, ge=0)
    meter_counter: int = Field(default=0, ge=0)
    reading_counter: int = Field(default=0, ge=0)
    tariff_counter: int = Field(default=0, ge=0)
    program_counter: int = Field(default=0, ge=0)
    event_counter: int = Field(default=0, ge=0)
    schedule_counter: int = Field(default=0, ge=0)
    action_counter: int = Field(default=0, ge=0)
    alert_counter: int = Field(default=0, ge=0)

    # -- Data stores --
    sites: Dict[str, Site] = Field(default={}, description="All sites, keyed by site_id")
    assets: Dict[str, EnergyAsset] = Field(default={}, description="All assets, keyed by asset_id")
    meters: Dict[str, Meter] = Field(default={}, description="All meters, keyed by meter_id")
    meter_readings: Dict[str, MeterReading] = Field(default={}, description="All meter readings, keyed by reading_id")
    tariffs: Dict[str, Tariff] = Field(default={}, description="All tariffs, keyed by tariff_id")
    dr_programs: Dict[str, DemandResponseProgram] = Field(default={}, description="All DR programs, keyed by program_id")
    dr_events: Dict[str, DREvent] = Field(default={}, description="All DR events, keyed by event_id")
    dispatch_schedules: Dict[str, DispatchSchedule] = Field(default={}, description="Battery schedules, keyed by schedule_id")
    battery_actions: Dict[str, BatteryAction] = Field(default={}, description="Async dispatch actions, keyed by action_id")
    alerts: Dict[str, Alert] = Field(default={}, description="System alerts, keyed by alert_id")

    # -- Cross-reference stores --
    site_enrollments: Dict[str, List[str]] = Field(
        default={}, description="site_id -> list of program_ids the site is enrolled in"
    )
    program_enrollments: Dict[str, List[str]] = Field(
        default={}, description="program_id -> list of site_ids enrolled"
    )
    event_site_opt_status: Dict[str, Dict[str, str]] = Field(
        default={}, description="event_id -> {site_id: opt_status}"
    )
    site_event_counts: Dict[str, Dict[str, int]] = Field(
        default={}, description="site_id -> {year: count}"
    )
    site_names: Dict[str, str] = Field(
        default={}, description="site_name -> site_id lookup for uniqueness"
    )
    tariff_names_by_utility: Dict[str, Dict[str, str]] = Field(
        default={}, description="utility_id -> {tariff_name -> tariff_id}"
    )


DATABASE_SCHEMA = [
    PeakPeriod,
    ScheduleSlot,
    Site,
    EnergyAsset,
    Meter,
    MeterReading,
    Tariff,
    DemandResponseProgram,
    DREvent,
    DispatchSchedule,
    BatteryAction,
    Alert,
    GridFlowScenario,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class GridFlow:
    """Distributed Energy Resource Management (DERM) platform.

    Manages customer sites with solar, battery, EV charger, and HVAC assets;
    enrolled in demand response programs; dispatching batteries against
    time-of-use tariffs; and monitoring energy production/consumption.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = GridFlowScenario(**config)

    # ------------------------------------------------------------------
    # Internal Helpers
    # ------------------------------------------------------------------

    def _next_id(self, prefix: str, counter_attr: str) -> str:
        """Generate the next sequential ID."""
        n = getattr(self.config, counter_attr) + 1
        setattr(self.config, counter_attr, n)
        return f"{prefix}{n:03d}"

    def _next_site_id(self) -> str:
        return self._next_id("site_", "site_counter")

    def _next_asset_id(self) -> str:
        return self._next_id("asset_", "asset_counter")

    def _next_meter_id(self) -> str:
        return self._next_id("meter_", "meter_counter")

    def _next_reading_id(self) -> str:
        return self._next_id("rdg_", "reading_counter")

    def _next_tariff_id(self) -> str:
        return self._next_id("tariff_", "tariff_counter")

    def _next_program_id(self) -> str:
        return self._next_id("drprog_", "program_counter")

    def _next_event_id(self) -> str:
        return self._next_id("drevent_", "event_counter")

    def _next_schedule_id(self) -> str:
        return self._next_id("sch_", "schedule_counter")

    def _next_action_id(self) -> str:
        return self._next_id("act_", "action_counter")

    def _next_alert_id(self) -> str:
        return self._next_id("alert_", "alert_counter")

    def _get_site(self, site_id: str) -> Site:
        site = self.config.sites.get(site_id)
        if not site:
            raise ValueError(f"Site {site_id} not found")
        return site

    def _get_asset(self, asset_id: str) -> EnergyAsset:
        asset = self.config.assets.get(asset_id)
        if not asset:
            raise ValueError(f"Asset {asset_id} not found")
        return asset

    def _get_tariff(self, tariff_id: str) -> Tariff:
        tariff = self.config.tariffs.get(tariff_id)
        if not tariff:
            raise ValueError(f"Tariff {tariff_id} not found")
        return tariff

    def _get_program(self, program_id: str) -> DemandResponseProgram:
        prog = self.config.dr_programs.get(program_id)
        if not prog:
            raise ValueError(f"DR program {program_id} not found")
        return prog

    def _get_event(self, event_id: str) -> DREvent:
        event = self.config.dr_events.get(event_id)
        if not event:
            raise ValueError(f"DR event {event_id} not found")
        return event

    def _create_alert(self, site_id: str, severity: str, alert_type: str, message: str,
                      asset_id: Optional[str] = None) -> str:
        alert_id = self._next_alert_id()
        alert = Alert(
            alert_id=alert_id,
            site_id=site_id,
            asset_id=asset_id,
            severity=severity,
            alert_type=alert_type,
            message=message,
            created_at=self.config.current_time,
        )
        self.config.alerts[alert_id] = alert
        return alert_id

    def _check_site_has_active_dr_events(self, site_id: str) -> bool:
        """Check if a site has any active (scheduled or active) DR events."""
        for event in self.config.dr_events.values():
            if site_id in event.site_ids and event.status in ("scheduled", "active"):
                return True
        return False

    def _check_site_has_active_schedules(self, site_id: str) -> bool:
        """Check if a site has any active battery dispatch schedules."""
        site_assets = [a for a in self.config.assets.values() if a.site_id == site_id]
        asset_ids = {a.asset_id for a in site_assets}
        for sch in self.config.dispatch_schedules.values():
            if sch.asset_id in asset_ids and sch.status == "active":
                return True
        return False

    def _count_assets_at_site(self, site_id: str) -> int:
        return sum(1 for a in self.config.assets.values() if a.site_id == site_id)

    def _get_site_asset_summary(self, site_id: str) -> dict:
        """Gather counts of assets at a site by type."""
        assets = [a for a in self.config.assets.values() if a.site_id == site_id]
        return {
            "total": len(assets),
            "batteries": sum(1 for a in assets if a.type == "battery"),
            "solar_inverters": sum(1 for a in assets if a.type == "solar_inverter"),
            "ev_chargers": sum(1 for a in assets if a.type == "ev_charger"),
            "hvac": sum(1 for a in assets if a.type == "hvac"),
        }

    def _get_site_meters(self, site_id: str) -> List[Meter]:
        return [m for m in self.config.meters.values() if m.site_id == site_id]

    def _count_concurrent_dr_events(self, site_id: str, start_time: str, end_time: str) -> int:
        """Count scheduled/active DR events whose time window overlaps with the given [start_time, end_time)."""
        count = 0
        for event in self.config.dr_events.values():
            if site_id in event.site_ids and event.status in ("scheduled", "active"):
                if event.start_time < end_time and event.end_time > start_time:
                    count += 1
        return count

    def _count_site_events_in_year(self, site_id: str, year: str) -> int:
        """Get the count of events a site has had in a given year."""
        return self.config.site_event_counts.get(site_id, {}).get(year, 0)

    def _increment_site_event_count(self, site_id: str, year: str) -> None:
        """Increment the annual event count for a site."""
        if site_id not in self.config.site_event_counts:
            self.config.site_event_counts[site_id] = {}
        self.config.site_event_counts[site_id][year] = (
            self.config.site_event_counts[site_id].get(year, 0) + 1
        )

    def _validate_site_status_transition(self, site: Site, new_status: str) -> None:
        """Validate allowed status transitions."""
        valid = {
            "pending_commissioning": ("active", "inactive", "decommissioned"),
            "active": ("inactive", "decommissioned"),
            "inactive": ("active", "decommissioned"),
            "decommissioned": (),
        }
        allowed = valid.get(site.status, ())
        if new_status not in allowed:
            raise ValueError(
                f"Cannot transition site from '{site.status}' to '{new_status}'. "
                f"Allowed: {allowed}"
            )

    def _parse_iso_date(self, iso_str: str) -> str:
        """Extract YYYY-MM-DD from an ISO 8601 string."""
        return iso_str[:10]

    def _parse_year(self, iso_str: str) -> str:
        """Extract YYYY from an ISO 8601 string."""
        return iso_str[:4]

    def _iso_to_minutes_diff(self, start: str, end: str) -> int:
        """Compute approximate minutes between two ISO 8601 strings."""
        try:
            ds, ts = start.split("T")
            de, te = end.split("T")
            sh, sm = int(ts[:2]), int(ts[3:5])
            eh, em = int(te[:2]), int(te[3:5])
            return max(0, (eh - sh) * 60 + (em - sm))
        except Exception:
            return 0

    def _iso_to_hours_diff(self, start: str, end: str) -> float:
        """Compute approximate hours between two ISO 8601 strings."""
        return self._iso_to_minutes_diff(start, end) / 60.0

    def _prune_readings(self) -> None:
        """Remove meter readings older than 90 days from current_time."""
        try:
            cutoff_date = self._parse_iso_date(self.config.current_time)
            cy = int(cutoff_date[:4])
            cm = int(cutoff_date[5:7])
            cd = int(cutoff_date[8:10])
            # Calculate 90 days ago
            from datetime import date, timedelta
            cutoff = date(cy, cm, cd) - timedelta(days=90)
            cutoff_str = cutoff.isoformat()
        except Exception:
            return  # If parsing fails, skip pruning

        to_remove = []
        for rid, reading in self.config.meter_readings.items():
            try:
                reading_date = self._parse_iso_date(reading.start_time)
                if reading_date < cutoff_str:
                    to_remove.append(rid)
            except Exception:
                continue

        for rid in to_remove:
            del self.config.meter_readings[rid]

    def _find_default_tariff(self, utility_id: str) -> Optional[str]:
        """Find the first residential tariff for a utility, or any tariff."""
        for t in self.config.tariffs.values():
            if t.utility_id == utility_id and t.customer_class == "residential":
                return t.tariff_id
        for t in self.config.tariffs.values():
            if t.utility_id == utility_id:
                return t.tariff_id
        return None

    def _advance_battery_actions(self) -> None:
        """Auto-advance pending battery actions through their lifecycle."""
        for action in self.config.battery_actions.values():
            if action.status == "pending":
                action.status = "acknowledged"
            elif action.status == "acknowledged":
                asset = self.config.assets.get(action.asset_id)
                if asset and asset.type == "battery" and asset.status == "online":
                    # Apply the action to the battery state
                    if action.command == "idle":
                        asset.current_power_kw = 0.0
                    elif action.command in ("charge", "discharge"):
                        power = action.power_kw if action.power_kw is not None else (
                            asset.max_charge_power_kw if action.command == "charge" else asset.max_discharge_power_kw
                        )
                        if action.command == "charge":
                            asset.current_power_kw = -abs(power) if power else 0.0
                            if action.target_soc_pct is not None:
                                asset.soc_pct = min(action.target_soc_pct, 100.0)
                            elif asset.soc_pct is not None:
                                charge_kwh = (power or 0) * (action.duration_minutes or 15) / 60.0
                                soc_delta = charge_kwh / (asset.usable_capacity_kwh or asset.capacity_kwh or 10.0) * 100.0
                                asset.soc_pct = min(100.0, (asset.soc_pct or 50.0) + soc_delta)
                        else:  # discharge
                            asset.current_power_kw = abs(power) if power else 0.0
                            if action.target_soc_pct is not None:
                                asset.soc_pct = max(action.target_soc_pct, asset.min_soc_pct or 0.0)
                            elif asset.soc_pct is not None:
                                discharge_kwh = (power or 0) * (action.duration_minutes or 15) / 60.0
                                soc_delta = discharge_kwh / (asset.usable_capacity_kwh or asset.capacity_kwh or 10.0) * 100.0
                                asset.soc_pct = max(asset.min_soc_pct or 0.0, (asset.soc_pct or 50.0) - soc_delta)
                    action.status = "completed"
                else:
                    action.status = "failed"

    def _ev_charger_auto_fault_check(self) -> None:
        """Check all EV chargers and auto-fault those charging for >8 hours."""
        for asset in self.config.assets.values():
            if asset.type == "ev_charger" and asset.charging_status == "charging":
                if asset.session_start_time is not None:
                    duration_minutes = self._iso_to_minutes_diff(asset.session_start_time, self.config.current_time)
                    if duration_minutes > 480:  # 8 hours = 480 minutes
                        asset.charging_status = "faulted"
                        asset.session_power_kw = 0.0
                        self._create_alert(
                            site_id=asset.site_id,
                            severity="warning",
                            alert_type="performance",
                            message=f"EV charger {asset.asset_id} auto-faulted after 8+ hours continuous charging",
                            asset_id=asset.asset_id,
                        )

    def _cancel_overlapping_schedule_slots(self, event_start: str, event_end: str, site_ids: List[str]) -> None:
        """Mark battery schedule slots overlapping with a DR event window as skipped."""
        site_asset_ids = {
            a.asset_id for a in self.config.assets.values()
            if a.site_id in site_ids and a.type == "battery"
        }
        for sch in self.config.dispatch_schedules.values():
            if sch.asset_id not in site_asset_ids or sch.status != "active":
                continue
            any_skipped = False
            all_skipped = True
            for slot in sch.slots:
                # Check if slot overlaps with event window
                if slot.start_time < event_end and slot.end_time > event_start:
                    slot.skipped = True
                    any_skipped = True
                elif not slot.skipped:
                    all_skipped = False
            if any_skipped:
                site_id = self.config.assets[sch.asset_id].site_id
                self._create_alert(
                    site_id=site_id,
                    severity="info",
                    alert_type="compliance",
                    message=f"Battery schedule {sch.schedule_id} for {sch.asset_id}: "
                            f"overlapping slots skipped due to conflicting DR event window",
                    asset_id=sch.asset_id,
                )
                if all_skipped:
                    sch.status = "cancelled"

    # ------------------------------------------------------------------
    # Tool: Site Management
    # ------------------------------------------------------------------

    @tool
    def create_site(self, name: str, address: str, utility_id: str,
                    capacity_kw: float, timezone: str = "US/Eastern",
                    net_metering_enabled: bool = False,
                    tariff_id: Optional[str] = None) -> dict:
        """Creates a new customer site.

        Args:
            name: Site display name (1-200 chars, must be unique).
            address: Physical address (1-500 chars).
            utility_id: Serving utility identifier.
            capacity_kw: Interconnect capacity (1.0-10000.0).
            timezone: IANA timezone string.
            net_metering_enabled: Whether net metering applies.
            tariff_id: Optional tariff to assign.

        Returns:
            Created Site object as a dict.
        """
        if name in self.config.site_names:
            raise ValueError(f"Site name '{name}' already in use")
        if tariff_id is not None and tariff_id not in self.config.tariffs:
            raise ValueError(f"Tariff {tariff_id} not found")

        site_id = self._next_site_id()
        site = Site(
            site_id=site_id,
            name=name,
            address=address,
            utility_id=utility_id,
            tariff_id=tariff_id,
            capacity_kw=capacity_kw,
            net_metering_enabled=net_metering_enabled,
            status="pending_commissioning",
            timezone=timezone,
            created_at=self.config.current_time,
        )
        self.config.sites[site_id] = site
        self.config.site_names[name] = site_id
        return site.model_dump()

    @tool
    def get_site(self, site_id: str) -> dict:
        """Returns site details.

        Args:
            site_id: Unique site identifier.

        Returns:
            Site dict with additional asset summary.
        """
        site = self._get_site(site_id)
        result = site.model_dump()
        result["asset_summary"] = self._get_site_asset_summary(site_id)
        return result

    @tool
    def update_site(self, site_id: str, name: Optional[str] = None,
                    address: Optional[str] = None, utility_id: Optional[str] = None,
                    capacity_kw: Optional[float] = None,
                    tariff_id: Optional[str] = None,
                    net_metering_enabled: Optional[bool] = None,
                    status: Optional[str] = None) -> dict:
        """Updates mutable site fields.

        Args:
            site_id: Unique site identifier.
            name: New site name (1-200 chars).
            address: New address (1-500 chars).
            utility_id: New utility identifier.
            capacity_kw: New capacity (1.0-10000.0).
            tariff_id: New tariff identifier (null to clear, string to set).
            net_metering_enabled: Net metering flag.
            status: New lifecycle state.

        Returns:
            Updated Site object as a dict.
        """
        site = self._get_site(site_id)
        if site.status == "decommissioned":
            raise ValueError(f"Site {site_id} is decommissioned and cannot be updated")

        if name is not None:
            if name in self.config.site_names and self.config.site_names[name] != site_id:
                raise ValueError(f"Site name '{name}' already in use by another site")
            old_name = site.name
            site.name = name
            self.config.site_names[name] = site_id
            if old_name in self.config.site_names:
                del self.config.site_names[old_name]

        if address is not None:
            site.address = address
        if utility_id is not None:
            site.utility_id = utility_id
        if capacity_kw is not None:
            site.capacity_kw = capacity_kw
        if tariff_id is not None:
            if tariff_id not in self.config.tariffs:
                raise ValueError(f"Tariff {tariff_id} not found")
            site.tariff_id = tariff_id
        if net_metering_enabled is not None:
            site.net_metering_enabled = net_metering_enabled

        if status is not None:
            self._validate_site_status_transition(site, status)
            if status == "active":
                if self._count_assets_at_site(site_id) == 0:
                    raise ValueError(
                        f"Cannot activate site {site_id}: at least one registered asset required"
                    )
                # Tariff auto-assignment: if no tariff set, assign a default
                if site.tariff_id is None:
                    default_tariff = self._find_default_tariff(site.utility_id)
                    if default_tariff is not None:
                        site.tariff_id = default_tariff
            if status == "decommissioned":
                if self._check_site_has_active_dr_events(site_id):
                    raise ValueError(
                        f"Cannot decommission site {site_id}: has active DR events"
                    )
                if self._check_site_has_active_schedules(site_id):
                    raise ValueError(
                        f"Cannot decommission site {site_id}: has active battery schedules"
                    )
            site.status = status

        return self.get_site(site_id)

    @tool
    def list_sites(self, status: Optional[str] = None,
                   utility_id: Optional[str] = None,
                   page: int = 1, per_page: int = 20) -> dict:
        """Paginated list of sites with optional filters.

        Args:
            status: Filter by status (active, inactive, etc.).
            utility_id: Filter by utility.
            page: Page number (1-based).
            per_page: Items per page.

        Returns:
            Dict with items, page, per_page, total.
        """
        items = list(self.config.sites.values())
        if status:
            items = [s for s in items if s.status == status]
        if utility_id:
            items = [s for s in items if s.utility_id == utility_id]
        items.sort(key=lambda s: s.site_id)
        total = len(items)
        start = (page - 1) * per_page
        end = start + per_page
        page_items = [s.model_dump() for s in items[start:end]]
        return {"items": page_items, "page": page, "per_page": per_page, "total": total}

    @tool
    def delete_site(self, site_id: str) -> dict:
        """Soft-deletes a site by setting status to decommissioned.

        Args:
            site_id: Unique site identifier.

        Returns:
            Confirmation dict with site_id and new status.
        """
        site = self._get_site(site_id)
        if site.status == "decommissioned":
            raise ValueError(f"Site {site_id} is already decommissioned")
        if self._check_site_has_active_dr_events(site_id):
            raise ValueError(
                f"Site {site_id} has active DR events; cannot decommission"
            )
        if self._check_site_has_active_schedules(site_id):
            raise ValueError(
                f"Site {site_id} has active battery schedules; cannot decommission"
            )
        site.status = "decommissioned"
        return {"site_id": site_id, "status": "decommissioned"}

    # ------------------------------------------------------------------
    # Tool: Asset Management
    # ------------------------------------------------------------------

    @tool
    def register_asset(self, site_id: str, type: str, name: str, manufacturer: str,
                       model: str,
                       capacity_kwh: Optional[float] = None,
                       peak_power_kw: Optional[float] = None,
                       max_power_kw: Optional[float] = None,
                       connector_type: Optional[str] = None,
                       mppt_strings: Optional[int] = None,
                       min_soc_pct: Optional[float] = 5.0,
                       usable_capacity_kwh: Optional[float] = None,
                       max_charge_power_kw: Optional[float] = None,
                       max_discharge_power_kw: Optional[float] = None) -> dict:
        """Registers a new energy asset at a site.

        Args:
            site_id: Parent site identifier.
            type: Device type (battery, solar_inverter, ev_charger, hvac).
            name: Asset display name (1-200 chars).
            manufacturer: OEM name (1-100 chars).
            model: Device model number (1-100 chars).
            capacity_kwh: Battery capacity (required if type=battery).
            peak_power_kw: Solar peak power (required if type=solar_inverter).
            max_power_kw: EV charger max power (required if type=ev_charger).
            connector_type: EV charger connector type.
            mppt_strings: Solar MPPT strings (default 2).
            min_soc_pct: Battery min SOC percentage (default 5.0).
            usable_capacity_kwh: Battery usable capacity.
            max_charge_power_kw: Battery max charge power.
            max_discharge_power_kw: Battery max discharge power.

        Returns:
            The created EnergyAsset object as a dict.
        """
        site = self._get_site(site_id)
        if site.status not in ("active", "pending_commissioning"):
            raise ValueError(
                f"Site {site_id} status is '{site.status}'; must be active or pending_commissioning"
            )
        if self._count_assets_at_site(site_id) >= 5:
            raise ValueError(f"Site {site_id} already has maximum 5 assets")

        asset_id = self._next_asset_id()
        created_at = self.config.current_time

        # Type-specific validations
        if type == "battery":
            if capacity_kwh is None:
                raise ValueError("capacity_kwh is required for battery assets")
            capacity_kwh = float(capacity_kwh)
            usable = usable_capacity_kwh if usable_capacity_kwh is not None else capacity_kwh
            usable = float(usable)
            max_charge = float(max_charge_power_kw) if max_charge_power_kw is not None else 10.0
            max_discharge = float(max_discharge_power_kw) if max_discharge_power_kw is not None else 10.0
            min_soc = float(min_soc_pct) if min_soc_pct is not None else 5.0
            asset = EnergyAsset(
                asset_id=asset_id, site_id=site_id, type="battery",
                name=name, manufacturer=manufacturer, model=model,
                status="commissioning", firmware_version="1.0.0",
                created_at=created_at,
                capacity_kwh=capacity_kwh,
                usable_capacity_kwh=usable,
                min_soc_pct=min_soc,
                max_charge_power_kw=max_charge,
                max_discharge_power_kw=max_discharge,
                round_trip_efficiency_pct=90.0,
                soc_pct=50.0,
                current_power_kw=0.0,
                charge_discharge_cycles=0,
            )
        elif type == "solar_inverter":
            if peak_power_kw is None:
                raise ValueError("peak_power_kw is required for solar_inverter assets")
            mppt = mppt_strings if mppt_strings is not None else 2
            asset = EnergyAsset(
                asset_id=asset_id, site_id=site_id, type="solar_inverter",
                name=name, manufacturer=manufacturer, model=model,
                status="commissioning", firmware_version="1.0.0",
                created_at=created_at,
                peak_power_kw=float(peak_power_kw),
                current_production_kw=0.0,
                daily_yield_kwh=0.0,
                total_yield_kwh=0.0,
                mppt_strings=mppt,
                is_read_only=True,
            )
        elif type == "ev_charger":
            if max_power_kw is None:
                raise ValueError("max_power_kw is required for ev_charger assets")
            if connector_type is None:
                raise ValueError("connector_type is required for ev_charger assets")
            if connector_type not in ("J1772", "CCS", "CHAdeMO", "NACS", "Type2"):
                raise ValueError(f"Invalid connector_type: {connector_type}")
            asset = EnergyAsset(
                asset_id=asset_id, site_id=site_id, type="ev_charger",
                name=name, manufacturer=manufacturer, model=model,
                status="commissioning", firmware_version="1.0.0",
                created_at=created_at,
                max_power_kw=float(max_power_kw),
                connector_type=connector_type,
                charging_status="idle",
                session_power_kw=0.0,
                session_energy_kwh=0.0,
                session_start_time=None,
            )
        elif type == "hvac":
            asset = EnergyAsset(
                asset_id=asset_id, site_id=site_id, type="hvac",
                name=name, manufacturer=manufacturer, model=model,
                status="commissioning", firmware_version="1.0.0",
                created_at=created_at,
            )
        else:
            raise ValueError(f"Unknown asset type: {type}")

        self.config.assets[asset_id] = asset
        return asset.model_dump()

    @tool
    def get_asset(self, asset_id: str) -> dict:
        """Returns asset details.

        Args:
            asset_id: Unique asset identifier.

        Returns:
            Asset dict.
        """
        asset = self._get_asset(asset_id)
        return asset.model_dump()

    @tool
    def update_asset_settings(self, asset_id: str, settings: dict) -> dict:
        """Updates writable device settings (type-specific).

        Args:
            asset_id: Unique asset identifier.
            settings: Dict of settings to merge.

        Returns:
            Updated Asset dict.
        """
        asset = self._get_asset(asset_id)
        asset.settings.update(settings)
        return asset.model_dump()

    @tool
    def list_assets(self, site_id: Optional[str] = None,
                    type: Optional[str] = None,
                    status: Optional[str] = None,
                    page: int = 1, per_page: int = 20) -> dict:
        """Paginated list of assets with optional filters.

        Args:
            site_id: Filter by site.
            type: Filter by device type.
            status: Filter by connectivity status.
            page: Page number (1-based).
            per_page: Items per page.

        Returns:
            Dict with items, page, per_page, total.
        """
        items = list(self.config.assets.values())
        if site_id:
            items = [a for a in items if a.site_id == site_id]
        if type:
            items = [a for a in items if a.type == type]
        if status:
            items = [a for a in items if a.status == status]
        items.sort(key=lambda a: a.asset_id)
        total = len(items)
        start = (page - 1) * per_page
        end = start + per_page
        page_items = [a.model_dump() for a in items[start:end]]
        return {"items": page_items, "page": page, "per_page": per_page, "total": total}

    @tool
    def remove_asset(self, asset_id: str) -> dict:
        """Removes (deletes) an asset from the system.

        Args:
            asset_id: Unique asset identifier.

        Returns:
            Confirmation dict.
        """
        asset = self._get_asset(asset_id)
        site_id = asset.site_id

        # Check for active schedules
        for sch in self.config.dispatch_schedules.values():
            if sch.asset_id == asset_id and sch.status == "active":
                raise ValueError(f"Asset {asset_id} has active schedule {sch.schedule_id}")

        # Check for pending/acknowledged actions
        for act in self.config.battery_actions.values():
            if act.asset_id == asset_id and act.status in ("pending", "acknowledged"):
                raise ValueError(f"Asset {asset_id} has pending action {act.action_id}")

        del self.config.assets[asset_id]
        return {"asset_id": asset_id, "site_id": site_id, "removed": True}

    # ------------------------------------------------------------------
    # Tool: Battery Operations
    # ------------------------------------------------------------------

    @tool
    def get_battery_state(self, asset_id: str) -> dict:
        """Returns detailed battery state.

        Args:
            asset_id: Battery asset identifier.

        Returns:
            Dict with soc_pct, current_power_kw, status, capacity, etc.
        """
        asset = self._get_asset(asset_id)
        if asset.type != "battery":
            raise ValueError(f"Asset {asset_id} is not a battery")
        return {
            "asset_id": asset_id,
            "soc_pct": asset.soc_pct,
            "current_power_kw": asset.current_power_kw,
            "status": asset.status,
            "capacity_kwh": asset.capacity_kwh,
            "usable_capacity_kwh": asset.usable_capacity_kwh,
            "min_soc_pct": asset.min_soc_pct,
            "max_charge_power_kw": asset.max_charge_power_kw,
            "max_discharge_power_kw": asset.max_discharge_power_kw,
            "charge_discharge_cycles": asset.charge_discharge_cycles,
        }

    @tool
    def dispatch_battery(self, asset_id: str, command: str,
                         power_kw: Optional[float] = None,
                         target_soc_pct: Optional[float] = None,
                         duration_minutes: Optional[int] = None,
                         on_conflict: str = "cancel_and_replace") -> dict:
        """Sends an immediate push command to a battery (async).

        Args:
            asset_id: Battery asset identifier.
            command: charge, discharge, idle, auto.
            power_kw: Power rate (null = device maximum).
            target_soc_pct: Target SOC (null = no target), must respect min_soc_pct.
            duration_minutes: Duration (null = indefinite).
            on_conflict: cancel_and_replace, queue_after, raise.

        Returns:
            Dict with action_id and status.
        """
        asset = self._get_asset(asset_id)
        if asset.type != "battery":
            raise ValueError(f"Asset {asset_id} is not a battery")
        if asset.status != "online":
            raise ValueError(f"Battery {asset_id} status is '{asset.status}', must be 'online'")

        if command not in ("charge", "discharge", "idle", "auto"):
            raise ValueError(f"Invalid command: {command}")

        # SOC validation
        if target_soc_pct is not None:
            min_soc = asset.min_soc_pct if asset.min_soc_pct is not None else 0.0
            if target_soc_pct < min_soc or target_soc_pct > 100:
                raise ValueError(
                    f"target_soc_pct {target_soc_pct} must be between {min_soc} and 100"
                )

        # Ramp rate check
        if power_kw is not None and asset.current_power_kw is not None:
            max_change = (asset.max_charge_power_kw if asset.max_charge_power_kw else 10.0) * 0.5
            if abs(power_kw - abs(asset.current_power_kw)) > max_change:
                raise ValueError(
                    f"Power change {abs(power_kw - abs(asset.current_power_kw)):.1f} kW "
                    f"exceeds ramp limit of {max_change:.1f} kW"
                )

        # Conflict resolution
        existing_actions = [
            a for a in self.config.battery_actions.values()
            if a.asset_id == asset_id and a.status in ("pending", "acknowledged")
        ]
        if existing_actions:
            if on_conflict == "raise":
                raise ValueError(
                    f"Battery {asset_id} has pending actions; use cancel_and_replace or queue_after"
                )
            elif on_conflict == "cancel_and_replace":
                for a in existing_actions:
                    a.status = "skipped"
            # queue_after: leave existing, new action will queue

        action_id = self._next_action_id()
        action = BatteryAction(
            action_id=action_id,
            asset_id=asset_id,
            status="pending",
            command=command,
            power_kw=power_kw,
            target_soc_pct=target_soc_pct,
            duration_minutes=duration_minutes,
            created_at=self.config.current_time,
        )
        self.config.battery_actions[action_id] = action
        # Auto-advance lifecycle
        self._advance_battery_actions()
        return {"action_id": action_id, "status": action.status}

    @tool
    def set_battery_schedule(self, asset_id: str, slots: List[dict],
                             on_conflict: str = "cancel_and_replace") -> dict:
        """Sets or replaces the battery's dispatch schedule.

        Args:
            asset_id: Battery asset identifier.
            slots: Array of schedule slot dicts with start_time, end_time, command, power_kw, target_soc_pct.
            on_conflict: cancel_and_replace, queue_after.

        Returns:
            Dict with schedule_id and slot count.
        """
        asset = self._get_asset(asset_id)
        if asset.type != "battery":
            raise ValueError(f"Asset {asset_id} is not a battery")
        if len(slots) > 96:
            raise ValueError("Max 96 schedule slots allowed")

        parsed_slots = []
        for s in slots:
            parsed_slots.append(ScheduleSlot(**s))

        if on_conflict == "cancel_and_replace":
            for sch in self.config.dispatch_schedules.values():
                if sch.asset_id == asset_id and sch.status == "active":
                    sch.status = "cancelled"
            new_status = "active"
        elif on_conflict == "queue_after":
            # Check if there's already an active schedule
            has_active = any(
                sch.asset_id == asset_id and sch.status == "active"
                for sch in self.config.dispatch_schedules.values()
            )
            new_status = "queued" if has_active else "active"
        else:
            raise ValueError(f"Unknown on_conflict strategy: {on_conflict}")

        schedule_id = self._next_schedule_id()
        schedule = DispatchSchedule(
            schedule_id=schedule_id,
            asset_id=asset_id,
            status=new_status,
            slots=parsed_slots,
            created_at=self.config.current_time,
        )
        self.config.dispatch_schedules[schedule_id] = schedule
        return {"schedule_id": schedule_id, "slot_count": len(parsed_slots)}

    @tool
    def get_battery_schedule(self, asset_id: str) -> dict:
        """Returns the currently active schedule for a battery.

        Args:
            asset_id: Battery asset identifier.

        Returns:
            Active schedule dict, or dict with no schedule if none found.
        """
        for sch in self.config.dispatch_schedules.values():
            if sch.asset_id == asset_id and sch.status == "active":
                return sch.model_dump()
        return {"asset_id": asset_id, "schedule": None}

    @tool
    def clear_battery_schedule(self, asset_id: str) -> dict:
        """Cancels and removes the current schedule.

        Args:
            asset_id: Battery asset identifier.

        Returns:
            Confirmation dict.
        """
        cleared = False
        for sch in list(self.config.dispatch_schedules.values()):
            if sch.asset_id == asset_id and sch.status == "active":
                sch.status = "cancelled"
                cleared = True
        return {"asset_id": asset_id, "cleared": cleared}

    @tool
    def get_action_status(self, action_id: str) -> dict:
        """Polls the status of an asynchronous dispatch action (auto-advances lifecycle).

        Args:
            action_id: Action identifier from dispatch_battery.

        Returns:
            Dict with action status details.
        """
        action = self.config.battery_actions.get(action_id)
        if not action:
            raise ValueError(f"Action {action_id} not found")
        # Auto-advance lifecycle on poll
        self._advance_battery_actions()
        # Re-fetch to get updated status
        action = self.config.battery_actions.get(action_id)
        return action.model_dump()

    # ------------------------------------------------------------------
    # Tool: Solar Operations
    # ------------------------------------------------------------------

    @tool
    def get_solar_state(self, asset_id: str) -> dict:
        """Returns current solar production state.

        Args:
            asset_id: Solar inverter asset identifier.

        Returns:
            Dict with current_production_kw, daily_yield_kwh, total_yield_kwh.
        """
        asset = self._get_asset(asset_id)
        if asset.type != "solar_inverter":
            raise ValueError(f"Asset {asset_id} is type '{asset.type}', not 'solar_inverter'")
        return {
            "current_production_kw": asset.current_production_kw,
            "daily_yield_kwh": asset.daily_yield_kwh,
            "total_yield_kwh": asset.total_yield_kwh,
            "peak_power_kw": asset.peak_power_kw,
        }

    # ------------------------------------------------------------------
    # Tool: EV Charger Operations
    # ------------------------------------------------------------------

    @tool
    def get_ev_charger_state(self, asset_id: str) -> dict:
        """Returns current EV charger state.

        Args:
            asset_id: EV charger asset identifier.

        Returns:
            Dict with charging_status, session_power_kw, session_energy_kwh.
        """
        # Auto-fault check before returning state
        self._ev_charger_auto_fault_check()
        asset = self._get_asset(asset_id)
        if asset.type != "ev_charger":
            raise ValueError(f"Asset {asset_id} is type '{asset.type}', not 'ev_charger'")
        return {
            "charging_status": asset.charging_status,
            "session_power_kw": asset.session_power_kw,
            "session_energy_kwh": asset.session_energy_kwh,
            "session_start_time": asset.session_start_time,
        }

    @tool
    def set_ev_charger(self, asset_id: str, command: str,
                       power_kw: Optional[float] = None) -> dict:
        """Start or stop EV charging.

        Args:
            asset_id: EV charger asset identifier.
            command: charge, idle.
            power_kw: Charging power cap (null = max).

        Returns:
            Dict with asset_id, new status.
        """
        asset = self._get_asset(asset_id)
        if asset.type != "ev_charger":
            raise ValueError(f"Asset {asset_id} is not an EV charger")
        if command not in ("charge", "idle"):
            raise ValueError(f"Invalid command: {command}")

        # Auto-fault check before acting
        self._ev_charger_auto_fault_check()

        if command == "charge":
            asset.charging_status = "charging"
            asset.session_power_kw = power_kw if power_kw is not None else (asset.max_power_kw or 7.2)
            asset.session_energy_kwh = 0.0
            asset.session_start_time = self.config.current_time
        else:  # idle
            asset.charging_status = "idle"
            asset.session_power_kw = 0.0
            asset.session_start_time = None

        return {"asset_id": asset_id, "charging_status": asset.charging_status}

    # ------------------------------------------------------------------
    # Tool: Meter Operations
    # ------------------------------------------------------------------

    @tool
    def get_meter(self, meter_id: str) -> dict:
        """Returns meter details and latest reading.

        Args:
            meter_id: Unique meter identifier.

        Returns:
            Dict with meter details.
        """
        meter = self.config.meters.get(meter_id)
        if not meter:
            raise ValueError(f"Meter {meter_id} not found")
        return meter.model_dump()

    @tool
    def list_meters(self, site_id: Optional[str] = None,
                    status: Optional[str] = None) -> dict:
        """Lists meters for a site or all.

        Args:
            site_id: Filter by site.
            status: Filter by status.

        Returns:
            Dict with items list.
        """
        items = list(self.config.meters.values())
        if site_id:
            items = [m for m in items if m.site_id == site_id]
        if status:
            items = [m for m in items if m.status == status]
        items.sort(key=lambda m: m.meter_id)
        return {"items": [m.model_dump() for m in items]}

    @tool
    def get_meter_readings(self, meter_id: str, start_time: str, end_time: str,
                           granularity_minutes: int) -> dict:
        """Returns interval reading data for the time range.

        Args:
            meter_id: Meter identifier.
            start_time: ISO 8601 start.
            end_time: ISO 8601 end.
            granularity_minutes: Must match meter interval.

        Returns:
            Dict with readings list.
        """
        meter = self.config.meters.get(meter_id)
        if not meter:
            raise ValueError(f"Meter {meter_id} not found")
        if meter.status != "active":
            raise ValueError(f"Meter {meter_id} is not active")
        if granularity_minutes != meter.interval_minutes:
            raise ValueError(
                f"Granularity {granularity_minutes} does not match meter interval {meter.interval_minutes}"
            )

        self._prune_readings()

        readings = [
            r for r in self.config.meter_readings.values()
            if r.meter_id == meter_id and r.start_time >= start_time and r.end_time <= end_time
        ]
        readings.sort(key=lambda r: r.start_time)
        return {"readings": [r.model_dump() for r in readings]}

    @tool
    def get_site_energy_summary(self, site_id: str, date: str) -> dict:
        """Daily energy summary for a site. Requires tariff assignment.

        Args:
            site_id: Site identifier.
            date: Date in YYYY-MM-DD format.

        Returns:
            Dict with total_import_kwh, total_export_kwh, net_kwh, peak_import_kw,
            peak_export_kw, estimated_cost.
        """
        site = self._get_site(site_id)
        if not site.tariff_id:
            raise ValueError(f"Site {site_id} has no tariff assigned")

        self._prune_readings()

        meters = self._get_site_meters(site_id)
        total_import = 0.0
        total_export = 0.0
        peak_import = 0.0
        peak_export = 0.0

        for meter in meters:
            for r in self.config.meter_readings.values():
                if r.meter_id == meter.meter_id and r.start_time.startswith(date):
                    if meter.direction in ("net", "consumption_only"):
                        total_import += r.import_kwh
                        total_export += r.export_kwh
                    if meter.direction in ("net", "production_only"):
                        total_export += r.export_kwh
                    # Peak tracking via reading power values
                    if r.import_kwh > 0 and meter.interval_minutes > 0:
                        power_kw = r.import_kwh / (meter.interval_minutes / 60.0)
                        peak_import = max(peak_import, power_kw)
                    if r.export_kwh > 0 and meter.interval_minutes > 0:
                        power_kw = r.export_kwh / (meter.interval_minutes / 60.0)
                        peak_export = max(peak_export, power_kw)

        net_kwh = total_import - total_export

        # Estimate cost using tariff
        tariff = self._get_tariff(site.tariff_id)
        off_peak_cost = total_import * tariff.off_peak_kwh_rate
        peak_cost = total_import * tariff.peak_kwh_rate
        estimated_cost = off_peak_cost + peak_cost + tariff.monthly_fee / 30.0

        # Net metering cap: month-to-date comparison
        month_prefix = date[:7]
        first_of_month = month_prefix + "-01"
        mtd_import = 0.0
        mtd_export = 0.0
        for meter in meters:
            for r in self.config.meter_readings.values():
                if r.meter_id == meter.meter_id and r.start_time >= first_of_month and r.start_time <= self.config.current_time:
                    if meter.direction in ("net", "consumption_only"):
                        mtd_import += r.import_kwh
                        mtd_export += r.export_kwh
                    if meter.direction in ("net", "production_only"):
                        mtd_export += r.export_kwh

        if site.net_metering_enabled and mtd_export > 1.1 * mtd_import and mtd_import > 0:
            export_credit = total_export * tariff.net_export_rate * 0.5
        else:
            export_credit = total_export * tariff.net_export_rate

        estimated_cost -= export_credit
        estimated_cost = max(0.0, estimated_cost)

        return {
            "total_import_kwh": round(total_import, 3),
            "total_export_kwh": round(total_export, 3),
            "net_kwh": round(net_kwh, 3),
            "peak_import_kw": round(peak_import, 3),
            "peak_export_kw": round(peak_export, 3),
            "estimated_cost": round(estimated_cost, 2),
        }

    @tool
    def get_live_site_flow(self, site_id: str) -> dict:
        """Returns real-time power flow for a site.

        Args:
            site_id: Site identifier.

        Returns:
            Dict with live power flow values.
        """
        site = self._get_site(site_id)
        assets = [a for a in self.config.assets.values() if a.site_id == site_id]

        battery_power = 0.0
        solar_power = 0.0
        ev_power = 0.0

        for a in assets:
            if a.type == "battery" and a.current_power_kw:
                battery_power += a.current_power_kw
            if a.type == "solar_inverter" and a.current_production_kw:
                solar_power += a.current_production_kw
            if a.type == "ev_charger" and a.session_power_kw:
                ev_power += a.session_power_kw if a.charging_status == "charging" else 0.0

        net_import = 0.0
        for meter in self._get_site_meters(site_id):
            net_import += meter.reading

        return {
            "site_id": site_id,
            "solar_generation_kw": round(solar_power, 3),
            "battery_power_kw": round(battery_power, 3),
            "ev_charging_kw": round(ev_power, 3),
            "net_import_kw": round(net_import, 3),
        }

    # ------------------------------------------------------------------
    # Tool: Demand Response Program Management
    # ------------------------------------------------------------------

    @tool
    def create_dr_program(self, name: str, utility_id: str, program_type: str,
                          min_reduction_kw: float,
                          max_events_per_year: int,
                          max_event_duration_hours: float,
                          notification_lead_minutes: int,
                          penalty_for_non_compliance: float,
                          incentive_rate: float) -> dict:
        """Creates a new demand response program.

        Args:
            name: Program name (1-200 chars).
            utility_id: Sponsoring utility.
            program_type: price, incentive, capacity, reserve.
            min_reduction_kw: Minimum load reduction (>=0).
            max_events_per_year: Max events per site per year (1-365).
            max_event_duration_hours: Max event duration (0.5-24.0).
            notification_lead_minutes: Minimum advance notice (1-1440).
            penalty_for_non_compliance: Penalty $/kWh shortfall.
            incentive_rate: Incentive $/kWh reduced.

        Returns:
            Created DemandResponseProgram dict.
        """
        program_id = self._next_program_id()
        program = DemandResponseProgram(
            program_id=program_id,
            name=name,
            utility_id=utility_id,
            program_type=program_type,
            status="draft",
            min_reduction_kw=min_reduction_kw,
            max_events_per_year=max_events_per_year,
            max_event_duration_hours=max_event_duration_hours,
            notification_lead_minutes=notification_lead_minutes,
            penalty_for_non_compliance=penalty_for_non_compliance,
            incentive_rate=incentive_rate,
            created_at=self.config.current_time,
        )
        self.config.dr_programs[program_id] = program
        return program.model_dump()

    @tool
    def list_dr_programs(self, utility_id: Optional[str] = None,
                         status: Optional[str] = None) -> dict:
        """Lists DR programs with optional filters.

        Args:
            utility_id: Filter by utility.
            status: Filter by status.

        Returns:
            Dict with items list.
        """
        items = list(self.config.dr_programs.values())
        if utility_id:
            items = [p for p in items if p.utility_id == utility_id]
        if status:
            items = [p for p in items if p.status == status]
        items.sort(key=lambda p: p.program_id)
        return {"items": [p.model_dump() for p in items]}

    @tool
    def get_dr_program(self, program_id: str) -> dict:
        """Returns DR program details.

        Args:
            program_id: Program identifier.

        Returns:
            Program dict.
        """
        prog = self._get_program(program_id)
        return prog.model_dump()

    @tool
    def enroll_site_in_program(self, site_id: str, program_id: str) -> dict:
        """Enrolls a site in a DR program.

        Args:
            site_id: Site identifier.
            program_id: Program identifier.

        Returns:
            Dict with site_id, program_id, status.
        """
        site = self._get_site(site_id)
        prog = self._get_program(program_id)
        if site.status != "active":
            raise ValueError(f"Site {site_id} is not active")
        if prog.status != "active":
            raise ValueError(f"Program {program_id} is not active")

        enrollments = self.config.site_enrollments.get(site_id, [])
        if program_id in enrollments:
            raise ValueError(f"Site {site_id} is already enrolled in program {program_id}")

        # Enforce max 10 enrollments per site
        if len(enrollments) >= 10:
            raise ValueError(f"Site {site_id} already has {len(enrollments)} enrollments (max 10)")

        # Check dispatchable capacity for load-reduction programs
        if prog.program_type in ("capacity", "reserve", "incentive"):
            assets = [a for a in self.config.assets.values() if a.site_id == site_id]
            has_dispatchable = any(
                a.type in ("battery", "ev_charger", "hvac") for a in assets
            )
            if not has_dispatchable:
                raise ValueError(
                    f"Site {site_id} has no dispatchable assets (battery, EV charger, HVAC); "
                    f"cannot enroll in {prog.program_type} program requiring load reduction"
                )

        # Add enrollment
        self.config.site_enrollments.setdefault(site_id, []).append(program_id)
        self.config.program_enrollments.setdefault(program_id, []).append(site_id)
        return {"site_id": site_id, "program_id": program_id, "status": "enrolled"}

    @tool
    def unenroll_site_from_program(self, site_id: str, program_id: str) -> dict:
        """Unenrolls a site from a DR program.

        Args:
            site_id: Site identifier.
            program_id: Program identifier.

        Returns:
            Dict confirming unenrollment.
        """
        enrollments = self.config.site_enrollments.get(site_id, [])
        if program_id not in enrollments:
            raise ValueError(f"Site {site_id} is not enrolled in program {program_id}")

        # Check for active events
        for event in self.config.dr_events.values():
            if event.program_id == program_id and site_id in event.site_ids:
                if event.status in ("scheduled", "active"):
                    raise ValueError(
                        f"Site {site_id} has active event {event.event_id} in program {program_id}; "
                        "cannot unenroll"
                    )

        self.config.site_enrollments[site_id].remove(program_id)
        self.config.program_enrollments[program_id].remove(site_id)
        return {"site_id": site_id, "program_id": program_id, "status": "unenrolled"}

    # ------------------------------------------------------------------
    # Tool: DR Event Management
    # ------------------------------------------------------------------

    @tool
    def create_dr_event(self, program_id: str, site_ids: List[str],
                        start_time: str, end_time: str,
                        target_reduction_kw: float,
                        payload_type: str = "LOAD_SHED",
                        payload_value: Optional[float] = None) -> dict:
        """Creates a DR event for specific enrolled sites.

        Args:
            program_id: Program identifier.
            site_ids: List of site identifiers.
            start_time: ISO 8601 start.
            end_time: ISO 8601 end.
            target_reduction_kw: Load reduction target per site.
            payload_type: PRICE, LOAD_SHED, CAPACITY.
            payload_value: Price or load value.

        Returns:
            Created DR event dict.
        """
        prog = self._get_program(program_id)
        if prog.status not in ("active",):
            raise ValueError(f"Program {program_id} is not active")

        if payload_value is None:
            payload_value = target_reduction_kw

        # Validate all sites are enrolled
        for sid in site_ids:
            site = self._get_site(sid)
            enrollments = self.config.site_enrollments.get(sid, [])
            if program_id not in enrollments:
                raise ValueError(f"Site {sid} is not enrolled in program {program_id}")

            # Check concurrent event cap (max 3)
            concurrent = self._count_concurrent_dr_events(sid, start_time, end_time)
            if concurrent >= 3:
                raise ValueError(f"Site {sid} already has {concurrent} concurrent DR events")

            # Check annual cap
            year = self._parse_year(start_time)
            yearly_count = self._count_site_events_in_year(sid, year)
            if yearly_count >= prog.max_events_per_year:
                raise ValueError(
                    f"Site {sid} has already had {yearly_count} events in {year}, "
                    f"max is {prog.max_events_per_year}"
                )

        # Validate notification lead time
        lead_minutes = self._iso_to_minutes_diff(self.config.current_time, start_time)
        if lead_minutes < prog.notification_lead_minutes:
            raise ValueError(
                f"Notification lead time of {lead_minutes} minutes is less than "
                f"required {prog.notification_lead_minutes} minutes"
            )

        # Validate start > current_time
        if start_time <= self.config.current_time:
            raise ValueError(
                f"Start time {start_time} must be after current time {self.config.current_time}"
            )

        # Validate end_time > start_time
        if end_time <= start_time:
            raise ValueError("end_time must be after start_time")

        # Validate max duration
        duration_hours = self._iso_to_hours_diff(start_time, end_time)
        if duration_hours > prog.max_event_duration_hours:
            raise ValueError(
                f"Event duration {duration_hours:.1f}h exceeds program max {prog.max_event_duration_hours}h"
            )

        # Validate each site has sufficient battery capacity for the target reduction
        for sid in site_ids:
            site_assets = [a for a in self.config.assets.values() if a.site_id == sid]
            total_discharge_power = sum(
                a.max_discharge_power_kw or 0.0 for a in site_assets if a.type == "battery"
            )
            if total_discharge_power < target_reduction_kw:
                raise ValueError(
                    f"Site {sid} total battery discharge capacity ({total_discharge_power:.1f} kW) "
                    f"is less than target reduction ({target_reduction_kw:.1f} kW)"
                )

        # DR event takes priority: cancel overlapping battery schedule slots
        self._cancel_overlapping_schedule_slots(start_time, end_time, site_ids)

        event_id = self._next_event_id()
        event = DREvent(
            event_id=event_id,
            program_id=program_id,
            site_ids=site_ids,
            status="scheduled",
            start_time=start_time,
            end_time=end_time,
            target_reduction_kw=target_reduction_kw,
            payload_type=payload_type,
            payload_value=payload_value,
            created_at=self.config.current_time,
        )
        self.config.dr_events[event_id] = event

        # Initialize opt status for each site
        opt_map: Dict[str, str] = {}
        for sid in site_ids:
            opt_map[sid] = "pending"
        self.config.event_site_opt_status[event_id] = opt_map

        # Increment site event counts
        year = self._parse_year(start_time)
        for sid in site_ids:
            self._increment_site_event_count(sid, year)

        return event.model_dump()

    @tool
    def get_dr_event(self, event_id: str) -> dict:
        """Returns event details, site opt statuses, and actual reduction.

        Args:
            event_id: Event identifier.

        Returns:
            Dict with event details, site opt status map.
        """
        event = self._get_event(event_id)
        result = event.model_dump()
        result["site_opt_statuses"] = self.config.event_site_opt_status.get(event_id, {})
        return result

    @tool
    def list_dr_events(self, program_id: Optional[str] = None,
                       site_id: Optional[str] = None,
                       status: Optional[str] = None,
                       from_time: Optional[str] = None,
                       to_time: Optional[str] = None) -> dict:
        """Lists DR events with optional filters.

        Args:
            program_id: Filter by program.
            site_id: Filter by site.
            status: Filter by status.
            from_time: Filter events starting at or after this time.
            to_time: Filter events ending at or before this time.

        Returns:
            Dict with items list.
        """
        items = list(self.config.dr_events.values())
        if program_id:
            items = [e for e in items if e.program_id == program_id]
        if site_id:
            items = [e for e in items if site_id in e.site_ids]
        if status:
            items = [e for e in items if e.status == status]
        if from_time:
            items = [e for e in items if e.start_time >= from_time]
        if to_time:
            items = [e for e in items if e.end_time <= to_time]
        items.sort(key=lambda e: e.start_time)
        return {"items": [e.model_dump() for e in items]}

    @tool
    def opt_site_in_event(self, event_id: str, site_id: str) -> dict:
        """Opts a site into a DR event (overrides pending opt-out status).

        Args:
            event_id: Event identifier.
            site_id: Site identifier.

        Returns:
            Dict confirming opt status.
        """
        event = self._get_event(event_id)
        opt_map = self.config.event_site_opt_status.get(event_id, {})
        if site_id not in opt_map:
            raise ValueError(f"Site {site_id} is not part of event {event_id}")
        opt_map[site_id] = "opted_in"
        return {"event_id": event_id, "site_id": site_id, "opt_status": "opted_in"}

    @tool
    def opt_site_out_event(self, event_id: str, site_id: str) -> dict:
        """Opts a site out of a DR event (opts out of participation).

        Args:
            event_id: Event identifier.
            site_id: Site identifier.

        Returns:
            Dict confirming opt status.
        """
        event = self._get_event(event_id)
        opt_map = self.config.event_site_opt_status.get(event_id, {})
        if site_id not in opt_map:
            raise ValueError(f"Site {site_id} is not part of event {event_id}")
        opt_map[site_id] = "opted_out"
        return {"event_id": event_id, "site_id": site_id, "opt_status": "opted_out"}

    @tool
    def cancel_dr_event(self, event_id: str) -> dict:
        """Cancels a DR event.

        Args:
            event_id: Event identifier.

        Returns:
            Confirmation dict.
        """
        event = self._get_event(event_id)
        if event.status in ("completed", "expired", "cancelled"):
            raise ValueError(f"Event {event_id} is already '{event.status}'")
        event.status = "cancelled"
        return {"event_id": event_id, "status": "cancelled"}

    @tool
    def activate_dr_event(self, event_id: str) -> dict:
        """Transitions a DR event from scheduled to active status.

        Args:
            event_id: Event identifier.

        Returns:
            Dict with event_id and new status.
        """
        event = self._get_event(event_id)
        if event.status != "scheduled":
            raise ValueError(
                f"Event {event_id} status is '{event.status}'; can only activate scheduled events"
            )
        if event.start_time > self.config.current_time:
            raise ValueError(
                f"Event {event_id} starts at {event.start_time}, which is after current time "
                f"{self.config.current_time}"
            )
        event.status = "active"
        return {"event_id": event_id, "status": "active"}

    @tool
    def report_event_results(self, event_id: str) -> dict:
        """Calculates actual reduction from meter readings. Requires 80% meter data coverage.

        Args:
            event_id: Event identifier.

        Returns:
            Dict with actual_reduction_kw, penalty, incentive earned.
        """
        event = self._get_event(event_id)
        self._prune_readings()
        if event.status != "active":
            if event.status not in ("completed", "expired", "active"):
                raise ValueError(f"Event {event_id} status is '{event.status}'; cannot report")

        event.status = "completed"
        prog = self._get_program(event.program_id)

        total_actual_reduction = 0.0
        total_penalty = 0.0
        total_incentive = 0.0
        coverage_ok = True

        for sid in event.site_ids:
            meters = self._get_site_meters(sid)
            if not meters:
                continue

            readings_in_window = []
            for meter in meters:
                for r in self.config.meter_readings.values():
                    if r.meter_id == meter.meter_id and r.start_time >= event.start_time and r.end_time <= event.end_time:
                        if r.quality != "invalid":
                            readings_in_window.append(r)

            # Coverage check: need at least 80% of expected intervals
            expected_intervals = 0
            try:
                dur_hours = self._iso_to_hours_diff(event.start_time, event.end_time)
                dur_hours = max(1, dur_hours)
                for meter in meters:
                    expected_intervals += int(dur_hours * 60 / max(meter.interval_minutes, 1))
            except Exception:
                expected_intervals = len(readings_in_window)

            if expected_intervals > 0 and len(readings_in_window) < 0.8 * expected_intervals:
                coverage_ok = False
                continue

            # Baseline: average net import during same hours on previous day
            baseline_import = 0.0
            baseline_count = 0
            for meter in meters:
                all_readings = sorted(
                    [r for r in self.config.meter_readings.values()
                     if r.meter_id == meter.meter_id and r.quality != "invalid"
                     and r.end_time < event.start_time],
                    key=lambda x: x.end_time, reverse=True
                )
                baseline_readings = all_readings[:5]
                for br in baseline_readings:
                    baseline_import += br.import_kwh
                    baseline_count += 1

            avg_baseline_kw = (baseline_import / max(baseline_count, 1)) * 60.0 / max(meters[0].interval_minutes if meters else 15, 1)

            # Actual import during event
            actual_import = sum(r.import_kwh for r in readings_in_window)
            total_reading_minutes = sum(
                meters[0].interval_minutes if meters else 15
                for _ in readings_in_window
            )
            actual_kw = actual_import / max(total_reading_minutes / 60.0, 0.1)

            reduction = avg_baseline_kw - actual_kw
            if reduction < 0:
                reduction = 0

            site_reduction = reduction
            total_actual_reduction += site_reduction

            # Penalty if reduction < 80% of target
            if site_reduction < 0.8 * event.target_reduction_kw:
                shortfall = event.target_reduction_kw - site_reduction
                penalty_amount = shortfall * prog.penalty_for_non_compliance
                total_penalty += penalty_amount

            # Incentive
            incentive = site_reduction * prog.incentive_rate
            total_incentive += incentive

        if not coverage_ok:
            raise ValueError(
                "Insufficient meter data coverage for event (needs >= 80%)"
            )

        event.actual_reduction_kw = total_actual_reduction

        return {
            "event_id": event_id,
            "actual_reduction_kw": round(total_actual_reduction, 3),
            "total_penalty": round(total_penalty, 2),
            "total_incentive": round(total_incentive, 2),
            "coverage_ok": coverage_ok,
        }

    # ------------------------------------------------------------------
    # Tool: Tariff Management
    # ------------------------------------------------------------------

    @tool
    def create_tariff(self, name: str, utility_id: str, customer_class: str,
                      peak_kwh_rate: float, off_peak_kwh_rate: float,
                      partial_peak_kwh_rate: float,
                      peak_periods: List[dict],
                      demand_charge_kw: float = 0.0,
                      net_export_rate: float = None,
                      monthly_fee: float = 0.0,
                      effective_date: str = None,
                      expiration_date: Optional[str] = None) -> dict:
        """Creates a new tariff. Name must be unique per utility.

        Args:
            name: Tariff name.
            utility_id: Issuing utility.
            customer_class: residential, commercial, industrial.
            peak_kwh_rate: Peak rate.
            off_peak_kwh_rate: Off-peak rate.
            partial_peak_kwh_rate: Partial-peak rate.
            peak_periods: Schedule periods list.
            demand_charge_kw: Demand charge per kW.
            net_export_rate: Export rate.
            monthly_fee: Monthly service fee.
            effective_date: Effective date (ISO 8601).
            expiration_date: Expiration date (ISO 8601), nullable.

        Returns:
            Created Tariff dict.
        """
        if net_export_rate is None:
            net_export_rate = off_peak_kwh_rate
        if effective_date is None:
            effective_date = self._parse_iso_date(self.config.current_time)

        # Check uniqueness per utility
        ut_map = self.config.tariff_names_by_utility.get(utility_id, {})
        if name in ut_map:
            raise ValueError(f"Tariff name '{name}' already exists for utility '{utility_id}'")

        if utility_id not in self.config.tariff_names_by_utility:
            self.config.tariff_names_by_utility[utility_id] = {}

        parsed_periods = [PeakPeriod(**p) for p in peak_periods]

        tariff_id = self._next_tariff_id()
        tariff = Tariff(
            tariff_id=tariff_id,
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
        self.config.tariffs[tariff_id] = tariff
        self.config.tariff_names_by_utility[utility_id][name] = tariff_id
        return tariff.model_dump()

    @tool
    def get_tariff(self, tariff_id: str) -> dict:
        """Retrieves tariff details.

        Args:
            tariff_id: Tariff identifier.

        Returns:
            Tariff dict.
        """
        tariff = self._get_tariff(tariff_id)
        return tariff.model_dump()

    @tool
    def list_tariffs(self, utility_id: Optional[str] = None,
                     customer_class: Optional[str] = None) -> dict:
        """Lists available tariffs.

        Args:
            utility_id: Filter by utility.
            customer_class: Filter by customer class.

        Returns:
            Dict with items list.
        """
        items = list(self.config.tariffs.values())
        if utility_id:
            items = [t for t in items if t.utility_id == utility_id]
        if customer_class:
            items = [t for t in items if t.customer_class == customer_class]
        items.sort(key=lambda t: t.tariff_id)
        return {"items": [t.model_dump() for t in items]}

    # ------------------------------------------------------------------
    # Tool: Alert Management
    # ------------------------------------------------------------------

    @tool
    def list_alerts(self, site_id: Optional[str] = None,
                    severity: Optional[str] = None,
                    alert_type: Optional[str] = None,
                    resolved: bool = False,
                    page: int = 1, per_page: int = 20) -> dict:
        """Paginated list of unresolved alerts with optional filters.

        Args:
            site_id: Filter by site.
            severity: Filter by severity.
            alert_type: Filter by alert category.
            resolved: Whether to show resolved alerts (default False).
            page: Page number (1-based).
            per_page: Items per page.

        Returns:
            Dict with items, page, per_page, total.
        """
        items = list(self.config.alerts.values())
        if not resolved:
            items = [a for a in items if not a.resolved]
        if site_id:
            items = [a for a in items if a.site_id == site_id]
        if severity:
            items = [a for a in items if a.severity == severity]
        if alert_type:
            items = [a for a in items if a.alert_type == alert_type]
        items.sort(key=lambda a: a.created_at, reverse=True)
        total = len(items)
        start = (page - 1) * per_page
        end = start + per_page
        page_items = [a.model_dump() for a in items[start:end]]
        return {"items": page_items, "page": page, "per_page": per_page, "total": total}

    @tool
    def acknowledge_alert(self, alert_id: str) -> dict:
        """Acknowledges an alert.

        Args:
            alert_id: Alert identifier.

        Returns:
            Updated Alert dict.
        """
        alert = self.config.alerts.get(alert_id)
        if not alert:
            raise ValueError(f"Alert {alert_id} not found")
        alert.acknowledged = True
        return alert.model_dump()


TOOL_CLASS = GridFlow

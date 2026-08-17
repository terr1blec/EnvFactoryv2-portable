"""
SeismicWatch — a volcano observatory monitoring simulation.

The agent acts as a scientist managing a network of monitoring stations at
an active stratovolcano ("Mount Thalassa"). The volcano has a hidden internal
state that progresses through distinct phases. The agent must infer the hidden
phase from evolving patterns across multiple data streams and issue the
appropriate alert level (GREEN/YELLOW/ORANGE/RED) at the right times.
"""

import json
import random
from typing import Dict, List, Optional

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# =============================================================================
# Database Schema — Pydantic v2 models
# =============================================================================

class Volcano(BaseModel):
    """The volcano entity — central state of the simulation."""
    name: str = Field(default="Mount Thalassa", description="Fixed volcano name")
    alert_level: str = Field(default="GREEN", description="Current alert level: GREEN, YELLOW, ORANGE, RED")
    alert_correctness: float = Field(default=100.0, ge=0.0, le=100.0, description="Score 0–100; drops if alert level mismatches hidden phase")
    tick: int = Field(default=0, ge=0, le=720, description="Current simulation hour (0–720)")
    is_active: bool = Field(default=True, description="True until win/loss/call limit reached")
    total_calls: int = Field(default=0, ge=0, le=300, description="Total tool calls made")
    call_limit: int = Field(default=300, ge=1, description="Maximum allowed tool calls")
    operational_budget: float = Field(default=1000.0, ge=0.0, description="Budget for operations")
    hidden_phase: str = Field(default="quiescent", description="Hidden internal phase")
    magma_pressure: float = Field(default=0.0, ge=0.0, le=100.0, description="Hidden magma pressure")
    seal_integrity: float = Field(default=0.0, ge=0.0, le=1.0, description="Hidden seal integrity")
    gas_accumulation: float = Field(default=0.0, ge=0.0, le=100.0, description="Hidden gas trapped below seal")
    deformation_rate: float = Field(default=0.0, description="Hidden inflation rate in mm/day")
    cumulative_inflation: float = Field(default=0.0, description="Hidden total inflation in cm")
    last_eruption_day: int = Field(default=-1, description="Hidden day of last eruption")
    eruption_forecast_remaining: int = Field(default=0, description="Hidden countdown ticks until eruption (pre_eruptive)")
    volcano_type: str = Field(default="stratovolcano", description="Fixed volcano type")
    last_budget_replenish_tick: int = Field(default=0, description="Tick when budget was last replenished")
    event_counter: int = Field(default=0, description="Counter for generating event IDs")
    mission_counter: int = Field(default=0, description="Counter for generating mission IDs")
    temp_station_counter: int = Field(default=0, description="Counter for temp station IDs")
    weather: str = Field(default="clear", description="Current weather: clear, cloudy, rainy, stormy")
    weather_forecast_tick: int = Field(default=0, description="Tick when weather was last forecast")
    mission_in_progress: bool = Field(default=False, description="Whether a flight mission is currently in progress")
    phase_start_tick: int = Field(default=0, description="Tick when current phase started")
    quiescent_to_intrusion_threshold: int = Field(default=48, description="Tick threshold for quiescent→deep_intrusion transition")


class SeismicStation(BaseModel):
    """A seismic monitoring station."""
    station_id: str = Field(..., description="Unique identifier, e.g., 'THAL-01'")
    name: str = Field(..., description="Descriptive name")
    type: str = Field(..., description="'broadband' or 'short_period'")
    status: str = Field(default="operational", description="'operational', 'degraded', or 'offline'")
    earthquake_rate: float = Field(default=0.0, ge=0.0, description="Micro-earthquakes per hour (visible)")
    earthquake_rate_trend: str = Field(default="stable", description="'stable', 'increasing', 'decreasing', 'surge' (visible)")
    earthquake_types: List[str] = Field(default=["vt"], description="List of earthquake type strings (visible)")
    rsam_level: float = Field(default=0.0, ge=0.0, le=100.0, description="Real-time seismic amplitude (visible)")
    rsam_trend: str = Field(default="stable", description="'stable', 'rising', 'falling', 'erratic' (visible)")
    tremor_detected: bool = Field(default=False, description="True when continuous tremor present (visible)")
    noise_level: float = Field(default=0.1, ge=0.0, le=1.0, description="Noise level 0.0–1.0 (visible qualitatively)")
    clock_drift_ms: float = Field(default=0.0, ge=0.0, le=50.0, description="Hidden clock drift in ms")
    tremor_frequency_hz: float = Field(default=0.0, description="Hidden tremor frequency in Hz")
    last_gps_sync_tick: int = Field(default=-100, description="Hidden tick of last GPS sync")
    x: float = Field(..., description="Grid coordinate X")
    y: float = Field(..., description="Grid coordinate Y")
    drift_rate_ms_per_tick: float = Field(default=0.8, description="Hidden drift accumulation rate")
    degradation_chance_per_tick: float = Field(default=0.005, description="Hidden degradation probability per tick")
    earthquake_rate_history: List[float] = Field(default=[], description="Recent earthquake rate history for trend calculation")


class GpsStation(BaseModel):
    """A GPS deformation monitoring station."""
    station_id: str = Field(..., description="Unique identifier, e.g., 'GPS-01'")
    name: str = Field(..., description="Descriptive name")
    status: str = Field(default="operational", description="'operational', 'degraded', or 'offline'")
    displacement_north_mm: float = Field(default=0.0, description="Cumulative north displacement (visible)")
    displacement_east_mm: float = Field(default=0.0, description="Cumulative east displacement (visible)")
    displacement_vertical_mm: float = Field(default=0.0, description="Cumulative vertical displacement (visible)")
    inflation_rate_mm_per_day: float = Field(default=0.0, description="Inflation rate in mm/day (visible)")
    noise_level: float = Field(default=0.1, ge=0.0, le=1.0, description="Noise level (visible qualitatively)")
    is_continuous: bool = Field(default=True, description="If true, streams data every tick")


class GasSensor(BaseModel):
    """A gas monitoring sensor."""
    sensor_id: str = Field(..., description="Unique identifier, e.g., 'GAS-01'")
    name: str = Field(..., description="Descriptive name")
    type: str = Field(..., description="'so2', 'co2', or 'h2s'")
    status: str = Field(default="operational", description="'operational' or 'offline'")
    reading_ppm: float = Field(default=0.0, ge=0.0, description="Current gas concentration in ppm (visible)")
    reading_trend: str = Field(default="stable", description="'stable', 'rising', 'falling', 'spike' (visible)")
    is_ground_based: bool = Field(default=True, description="If false, requires flight mission to collect")
    baseline_ppm: float = Field(default=0.0, description="Hidden baseline concentration")
    reading_history: List[float] = Field(default=[], description="Recent reading history for trend")


class Tiltmeter(BaseModel):
    """A tiltmeter monitoring ground deformation."""
    tiltmeter_id: str = Field(..., description="Unique identifier, e.g., 'TILT-01'")
    name: str = Field(..., description="Descriptive name")
    status: str = Field(default="operational", description="'operational', 'offline', or 'drifted'")
    tilt_radial_microradians: float = Field(default=0.0, description="Tilt away from summit in microradians (visible)")
    tilt_trend: str = Field(default="stable", description="'stable', 'inflating', 'deflating' (visible)")
    calibration_drift: float = Field(default=0.0, ge=0.0, le=0.05, description="Hidden calibration drift")


class Webcam(BaseModel):
    """A webcam monitoring the volcano."""
    webcam_id: str = Field(..., description="Unique identifier, e.g., 'CAM-01'")
    name: str = Field(..., description="Descriptive name")
    status: str = Field(default="operational", description="'operational', 'obscured', or 'offline'")
    visible_activity: Optional[str] = Field(default=None, description="Visible activity: steaming, ash_puffs, glow, eruption_column")
    is_daytime: bool = Field(default=True, description="Derived from tick")


class Event(BaseModel):
    """A notable event in the simulation."""
    event_id: str = Field(..., description="Auto-generated unique identifier")
    tick: int = Field(..., description="Simulation hour when the event occurred")
    type: str = Field(..., description="Event type string")
    description: str = Field(..., description="Human-readable narrative")
    stations_involved: List[str] = Field(default=[], description="List of station IDs involved")


class FlightMission(BaseModel):
    """A flight mission for gas surveys or station deployment."""
    mission_id: str = Field(..., description="Auto-generated unique identifier")
    status: str = Field(default="planned", description="'planned', 'in_progress', 'completed', 'aborted'")
    gas_measurements: Dict[str, float] = Field(default={}, description="Gas readings on completion")
    cost: float = Field(default=50.0, description="Budget cost")
    requires_good_weather: bool = Field(default=True, description="Aborts if weather is bad")


class TemporaryStation(BaseModel):
    """A temporarily deployed seismic station."""
    station_id: str = Field(..., description="Unique identifier, e.g., 'TEMP-01'")
    name: str = Field(..., description="Descriptive name")
    location: str = Field(..., description="Deployment location")
    deploy_tick: int = Field(..., description="Tick when deployed")
    lifetime_ticks: int = Field(default=168, description="Duration in ticks before auto-removal")
    status: str = Field(default="operational", description="'operational', 'degraded', or 'offline'")
    earthquake_rate: float = Field(default=0.0, description="Micro-earthquakes per hour")
    earthquake_rate_trend: str = Field(default="stable", description="Trend")
    earthquake_types: List[str] = Field(default=["vt"], description="Earthquake types")
    rsam_level: float = Field(default=0.0, description="Seismic amplitude")
    rsam_trend: str = Field(default="stable", description="RSAM trend")
    tremor_detected: bool = Field(default=False, description="Tremor flag")
    noise_level: float = Field(default=0.1, description="Noise level")
    clock_drift_ms: float = Field(default=0.0, description="Clock drift")
    last_gps_sync_tick: int = Field(default=-100, description="Last GPS sync tick")
    drift_rate_ms_per_tick: float = Field(default=1.2, description="Drift rate")


class SeismicWatchState(BaseModel):
    """Top-level state model for the SeismicWatch environment."""
    volcano: Volcano = Field(default=Volcano(), description="Volcano state")
    seismic_stations: Dict[str, SeismicStation] = Field(default={}, description="Seismic stations keyed by station_id")
    gps_stations: Dict[str, GpsStation] = Field(default={}, description="GPS stations keyed by station_id")
    gas_sensors: Dict[str, GasSensor] = Field(default={}, description="Gas sensors keyed by sensor_id")
    tiltmeters: Dict[str, Tiltmeter] = Field(default={}, description="Tiltmeters keyed by tiltmeter_id")
    webcams: Dict[str, Webcam] = Field(default={}, description="Webcams keyed by webcam_id")
    events: List[Event] = Field(default=[], description="Event log")
    missions: List[FlightMission] = Field(default=[], description="Flight missions")
    temp_stations: Dict[str, TemporaryStation] = Field(default={}, description="Temporary seismic stations")
    notes: List[str] = Field(default=[], description="Observatory notes log")
    seed: int = Field(default=42, description="Random seed for deterministic simulation")
    rng_state: str = Field(default="", description="Serialized RNG state for determinism (JSON-encoded tuple)")
    last_alert_set_tick: int = Field(default=-1, description="Tick when alert was last explicitly set")
    pending_alert_level: Optional[str] = Field(default=None, description="Alert level to evaluate on next time advance")


DATABASE_SCHEMA = [
    Volcano, SeismicStation, GpsStation, GasSensor, Tiltmeter, Webcam,
    Event, FlightMission, TemporaryStation, SeismicWatchState,
]


# =============================================================================
# Environment Class
# =============================================================================

class SeismicWatch:
    """Volcano observatory monitoring simulation.

    The agent manages a network of monitoring stations at Mount Thalassa,
    a simulated stratovolcano. The volcano has a hidden internal state that
    progresses through phases. The agent must infer the phase from observable
    data streams and set the appropriate alert level.
    """

    STATION_DEGRADATION_NAMES = {
        "THAL-01": ("North Flank", "broadband", 5, 8, 0.8, 0.005),
        "THAL-02": ("South Flank", "broadband", 5, 2, 0.6, 0.003),
        "THAL-03": ("East Ridge", "short_period", 8, 5, 1.5, 0.008),
        "THAL-04": ("West Valley", "short_period", 2, 5, 1.2, 0.007),
        "THAL-05": ("Summit Dome", "broadband", 5, 5, 0.4, 0.004),
        "THAL-06": ("Distal North", "short_period", 5, 10, 1.8, 0.010),
    }

    GPS_STATIONS = {
        "GPS-01": ("Summit GPS", 5, 5, True),
        "GPS-02": ("Flank GPS", 7, 3, True),
        "GPS-03": ("Base GPS", 3, 7, True),
    }

    GAS_SENSORS = {
        "GAS-01": ("Plume SO2", "so2", True),
        "GAS-02": ("Distal CO2", "co2", True),
        "GAS-03": ("Airborne SO2", "so2", False),
    }

    TILTMETERS = {
        "TILT-01": ("Summit Tilt",),
        "TILT-02": ("Radial Tilt",),
    }

    WEBCAMS = {
        "CAM-01": ("Summit View",),
    }

    RECOMMENDED_ALERTS = {
        "quiescent": "GREEN",
        "deep_intrusion": "YELLOW",
        "shallow_pressurization": "ORANGE",
        "seal_formation": "ORANGE",
        "pre_eruptive": "RED",
        "erupting": "RED",
        "post_eruptive": "YELLOW",
    }

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = SeismicWatchState(**config)

        # Initialize RNG from seed first (before stations need it)
        if not self.config.rng_state:
            rng = random.Random(self.config.seed)
            self._save_rng(rng)

        # If we're initializing fresh (no stations populated), set up defaults
        if not self.config.seismic_stations:
            self._initialize_default_stations()

    def _get_rng(self) -> random.Random:
        """Get a deterministic RNG from the saved state."""
        rng = random.Random(0)  # Seed doesn't matter, we immediately set state
        if self.config.rng_state:
            state_data = json.loads(self.config.rng_state)
            version = state_data[0]
            inner_tuple = tuple(state_data[1])
            gauss_next = state_data[2]
            rng.setstate((version, inner_tuple, gauss_next))
        return rng

    def _save_rng(self, rng: random.Random) -> None:
        """Save the RNG state back to config."""
        state = rng.getstate()
        self.config.rng_state = json.dumps([state[0], list(state[1]), state[2]])

    def _initialize_default_stations(self) -> None:
        """Populate default stations, sensors, tiltmeters, webcams."""
        rng = self._get_rng()

        # Seismic stations
        for sid in sorted(self.STATION_DEGRADATION_NAMES.keys()):
            name, stype, x, y, drift, deg_chance = self.STATION_DEGRADATION_NAMES[sid]
            self.config.seismic_stations[sid] = SeismicStation(
                station_id=sid,
                name=name,
                type=stype,
                x=x,
                y=y,
                drift_rate_ms_per_tick=drift,
                degradation_chance_per_tick=deg_chance,
                noise_level=round(0.1 + rng.random() * 0.05, 4),
            )

        # GPS stations
        for gid in sorted(self.GPS_STATIONS.keys()):
            name, x, y, continuous = self.GPS_STATIONS[gid]
            self.config.gps_stations[gid] = GpsStation(
                station_id=gid,
                name=name,
                is_continuous=continuous,
                noise_level=round(0.1 + rng.random() * 0.05, 4),
            )

        # Gas sensors
        for gsid in sorted(self.GAS_SENSORS.keys()):
            name, gtype, ground = self.GAS_SENSORS[gsid]
            if gtype == "so2":
                baseline = round(0.5 + rng.random() * 0.5, 4)
            elif gtype == "co2":
                baseline = round(400.0 + rng.random() * 50.0, 4)
            else:
                baseline = round(0.1 + rng.random() * 0.2, 4)
            self.config.gas_sensors[gsid] = GasSensor(
                sensor_id=gsid,
                name=name,
                type=gtype,
                is_ground_based=ground,
                reading_ppm=baseline,
                baseline_ppm=baseline,
                reading_history=[baseline],
            )

        # Tiltmeters
        for tid in sorted(self.TILTMETERS.keys()):
            self.config.tiltmeters[tid] = Tiltmeter(
                tiltmeter_id=tid,
                name=self.TILTMETERS[tid][0],
            )

        # Webcams
        for wid in sorted(self.WEBCAMS.keys()):
            self.config.webcams[wid] = Webcam(
                webcam_id=wid,
                name=self.WEBCAMS[wid][0],
            )

        # Set quiescent->intrusion threshold
        self.config.volcano.quiescent_to_intrusion_threshold = 48 + rng.randint(0, 72)

        self._save_rng(rng)

    def _increment_calls(self) -> str:
        """Increment call counter; return error if limit reached."""
        self.config.volcano.total_calls += 1
        if self.config.volcano.total_calls > self.config.volcano.call_limit:
            self.config.volcano.is_active = False
            return "Episode ended: call limit reached."
        return ""

    def _recommended_alert(self) -> str:
        """Get the recommended alert level for the current hidden phase."""
        phase = self.config.volcano.hidden_phase
        return self.RECOMMENDED_ALERTS.get(phase, "GREEN")

    def _check_alert_correctness(self) -> None:
        """Update alert_correctness based on current alert vs recommended."""
        volcano = self.config.volcano
        recommended = self._recommended_alert()

        # In post_eruptive, after enough time, recommend GREEN
        if volcano.hidden_phase == "post_eruptive":
            ticks_in_phase = volcano.tick - volcano.phase_start_tick
            if ticks_in_phase > 72:
                recommended = "GREEN"

        if volcano.alert_level == recommended:
            volcano.alert_correctness = min(100.0, volcano.alert_correctness + 2.0)
        # Only decrease if not correct (don't penalize if we just set it this tick)
        elif volcano.tick > self.config.last_alert_set_tick:
            volcano.alert_correctness = max(0.0, volcano.alert_correctness - 5.0)

    def _add_event(self, event_type: str, description: str, stations_involved: List[str] = None) -> Event:
        """Create and store a new event."""
        self.config.volcano.event_counter += 1
        event_id = f"EVT-{self.config.volcano.event_counter:04d}"
        event = Event(
            event_id=event_id,
            tick=self.config.volcano.tick,
            type=event_type,
            description=description,
            stations_involved=stations_involved or [],
        )
        self.config.events.append(event)
        # Keep only last 100 events
        if len(self.config.events) > 100:
            self.config.events = self.config.events[-100:]
        return event

    def _update_weather(self, rng: random.Random) -> None:
        """Update weather based on current tick."""
        volcano = self.config.volcano
        if rng.random() < 0.15:
            weather_options = ["clear", "clear", "cloudy", "cloudy", "rainy", "stormy"]
            weights = [0.3, 0.3, 0.2, 0.1, 0.07, 0.03]
            current = volcano.weather
            idx = weather_options.index(current) if current in weather_options else 0
            r = rng.random()
            if r < 0.6:
                pass
            elif r < 0.8:
                new_idx = max(0, min(len(weather_options) - 1, idx + rng.choice([-1, 1])))
                volcano.weather = weather_options[new_idx]
            else:
                volcano.weather = rng.choices(weather_options, weights=weights, k=1)[0]
            volcano.weather_forecast_tick = volcano.tick

    def _update_seismic_station(self, station: SeismicStation, rng: random.Random) -> List[str]:
        """Update a single seismic station for one tick. Returns narrative lines."""
        volcano = self.config.volcano
        phase = volcano.hidden_phase
        lines = []

        # Apply clock drift
        station.clock_drift_ms = min(50.0, station.clock_drift_ms + station.drift_rate_ms_per_tick)

        # Apply degradation chance
        if station.status == "operational" and rng.random() < station.degradation_chance_per_tick:
            station.status = "degraded"
            lines.append(f"{station.station_id} ({station.name}) status degraded.")
            self._add_event("station_outage", f"{station.station_id} degraded.", [station.station_id])

        if station.status == "offline":
            station.earthquake_rate = 0.0
            station.rsam_level = 0.0
            station.tremor_detected = False
            return lines

        # Determine if data is unreliable due to clock drift
        data_reliable = station.clock_drift_ms < 20.0

        # Base noise from weather
        weather_noise = {"clear": 0.05, "cloudy": 0.08, "rainy": 0.15, "stormy": 0.25}
        base_noise = weather_noise.get(volcano.weather, 0.05)
        station.noise_level = round(min(1.0, base_noise + rng.random() * 0.05), 4)

        # Generate earthquake rate based on phase
        eq_rate = 0.0
        eq_types = []
        tremor = False
        rsam = 0.0

        if phase == "quiescent":
            eq_rate = rng.random() * 2.0
            eq_types = ["vt"]
            rsam = rng.random() * 5.0
        elif phase == "deep_intrusion":
            eq_rate = 5.0 + rng.random() * 10.0
            eq_types = ["vt"]
            rsam = 10.0 + rng.random() * 15.0
        elif phase == "shallow_pressurization":
            eq_rate = 8.0 + rng.random() * 12.0
            eq_types = ["vt", "lp"]
            rsam = 30.0 + rng.random() * 20.0
        elif phase == "seal_formation":
            eq_rate = 6.0 + rng.random() * 10.0
            eq_types = ["vt", "lp", "hybrid"]
            rsam = 40.0 + rng.random() * 25.0
        elif phase == "pre_eruptive":
            eq_rate = 10.0 + rng.random() * 15.0
            eq_types = ["vt", "lp", "hybrid", "tremor"]
            tremor = True
            rsam = 60.0 + rng.random() * 30.0
            station.tremor_frequency_hz = 1.0 + rng.random() * 4.0
        elif phase == "erupting":
            eq_rate = 20.0 + rng.random() * 30.0
            eq_types = ["tremor", "vt"]
            tremor = True
            rsam = 80.0 + rng.random() * 20.0
            station.tremor_frequency_hz = 1.0 + rng.random() * 2.0
        elif phase == "post_eruptive":
            eq_rate = 2.0 + rng.random() * 5.0
            eq_types = ["vt"]
            rsam = 5.0 + rng.random() * 10.0
            tremor = False

        # Apply noise if data unreliable
        if not data_reliable and eq_rate > 0:
            noise_factor = 1.0 + (rng.random() - 0.5) * 0.6
            eq_rate = eq_rate * noise_factor
            rsam = rsam * noise_factor

        # Add weather noise to RSAM
        rsam += station.noise_level * 10.0 * rng.random()
        rsam = min(100.0, max(0.0, rsam))

        station.earthquake_rate = round(eq_rate, 2)
        station.earthquake_types = list(eq_types)
        station.tremor_detected = tremor
        station.rsam_level = round(rsam, 2)

        # Update rate history for trend
        station.earthquake_rate_history.append(round(eq_rate, 4))
        if len(station.earthquake_rate_history) > 6:
            station.earthquake_rate_history = station.earthquake_rate_history[-6:]

        # Compute trend
        if len(station.earthquake_rate_history) >= 3:
            recent = station.earthquake_rate_history[-3:]
            older = station.earthquake_rate_history[:-3]
            avg_recent = sum(recent) / len(recent)
            avg_older = sum(older) / len(older) if older else avg_recent

            if avg_recent > avg_older * 2.5:
                station.earthquake_rate_trend = "surge"
            elif avg_recent > avg_older * 1.2:
                station.earthquake_rate_trend = "increasing"
            elif avg_recent < avg_older * 0.7:
                station.earthquake_rate_trend = "decreasing"
            else:
                station.earthquake_rate_trend = "stable"

        # Compute RSAM trend
        if phase == "seal_formation":
            station.rsam_trend = "erratic"
        elif phase in ("pre_eruptive", "erupting"):
            station.rsam_trend = "rising" if rng.random() < 0.5 else "erratic"
        elif phase in ("deep_intrusion", "shallow_pressurization"):
            station.rsam_trend = "rising"
        elif phase == "post_eruptive":
            station.rsam_trend = "falling"
        else:
            station.rsam_trend = "stable"

        return lines

    def _update_gps_stations(self, rng: random.Random) -> List[str]:
        """Update GPS deformation data. Returns narrative lines."""
        volcano = self.config.volcano
        phase = volcano.hidden_phase
        lines = []

        # Determine deformation rate based on phase
        if phase == "quiescent":
            rate = 0.0
        elif phase == "deep_intrusion":
            rate = 0.5 + rng.random() * 1.5
        elif phase == "shallow_pressurization":
            rate = 2.0 + rng.random() * 3.0
        elif phase == "seal_formation":
            rate = 2.0 + rng.random() * 2.0
        elif phase == "pre_eruptive":
            if rng.random() < 0.4:
                rate = -(1.0 + rng.random() * 2.0)
            else:
                rate = 0.5 + rng.random() * 1.5
        elif phase == "erupting":
            rate = -(3.0 + rng.random() * 3.0)
        elif phase == "post_eruptive":
            rate = -(0.5 + rng.random() * 1.0)
        else:
            rate = 0.0

        volcano.deformation_rate = rate
        volcano.cumulative_inflation += rate / 24.0

        # Update GPS stations
        for gps in self.config.gps_stations.values():
            if gps.status == "offline":
                continue

            weather_noise = {"clear": 0.05, "cloudy": 0.08, "rainy": 0.15, "stormy": 0.25}
            gps.noise_level = round(min(1.0, weather_noise.get(volcano.weather, 0.05) + rng.random() * 0.05), 4)

            displacement_per_tick = rate / 24.0
            noise = (rng.random() - 0.5) * gps.noise_level * 0.5

            gps.displacement_north_mm = round(gps.displacement_north_mm + displacement_per_tick * 0.5 + noise, 4)
            gps.displacement_east_mm = round(gps.displacement_east_mm + displacement_per_tick * 0.3 + noise, 4)
            gps.displacement_vertical_mm = round(gps.displacement_vertical_mm + displacement_per_tick * 0.8 + noise, 4)
            gps.inflation_rate_mm_per_day = round(rate, 4)

        # Detect significant changes
        if rate > 3.0 and phase == "shallow_pressurization":
            lines.append("Deformation: Inflation accelerating significantly.")
            self._add_event("inflation_acceleration", "Inflation rate accelerating.", ["GPS-01", "GPS-02"])
        elif rate < -2.0:
            lines.append("Deformation: Deflation detected — ground surface subsiding.")
            self._add_event("deflation", "Deflation detected.", ["GPS-01", "GPS-02"])

        return lines

    def _update_gas_sensors(self, rng: random.Random) -> List[str]:
        """Update gas sensor readings. Returns narrative lines."""
        volcano = self.config.volcano
        phase = volcano.hidden_phase
        lines = []

        for gas in self.config.gas_sensors.values():
            if gas.status == "offline":
                continue

            baseline = gas.baseline_ppm
            reading = baseline

            if phase == "quiescent":
                reading = baseline + rng.random() * baseline * 0.1
            elif phase == "deep_intrusion":
                reading = baseline + rng.random() * baseline * 0.2
            elif phase == "shallow_pressurization":
                if gas.type == "so2":
                    reading = baseline + (volcano.magma_pressure / 100.0) * 10.0 + rng.random() * 2.0
                elif gas.type == "co2":
                    reading = baseline + (volcano.magma_pressure / 100.0) * 100.0 + rng.random() * 20.0
                else:
                    reading = baseline + rng.random() * baseline * 0.3
            elif phase == "seal_formation":
                if gas.type == "so2":
                    seal_factor = 1.0 - volcano.seal_integrity * 0.5
                    reading = baseline + (volcano.magma_pressure / 100.0) * 5.0 * seal_factor + rng.random() * 1.0
                elif gas.type == "co2":
                    reading = baseline + (volcano.magma_pressure / 100.0) * 50.0 * (1.0 - volcano.seal_integrity * 0.3) + rng.random() * 15.0
                else:
                    reading = baseline + rng.random() * baseline * 0.2
            elif phase == "pre_eruptive":
                if gas.type == "so2":
                    reading = baseline + (volcano.magma_pressure / 100.0) * 15.0 + rng.random() * 5.0
                elif gas.type == "co2":
                    reading = baseline + (volcano.magma_pressure / 100.0) * 200.0 + rng.random() * 50.0
                else:
                    reading = baseline + rng.random() * baseline * 0.5
                if reading > baseline * 3:
                    lines.append(f"GAS SPIKE: {gas.name} ({gas.sensor_id}) reading sharply elevated!")
                    self._add_event("gas_spike", f"Gas spike at {gas.name}: {reading:.1f} ppm", [gas.sensor_id])
            elif phase == "erupting":
                if gas.type == "so2":
                    reading = baseline + rng.random() * 20.0 + 5.0
                elif gas.type == "co2":
                    reading = baseline + rng.random() * 300.0 + 50.0
                else:
                    reading = baseline + rng.random() * baseline
            elif phase == "post_eruptive":
                reading = baseline + rng.random() * baseline * 0.3

            reading = max(0.0, reading)
            gas.reading_ppm = round(reading, 2)

            # Update trend
            gas.reading_history.append(round(reading, 4))
            if len(gas.reading_history) > 6:
                gas.reading_history = gas.reading_history[-6:]

            if len(gas.reading_history) >= 3:
                recent = gas.reading_history[-3:]
                older = gas.reading_history[:-3]
                avg_recent = sum(recent) / len(recent)
                avg_older = sum(older) / len(older) if older else avg_recent

                if avg_recent > avg_older * 2.0:
                    gas.reading_trend = "spike"
                elif avg_recent > avg_older * 1.15:
                    gas.reading_trend = "rising"
                elif avg_recent < avg_older * 0.85:
                    gas.reading_trend = "falling"
                else:
                    gas.reading_trend = "stable"

        return lines

    def _update_tiltmeters(self, rng: random.Random) -> List[str]:
        """Update tiltmeter readings. Returns narrative lines."""
        volcano = self.config.volcano
        phase = volcano.hidden_phase
        lines = []

        for tilt in self.config.tiltmeters.values():
            if tilt.status == "offline":
                continue

            tilt.calibration_drift = round(min(0.05, tilt.calibration_drift + rng.random() * 0.002), 4)

            if phase == "quiescent":
                tilt.tilt_radial_microradians = round(0.0 + (rng.random() - 0.5) * 0.5, 4)
                tilt.tilt_trend = "stable"
            elif phase in ("deep_intrusion", "shallow_pressurization", "seal_formation"):
                rate = 0.5 + (volcano.magma_pressure / 100.0) * 3.0
                tilt.tilt_radial_microradians = round(tilt.tilt_radial_microradians + rate + (rng.random() - 0.5) * 0.3, 4)
                tilt.tilt_trend = "inflating"
            elif phase == "pre_eruptive":
                if rng.random() < 0.5:
                    tilt.tilt_radial_microradians = round(tilt.tilt_radial_microradians - (1.0 + rng.random() * 2.0), 4)
                    tilt.tilt_trend = "deflating"
                else:
                    tilt.tilt_radial_microradians = round(tilt.tilt_radial_microradians + (rng.random() - 0.5) * 1.0, 4)
                    tilt.tilt_trend = "stable"
            elif phase == "erupting":
                tilt.tilt_radial_microradians = round(tilt.tilt_radial_microradians - (2.0 + rng.random() * 3.0), 4)
                tilt.tilt_trend = "deflating"
            elif phase == "post_eruptive":
                tilt.tilt_radial_microradians = round(tilt.tilt_radial_microradians - (0.2 + rng.random() * 0.5), 4)
                tilt.tilt_trend = "deflating" if tilt.tilt_radial_microradians > 1.0 else "stable"

            tilt.tilt_radial_microradians = round(tilt.tilt_radial_microradians + tilt.calibration_drift * (rng.random() - 0.5), 4)

        return lines

    def _update_webcam(self, rng: random.Random) -> None:
        """Update webcam based on phase and weather."""
        volcano = self.config.volcano
        phase = volcano.hidden_phase

        for cam in self.config.webcams.values():
            hour_of_day = volcano.tick % 24
            cam.is_daytime = 6 <= hour_of_day <= 18

            weather = volcano.weather
            if weather in ("rainy", "stormy"):
                cam.status = "obscured"
            elif not cam.is_daytime:
                cam.status = "obscured"
            else:
                cam.status = "operational"

            if phase == "quiescent":
                cam.visible_activity = None
            elif phase == "deep_intrusion":
                cam.visible_activity = None
            elif phase == "shallow_pressurization":
                cam.visible_activity = "steaming" if rng.random() < 0.3 else None
            elif phase == "seal_formation":
                cam.visible_activity = "steaming" if rng.random() < 0.2 else None
            elif phase == "pre_eruptive":
                cam.visible_activity = "steaming" if rng.random() < 0.5 else "ash_puffs"
            elif phase == "erupting":
                cam.visible_activity = "eruption_column"
            elif phase == "post_eruptive":
                cam.visible_activity = "steaming" if rng.random() < 0.3 else None

    def _check_phase_transition(self, rng: random.Random) -> List[str]:
        """Check and apply phase transitions. Returns narrative lines."""
        volcano = self.config.volcano
        phase = volcano.hidden_phase
        lines = []

        if phase == "quiescent":
            volcano.magma_pressure = min(100.0, volcano.magma_pressure + 0.05 + rng.random() * 0.05)
            if volcano.tick >= volcano.quiescent_to_intrusion_threshold and volcano.magma_pressure > 5.0:
                volcano.hidden_phase = "deep_intrusion"
                volcano.phase_start_tick = volcano.tick
                lines.append("SEISMIC UNREST: Increasing number of small earthquakes detected.")
                self._add_event("earthquake_swarm", "Earthquake swarm detected — volcanic unrest beginning.", [])
                lines.append("The mountain seems restless...")
        else:
            if phase == "deep_intrusion":
                volcano.magma_pressure = min(100.0, volcano.magma_pressure + 0.3 + rng.random() * 0.3)
                if volcano.magma_pressure > 50.0:
                    volcano.hidden_phase = "shallow_pressurization"
                    volcano.phase_start_tick = volcano.tick
                    lines.append("ACCELERATION: Deformation rate increasing and new earthquake types detected.")
                    lines.append("The ground is swelling more rapidly now.")
                    self._add_event("inflation_acceleration", "Phase transition to shallow pressurization.", [])

            elif phase == "shallow_pressurization":
                volcano.magma_pressure = min(100.0, volcano.magma_pressure + 0.5 + rng.random() * 0.4)
                if volcano.magma_pressure > 60.0:
                    volcano.seal_integrity = min(1.0, volcano.seal_integrity + 0.008 + rng.random() * 0.005)
                    if volcano.seal_integrity > 0.5:
                        volcano.hidden_phase = "seal_formation"
                        volcano.phase_start_tick = volcano.tick
                        lines.append("SEAL FORMATION: Gas readings stabilizing while deformation continues.")
                        lines.append("A hydrothermal seal may be forming in the conduit.")
                        self._add_event("tremor_change", "Seal formation phase — gas and seismic patterns diverging.", [])

            elif phase == "seal_formation":
                volcano.magma_pressure = min(100.0, volcano.magma_pressure + 0.6 + rng.random() * 0.3)
                if volcano.magma_pressure > 85.0:
                    volcano.seal_integrity = max(0.0, volcano.seal_integrity - 0.015 + rng.random() * 0.01)
                    if volcano.seal_integrity < 0.3:
                        volcano.hidden_phase = "pre_eruptive"
                        volcano.phase_start_tick = volcano.tick
                        volcano.eruption_forecast_remaining = 24 + rng.randint(0, 24)
                        lines.append("CRITICAL: Tremor detected and deformation pattern reversing!")
                        lines.append("The volcano is entering a pre-eruptive state!")
                        self._add_event("tremor_onset", "Pre-eruptive phase — tremor detected, deformation reversing.", [])
                else:
                    volcano.seal_integrity = min(1.0, volcano.seal_integrity + 0.005 + rng.random() * 0.005)

            elif phase == "pre_eruptive":
                volcano.magma_pressure = min(100.0, volcano.magma_pressure + 0.4 + rng.random() * 0.3)
                volcano.seal_integrity = max(0.0, volcano.seal_integrity - 0.01 + rng.random() * 0.01)
                volcano.eruption_forecast_remaining -= 1

                if volcano.eruption_forecast_remaining <= 0 or volcano.magma_pressure > 98.0:
                    volcano.hidden_phase = "erupting"
                    volcano.phase_start_tick = volcano.tick
                    lines.append("ERUPTION: The volcano is erupting! Ash column rising high!")
                    self._add_event("explosion", "MAJOR ERUPTION — Mount Thalassa erupting!", [])
                    if volcano.alert_level != "RED":
                        volcano.alert_correctness = max(0.0, volcano.alert_correctness - 30.0)
                        lines.append("Alert level was not RED before eruption — severe correctness penalty!")

            elif phase == "erupting":
                volcano.magma_pressure = max(0.0, volcano.magma_pressure - 1.5 + rng.random() * 0.5)
                volcano.gas_accumulation = max(0.0, volcano.gas_accumulation - 2.0 + rng.random() * 1.0)
                if volcano.magma_pressure < 30.0:
                    volcano.hidden_phase = "post_eruptive"
                    volcano.phase_start_tick = volcano.tick
                    volcano.last_eruption_day = volcano.tick // 24
                    lines.append("POST-ERUPTIVE: Eruption subsiding, activity declining.")
                    self._add_event("ash_emission", "Eruption subsiding, post-eruptive phase.", [])

            elif phase == "post_eruptive":
                volcano.magma_pressure = max(0.0, volcano.magma_pressure - 0.1 + rng.random() * 0.05)
                ticks_in_phase = volcano.tick - volcano.phase_start_tick
                if volcano.magma_pressure < 5.0 and ticks_in_phase > 72:
                    volcano.hidden_phase = "quiescent"
                    volcano.phase_start_tick = volcano.tick
                    lines.append("RETURN TO QUIESCENCE: Volcanic activity has returned to background levels.")
                    self._add_event("station_restored", "Volcano returned to quiescent state.", [])

        return lines

    def _replenish_budget(self) -> None:
        """Replenish operational budget periodically."""
        volcano = self.config.volcano
        ticks_since_replenish = volcano.tick - volcano.last_budget_replenish_tick
        if ticks_since_replenish >= 72:
            num_replenishments = ticks_since_replenish // 72
            for _ in range(num_replenishments):
                volcano.operational_budget += 150.0
                volcano.last_budget_replenish_tick += 72
            if volcano.last_budget_replenish_tick < volcano.tick - 72:
                volcano.last_budget_replenish_tick = volcano.tick - (volcano.tick % 72)

    # =========================================================================
    # Agent Tools
    # =========================================================================

    @tool
    def get_observatory_status(self) -> dict:
        """Return a summary of the observatory state.

        Includes current tick, alert_level, alert_correctness, operational_budget,
        a summary of all stations with key metrics, the last 10 events, and
        webcam status.

        Returns:
            Dictionary with observatory status summary.
        """
        err = self._increment_calls()
        if err:
            return {"error": err}

        volcano = self.config.volcano

        seismic_summary = {}
        for sid in sorted(self.config.seismic_stations.keys()):
            s = self.config.seismic_stations[sid]
            seismic_summary[sid] = {
                "name": s.name,
                "status": s.status,
                "type": s.type,
                "earthquake_rate": s.earthquake_rate,
                "rsam_level": s.rsam_level,
                "tremor_detected": s.tremor_detected,
                "earthquake_rate_trend": s.earthquake_rate_trend,
                "rsam_trend": s.rsam_trend,
                "earthquake_types": list(s.earthquake_types),
                "noise_level": s.noise_level,
            }

        # Add temp stations
        for sid in sorted(self.config.temp_stations.keys()):
            s = self.config.temp_stations[sid]
            seismic_summary[sid] = {
                "name": s.name,
                "status": s.status,
                "type": "short_period (temporary)",
                "earthquake_rate": s.earthquake_rate,
                "rsam_level": s.rsam_level,
                "tremor_detected": s.tremor_detected,
                "earthquake_rate_trend": s.earthquake_rate_trend,
                "rsam_trend": s.rsam_trend,
                "earthquake_types": list(s.earthquake_types),
                "noise_level": s.noise_level,
                "ticks_remaining": 168 - (volcano.tick - s.deploy_tick),
            }

        gps_summary = {}
        for gid in sorted(self.config.gps_stations.keys()):
            g = self.config.gps_stations[gid]
            gps_summary[gid] = {
                "name": g.name,
                "status": g.status,
                "inflation_rate_mm_per_day": g.inflation_rate_mm_per_day,
                "displacement_vertical_mm": g.displacement_vertical_mm,
                "noise_level": g.noise_level,
            }

        gas_summary = {}
        for gsid in sorted(self.config.gas_sensors.keys()):
            g = self.config.gas_sensors[gsid]
            gas_summary[gsid] = {
                "name": g.name,
                "status": g.status,
                "reading_ppm": g.reading_ppm,
                "reading_trend": g.reading_trend,
                "type": g.type,
                "ground_based": g.is_ground_based,
            }

        tilt_summary = {}
        for tid in sorted(self.config.tiltmeters.keys()):
            t = self.config.tiltmeters[tid]
            tilt_summary[tid] = {
                "name": t.name,
                "status": t.status,
                "tilt_radial_microradians": t.tilt_radial_microradians,
                "tilt_trend": t.tilt_trend,
            }

        webcam_summary = {}
        for wid in sorted(self.config.webcams.keys()):
            w = self.config.webcams[wid]
            webcam_summary[wid] = {
                "name": w.name,
                "status": w.status,
                "visible_activity": w.visible_activity,
                "is_daytime": w.is_daytime,
            }

        # Last 10 events
        recent_events = []
        for e in self.config.events[-10:]:
            recent_events.append({
                "event_id": e.event_id,
                "tick": e.tick,
                "type": e.type,
                "description": e.description,
                "stations_involved": list(e.stations_involved),
            })

        return {
            "tick": volcano.tick,
            "alert_level": volcano.alert_level,
            "alert_correctness": volcano.alert_correctness,
            "operational_budget": volcano.operational_budget,
            "is_active": volcano.is_active,
            "total_calls": volcano.total_calls,
            "call_limit": volcano.call_limit,
            "weather": volcano.weather,
            "seismic_stations": seismic_summary,
            "gps_stations": gps_summary,
            "gas_sensors": gas_summary,
            "tiltmeters": tilt_summary,
            "webcams": webcam_summary,
            "recent_events": recent_events,
        }

    @tool
    def get_station_detail(self, station_id: str) -> dict:
        """Return full details for a seismic station.

        Args:
            station_id: The ID of the seismic station, e.g., 'THAL-01'.

        Returns:
            Dictionary with station details (visible fields only).
        """
        err = self._increment_calls()
        if err:
            return {"error": err}

        # Check permanent stations
        station = self.config.seismic_stations.get(station_id)
        if station is None:
            temp = self.config.temp_stations.get(station_id)
            if temp is None:
                return {"error": f"Unknown station: {station_id}"}
            return {
                "station_id": temp.station_id,
                "name": temp.name,
                "type": "short_period (temporary)",
                "status": temp.status,
                "earthquake_rate": temp.earthquake_rate,
                "earthquake_rate_trend": temp.earthquake_rate_trend,
                "earthquake_types": list(temp.earthquake_types),
                "rsam_level": temp.rsam_level,
                "rsam_trend": temp.rsam_trend,
                "tremor_detected": temp.tremor_detected,
                "noise_level": round(temp.noise_level, 2),
                "location": temp.location,
                "ticks_remaining": 168 - (self.config.volcano.tick - temp.deploy_tick),
            }

        return {
            "station_id": station.station_id,
            "name": station.name,
            "type": station.type,
            "status": station.status,
            "earthquake_rate": station.earthquake_rate,
            "earthquake_rate_trend": station.earthquake_rate_trend,
            "earthquake_types": list(station.earthquake_types),
            "rsam_level": station.rsam_level,
            "rsam_trend": station.rsam_trend,
            "tremor_detected": station.tremor_detected,
            "noise_level": round(station.noise_level, 2),
        }

    @tool
    def get_gps_detail(self, gps_id: str) -> dict:
        """Return details for a GPS station.

        Args:
            gps_id: The ID of the GPS station, e.g., 'GPS-01'.

        Returns:
            Dictionary with GPS station details.
        """
        err = self._increment_calls()
        if err:
            return {"error": err}

        gps = self.config.gps_stations.get(gps_id)
        if gps is None:
            return {"error": f"Unknown GPS station: {gps_id}"}

        return {
            "station_id": gps.station_id,
            "name": gps.name,
            "status": gps.status,
            "displacement_north_mm": gps.displacement_north_mm,
            "displacement_east_mm": gps.displacement_east_mm,
            "displacement_vertical_mm": gps.displacement_vertical_mm,
            "inflation_rate_mm_per_day": gps.inflation_rate_mm_per_day,
            "noise_level": round(gps.noise_level, 2),
            "is_continuous": gps.is_continuous,
        }

    @tool
    def get_gas_detail(self, sensor_id: str) -> dict:
        """Return details for a gas sensor.

        Args:
            sensor_id: The ID of the gas sensor, e.g., 'GAS-01'.

        Returns:
            Dictionary with gas sensor details.
        """
        err = self._increment_calls()
        if err:
            return {"error": err}

        gas = self.config.gas_sensors.get(sensor_id)
        if gas is None:
            return {"error": f"Unknown sensor: {sensor_id}"}

        return {
            "sensor_id": gas.sensor_id,
            "name": gas.name,
            "type": gas.type,
            "status": gas.status,
            "reading_ppm": gas.reading_ppm,
            "reading_trend": gas.reading_trend,
            "ground_based": gas.is_ground_based,
        }

    @tool
    def get_tiltmeter_detail(self, tiltmeter_id: str) -> dict:
        """Return details for a tiltmeter.

        Args:
            tiltmeter_id: The ID of the tiltmeter, e.g., 'TILT-01'.

        Returns:
            Dictionary with tiltmeter details (visible fields only).
        """
        err = self._increment_calls()
        if err:
            return {"error": err}

        tilt = self.config.tiltmeters.get(tiltmeter_id)
        if tilt is None:
            return {"error": f"Unknown tiltmeter: {tiltmeter_id}"}

        return {
            "tiltmeter_id": tilt.tiltmeter_id,
            "name": tilt.name,
            "status": tilt.status,
            "tilt_radial_microradians": tilt.tilt_radial_microradians,
            "tilt_trend": tilt.tilt_trend,
        }

    @tool
    def view_webcam(self, webcam_id: str) -> dict:
        """View the webcam feed and return a textual description.

        Args:
            webcam_id: The ID of the webcam, e.g., 'CAM-01'.

        Returns:
            Dictionary with webcam description.
        """
        err = self._increment_calls()
        if err:
            return {"error": err}

        cam = self.config.webcams.get(webcam_id)
        if cam is None:
            return {"error": f"Unknown webcam: {webcam_id}"}

        if cam.status == "offline":
            return {"error": "Webcam is offline"}

        description_parts = [f"Webcam {cam.name} ({cam.webcam_id}):"]
        if cam.status == "obscured":
            if not cam.is_daytime:
                description_parts.append("It is nighttime — view is too dark to see anything.")
            elif self.config.volcano.weather in ("rainy", "stormy"):
                description_parts.append(f"View is obscured by {self.config.volcano.weather} weather.")
            else:
                description_parts.append("View is obscured.")
        else:
            if cam.visible_activity:
                activity_desc = {
                    "steaming": "Steam is rising from the summit vent.",
                    "ash_puffs": "Small ash puffs are visible at the summit.",
                    "glow": "A faint orange glow is visible at the summit crater.",
                    "eruption_column": "A massive ash column is rising from the volcano!",
                }
                description_parts.append(activity_desc.get(cam.visible_activity, f"Activity: {cam.visible_activity}"))
            else:
                description_parts.append("The volcano appears quiet. No visible activity.")

            if cam.is_daytime:
                description_parts.append("It is daytime with good visibility.")
            else:
                description_parts.append("It is nighttime, but the view is clear.")

        return {"description": " ".join(description_parts), "status": cam.status, "visible_activity": cam.visible_activity}

    @tool
    def run_mission(self, mission_type: str, parameter: str) -> dict:
        """Run a flight mission — gas survey or temporary station deployment.

        Two modes:
        - 'gas_survey': parameter is a sensor_id. Costs 50 budget. Requires good weather.
        - 'deploy_station': parameter is a location string. Costs 80 budget. Deploys a
          temporary short-period seismic station for 168 ticks.

        Args:
            mission_type: 'gas_survey' or 'deploy_station'.
            parameter: sensor_id for gas_survey, location string for deploy_station.

        Returns:
            Dictionary with mission result.
        """
        err = self._increment_calls()
        if err:
            return {"error": err}

        volcano = self.config.volcano
        rng = self._get_rng()

        if mission_type == "gas_survey":
            if volcano.mission_in_progress:
                self._save_rng(rng)
                return {"error": "A mission is already in progress."}

            sensor = self.config.gas_sensors.get(parameter)
            if sensor is None:
                self._save_rng(rng)
                return {"error": f"Unknown sensor: {parameter}"}

            if volcano.operational_budget < 50.0:
                self._save_rng(rng)
                return {"error": "Insufficient budget: gas survey costs 50."}

            if volcano.weather in ("rainy", "stormy"):
                self._save_rng(rng)
                return {"error": "Mission aborted: weather conditions unsafe for flight."}

            volcano.operational_budget -= 50.0
            volcano.mission_in_progress = True

            volcano.mission_counter += 1
            mission_id = f"MISSION-{volcano.mission_counter:04d}"
            mission = FlightMission(
                mission_id=mission_id,
                status="in_progress",
                cost=50.0,
                requires_good_weather=True,
            )
            self.config.missions.append(mission)

            mission.status = "completed"
            volcano.mission_in_progress = False

            readings = {}
            readings[sensor.sensor_id] = sensor.reading_ppm

            for gsid in sorted(self.config.gas_sensors.keys()):
                g = self.config.gas_sensors[gsid]
                if gsid != parameter and g.is_ground_based:
                    if rng.random() < 0.5:
                        readings[gsid] = g.reading_ppm

            mission.gas_measurements = dict(readings)

            self._save_rng(rng)
            return {
                "success": True,
                "mission_id": mission_id,
                "readings": readings,
                "message": f"Gas survey complete. Readings: {readings}",
            }

        elif mission_type == "deploy_station":
            if len(self.config.temp_stations) >= 2:
                self._save_rng(rng)
                return {"error": "Maximum temporary stations (2) already deployed."}

            if volcano.operational_budget < 80.0:
                self._save_rng(rng)
                return {"error": "Insufficient budget: station deployment costs 80."}

            volcano.operational_budget -= 80.0

            volcano.temp_station_counter += 1
            temp_id = f"TEMP-{volcano.temp_station_counter:02d}"
            temp_name = f"Temp {parameter.replace('_', ' ').title()}"

            temp_station = TemporaryStation(
                station_id=temp_id,
                name=temp_name,
                location=parameter,
                deploy_tick=volcano.tick,
            )
            self.config.temp_stations[temp_id] = temp_station

            self._save_rng(rng)
            return {
                "success": True,
                "station_id": temp_id,
                "name": temp_name,
                "location": parameter,
                "message": f"Temporary station {temp_id} ({temp_name}) deployed at {parameter}. Lasts 168 ticks.",
            }

        else:
            self._save_rng(rng)
            return {"error": f"Unknown mission type: {mission_type}. Use 'gas_survey' or 'deploy_station'."}

    @tool
    def set_alert_level(self, level: str) -> dict:
        """Set the observatory's alert level.

        Valid levels: GREEN, YELLOW, ORANGE, RED.
        The environment compares the new level against the recommended level
        for the current hidden phase after the next advance_time.

        Args:
            level: One of 'GREEN', 'YELLOW', 'ORANGE', 'RED'.

        Returns:
            Confirmation message.
        """
        err = self._increment_calls()
        if err:
            return {"error": err}

        valid_levels = {"GREEN", "YELLOW", "ORANGE", "RED"}
        if level not in valid_levels:
            return {"error": f"Invalid alert level: {level}. Must be one of {valid_levels}."}

        volcano = self.config.volcano
        volcano.alert_level = level
        self.config.last_alert_set_tick = volcano.tick
        self.config.pending_alert_level = level

        return {
            "success": True,
            "message": f"Alert level set to {level}.",
            "alert_level": level,
        }

    @tool
    def advance_time(self, hours: int) -> dict:
        """Advance the simulation by 1–24 hours.

        Each tick updates hidden phase parameters, generates earthquakes,
        updates GPS displacements, gas readings, tilt readings, applies
        station degradation and clock drift, consumes 5 budget for base
        operations, checks alert_correctness, and checks pre-eruptive
        countdown to trigger eruption.

        Args:
            hours: Number of hours to advance (1–24).

        Returns:
            Narrative summary of key events during the time period.
        """
        err = self._increment_calls()
        if err:
            return {"error": err}

        if not isinstance(hours, int) or hours < 1 or hours > 24:
            return {"error": "hours must be between 1 and 24."}

        volcano = self.config.volcano
        if not volcano.is_active:
            return {"error": "Episode is no longer active."}

        rng = self._get_rng()
        all_lines = []

        for _ in range(hours):
            volcano.tick += 1

            if volcano.tick > 720:
                volcano.is_active = False
                all_lines.append("Maximum simulation time (720 hours) reached.")
                break

            volcano.operational_budget -= 5.0
            self._replenish_budget()
            self._update_weather(rng)
            phase_lines = self._check_phase_transition(rng)
            all_lines.extend(phase_lines)

            # Update seismic stations
            for station in self.config.seismic_stations.values():
                self._update_seismic_station(station, rng)

            # Update temp stations
            temp_to_remove = []
            for tid in list(self.config.temp_stations.keys()):
                temp = self.config.temp_stations[tid]
                ticks_existed = volcano.tick - temp.deploy_tick
                if ticks_existed >= temp.lifetime_ticks:
                    temp_to_remove.append(tid)
                    all_lines.append(f"Temporary station {tid} ({temp.name}) has been removed after reaching its lifetime.")
                    self._add_event("station_outage", f"Temporary station {tid} removed.", [tid])
                else:
                    phase = volcano.hidden_phase
                    if phase == "quiescent":
                        temp.earthquake_rate = round(rng.random() * 2.0, 2)
                        temp.rsam_level = round(rng.random() * 5.0, 2)
                    elif phase == "deep_intrusion":
                        temp.earthquake_rate = round(5.0 + rng.random() * 10.0, 2)
                        temp.rsam_level = round(10.0 + rng.random() * 15.0, 2)
                    elif phase == "shallow_pressurization":
                        temp.earthquake_rate = round(8.0 + rng.random() * 12.0, 2)
                        temp.rsam_level = round(30.0 + rng.random() * 20.0, 2)
                    elif phase == "seal_formation":
                        temp.earthquake_rate = round(6.0 + rng.random() * 10.0, 2)
                        temp.rsam_level = round(40.0 + rng.random() * 25.0, 2)
                    elif phase == "pre_eruptive":
                        temp.earthquake_rate = round(10.0 + rng.random() * 15.0, 2)
                        temp.rsam_level = round(60.0 + rng.random() * 30.0, 2)
                        temp.tremor_detected = True
                    elif phase == "erupting":
                        temp.earthquake_rate = round(20.0 + rng.random() * 30.0, 2)
                        temp.rsam_level = round(80.0 + rng.random() * 20.0, 2)
                        temp.tremor_detected = True
                    elif phase == "post_eruptive":
                        temp.earthquake_rate = round(2.0 + rng.random() * 5.0, 2)
                        temp.rsam_level = round(5.0 + rng.random() * 10.0, 2)
                        temp.tremor_detected = False

                    if phase == "quiescent":
                        temp.earthquake_types = ["vt"]
                    elif phase == "deep_intrusion":
                        temp.earthquake_types = ["vt"]
                    elif phase == "shallow_pressurization":
                        temp.earthquake_types = ["vt", "lp"]
                    elif phase == "seal_formation":
                        temp.earthquake_types = ["vt", "lp", "hybrid"]
                    elif phase == "pre_eruptive":
                        temp.earthquake_types = ["vt", "lp", "hybrid", "tremor"]
                    elif phase == "erupting":
                        temp.earthquake_types = ["tremor", "vt"]
                    elif phase == "post_eruptive":
                        temp.earthquake_types = ["vt"]

                    temp.clock_drift_ms = min(50.0, temp.clock_drift_ms + temp.drift_rate_ms_per_tick)

            for tid in temp_to_remove:
                del self.config.temp_stations[tid]

            gps_lines = self._update_gps_stations(rng)
            all_lines.extend(gps_lines)

            gas_lines = self._update_gas_sensors(rng)
            all_lines.extend(gas_lines)

            tilt_lines = self._update_tiltmeters(rng)
            all_lines.extend(tilt_lines)

            self._update_webcam(rng)
            self._check_alert_correctness()

            if volcano.alert_correctness < 50.0:
                volcano.is_active = False
                all_lines.append(f"CRITICAL: Alert correctness dropped to {volcano.alert_correctness:.1f}. Episode ends in loss.")
                break

        self._save_rng(rng)

        if not all_lines:
            all_lines.append("No significant events during this period.")

        phase = volcano.hidden_phase
        status_lines = [
            f"--- Tick {volcano.tick} Summary ---",
            f"Alert level: {volcano.alert_level} | Correctness: {volcano.alert_correctness:.1f}%",
            f"Budget: {volcano.operational_budget:.1f} | Weather: {volcano.weather}",
        ]

        ambient_descriptions = {
            "quiescent": "The mountain is quiet. Birds are singing.",
            "deep_intrusion": "A faint, deep rumbling can be felt beneath your feet.",
            "shallow_pressurization": "The ground feels warm and the mountain seems to be swelling.",
            "seal_formation": "The air is still, but a sense of pressure builds. Steam emissions have decreased.",
            "pre_eruptive": "The mountain is groaning. Small rocks tumble down the slopes.",
            "erupting": "The sky has darkened. Ash is falling like snow.",
            "post_eruptive": "An eerie calm settles over the landscape. Steam rises from fresh cracks.",
        }
        ambient = ambient_descriptions.get(phase, "")
        if ambient:
            status_lines.append(ambient)

        total_eq = sum(s.earthquake_rate for s in self.config.seismic_stations.values() if s.status != "offline")
        if total_eq > 0:
            status_lines.append(f"Earthquake activity: ~{total_eq:.0f} events/hour across all stations.")

        tremor_stations = [s.station_id for s in self.config.seismic_stations.values() if s.tremor_detected]
        if tremor_stations:
            status_lines.append(f"Tremor detected at: {', '.join(sorted(tremor_stations))}")

        if self.config.temp_stations:
            temp_info = sorted([f"{t.station_id} ({t.name})" for t in self.config.temp_stations.values()])
            status_lines.append(f"Active temporary stations: {', '.join(temp_info)}")

        if phase == "post_eruptive" and volcano.alert_level == "GREEN" and volcano.alert_correctness >= 50.0:
            ticks_in_phase = volcano.tick - volcano.phase_start_tick
            if ticks_in_phase > 72:
                volcano.is_active = False
                status_lines.append("VICTORY: Volcano returned to quiescence with correct alert level. Mission accomplished!")
        elif phase == "quiescent" and volcano.alert_level == "GREEN" and volcano.alert_correctness >= 50.0:
            if volcano.last_eruption_day >= 0:
                volcano.is_active = False
                status_lines.append("VICTORY: Volcano has returned to quiescence after eruption cycle. Mission accomplished!")

        return {
            "summary": "\n".join(all_lines),
            "status": "\n".join(status_lines),
            "tick": volcano.tick,
            "alert_level": volcano.alert_level,
            "alert_correctness": volcano.alert_correctness,
            "budget": volcano.operational_budget,
            "weather": volcano.weather,
            "is_active": volcano.is_active,
        }

    @tool
    def sync_gps(self, station_id: str) -> dict:
        """Sync GPS for a seismic station, resetting clock drift.

        Can only be called once per 24 simulated hours per station.
        Returns a qualitative note about the drift before reset.

        Args:
            station_id: The ID of the seismic station to sync.

        Returns:
            Confirmation with qualitative drift description.
        """
        err = self._increment_calls()
        if err:
            return {"error": err}

        station = self.config.seismic_stations.get(station_id)
        if station is None:
            temp = self.config.temp_stations.get(station_id)
            if temp is None:
                return {"error": f"Unknown station: {station_id}"}
            if temp.status == "offline":
                return {"error": f"Cannot sync {station_id}: station is offline."}
            if self.config.volcano.tick - temp.last_gps_sync_tick < 24:
                return {"error": f"{station_id} was already synced within the last 24 hours. Please wait."}

            drift = temp.clock_drift_ms
            if drift < 5:
                qual = "small"
            elif drift < 15:
                qual = "moderate"
            else:
                qual = "large"

            temp.clock_drift_ms = 0.0
            temp.last_gps_sync_tick = self.config.volcano.tick
            return {
                "success": True,
                "message": f"GPS sync for {station_id} complete. Clock drift was {qual} ({drift:.1f} ms) before reset.",
                "drift_qualitative": qual,
            }

        if station.status == "offline":
            return {"error": f"Cannot sync {station_id}: station is offline."}

        if self.config.volcano.tick - station.last_gps_sync_tick < 24:
            return {"error": f"{station_id} was already synced within the last 24 hours. Please wait."}

        drift = station.clock_drift_ms
        if drift < 5:
            qual = "small"
        elif drift < 15:
            qual = "moderate"
        else:
            qual = "large"

        station.clock_drift_ms = 0.0
        station.last_gps_sync_tick = self.config.volcano.tick

        return {
            "success": True,
            "message": f"GPS sync for {station_id} complete. Clock drift was {qual} ({drift:.1f} ms) before reset.",
            "drift_qualitative": qual,
        }

    @tool
    def maintain_station(self, station_id: str) -> dict:
        """Restore a degraded or offline seismic station to operational.

        Args:
            station_id: The ID of the seismic station to maintain.

        Returns:
            Confirmation message.
        """
        err = self._increment_calls()
        if err:
            return {"error": err}

        station = self.config.seismic_stations.get(station_id)
        if station is None:
            return {"error": f"Unknown station: {station_id}"}

        if station.status == "operational":
            return {"error": f"{station_id} is already operational."}

        volcano = self.config.volcano
        if volcano.operational_budget < 20.0:
            return {"error": "Insufficient budget: maintenance costs 20."}

        volcano.operational_budget -= 20.0
        station.status = "operational"

        self._add_event("station_restored", f"{station_id} ({station.name}) restored to operational.", [station_id])

        return {
            "success": True,
            "message": f"{station_id} ({station.name}) has been restored to operational status.",
        }

    @tool
    def get_event_log(self, count: int) -> dict:
        """Return the most recent events.

        Args:
            count: Number of events to retrieve (1–50).

        Returns:
            Dictionary with list of events.
        """
        err = self._increment_calls()
        if err:
            return {"error": err}

        if not isinstance(count, int) or count < 1 or count > 50:
            return {"error": "count must be between 1 and 50."}

        events = []
        for e in self.config.events[-count:]:
            events.append({
                "event_id": e.event_id,
                "tick": e.tick,
                "type": e.type,
                "description": e.description,
                "stations_involved": list(e.stations_involved),
            })

        return {"events": events, "count": len(events)}

    @tool
    def get_forecast(self) -> dict:
        """Return a weather forecast for the next 48 hours.

        Returns:
            Dictionary with weather forecast.
        """
        err = self._increment_calls()
        if err:
            return {"error": err}

        return {
            "forecast": self.config.volcano.weather,
            "current_tick": self.config.volcano.tick,
            "note": f"Weather is expected to remain {self.config.volcano.weather} for the next 48 hours.",
        }

    @tool
    def record_note(self, text: str) -> dict:
        """Append a free-text note to the observatory log.

        Args:
            text: Any text to record.

        Returns:
            Confirmation message.
        """
        err = self._increment_calls()
        if err:
            return {"error": err}

        self.config.notes.append(f"[Tick {self.config.volcano.tick}] {text}")

        return {"message": "Note recorded."}


TOOL_CLASS = SeismicWatch
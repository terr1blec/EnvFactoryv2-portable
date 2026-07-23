from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
import math

from src.utils.decorator import tool

# ============================================================
# Database Schema — Pydantic v2 Models
# ============================================================

class Grid(BaseModel):
    """Top-level grid status and cumulative metrics."""
    grid_id: str = Field(default="TheGridControl", description="Fixed identifier for this grid.")
    dispatch_hour: int = Field(default=1, ge=1, le=16, description="Current hour of simulation (1–16).")
    total_operations: int = Field(default=0, ge=0, description="Cumulative count of state-changing operations.")
    total_load_served_mwh: float = Field(default=0.0, ge=0.0, description="Cumulative MWh of load successfully served.")
    total_fuel_cost: float = Field(default=0.0, ge=0.0, description="Cumulative fuel cost from dispatched generation ($).")
    total_startup_cost: float = Field(default=0.0, ge=0.0, description="Cumulative startup costs incurred ($).")
    total_congestion_cost: float = Field(default=0.0, ge=0.0, description="Accumulated congestion rent ($).")
    total_curtailed_load_mwh: float = Field(default=0.0, ge=0.0, description="Load shed due to cascading failure or insufficient generation.")
    score: float = Field(default=0.0, description="Performance score: load_served*100 - fuel_cost - startup*10 - curtailed*500 + emissions_bonus/penalty.")
    score_finalized: bool = Field(default=False, description="Whether emissions bonus/penalty has been applied.")
    cascade_active: bool = Field(default=False, description="True when cascading failure is in progress.")
    cascade_timer: int = Field(default=0, description="Countdown timer while cascade_active.")
    cumulative_emissions_lbs: float = Field(default=0.0, ge=0.0, description="Total CO2 emissions in lbs.")
    notes: List[str] = Field(default=[], description="Free-text notes recorded by the operator.")
    cascade_events: List[Dict[str, Any]] = Field(default=[], description="Log of all cascading failure events.")
    last_gen_outputs: Dict[str, float] = Field(default={}, description="Generator outputs from previous dispatch hour (for ramp checks).")
    power_flow_solved_this_hour: bool = Field(default=False, description="Whether solve_power_flow has been called this hour.")


class Bus(BaseModel):
    """A bus (node) in the power network."""
    bus_id: str = Field(..., description="Identifier: Bus-1 through Bus-6.")
    voltage_kv: int = Field(default=138, description="Nominal voltage (kV).")
    base_demand_mw: float = Field(default=0.0, description="Forecast base load at this bus for the current hour.")
    actual_demand_mw: float = Field(default=0.0, description="Real load for power balance (may deviate from forecast).")
    locational_marginal_price: float = Field(default=0.0, description="LMP at this bus for the current hour ($/MWh).")
    net_injection_mw: float = Field(default=0.0, description="Net MW injected (generation - load).")


class Generator(BaseModel):
    """A generator unit."""
    gen_id: str = Field(..., description="Identifier: Gen-1, Gen-2, Gen-3.")
    bus_id: str = Field(..., description="Bus where connected.")
    type: str = Field(..., description="Descriptive type (e.g., Coal/Steam).")
    pmin_mw: int = Field(..., ge=0, description="Minimum stable generation (MW).")
    pmax_mw: int = Field(..., ge=0, description="Maximum output (MW).")
    current_output_mw: float = Field(default=0.0, ge=0.0, description="Current dispatched MW output.")
    is_committed: bool = Field(default=False, description="Whether online/synchronized.")
    fuel_cost_a: float = Field(default=0.0, ge=0.0, exclude=True, description="Quadratic fuel cost coefficient a ($).")
    fuel_cost_b: float = Field(default=0.0, ge=0.0, exclude=True, description="Linear fuel cost coefficient b ($/MWh).")
    fuel_cost_c: float = Field(default=0.0, ge=0.0, exclude=True, description="Constant fuel cost coefficient c ($).")
    startup_cost: int = Field(default=0, ge=0, exclude=True, description="Cost to start the unit ($).")
    shutdown_cost: int = Field(default=0, ge=0, exclude=True, description="Cost to shut down ($).")
    ramp_up_mw_per_h: int = Field(default=0, ge=0, exclude=True, description="Maximum MW increase per hour.")
    ramp_down_mw_per_h: int = Field(default=0, ge=0, exclude=True, description="Maximum MW decrease per hour.")
    min_uptime_h: int = Field(default=0, ge=0, exclude=True, description="Minimum hours online once committed.")
    min_downtime_h: int = Field(default=0, ge=0, exclude=True, description="Minimum hours offline once decommitted.")
    hours_since_commit: int = Field(default=0, ge=0, description="Hours since last committed.")
    hours_since_decommit: int = Field(default=0, ge=0, description="Hours since last decommitted.")
    is_must_run: bool = Field(default=False, exclude=True, description="Whether generator is must-run (cannot be decommitted).")
    co2_rate_lbs_per_mwh: int = Field(default=0, ge=0, exclude=True, description="Emission factor (lbs CO2/MWh).")


class TransmissionLine(BaseModel):
    """A transmission line connecting two buses."""
    line_id: str = Field(..., description="Identifier: Line-1 through Line-7.")
    from_bus: str = Field(..., description="Sending bus.")
    to_bus: str = Field(..., description="Receiving bus.")
    reactance_pu: float = Field(..., ge=0.0, description="Per-unit reactance.")
    static_rating_mw: int = Field(..., ge=0, description="Conservative nameplate rating (MW).")
    true_thermal_limit_mw: int = Field(default=0, ge=0, exclude=True, description="Actual physical limit (MW).")
    current_flow_mw: float = Field(default=0.0, description="Current real power flow (MW), positive = from→to.")
    overload_pct: float = Field(default=0.0, ge=0.0, description="Overload % above true_thermal_limit; 0 if below.")
    overload_duration_h: int = Field(default=0, ge=0, description="Consecutive hours overloaded at >10%.")
    is_outaged: bool = Field(default=False, description="Whether tripped and out of service.")
    outage_timer: int = Field(default=0, ge=0, description="Countdown to restoration (hours).")
    ambient_temp_c: int = Field(default=20, description="Current ambient temperature (°C).")


class WindFarm(BaseModel):
    """Wind farm at Bus-1."""
    current_output_mw: float = Field(default=0.0, description="Current actual wind generation (MW).")
    capacity_mw: int = Field(default=40, description="Installed capacity (MW).")
    forecast_mw: float = Field(default=0.0, description="Day-ahead wind forecast (MW).")
    wind_history: List[float] = Field(default=[], description="Record of actual wind output each hour.")
    last_wind_test_hour: int = Field(default=0, description="Hour when wind_pattern_test was last called.")


class TheGridControlScenario(BaseModel):
    """Top-level scenario model — the complete state of the grid environment."""
    grid: Grid = Field(default_factory=Grid, description="Grid-level status and metrics.")
    buses: Dict[str, Bus] = Field(default={}, description="All buses keyed by bus_id.")
    generators: Dict[str, Generator] = Field(default={}, description="All generators keyed by gen_id.")
    lines: Dict[str, TransmissionLine] = Field(default={}, description="All transmission lines keyed by line_id.")
    wind_farm: WindFarm = Field(default_factory=WindFarm, description="Wind farm at Bus-1.")
    load_profile_hours: Dict[int, Dict[str, float]] = Field(default={}, description="Hourly load profiles: hour -> {total_demand, bus3, bus4, bus5}.")
    ambient_temp_profile: Dict[int, int] = Field(default={}, description="Hour -> ambient temperature mapping.")


DATABASE_SCHEMA = [Grid, Bus, Generator, TransmissionLine, WindFarm, TheGridControlScenario]


# ============================================================
# Helper: Deterministic pseudo-random variation
# ============================================================

def _deterministic_noise(hour: int, bus_index: int, seed_offset: int = 0) -> float:
    """Produce a deterministic ± variation using hour, bus_index and a seed_offset."""
    val = (hour * 7 + bus_index * 13 + seed_offset * 31) % 100
    return (val / 100.0) * 2.0 - 1.0  # range ~[-1, 1]


# ============================================================
# Environment Class
# ============================================================

class TheGridControl:
    """A power grid dispatch and cascading failure environment.
    
    The assistant acts as an ISO/RTO system operator managing a 6-bus power network
    over 48 hourly dispatch intervals. Hidden generator constraints, true line thermal
    ratings, wind patterns, and N-1 security criteria must be discovered through probing.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        cfg = config.copy() if config else {}

        # Build default buses
        default_buses = {
            f"Bus-{i}": Bus(bus_id=f"Bus-{i}") for i in range(1, 7)
        }

        # Build default generators with hidden values
        default_gens = {
            "Gen-1": Generator(
                gen_id="Gen-1", bus_id="Bus-1", type="Coal/Steam",
                pmin_mw=100, pmax_mw=220,
                fuel_cost_a=0.00045, fuel_cost_b=13.5, fuel_cost_c=177,
                startup_cost=100, shutdown_cost=50,
                ramp_up_mw_per_h=55, ramp_down_mw_per_h=55,
                min_uptime_h=4, min_downtime_h=4,
                is_must_run=True, co2_rate_lbs_per_mwh=2200,
                is_committed=True,  # Gen-1 starts committed (must-run)
                current_output_mw=100.0,  # starts at pmin
                hours_since_commit=1,
            ),
            "Gen-2": Generator(
                gen_id="Gen-2", bus_id="Bus-2", type="Gas/CT",
                pmin_mw=10, pmax_mw=100,
                fuel_cost_a=0.001, fuel_cost_b=40.0, fuel_cost_c=130,
                startup_cost=200, shutdown_cost=100,
                ramp_up_mw_per_h=50, ramp_down_mw_per_h=50,
                min_uptime_h=3, min_downtime_h=2,
                is_must_run=False, co2_rate_lbs_per_mwh=1200,
                is_committed=False, current_output_mw=0.0,
            ),
            "Gen-3": Generator(
                gen_id="Gen-3", bus_id="Bus-6", type="Oil/Steam",
                pmin_mw=10, pmax_mw=40,
                fuel_cost_a=0.005, fuel_cost_b=17.7, fuel_cost_c=137,
                startup_cost=60, shutdown_cost=0,
                ramp_up_mw_per_h=20, ramp_down_mw_per_h=20,
                min_uptime_h=1, min_downtime_h=1,
                is_must_run=False, co2_rate_lbs_per_mwh=1700,
                is_committed=False, current_output_mw=0.0,
            ),
        }

        # Build default lines with topology
        line_data = [
            ("Line-1", "Bus-1", "Bus-2", 0.170, 200),
            ("Line-2", "Bus-2", "Bus-3", 0.037, 100),
            ("Line-3", "Bus-1", "Bus-4", 0.258, 100),
            ("Line-4", "Bus-2", "Bus-4", 0.197, 100),
            ("Line-5", "Bus-4", "Bus-5", 0.037, 100),
            ("Line-6", "Bus-5", "Bus-6", 0.140, 100),
            ("Line-7", "Bus-3", "Bus-6", 0.018, 100),
        ]
        default_lines = {}
        for lid, fb, tb, x, sr in line_data:
            default_lines[lid] = TransmissionLine(
                line_id=lid, from_bus=fb, to_bus=tb,
                reactance_pu=x, static_rating_mw=sr,
            )

        # Build load profile
        hourly_demand = {
            1: 175, 2: 165, 3: 158, 4: 154, 5: 155, 6: 160,
            7: 173, 8: 178, 9: 187, 10: 207, 11: 229, 12: 236,
            13: 242, 14: 244, 15: 249, 16: 256, 17: 256, 18: 247,
            19: 246, 20: 237, 21: 237, 22: 233, 23: 209, 24: 196,
        }
        load_profile = {}
        for h in range(1, 17):
            total = float(hourly_demand[h])
            bus3 = total * 0.20
            bus4 = total * 0.40
            bus5 = total * 0.40
            load_profile[h] = {"total": total, "bus3": bus3, "bus4": bus4, "bus5": bus5}

        # Ambient temperature profile (single diurnal cycle)
        temp_profile = {}
        for h in range(1, 17):
            base_h = ((h - 1) % 24) + 1
            if base_h <= 6:
                temp = 12
            elif base_h <= 10:
                temp = 20
            elif base_h <= 15:
                temp = 30
            elif base_h <= 20:
                temp = 28
            else:
                temp = 18
            temp_profile[h] = temp

        # Set up initial state
        # Merge with provided config so defaults can be overridden
        merged = {
            "grid": cfg.get("grid", {}),
            "buses": cfg.get("buses", default_buses),
            "generators": cfg.get("generators", default_gens),
            "lines": cfg.get("lines", default_lines),
            "wind_farm": cfg.get("wind_farm", {}),
            "load_profile_hours": cfg.get("load_profile_hours", load_profile),
            "ambient_temp_profile": cfg.get("ambient_temp_profile", temp_profile),
        }

        self.config = TheGridControlScenario(**merged)

        # Initialize hourly state (load, wind, line ratings) for hour 1
        self._update_hourly_state(1)
        # Do NOT record wind history here — it is recorded when the hour advances in advance_hour()

        # Initialize last_gen_outputs from current state
        for gid, gen in self.config.generators.items():
            self.config.grid.last_gen_outputs[gid] = gen.current_output_mw

    # ----------------------------------------------------------
    # Internal helpers
    # ----------------------------------------------------------

    def _increment_operations(self):
        self.config.grid.total_operations += 1

    def _get_ambient_temp(self, hour: int) -> int:
        return self.config.ambient_temp_profile.get(hour, 20)

    def _compute_true_thermal_limit(self, line: TransmissionLine, temp_c: int) -> int:
        """Compute true thermal limit based on ambient temperature."""
        sr = line.static_rating_mw
        if temp_c > 30:
            return sr  # lowest: static rating
        elif temp_c < 15:
            # highest: 1.3x for Line-1, 1.4x for others
            if line.line_id == "Line-1":
                return int(sr * 1.3)
            else:
                return int(sr * 1.4)
        else:
            # mid: 1.1x for Line-1, 1.2x for others
            if line.line_id == "Line-1":
                return int(sr * 1.1)
            else:
                return int(sr * 1.2)

    def _get_wind_output(self, hour: int) -> tuple:
        """Return (actual_mw, forecast_mw) for the given hour, deterministically."""
        base_h = ((hour - 1) % 24) + 1
        
        # Actual wind pattern
        if base_h <= 4:
            actual_avg = 32.0
            forecast_ratio = 0.88
        elif base_h <= 8:
            actual_avg = 25.0
            forecast_ratio = 0.90
        elif base_h <= 12:
            actual_avg = 15.0
            forecast_ratio = 1.20
        elif base_h <= 16:
            actual_avg = 10.0
            forecast_ratio = 1.20
        elif base_h <= 20:
            actual_avg = 18.0
            forecast_ratio = 1.10
        else:
            actual_avg = 28.0
            forecast_ratio = 0.93

        # Add deterministic ±5 MW noise
        noise = _deterministic_noise(hour, 9) * 5.0
        actual = max(0.0, actual_avg + noise)
        forecast = actual * forecast_ratio
        # But forecast is provided as day-ahead, slightly smoothed
        # Make forecast a clean value
        forecast_base = actual_avg * forecast_ratio
        forecast = max(0.0, forecast_base + _deterministic_noise(hour, 10) * 2.0)
        actual = max(0.0, min(40.0, actual))
        forecast = max(0.0, min(40.0, forecast))
        return (round(actual, 1), round(forecast, 1))

    def _get_load_for_hour(self, hour: int) -> Dict[str, float]:
        """Return load data for a given hour: total, bus3, bus4, bus5."""
        profile = self.config.load_profile_hours.get(hour, 
            {"total": 175.0, "bus3": 35.0, "bus4": 70.0, "bus5": 70.0})
        
        total = profile["total"]
        # Add ±5% hidden noise to actual load
        noise_factor = 1.0 + _deterministic_noise(hour, 5) * 0.05
        actual_total = total * noise_factor
        
        bus3 = profile["bus3"] * noise_factor
        bus4 = profile["bus4"] * noise_factor
        bus5 = profile["bus5"] * noise_factor
        
        return {
            "forecast_total": total,
            "actual_total": round(actual_total, 2),
            "bus3_forecast": profile["bus3"],
            "bus4_forecast": profile["bus4"],
            "bus5_forecast": profile["bus5"],
            "bus3_actual": round(bus3, 2),
            "bus4_actual": round(bus4, 2),
            "bus5_actual": round(bus5, 2),
        }

    def _update_hourly_state(self, hour: int):
        """Update buses, wind, and line ratings for the given hour."""
        # Update ambient temperature for all lines
        temp_c = self._get_ambient_temp(hour)
        for lid, line in self.config.lines.items():
            line.ambient_temp_c = temp_c
            line.true_thermal_limit_mw = self._compute_true_thermal_limit(line, temp_c)

        # Update wind
        actual_wind, forecast_wind = self._get_wind_output(hour)
        self.config.wind_farm.current_output_mw = actual_wind
        self.config.wind_farm.forecast_mw = forecast_wind
        # Wind history is recorded in advance_hour, not here.
        # Update bus loads
        load_data = self._get_load_for_hour(hour)
        buses = self.config.buses
        # Ensure buses exist
        for bid in ["Bus-1", "Bus-2", "Bus-3", "Bus-4", "Bus-5", "Bus-6"]:
            if bid not in buses:
                buses[bid] = Bus(bus_id=bid)
        
        buses["Bus-1"].base_demand_mw = 0.0
        buses["Bus-1"].actual_demand_mw = 0.0
        buses["Bus-2"].base_demand_mw = 0.0
        buses["Bus-2"].actual_demand_mw = 0.0
        buses["Bus-3"].base_demand_mw = load_data["bus3_forecast"]
        buses["Bus-3"].actual_demand_mw = load_data["bus3_actual"]
        buses["Bus-4"].base_demand_mw = load_data["bus4_forecast"]
        buses["Bus-4"].actual_demand_mw = load_data["bus4_actual"]
        buses["Bus-5"].base_demand_mw = load_data["bus5_forecast"]
        buses["Bus-5"].actual_demand_mw = load_data["bus5_actual"]
        buses["Bus-6"].base_demand_mw = 0.0
        buses["Bus-6"].actual_demand_mw = 0.0

    def _build_b_matrix(self, in_service_lines: List[str]) -> tuple:
        """Build the B (susceptance) matrix for DC power flow.
        
        Returns:
            (B_matrix, bus_order) where B_matrix is 6x6, bus_order is list of bus_ids.
        """
        bus_order = ["Bus-1", "Bus-2", "Bus-3", "Bus-4", "Bus-5", "Bus-6"]
        n = len(bus_order)
        bus_index = {b: i for i, b in enumerate(bus_order)}
        
        # Initialize B matrix (all zeros)
        B = [[0.0] * n for _ in range(n)]
        
        for lid, line in self.config.lines.items():
            if lid not in in_service_lines:
                continue
            i = bus_index[line.from_bus]
            j = bus_index[line.to_bus]
            susceptance = 1.0 / line.reactance_pu
            B[i][i] += susceptance
            B[j][j] += susceptance
            B[i][j] -= susceptance
            B[j][i] -= susceptance
        
        return (B, bus_order)

    def _gauss_elimination(self, A: List[List[float]], b: List[float]) -> List[float]:
        """Solve Ax = b using Gaussian elimination for a small system."""
        n = len(A)
        # Augmented matrix
        aug = [row[:] + [b[i]] for i, row in enumerate(A)]
        
        # Forward elimination
        for col in range(n):
            # Partial pivoting
            max_row = max(range(col, n), key=lambda r: abs(aug[r][col]))
            if abs(aug[max_row][col]) < 1e-12:
                continue  # singular, skip
            aug[col], aug[max_row] = aug[max_row], aug[col]
            
            pivot = aug[col][col]
            for r in range(col + 1, n):
                factor = aug[r][col] / pivot
                for c in range(col, n + 1):
                    aug[r][c] -= factor * aug[col][c]
        
        # Back substitution
        x = [0.0] * n
        for i in range(n - 1, -1, -1):
            if abs(aug[i][i]) < 1e-12:
                x[i] = 0.0
            else:
                s = aug[i][n]
                for j in range(i + 1, n):
                    s -= aug[i][j] * x[j]
                x[i] = s / aug[i][i]
        return x

    def _solve_dc_power_flow(self) -> Dict[str, Any]:
        """Solve DC power flow with currently committed generators and loads.
        
        Returns dict with flows, bus_prices, total_generation, total_load, etc.
        """
        buses = self.config.buses
        gens = self.config.generators
        lines = self.config.lines
        wind = self.config.wind_farm
        
        bus_order = ["Bus-1", "Bus-2", "Bus-3", "Bus-4", "Bus-5", "Bus-6"]
        bus_index = {b: i for i, b in enumerate(bus_order)}
        n = len(bus_order)
        
        # Determine in-service lines
        in_service = [lid for lid, line in lines.items() if not line.is_outaged]
        
        # Build net injections P (generation - load - wind at bus 1)
        # Wind is negative generation at Bus-1
        P = [0.0] * n
        
        # Add generation
        for gid, gen in gens.items():
            if gen.is_committed and gen.current_output_mw > 0:
                bi = bus_index[gen.bus_id]
                P[bi] += gen.current_output_mw
        
        # Add wind at Bus-1 (negative load)
        bi_wind = bus_index["Bus-1"]
        P[bi_wind] += wind.current_output_mw
        
        # Subtract load
        for bid, bus in buses.items():
            bi = bus_index[bid]
            P[bi] -= bus.actual_demand_mw
        
        # Net injection check: total generation must ≈ total load
        total_gen = sum(gen.current_output_mw for gen in gens.values() if gen.is_committed) + wind.current_output_mw
        total_load = sum(bus.actual_demand_mw for bid, bus in buses.items())
        
        if total_load <= 0:
            total_load = 0.0
        
        # Build B matrix
        B, _ = self._build_b_matrix(in_service)
        
        # Remove slack bus (Bus-1) from matrix for solving
        slack_idx = 0  # Bus-1 is slack
        
        # Reduced system: remove slack row/col
        reduced_n = n - 1
        B_red = []
        P_red = []
        bus_red_indices = []
        for i in range(n):
            if i == slack_idx:
                continue
            row = []
            for j in range(n):
                if j == slack_idx:
                    continue
                row.append(B[i][j])
            B_red.append(row)
            P_red.append(P[i])
            bus_red_indices.append(i)
        
        # Solve for theta angles (relative to slack)
        theta_red = self._gauss_elimination(B_red, P_red)
        
        # Full theta vector (slack = 0)
        theta = [0.0] * n
        for idx, val in zip(bus_red_indices, theta_red):
            theta[idx] = val
        
        # Compute line flows
        flows = {}
        for lid, line in lines.items():
            if line.is_outaged:
                flows[lid] = 0.0
            else:
                i = bus_index[line.from_bus]
                j = bus_index[line.to_bus]
                flow = (theta[i] - theta[j]) / line.reactance_pu
                flows[lid] = round(flow, 2)
                line.current_flow_mw = round(flow, 2)
        
        # Check for infeasible solution (large mismatch)
        mismatch = abs(total_gen - total_load)
        blackout = False
        load_curtailed = 0.0
        
        if mismatch > 5.0 and total_load > total_gen + 1.0:
            # Cannot serve all load - curtail
            blackout = True
            load_curtailed = total_load
            # All load curtailed
            load_curtailed = round(total_load, 2)
        
        # Check for islanding - buses disconnected from generation
        # Simplified: if a load bus has no path to any generator
        bus_has_gen = {b: False for b in bus_order}
        for gid, gen in gens.items():
            if gen.is_committed and gen.current_output_mw > 0:
                bus_has_gen[gen.bus_id] = True
        
        # Find connected components through in-service lines
        adj = {b: [] for b in bus_order}
        for lid in in_service:
            line = lines[lid]
            adj[line.from_bus].append(line.to_bus)
            adj[line.to_bus].append(line.from_bus)
        
        # BFS from buses with generation
        energized = set()
        for b in bus_order:
            if bus_has_gen.get(b, False):
                # BFS
                stack = [b]
                visited = set()
                while stack:
                    node = stack.pop()
                    if node in visited:
                        continue
                    visited.add(node)
                    for nb in adj.get(node, []):
                        if nb not in visited:
                            stack.append(nb)
                energized = energized.union(visited)
        
        # Check for isolated load buses
        if not blackout:
            for bid, bus in buses.items():
                if bus.actual_demand_mw > 0 and bid not in energized:
                    # This bus is islanded - its load is curtailed
                    load_curtailed += bus.actual_demand_mw
            load_curtailed = round(load_curtailed, 2)
        
        # Compute net injections for display
        for bid, bus in buses.items():
            bi = bus_index[bid]
            bus.net_injection_mw = round(P[bi], 2)
        
        # Compute LMPs
        lmps = self._compute_lmps(bus_order, bus_index, theta, flows, in_service)
        
        result = {
            "flows": flows,
            "bus_prices": lmps,
            "total_generation_mw": round(total_gen, 2),
            "total_load_mw": round(total_load, 2),
            "total_losses_mw": round(abs(total_gen - total_load), 2),
            "lines_tripped": [],
            "cascade_occurred": False,
            "load_curtailed_mw": load_curtailed,
            "blackout": blackout,
        }
        
        return result

    def _compute_lmps(self, bus_order, bus_index, theta, flows, in_service):
        """Compute locational marginal prices at each bus."""
        gens = self.config.generators
        lines = self.config.lines
        buses = self.config.buses
        
        # Find the marginal generator (the one with highest marginal cost that's between pmin and pmax)
        # Marginal cost = 2*a*P + b
        marginal_costs = {}
        marginal_gen = None
        marginal_mc = 0.0
        
        for gid, gen in gens.items():
            if gen.is_committed and gen.current_output_mw > 0:
                mc = 2 * gen.fuel_cost_a * gen.current_output_mw + gen.fuel_cost_b
                marginal_costs[gid] = mc
                if mc > marginal_mc:
                    marginal_mc = mc
                    marginal_gen = gid
        
        if marginal_gen is None:
            # No generator running - use Gen-1's cost at pmin as reference
            gen1 = gens["Gen-1"]
            marginal_mc = 2 * gen1.fuel_cost_a * gen1.pmin_mw + gen1.fuel_cost_b
        
        system_lambda = marginal_mc
        
        # Find congested lines (flow >= static rating)
        congested_lines = []
        for lid in in_service:
            line = lines[lid]
            if abs(flows.get(lid, 0)) >= line.static_rating_mw:
                congested_lines.append(lid)
        
        # Compute PTDFs for each congested line
        # PTDF_{k, line-i-j} = (X_{k,from} - X_{k,to}) / x_ij
        # where X is the impedance matrix
        # Simplified: compute per line
        
        # For a simplified LMP, we compute:
        # LMP at bus k = system_lambda + sum over congested lines of PTDF_{k,line} * shadow_price
        
        # Estimate shadow prices for congested lines
        # A congested line's shadow price = lambda_upstream - lambda_downstream approximately
        shadow_prices = {}
        for lid in congested_lines:
            line = lines[lid]
            # Approximate: shadow price = fuel cost difference between marginal generators
            # at the two ends, weighted by how much the flow matters
            # Simplified: set shadow price = marginal_mc * 0.1 * (flow/rating)
            flow = abs(flows.get(lid, 0))
            if line.static_rating_mw > 0:
                shadow_prices[lid] = marginal_mc * 0.15 * (flow / line.static_rating_mw - 1.0)
            else:
                shadow_prices[lid] = 0.0
        
        # Compute PTDFs for all buses to all congested lines
        # PTDF_{k,line} = fraction of injection at bus k that flows on line
        # Simplified: compute using theta sensitivity
        # For a line i-j: PTDF_{k,ij} = (X_{ki} - X_{kj}) / x_ij
        
        lmps = {}
        n = len(bus_order)
        
        # Build full B matrix (for impedance computation)
        B_full, _ = self._build_b_matrix(in_service)
        
        # Compute the impedance matrix (X) from B
        # X = inv(B) with slack row/col set to 0
        # For a DC power flow with slack at bus 1:
        # We solve for X by inverting the reduced B matrix
        
        # X matrix (n x n)
        X = [[0.0] * n for _ in range(n)]
        
        # For each non-slack bus, solve B_red * X_col = e_i
        slack_idx = 0
        reduced_n = n - 1
        B_red = []
        for i in range(n):
            if i == slack_idx:
                continue
            row = []
            for j in range(n):
                if j == slack_idx:
                    continue
                row.append(B_full[i][j])
            B_red.append(row)
        
        # Solve for each column of X (reduced)
        for col_idx, bus_name in enumerate(bus_order):
            if col_idx == slack_idx:
                continue
            # Unit injection at this bus
            b = [0.0] * reduced_n
            # Map col_idx to reduced index
            red_idx = col_idx - 1 if col_idx > slack_idx else col_idx
            if col_idx > slack_idx:
                b[col_idx - 1] = 1.0
            else:
                b[col_idx] = 1.0
            
            x_col = self._gauss_elimination(B_red, b)
            
            # Fill X matrix
            full_idx = 0
            for ri in range(n):
                if ri == slack_idx:
                    continue
                X[ri][col_idx] = x_col[full_idx]
                full_idx += 1
            X[slack_idx][col_idx] = 0.0
        
        # Now compute LMPs
        for bus_name in bus_order:
            k = bus_index[bus_name]
            lmp = system_lambda
            
            for lid in congested_lines:
                line = lines[lid]
                i = bus_index[line.from_bus]
                j = bus_index[line.to_bus]
                # PTDF: sensitivity of flow on line i-j to injection at bus k
                ptdf = (X[k][i] - X[k][j]) / line.reactance_pu if line.reactance_pu > 0 else 0
                sp = shadow_prices.get(lid, 0)
                lmp += ptdf * sp
            
            # Ensure non-negative
            lmp = max(5.0, round(lmp, 2))
            lmps[bus_name] = lmp
        
        # Update bus LMPs
        for bid, lmp in lmps.items():
            if bid in buses:
                buses[bid].locational_marginal_price = lmp
        
        return lmps

    def _compute_fuel_cost(self, gen: Generator) -> float:
        """Compute hourly fuel cost for a generator: a*P^2 + b*P + c."""
        P = gen.current_output_mw
        if P <= 0 or not gen.is_committed:
            return 0.0
        return gen.fuel_cost_a * P * P + gen.fuel_cost_b * P + gen.fuel_cost_c

    def _check_and_process_overloads(self, flows: Dict[str, float]) -> Dict[str, Any]:
        """Check line overloads and trip lines if thresholds exceeded.
        
        Returns dict with tripped lines, cascade info.
        """
        lines = self.config.lines
        tripped_this_step = []
        
        for lid, line in lines.items():
            if line.is_outaged:
                continue
            
            flow = abs(flows.get(lid, 0))
            limit = line.true_thermal_limit_mw
            
            if limit > 0 and flow > limit:
                overload_pct = (flow - limit) / limit * 100.0
                line.overload_pct = round(overload_pct, 2)
                
                if overload_pct > 10.0:
                    line.overload_duration_h += 1
                    
                    # Trip conditions:
                    if overload_pct > 25.0 and line.overload_duration_h >= 1:
                        tripped_this_step.append(lid)
                    elif overload_pct > 10.0 and line.overload_duration_h >= 2:
                        tripped_this_step.append(lid)
                else:
                    line.overload_duration_h = 0
            else:
                line.overload_pct = 0.0
                line.overload_duration_h = 0
        
        return {"tripped": tripped_this_step}

    def _check_n1_security(self, flows: Dict[str, float]) -> List[str]:
        """N-1 security: if lines are loaded >80% of static rating,
        there is a ~5% chance each hour that a random line among those trips.
        Uses deterministic noise to decide."""
        lines = self.config.lines
        hour = self.config.grid.dispatch_hour
        
        at_risk = []
        for lid, line in lines.items():
            if line.is_outaged:
                continue
            flow = abs(flows.get(lid, 0))
            if line.static_rating_mw > 0 and flow > 0.8 * line.static_rating_mw:
                at_risk.append(lid)
        
        if not at_risk:
            return []
        
        tripped = []
        for lid in at_risk:
            parts = lid.split("-")
            line_idx = int(parts[1]) if len(parts) == 2 and parts[1].isdigit() else 0
            noise = _deterministic_noise(hour, line_idx, seed_offset=42)
            # noise in [-1, 1]; > 0.9 gives ~5% probability
            if noise > 0.9:
                tripped.append(lid)
        
        return tripped

    def _process_cascade(self, pf_result: Dict[str, Any]) -> Dict[str, Any]:
        """Process cascading trip sequence starting from current state."""
        lines = self.config.lines
        grid = self.config.grid
        gens = self.config.generators
        buses = self.config.buses
        wind = self.config.wind_farm
        all_tripped = []
        cascade_occurred = False
        
        # First check for overloads from the initial power flow
        flows = pf_result["flows"]
        check = self._check_and_process_overloads(flows)
        
        # Also check N-1 security: lines loaded >80% of static rating may trip
        n1_tripped = self._check_n1_security(flows)
        if n1_tripped:
            check["tripped"].extend(n1_tripped)
        
        while check["tripped"]:
            cascade_occurred = True
            grid.cascade_active = True
            grid.cascade_timer = 2  # Will count down each advance_hour
            
            for lid in check["tripped"]:
                if lid not in all_tripped:
                    line = lines[lid]
                    line.is_outaged = True
                    line.outage_timer = 4
                    line.current_flow_mw = 0.0
                    line.overload_pct = 0.0
                    line.overload_duration_h = 0
                    all_tripped.append(lid)
            
            # Re-solve power flow with outaged lines
            in_service = [lid for lid, line in lines.items() if not line.is_outaged]
            
            # Recompute flows
            bus_order = ["Bus-1", "Bus-2", "Bus-3", "Bus-4", "Bus-5", "Bus-6"]
            bus_index = {b: i for i, b in enumerate(bus_order)}
            
            # gens, buses, wind already bound at top of method
            P = [0.0] * 6
            for gid, gen in gens.items():
                if gen.is_committed and gen.current_output_mw > 0:
                    bi = bus_index[gen.bus_id]
                    P[bi] += gen.current_output_mw
            bi_wind = bus_index["Bus-1"]
            P[bi_wind] += wind.current_output_mw
            for bid, bus in buses.items():
                bi = bus_index[bid]
                P[bi] -= bus.actual_demand_mw
            
            B, _ = self._build_b_matrix(in_service)
            
            slack_idx = 0
            reduced_n = 6 - 1
            B_red = []
            P_red = []
            for i in range(6):
                if i == slack_idx:
                    continue
                row = []
                for j in range(6):
                    if j == slack_idx:
                        continue
                    row.append(B[i][j])
                B_red.append(row)
                P_red.append(P[i])
            
            theta_red = self._gauss_elimination(B_red, P_red)
            theta = [0.0] * 6
            for idx, val in zip(range(1, 6), theta_red):
                theta[idx] = val
            
            new_flows = {}
            for lid, line in lines.items():
                if line.is_outaged:
                    new_flows[lid] = 0.0
                else:
                    i = bus_index[line.from_bus]
                    j = bus_index[line.to_bus]
                    flow = (theta[i] - theta[j]) / line.reactance_pu
                    new_flows[lid] = round(flow, 2)
                    line.current_flow_mw = round(flow, 2)
            
            flows = new_flows
            check = self._check_and_process_overloads(flows)
        
        # After cascade settles, compute load curtailment
        load_curtailed = 0.0
        bus_order_names = ["Bus-1", "Bus-2", "Bus-3", "Bus-4", "Bus-5", "Bus-6"]
        
        # Find energized buses
        in_service_final = [lid for lid, line in lines.items() if not line.is_outaged]
        adj = {b: [] for b in bus_order_names}
        for lid in in_service_final:
            line = lines[lid]
            adj[line.from_bus].append(line.to_bus)
            adj[line.to_bus].append(line.from_bus)
        
        bus_has_gen = {b: False for b in bus_order_names}
        for gid, gen in gens.items():
            if gen.is_committed and gen.current_output_mw > 0:
                bus_has_gen[gen.bus_id] = True
        
        energized = set()
        for b in bus_order_names:
            if bus_has_gen.get(b, False):
                stack = [b]
                visited = set()
                while stack:
                    node = stack.pop()
                    if node in visited:
                        continue
                    visited.add(node)
                    for nb in adj.get(node, []):
                        if nb not in visited:
                            stack.append(nb)
                energized = energized.union(visited)
        
        for bid, bus in buses.items():
            if bus.actual_demand_mw > 0 and bid not in energized:
                load_curtailed += bus.actual_demand_mw
        
        load_curtailed = round(load_curtailed, 2)
        
        # Record cascade event
        if all_tripped:
            grid.cascade_events.append({
                "hour": grid.dispatch_hour,
                "initiating_line": all_tripped[0] if all_tripped else "",
                "trip_sequence": all_tripped,
                "total_load_curtailed_mw": load_curtailed,
                "total_lines_lost": len(all_tripped),
            })
        
        # Cumulative curtailment is now updated in _update_metrics, not here.
        pf_result["lines_tripped"] = all_tripped
        pf_result["cascade_occurred"] = cascade_occurred
        pf_result["load_curtailed_mw"] = load_curtailed
        pf_result["flows"] = flows
        
        return pf_result

    def _update_metrics(self, pf_result: Dict[str, Any]):
        """Update cumulative metrics after power flow."""
        grid = self.config.grid
        generators = self.config.generators
        
        # Fuel cost
        total_fuel = 0.0
        for gid, gen in generators.items():
            total_fuel += self._compute_fuel_cost(gen)
        
        grid.total_fuel_cost += round(total_fuel, 2)
        
        # Load served
        total_demand = sum(bus.actual_demand_mw for bid, bus in self.config.buses.items())
        curtailed = pf_result.get("load_curtailed_mw", 0.0)
        served = max(0.0, total_demand - curtailed)
        grid.total_load_served_mwh += round(served, 2)
        grid.total_curtailed_load_mwh += round(curtailed, 2)
        
        # Congestion cost
        congestion = pf_result.get("congestion_cost", 0.0)
        grid.total_congestion_cost += round(congestion, 2)
        
        # Emissions
        emissions = 0.0
        for gid, gen in generators.items():
            if gen.is_committed and gen.current_output_mw > 0:
                emissions += gen.current_output_mw * gen.co2_rate_lbs_per_mwh
        grid.cumulative_emissions_lbs += round(emissions, 2)
        
        # Compute score (without bonus/penalty for now)
        score = (
            grid.total_load_served_mwh * 100.0 
            - grid.total_fuel_cost 
            - grid.total_startup_cost * 10.0 
            - grid.total_curtailed_load_mwh * 500.0
            - grid.total_congestion_cost
        )
        grid.score = round(score, 2)

    def _finalize_score(self):
        """Apply emissions bonus/penalty at the end."""
        grid = self.config.grid
        if grid.score_finalized:
            return
        grid.score_finalized = True
        emissions = grid.cumulative_emissions_lbs
        
        if emissions < 150000.0:
            grid.score += 300.0
        elif emissions > 250000.0:
            grid.score -= 500.0
        # No adjustment in between

    # ----------------------------------------------------------
    # Tools
    # ----------------------------------------------------------

    def _check_finalize(self):
        """Apply emissions bonus/penalty if simulation is complete."""
        if self.config.grid.dispatch_hour >= 16 and not self.config.grid.score_finalized:
            self._finalize_score()

    @tool
    def get_grid_status(self) -> dict:
        """Returns a JSON summary of the current grid state.

        Includes dispatch_hour, cumulative metrics, cascade_active, and lists
        of buses, lines, and generators with their visible attributes.

        Returns:
            Dictionary with full grid status summary.
        """
        self._increment_operations()
        self._check_finalize()
        grid = self.config.grid
        
        bus_list = []
        for bid, bus in self.config.buses.items():
            bus_list.append({
                "bus_id": bid,
                "voltage_kv": bus.voltage_kv,
                "lmp": bus.locational_marginal_price,
                "net_injection_mw": bus.net_injection_mw,
                "demand_mw": bus.actual_demand_mw,
            })
        
        line_list = []
        for lid, line in self.config.lines.items():
            line_list.append({
                "line_id": lid,
                "from_bus": line.from_bus,
                "to_bus": line.to_bus,
                "current_flow_mw": line.current_flow_mw,
                "static_rating_mw": line.static_rating_mw,
                "is_outaged": line.is_outaged,
                "outage_timer": line.outage_timer,
            })
        
        gen_list = []
        for gid, gen in self.config.generators.items():
            gen_list.append({
                "gen_id": gid,
                "bus_id": gen.bus_id,
                "type": gen.type,
                "pmin_mw": gen.pmin_mw,
                "pmax_mw": gen.pmax_mw,
                "current_output_mw": gen.current_output_mw,
                "is_committed": gen.is_committed,
            })
        
        return {
            "dispatch_hour": grid.dispatch_hour,
            "total_operations": grid.total_operations,
            "total_load_served_mwh": grid.total_load_served_mwh,
            "total_fuel_cost": grid.total_fuel_cost,
            "total_startup_cost": grid.total_startup_cost,
            "total_congestion_cost": grid.total_congestion_cost,
            "total_curtailed_load_mwh": grid.total_curtailed_load_mwh,
            "score": grid.score,
            "cascade_active": grid.cascade_active,
            "cascade_timer": grid.cascade_timer,
            "wind_output_mw": self.config.wind_farm.current_output_mw,
            "wind_forecast_mw": self.config.wind_farm.forecast_mw,
            "buses": bus_list,
            "lines": line_list,
            "generators": gen_list,
        }

    @tool
    def get_load_forecast(self) -> dict:
        """Returns the total system demand forecast for the current hour and next 4 hours.

        Also returns per-bus distribution fractions and current hour breakdown.

        Returns:
            Dictionary with forecast data.
        """
        self._increment_operations()
        hour = self.config.grid.dispatch_hour
        
        current = self._get_load_for_hour(hour)
        
        next_forecasts = []
        for h in range(hour + 1, min(hour + 5, 17)):
            ld = self._get_load_for_hour(h)
            next_forecasts.append(ld["forecast_total"])
        
        return {
            "current_hour_demand": current["forecast_total"],
            "forecast_next_4_hours": next_forecasts,
            "bus_factors": {"Bus-3": 0.20, "Bus-4": 0.40, "Bus-5": 0.40},
            "current_bus_breakdown": {
                "Bus-3": current["bus3_forecast"],
                "Bus-4": current["bus4_forecast"],
                "Bus-5": current["bus5_forecast"],
            },
        }

    @tool
    def inspect_generator(self, gen_id: str) -> dict:
        """Returns visible fields for a specified generator.

        Args:
            gen_id: Generator identifier (Gen-1, Gen-2, or Gen-3).

        Returns:
            Dictionary with visible generator attributes, or error message.
        """
        self._increment_operations()
        gen = self.config.generators.get(gen_id)
        if gen is None:
            return "Unknown generator."
        
        # Qualitative fuel cost description (hidden from exact coefficients)
        if gen.fuel_cost_a < 0.0008:
            cost_desc = "shallow quadratic"
        elif gen.fuel_cost_a < 0.003:
            cost_desc = "moderate linear"
        else:
            cost_desc = "steep quadratic"
        
        return {
            "gen_id": gen.gen_id,
            "bus_id": gen.bus_id,
            "type": gen.type,
            "pmin_mw": gen.pmin_mw,
            "pmax_mw": gen.pmax_mw,
            "current_output_mw": gen.current_output_mw,
            "is_committed": gen.is_committed,
            "fuel_cost_curve_description": cost_desc,
        }

    @tool
    def inspect_line(self, line_id: str) -> dict:
        """Returns visible fields for a specified transmission line.

        Args:
            line_id: Line identifier (Line-1 to Line-7).

        Returns:
            Dictionary with line attributes including overload status, or error message.
        """
        self._increment_operations()
        line = self.config.lines.get(line_id)
        if line is None:
            return "Unknown line."
        
        # Determine overload status qualitatively
        flow = abs(line.current_flow_mw)
        if flow <= line.static_rating_mw:
            status = "Normal"
        elif flow <= line.true_thermal_limit_mw:
            status = "Elevated"
        else:
            status = "Overloaded"
        
        return {
            "line_id": line.line_id,
            "from_bus": line.from_bus,
            "to_bus": line.to_bus,
            "reactance_pu": line.reactance_pu,
            "static_rating_mw": line.static_rating_mw,
            "current_flow_mw": line.current_flow_mw,
            "is_outaged": line.is_outaged,
            "overload_status": status,
        }

    @tool
    def get_wind_forecast(self) -> dict:
        """Returns the day-ahead wind forecast for the current hour and next 4 hours.

        Returns:
            Dictionary with forecast data and capacity.
        """
        self._increment_operations()
        hour = self.config.grid.dispatch_hour
        
        current = self._get_wind_output(hour)
        
        next_forecasts = []
        for h in range(hour + 1, min(hour + 5, 17)):
            _, fcast = self._get_wind_output(h)
            next_forecasts.append(fcast)
        
        return {
            "current_forecast_mw": current[1],
            "forecast_next_4_hours": next_forecasts,
            "capacity_mw": self.config.wind_farm.capacity_mw,
        }

    @tool
    def commit_generator(self, gen_id: str, action: str) -> str:
        """Starts or stops a generator.

        Args:
            gen_id: Generator identifier.
            action: "start" or "stop".

        Returns:
            Confirmation message or refusal with reason.
        """
        self._increment_operations()
        
        if self.config.grid.cascade_active:
            return "Cascading failure in progress. No dispatch actions allowed."
        
        gen = self.config.generators.get(gen_id)
        if gen is None:
            return "Unknown generator."
        
        if action == "start":
            if gen.is_committed:
                return "Generator is already online."
            # Check min downtime
            if gen.hours_since_decommit < gen.min_downtime_h:
                return f"Generator has only been offline for {gen.hours_since_decommit} hours; minimum downtime requirement prevents startup."
            
            # Start the generator
            gen.is_committed = True
            gen.hours_since_commit = 0
            gen.hours_since_decommit = 0
            gen.current_output_mw = float(gen.pmin_mw)  # Start at minimum output
            self.config.grid.total_startup_cost += gen.startup_cost
            
            return f"Generator {gen_id} started. Output set to {gen.pmin_mw} MW (Pmin)."
        
        elif action == "stop":
            if not gen.is_committed:
                return "Generator is already offline."
            
            # Check must-run
            if gen.is_must_run:
                return "This generator is designated as must-run and cannot be decommitted."
            
            # Check min uptime
            if gen.hours_since_commit < gen.min_uptime_h:
                return f"Generator has only been online for {gen.hours_since_commit} hours; minimum uptime requirement prevents shutdown."
            
            # Stop the generator
            gen.is_committed = False
            gen.current_output_mw = 0.0
            gen.hours_since_decommit = 0
            gen.hours_since_commit = 0
            self.config.grid.total_startup_cost += gen.shutdown_cost
            
            return f"Generator {gen_id} stopped."
        
        return f"Invalid action '{action}'. Use 'start' or 'stop'."

    @tool
    def dispatch_generator(self, gen_id: str, target_mw: float) -> str:
        """Sets a committed generator's output to target_mw.

        Args:
            gen_id: Generator identifier.
            target_mw: Desired output in MW.

        Returns:
            Confirmation message with new output or refusal with reason.
        """
        self._increment_operations()
        
        if self.config.grid.cascade_active:
            return "Cascading failure in progress. No dispatch actions allowed."
        
        gen = self.config.generators.get(gen_id)
        if gen is None:
            return "Unknown generator."
        
        if not gen.is_committed:
            return "Generator is not committed. Use commit_generator first."
        
        # Validate target range
        if target_mw < 0 or (target_mw > 0 and (target_mw < gen.pmin_mw or target_mw > gen.pmax_mw)):
            return "Target output must be between Pmin and Pmax."
        
        # If target is 0, it's "minimum generation" (synchronized but no output) - allowed only if already running
        if target_mw == 0 and not (gen.current_output_mw > 0 or gen.hours_since_commit == 0):
            return "Target output must be between Pmin and Pmax."
        
        # Ramp rate check
        prev_output = self.config.grid.last_gen_outputs.get(gen_id, gen.current_output_mw)
        change = target_mw - prev_output
        
        if change > 0 and change > gen.ramp_up_mw_per_h:
            return f"Ramp rate limit exceeded. Requested change of {change} MW/h exceeds maximum allowed change."
        if change < 0 and abs(change) > gen.ramp_down_mw_per_h:
            return f"Ramp rate limit exceeded. Requested change of {abs(change)} MW/h exceeds maximum allowed change."
        
        # Update output (last_gen_outputs is only updated in advance_hour, not here)
        gen.current_output_mw = target_mw
        
        return f"Generator {gen_id} output set to {target_mw} MW."

    @tool
    def solve_power_flow(self) -> dict:
        """Solves DC power flow and checks for overloads and cascading failures.

        This is the key computation step. Computes flows, LMPs, and handles
        line tripping and cascade propagation.

        Returns:
            Summary dictionary with flows, bus prices, line trips, cascade info.
        """
        self._increment_operations()
        
        if self.config.grid.cascade_active:
            return {"error": "Cascading failure in progress. Cannot solve power flow during cascade."}
        
        if self.config.grid.power_flow_solved_this_hour:
            return {"error": "Power flow has already been solved for this hour. Advance the hour first."}
        
        # Update hourly state for current hour
        self._update_hourly_state(self.config.grid.dispatch_hour)
        
        # Solve base power flow
        pf_result = self._solve_dc_power_flow()
        
        # Process any overloads / cascading
        if not pf_result.get("blackout", False):
            pf_result = self._process_cascade(pf_result)
        
        # Compute congestion cost
        congestion_cost = self._compute_congestion_cost(pf_result)
        pf_result["congestion_cost"] = congestion_cost
        
        # Update metrics
        self._update_metrics(pf_result)
        
        # Mark as solved for this hour
        self.config.grid.power_flow_solved_this_hour = True
        
        # Return summary
        return {
            "flows": pf_result["flows"],
            "bus_prices": pf_result["bus_prices"],
            "total_generation_mw": pf_result["total_generation_mw"],
            "total_load_mw": pf_result["total_load_mw"],
            "total_losses_mw": pf_result["total_losses_mw"],
            "lines_tripped": pf_result["lines_tripped"],
            "cascade_occurred": pf_result["cascade_occurred"],
            "load_curtailed_mw": pf_result["load_curtailed_mw"],
        }

    def _compute_congestion_cost(self, pf_result: Dict[str, Any]) -> float:
        """Compute congestion cost from LMP differences across lines."""
        buses = self.config.buses
        lines = self.config.lines
        flows = pf_result.get("flows", {})
        
        total_congestion = 0.0
        for lid, line in lines.items():
            if line.is_outaged:
                continue
            flow = abs(flows.get(lid, 0))
            if flow > 0 and line.static_rating_mw > 0 and flow >= line.static_rating_mw:
                from_lmp = buses.get(line.from_bus, Bus(bus_id=line.from_bus)).locational_marginal_price
                to_lmp = buses.get(line.to_bus, Bus(bus_id=line.to_bus)).locational_marginal_price
                diff = abs(to_lmp - from_lmp)
                total_congestion += diff * flow
        
        return round(total_congestion, 2)

    @tool
    def advance_hour(self) -> str:
        """Advances the simulation by one hour.

        Increments dispatch_hour, updates load, wind, line timers, and cascade state.

        Returns:
            Narrative summary of the hour advancement.
        """
        grid = self.config.grid
        
        if grid.dispatch_hour >= 16:
            self._finalize_score()
            return "Simulation complete. No further hours available."
        
        old_hour = grid.dispatch_hour
        new_hour = old_hour + 1
        
        # Save current generator outputs as previous for ramp checks
        for gid, gen in self.config.generators.items():
            grid.last_gen_outputs[gid] = gen.current_output_mw
        
        # Reset power flow solved flag
        grid.power_flow_solved_this_hour = False
        
        # Increment hour
        grid.dispatch_hour = new_hour
        
        # Update line outage timers
        restored_lines = []
        for lid, line in self.config.lines.items():
            if line.is_outaged:
                line.outage_timer -= 1
                if line.outage_timer <= 0:
                    line.is_outaged = False
                    line.outage_timer = 0
                    line.overload_duration_h = 0
                    line.overload_pct = 0.0
                    restored_lines.append(lid)
        
        # Update generator hours_since timers
        for gid, gen in self.config.generators.items():
            if gen.is_committed:
                gen.hours_since_commit += 1
                gen.hours_since_decommit = 0
            else:
                gen.hours_since_decommit += 1
                gen.hours_since_commit = 0
        
        # Update cascade timer
        cascade_ended = False
        if grid.cascade_active:
            grid.cascade_timer -= 1
            if grid.cascade_timer <= 0:
                # Check if no new lines tripped this hour (cascade_timer was not reset)
                # Actually, cascade_timer gets reset to 2 when new lines trip during solve_power_flow
                # If it reaches 0 without being reset, cascade has ended
                grid.cascade_active = False
                grid.cascade_timer = 0
                cascade_ended = True
        
        # Update wind history with the old hour's wind before updating to new hour
        self.config.wind_farm.wind_history.append(self.config.wind_farm.current_output_mw)
        
        # Update hourly state for the new hour
        self._update_hourly_state(new_hour)
        
        # Build narrative
        load_data = self._get_load_for_hour(new_hour)
        wind_actual, wind_forecast = self._get_wind_output(new_hour)
        
        events = []
        if restored_lines:
            events.append(f"Lines restored: {', '.join(restored_lines)}")
        if cascade_ended:
            events.append("Cascading failure has ended.")
        
        narrative = (
            f"Hour {old_hour} advanced to Hour {new_hour}. "
            f"Total demand: {load_data['forecast_total']} MW. "
            f"Wind output: {wind_actual} MW (forecast: {wind_forecast} MW). "
            f"Cascade active: {grid.cascade_active}. "
        )
        if events:
            narrative += "Notable events: " + " ".join(events)
        
        return narrative

    @tool
    def get_market_report(self) -> dict:
        """Returns summary of the current hour's market outcomes.

        Returns:
            Dictionary with LMPs, costs, load served, and system lambda.
        """
        self._increment_operations()
        self._check_finalize()
        buses = self.config.buses
        grid = self.config.grid
        
        lmps = {}
        for bid, bus in buses.items():
            lmps[bid] = bus.locational_marginal_price
        
        total_demand = sum(bus.actual_demand_mw for bid, bus in buses.items())
        
        # Find system lambda (marginal cost of system without congestion)
        generators = self.config.generators
        marginal_costs = []
        for gid, gen in generators.items():
            if gen.is_committed and gen.current_output_mw > 0:
                mc = 2 * gen.fuel_cost_a * gen.current_output_mw + gen.fuel_cost_b
                marginal_costs.append(mc)
        system_lambda = max(marginal_costs) if marginal_costs else 0.0
        
        return {
            "lmps": lmps,
            "total_congestion_cost": grid.total_congestion_cost,
            "total_fuel_cost": grid.total_fuel_cost,
            "total_startup_costs": grid.total_startup_cost,
            "load_served_mwh": grid.total_load_served_mwh,
            "total_demand_mw": round(total_demand, 2),
            "system_lambda": round(system_lambda, 2),
        }

    @tool
    def get_cascade_history(self) -> list:
        """Returns event log of all cascading failures.

        Returns:
            List of cascade event dicts, or string if none occurred.
        """
        self._increment_operations()
        if not self.config.grid.cascade_events:
            return "No cascading failures have occurred yet."
        return self.config.grid.cascade_events

    @tool
    def run_diagnostic_test(self, test_type: str, params: dict = {}) -> str:
        """Experimentation tool for probing hidden mechanics.

        Available tests:
        - "ramp_test": params {gen_id, ramp_direction ("up"|"down"), step_mw}
        - "line_push_test": params {line_id, target_flow_mw}
        - "wind_pattern_test": params none — returns last 24h actual wind data

        Args:
            test_type: Type of diagnostic test.
            params: Parameters for the test.

        Returns:
            Diagnostic result string.
        """
        self._increment_operations()
        
        if test_type == "ramp_test":
            gen_id = params.get("gen_id")
            direction = params.get("ramp_direction")
            step_mw = params.get("step_mw", 0)
            
            gen = self.config.generators.get(gen_id)
            if gen is None:
                return "Unknown generator."
            if not gen.is_committed:
                return "Generator is not committed."
            
            prev = self.config.grid.last_gen_outputs.get(gen_id, gen.current_output_mw)
            
            if direction == "up":
                if step_mw > gen.ramp_up_mw_per_h:
                    return f"Ramp limit exceeded at {step_mw} MW/h change."
                else:
                    return "Ramp step accepted."
            elif direction == "down":
                if step_mw > gen.ramp_down_mw_per_h:
                    return f"Ramp limit exceeded at {step_mw} MW/h change."
                else:
                    return "Ramp step accepted."
            else:
                return "Invalid ramp_direction. Use 'up' or 'down'."
        
        elif test_type == "line_push_test":
            line_id = params.get("line_id")
            target_flow = params.get("target_flow_mw", 0)
            
            line = self.config.lines.get(line_id)
            if line is None:
                return "Unknown line."
            
            if target_flow <= line.true_thermal_limit_mw:
                if target_flow <= line.static_rating_mw:
                    return f"Flow of {target_flow} MW accepted. Line status: Normal"
                else:
                    return f"Flow of {target_flow} MW accepted. Line status: Elevated"
            else:
                # Check if it would trip
                overload = (target_flow - line.true_thermal_limit_mw) / line.true_thermal_limit_mw * 100.0
                if overload > 25.0:
                    return f"Flow of {target_flow} MW would trip this line."
                else:
                    return f"Flow of {target_flow} MW accepted. Line status: Overloaded"
        
        elif test_type == "wind_pattern_test":
            hour = self.config.grid.dispatch_hour
            wf = self.config.wind_farm
            
            if hour - wf.last_wind_test_hour < 6 and wf.last_wind_test_hour > 0:
                return "Data not available yet. This test can only be called once per 6 hours of simulation time."
            
            wf.last_wind_test_hour = hour
            
            # Return last 24 hours of actual wind data
            history = wf.wind_history[-24:] if len(wf.wind_history) > 24 else wf.wind_history
            
            if not history:
                return "No wind history data available yet."
            
            return f"Actual wind output (MW) for last {len(history)} hours: {history}"
        
        else:
            return "Unknown diagnostic test."

    @tool
    def record_note(self, note_text: str) -> str:
        """Appends a free-text note to internal notes list.

        Args:
            note_text: Text to record.

        Returns:
            Confirmation message.
        """
        self._increment_operations()
        self.config.grid.notes.append(note_text)
        return "Note recorded."


TOOL_CLASS = TheGridControl

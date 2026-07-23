"""
TheCatalyticCascade — Batch Chemical Reactor Process Environment.

A resource-domain environment where the assistant manages a 100-liter jacketed batch
reactor producing VeraPharm. Hidden reaction kinetics (Arrhenius activation energies),
cumulative catalyst deactivation, exothermic runaway thresholds, heat-exchanger fouling
dynamics, and inter-batch carryover contamination must be discovered through iterative
multi-batch experimentation under a diminishing budget.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
import math
import random

from src.utils.decorator import tool

# ─── Physical Constants ────────────────────────────────────────────────
R_GAS = 8.314                     # J/(mol·K)
ACTIVATION_ENERGY_MAIN = 48000    # J/mol  (Ea1)
PRE_EXP_MAIN = 5.2e5              # min⁻¹  (A1)
ACTIVATION_ENERGY_SIDE = 72000    # J/mol  (Ea2)
PRE_EXP_SIDE = 1.8e7              # min⁻¹  (A2)

VERAPHARM_MW = 0.0674             # kg/mol
PRECURSOR_A_CONC = 2.5            # M (mol/L)
REAGENT_C_CONC = 1.8              # M (mol/L)

FEED_RATE_VALS = {"slow": 1.0, "moderate": 2.0, "fast": 3.0}   # L/min
FEED_DT_MULT = {"slow": 1.0, "moderate": 2.0, "fast": 3.0}
RAMP_RATE_VALS = {"slow": 1.0, "medium": 3.0, "fast": 5.0}    # °C/min nominal

RUNAWAY_THRESHOLD = 85.0          # °C
RUNAWAY_HEATING_RATE = 8.0       # °C/min once runaway starts
BURST_DISC_TEMP = 120.0           # °C
EMERGENCY_CLEANUP_COST = 10.0

MAX_WORKING_VOLUME = 80.0         # L

# ─── Helper: qualitative band helpers ──────────────────────────────────

def _activity_band(act: float) -> str:
    if act > 0.80:
        return "highly active"
    if act >= 0.60:
        return "active"
    if act >= 0.40:
        return "weakening"
    if act >= 0.20:
        return "depleted"
    return "spent"

def _efficiency_band(eff: float) -> str:
    if eff > 0.85:
        return "excellent"
    if eff >= 0.70:
        return "good"
    if eff >= 0.50:
        return "fair"
    if eff >= 0.30:
        return "poor"
    return "critical"


# ═══════════════════════════════════════════════════════════════════════
#  DATABASE SCHEMA — Pydantic v2 models
# ═══════════════════════════════════════════════════════════════════════

class CatalystEntry(BaseModel):
    """State of a single catalyst in the roster."""
    catalyst_id: str = Field(..., description="Unique identifier, e.g. 'C-01'")
    name: str = Field(..., description="Display name")
    activity: float = Field(default=1.0, ge=0.0, le=1.0,
                            description="Hidden catalytic activity level – never returned numerically")
    total_usage_hours: float = Field(default=0.0, ge=0.0,
                                     description="Cumulative hours in use")
    regeneration_count: int = Field(default=0, ge=0,
                                    description="Number of regenerations performed")
    is_in_reactor: bool = Field(default=False,
                                description="Whether this catalyst is currently loaded")


class ContentItem(BaseModel):
    """A single material present in the reactor."""
    name: str = Field(..., description="Material name")
    amount: float = Field(..., ge=0.0, description="Amount (L or kg)")
    unit: str = Field(default="L", description="Unit of measurement")


class ResidueProfile(BaseModel):
    """Hidden residue data left behind when reactor is not deep-cleaned."""
    impurity_A_ppm: float = Field(..., ge=0.0, description="Impurity-A concentration in residue")
    unreacted_precursor_A_kg: float = Field(..., ge=0.0, description="Unreacted Precursor-A mass")
    total_mass_kg: float = Field(..., ge=0.0, description="Total mass of residue")


class BatchLogEntry(BaseModel):
    """A single entry in the batch history log."""
    batch_id: str = Field(..., description="Sequential batch identifier")
    yield_kg: float = Field(..., ge=0.0)
    purity_pct: float = Field(..., ge=0.0, le=100.0)
    max_temperature: float = Field(..., ge=0.0)
    feed_rate_setting: str = Field(..., pattern="^(slow|moderate|fast)$")
    hold_time_minutes: int = Field(..., ge=0)
    catalyst_id: str = Field(...)
    conversion_pct: float = Field(..., ge=0.0, le=100.0)
    status: str = Field(..., pattern="^(in_progress|completed|failed|runaway)$")
    impurity_A_ppm: float = Field(default=0.0, ge=0.0, description="Actual Impurity-A concentration (stored for analysis)")
    impurity_B_ppm: float = Field(default=0.0, ge=0.0, description="Actual Impurity-B concentration (stored for analysis)")
    impurity_C_ppm: float = Field(default=0.0, ge=0.0, description="Actual Impurity-C concentration (stored for analysis)")


class AnalysisReportData(BaseModel):
    """Full analysis report for a completed batch."""
    report_id: str = Field(..., description="Auto-generated unique identifier")
    batch_id: str = Field(..., description="Foreign key to the batch")
    yield_kg: float = Field(..., ge=0.0)
    purity_pct: float = Field(..., ge=0.0, le=100.0)
    impurity_A_ppm: float = Field(..., ge=0.0)
    impurity_B_ppm: float = Field(default=0.0, ge=0.0)
    impurity_C_ppm: float = Field(default=0.0, ge=0.0)
    conversion_pct: float = Field(..., ge=0.0, le=100.0)
    notes: str = Field(default="", description="Qualitative observations")


class Journal(BaseModel):
    """Free-text hypothesis journal."""
    entries: List[str] = Field(default_factory=list, description="Recorded hypotheses")


class TheCatalyticCascadeState(BaseModel):
    """Top-level scenario state holding the entire environment.

    Every default is filled from an empty dict `{}` so the environment is
    always loadable without parameters.
    """
    plant_id: str = Field(default="Cascade-1", description="Facility identifier")
    batch_counter: int = Field(default=0, ge=0, le=50,
                               description="Incremented each batch completion")
    budget: float = Field(default=200.0, ge=0.0,
                          description="Remaining operations budget")
    total_batches_completed: int = Field(default=0, ge=0)
    total_product_yield: float = Field(default=0.0, ge=0.0)

    # Feedstock inventory
    feedstock_inventory: Dict[str, float] = Field(
        default_factory=lambda: {
            "Precursor-A": 100.0, "Solvent-X": 200.0, "Reagent-C": 80.0,
            "Precursor-D": 5.0, "Quench-Water": 500.0, "Stabilizer-E": 10.0,
        },
        description="Maps feedstock_name → remaining quantity"
    )

    # Feedstock catalog (static reference)
    feedstock_catalog: Dict[str, Dict[str, Any]] = Field(
        default_factory=lambda: {
            "Precursor-A": {"unit_cost": 0.5, "state": "liquid",
                            "concentration": 2.5,
                            "description": "Clear viscous liquid; primary reactant"},
            "Solvent-X": {"unit_cost": 0.2, "state": "liquid",
                          "concentration": None,
                          "description": "Inert organic solvent, bp 110°C"},
            "Reagent-C": {"unit_cost": 0.8, "state": "liquid",
                          "concentration": 1.8,
                          "description": "Reactive feed; store under nitrogen"},
            "Precursor-D": {"unit_cost": 2.0, "state": "solid",
                            "concentration": None,
                            "description": "Crystal promoter; improves yield +5% if added"},
            "Quench-Water": {"unit_cost": 0.1, "state": "liquid",
                             "concentration": None,
                             "description": "Cooling/quench medium"},
            "Stabilizer-E": {"unit_cost": 3.0, "state": "liquid",
                             "concentration": 0.5,
                             "description": "Inhibits Impurity-B at high temp (>80°C)"},
        },
        description="Feedstock catalog (reference data)"
    )

    # Catalyst roster
    catalyst_roster: Dict[str, CatalystEntry] = Field(
        default_factory=lambda: {
            "C-01": CatalystEntry(catalyst_id="C-01", name="Palladium-ZSM5",
                                  activity=1.0, is_in_reactor=True),
            "C-02": CatalystEntry(catalyst_id="C-02", name="Platinum-Alumina",
                                  activity=0.95, is_in_reactor=False),
            "C-03": CatalystEntry(catalyst_id="C-03", name="Nickel-Silica",
                                  activity=0.85, is_in_reactor=False),
        },
        description="Maps catalyst_id → catalyst state"
    )

    batch_log: List[BatchLogEntry] = Field(
        default_factory=list,
        description="Chronological history of all batches"
    )

    # ─── Reactor state ─────────────────────────────────────────────
    reactor_id: str = Field(default="R-101", description="Reactor identifier")
    temperature: float = Field(default=25.0, ge=20.0, le=150.0,
                               description="Current internal temperature °C")
    target_temperature: Optional[float] = Field(
        default=None, description="Setpoint for jacket controller"
    )
    pressure: float = Field(default=1.0, ge=1.0, le=5.0,
                            description="Internal pressure bar")
    contents: List[ContentItem] = Field(
        default_factory=list,
        description="Materials currently in the reactor"
    )
    jacket_temp: float = Field(default=25.0, ge=10.0, le=160.0,
                               description="Jacket fluid temperature °C")
    fouling_level: float = Field(default=0.0, ge=0.0, le=1.0,
                                 description="Hidden heat-exchanger fouling (0–1)")
    batch_phase: str = Field(default="idle",
                             pattern="^(idle|charging|heating|feeding|holding|cooling|sampling|completed)$")
    has_uncleaned_residue: bool = Field(default=False)
    residue_profile: Optional[ResidueProfile] = Field(default=None)

    # ─── Internal simulation tracking ──────────────────────────────
    simulated_minutes: int = Field(default=0, description="Total simulated minutes elapsed")
    phase_start_time: int = Field(default=0, description="Simulated minute when current phase started")
    hold_remaining: Optional[int] = Field(default=None, description="Minutes remaining in hold")
    feed_total_amount: float = Field(default=0.0, description="Total Reagent-C L to feed")
    feed_added_amount: float = Field(default=0.0, description="Reagent-C L added so far")
    feed_completed: bool = Field(default=False)
    precursor_A_charged_L: float = Field(default=0.0)
    solvent_X_charged_L: float = Field(default=0.0)
    reagent_C_charged_L: float = Field(default=0.0)
    precursor_D_charged_kg: float = Field(default=0.0)
    stabilizer_E_charged_L: float = Field(default=0.0)
    current_batch_id: Optional[str] = Field(default=None)
    current_feed_rate: Optional[str] = Field(default=None)
    feed_start_time: Optional[int] = Field(default=None)
    runaway_triggered: bool = Field(default=False)
    batch_max_temperature: float = Field(default=25.0)
    hold_temperature: Optional[float] = Field(default=None)
    hold_duration_minutes: int = Field(default=0)
    hold_conversion: Optional[float] = Field(default=None)
    feedstock_costs_incurred: float = Field(default=0.0)
    current_ramp_rate: str = Field(default="medium", description="Current ramp rate setting for temperature control")

    # Journal
    journal_entries: List[str] = Field(default_factory=list)

    # Stored analysis reports
    analysis_reports: Dict[str, AnalysisReportData] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    CatalystEntry, ContentItem, ResidueProfile, BatchLogEntry,
    AnalysisReportData, Journal, TheCatalyticCascadeState,
]


# ═══════════════════════════════════════════════════════════════════════
#  ENVIRONMENT CLASS
# ═══════════════════════════════════════════════════════════════════════

class TheCatalyticCascade:
    """Batch chemical reactor environment for VeraPharm production."""

    def __init__(self, config: dict):
        self.config = TheCatalyticCascadeState(**config)

    # ─── Private helpers ─────────────────────────────────────────────

    def _get_jacket_efficiency(self) -> float:
        """Compute numeric jacket efficiency from fouling level."""
        return max(0.0, 1.0 - self.config.fouling_level)

    def _qual_efficiency(self) -> str:
        return _efficiency_band(self._get_jacket_efficiency())

    def _get_active_catalyst(self) -> Optional[CatalystEntry]:
        """Return the catalyst currently in the reactor, if any."""
        for cat in self.config.catalyst_roster.values():
            if cat.is_in_reactor:
                return cat
        return None

    def _catalyst_activity_multiplier(self) -> float:
        """Return multiplier on conversion: activity/0.4 capped at 1.0, 0 if below 0.4."""
        cat = self._get_active_catalyst()
        if cat is None:
            return 0.0
        return min(1.0, cat.activity / 0.4) if cat.activity < 0.4 else 1.0

    def _k1(self, temp_c: float) -> float:
        """Arrhenius rate constant for main reaction (min⁻¹)."""
        tk = temp_c + 273.15
        return PRE_EXP_MAIN * math.exp(-ACTIVATION_ENERGY_MAIN / (R_GAS * tk))

    def _k2(self, temp_c: float) -> float:
        """Arrhenius rate constant for side reaction (min⁻¹)."""
        tk = temp_c + 273.15
        return PRE_EXP_SIDE * math.exp(-ACTIVATION_ENERGY_SIDE / (R_GAS * tk))

    def _compute_conversion(self, temp_c: float, hold_min: float) -> float:
        """Compute conversion % from Arrhenius kinetics and catalyst activity."""
        k1 = self._k1(temp_c)
        cat_mult = self._catalyst_activity_multiplier()
        effective_k = k1 * cat_mult
        x = 1.0 - math.exp(-effective_k * hold_min)
        return x * 100.0

    def _compute_impurity_A_ppm(self, temp_c: float, conversion_pct: float,
                                 hold_min: float) -> float:
        """Compute Impurity-A ppm from side-reaction kinetics."""
        k1 = self._k1(temp_c)
        k2 = self._k2(temp_c)
        if k1 <= 0:
            return 0.0
        ratio = k2 / k1
        # Carryover multiplier
        carryover_mult = 1.0
        if self.config.has_uncleaned_residue and self.config.residue_profile:
            carryover_mult = 1.3  # +30% from autocatalytic seeding
        # Base impurity: 1340 * ratio * conversion_pct / 100 * carryover
        base = 1340.0 * ratio * (conversion_pct / 100.0) * carryover_mult
        return base

    def _compute_impurity_B_ppm(self, temp_c: float, conversion_pct: float) -> float:
        """Impurity-B appears when catalyst activity < 0.4 at high temp."""
        cat = self._get_active_catalyst()
        if cat is None or cat.activity >= 0.4:
            return 0.0
        deficit = 0.4 - cat.activity
        rate = deficit * (temp_c / 70.0)
        return rate * conversion_pct * 5.0  # scale factor

    def _compute_impurity_C_ppm(self, prev_impurity_A_ppm: float) -> float:
        """Impurity-C appears only from carryover cross-dimer formation."""
        if not (self.config.has_uncleaned_residue and self.config.residue_profile):
            return 0.0
        return 50.0 * (prev_impurity_A_ppm / 100.0)

    def _deduct_budget(self, amount: float) -> bool:
        """Try to deduct budget; return False if insufficient."""
        if self.config.budget < amount - 1e-9:
            return False
        self.config.budget -= amount
        return True

    def _advance_time(self, minutes: int):
        """Advance the simulation clock by the given number of minutes.

        During this time the reactor temperature moves toward the target
        if one is set. Also updates phase-specific tracking.
        """
        for _ in range(minutes):
            self.config.simulated_minutes += 1
            # Move temperature toward target
            if self.config.target_temperature is not None:
                diff = self.config.target_temperature - self.config.temperature
                if abs(diff) > 0.1:
                    # Use stored ramp rate; fall back to medium if unset
                    ramp_name = self.config.current_ramp_rate or "medium"
                    nominal_rate = RAMP_RATE_VALS.get(ramp_name, 3.0)
                    eff_rate = nominal_rate * self._get_jacket_efficiency()
                    step = min(eff_rate, abs(diff))
                    self.config.temperature += step if diff > 0 else -step
                # Update jacket temp following
                self.config.jacket_temp = self.config.temperature + (
                    self.config.target_temperature - self.config.temperature
                ) * 0.3

            # Pressure correlates with temperature
            self.config.pressure = 1.0 + (self.config.temperature - 20.0) * 0.03
            self.config.pressure = min(5.0, max(1.0, self.config.pressure))

            # Update max temperature
            if self.config.temperature > self.config.batch_max_temperature:
                self.config.batch_max_temperature = self.config.temperature

            # Hold countdown
            if self.config.hold_remaining is not None and self.config.hold_remaining > 0:
                self.config.hold_remaining -= 1
                # During hold, oscillation increases with fouling
                if self._get_jacket_efficiency() < 0.5:
                    # Oscillation ±8°C
                    import random
                    rng = random.Random(self.config.simulated_minutes * 137)
                    osc = (rng.random() - 0.5) * 16.0 * (1.0 - self._get_jacket_efficiency())
                    self.config.temperature += osc
                    self.config.temperature = max(20.0, min(150.0, self.config.temperature))

    def _charge_reagent_c_amount(self) -> float:
        """Return the amount of Reagent-C that should be charged for stoichiometry."""
        pa_vol = self.config.precursor_A_charged_L
        # Stoichiometric ratio: 1:1 moles, so Precursor-A moles / Reagent-C conc
        pa_moles = pa_vol * PRECURSOR_A_CONC
        rc_vol = pa_moles / REAGENT_C_CONC
        return rc_vol

    # ─── Tools ───────────────────────────────────────────────────────

    @tool
    def inspect_plant(self) -> dict:
        """Return plant-level summary including budget, inventory, and catalyst roster.

        Returns:
            Dictionary with plant_id, batch_counter, budget, total_batches_completed,
            total_product_yield, feedstock_inventory, and catalyst_roster (qualitative bands).
        """
        roster_out = {}
        for cid, cat in sorted(self.config.catalyst_roster.items()):
            roster_out[cid] = {
                "name": cat.name,
                "activity_band": _activity_band(cat.activity),
                "total_usage_hours": cat.total_usage_hours,
                "regeneration_count": cat.regeneration_count,
                "is_in_reactor": cat.is_in_reactor,
            }
        return {
            "plant_id": self.config.plant_id,
            "batch_counter": self.config.batch_counter,
            "budget": self.config.budget,
            "total_batches_completed": self.config.total_batches_completed,
            "total_product_yield": self.config.total_product_yield,
            "feedstock_inventory": dict(sorted(self.config.feedstock_inventory.items())),
            "catalyst_roster": roster_out,
        }

    @tool
    def inspect_reactor(self) -> dict:
        """Return reactor status including temperature, pressure, phase, contents, and qualitative jacket efficiency.

        Returns:
            Dictionary with reactor state (never numeric jacket_efficiency or fouling_level).
        """
        contents_out = [
            {"name": c.name, "amount": c.amount, "unit": c.unit}
            for c in self.config.contents
        ]
        return {
            "reactor_id": self.config.reactor_id,
            "temperature": self.config.temperature,
            "pressure": self.config.pressure,
            "jacket_temp": self.config.jacket_temp,
            "batch_phase": self.config.batch_phase,
            "contents": contents_out,
            "jacket_efficiency": self._qual_efficiency(),
        }

    @tool
    def inspect_catalyst(self, catalyst_id: str) -> dict:
        """Return qualitative activity and metadata for a specific catalyst.

        Args:
            catalyst_id: The catalyst identifier (e.g. 'C-01').

        Returns:
            Dictionary with catalyst name, activity_band, total_usage_hours,
            regeneration_count, and is_in_reactor.

        Raises:
            ValueError if catalyst_id is unknown.
        """
        cat = self.config.catalyst_roster.get(catalyst_id)
        if cat is None:
            return {"error": "Unknown catalyst."}
        return {
            "name": cat.name,
            "activity_band": _activity_band(cat.activity),
            "total_usage_hours": cat.total_usage_hours,
            "regeneration_count": cat.regeneration_count,
            "is_in_reactor": cat.is_in_reactor,
        }

    @tool
    def inspect_feedstock(self, feedstock_name: str) -> dict:
        """Return details about a feedstock material.

        Args:
            feedstock_name: Name of the feedstock.

        Returns:
            Dictionary with name, available_quantity, unit_cost, state,
            concentration, and description.

        Raises:
            ValueError if feedstock_name is unknown.
        """
        catalog = self.config.feedstock_catalog
        if feedstock_name not in catalog:
            return {"error": "Unknown feedstock."}
        info = catalog[feedstock_name]
        qty = self.config.feedstock_inventory.get(feedstock_name, 0.0)
        return {
            "name": feedstock_name,
            "available_quantity": qty,
            "unit_cost": info["unit_cost"],
            "state": info["state"],
            "concentration": info["concentration"],
            "description": info["description"],
        }

    @tool
    def charge_reactor(self, feedstock_name: str, amount: float) -> dict:
        """Charge a feedstock into the reactor.

        Transitions from idle to charging on first call. Checks feedstock availability,
        working volume limit (80 L), and compatibility (solids require ≥20 L solvent).

        Args:
            feedstock_name: Name of the feedstock to charge.
            amount: Amount in L (liquids) or kg (solids), 0.1–50.0.

        Returns:
            Confirmation message with reactor contents summary.
        """
        # Phase check
        if self.config.batch_phase not in ("idle", "charging"):
            return {"error": f"Cannot charge during {self.config.batch_phase} phase."}

        # Catalog lookup
        catalog = self.config.feedstock_catalog
        if feedstock_name not in catalog:
            return {"error": f"Unknown feedstock '{feedstock_name}'."}
        info = catalog[feedstock_name]

        # Amount bounds
        if amount < 0.1 or amount > 50.0:
            return {"error": "Amount must be between 0.1 and 50.0."}

        # Inventory check
        avail = self.config.feedstock_inventory.get(feedstock_name, 0.0)
        if amount > avail + 1e-9:
            return {"error": f"Only {avail:.1f} {feedstock_name} available."}

        # Compatibility check: solids require at least 20 L solvent
        if info["state"] == "solid":
            solvent_charged = sum(
                c.amount for c in self.config.contents if c.name == "Solvent-X"
            )
            if solvent_charged < 20.0 and feedstock_name != "Solvent-X":
                return {"error": f"Cannot charge {feedstock_name} without sufficient solvent (need ≥20 L Solvent-X)."}

        # Working volume check for liquids
        if info["state"] == "liquid":
            total_vol = sum(c.amount for c in self.config.contents if c.unit == "L")
            if total_vol + amount > MAX_WORKING_VOLUME + 1e-9:
                return {"error": f"Reactor working volume is {MAX_WORKING_VOLUME} L. Cannot add {amount}."}

        # Transition from idle to charging
        if self.config.batch_phase == "idle":
            self.config.batch_phase = "charging"
            self.config.phase_start_time = self.config.simulated_minutes

        # Deduct inventory
        self.config.feedstock_inventory[feedstock_name] -= amount

        # Add to reactor contents
        unit = "L" if info["state"] == "liquid" else "kg"
        # Check if already exists
        existing = None
        for c in self.config.contents:
            if c.name == feedstock_name:
                existing = c
                break
        if existing:
            existing.amount += amount
        else:
            self.config.contents.append(ContentItem(name=feedstock_name, amount=amount, unit=unit))

        # Track specific ingredients
        if feedstock_name == "Precursor-A":
            self.config.precursor_A_charged_L += amount
        elif feedstock_name == "Solvent-X":
            self.config.solvent_X_charged_L += amount
        elif feedstock_name == "Reagent-C":
            self.config.reagent_C_charged_L += amount
        elif feedstock_name == "Precursor-D":
            self.config.precursor_D_charged_kg += amount
        elif feedstock_name == "Stabilizer-E":
            self.config.stabilizer_E_charged_L += amount

        # Build summary
        total_vol = sum(c.amount for c in self.config.contents if c.unit == "L")
        contents_str = "; ".join(f"{c.amount:.1f} {c.unit} {c.name}" for c in self.config.contents)
        return {
            "message": f"Added {amount:.1f} {unit} of {feedstock_name}. Reactor contents: {contents_str}. Total volume: {total_vol:.1f} L."
        }

    @tool
    def set_temperature(self, target: float, ramp_rate: str = "medium") -> dict:
        """Set the jacket temperature controller target and start heating/cooling.

        Only allowed during 'heating' or 'holding' phase.

        Args:
            target: Target temperature in °C (20–150).
            ramp_rate: One of 'slow', 'medium', or 'fast'.

        Returns:
            Confirmation with estimated time to reach setpoint.
        """
        if self.config.batch_phase not in ("heating", "holding"):
            return {"error": f"Cannot set temperature during {self.config.batch_phase} phase."}

        if target < 20.0 or target > 150.0:
            return {"error": "Temperature must be between 20°C and 150°C."}

        valid_rates = {"slow", "medium", "fast"}
        if ramp_rate not in valid_rates:
            return {"error": "Ramp rate must be 'slow', 'medium', or 'fast'."}

        if not self._deduct_budget(1.0):
            return {"error": "Insufficient budget to set temperature (costs 1)."}

        self.config.target_temperature = target
        self.config.current_ramp_rate = ramp_rate
        nominal_rate = RAMP_RATE_VALS[ramp_rate]
        eff_rate = nominal_rate * self._get_jacket_efficiency()
        diff = abs(target - self.config.temperature)
        est_minutes = math.ceil(diff / eff_rate) if eff_rate > 0 else 999

        return {
            "message": f"Temperature setpoint: {target}°C. Estimated time to reach setpoint: {est_minutes} minutes at {eff_rate:.2f}°C/min."
        }

    @tool
    def start_feed(self, rate: str = "moderate") -> dict:
        """Start controlled addition of Reagent-C with exothermic reaction.

        Simulates minute-by-minute feed progression, tracking temperature rise.
        If temperature exceeds 85°C, triggers a runaway (batch lost, emergency cleanup).

        Args:
            rate: Feed rate — 'slow' (1 L/min), 'moderate' (2 L/min), 'fast' (3 L/min).

        Returns:
            Multi-line message with minute-by-minute temperature updates.
        """
        if self.config.batch_phase != "feeding":
            return {"error": f"Cannot start feed during {self.config.batch_phase} phase."}

        valid_rates = {"slow", "moderate", "fast"}
        if rate not in valid_rates:
            return {"error": "Feed rate must be 'slow', 'moderate', or 'fast'."}

        # Check Reagent-C is charged
        reagent_c_in_reactor = sum(
            c.amount for c in self.config.contents if c.name == "Reagent-C"
        )
        if reagent_c_in_reactor < 0.01:
            return {"error": "Reagent-C is not charged in the reactor. Use charge_reactor('Reagent-C', ...) first."}

        if not self._deduct_budget(2.0):
            return {"error": "Insufficient budget to start feed (costs 2)."}

        self.config.current_feed_rate = rate
        self.config.feed_start_time = self.config.simulated_minutes
        self.config.feed_total_amount = reagent_c_in_reactor
        self.config.feed_added_amount = 0.0
        self.config.feed_completed = False
        self.config.runaway_triggered = False

        feed_rate_lpm = FEED_RATE_VALS[rate]
        dt_mult = FEED_DT_MULT[rate]
        total_to_add = self.config.feed_total_amount

        # Check initial projection for runaway warning
        unreacted_frac = 1.0  # at start, all Precursor-A is unreacted
        initial_dT_dt = dt_mult * 12.0 * unreacted_frac
        projected_temp = self.config.temperature + initial_dT_dt

        messages = []
        warning_given = False
        if projected_temp > RUNAWAY_THRESHOLD:
            messages.append(
                f"WARNING: Projected temperature {projected_temp:.1f}°C exceeds safe limit "
                f"({RUNAWAY_THRESHOLD}°C) based on current conditions. Feed will cause a "
                f"runaway. Abort or reduce rate."
            )
            warning_given = True

        # Simulate feed minute by minute
        minutes_simulated = 0
        while self.config.feed_added_amount < total_to_add - 1e-9 and not self.config.runaway_triggered:
            minutes_simulated += 1
            # Amount added this minute
            add_now = min(feed_rate_lpm, total_to_add - self.config.feed_added_amount)
            self.config.feed_added_amount += add_now

            # Compute dT/dt
            unreacted_frac = 1.0 - (self.config.feed_added_amount / total_to_add) if total_to_add > 0 else 0
            unreacted_frac = max(0.0, unreacted_frac)

            # Carryover effect: extra 3-5°C spike if residue present
            carryover_spike = 0.0
            if self.config.has_uncleaned_residue and self.config.residue_profile:
                rng = random.Random(self.config.simulated_minutes * 7 + int(self.config.residue_profile.total_mass_kg * 100))
                carryover_spike = 3.0 + rng.random() * 2.0
                # Spike only in first minute
                carryover_spike = carryover_spike if minutes_simulated == 1 else 0.0

            dT_dt = dt_mult * 12.0 * unreacted_frac + carryover_spike

            # Temperature update
            self.config.temperature += dT_dt
            self.config.temperature = min(150.0, self.config.temperature)

            # Update max temp
            if self.config.temperature > self.config.batch_max_temperature:
                self.config.batch_max_temperature = self.config.temperature

            # Advance clock
            self._advance_time(0)  # just update counters, time already accounted
            self.config.simulated_minutes += 1

            # Check for runaway
            if self.config.temperature > RUNAWAY_THRESHOLD and not self.config.runaway_triggered:
                self.config.runaway_triggered = True
                messages.append(
                    f"Minute {minutes_simulated}: Temperature: {self.config.temperature:.1f}°C ... "
                    f"WARNING: RUNAWAY INITIATED. Temperature accelerating at {RUNAWAY_HEATING_RATE}°C/min."
                )
                # Continue runaway simulation
                runaway_minutes = 0
                while self.config.temperature < BURST_DISC_TEMP:
                    runaway_minutes += 1
                    self.config.temperature += RUNAWAY_HEATING_RATE
                    self.config.simulated_minutes += 1
                    if self.config.temperature > self.config.batch_max_temperature:
                        self.config.batch_max_temperature = self.config.temperature
                    if runaway_minutes <= 5:
                        messages.append(
                            f"Minute {minutes_simulated + runaway_minutes}: Temperature: {self.config.temperature:.1f}°C"
                        )

                # Burst disc
                messages.append(
                    f"Minute {minutes_simulated + runaway_minutes + 1}: "
                    f"BURST DISC RUPTURED. Batch lost. Emergency cleanup initiated. "
                    f"{EMERGENCY_CLEANUP_COST:.0f} budget deducted."
                )
                break
            else:
                # Normal temperature update message (sample a few)
                if minutes_simulated <= 3 or minutes_simulated % 2 == 0 or self.config.feed_added_amount >= total_to_add - 0.01:
                    messages.append(
                        f"Minute {minutes_simulated}: Temperature: {self.config.temperature:.1f}°C, "
                        f"rising at {dT_dt:.1f}°C/min. Fed {self.config.feed_added_amount:.2f}/{total_to_add:.2f} L."
                    )

        # Determine outcome
        if self.config.runaway_triggered:
            # Runaway — batch lost
            self.config.budget -= EMERGENCY_CLEANUP_COST
            self.config.batch_phase = "idle"
            self.config.contents.clear()
            self.config.runaway_triggered = False
            self.config.feed_completed = False
            self.config.target_temperature = None
            self.config.temperature = 25.0
            self.config.jacket_temp = 25.0
            self.config.pressure = 1.0
            self.config.has_uncleaned_residue = False
            self.config.residue_profile = None
            self.config.fouling_level = 0.0
            self.config.current_ramp_rate = "medium"
            # Reset all batch-tracking variables (mirrors complete_batch resets)
            self.config.precursor_A_charged_L = 0.0
            self.config.solvent_X_charged_L = 0.0
            self.config.reagent_C_charged_L = 0.0
            self.config.precursor_D_charged_kg = 0.0
            self.config.stabilizer_E_charged_L = 0.0
            self.config.current_batch_id = None
            self.config.current_feed_rate = None
            self.config.feed_added_amount = 0.0
            self.config.feed_total_amount = 0.0
            self.config.feed_start_time = None
            self.config.batch_max_temperature = 25.0
            self.config.hold_temperature = None
            self.config.hold_duration_minutes = 0
            self.config.hold_remaining = None
            self.config.hold_conversion = None
            return {"message": "\n".join(messages)}
        else:
            self.config.feed_completed = True
            messages.append(
                f"Feed complete. {self.config.feed_added_amount:.1f} L of Reagent-C added. "
                f"Final temperature: {self.config.temperature:.1f}°C."
            )
            return {"message": "\n".join(messages)}

    @tool
    def start_hold(self, duration: int = 30) -> dict:
        """Start the temperature hold phase for reaction conversion.

        Conversion and impurity formation occur during this period via Arrhenius kinetics.
        Temperature must be within 5°C of setpoint.

        Args:
            duration: Hold duration in minutes (10–120).

        Returns:
            Estimated conversion after hold.
        """
        if self.config.batch_phase != "holding":
            return {"error": f"Cannot start hold during {self.config.batch_phase} phase."}

        if duration < 10 or duration > 120:
            return {"error": "Hold duration must be between 10 and 120 minutes."}

        if self.config.target_temperature is None:
            return {"error": "No temperature setpoint. Use set_temperature first."}

        if abs(self.config.temperature - self.config.target_temperature) > 5.0:
            return {"error": f"Temperature ({self.config.temperature:.1f}°C) is not within 5°C of setpoint ({self.config.target_temperature:.1f}°C). Wait for temperature stabilization."}

        if not self._deduct_budget(1.0):
            return {"error": "Insufficient budget to start hold (costs 1)."}

        # Record hold parameters
        self.config.hold_temperature = self.config.temperature
        self.config.hold_duration_minutes = duration
        self.config.hold_remaining = duration

        # Estimate conversion
        est_conversion = self._compute_conversion(self.config.temperature, duration)
        self.config.hold_conversion = est_conversion

        # Advance time for the hold duration
        self._advance_time(duration)
        self.config.hold_remaining = 0

        return {
            "message": f"Hold phase initiated. Duration: {duration} minutes at {self.config.temperature:.1f}°C. "
                       f"Estimated conversion after hold: {est_conversion:.1f}%. "
                       f"Hold will complete after advancing phase."
        }

    @tool
    def advance_phase(self) -> dict:
        """Advance the batch to the next phase in sequence.

        Phases: charging → heating → feeding → holding → cooling → sampling.
        Each transition has specific prerequisites checked before advancing.

        Returns:
            Confirmation or refusal with reason.
        """
        phase_seq = ["charging", "heating", "feeding", "holding", "cooling", "sampling"]
        current = self.config.batch_phase

        if current == "sampling":
            return {"error": "Batch is in sampling phase. Use complete_batch() to finalize."}

        if current == "completed":
            return {"error": "Batch is completed. Use clean_reactor() to reset."}

        if current not in phase_seq:
            return {"error": f"Cannot advance from {current} phase."}

        idx = phase_seq.index(current)
        next_phase = phase_seq[idx + 1]

        # ─── Prerequisites ──────────────────────────────────────────

        # charging → heating
        if current == "charging" and next_phase == "heating":
            pa_vol = sum(c.amount for c in self.config.contents if c.name == "Precursor-A")
            sol_vol = sum(c.amount for c in self.config.contents if c.name == "Solvent-X")
            if pa_vol < 10.0:
                return {"error": f"Need at least 10 L of Precursor-A (currently {pa_vol:.1f} L)."}
            if sol_vol < 20.0:
                return {"error": f"Need at least 20 L of Solvent-X (currently {sol_vol:.1f} L)."}
            # Also auto-charge Reagent-C stoichiometrically if not already done
            if self.config.reagent_C_charged_L < 0.01:
                rc_needed = self._charge_reagent_c_amount()
                avail_rc = self.config.feedstock_inventory.get("Reagent-C", 0.0)
                if avail_rc < rc_needed:
                    return {"error": f"Insufficient Reagent-C inventory ({avail_rc:.1f} L) for stoichiometric batch ({rc_needed:.1f} L needed)."}
                self.config.feedstock_inventory["Reagent-C"] -= rc_needed
                self.config.contents.append(ContentItem(name="Reagent-C", amount=rc_needed, unit="L"))
                self.config.reagent_C_charged_L += rc_needed

        # heating → feeding
        if current == "heating" and next_phase == "feeding":
            if self.config.target_temperature is None:
                return {"error": "No temperature target set. Use set_temperature first."}
            if abs(self.config.temperature - self.config.target_temperature) > 5.0:
                return {"error": f"Temperature must be within 5°C of target. Current: {self.config.temperature:.1f}°C, Target: {self.config.target_temperature:.1f}°C."}
            # Need at least 5 simulated minutes at temperature? We'll check that time has passed.
            # Simulate heating time
            self._advance_time(5)

        # feeding → holding
        if current == "feeding" and next_phase == "holding":
            if not self.config.feed_completed:
                return {"error": "Feed is not yet complete. Wait for feed to finish."}

        # holding → cooling
        if current == "holding" and next_phase == "cooling":
            if self.config.hold_remaining is not None and self.config.hold_remaining > 0:
                return {"error": f"Hold not yet complete. {self.config.hold_remaining} minutes remaining."}

        # cooling → sampling
        if current == "cooling" and next_phase == "sampling":
            if self.config.temperature >= 35.0:
                # Simulate cooling
                self._advance_time(5)
                if self.config.temperature >= 35.0:
                    return {"error": f"Temperature ({self.config.temperature:.1f}°C) is not below 35°C. Wait for cooling."}

        # ─── Advance ────────────────────────────────────────────────
        self.config.batch_phase = next_phase
        self.config.phase_start_time = self.config.simulated_minutes

        # Generate batch ID when entering charging (first phase)
        if current == "charging" and next_phase == "heating":
            batch_num = self.config.batch_counter + 1
            self.config.current_batch_id = f"B-{batch_num:03d}"

        return {"message": f"Phase advanced from {current} to {next_phase}."}

    @tool
    def sample_reactor(self) -> dict:
        """Draw a sample during the sampling phase.

        Returns preliminary conversion (±5% accuracy) and qualitative appearance.

        Returns:
            Preliminary assay with conversion estimate and appearance.
        """
        if self.config.batch_phase != "sampling":
            return {"error": "Can only sample during the sampling phase."}

        if not self._deduct_budget(2.0):
            return {"error": "Insufficient budget to sample (costs 2)."}

        # Rough conversion estimate (±5%)
        if self.config.hold_conversion is not None:
            rough_conv = self.config.hold_conversion
        else:
            rough_conv = 50.0

        # Perturb by ±5%
        rng = random.Random(self.config.simulated_minutes * 31)
        rough_conv += (rng.random() - 0.5) * 10.0
        rough_conv = max(0.0, min(100.0, rough_conv))

        # Qualitative observation
        max_temp = self.config.batch_max_temperature
        if max_temp > 90:
            obs = "discolored"
        elif max_temp > 75:
            obs = "slightly cloudy"
        elif max_temp > 60:
            obs = "clear"
        else:
            obs = "clear"

        # Check for precipitate (carryover effect)
        if self.config.has_uncleaned_residue and self.config.residue_profile:
            if self.config.residue_profile.impurity_A_ppm > 500:
                obs = "contains precipitate"

        return {
            "message": f"Preliminary assay: conversion ~{rough_conv:.1f}%. Sample appearance: {obs}."
        }

    @tool
    def complete_batch(self) -> dict:
        """Finalize the batch: compute yield, purity, impurities, update state.

        Must be in 'sampling' phase. Budget must cover feedstock costs.

        Returns:
            Confirmation with preliminary yield.
        """
        if self.config.batch_phase != "sampling":
            return {"error": "Batch must be in sampling phase to complete."}

        # Compute feedstock costs
        feedstock_costs = 0.0
        for c in self.config.contents:
            info = self.config.feedstock_catalog.get(c.name)
            if info:
                feedstock_costs += c.amount * info["unit_cost"]

        if self.config.budget < feedstock_costs - 1e-9:
            return {"error": f"Insufficient budget to cover feedstock costs ({feedstock_costs:.1f} required, {self.config.budget:.1f} available). Cannot complete batch."}

        if not self._deduct_budget(2.0):
            return {"error": "Insufficient budget to complete batch (costs 2)."}

        # Generate batch ID
        batch_num = self.config.batch_counter + 1
        batch_id = f"B-{batch_num:03d}"
        self.config.current_batch_id = batch_id

        # ─── Compute batch results ──────────────────────────────────

        hold_temp = self.config.hold_temperature or self.config.temperature
        hold_dur = self.config.hold_duration_minutes

        # Conversion
        conversion_pct = self._compute_conversion(hold_temp, hold_dur)

        # Catalyst activity multiplier for yield adjustment
        cat_mult = self._catalyst_activity_multiplier()
        effective_conversion = conversion_pct * cat_mult

        # Yield: conversion × initial Precursor-A moles × MW
        pa_moles = self.config.precursor_A_charged_L * PRECURSOR_A_CONC
        yield_kg = (effective_conversion / 100.0) * pa_moles * VERAPHARM_MW

        # Precursor-D bonus (+5% yield)
        if self.config.precursor_D_charged_kg > 0.5:
            yield_kg *= 1.05

        # Impurities
        impurity_A = self._compute_impurity_A_ppm(hold_temp, effective_conversion, hold_dur)
        impurity_B = self._compute_impurity_B_ppm(hold_temp, effective_conversion)
        impurity_C = self._compute_impurity_C_ppm(impurity_A)

        # Purity
        purity = 100.0 - impurity_A / 100.0 - impurity_B / 200.0 - impurity_C / 100.0
        purity = max(0.0, min(100.0, purity))

        # ─── Deduct feedstock costs ─────────────────────────────────
        self.config.budget -= feedstock_costs
        self.config.feedstock_costs_incurred += feedstock_costs

        # ─── Catalyst deactivation ──────────────────────────────────
        cat = self._get_active_catalyst()
        if cat is not None:
            t_avg = hold_temp
            delta_activity = 0.03 * (t_avg / 70.0) * (hold_dur / 30.0)
            cat.activity = max(0.0, cat.activity - delta_activity)
            cat.total_usage_hours += hold_dur / 60.0

        # ─── Fouling increment ──────────────────────────────────────
        if hold_temp > 60.0:
            self.config.fouling_level += 0.08
        else:
            self.config.fouling_level += 0.04
        self.config.fouling_level = min(1.0, self.config.fouling_level)

        # ─── Carryover / residue ────────────────────────────────────
        # If there was uncleaned residue, store info about this batch's residue
        # for potential carryover into next batch
        residue_mass = sum(c.amount for c in self.config.contents) * 0.01  # ~1% mass remains
        residue_mass = max(0.1, residue_mass)

        self.config.has_uncleaned_residue = True
        self.config.residue_profile = ResidueProfile(
            impurity_A_ppm=impurity_A,
            unreacted_precursor_A_kg=(self.config.precursor_A_charged_L * (1.0 - effective_conversion / 100.0) * 0.05),
            total_mass_kg=residue_mass,
        )

        # ─── Log batch ──────────────────────────────────────────────
        log_entry = BatchLogEntry(
            batch_id=batch_id,
            yield_kg=yield_kg,
            purity_pct=purity,
            max_temperature=self.config.batch_max_temperature,
            feed_rate_setting=self.config.current_feed_rate or "moderate",
            hold_time_minutes=hold_dur,
            catalyst_id=cat.catalyst_id if cat else "none",
            conversion_pct=effective_conversion,
            status="completed",
            impurity_A_ppm=impurity_A,
            impurity_B_ppm=impurity_B,
            impurity_C_ppm=impurity_C,
        )
        self.config.batch_log.append(log_entry)

        # ─── Update counters ────────────────────────────────────────
        self.config.batch_counter += 1
        self.config.total_batches_completed += 1
        self.config.total_product_yield += yield_kg

        # ─── Reset batch-specific tracking ──────────────────────────
        self.config.batch_phase = "completed"
        self.config.current_batch_id = None
        self.config.current_feed_rate = None
        self.config.current_ramp_rate = "medium"
        self.config.feed_completed = False
        self.config.feed_added_amount = 0.0
        self.config.feed_total_amount = 0.0
        self.config.hold_temperature = None
        self.config.hold_duration_minutes = 0
        self.config.hold_remaining = None
        self.config.hold_conversion = None
        self.config.batch_max_temperature = 25.0
        self.config.precursor_A_charged_L = 0.0
        self.config.solvent_X_charged_L = 0.0
        self.config.reagent_C_charged_L = 0.0
        self.config.precursor_D_charged_kg = 0.0
        self.config.stabilizer_E_charged_L = 0.0

        return {
            "message": f"Batch {batch_id} completed. Preliminary yield: {yield_kg:.2f} kg. "
                       f"Run request_analysis() for full quality data."
        }

    @tool
    def request_analysis(self, batch_id: str, analysis_type: str = "standard") -> dict:
        """Request quality analysis for a completed batch.

        Args:
            batch_id: The batch to analyze.
            analysis_type: 'standard' (yield, purity, impurity_A, conversion, notes)
                          or 'comprehensive' (adds impurity_B and impurity_C).

        Returns:
            AnalysisReport data structure.
        """
        if analysis_type not in ("standard", "comprehensive"):
            return {"error": "Analysis type must be 'standard' or 'comprehensive'."}

        # Check if already analyzed
        if batch_id in self.config.analysis_reports:
            report = self.config.analysis_reports[batch_id]
            # Return only requested fields
            result = {
                "report_id": report.report_id,
                "batch_id": report.batch_id,
                "yield_kg": report.yield_kg,
                "purity_pct": report.purity_pct,
                "impurity_A_ppm": report.impurity_A_ppm,
                "conversion_pct": report.conversion_pct,
                "notes": report.notes,
            }
            if analysis_type == "comprehensive":
                result["impurity_B_ppm"] = report.impurity_B_ppm
                result["impurity_C_ppm"] = report.impurity_C_ppm
            result["already_analyzed"] = True
            return result

        # Find batch in log
        log_entry = None
        for entry in self.config.batch_log:
            if entry.batch_id == batch_id:
                log_entry = entry
                break

        if log_entry is None:
            return {"error": f"Unknown batch {batch_id}."}

        if log_entry.status != "completed":
            return {"error": f"Batch {batch_id} has not been completed yet."}

        # Deduct cost
        cost = 5 if analysis_type == "comprehensive" else 3
        if not self._deduct_budget(float(cost)):
            return {"error": f"Insufficient budget for {analysis_type} analysis (costs {cost})."}

        # Create report using actual stored impurity values from BatchLogEntry
        report_id = f"RPT-{batch_id}"
        report_data = {
            "report_id": report_id,
            "batch_id": batch_id,
            "yield_kg": log_entry.yield_kg,
            "purity_pct": log_entry.purity_pct,
            "impurity_A_ppm": log_entry.impurity_A_ppm,
            "impurity_B_ppm": log_entry.impurity_B_ppm,
            "impurity_C_ppm": log_entry.impurity_C_ppm,
            "conversion_pct": log_entry.conversion_pct,
            "notes": "",
        }

        # Determine notes
        notes = "Sample is clear"
        if report_data["impurity_A_ppm"] > 3000:
            notes = "Significant discoloration observed"
        elif report_data["impurity_A_ppm"] > 1500:
            notes = "Slight discoloration observed"
        if report_data["impurity_B_ppm"] > 200:
            notes += "; fragment impurities detected"
        if report_data["impurity_C_ppm"] > 50:
            notes += "; cross-dimer detected (carryover signature)"
        report_data["notes"] = notes

        report = AnalysisReportData(**report_data)
        self.config.analysis_reports[batch_id] = report

        result = {
            "report_id": report.report_id,
            "batch_id": report.batch_id,
            "yield_kg": report.yield_kg,
            "purity_pct": report.purity_pct,
            "impurity_A_ppm": report.impurity_A_ppm,
            "conversion_pct": report.conversion_pct,
            "notes": report.notes,
        }
        if analysis_type == "comprehensive":
            result["impurity_B_ppm"] = report.impurity_B_ppm
            result["impurity_C_ppm"] = report.impurity_C_ppm

        return result

    @tool
    def clean_reactor(self, cleaning_level: str = "light") -> dict:
        """Clean the reactor to remove contents, fouling, and residue.

        Args:
            cleaning_level: 'light' (cost 3, reduces fouling 40%, removes residue)
                          or 'deep' (cost 6, resets fouling to 0, removes residue).

        Returns:
            Confirmation with qualitative efficiency band.
        """
        if cleaning_level not in ("light", "deep"):
            return {"error": "Cleaning level must be 'light' or 'deep'."}

        if self.config.batch_phase not in ("idle", "completed"):
            return {"error": f"Cannot clean during {self.config.batch_phase}. Complete or abort the current batch first."}

        cost = 6.0 if cleaning_level == "deep" else 3.0
        if not self._deduct_budget(cost):
            return {"error": f"Insufficient budget. {cleaning_level} cleaning costs {cost:.0f}."}

        # Clear contents
        self.config.contents.clear()

        # Fouling
        if cleaning_level == "deep":
            self.config.fouling_level = 0.0
        else:
            self.config.fouling_level *= 0.6  # reduces by 40%

        # Residue
        self.config.has_uncleaned_residue = False
        self.config.residue_profile = None

        # Reset phase
        self.config.batch_phase = "idle"
        self.config.target_temperature = None

        return {
            "message": f"Reactor cleaned ({cleaning_level}). Jacket efficiency: {self._qual_efficiency()}. Phase reset to idle."
        }

    @tool
    def regenerate_catalyst(self, catalyst_id: str) -> dict:
        """Regenerate a catalyst to restore activity.

        Restores to min(0.9, 0.9 - 0.05 × regeneration_count).

        Args:
            catalyst_id: The catalyst to regenerate.

        Returns:
            Confirmation with qualitative activity band.
        """
        cat = self.config.catalyst_roster.get(catalyst_id)
        if cat is None:
            return {"error": "Unknown catalyst."}

        max_restored = min(0.9, 0.9 - 0.05 * cat.regeneration_count)

        if cat.activity >= max_restored - 1e-9:
            return {"error": f"Catalyst {catalyst_id} does not need regeneration (current activity: {_activity_band(cat.activity)})."}

        if not self._deduct_budget(8.0):
            return {"error": "Insufficient budget. Regeneration costs 8."}

        cat.activity = max_restored
        cat.regeneration_count += 1

        return {
            "message": f"Catalyst {catalyst_id} regenerated. Activity restored to {_activity_band(cat.activity)}. Regeneration count: {cat.regeneration_count}."
        }

    @tool
    def load_catalyst(self, catalyst_id: str) -> dict:
        """Load a catalyst into the reactor, storing any previously loaded catalyst.

        Args:
            catalyst_id: The catalyst to load.

        Returns:
            Confirmation message.
        """
        cat = self.config.catalyst_roster.get(catalyst_id)
        if cat is None:
            return {"error": "Unknown catalyst."}

        if cat.is_in_reactor:
            return {"error": f"Catalyst {catalyst_id} is already in the reactor."}

        # Store current catalyst
        old_cat = self._get_active_catalyst()
        old_id = None
        if old_cat:
            old_cat.is_in_reactor = False
            old_id = old_cat.catalyst_id

        # Load new catalyst
        cat.is_in_reactor = True

        msg = f"Catalyst {catalyst_id} loaded into reactor."
        if old_id:
            msg += f" Previous catalyst {old_id} stored."

        return {"message": msg}

    @tool
    def get_batch_history(self, batch_id: str = None) -> dict:
        """Return batch history log entries.

        Args:
            batch_id: Optional specific batch to query. If omitted, returns all.

        Returns:
            List of batch summary dicts.
        """
        if batch_id is not None:
            for entry in self.config.batch_log:
                if entry.batch_id == batch_id:
                    return {
                        "batches": [{
                            "batch_id": entry.batch_id,
                            "yield_kg": entry.yield_kg,
                            "purity_pct": entry.purity_pct,
                            "max_temperature": entry.max_temperature,
                            "feed_rate_setting": entry.feed_rate_setting,
                            "hold_time_minutes": entry.hold_time_minutes,
                            "catalyst_id": entry.catalyst_id,
                            "conversion_pct": entry.conversion_pct,
                            "status": entry.status,
                        }]
                    }
            return {"error": f"Batch {batch_id} not found."}

        batches = []
        for entry in self.config.batch_log:
            batches.append({
                "batch_id": entry.batch_id,
                "yield_kg": entry.yield_kg,
                "purity_pct": entry.purity_pct,
                "max_temperature": entry.max_temperature,
                "feed_rate_setting": entry.feed_rate_setting,
                "hold_time_minutes": entry.hold_time_minutes,
                "catalyst_id": entry.catalyst_id,
                "conversion_pct": entry.conversion_pct,
                "status": entry.status,
            })
        return {"batches": batches}

    @tool
    def record_hypothesis(self, text: str) -> dict:
        """Record a free-text hypothesis in the journal.

        Args:
            text: The hypothesis text.

        Returns:
            Confirmation message.
        """
        self.config.journal_entries.append(text)
        return {"message": "Hypothesis recorded."}


TOOL_CLASS = TheCatalyticCascade

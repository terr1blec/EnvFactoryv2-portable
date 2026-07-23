"""
MineralVein — Mining & Mineral Processing Environment

A mining simulation where the assistant discovers hidden ore zones through
exploration drilling, then manages extraction and processing under budget
and environmental constraints.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Union, Tuple
import math

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class Intercept(BaseModel):
    """A geological intercept from a drill hole."""
    from_bench: int = Field(..., ge=1, le=5, description="Top bench of intersection (1=deepest, 5=surface)")
    to_bench: int = Field(..., ge=1, le=5, description="Bottom bench of intersection")
    grade: float = Field(..., ge=0.0, le=5.0, description="Assayed %Cu with ±5% hidden random error")
    zone_hint: Optional[str] = Field(default=None, description="Qualitative mineral description if grade > 0.2")


class DrillHole(BaseModel):
    """A completed drill hole."""
    hole_id: str = Field(..., pattern=r"^DH-\d{3}$", description="Unique identifier e.g. DH-001")
    x: int = Field(..., ge=0, le=9, description="Grid column")
    y: int = Field(..., ge=0, le=9, description="Grid row")
    depth: int = Field(..., ge=1, le=5, description="Maximum bench reached")
    total_cost: float = Field(..., gt=0, description="Cost incurred (kUSD)")
    intercepts: List[Intercept] = Field(default=[], description="List of geological intercepts")


class Zone(BaseModel):
    """A hidden ore zone — internal only, never exposed directly."""
    zone_id: str = Field(..., pattern=r"^Z-[ABC]$", description="Zone identifier")
    center_x: int = Field(..., ge=0, le=9, description="Grid column of zone center")
    center_y: int = Field(..., ge=0, le=9, description="Grid row of zone center")
    radius: int = Field(..., ge=1, le=3, description="Radial extent in grid cells")
    depth_top: int = Field(..., ge=1, le=5, description="Starting bench (5=surface)")
    depth_bottom: int = Field(..., ge=1, le=5, description="Ending bench")
    avg_grade: float = Field(..., ge=0.10, le=1.50, description="Average %Cu")
    grade_variability: float = Field(..., ge=0.05, le=0.30, description="Std dev of grade within zone")
    hardness: str = Field(..., pattern=r"^(soft|medium|hard)$", description="Ore hardness")
    mineral_type: str = Field(..., pattern=r"^(oxide|sulfide_clean|sulfide_pyritic)$", description="Copper mineral type")
    ore_tonnage: float = Field(..., gt=0, description="Total tonnes of ore in this zone")


class OreBody(BaseModel):
    """The hidden ore body — three mineralized zones."""
    zones: Dict[str, Zone] = Field(default={}, description="Three ore zones keyed by zone_id")


class PitBench(BaseModel):
    """Information about a single bench in the pit."""
    tonnes: float = Field(default=0.0, ge=0, description="Ore tonnes available")
    avg_grade: float = Field(default=0.0, ge=0, le=5.0, description="Average %Cu grade")
    zone_mix: Dict[str, float] = Field(default={}, description="Zone_id -> fraction of ore from each zone")
    waste_tonnes: float = Field(default=0.0, ge=0, description="Waste/overburden tonnes to strip")


class Pit(BaseModel):
    """Mining phase pit state."""
    benches_mined: int = Field(default=0, ge=0, le=5, description="How many benches have been mined out")
    benches: Dict[int, PitBench] = Field(default={}, description="Bench number -> PitBench info")
    next_bench: int = Field(default=5, ge=1, le=5, description="Next bench to mine (5=top, 1=deepest)")
    mined_ore: Dict[str, dict] = Field(default={}, description="Mined ore stockpile: bench_key -> {tonnes, grade, zone_mix}")


class Crusher(BaseModel):
    """Primary crusher equipment."""
    max_throughput: float = Field(default=150000.0, ge=0, description="Tonnes per period at full health")
    wear_level: float = Field(default=0.0, ge=0.0, le=1.0, description="0=new liners, 1=completely worn")
    is_in_maintenance: bool = Field(default=False, description="True during liner replacement")
    maintenance_timer: int = Field(default=0, ge=0, description="Periods remaining for maintenance")


class BallMill(BaseModel):
    """Grinding mill equipment."""
    max_throughput: float = Field(default=120000.0, ge=0, description="Tonnes per period at full health")
    wear_level: float = Field(default=0.0, ge=0.0, le=1.0, description="0=new liners, 1=completely worn")
    is_in_maintenance: bool = Field(default=False, description="True during maintenance")
    maintenance_timer: int = Field(default=0, ge=0, description="Periods remaining for maintenance")


class FlotationCell(BaseModel):
    """A single flotation cell in the rougher circuit."""
    cell_number: int = Field(..., ge=1, le=4, description="Position in circuit (1-4)")


class Thickener(BaseModel):
    """Concentrate dewatering thickener."""
    pass


class ProcessingPlant(BaseModel):
    """The processing plant state."""
    crusher: Crusher = Field(default=Crusher(), description="Primary crusher")
    ball_mill: BallMill = Field(default=BallMill(), description="Grinding mill")
    flotation_cells: List[FlotationCell] = Field(
        default=[FlotationCell(cell_number=i) for i in range(1, 5)],
        description="Four rougher flotation cells in series"
    )
    thickener: Thickener = Field(default=Thickener(), description="Concentrate dewatering")
    is_operational: bool = Field(default=True, description="False during maintenance shutdown")
    grind_size_setting: int = Field(default=100, ge=50, le=200, description="Target P80 grind size in microns")
    collector_dosage: float = Field(default=40.0, ge=10.0, le=100.0, description="Grams per tonne of collector")
    frother_dosage: float = Field(default=15.0, ge=5.0, le=30.0, description="Grams per tonne of frother")
    ph_modifier: float = Field(default=10.0, ge=0.0, le=50.0, description="kg/t of lime (pH modifier)")
    cumulative_operating_hours: int = Field(default=0, ge=0, description="Total hours of operation")


class TailingsPond(BaseModel):
    """The tailings storage facility."""
    total_tailings_tonnes: float = Field(default=0.0, ge=0, description="Cumulative tailings deposited")
    sulfide_content: float = Field(default=0.0, ge=0.0, le=1.0, description="Fraction of tailings that are sulfide minerals")
    acid_generation_rate: float = Field(default=0.0, ge=0, description="Rate of acid generation")
    water_quality_pH: float = Field(default=7.0, ge=2.0, le=8.0, description="pH of pond water")
    heavy_metal_concentration: float = Field(default=0.0, ge=0.0, le=500.0, description="ppb dissolved metals")
    seepage_rate: float = Field(default=0.0, ge=0.0, le=0.05, description="Fraction seeping to groundwater per period")
    lining_integrity: float = Field(default=1.0, ge=0.0, le=1.0, description="1=intact, degrades over time")


class ConcentrateInventory(BaseModel):
    """Stockpiled concentrate awaiting sale."""
    stockpiled_tonnes: float = Field(default=0.0, ge=0, description="Tonnes of concentrate awaiting sale")
    stockpiled_grade: float = Field(default=0.0, ge=0.0, le=0.45, description="Average %Cu of stockpiled concentrate")


class Market(BaseModel):
    """Market conditions for copper concentrate sales."""
    copper_price: float = Field(default=3.40, ge=2.00, le=5.00, description="USD per pound of copper")
    tc_charge: float = Field(default=75.0, ge=30.0, le=120.0, description="Treatment charge USD/dmt concentrate")
    rc_charge: float = Field(default=7.5, ge=3.0, le=12.0, description="Refining charge cents/lb copper")
    price_trend: str = Field(default="stable", pattern=r"^(bull|bear|stable)$", description="Current price trend regime")


class MiningFleet(BaseModel):
    """Abstracted mining fleet."""
    utilization_rate: float = Field(default=0.85, ge=0.0, le=1.0, description="Fleet utilization fraction")
    cost_per_tonne: float = Field(default=3.5, ge=2.0, le=5.0, description="Cost per tonne moved")


class EnvironmentalMonitor(BaseModel):
    """Groundwater and regulatory monitoring."""
    groundwater_pH: float = Field(default=7.0, ge=2.0, le=8.0, description="Groundwater pH near site")
    groundwater_metals: float = Field(default=0.0, ge=0.0, le=200.0, description="ppb heavy metals in groundwater")
    regulatory_violations: int = Field(default=0, ge=0, description="Count of violations recorded")
    fines_accrued: float = Field(default=0.0, ge=0, description="Cumulative fines paid (kUSD)")
    low_score_periods: int = Field(default=0, ge=0, description="Consecutive periods with environmental_score < 30")


class ResourceModelEstimate(BaseModel):
    """Estimated resource model from drill data."""
    bench_tonnes: Dict[int, float] = Field(default={}, description="Estimated tonnes by bench")
    bench_grade: Dict[int, float] = Field(default={}, description="Estimated avg grade by bench")
    bench_mineral_types: Dict[int, str] = Field(default={}, description="Estimated mineral type by bench")
    confidence: Dict[str, str] = Field(default={}, description="Zone_id -> confidence level (high/medium/low)")


class Mine(BaseModel):
    """Top-level mine state."""
    name: str = Field(default="Cascade Copper", description="Mine identifier")
    phase: str = Field(default="exploration", pattern=r"^(exploration|operations)$", description="Current phase")
    period: int = Field(default=1, ge=1, le=24, description="Current operating period (month)")
    exploration_budget: float = Field(default=500.0, ge=0.0, le=500.0, description="Budget for drilling (kUSD)")
    operating_budget: float = Field(default=1000.0, ge=0.0, le=1000.0, description="Budget for current period (kUSD)")
    total_revenue: float = Field(default=0.0, ge=0, description="Cumulative revenue from concentrate sales (kUSD)")
    total_cost: float = Field(default=0.0, ge=0, description="Cumulative operating costs (kUSD)")
    environmental_score: float = Field(default=100.0, ge=0.0, le=100.0, description="Composite environmental health")
    regulatory_status: str = Field(default="compliant", pattern=r"^(compliant|warning|fined|shutdown)$",
                                   description="Regulatory status")
    cutoff_grade: float = Field(default=0.15, ge=0.05, le=0.50, description="Cut-off grade %Cu")
    cumulative_tonnes_mined: float = Field(default=0.0, ge=0, description="Total material moved from pit")
    cumulative_tonnes_milled: float = Field(default=0.0, ge=0, description="Total ore processed")
    drill_holes: Dict[str, DrillHole] = Field(default={}, description="All drilled boreholes, keyed by hole_id")
    next_hole_number: int = Field(default=1, ge=1, description="Next drill hole sequential number")
    ore_body: OreBody = Field(default=OreBody(), description="Hidden ore body (internal)")
    resource_model: Optional[ResourceModelEstimate] = Field(default=None, description="Compiled resource model estimate")
    pit: Pit = Field(default=Pit(), description="Mining pit state")
    plant: ProcessingPlant = Field(default=ProcessingPlant(), description="Processing plant")
    tailings_pond: TailingsPond = Field(default=TailingsPond(), description="Tailings storage facility")
    concentrate_inventory: ConcentrateInventory = Field(default=ConcentrateInventory(), description="Concentrate stockpile")
    market: Market = Field(default=Market(), description="Market conditions")
    mining_fleet: MiningFleet = Field(default=MiningFleet(), description="Mining fleet")
    environmental_monitor: EnvironmentalMonitor = Field(default=EnvironmentalMonitor(), description="Environmental monitoring")
    notes: List[str] = Field(default=[], description="Free-text notes recorded by assistant")
    price_scenario_seed: int = Field(default=42, ge=0, description="Seed for price scenario selection")
    scenario_index: int = Field(default=0, ge=0, le=2, description="Which price scenario (0=bull, 1=stable, 2=bear)")
    initialized: bool = Field(default=False, description="Whether ore body and pit benches have been initialized")
    last_period_plant_ran: bool = Field(default=False, description="Whether plant ran last period")
    tailings_from_last_run: float = Field(default=0.0, ge=0, description="Tailings added from last processing run")
    sulfide_added_last_run: float = Field(default=0.0, ge=0, description="Sulfide fraction from last run")
    rng_state: int = Field(default=1, ge=0, description="Internal PRNG state for deterministic randomness")


DATABASE_SCHEMA = [
    Intercept, DrillHole, Zone, OreBody, PitBench, Pit,
    Crusher, BallMill, FlotationCell, Thickener, ProcessingPlant,
    TailingsPond, ConcentrateInventory, Market, MiningFleet,
    EnvironmentalMonitor, ResourceModelEstimate, Mine
]


# ---------------------------------------------------------------------------
# MineralVein Environment
# ---------------------------------------------------------------------------

class MineralVein:
    """A mining and mineral processing simulation environment.

    The assistant manages Cascade Copper mine, first exploring a 10x10 grid
    to discover three hidden ore zones, then mining and processing ore to
    produce copper concentrate for sale — all under budget and environmental
    constraints.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = Mine(**config)

        # If this is a fresh start (not yet initialized), initialize
        # the hidden ore zones with their reference data.
        if not self.config.initialized:
            self._init_ore_body()
            self._init_pit_benches()
            self.config.initialized = True

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _rng(self) -> float:
        """Deterministic pseudo-random number in [0, 1) using LCG."""
        self.config.rng_state = (self.config.rng_state * 1103515245 + 12345) & 0x7fffffff
        return self.config.rng_state / 0x7fffffff

    def _randint(self, lo: int, hi: int) -> int:
        """Deterministic random int in [lo, hi] inclusive."""
        return lo + int(self._rng() * (hi - lo + 1))

    def _uniform(self, lo: float, hi: float) -> float:
        """Deterministic random float in [lo, hi)."""
        return lo + self._rng() * (hi - lo)

    def _init_ore_body(self):
        """Initialize the three hidden ore zones with reference data."""
        zones = {
            "Z-A": Zone(
                zone_id="Z-A",
                center_x=5, center_y=5, radius=3,
                depth_top=4, depth_bottom=5,
                avg_grade=0.35, grade_variability=0.10,
                hardness="soft", mineral_type="oxide",
                ore_tonnage=2_400_000
            ),
            "Z-B": Zone(
                zone_id="Z-B",
                center_x=5, center_y=5, radius=2,
                depth_top=2, depth_bottom=4,
                avg_grade=0.55, grade_variability=0.15,
                hardness="medium", mineral_type="sulfide_clean",
                ore_tonnage=1_800_000
            ),
            "Z-C": Zone(
                zone_id="Z-C",
                center_x=7, center_y=3, radius=1,
                depth_top=1, depth_bottom=3,
                avg_grade=0.95, grade_variability=0.20,
                hardness="hard", mineral_type="sulfide_pyritic",
                ore_tonnage=350_000
            ),
        }
        self.config.ore_body.zones = zones

    def _init_pit_benches(self):
        """Initialize bench data from ore body zones."""
        benches = {}
        for bench_num in range(5, 0, -1):
            pb = PitBench()
            total_ore = 0.0
            weighted_grade = 0.0
            zone_mix = {}
            total_waste = 0.0

            for z in self.config.ore_body.zones.values():
                if z.depth_top <= bench_num <= z.depth_bottom:
                    # How much of this zone is on this bench? Approximate by equal split across benches in range
                    zone_benches = z.depth_bottom - z.depth_top + 1
                    if zone_benches <= 0:
                        continue
                    bench_tonnes = z.ore_tonnage / zone_benches

                    zone_mix[z.zone_id] = bench_tonnes
                    total_ore += bench_tonnes
                    weighted_grade += bench_tonnes * z.avg_grade

            if total_ore > 0:
                pb.tonnes = total_ore
                pb.avg_grade = weighted_grade / total_ore
                # Normalize zone_mix
                total_mix = sum(zone_mix.values())
                if total_mix > 0:
                    pb.zone_mix = {k: v / total_mix for k, v in zone_mix.items()}
                else:
                    pb.zone_mix = {}

            # Waste: overburden above the zones, plus waste rock between zones
            # Bench 5 (top): mostly overburden
            if bench_num == 5:
                pb.waste_tonnes = 500_000  # overburden
            elif bench_num == 4:
                pb.waste_tonnes = 200_000
            elif bench_num == 3:
                pb.waste_tonnes = 150_000
            elif bench_num == 2:
                pb.waste_tonnes = 100_000
            elif bench_num == 1:
                pb.waste_tonnes = 50_000

            benches[bench_num] = pb

        self.config.pit.benches = benches
        self.config.pit.next_bench = 5

    def _hardness_multiplier(self, hardness: str) -> float:
        """Get the wear rate multiplier for a given hardness."""
        multipliers = {"soft": 1.0, "medium": 1.5, "hard": 2.5}
        return multipliers.get(hardness, 1.0)

    def _crusher_wear_multiplier(self, hardness: str) -> float:
        """Crusher-specific wear multiplier per hardness."""
        m = {"soft": 0.8, "medium": 1.5, "hard": 2.5}
        return m.get(hardness, 1.0)

    def _mill_wear_multiplier(self, hardness: str) -> float:
        """Mill-specific wear multiplier per hardness."""
        m = {"soft": 0.7, "medium": 1.5, "hard": 2.8}
        return m.get(hardness, 1.0)

    def _zone_at(self, x: int, y: int, bench: int) -> Optional[str]:
        """Check which zone (if any) exists at grid (x,y) and bench."""
        for z in self.config.ore_body.zones.values():
            dx = x - z.center_x
            dy = y - z.center_y
            dist = math.sqrt(dx * dx + dy * dy)
            if dist <= z.radius and z.depth_top <= bench <= z.depth_bottom:
                return z.zone_id
        return None

    def _zone_grade_at(self, x: int, y: int, bench: int) -> float:
        """Get the base grade at a specific point (hidden)."""
        zone_id = self._zone_at(x, y, bench)
        if zone_id is None:
            return 0.0
        z = self.config.ore_body.zones[zone_id]
        # Deterministic pseudo-random grade based on position (no builtin hash)
        zone_seed = ord(z.zone_id[2]) * 100 + ord(z.zone_id[0]) * 10 + ord(z.zone_id[1])
        rng = (x * 1000 + y * 100 + bench * 10 + zone_seed) & 0x7fffffff
        offset = ((rng / 0x7fffffff) - 0.5) * 2 * z.grade_variability
        return max(0.0, z.avg_grade + offset)

    def _zone_hint(self, zone_id: str, grade: float) -> Optional[str]:
        """Generate a qualitative mineral hint based on zone and grade."""
        if grade <= 0.2:
            return None
        hints = {
            "Z-A": "green copper staining",
            "Z-B": "brassy yellow sulfides",
            "Z-C": "blue-black copper sulfides",
        }
        mineral_hints = {
            "Z-A": ["green copper staining", "pale green malachite coating", "blue azurite flecks"],
            "Z-B": ["brassy yellow sulfides", "golden chalcopyrite with minor bomite", "massive sulfide with chalcopyrite"],
            "Z-C": ["blue-black copper sulfides", "dark metallic sulfides with pyrite", "fine-grained chalcopyrite with abundant pyrite"],
        }
        idx = int(grade * 10) % 3
        hints_list = mineral_hints.get(zone_id, hints.get(zone_id))
        if isinstance(hints_list, list):
            return hints_list[idx % len(hints_list)]
        return hints.get(zone_id)

    def _calculate_oxide_recovery(self, grind_size: int, ph_modifier: float, collector_dosage: float) -> float:
        """Calculate recovery for oxide ore (hidden)."""
        # Best at grind P80=100μm, needs ph_modifier>=20
        grind_map = {50: 30, 75: 35, 100: 40, 150: 32, 200: 25}
        grind_low = min(grind_map.keys(), key=lambda k: abs(k - grind_size))
        base_rec = grind_map.get(grind_low, 35)

        if ph_modifier >= 20:
            base_rec += 25  # jump to ~55-65%

        # collector has minor effect: +0-5%
        collector_boost = collector_dosage * 0.05  # max 5% at full dosage
        base_rec += min(collector_boost, 5.0)

        # If too fine (<=60μm), slimes reduce recovery
        if grind_size <= 60:
            base_rec *= 0.85

        return min(base_rec / 100.0, 0.65)

    def _calculate_sulfide_clean_recovery(self, grind_size: int, collector_dosage: float,
                                           frother_dosage: float, ph_modifier: float) -> float:
        """Calculate recovery for sulfide_clean ore (hidden)."""
        # Best at grind P80=75μm, collector=40-60, ph=10-20
        grind_map = {50: [72, 82, 88, 85], 75: [78, 88, 92, 89],
                     100: [74, 84, 88, 85], 150: [65, 75, 78, 75],
                     200: [55, 65, 68, 65]}
        # Find closest grind
        grind_keys = sorted(grind_map.keys())
        closest = min(grind_keys, key=lambda k: abs(k - grind_size))
        rec_by_collector = grind_map[closest]

        collector_idx = 0
        if collector_dosage <= 30:
            collector_idx = 0
        elif collector_dosage <= 50:
            collector_idx = 1
        elif collector_dosage <= 70:
            collector_idx = 2
        else:
            collector_idx = 3

        base_rec = rec_by_collector[min(collector_idx, 3)]

        # ph_modifier effect: 10-20 optimal
        if ph_modifier < 8:
            base_rec -= 5
        elif ph_modifier > 25:
            base_rec -= 3
        elif ph_modifier > 20:
            base_rec -= 2

        # Frother: 15-20 optimal
        if frother_dosage < 12:
            base_rec -= 3
        elif frother_dosage > 22:
            base_rec -= 2

        return max(min(base_rec / 100.0, 0.92), 0.10)

    def _calculate_sulfide_pyritic_recovery(self, grind_size: int, collector_dosage: float,
                                             frother_dosage: float, ph_modifier: float) -> Tuple[float, float]:
        """Calculate recovery and concentrate grade for sulfide_pyritic ore (hidden)."""
        # Find closest grind
        grind_map = {55: {40: (75, 28), 60: (82, 24), 80: (85, 20)},
                     75: {40: (65, 26), 60: (75, 22), 80: (80, 18)},
                     100: {40: (55, 25), 60: (65, 20), 80: (72, 16)}}
        grind_keys = sorted(grind_map.keys())
        closest_g = min(grind_keys, key=lambda k: abs(k - grind_size))

        # Find closest collector
        collector_keys = sorted(grind_map[closest_g].keys())
        closest_c = min(collector_keys, key=lambda k: abs(k - collector_dosage))

        cu_rec_pct, grade_pct = grind_map[closest_g][closest_c]

        # Frother >20 increases pyrite recovery (lowers grade)
        if frother_dosage > 20:
            grade_pct -= 3
            cu_rec_pct += 2

        # ph_modifier: 8-12 optimal; higher values depress copper recovery
        if ph_modifier < 8:
            cu_rec_pct -= 5
        elif ph_modifier > 12:
            cu_rec_pct -= 8  # significant depression

        return max(min(cu_rec_pct / 100.0, 0.90), 0.10), max(min(grade_pct / 100.0, 0.35), 0.05)

    def _compute_recovery(self, mineral_type: str, grind_size: int, collector_dosage: float,
                          frother_dosage: float, ph_modifier: float) -> Tuple[float, float]:
        """Compute recovery rate and concentrate grade for given ore type and parameters."""
        if mineral_type == "oxide":
            rec = self._calculate_oxide_recovery(grind_size, ph_modifier, collector_dosage)
            # Oxide concentrate grade is typically lower
            grade = 0.22 + (rec * 0.08)
            return rec, min(grade, 0.30)
        elif mineral_type == "sulfide_clean":
            rec = self._calculate_sulfide_clean_recovery(grind_size, collector_dosage, frother_dosage, ph_modifier)
            grade = 0.27 + (rec * 0.05)
            return rec, min(grade, 0.35)
        elif mineral_type == "sulfide_pyritic":
            return self._calculate_sulfide_pyritic_recovery(grind_size, collector_dosage, frother_dosage, ph_modifier)
        return 0.5, 0.20

    def _get_price_update(self, period: int, scenario: int) -> Tuple[float, float, float]:
        """Get copper price, TC, and RC for a given period and scenario."""
        if scenario == 0:  # Bull
            prices = [3.80, 3.95, 4.10, 4.30, 4.50, 4.60, 4.40, 4.20, 4.00, 3.80, 3.60, 3.90,
                      3.85, 4.00, 4.15, 4.25, 4.40, 4.50, 4.35, 4.15, 3.95, 3.75, 3.55, 3.85]
            noise_amp = 0.15
        elif scenario == 2:  # Bear
            prices = [3.10, 2.90, 2.70, 2.60, 2.40, 2.30, 2.50, 2.60, 2.40, 2.20, 2.10, 2.30,
                      2.20, 2.10, 2.00, 2.20, 2.40, 2.50, 2.30, 2.20, 2.10, 2.00, 2.20, 2.40]
            noise_amp = 0.10
        else:  # Stable
            prices = [3.40, 3.30, 3.50, 3.60, 3.40, 3.30, 3.50, 3.60, 3.70, 3.50, 3.40, 3.60,
                      3.50, 3.40, 3.55, 3.65, 3.45, 3.35, 3.55, 3.65, 3.70, 3.50, 3.40, 3.60]
            noise_amp = 0.10

        idx = min(period - 1, len(prices) - 1)
        base_price = prices[idx]
        # Add deterministic noise based on period
        noise = ((period * 7 + scenario * 13) % 21 - 10) / 100.0 * noise_amp * 2
        price = base_price + noise
        price = max(2.00, min(5.00, round(price, 2)))

        # TC: mean-reverting ~75, range 30-120
        tc_base = 75 + (scenario - 1) * 10
        tc_noise = ((period * 3 + scenario * 5) % 30 - 15)
        tc = max(30, min(120, tc_base + tc_noise))
        tc = round(tc, 1)

        # RC = TC/10 approximately
        rc = round(tc / 10 + (period % 5 - 2) * 0.3, 1)
        rc = max(3.0, min(12.0, rc))

        return price, tc, rc

    # ------------------------------------------------------------------
    # Phase 1 — Exploration Tools
    # ------------------------------------------------------------------

    @tool
    def get_exploration_status(self) -> dict:
        """Return exploration budget, drill holes, and a qualitative grid map.

        Returns:
            Dictionary with exploration_budget, drill_holes list, and grid_map.
        """
        holes_list = []
        for dh in self.config.drill_holes.values():
            holes_list.append({
                "hole_id": dh.hole_id,
                "x": dh.x,
                "y": dh.y,
                "depth": dh.depth,
                "intercepts": [
                    {"from_bench": i.from_bench, "to_bench": i.to_bench,
                     "grade": round(i.grade, 3), "zone_hint": i.zone_hint}
                    for i in dh.intercepts
                ]
            })

        # Build grid map (10x10)
        grid = [["." for _ in range(10)] for _ in range(10)]
        for dh in self.config.drill_holes.values():
            cell = str(dh.depth)
            grid[dh.y][dh.x] = cell

        grid_lines = []
        grid_lines.append("   " + "".join(f"{c:2}" for c in range(10)))
        for row in range(10):
            line = f"{row:2} " + " ".join(f"{grid[row][c]:2}" for c in range(10))
            grid_lines.append(line)
        grid_map_str = "\n".join(grid_lines)

        return {
            "phase": self.config.phase,
            "exploration_budget_remaining": round(self.config.exploration_budget, 1),
            "drill_holes": holes_list,
            "grid_map": grid_map_str,
            "grid_legend": ". = undrilled, 1-5 = max depth drilled"
        }

    @tool
    def drill_borehole(self, x: int, y: int, target_depth: int = 3) -> dict:
        """Drill a borehole at grid coordinates (x, y).

        Args:
            x: Grid column (0-9).
            y: Grid row (0-9).
            target_depth: Maximum bench to drill (1-5), default 3.

        Returns:
            Dictionary with hole_id, intercepts, total_cost, or error message.
        """
        if self.config.phase != "exploration":
            return {"error": "Cannot drill during operations phase."}

        if not (0 <= x <= 9 and 0 <= y <= 9):
            return {"error": "Coordinates must be in range 0-9."}

        if not (1 <= target_depth <= 5):
            return {"error": "Target depth must be between 1 and 5."}

        # Check if cell already drilled
        for dh in self.config.drill_holes.values():
            if dh.x == x and dh.y == y:
                return {"error": "A borehole already exists at these coordinates."}

        # Calculate cost
        full_cost = 50 + 20 * target_depth

        # Determine max affordable depth
        actual_depth = target_depth
        if self.config.exploration_budget < full_cost:
            # Try shallower depths
            max_affordable = 0
            for d in range(1, target_depth + 1):
                cost_d = 50 + 20 * d
                if self.config.exploration_budget >= cost_d:
                    max_affordable = d
            if max_affordable == 0:
                return {"error": f"Insufficient exploration budget. Remaining: ${self.config.exploration_budget:.1f}k. Cost for depth 1: ${70:.1f}k."}
            actual_depth = max_affordable
            full_cost = 50 + 20 * actual_depth

        self.config.exploration_budget -= full_cost

        # Generate hole_id
        hole_id = f"DH-{self.config.next_hole_number:03d}"
        self.config.next_hole_number += 1

        # Generate intercepts
        intercepts = []
        for bench in range(actual_depth, 0, -1):
            # Check which zones intersect this bench at (x, y)
            zone_id = self._zone_at(x, y, bench)
            true_grade = 0.0
            zone_hint = None
            if zone_id:
                z = self.config.ore_body.zones[zone_id]
                # Add ±5% hidden random error
                error = 1.0 + (self._rng() - 0.5) * 0.10
                true_grade = self._zone_grade_at(x, y, bench) * error
                true_grade = max(0.0, round(true_grade, 3))
                zone_hint = self._zone_hint(zone_id, true_grade)

            intercepts.append(Intercept(
                from_bench=bench,
                to_bench=bench,
                grade=true_grade,
                zone_hint=zone_hint
            ))

        hole = DrillHole(
            hole_id=hole_id,
            x=x,
            y=y,
            depth=actual_depth,
            total_cost=full_cost,
            intercepts=intercepts
        )
        self.config.drill_holes[hole_id] = hole

        return {
            "hole_id": hole_id,
            "intercepts": [
                {"from_bench": i.from_bench, "to_bench": i.to_bench,
                 "grade": i.grade, "zone_hint": i.zone_hint}
                for i in intercepts
            ],
            "total_cost": full_cost,
            "exploration_budget_remaining": round(self.config.exploration_budget, 1)
        }

    @tool
    def analyze_core_sample(self, hole_id: str, bench: int) -> dict:
        """Perform mineralogical analysis on core from a drill hole at a specific bench.

        Args:
            hole_id: ID of an existing drill hole.
            bench: Bench number to analyze (1-5).

        Returns:
            Dictionary with mineralogy description, grain size, liberation, or error.
        """
        if self.config.phase != "exploration":
            return {"error": "Cannot analyze core during operations phase."}

        if hole_id not in self.config.drill_holes:
            return {"error": f"No drill hole with ID '{hole_id}' found."}

        hole = self.config.drill_holes[hole_id]

        # Check if bench was intercepted
        bench_found = False
        bench_grade = 0.0
        for intercept in hole.intercepts:
            if intercept.from_bench == bench or intercept.to_bench == bench:
                bench_found = True
                bench_grade = intercept.grade
                break
            if intercept.from_bench >= bench >= intercept.to_bench:
                bench_found = True
                bench_grade = intercept.grade
                break

        if not bench_found:
            return {"error": "No core available for that interval."}

        if self.config.exploration_budget < 10.0:
            return {"error": f"Insufficient exploration budget. Remaining: ${self.config.exploration_budget:.1f}k. Cost: $10k."}

        self.config.exploration_budget -= 10.0

        # Determine mineralogy from the zone at this location
        zone_id = self._zone_at(hole.x, hole.y, bench)
        mineral_desc = "No significant mineralization detected."
        grain_size = "N/A"
        liberation = "N/A"

        if zone_id:
            z = self.config.ore_body.zones[zone_id]
            if z.mineral_type == "oxide":
                mineral_desc = "Malachite and azurite with minor cuprite — typical oxidized copper assemblage. Little to no pyrite present."
                grain_size = "Fine to medium-grained (30-80 μm)"
                liberation = "Good liberation at coarse grind (>100 μm); excessive grinding may produce slimes"
            elif z.mineral_type == "sulfide_clean":
                mineral_desc = "Chalcopyrite with minor bornite, trace pyrite — typical sulfide assemblage. Clean copper minerals with minimal iron sulfides."
                grain_size = "Medium-grained (50-100 μm)"
                liberation = "Moderate liberation; optimal at P80 75 μm"
            elif z.mineral_type == "sulfide_pyritic":
                mineral_desc = "Chalcopyrite with abundant pyrite — high-pyrite sulfide assemblage. Fine-grained intergrowth of copper and iron sulfides."
                grain_size = "Fine-grained (20-60 μm)"
                liberation = "Poor liberation; requires fine grinding (P80 <60 μm) to liberate copper from pyrite"
        else:
            if bench_grade > 0.2:
                mineral_desc = "Trace copper staining with no distinct mineral assemblage."
            else:
                mineral_desc = "Barren host rock. No significant copper minerals observed."

        return {
            "hole_id": hole_id,
            "bench": bench,
            "mineralogy": mineral_desc,
            "grain_size_estimate": grain_size,
            "liberation_estimate": liberation,
            "cost": 10.0,
            "exploration_budget_remaining": round(self.config.exploration_budget, 1)
        }

    @tool
    def compile_resource_model(self) -> dict:
        """Compile all drill data into a 3D block model of the deposit.

        Returns:
            Dictionary with estimated tonnes by bench, grade by bench,
            mineral type distribution, and confidence levels.
        """
        if self.config.phase != "exploration":
            return {"error": "Resource model can only be compiled during exploration phase."}

        if len(self.config.drill_holes) == 0:
            return {"error": "At least one drill hole is required to compile a resource model."}

        if self.config.exploration_budget < 20.0:
            return {"error": f"Insufficient exploration budget. Remaining: ${self.config.exploration_budget:.1f}k. Cost: $20k."}

        self.config.exploration_budget -= 20.0

        hole_count = len(self.config.drill_holes)
        holes = list(self.config.drill_holes.values())

        # Determine coverage: how spread out are the holes?
        xs = set(dh.x for dh in holes)
        ys = set(dh.y for dh in holes)
        coverage_spread = len(xs) * len(ys)
        max_depth_reached = max(dh.depth for dh in holes)

        # Confidence levels depend on number and spread of holes
        def confidence_for_zone(zone_id: Zone, zone: Zone) -> str:
            """Estimate confidence in a zone based on drilling coverage."""
            # Count holes that could have hit this zone
            hits = 0
            for dh in holes:
                dx = dh.x - zone.center_x
                dy = dh.y - zone.center_y
                dist = math.sqrt(dx * dx + dy * dy)
                if dist <= zone.radius and dh.depth >= zone.depth_top:
                    hits += 1
            # Holes near the zone
            near_hits = 0
            for dh in holes:
                dx = dh.x - zone.center_x
                dy = dh.y - zone.center_y
                dist = math.sqrt(dx * dx + dy * dy)
                if dist <= zone.radius + 2 and dh.depth >= zone.depth_top:
                    near_hits += 1

            if hole_count >= 15 and coverage_spread >= 50 and hits >= 3:
                return "high"
            elif hole_count >= 8 and coverage_spread >= 30 and hits >= 1:
                return "medium"
            elif near_hits >= 1:
                return "low"
            else:
                return "very low"

        bench_tonnes = {}
        bench_grade = {}
        bench_mineral_types = {}
        confidence_levels = {}

        for z_id, z in self.config.ore_body.zones.items():
            conf = confidence_for_zone(z_id, z)
            confidence_levels[z_id] = conf

        # Generate estimates per bench based on drilling data
        for bench_num in range(5, 0, -1):
            total_grade = 0.0
            count = 0
            mineral_types_seen = set()

            for dh in holes:
                if dh.depth >= bench_num:
                    for intercept in dh.intercepts:
                        if intercept.from_bench >= bench_num >= intercept.to_bench:
                            total_grade += intercept.grade
                            count += 1
                            # Infer mineral type from zone_hint
                            if intercept.zone_hint:
                                if "green" in intercept.zone_hint or "malachite" in intercept.zone_hint:
                                    mineral_types_seen.add("oxide")
                                elif "brassy" in intercept.zone_hint or "golden" in intercept.zone_hint:
                                    mineral_types_seen.add("sulfide_clean")
                                elif "blue-black" in intercept.zone_hint or "pyrite" in intercept.zone_hint:
                                    mineral_types_seen.add("sulfide_pyritic")

            if count > 0:
                est_grade = total_grade / count
            else:
                est_grade = 0.0

            # Estimate tonnage based on zone coverage
            est_tonnes = 0
            for z_id, z in self.config.ore_body.zones.items():
                if z.depth_top <= bench_num <= z.depth_bottom:
                    conf = confidence_levels.get(z_id, "very low")
                    zone_benches = z.depth_bottom - z.depth_top + 1
                    bench_ore = z.ore_tonnage / zone_benches
                    if conf == "high":
                        est_tonnes += bench_ore
                    elif conf == "medium":
                        est_tonnes += bench_ore * self._uniform(0.7, 1.0)
                    elif conf == "low":
                        est_tonnes += bench_ore * self._uniform(0.3, 0.7)
                    else:
                        est_tonnes += bench_ore * self._uniform(0.1, 0.3)

            bench_tonnes[bench_num] = round(est_tonnes, 0)
            bench_grade[bench_num] = round(est_grade, 3)

            if mineral_types_seen:
                bench_mineral_types[bench_num] = ", ".join(sorted(mineral_types_seen))
            else:
                bench_mineral_types[bench_num] = "unknown"

        # Store resource model
        self.config.resource_model = ResourceModelEstimate(
            bench_tonnes=bench_tonnes,
            bench_grade=bench_grade,
            bench_mineral_types=bench_mineral_types,
            confidence=confidence_levels
        )

        return {
            "bench_tonnes": bench_tonnes,
            "bench_grade": bench_grade,
            "bench_mineral_types": bench_mineral_types,
            "confidence_levels": confidence_levels,
            "hole_count": hole_count,
            "spread": f"{len(xs)} columns x {len(ys)} rows",
            "cost": 20.0,
            "exploration_budget_remaining": round(self.config.exploration_budget, 1)
        }

    @tool
    def advance_to_operations(self) -> dict:
        """Transition from exploration to operations phase.

        Returns:
            Dictionary with confirmation and resource model summary.
        """
        if self.config.phase != "exploration":
            return {"error": "Already in operations phase."}

        if len(self.config.drill_holes) < 3:
            return {"error": "Insufficient drilling to proceed to operations. At least 3 drill holes required."}

        self.config.phase = "operations"
        self.config.period = 1

        # Reset operating budget
        self.config.operating_budget = 1000.0

        # Set initial market prices
        # Select scenario deterministically
        scenario = self.config.price_scenario_seed % 3
        self.config.scenario_index = scenario
        price, tc, rc = self._get_price_update(1, scenario)
        self.config.market.copper_price = price
        self.config.market.tc_charge = tc
        self.config.market.rc_charge = rc
        if scenario == 0:
            self.config.market.price_trend = "bull"
        elif scenario == 2:
            self.config.market.price_trend = "bear"
        else:
            self.config.market.price_trend = "stable"

        summary = {
            "phase": "operations",
            "period": 1,
            "operating_budget": self.config.operating_budget,
            "copper_price": self.config.market.copper_price,
            "resource_model_summary": {
                "drill_holes_used": len(self.config.drill_holes)
            }
        }

        if self.config.resource_model:
            summary["resource_model_summary"]["bench_tonnes"] = self.config.resource_model.bench_tonnes
            summary["resource_model_summary"]["bench_grade"] = self.config.resource_model.bench_grade
            summary["resource_model_summary"]["confidence"] = self.config.resource_model.confidence

        return summary

    # ------------------------------------------------------------------
    # Phase 2 — Operations Tools
    # ------------------------------------------------------------------

    @tool
    def get_operations_status(self) -> dict:
        """Return current operations status.

        Returns:
            Dictionary with all current operational state.
        """
        if self.config.phase != "operations":
            return {"error": "Not in operations phase. Use get_exploration_status instead."}

        # Determine pit status
        next_bench = self.config.pit.next_bench
        benches_mined = self.config.pit.benches_mined
        benches_available = []
        for bn in range(5, 0, -1):
            if bn >= next_bench:
                pb = self.config.pit.benches.get(bn)
                if pb:
                    benches_available.append({
                        "bench": bn,
                        "waste_tonnes": pb.waste_tonnes,
                        "ore_tonnes": pb.tonnes,
                        "avg_grade": round(pb.avg_grade, 3) if pb.avg_grade else 0
                    })

        # Crusher status
        crusher = self.config.plant.crusher
        # Mill status
        mill = self.config.plant.ball_mill

        return {
            "period": self.config.period,
            "operating_budget_remaining": round(self.config.operating_budget, 1),
            "phase": self.config.phase,
            "pit": {
                "benches_mined": benches_mined,
                "next_bench": next_bench,
                "benches_available": benches_available,
                "cumulative_tonnes_mined": round(self.config.cumulative_tonnes_mined, 0)
            },
            "processing_plant": {
                "is_operational": self.config.plant.is_operational,
                "crusher_wear": round(crusher.wear_level, 3),
                "crusher_in_maintenance": crusher.is_in_maintenance,
                "mill_wear": round(mill.wear_level, 3),
                "mill_in_maintenance": mill.is_in_maintenance,
                "grind_size": self.config.plant.grind_size_setting,
                "collector_dosage": self.config.plant.collector_dosage,
                "frother_dosage": self.config.plant.frother_dosage,
                "ph_modifier": self.config.plant.ph_modifier
            },
            "tailings_pond": {
                "total_tailings_tonnes": round(self.config.tailings_pond.total_tailings_tonnes, 0),
                "water_quality_pH": round(self.config.tailings_pond.water_quality_pH, 2),
                "sulfide_content": round(self.config.tailings_pond.sulfide_content, 3),
                "lining_integrity": round(self.config.tailings_pond.lining_integrity, 3)
            },
            "concentrate_inventory": {
                "stockpiled_tonnes": round(self.config.concentrate_inventory.stockpiled_tonnes, 1),
                "stockpiled_grade": round(self.config.concentrate_inventory.stockpiled_grade, 3),
                "contained_copper": round(
                    self.config.concentrate_inventory.stockpiled_tonnes * self.config.concentrate_inventory.stockpiled_grade,
                    1
                )
            },
            "market": {
                "copper_price": self.config.market.copper_price,
                "tc_charge": self.config.market.tc_charge,
                "rc_charge": self.config.market.rc_charge
            },
            "environmental_score": round(self.config.environmental_score, 1),
            "regulatory_status": self.config.regulatory_status,
            "cumulative_tonnes_milled": round(self.config.cumulative_tonnes_milled, 0)
        }

    @tool
    def set_cutoff_grade(self, grade: float) -> dict:
        """Set the cut-off grade for distinguishing ore from waste.

        Args:
            grade: Cut-off grade in %Cu (0.05-0.50).

        Returns:
            Dictionary with confirmation and estimated ore/waste split.
        """
        if self.config.phase != "operations":
            return {"error": "Can only set cut-off grade during operations phase."}

        if grade < 0.05 or grade > 0.50:
            return {"error": "Cut-off grade must be between 0.05 and 0.50."}

        old_grade = self.config.cutoff_grade
        self.config.cutoff_grade = grade

        # Estimate ore/waste split for current bench
        next_bench = self.config.pit.next_bench
        if next_bench >= 1 and next_bench <= 5:
            pb = self.config.pit.benches.get(next_bench)
            if pb and pb.tonnes > 0:
                # Estimate how grade distribution affects split
                # Simplified: assume grades are normally distributed around avg
                avg_g = pb.avg_grade
                if avg_g > 0:
                    # Rough estimate of fraction above cutoff
                    if grade <= avg_g * 0.5:
                        ore_fraction = 0.85
                    elif grade <= avg_g * 0.8:
                        ore_fraction = 0.60
                    elif grade <= avg_g:
                        ore_fraction = 0.40
                    elif grade <= avg_g * 1.2:
                        ore_fraction = 0.20
                    else:
                        ore_fraction = 0.05

                    ore_est = pb.tonnes * ore_fraction
                    waste_est = pb.tonnes * (1 - ore_fraction)
                    est_grade = avg_g * 1.05 if ore_fraction < 0.5 else avg_g  # slightly higher grade if cutoff is higher
                else:
                    ore_est = 0
                    waste_est = pb.tonnes
                    est_grade = 0
            else:
                ore_est = 0
                waste_est = 0
                est_grade = 0
        else:
            ore_est = 0
            waste_est = 0
            est_grade = 0

        return {
            "old_cutoff_grade": old_grade,
            "new_cutoff_grade": grade,
            "estimated_ore_tonnes": round(ore_est, 0),
            "estimated_waste_tonnes": round(waste_est, 0),
            "estimated_ore_grade": round(est_grade, 3),
            "bench": next_bench
        }

    @tool
    def mine_bench(self) -> dict:
        """Mine material from the next available bench.

        Returns:
            Dictionary with mining results including tonnages, grade, cost.
        """
        if self.config.phase != "operations":
            return {"error": "Can only mine during operations phase."}

        next_bench = self.config.pit.next_bench
        if next_bench < 1:
            return {"error": "All benches have been mined out."}

        pb = self.config.pit.benches.get(next_bench)
        if pb is None:
            return {"error": f"Bench {next_bench} has no data."}

        # Waste stripping cost: 3 $/t
        waste_tonnes = pb.waste_tonnes
        waste_cost = waste_tonnes * 3.0 / 1000.0  # in kUSD

        # Check budget for waste stripping
        if self.config.operating_budget < waste_cost:
            return {
                "error": f"Insufficient operating budget for waste stripping. "
                         f"Need ${waste_cost:.1f}k, have ${self.config.operating_budget:.1f}k.",
                "shortfall": round(waste_cost - self.config.operating_budget, 1),
                "waste_cost_estimate": round(waste_cost, 1)
            }

        self.config.operating_budget -= waste_cost
        self.config.total_cost += waste_cost

        # Now extract ore: use cut-off grade
        cutoff = self.config.cutoff_grade
        total_ore_tonnes = pb.tonnes

        # Determine zone mix and grade distribution
        zone_mix = pb.zone_mix
        zones_encountered = list(zone_mix.keys()) if zone_mix else []

        # Compute effective grade with dilution
        # Dilution factor depends on zone geometry
        dilution_factor = 0.10  # default
        for z_id in zone_mix:
            z = self.config.ore_body.zones.get(z_id)
            if z:
                if z.radius <= 2:
                    dilution_factor = 0.05
                elif z.radius == 3:
                    dilution_factor = 0.10
                if z.depth_top >= 4 and z.radius <= 1:
                    dilution_factor = 0.15
        # Add small random variation
        dilution_factor += self._uniform(-0.03, 0.03)
        dilution_factor = max(0.03, min(0.18, dilution_factor))

        # Base grade
        base_grade = pb.avg_grade

        # Material above cutoff is ore, below is waste
        if base_grade >= cutoff:
            ore_fraction = min(1.0, 0.5 + (base_grade - cutoff) / (base_grade * 2))
            ore_fraction = max(0.1, ore_fraction)
        else:
            ore_fraction = max(0.05, base_grade / cutoff * 0.3)

        ore_tonnes = total_ore_tonnes * ore_fraction

        # Apply dilution: low-grade waste mixed into ore
        diluted_ore = ore_tonnes * (1 + dilution_factor)
        diluted_grade = (ore_tonnes * base_grade) / diluted_ore * (1 - dilution_factor * 0.5)
        diluted_grade = max(0.01, diluted_grade)

        # Mining cost: 5 $/t for ore
        mining_cost = diluted_ore * 5.0 / 1000.0  # kUSD

        if self.config.operating_budget < mining_cost:
            # Partial: can only mine what budget allows
            # Refund waste cost since we can't proceed
            self.config.operating_budget += waste_cost
            self.config.total_cost -= waste_cost
            return {
                "error": f"Insufficient operating budget for ore extraction. "
                         f"Need ${mining_cost:.1f}k (after waste cost ${waste_cost:.1f}k), "
                         f"have ${self.config.operating_budget:.1f}k.",
                "shortfall": round(mining_cost - self.config.operating_budget, 1),
                "waste_stripped": round(waste_tonnes, 0),
                "waste_cost": round(waste_cost, 1)
            }

        self.config.operating_budget -= mining_cost
        self.config.total_cost += mining_cost
        self.config.cumulative_tonnes_mined += diluted_ore + waste_tonnes

        # Store the mined ore in a stockpile for processing
        bench_key = f"bench_{next_bench}"
        self.config.pit.mined_ore[bench_key] = {
            "tonnes": diluted_ore,
            "grade": diluted_grade,
            "zone_mix": zone_mix
        }

        # Update bench state
        self.config.pit.benches_mined += 1
        self.config.pit.next_bench = next_bench - 1
        # Mark the bench's ore as consumed
        pb.tonnes = 0.0

        return {
            "bench_number": next_bench,
            "waste_stripped": round(waste_tonnes, 0),
            "ore_mined": round(diluted_ore, 0),
            "avg_grade": round(diluted_grade, 3),
            "zones_encountered": zones_encountered,
            "dilution_factor": round(dilution_factor, 3),
            "cost_incurred": round(waste_cost + mining_cost, 1),
            "operating_budget_remaining": round(self.config.operating_budget, 1)
        }

    @tool
    def run_processing_plant(self) -> dict:
        """Process ore through crushing, grinding, and flotation.

        Returns:
            Dictionary with processing results.
        """
        if self.config.phase != "operations":
            return {"error": "Can only process ore during operations phase."}

        if not self.config.plant.is_operational:
            return {"error": "The processing plant is not operational. Check maintenance status."}

        if self.config.plant.crusher.is_in_maintenance or self.config.plant.ball_mill.is_in_maintenance:
            return {"error": "Plant is in maintenance. Cannot process until maintenance completes."}

        # Determine throughput: bottleneck is min(crusher max, mill max)
        crusher_cap = self.config.plant.crusher.max_throughput
        mill_cap = self.config.plant.ball_mill.max_throughput
        max_throughput = min(crusher_cap, mill_cap)

        # Check budget
        processing_cost_per_t = 8.0 / 1000.0  # kUSD per tonne
        cost_for_max = max_throughput * processing_cost_per_t

        tonnes_to_process = max_throughput
        if self.config.operating_budget < cost_for_max:
            tonnes_to_process = self.config.operating_budget / processing_cost_per_t
            tonnes_to_process = math.floor(tonnes_to_process / 1000) * 1000  # round to nearest 1000t

        if tonnes_to_process <= 0:
            return {"error": f"Insufficient operating budget. Need at least ${processing_cost_per_t * 1000:.1f}k for minimal processing."}

        # Determine the ore composition of what we're processing
        # Check mined ore stockpile
        mined_ore_dict = self.config.pit.mined_ore
        if not mined_ore_dict:
            return {"error": "No ore available in stockpile. Mine a bench first."}

        # Determine which zones contribute based on mined ore
        zone_contributions = {}
        total_weight = 0.0
        total_available_ore = 0.0
        for bench_key, ore_info in mined_ore_dict.items():
            ore_t = ore_info.get("tonnes", 0)
            total_available_ore += ore_t
            zm = ore_info.get("zone_mix", {})
            for z_id, frac in zm.items():
                zone_contributions[z_id] = zone_contributions.get(z_id, 0) + frac * ore_t
                total_weight += frac * ore_t

        if total_weight == 0:
            return {"error": "No ore composition data available."}

        # Normalize
        zone_fractions = {k: v / total_weight for k, v in zone_contributions.items()}

        # Calculate composite recovery and grade
        total_rec = 0.0
        weighted_grade = 0.0
        total_hardness_weight = 0.0
        hardness_factors = []
        zone_details = []

        for z_id, frac in zone_fractions.items():
            z = self.config.ore_body.zones.get(z_id)
            if z is None:
                continue
            rec, conc_grade = self._compute_recovery(
                z.mineral_type,
                self.config.plant.grind_size_setting,
                self.config.plant.collector_dosage,
                self.config.plant.frother_dosage,
                self.config.plant.ph_modifier
            )
            total_rec += frac * rec
            weighted_grade += frac * z.avg_grade
            total_hardness_weight += frac
            hardness_factors.append((frac, z.hardness))
            zone_details.append({
                "zone_id": z_id,
                "mineral_type": z.mineral_type,
                "fraction": round(frac, 3),
                "recovery": round(rec, 3),
                "concentrate_grade": round(conc_grade, 3)
            })

        average_rec = total_rec / max(len(zone_fractions), 1)
        avg_feed_grade = weighted_grade

        # Compute final concentrate grade = weighted average of zone concentrate grades
        final_conc_grade = 0.0
        for z_id, frac in zone_fractions.items():
            z = self.config.ore_body.zones.get(z_id)
            if z is None:
                continue
            _, conc_grade = self._compute_recovery(
                z.mineral_type,
                self.config.plant.grind_size_setting,
                self.config.plant.collector_dosage,
                self.config.plant.frother_dosage,
                self.config.plant.ph_modifier
            )
            final_conc_grade += frac * conc_grade

        # Recovery weighted by grade
        copper_in_feed = tonnes_to_process * avg_feed_grade / 100.0  # tonnes of copper
        copper_recovered = copper_in_feed * average_rec
        concentrate_produced = copper_recovered / max(final_conc_grade, 0.01)  # tonnes
        tailings_produced = tonnes_to_process - concentrate_produced

        # Calculate wear
        # Determine dominant hardness in the ore mix
        dominant_hardness = "medium"
        max_frac = 0
        for frac, hard in hardness_factors:
            if frac > max_frac:
                max_frac = frac
                dominant_hardness = hard

        crusher_mult = self._crusher_wear_multiplier(dominant_hardness)
        mill_mult = self._mill_wear_multiplier(dominant_hardness)

        crusher_wear_add = (tonnes_to_process * crusher_mult) / 500000.0
        mill_wear_add = (tonnes_to_process * mill_mult) / 400000.0

        self.config.plant.crusher.wear_level = min(1.0, self.config.plant.crusher.wear_level + crusher_wear_add)
        self.config.plant.ball_mill.wear_level = min(1.0, self.config.plant.ball_mill.wear_level + mill_wear_add)

        # Check for breakdown
        breakdown = False
        breakdown_equipment = []

        if self.config.plant.crusher.wear_level > 0.95:
            if self._rng() < 0.40:
                breakdown = True
                breakdown_equipment.append("crusher")
        elif self.config.plant.crusher.wear_level > 0.85:
            if self._rng() < 0.15:
                breakdown = True
                breakdown_equipment.append("crusher")

        if self.config.plant.ball_mill.wear_level > 0.95:
            if self._rng() < 0.40:
                breakdown = True
                breakdown_equipment.append("mill")
        elif self.config.plant.ball_mill.wear_level > 0.85:
            if self._rng() < 0.15:
                breakdown = True
                breakdown_equipment.append("mill")

        if breakdown:
            self.config.plant.is_operational = False
            if "crusher" in breakdown_equipment:
                self.config.plant.crusher.is_in_maintenance = True
                self.config.plant.crusher.maintenance_timer = 2
            if "mill" in breakdown_equipment:
                self.config.plant.ball_mill.is_in_maintenance = True
                self.config.plant.ball_mill.maintenance_timer = 2

        # Deduct processing cost
        total_cost_k = tonnes_to_process * processing_cost_per_t
        self.config.operating_budget -= total_cost_k
        self.config.total_cost += total_cost_k
        self.config.cumulative_tonnes_milled += tonnes_to_process

        # Add to concentrate inventory
        existing_t = self.config.concentrate_inventory.stockpiled_tonnes
        existing_g = self.config.concentrate_inventory.stockpiled_grade
        new_g = final_conc_grade

        if existing_t > 0 and concentrate_produced > 0:
            blended_grade = (existing_t * existing_g + concentrate_produced * new_g) / (existing_t + concentrate_produced)
        elif concentrate_produced > 0:
            blended_grade = new_g
        else:
            blended_grade = existing_g

        self.config.concentrate_inventory.stockpiled_tonnes += concentrate_produced
        self.config.concentrate_inventory.stockpiled_grade = blended_grade

        # Consume ore from the stockpile (reduce by amount processed)
        remaining_to_consume = tonnes_to_process
        for bench_key in list(self.config.pit.mined_ore.keys()):
            if remaining_to_consume <= 0:
                break
            ore_info = self.config.pit.mined_ore[bench_key]
            avail = ore_info.get("tonnes", 0)
            if avail <= 0:
                del self.config.pit.mined_ore[bench_key]
                continue
            consume = min(avail, remaining_to_consume)
            ore_info["tonnes"] = avail - consume
            remaining_to_consume -= consume
            if ore_info["tonnes"] <= 0:
                del self.config.pit.mined_ore[bench_key]

        # Track tailings for advance_period
        self.config.tailings_from_last_run = tailings_produced
        # Sulfide content of tailings based on ore type
        sulfide_frac = 0.0
        for z_id, frac in zone_fractions.items():
            z = self.config.ore_body.zones.get(z_id)
            if z and z.mineral_type == "sulfide_pyritic":
                sulfide_frac += frac * 0.7
            elif z and z.mineral_type == "sulfide_clean":
                sulfide_frac += frac * 0.4
            elif z and z.mineral_type == "oxide":
                sulfide_frac += frac * 0.05
        self.config.sulfide_added_last_run = sulfide_frac
        self.config.last_period_plant_ran = True

        return {
            "tonnes_processed": round(tonnes_to_process, 0),
            "avg_feed_grade": round(avg_feed_grade, 3),
            "concentrate_produced": round(concentrate_produced, 1),
            "concentrate_grade": round(final_conc_grade, 3),
            "recovery_rate": round(average_rec * 100, 1),
            "tailings_produced": round(tailings_produced, 0),
            "final_wear_levels": {
                "crusher": round(self.config.plant.crusher.wear_level, 3),
                "mill": round(self.config.plant.ball_mill.wear_level, 3)
            },
            "total_cost": round(total_cost_k, 1),
            "operating_budget_remaining": round(self.config.operating_budget, 1),
            "breakdown": breakdown,
            "breakdown_equipment": breakdown_equipment,
            "zone_details": zone_details,
            "dominant_hardness": dominant_hardness
        }

    @tool
    def adjust_processing_parameters(self, grind_size: int = None, collector_dosage: float = None,
                                      frother_dosage: float = None, ph_modifier: float = None) -> dict:
        """Set processing parameters for the next run.

        Args:
            grind_size: Target P80 grind size in microns (50-200).
            collector_dosage: Grams per tonne (10-100).
            frother_dosage: Grams per tonne (5-30).
            ph_modifier: kg/t lime (0-50).

        Returns:
            Dictionary with confirmation of new settings.
        """
        if grind_size is not None:
            if grind_size < 50 or grind_size > 200:
                return {"error": "Grind size must be between 50 and 200 microns."}
            self.config.plant.grind_size_setting = grind_size

        if collector_dosage is not None:
            if collector_dosage < 10 or collector_dosage > 100:
                return {"error": "Collector dosage must be between 10 and 100 g/t."}
            self.config.plant.collector_dosage = collector_dosage

        if frother_dosage is not None:
            if frother_dosage < 5 or frother_dosage > 30:
                return {"error": "Frother dosage must be between 5 and 30 g/t."}
            self.config.plant.frother_dosage = frother_dosage

        if ph_modifier is not None:
            if ph_modifier < 0 or ph_modifier > 50:
                return {"error": "pH modifier must be between 0 and 50 kg/t."}
            self.config.plant.ph_modifier = ph_modifier

        return {
            "grind_size": self.config.plant.grind_size_setting,
            "collector_dosage": self.config.plant.collector_dosage,
            "frother_dosage": self.config.plant.frother_dosage,
            "ph_modifier": self.config.plant.ph_modifier
        }

    @tool
    def schedule_maintenance(self, equipment: str) -> dict:
        """Schedule a maintenance shutdown for crusher, mill, or both.

        Args:
            equipment: 'crusher', 'mill', or 'both'.

        Returns:
            Dictionary with confirmation and estimated downtime.
        """
        if self.config.phase != "operations":
            return {"error": "Can only schedule maintenance during operations phase."}

        if equipment not in ("crusher", "mill", "both"):
            return {"error": "Equipment must be 'crusher', 'mill', or 'both'."}

        # Check budget
        if equipment == "crusher":
            cost = 50.0
            crusher_downtime = 1
            mill_downtime = 0
        elif equipment == "mill":
            cost = 100.0
            crusher_downtime = 0
            mill_downtime = 2
        else:  # both
            cost = 150.0
            crusher_downtime = 1
            mill_downtime = 2

        if self.config.operating_budget < cost:
            return {"error": f"Insufficient operating budget. Need ${cost:.1f}k, have ${self.config.operating_budget:.1f}k."}

        # Check if already in maintenance
        if equipment in ("crusher", "both") and self.config.plant.crusher.is_in_maintenance:
            return {"error": "Crusher is already in maintenance."}
        if equipment in ("mill", "both") and self.config.plant.ball_mill.is_in_maintenance:
            return {"error": "Mill is already in maintenance."}

        # Apply maintenance
        self.config.operating_budget -= cost
        self.config.total_cost += cost
        self.config.plant.is_operational = False

        if equipment in ("crusher", "both"):
            self.config.plant.crusher.is_in_maintenance = True
            self.config.plant.crusher.maintenance_timer = crusher_downtime
            self.config.plant.crusher.wear_level = 0.0

        if equipment in ("mill", "both"):
            self.config.plant.ball_mill.is_in_maintenance = True
            self.config.plant.ball_mill.maintenance_timer = mill_downtime
            self.config.plant.ball_mill.wear_level = 0.0

        return {
            "equipment": equipment,
            "cost": cost,
            "crusher_downtime_periods": crusher_downtime,
            "mill_downtime_periods": mill_downtime,
            "operating_budget_remaining": round(self.config.operating_budget, 1)
        }

    @tool
    def sell_concentrate(self, fraction: float = 1.0) -> dict:
        """Sell all or a portion of concentrate inventory.

        Args:
            fraction: Fraction of inventory to sell (0-1), default 1.0.

        Returns:
            Dictionary with sale details.
        """
        if self.config.phase != "operations":
            return {"error": "Can only sell concentrate during operations phase."}

        if fraction <= 0 or fraction > 1:
            return {"error": "Fraction must be between 0 and 1."}

        inv = self.config.concentrate_inventory
        if inv.stockpiled_tonnes <= 0:
            return {"error": "No concentrate inventory to sell."}

        tonnes_to_sell = inv.stockpiled_tonnes * fraction
        grade = inv.stockpiled_grade
        contained_cu = tonnes_to_sell * grade  # tonnes of copper
        contained_cu_lbs = contained_cu * 2204.62  # convert tonnes to lbs

        price = self.config.market.copper_price
        tc = self.config.market.tc_charge
        rc = self.config.market.rc_charge

        gross_revenue = contained_cu_lbs * price / 1000.0  # in kUSD (price is USD/lb)
        tc_deduction = tonnes_to_sell * tc / 1000.0  # kUSD
        rc_deduction = (contained_cu_lbs * 22.046 * rc / 100) / 1000.0  # kUSD

        net_revenue = gross_revenue - tc_deduction - rc_deduction

        # Update state
        self.config.total_revenue += net_revenue

        # Update inventory
        remaining_tonnes = inv.stockpiled_tonnes - tonnes_to_sell
        if remaining_tonnes > 0 and fraction < 1.0:
            # Grade stays the same (homogeneous batch)
            pass
        else:
            remaining_tonnes = 0.0
            grade = 0.0

        inv.stockpiled_tonnes = remaining_tonnes
        if remaining_tonnes <= 0:
            inv.stockpiled_grade = 0.0

        return {
            "tonnes_sold": round(tonnes_to_sell, 1),
            "contained_copper_lbs": round(contained_cu_lbs, 1),
            "gross_revenue": round(gross_revenue, 2),
            "tc_deduction": round(tc_deduction, 2),
            "rc_deduction": round(rc_deduction, 2),
            "net_revenue": round(net_revenue, 2),
            "new_inventory": {
                "stockpiled_tonnes": round(inv.stockpiled_tonnes, 1),
                "stockpiled_grade": round(inv.stockpiled_grade, 3)
            }
        }

    @tool
    def monitor_tailings(self) -> dict:
        """Return detailed tailings pond and groundwater data.

        Returns:
            Dictionary with tailings pond and groundwater monitoring data.
        """
        if self.config.phase != "operations":
            return {"error": "Can only monitor tailings during operations phase."}

        if self.config.operating_budget < 5.0:
            return {"error": f"Insufficient operating budget. Need $5k, have ${self.config.operating_budget:.1f}k."}

        self.config.operating_budget -= 5.0
        self.config.total_cost += 5.0

        tp = self.config.tailings_pond
        em = self.config.environmental_monitor

        # Generate narrative
        narrative = []
        if tp.water_quality_pH >= 6.0:
            narrative.append("Pond water pH is within acceptable range (≥6.0).")
        elif tp.water_quality_pH >= 4.0:
            narrative.append("Pond water pH is moderately acidic (4.0-5.9). Monitoring recommended.")
        else:
            narrative.append("Pond water pH is critically low (<4.0). Immediate treatment required!")

        if tp.heavy_metal_concentration < 50:
            narrative.append("Heavy metal levels are low (<50 ppb).")
        elif tp.heavy_metal_concentration < 200:
            narrative.append("Heavy metal levels are elevated (50-200 ppb).")
        else:
            narrative.append("Heavy metal levels exceed safe limits (>200 ppb).")

        if tp.lining_integrity < 0.7:
            narrative.append(f"Lining integrity is degraded ({tp.lining_integrity:.2f}). Seepage risk elevated.")
        else:
            narrative.append(f"Lining integrity is acceptable ({tp.lining_integrity:.2f}).")

        if em.groundwater_pH < 6.0:
            narrative.append(f"Groundwater pH ({em.groundwater_pH:.1f}) indicates contamination from tailings seepage.")
        else:
            narrative.append(f"Groundwater pH ({em.groundwater_pH:.1f}) is within acceptable range.")

        return {
            "total_tailings_tonnes": round(tp.total_tailings_tonnes, 0),
            "sulfide_content": round(tp.sulfide_content, 4),
            "acid_generation_rate": round(tp.acid_generation_rate, 4),
            "water_quality_pH": round(tp.water_quality_pH, 2),
            "heavy_metal_concentration": round(tp.heavy_metal_concentration, 1),
            "seepage_rate": round(tp.seepage_rate, 4),
            "lining_integrity": round(tp.lining_integrity, 3),
            "groundwater_pH": round(em.groundwater_pH, 2),
            "groundwater_metals": round(em.groundwater_metals, 1),
            "environmental_score": round(self.config.environmental_score, 1),
            "regulatory_status": self.config.regulatory_status,
            "narrative": " ".join(narrative),
            "cost": 5.0,
            "operating_budget_remaining": round(self.config.operating_budget, 1)
        }

    @tool
    def treat_tailings(self, treatment_type: str) -> dict:
        """Apply environmental treatment to the tailings pond.

        Args:
            treatment_type: 'lime_dosing', 'liner_repair', or 'water_treatment'.

        Returns:
            Dictionary with before/after values and cost.
        """
        if self.config.phase != "operations":
            return {"error": "Can only treat tailings during operations phase."}

        if treatment_type not in ("lime_dosing", "liner_repair", "water_treatment"):
            return {"error": "Treatment type must be 'lime_dosing', 'liner_repair', or 'water_treatment'."}

        costs = {"lime_dosing": 20.0, "liner_repair": 50.0, "water_treatment": 30.0}
        cost = costs[treatment_type]

        if self.config.operating_budget < cost:
            return {"error": f"Insufficient operating budget. Need ${cost:.1f}k, have ${self.config.operating_budget:.1f}k."}

        self.config.operating_budget -= cost
        self.config.total_cost += cost

        tp = self.config.tailings_pond
        before = {
            "water_quality_pH": round(tp.water_quality_pH, 2),
            "heavy_metal_concentration": round(tp.heavy_metal_concentration, 1),
            "lining_integrity": round(tp.lining_integrity, 3),
            "total_tailings_tonnes": round(tp.total_tailings_tonnes, 0)
        }

        if treatment_type == "lime_dosing":
            ph_raise = self._uniform(0.5, 1.0)
            tp.water_quality_pH = min(8.0, tp.water_quality_pH + ph_raise)
        elif treatment_type == "liner_repair":
            tp.lining_integrity = 1.0
        elif treatment_type == "water_treatment":
            tp.heavy_metal_concentration *= 0.5
            tp.water_quality_pH = min(8.0, tp.water_quality_pH + 0.3)
            # Reduce tailings volume slightly (water removed)
            tp.total_tailings_tonnes *= 0.95

        after = {
            "water_quality_pH": round(tp.water_quality_pH, 2),
            "heavy_metal_concentration": round(tp.heavy_metal_concentration, 1),
            "lining_integrity": round(tp.lining_integrity, 3),
            "total_tailings_tonnes": round(tp.total_tailings_tonnes, 0)
        }

        return {
            "treatment_type": treatment_type,
            "cost": cost,
            "before": before,
            "after": after,
            "operating_budget_remaining": round(self.config.operating_budget, 1)
        }

    @tool
    def advance_period(self) -> dict:
        """Advance simulation by one month (period).

        Returns:
            Dictionary with period summary of all changes.
        """
        if self.config.phase != "operations":
            return {"error": "Can only advance period during operations phase."}

        if self.config.period >= 24:
            net_profit = self.config.total_revenue - self.config.total_cost
            return {
                "error": "Mine life complete. Final report:",
                "final_report": {
                    "periods_operated": self.config.period,
                    "total_revenue": round(self.config.total_revenue, 1),
                    "total_cost": round(self.config.total_cost, 1),
                    "net_profit": round(net_profit, 1),
                    "regulatory_status": self.config.regulatory_status,
                    "environmental_score": round(self.config.environmental_score, 1),
                    "cumulative_tonnes_mined": round(self.config.cumulative_tonnes_mined, 0),
                    "cumulative_tonnes_milled": round(self.config.cumulative_tonnes_milled, 0)
                }
            }

        self.config.period += 1
        period = self.config.period
        narrative = []

        # 1. Copper price fluctuation
        old_price = self.config.market.copper_price
        price, tc, rc = self._get_price_update(period, self.config.scenario_index)
        self.config.market.copper_price = price
        self.config.market.tc_charge = tc
        self.config.market.rc_charge = rc
        price_change = price - old_price
        if price_change > 0.05:
            narrative.append(f"Copper price rose to ${price:.2f}/lb (+${price_change:.2f}).")
        elif price_change < -0.05:
            narrative.append(f"Copper price fell to ${price:.2f}/lb (${price_change:.2f}).")
        else:
            narrative.append(f"Copper price stable at ${price:.2f}/lb.")
        narrative.append(f"TC/RC: ${tc:.1f}/t / {rc:.1f}¢/lb.")

        # 2. Tailings accumulation (if plant ran last period)
        if self.config.last_period_plant_ran:
            tailings_added = self.config.tailings_from_last_run
            sulfide_added = self.config.sulfide_added_last_run

            tp = self.config.tailings_pond
            tp.total_tailings_tonnes += tailings_added

            # Update sulfide content (weighted average)
            total = tp.total_tailings_tonnes
            if total > 0:
                old_sulfide = tp.sulfide_content * (total - tailings_added)
                new_sulfide = old_sulfide + tailings_added * sulfide_added
                tp.sulfide_content = new_sulfide / total

            # Compute acid generation rate
            if tp.sulfide_content > 0.3:
                tp.acid_generation_rate = tp.sulfide_content * 0.15
                if tp.water_quality_pH < 5.5:
                    tp.acid_generation_rate *= 1.5
                # Decrease pH
                ph_drop = tp.acid_generation_rate * 0.5
                tp.water_quality_pH = max(2.0, tp.water_quality_pH - ph_drop)

                # Heavy metals increase with acid generation
                tp.heavy_metal_concentration += tp.acid_generation_rate * 50

            narrative.append(f"Tailings deposited: {tailings_added:,.0f}t. "
                             f"Pond pH: {tp.water_quality_pH:.2f}, "
                             f"sulfide: {tp.sulfide_content:.1%}.")

            # Natural lining degradation
            if tp.water_quality_pH < 4.0:
                tp.lining_integrity = max(0.0, tp.lining_integrity - 0.10)
            else:
                tp.lining_integrity = max(0.0, tp.lining_integrity - 0.05)

            # Seepage
            tp.seepage_rate = 0.0
            if tp.lining_integrity < 0.7:
                tp.seepage_rate = (1.0 - tp.lining_integrity) * 0.08
                tp.seepage_rate = min(0.05, tp.seepage_rate)

                # Two-period delayed effect on groundwater
                if period > 2:
                    em = self.config.environmental_monitor
                    seepage_pH_effect = tp.seepage_rate * (7.0 - tp.water_quality_pH)
                    em.groundwater_pH = max(2.0, em.groundwater_pH - seepage_pH_effect)
                    em.groundwater_metals += tp.seepage_rate * tp.heavy_metal_concentration * 0.3

        # 3. Environmental score recalculation
        tp = self.config.tailings_pond
        em = self.config.environmental_monitor

        score = 100.0
        # pH penalty
        if tp.water_quality_pH < 4.0:
            score -= 30
        elif tp.water_quality_pH < 5.5:
            score -= 15
        elif tp.water_quality_pH < 6.5:
            score -= 5

        # Heavy metal penalty
        if tp.heavy_metal_concentration > 200:
            score -= 25
        elif tp.heavy_metal_concentration > 50:
            score -= 10

        # Lining penalty
        if tp.lining_integrity < 0.5:
            score -= 15
        elif tp.lining_integrity < 0.7:
            score -= 5

        # Groundwater penalty
        if em.groundwater_pH < 5.0:
            score -= 20
        elif em.groundwater_pH < 6.0:
            score -= 10

        if em.groundwater_metals > 200:
            score -= 20
        elif em.groundwater_metals > 50:
            score -= 10

        # Tailings volume penalty
        if tp.total_tailings_tonnes > 2_000_000:
            score -= 10
        elif tp.total_tailings_tonnes > 1_000_000:
            score -= 5

        self.config.environmental_score = max(0.0, min(100.0, score))

        # 4. Regulatory status escalation
        if self.config.environmental_score < 30:
            self.config.environmental_monitor.low_score_periods += 1
            if self.config.environmental_monitor.low_score_periods >= 3:
                if self.config.regulatory_status == "compliant":
                    self.config.regulatory_status = "warning"
                    narrative.append("REGULATORY: Status escalated to 'warning'. Environmental score below 30 for 3 periods.")
                elif self.config.regulatory_status == "warning":
                    self.config.regulatory_status = "fined"
                    self.config.environmental_monitor.regulatory_violations += 1
                    fine = 100.0
                    self.config.environmental_monitor.fines_accrued += fine
                    self.config.total_cost += fine
                    narrative.append(f"REGULATORY: Status escalated to 'fined'. Fine of ${fine:.0f}k imposed.")
                elif self.config.regulatory_status == "fined":
                    self.config.regulatory_status = "shutdown"
                    self.config.operating_budget = 0.0
                    self.config.plant.is_operational = False
                    narrative.append("REGULATORY: STATUS = SHUTDOWN. Plant operations halted.")
        else:
            self.config.environmental_monitor.low_score_periods = 0
            # Gradual recovery if previously penalized
            if self.config.regulatory_status == "fined" and self.config.environmental_score >= 50:
                self.config.regulatory_status = "compliant"
                narrative.append("REGULATORY: Status restored to 'compliant' after environmental improvement.")
            elif self.config.regulatory_status == "warning" and self.config.environmental_score >= 70:
                self.config.regulatory_status = "compliant"
                narrative.append("REGULATORY: Status restored to 'compliant'.")

        narrative.append(f"Environmental score: {self.config.environmental_score:.1f}/100. "
                         f"Status: {self.config.regulatory_status}.")

        # 5. Budget reset
        fine_penalty = self.config.environmental_monitor.fines_accrued * 0.5
        new_budget = 1000.0 - min(fine_penalty, 200.0)
        self.config.operating_budget = max(0.0, new_budget)
        narrative.append(f"Operating budget reset to ${self.config.operating_budget:.1f}k for period {period}.")

        # 6. Maintenance timer decrement
        crusher = self.config.plant.crusher
        mill = self.config.plant.ball_mill

        if crusher.is_in_maintenance:
            crusher.maintenance_timer -= 1
            if crusher.maintenance_timer <= 0:
                crusher.is_in_maintenance = False
                crusher.wear_level = 0.0
                narrative.append("Crusher maintenance completed.")
        else:
            # Not in maintenance, ensure wear_level tracking is right
            pass

        if mill.is_in_maintenance:
            mill.maintenance_timer -= 1
            if mill.maintenance_timer <= 0:
                mill.is_in_maintenance = False
                mill.wear_level = 0.0
                narrative.append("Mill maintenance completed.")

        # Check if plant can become operational again
        if not self.config.plant.is_operational and not crusher.is_in_maintenance and not mill.is_in_maintenance:
            if self.config.regulatory_status != "shutdown":
                self.config.plant.is_operational = True
                narrative.append("Processing plant is now operational.")

        # 7. Reset last_period tracking
        self.config.last_period_plant_ran = False
        self.config.tailings_from_last_run = 0.0
        self.config.sulfide_added_last_run = 0.0

        # Mining fleet cost adjustments
        utilization = 0.80 + self._rng() * 0.15
        self.config.mining_fleet.utilization_rate = min(1.0, max(0.6, utilization))
        cost_per_t = 3.0 + self._rng() * 2.0
        self.config.mining_fleet.cost_per_tonne = round(cost_per_t, 2)

        return {
            "period": period,
            "narrative": " ".join(narrative),
            "copper_price": self.config.market.copper_price,
            "tc_charge": self.config.market.tc_charge,
            "rc_charge": self.config.market.rc_charge,
            "environmental_score": round(self.config.environmental_score, 1),
            "regulatory_status": self.config.regulatory_status,
            "operating_budget": round(self.config.operating_budget, 1),
            "plant_operational": self.config.plant.is_operational
        }

    @tool
    def get_equipment_status(self) -> dict:
        """Return full equipment wear and maintenance status.

        Returns:
            Dictionary with crusher, mill, and mining fleet status.
        """
        crusher = self.config.plant.crusher
        mill = self.config.plant.ball_mill
        fleet = self.config.mining_fleet

        return {
            "crusher": {
                "wear_level": round(crusher.wear_level, 3),
                "is_in_maintenance": crusher.is_in_maintenance,
                "maintenance_timer": crusher.maintenance_timer,
                "max_throughput": crusher.max_throughput
            },
            "ball_mill": {
                "wear_level": round(mill.wear_level, 3),
                "is_in_maintenance": mill.is_in_maintenance,
                "maintenance_timer": mill.maintenance_timer,
                "max_throughput": mill.max_throughput
            },
            "mining_fleet": {
                "utilization_rate": round(fleet.utilization_rate, 2),
                "cost_per_tonne": fleet.cost_per_tonne
            }
        }

    @tool
    def get_financial_report(self) -> dict:
        """Return financial summary.

        Returns:
            Dictionary with revenue, costs, budget, and breakdown.
        """
        # Estimate cost breakdown (we don't track categories precisely, but approximate)
        total = self.config.total_cost
        exploration_spent = 500.0 - self.config.exploration_budget
        # Remaining costs are operations-related
        ops_costs = max(0, total - exploration_spent)

        return {
            "total_revenue": round(self.config.total_revenue, 1),
            "total_cost": round(self.config.total_cost, 1),
            "net_profit": round(self.config.total_revenue - self.config.total_cost, 1),
            "current_operating_budget": round(self.config.operating_budget, 1),
            "exploration_budget_remaining": round(self.config.exploration_budget, 1),
            "fines_accrued": round(self.config.environmental_monitor.fines_accrued, 1),
            "cost_breakdown": {
                "exploration": round(exploration_spent, 1),
                "operations": round(ops_costs, 1)
            },
            "cumulative_tonnes_mined": round(self.config.cumulative_tonnes_mined, 0),
            "cumulative_tonnes_milled": round(self.config.cumulative_tonnes_milled, 0)
        }

    @tool
    def record_note(self, note: str) -> dict:
        """Append a free-text note to the simulation log.

        Args:
            note: Text to record.

        Returns:
            Dictionary with confirmation.
        """
        self.config.notes.append(note)
        return {
            "note_recorded": True,
            "note_count": len(self.config.notes)
        }


TOOL_CLASS = MineralVein

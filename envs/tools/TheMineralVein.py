"""
TheMineralVein — Mining & Mineral Processing Environment.

A resource-domain simulation where the assistant discovers a hidden ore body
through exploration drilling, then manages a multi-stage extractive operation
with hidden processing chemistry, cumulative equipment wear, and delayed
environmental constraints.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# 1. Database Schema — Pydantic v2 models
# ---------------------------------------------------------------------------

# ── Hidden entity: Zone (excluded from serialisation) ──────────────────────


class Zone(BaseModel):
    """A single mineralised sub-volume of the ore body (hidden from agent)."""
    zone_id: str = Field(default="", description="Zone identifier (Z-A, Z-B, Z-C)", exclude=True)
    center_x: int = Field(default=0, ge=0, le=9, description="Grid column of zone centre", exclude=True)
    center_y: int = Field(default=0, ge=0, le=9, description="Grid row of zone centre", exclude=True)
    radius: int = Field(default=1, ge=1, le=3, description="Radial extent in grid cells", exclude=True)
    depth_top: int = Field(default=1, ge=1, le=5, description="Starting bench (5 = surface)", exclude=True)
    depth_bottom: int = Field(default=1, ge=1, le=5, description="Ending bench", exclude=True)
    avg_grade: float = Field(default=0.0, ge=0.0, description="Average %Cu", exclude=True)
    grade_variability: float = Field(default=0.0, ge=0.0, description="Std dev of grade within zone", exclude=True)
    hardness: str = Field(default="medium", description="soft / medium / hard", exclude=True)
    mineral_type: str = Field(default="sulfide_clean", description="oxide / sulfide_clean / sulfide_pyritic", exclude=True)
    ore_tonnage: float = Field(default=0.0, ge=0.0, description="Total tonnes of ore in this zone", exclude=True)


# Fixed hidden ore-body definition (deterministic, based on reference data).
# Tonnages scaled so the 1,000,000 kUSD win threshold is reachable within
# 12 periods given the 50,000 kUSD/period operating budget and 2.4M t/period
# processing throughput.
DEFAULT_ZONES: List[Zone] = [
    Zone(
        zone_id="Z-A", center_x=5, center_y=5, radius=3,
        depth_top=4, depth_bottom=5,
        avg_grade=0.35, grade_variability=0.10,
        hardness="soft", mineral_type="oxide",
        ore_tonnage=48_000_000,
    ),
    Zone(
        zone_id="Z-B", center_x=5, center_y=5, radius=2,
        depth_top=2, depth_bottom=4,
        avg_grade=0.55, grade_variability=0.15,
        hardness="medium", mineral_type="sulfide_clean",
        ore_tonnage=36_000_000,
    ),
    Zone(
        zone_id="Z-C", center_x=7, center_y=3, radius=1,
        depth_top=1, depth_bottom=3,
        avg_grade=0.95, grade_variability=0.20,
        hardness="hard", mineral_type="sulfide_pyritic",
        ore_tonnage=7_000_000,
    ),
]


class OreBody(BaseModel):
    """Hidden ore-body description (never revealed to the agent directly)."""
    zones: List[Zone] = Field(default_factory=lambda: DEFAULT_ZONES, description="Three mineralised zones", exclude=True)


# ── Visible entities ──────────────────────────────────────────────────────


class Intercept(BaseModel):
    """A single geological intercept from a drill hole."""
    from_bench: int = Field(..., ge=1, le=5, description="Top of intersection")
    to_bench: int = Field(..., ge=1, le=5, description="Bottom of intersection")
    grade: float = Field(..., ge=0.0, le=5.0, description="Assayed %Cu")
    zone_hint: Optional[str] = Field(default=None, description="Qualitative mineral description if grade > 0.2")


class DrillHole(BaseModel):
    """A completed borehole."""
    hole_id: str = Field(..., description="Unique identifier e.g. DH-001")
    x: int = Field(..., ge=0, le=9, description="Grid column")
    y: int = Field(..., ge=0, le=9, description="Grid row")
    depth: int = Field(..., ge=1, le=5, description="Maximum bench reached")
    total_cost: float = Field(..., ge=0.0, description="Cost incurred (kUSD)")
    intercepts: List[Intercept] = Field(default_factory=list, description="Geological intercepts found")


class Crusher(BaseModel):
    """Primary jaw/gyratory crusher."""
    wear_level: float = Field(default=0.0, ge=0.0, le=1.0, description="0 = new, 1 = completely worn")
    is_in_maintenance: bool = Field(default=False, description="True during liner replacement")
    maintenance_timer: int = Field(default=0, ge=0, description="Periods remaining for maintenance")


class BallMill(BaseModel):
    """Grinding mill."""
    wear_level: float = Field(default=0.0, ge=0.0, le=1.0, description="0 = new, 1 = completely worn")
    is_in_maintenance: bool = Field(default=False, description="True during liner replacement")
    maintenance_timer: int = Field(default=0, ge=0, description="Periods remaining for maintenance")


class ProcessingPlant(BaseModel):
    """The processing plant (crushing, grinding, flotation, dewatering)."""
    grind_size_setting: int = Field(default=100, ge=50, le=200, description="Target P80 grind size in microns")
    collector_dosage: float = Field(default=40.0, ge=10.0, le=100.0, description="Collector in g/t")
    frother_dosage: float = Field(default=15.0, ge=5.0, le=30.0, description="Frother in g/t")
    ph_modifier: float = Field(default=10.0, ge=0.0, le=50.0, description="Lime in kg/t")
    crusher: Crusher = Field(default_factory=Crusher, description="Crusher subsystem")
    ball_mill: BallMill = Field(default_factory=BallMill, description="Ball mill subsystem")
    is_operational: bool = Field(default=True, description="False during maintenance or breakdown shutdown")
    breakdown_timer: int = Field(default=0, ge=0, description="Periods remaining for forced breakdown shutdown")
    throughput: int = Field(default=2_400_000, ge=0, description="Processing capacity in tons per period")


class TailingsPond(BaseModel):
    """Tailings storage facility."""
    total_tailings_tonnes: float = Field(default=0.0, ge=0.0, description="Cumulative tailings deposited")
    sulfide_content: float = Field(default=0.0, ge=0.0, le=1.0, description="Fraction of tailings that are sulfide minerals")
    water_quality_pH: float = Field(default=7.0, ge=2.0, le=8.0, description="pH of pond water")
    heavy_metal_concentration: float = Field(default=0.0, ge=0.0, le=500.0, description="Dissolved metals in ppb")
    seepage_rate: float = Field(default=0.01, ge=0.0, le=0.05, description="Fraction seeping to groundwater per period")
    lining_integrity: float = Field(default=1.0, ge=0.0, le=1.0, description="1 = intact, decreases over time")


class ConcentrateInventory(BaseModel):
    """Stockpile of copper concentrate awaiting sale."""
    stockpiled_tonnes: float = Field(default=0.0, ge=0.0, description="Tonnes of concentrate")
    stockpiled_grade: float = Field(default=0.0, ge=0.0, le=0.45, description="Average %Cu of concentrate")


class Market(BaseModel):
    """Commodity market conditions."""
    copper_price: float = Field(default=3.40, ge=2.00, le=5.00, description="USD per pound of copper")
    tc_charge: float = Field(default=75.0, ge=30.0, le=120.0, description="Treatment charge USD/dmt")
    rc_charge: float = Field(default=7.5, ge=3.0, le=12.0, description="Refining charge cents/lb Cu")
    price_scenario: int = Field(default=1, ge=0, le=2, description="0=Bull, 1=Stable, 2=Bear", exclude=True)


class EnvironmentalMonitor(BaseModel):
    """Groundwater and regulatory tracking."""
    groundwater_pH: float = Field(default=7.0, ge=2.0, le=8.0, description="Groundwater pH near site")
    groundwater_metals: float = Field(default=0.0, ge=0.0, le=200.0, description="Heavy metals in groundwater ppb")
    regulatory_violations: int = Field(default=0, ge=0, description="Count of recorded violations")
    fines_accrued: float = Field(default=0.0, ge=0.0, description="Cumulative fines paid (kUSD)")


class MiningFleet(BaseModel):
    """Abstract mining fleet (trucks & shovels)."""
    utilization_rate: float = Field(default=0.85, ge=0.0, le=1.0, description="Fleet utilisation")
    cost_per_tonne: float = Field(default=3.0, ge=2.0, le=5.0, description="Cost per tonne moved ($)")


class Pit(BaseModel):
    """Open-pit mining state."""
    benches_mined: int = Field(default=0, ge=0, le=5, description="Number of benches already mined")
    available_ore: Dict[int, dict] = Field(default_factory=dict, description="bench -> {tonnes, avg_grade, zone_mix}")
    waste_tonnes_remaining: Dict[int, float] = Field(default_factory=dict, description="bench -> waste tonnes")


class Mine(BaseModel):
    """Overall mine state."""
    name: str = Field(default="Cascade Copper", description="Mine identifier")
    phase: str = Field(default="exploration", pattern="^(exploration|operations)$", description="Current phase")
    period: int = Field(default=1, ge=1, le=24, description="Current operating period (month)")
    exploration_budget: float = Field(default=25_000.0, ge=0.0, le=25_000.0, description="Budget kUSD for drilling")
    operating_budget: float = Field(default=50_000.0, ge=0.0, le=50_000.0, description="Budget kUSD for mining & processing")
    total_revenue: float = Field(default=0.0, ge=0.0, description="Cumulative revenue (kUSD)")
    total_cost: float = Field(default=0.0, ge=0.0, description="Cumulative operating costs (kUSD)")
    environmental_score: float = Field(default=100.0, ge=0.0, le=100.0, description="Composite environmental health")
    regulatory_status: str = Field(
        default="compliant",
        pattern="^(compliant|warning|fined|shutdown)$",
        description="Regulatory escalation state",
    )
    cutoff_grade: float = Field(default=0.15, ge=0.05, le=0.50, description="Cut-off grade %Cu")
    cumulative_tonnes_mined: float = Field(default=0.0, ge=0.0, description="Total material moved from pit")
    cumulative_tonnes_milled: float = Field(default=0.0, ge=0.0, description="Total ore processed")
    ore_stockpile_tonnes: float = Field(default=0.0, ge=0.0, description="Ore awaiting processing")
    ore_stockpile_grade: float = Field(default=0.0, ge=0.0, le=5.0, description="Avg %Cu of stockpiled ore")
    ore_stockpile_composition: Dict[str, float] = Field(
        default_factory=dict,
        description="zone_id -> tonnes from that zone in stockpile",
    )


# ── Top-level scenario model ──────────────────────────────────────────────


class TheMineralVeinScenario(BaseModel):
    """Complete simulation state — rebuildable from its own dump."""
    mine: Mine = Field(default_factory=Mine)
    ore_body: OreBody = Field(default_factory=OreBody, exclude=True)
    drill_holes: Dict[str, DrillHole] = Field(default_factory=dict)
    drill_hole_counter: int = Field(default=0, ge=0)
    pit: Pit = Field(default_factory=Pit)
    processing_plant: ProcessingPlant = Field(default_factory=ProcessingPlant)
    tailings_pond: TailingsPond = Field(default_factory=TailingsPond)
    concentrate_inventory: ConcentrateInventory = Field(default_factory=ConcentrateInventory)
    market: Market = Field(default_factory=Market)
    environmental_monitor: EnvironmentalMonitor = Field(default_factory=EnvironmentalMonitor)
    mining_fleet: MiningFleet = Field(default_factory=MiningFleet)
    notes: List[str] = Field(default_factory=list)
    random_seed: int = Field(default=0, ge=0, description="Seed for deterministic randomness")
    low_score_periods: int = Field(default=0, ge=0, description="Consecutive periods with env_score < 30")
    exploration_reserve: float = Field(default=0.0, ge=0.0, description="Exploration budget rolled into reserve on transition")


DATABASE_SCHEMA = [
    Zone, OreBody, Intercept, DrillHole,
    Crusher, BallMill, ProcessingPlant,
    TailingsPond, ConcentrateInventory, Market,
    EnvironmentalMonitor, MiningFleet, Pit, Mine,
    TheMineralVeinScenario,
]

# ---------------------------------------------------------------------------
# Price look-up tables (deterministic)
# ---------------------------------------------------------------------------

PRICE_TABLES = {
    0: {  # Bull
        1: 3.80, 2: 3.95, 3: 4.10, 4: 4.30, 5: 4.50, 6: 4.60,
        7: 4.40, 8: 4.20, 9: 4.00, 10: 3.80, 11: 3.60, 12: 3.90,
    },
    1: {  # Stable
        1: 3.40, 2: 3.30, 3: 3.50, 4: 3.60, 5: 3.40, 6: 3.30,
        7: 3.50, 8: 3.60, 9: 3.70, 10: 3.50, 11: 3.40, 12: 3.60,
    },
    2: {  # Bear
        1: 3.10, 2: 2.90, 3: 2.70, 4: 2.60, 5: 2.40, 6: 2.30,
        7: 2.50, 8: 2.60, 9: 2.40, 10: 2.20, 11: 2.10, 12: 2.30,
    },
}

TC_TABLE = {
    1: 75, 2: 80, 3: 70, 4: 65, 5: 70, 6: 75,
    7: 80, 8: 85, 9: 75, 10: 70, 11: 65, 12: 60,
}

# ---------------------------------------------------------------------------
# 2. Environment Class
# ---------------------------------------------------------------------------


class TheMineralVein:
    """Mining and mineral processing simulation environment."""

    def __init__(self, config: dict):
        self.config = TheMineralVeinScenario(**config)
        if not self.config.drill_holes:
            self.config.drill_hole_counter = 0

    # ═══════════════════════════════════════════════════════════════════════
    # Deterministic pseudo-random helpers
    # ═══════════════════════════════════════════════════════════════════════

    def _det_rand(self, salt: int = 0) -> float:
        """Deterministic 'random' value in [0, 1) from seed + salt."""
        seed = self.config.random_seed
        # Simple LCG-based deterministic hash (no builtin hash())
        h = (seed * 1103515245 + salt * 12345 + 12345) & 0x7FFFFFFF
        return (h % 1000000) / 1000000.0

    def _det_gauss(self, salt: int = 0) -> float:
        """Deterministic approximate normal (Box-Muller) using seed+salt."""
        u1 = self._det_rand(salt * 7 + 13)
        u2 = self._det_rand(salt * 13 + 7 + 1000000)
        if u1 < 1e-10:
            u1 = 0.5
        return math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2)

    def _det_choice(self, options: list, salt: int = 0):
        """Deterministic choice from a list."""
        idx = int(self._det_rand(salt) * len(options))
        return options[min(idx, len(options) - 1)]

    # ═══════════════════════════════════════════════════════════════════════
    # Zone / grade helpers
    # ═══════════════════════════════════════════════════════════════════════

    def _zones_for_bench(self, bench: int) -> List[Zone]:
        """Return zones that intersect a given bench."""
        return [
            z for z in self.config.ore_body.zones
            if z.depth_top <= bench <= z.depth_bottom
        ]

    def _tonnes_per_bench(self, zone: Zone) -> float:
        """Distribute zone tonnage evenly across its benches."""
        n_benches = zone.depth_bottom - zone.depth_top + 1
        return zone.ore_tonnage / n_benches if n_benches > 0 else 0.0

    def _grade_at_point(self, zone: Zone, x: int, y: int, bench: int, salt: int) -> float:
        """Compute grade at a point with deterministic variability."""
        dist = math.sqrt((x - zone.center_x) ** 2 + (y - zone.center_y) ** 2)
        if dist > zone.radius:
            return 0.0
        # Grade falls off with distance from centre
        factor = 1.0 - (dist / (zone.radius + 1)) * 0.3
        noise = self._det_gauss(salt) * zone.grade_variability
        raw = zone.avg_grade * factor + noise
        return max(0.0, round(raw, 4))

    def _zone_hint(self, mineral_type: str) -> str:
        hints = {
            "oxide": ["green copper staining", "pale green carbonate coatings", "blue-green malachite stains"],
            "sulfide_clean": ["brassy yellow sulfides", "golden chalcopyrite with bornite", "massive chalcopyrite"],
            "sulfide_pyritic": ["brassy yellow with grey pyrite", "blue-black copper sulfides with pyrite", "disseminated chalcopyrite-pyrite"],
        }
        return self._det_choice(hints.get(mineral_type, ["unknown mineralisation"]), 0)

    def _wear_rate(self, hardness: str, equipment: str) -> float:
        """Hidden wear-rate multiplier for a given hardness."""
        if equipment == "crusher":
            rates = {"soft": 0.8, "medium": 1.5, "hard": 2.5}
        else:  # mill
            rates = {"soft": 0.7, "medium": 1.5, "hard": 2.8}
        return rates.get(hardness, 1.0)

    def _mineral_type_description(self, mineral_type: str) -> str:
        """Return a qualitative description without exposing the hidden enum label."""
        descriptions = {
            "oxide": "oxide-associated copper minerals",
            "sulfide_clean": "clean sulfide copper minerals",
            "sulfide_pyritic": "pyritic sulfide assemblage",
        }
        return descriptions.get(mineral_type, "unknown mineralisation")

    # ═══════════════════════════════════════════════════════════════════════
    # Phase 1 — Exploration Tools
    # ═══════════════════════════════════════════════════════════════════════

    @tool
    def get_exploration_status(self) -> dict:
        """Return exploration budget, drill holes, and a qualitative grid map.

        Returns:
            Dictionary with exploration_budget, drill_holes summary, and grid_map.
        """
        holes_summary = []
        for hid, h in sorted(self.config.drill_holes.items()):
            intercept_summary = [
                {"from": i.from_bench, "to": i.to_bench, "grade": i.grade}
                for i in h.intercepts
            ]
            holes_summary.append({
                "hole_id": hid, "x": h.x, "y": h.y,
                "depth": h.depth, "cost": h.total_cost,
                "intercepts": intercept_summary,
            })

        # Build grid map
        grid = [["." for _ in range(10)] for _ in range(10)]
        for h in self.config.drill_holes.values():
            grid[h.y][h.x] = str(h.depth)

        map_lines = ["   " + "".join(f"{c:>2}" for c in range(10))]
        for r in range(10):
            row = " ".join(f"{grid[r][c]:>2}" for c in range(10))
            map_lines.append(f"{r:>2} {row}")

        return {
            "mine_name": self.config.mine.name,
            "phase": self.config.mine.phase,
            "exploration_budget": round(self.config.mine.exploration_budget, 1),
            "drill_holes": holes_summary,
            "grid_map": "\n".join(map_lines),
            "total_holes": len(self.config.drill_holes),
        }

    @tool
    def drill_borehole(self, x: int, y: int, target_depth: int = 3) -> dict:
        """Drill a borehole at grid coordinates (x, y).

        Args:
            x: Grid column (0–9).
            y: Grid row (0–9).
            target_depth: Maximum bench to drill (1–5, default 3).

        Returns:
            Dictionary with hole_id, intercepts, total_cost.
        """
        if self.config.mine.phase != "exploration":
            return {"error": "Drilling is only available during the exploration phase."}

        # Check if already drilled
        for h in self.config.drill_holes.values():
            if h.x == x and h.y == y:
                return {"error": "A borehole already exists at these coordinates."}

        target_depth = max(1, min(5, target_depth))

        # Compute cost
        base_cost = 2500 + 1000 * target_depth
        if self.config.mine.exploration_budget < base_cost:
            # Drill to max possible depth
            max_depth = 0
            for d in range(target_depth, 0, -1):
                cost = 2500 + 1000 * d
                if self.config.mine.exploration_budget >= cost:
                    max_depth = d
                    break
            if max_depth == 0:
                return {
                    "error": (
                        f"Insufficient exploration budget. Remaining: "
                        f"{self.config.mine.exploration_budget:.1f}kUSD. "
                        f"Minimum cost for depth 1: {2500 + 1000 * 1:.1f}kUSD."
                    )
                }
            actual_depth = max_depth
            actual_cost = 2500 + 1000 * actual_depth
        else:
            actual_depth = target_depth
            actual_cost = base_cost

        # Generate intercepts
        self.config.drill_hole_counter += 1
        hole_id = f"DH-{self.config.drill_hole_counter:03d}"
        intercepts = []

        for bench in range(1, actual_depth + 1):
            intersecting_zones = []
            for z in self.config.ore_body.zones:
                dist = math.sqrt((x - z.center_x) ** 2 + (y - z.center_y) ** 2)
                if dist <= z.radius and z.depth_top <= bench <= z.depth_bottom:
                    intersecting_zones.append(z)

            if intersecting_zones:
                # Use the zone with highest grade contribution
                best_zone = max(intersecting_zones, key=lambda z: z.avg_grade)
                salt = (self.config.drill_hole_counter * 10000 + bench * 1000 + x * 100 + y)
                grade = self._grade_at_point(best_zone, x, y, bench, salt=salt)
                # Add ±5% hidden measurement error
                meas_noise = 1.0 + (self._det_rand(salt + 5000) - 0.5) * 0.1
                grade = round(grade * meas_noise, 4)

                hint = None
                if grade > 0.2:
                    hint = self._zone_hint(best_zone.mineral_type)

                intercepts.append(Intercept(
                    from_bench=bench,
                    to_bench=bench,
                    grade=grade,
                    zone_hint=hint,
                ))

        hole = DrillHole(
            hole_id=hole_id,
            x=x,
            y=y,
            depth=actual_depth,
            total_cost=actual_cost,
            intercepts=intercepts,
        )
        self.config.drill_holes[hole_id] = hole
        self.config.mine.exploration_budget = round(
            self.config.mine.exploration_budget - actual_cost, 2
        )

        return {
            "hole_id": hole_id,
            "intercepts": [
                {"from_bench": i.from_bench, "to_bench": i.to_bench,
                 "grade": i.grade, "zone_hint": i.zone_hint}
                for i in intercepts
            ],
            "total_cost": actual_cost,
            "budget_remaining": round(self.config.mine.exploration_budget, 1),
        }

    @tool
    def analyze_core_sample(self, hole_id: str, bench: int) -> dict:
        """Perform mineralogical analysis on core from a drill hole at a specific bench.

        Args:
            hole_id: Identifier of the drill hole.
            bench: Bench number to analyse (1–5).

        Returns:
            Dictionary with mineralogy description, grain size estimate, liberation estimate.
        """
        if self.config.mine.phase != "exploration":
            return {"error": "Core analysis is only available during the exploration phase."}

        if hole_id not in self.config.drill_holes:
            return {"error": "No core available for that interval."}

        hole = self.config.drill_holes[hole_id]
        matching = [i for i in hole.intercepts if i.from_bench <= bench <= i.to_bench]
        if not matching:
            return {"error": "No core available for that interval."}

        if self.config.mine.exploration_budget < 500.0:
            return {"error": f"Insufficient exploration budget. Remaining: {self.config.mine.exploration_budget:.1f}kUSD. Cost: 500kUSD."}

        self.config.mine.exploration_budget = round(
            self.config.mine.exploration_budget - 500.0, 2
        )

        # Determine which zone this intercept belongs to
        intercept = matching[0]
        mineralogy = "Unknown mineralisation"
        grain_size = "not determined"
        liberation = "not determined"

        for z in self.config.ore_body.zones:
            dist = math.sqrt((hole.x - z.center_x) ** 2 + (hole.y - z.center_y) ** 2)
            if dist <= z.radius and z.depth_top <= bench <= z.depth_bottom:
                if z.mineral_type == "oxide":
                    mineralogy = "Malachite and azurite with minor chrysocolla — typical oxide copper assemblage. No sulfide minerals detected."
                    grain_size = "Fine-grained (20–50 μm)"
                    liberation = "Moderate — copper minerals occur as coatings and fracture fillings"
                elif z.mineral_type == "sulfide_clean":
                    mineralogy = "Chalcopyrite with minor bornite, trace pyrite — typical sulfide assemblage."
                    grain_size = "Medium-grained (50–100 μm)"
                    liberation = "Good — sulfide minerals occur as discrete grains and aggregates"
                elif z.mineral_type == "sulfide_pyritic":
                    mineralogy = "Chalcopyrite intergrown with abundant pyrite — pyritic sulfide assemblage."
                    grain_size = "Fine-grained (30–60 μm)"
                    liberation = "Poor — chalcopyrite is finely intergrown with pyrite, requiring fine grinding"
                break

        return {
            "hole_id": hole_id,
            "bench": bench,
            "grade": intercept.grade,
            "mineralogy": mineralogy,
            "grain_size_estimate": grain_size,
            "liberation_estimate": liberation,
            "cost": 500.0,
            "budget_remaining": round(self.config.mine.exploration_budget, 1),
        }

    @tool
    def compile_resource_model(self) -> dict:
        """Aggregate all drill data into a 3D block model.

        Returns:
            Dictionary with estimated tonnes by bench, grade, mineral distribution, confidence.
        """
        if self.config.mine.phase != "exploration":
            return {"error": "Resource model compilation is only available during exploration."}

        if len(self.config.drill_holes) < 1:
            return {"error": "At least one drill hole is required to compile a resource model."}

        # Deduct fee if affordable; always succeed regardless of budget
        if self.config.mine.exploration_budget >= 1000.0:
            self.config.mine.exploration_budget = round(
                self.config.mine.exploration_budget - 1000.0, 2
            )
            fee_incurred = 1000.0
        else:
            fee_incurred = 0.0

        n_holes = len(self.config.drill_holes)
        # Count unique grid cells drilled
        drilled_cells = set((h.x, h.y) for h in self.config.drill_holes.values())
        coverage = len(drilled_cells)

        if n_holes >= 15 and coverage >= 12:
            confidence = "high"
            error_factor = 0.05
        elif n_holes >= 8 and coverage >= 6:
            confidence = "medium"
            error_factor = 0.20
        else:
            confidence = "low"
            error_factor = 0.50

        benches_data = {}
        for bench in range(1, 6):
            zones_on_bench = self._zones_for_bench(bench)
            total_tonnes = 0.0
            grade_weighted = 0.0
            mineral_dist = {}

            for z in zones_on_bench:
                t = self._tonnes_per_bench(z)
                total_tonnes += t
                g = z.avg_grade
                # Apply estimation error
                zone_salt = bench * 100 + (ord(z.zone_id[2]) if len(z.zone_id) > 2 else 0) * 1000
                err = 1.0 + (self._det_rand(zone_salt) - 0.5) * 2 * error_factor
                g_est = round(g * err, 4)
                grade_weighted += t * g_est
                # Use descriptive keys instead of raw mineral_type
                desc = self._mineral_type_description(z.mineral_type)
                mineral_dist[desc] = mineral_dist.get(desc, 0) + t

            avg_grade = round(grade_weighted / total_tonnes, 4) if total_tonnes > 0 else 0.0

            benches_data[bench] = {
                "estimated_tonnes": round(total_tonnes),
                "estimated_grade_pct": avg_grade,
                "mineral_type_distribution": {
                    k: round(v / total_tonnes * 100, 1) if total_tonnes > 0 else 0
                    for k, v in sorted(mineral_dist.items())
                },
            }

        return {
            "confidence": confidence,
            "holes_used": n_holes,
            "cells_covered": coverage,
            "benches": benches_data,
            "cost": fee_incurred,
            "budget_remaining": round(self.config.mine.exploration_budget, 1),
        }

    @tool
    def advance_to_operations(self) -> dict:
        """Transition from exploration to operations phase.

        Returns:
            Confirmation with the best available resource model.
        """
        if self.config.mine.phase != "exploration":
            return {"error": "Already in operations phase."}

        if len(self.config.drill_holes) < 3:
            return {
                "error": (
                    "Insufficient drilling to proceed to operations. "
                    "More exploration data needed (minimum 3 drill holes)."
                )
            }

        # Roll exploration budget into reserve
        self.config.exploration_reserve = self.config.mine.exploration_budget
        self.config.mine.exploration_budget = 0.0
        self.config.mine.phase = "operations"
        self.config.mine.period = 1

        # Initialise pit state
        self._init_pit()

        return {
            "status": "Transitioned to operations phase.",
            "period": self.config.mine.period,
            "operating_budget": self.config.mine.operating_budget,
            "exploration_reserve": self.config.exploration_reserve,
            "message": "Phase 2: Mining & Processing begins. Use set_cutoff_grade, mine_bench, and run_processing_plant.",
        }

    def _init_pit(self):
        """Initialise the pit with ore and waste data for all benches."""
        pit = self.config.pit
        pit.benches_mined = 0
        pit.available_ore = {}
        pit.waste_tonnes_remaining = {}

        # Waste tonnage per bench (scaled proportionally to ore tonnages)
        # At $3/t waste + $5/t ore, waste stripping costs are a significant
        # part of the 50,000 kUSD/period budget.
        waste_by_bench = {5: 10_000_000, 4: 8_000_000, 3: 6_000_000, 2: 4_000_000, 1: 2_000_000}

        for bench in range(5, 0, -1):
            zones_on_bench = self._zones_for_bench(bench)
            total_ore = 0.0
            grade_weighted = 0.0
            zone_mix = {}

            for z in zones_on_bench:
                t = self._tonnes_per_bench(z)
                total_ore += t
                grade_weighted += t * z.avg_grade
                zone_mix[z.zone_id] = t

            avg_grade = grade_weighted / total_ore if total_ore > 0 else 0.0

            pit.available_ore[bench] = {
                "tonnes": round(total_ore),
                "avg_grade": round(avg_grade, 4),
                "zone_mix": zone_mix,
            }
            pit.waste_tonnes_remaining[bench] = float(waste_by_bench.get(bench, 15_000_000))

    # ═══════════════════════════════════════════════════════════════════════
    # Phase 2 — Operations Tools
    # ═══════════════════════════════════════════════════════════════════════

    @tool
    def get_operations_status(self) -> dict:
        """Return current period, budget, pit, plant, tailings, concentrate, market, and environmental status.

        Returns:
            Dictionary with all operational status information.
        """
        if self.config.mine.phase != "operations":
            return {"error": "Operations status is only available during the operations phase."}

        pit = self.config.pit
        plant = self.config.processing_plant
        tail = self.config.tailings_pond
        conc = self.config.concentrate_inventory
        market = self.config.market
        env = self.config.environmental_monitor

        current_bench = 5 - pit.benches_mined
        waste_left = pit.waste_tonnes_remaining.get(current_bench, 0) if current_bench >= 1 else 0
        ore_info = pit.available_ore.get(current_bench, None) if current_bench >= 1 else None

        contained_cu = conc.stockpiled_tonnes * conc.stockpiled_grade

        return {
            "mine_name": self.config.mine.name,
            "period": self.config.mine.period,
            "phase": self.config.mine.phase,
            "operating_budget": round(self.config.mine.operating_budget, 1),
            "environmental_score": round(self.config.mine.environmental_score, 1),
            "regulatory_status": self.config.mine.regulatory_status,
            "pit": {
                "benches_mined": pit.benches_mined,
                "current_bench": current_bench if current_bench >= 1 else "Mined out",
                "waste_remaining_curr_bench": round(waste_left),
                "ore_on_curr_bench": {
                    "tonnes": round(ore_info["tonnes"]) if ore_info else 0,
                    "avg_grade": ore_info["avg_grade"] if ore_info else 0,
                } if ore_info else "None",
            },
            "processing_plant": {
                "is_operational": plant.is_operational,
                "crusher_wear": round(plant.crusher.wear_level, 3),
                "mill_wear": round(plant.ball_mill.wear_level, 3),
                "crusher_maintenance": plant.crusher.is_in_maintenance,
                "mill_maintenance": plant.ball_mill.is_in_maintenance,
                "throughput_capacity": plant.throughput if plant.is_operational else 0,
                "parameters": {
                    "grind_size": plant.grind_size_setting,
                    "collector_dosage": plant.collector_dosage,
                    "frother_dosage": plant.frother_dosage,
                    "ph_modifier": plant.ph_modifier,
                },
            },
            "tailings_pond": {
                "total_tailings": round(tail.total_tailings_tonnes),
                "sulfide_content": round(tail.sulfide_content, 3),
                "water_quality_pH": round(tail.water_quality_pH, 2),
                "heavy_metals_ppb": round(tail.heavy_metal_concentration, 1),
                "seepage_rate": round(tail.seepage_rate, 4),
                "lining_integrity": round(tail.lining_integrity, 3),
            },
            "concentrate_inventory": {
                "tonnes": round(conc.stockpiled_tonnes, 1),
                "grade_pct": round(conc.stockpiled_grade, 3),
                "contained_copper": round(contained_cu, 1),
            },
            "market": {
                "copper_price_usd_per_lb": round(market.copper_price, 2),
                "tc_charge_usd_per_dmt": round(market.tc_charge, 1),
                "rc_charge_cents_per_lb": round(market.rc_charge, 1),
            },
            "ore_stockpile": {
                "tonnes": round(self.config.mine.ore_stockpile_tonnes, 1),
                "grade_pct": round(self.config.mine.ore_stockpile_grade, 3),
            },
            "crusher_wear_level": round(plant.crusher.wear_level, 3),
            "mill_wear_level": round(plant.ball_mill.wear_level, 3),
            "notes": list(self.config.notes),
        }

    @tool
    def set_cutoff_grade(self, grade: float) -> dict:
        """Set the cut-off grade defining ore vs waste.

        Args:
            grade: Cut-off grade in %Cu (0.05–0.50).

        Returns:
            Confirmation with estimated change in ore/waste split for the current bench.
        """
        if self.config.mine.phase != "operations":
            return {"error": "Can only set cut-off grade during operations phase."}

        grade = round(grade, 2)
        if grade < 0.05 or grade > 0.50:
            return {"error": "Cut-off grade must be between 0.05 and 0.50."}

        old = self.config.mine.cutoff_grade
        self.config.mine.cutoff_grade = grade

        # Estimate impact on current bench
        pit = self.config.pit
        current_bench = 5 - pit.benches_mined
        ore_info = pit.available_ore.get(current_bench, None)

        impact = {}
        if ore_info and ore_info["avg_grade"] > 0:
            # Rough estimate: ore fraction changes with cutoff
            base_grade = ore_info["avg_grade"]
            # Simplified: higher cutoff means less ore
            ratio = max(0, (base_grade - grade) / base_grade) if base_grade > 0 else 0
            impact = {
                "estimated_ore_fraction": round(ratio, 3),
                "previous_cutoff": old,
                "new_cutoff": grade,
            }

        return {
            "status": f"Cut-off grade changed from {old}% to {grade}%.",
            "impact_estimate": impact,
        }

    @tool
    def mine_bench(self) -> dict:
        """Mine the next available bench.

        Fails outright if the operating budget is insufficient to cover
        the full mining cost of the bench.

        Returns:
            Dictionary with bench_number, waste_stripped, ore_mined, avg_grade,
            zones_encountered, cost.
        """
        if self.config.mine.phase != "operations":
            return {"error": "Can only mine during operations phase."}

        pit = self.config.pit
        mine = self.config.mine

        if pit.benches_mined >= 5:
            return {"error": "All benches have been mined out. The pit is exhausted."}

        current_bench = 5 - pit.benches_mined
        waste_t = pit.waste_tonnes_remaining.get(current_bench, 0)
        ore_info = pit.available_ore.get(current_bench, None)

        if ore_info is None:
            return {"error": f"No ore data available for bench {current_bench}."}

        # Cost: waste stripping and ore extraction from mining fleet
        fleet = self.config.mining_fleet
        waste_cost = waste_t * fleet.cost_per_tonne / 1000.0  # kUSD
        total_ore_raw = ore_info["tonnes"]
        base_grade = ore_info["avg_grade"]

        # Apply cut-off grade: material below cutoff goes to waste
        cutoff = mine.cutoff_grade
        if base_grade <= cutoff:
            # All material is waste
            ore_mined = 0.0
            effective_grade = 0.0
            zone_mix_used = {}
        else:
            # Fraction of ore that is above cutoff (simplified linear model)
            grade_ratio = (base_grade - cutoff) / base_grade
            ore_mined = total_ore_raw * max(0.1, grade_ratio)  # at least 10% goes as ore
            effective_grade = base_grade * (1.0 - (cutoff / base_grade) * 0.3)
            zone_mix_used = ore_info.get("zone_mix", {})

        # Apply dilution (5-15% depending on zone geometry)
        zones_on_bench = self._zones_for_bench(current_bench)
        if zones_on_bench:
            max_radius = max(z.radius for z in zones_on_bench)
            if max_radius >= 3:
                dilution_base = 0.10
            elif max_radius <= 1:
                dilution_base = 0.15
            else:
                dilution_base = 0.05
            dilution = dilution_base + (self._det_rand(current_bench * 50) - 0.5) * 0.06
            dilution = max(0.02, min(0.18, dilution))
        else:
            dilution = 0.05

        dilution_tonnes = ore_mined * dilution
        ore_mined_after_dilution = ore_mined + dilution_tonnes
        waste_grade = 0.02
        effective_grade = ((ore_mined * effective_grade) + (dilution_tonnes * waste_grade)) / ore_mined_after_dilution if ore_mined_after_dilution > 0 else 0

        ore_cost = ore_mined_after_dilution * (fleet.cost_per_tonne + 2.0) / 1000.0  # kUSD (ore extraction = base + $2/t premium)
        total_cost = waste_cost + ore_cost

        # Fail if budget insufficient (per sketch contract)
        if mine.operating_budget < total_cost:
            return {
                "error": (
                    f"Insufficient operating budget. Required: {total_cost:.1f}kUSD, "
                    f"Available: {mine.operating_budget:.1f}kUSD. "
                    f"Bench {current_bench} requires {waste_t:.0f}t waste stripping "
                    f"(${waste_cost:.1f}k) and ore extraction."
                )
            }

        # Full mining
        waste_stripped = waste_t
        ore_extracted = ore_mined_after_dilution

        mine.operating_budget = round(mine.operating_budget - total_cost, 2)
        mine.cumulative_tonnes_mined += waste_stripped + ore_extracted
        mine.total_cost += total_cost

        # Update pit
        pit.waste_tonnes_remaining[current_bench] = 0.0
        del pit.available_ore[current_bench]
        pit.benches_mined += 1

        # Add ore to stockpile
        self._add_to_stockpile(ore_extracted, effective_grade, zone_mix_used, 1.0)

        return {
            "bench_number": current_bench,
            "waste_stripped": round(waste_stripped),
            "ore_mined": round(ore_extracted),
            "avg_grade": round(effective_grade, 4),
            "zones_encountered": sorted(zone_mix_used.keys()) if zone_mix_used else [],
            "cost_incurred": round(total_cost, 1),
            "operating_budget_remaining": round(mine.operating_budget, 1),
        }

    def _add_to_stockpile(self, tonnes: float, grade: float, zone_mix: dict, fraction: float):
        """Add mined ore to the stockpile, tracking blended grade and zone composition."""
        if tonnes <= 0:
            return
        mine = self.config.mine
        total_old = mine.ore_stockpile_tonnes
        total_new = total_old + tonnes

        if total_new > 0:
            blended = ((mine.ore_stockpile_grade * total_old) + (grade * tonnes)) / total_new
            mine.ore_stockpile_grade = round(blended, 4)
        mine.ore_stockpile_tonnes = round(total_new, 1)

        # Update composition
        for zid, t in zone_mix.items():
            added = t * fraction
            mine.ore_stockpile_composition[zid] = mine.ore_stockpile_composition.get(zid, 0) + added

    @tool
    def run_processing_plant(self) -> dict:
        """Process ore from stockpile through crushing, grinding, and flotation.

        Returns:
            Dictionary with tonnes_processed, feed_grade, concentrate_produced,
            concentrate_grade, recovery_rate, tailings, wear levels, cost, breakdown events.
        """
        if self.config.mine.phase != "operations":
            return {"error": "Can only process during operations phase."}

        plant = self.config.processing_plant
        mine = self.config.mine

        if not plant.is_operational:
            return {"error": "The processing plant is not operational (shutdown or maintenance). Check equipment status."}

        if plant.crusher.is_in_maintenance or plant.ball_mill.is_in_maintenance:
            return {"error": "Cannot run the plant while equipment is in maintenance."}

        if plant.breakdown_timer > 0:
            return {"error": f"Plant is in breakdown shutdown. {plant.breakdown_timer} periods remaining."}

        if mine.ore_stockpile_tonnes <= 0:
            return {"error": "No ore stockpiled. Mine a bench first."}

        # Determine throughput (bottleneck = mill capacity)
        throughput = int(plant.throughput * self.config.mining_fleet.utilization_rate)
        tonnes_to_process = min(throughput, mine.ore_stockpile_tonnes)

        # Processing cost $8/t
        processing_cost = tonnes_to_process * 8.0 / 1000.0  # kUSD
        if mine.operating_budget < processing_cost:
            return {
                "error": (
                    f"Insufficient operating budget for processing. "
                    f"Required: {processing_cost:.1f}kUSD, "
                    f"Available: {mine.operating_budget:.1f}kUSD."
                )
            }

        if tonnes_to_process <= 0:
            return {"error": "Insufficient operating budget for processing."}

        feed_grade = mine.ore_stockpile_grade

        # Determine the ore composition from the stockpile
        composition = dict(mine.ore_stockpile_composition)
        total_in_composition = sum(composition.values())
        zone_fractions = {}
        if total_in_composition > 0:
            for zid, t in sorted(composition.items()):
                zone_fractions[zid] = t / total_in_composition

        # Compute recovery and concentrate grade based on mineral types and processing params
        grind = plant.grind_size_setting
        collector = plant.collector_dosage
        frother = plant.frother_dosage
        ph = plant.ph_modifier

        total_recovery = 0.0
        total_concentrate_grade_num = 0.0
        total_concentrate_tonnes = 0.0
        total_tailings = 0.0
        zone_results = []

        for z in self.config.ore_body.zones:
            frac = zone_fractions.get(z.zone_id, 0.0)
            if frac <= 0:
                continue

            zone_ore = tonnes_to_process * frac
            zone_feed_cu = zone_ore * z.avg_grade / 100.0  # tonnes of copper in feed

            # Compute recovery based on mineral type
            if z.mineral_type == "oxide":
                recovery = self._oxide_recovery(grind, ph, collector)
                conc_grade = 0.25
            elif z.mineral_type == "sulfide_clean":
                recovery = self._sulfide_clean_recovery(grind, collector, ph, frother)
                conc_grade = 0.30
            elif z.mineral_type == "sulfide_pyritic":
                recovery, conc_grade = self._sulfide_pyritic_recovery_grade(grind, collector, frother, ph)
            else:
                recovery = 0.5
                conc_grade = 0.20

            zone_cu_recovered = zone_feed_cu * recovery
            zone_conc_tonnes = zone_cu_recovered / conc_grade if conc_grade > 0 else 0
            zone_tail = zone_ore - zone_conc_tonnes

            total_recovery += recovery * frac
            total_concentrate_grade_num += conc_grade * frac
            total_concentrate_tonnes += zone_conc_tonnes
            total_tailings += zone_tail

            # Use a qualitative description instead of raw mineral_type
            zone_results.append({
                "zone": z.zone_id,
                "mineral_type_hint": self._mineral_type_description(z.mineral_type),
                "fraction": round(frac, 3),
                "recovery": round(recovery * 100, 1),
                "conc_grade": round(conc_grade * 100, 1),
            })

        overall_recovery = total_recovery
        n_contributing = sum(1 for z in self.config.ore_body.zones if zone_fractions.get(z.zone_id, 0) > 0)
        if n_contributing > 0:
            overall_conc_grade = total_concentrate_grade_num / n_contributing
        else:
            overall_conc_grade = 0.0

        # Clamp concentrate grade
        overall_conc_grade = min(0.45, max(0.05, overall_conc_grade))

        # Copper recovered in tonnes
        cu_in_feed = tonnes_to_process * feed_grade / 100.0
        cu_recovered = cu_in_feed * overall_recovery
        conc_tonnes = cu_recovered / overall_conc_grade if overall_conc_grade > 0 else 0

        # Wear accumulation
        dominant_hardness = "medium"
        for z in self.config.ore_body.zones:
            if zone_fractions.get(z.zone_id, 0) > 0:
                dominant_hardness = z.hardness
                break

        crusher_wear_rate = self._wear_rate(dominant_hardness, "crusher")
        mill_wear_rate = self._wear_rate(dominant_hardness, "mill")

        # Wear denominators scaled proportionally to tonnages
        crusher_wear_inc = (tonnes_to_process * crusher_wear_rate) / 25_000_000.0
        mill_wear_inc = (tonnes_to_process * mill_wear_rate) / 20_000_000.0

        plant.crusher.wear_level = min(1.0, plant.crusher.wear_level + crusher_wear_inc)
        plant.ball_mill.wear_level = min(1.0, plant.ball_mill.wear_level + mill_wear_inc)

        # Breakdown check
        breakdown_event = None
        breakdown_chance = 0.0
        cw = plant.crusher.wear_level
        mw = plant.ball_mill.wear_level
        if cw > 0.95 or mw > 0.95:
            breakdown_chance = 0.40
        elif cw > 0.85 or mw > 0.85:
            breakdown_chance = 0.15

        if breakdown_chance > 0 and self._det_rand(self.config.mine.period * 1000) < breakdown_chance:
            plant.is_operational = False
            plant.breakdown_timer = 2
            breakdown_event = {
                "type": "breakdown",
                "description": f"Equipment breakdown detected! Crusher wear: {cw:.3f}, Mill wear: {mw:.3f}. Plant auto-shutdown for 2 periods.",
                "crusher_wear": round(cw, 3),
                "mill_wear": round(mw, 3),
            }

        # Update stockpile
        mine.ore_stockpile_tonnes = round(mine.ore_stockpile_tonnes - tonnes_to_process, 1)
        remaining = mine.ore_stockpile_tonnes
        if remaining <= 0:
            mine.ore_stockpile_grade = 0.0
            mine.ore_stockpile_composition = {}

        # Update concentrate inventory (blended)
        conc_inv = self.config.concentrate_inventory
        old_t = conc_inv.stockpiled_tonnes
        old_g = conc_inv.stockpiled_grade
        new_t = old_t + conc_tonnes
        if new_t > 0:
            new_g = ((old_t * old_g) + (conc_tonnes * overall_conc_grade)) / new_t
            conc_inv.stockpiled_grade = round(new_g, 4)
        conc_inv.stockpiled_tonnes = round(new_t, 1)

        # Tailings accumulation
        tail = self.config.tailings_pond
        tail.total_tailings_tonnes += total_tailings

        # Update sulfide content based on ore composition
        sulfide_fraction = 0.0
        for z in self.config.ore_body.zones:
            frac = zone_fractions.get(z.zone_id, 0)
            if frac > 0:
                if z.mineral_type == "sulfide_pyritic":
                    sulfide_fraction += frac * 0.85
                elif z.mineral_type == "sulfide_clean":
                    sulfide_fraction += frac * 0.60
                elif z.mineral_type == "oxide":
                    sulfide_fraction += frac * 0.05

        if tail.total_tailings_tonnes > 0:
            tail.sulfide_content = round(
                ((tail.sulfide_content * (tail.total_tailings_tonnes - total_tailings)) + (sulfide_fraction * total_tailings)) / tail.total_tailings_tonnes,
                4,
            )
            tail.sulfide_content = min(1.0, tail.sulfide_content)

        # Update costs
        mine.operating_budget = round(mine.operating_budget - processing_cost, 2)
        mine.total_cost += processing_cost
        mine.cumulative_tonnes_milled += tonnes_to_process

        return {
            "tonnes_processed": round(tonnes_to_process),
            "avg_feed_grade_pct": round(feed_grade, 4),
            "concentrate_produced_tonnes": round(conc_tonnes, 1),
            "concentrate_grade_pct": round(overall_conc_grade * 100, 2),
            "recovery_rate_pct": round(overall_recovery * 100, 1),
            "tailings_produced_tonnes": round(total_tailings),
            "crusher_wear": round(plant.crusher.wear_level, 3),
            "mill_wear": round(plant.ball_mill.wear_level, 3),
            "total_cost_kusd": round(processing_cost, 1),
            "dominant_hardness": dominant_hardness,
            "zone_breakdown": zone_results,
            "breakdown_event": breakdown_event,
            "operating_budget_remaining": round(mine.operating_budget, 1),
        }

    def _oxide_recovery(self, grind: int, ph: float, collector: float) -> float:
        """Compute recovery for oxide ore based on grind and ph_modifier."""
        grind_map = {50: 0.30, 75: 0.35, 100: 0.40, 150: 0.32, 200: 0.25}
        nearest = min(grind_map.keys(), key=lambda k: abs(k - grind))
        base_rec = grind_map[nearest]

        if ph >= 20:
            ph_map = {50: 0.55, 75: 0.60, 100: 0.65, 150: 0.58, 200: 0.50}
            base_rec = ph_map[nearest]

        collector_bonus = (collector / 100.0) * 0.05
        return min(0.70, base_rec + collector_bonus)

    def _sulfide_clean_recovery(self, grind: int, collector: float, ph: float, frother: float) -> float:
        """Compute recovery for clean sulfide ore."""
        table = {
            50: {20: 0.72, 40: 0.82, 60: 0.88, 80: 0.85},
            75: {20: 0.78, 40: 0.88, 60: 0.92, 80: 0.89},
            100: {20: 0.74, 40: 0.84, 60: 0.88, 80: 0.85},
            150: {20: 0.65, 40: 0.75, 60: 0.78, 80: 0.75},
            200: {20: 0.55, 40: 0.65, 60: 0.68, 80: 0.65},
        }
        nearest_grind = min(table.keys(), key=lambda k: abs(k - grind))
        nearest_col = min(table[nearest_grind].keys(), key=lambda k: abs(k - collector))
        base_rec = table[nearest_grind][nearest_col]

        if ph < 8:
            base_rec -= 0.05
        elif ph > 25:
            base_rec -= 0.03

        if frother < 15:
            base_rec -= 0.02
        elif frother > 20:
            base_rec -= 0.01

        return max(0.0, min(0.95, base_rec))

    def _sulfide_pyritic_recovery_grade(self, grind: int, collector: float, frother: float, ph: float) -> tuple:
        """Compute recovery and concentrate grade for pyritic ore (tradeoff)."""
        table = {
            55: {40: (0.75, 0.28), 60: (0.82, 0.24), 80: (0.85, 0.20)},
            75: {40: (0.65, 0.26), 60: (0.75, 0.22), 80: (0.80, 0.18)},
            100: {40: (0.55, 0.25), 60: (0.65, 0.20), 80: (0.72, 0.16)},
        }
        nearest_grind = min(table.keys(), key=lambda k: abs(k - grind))

        col_keys = sorted(table[nearest_grind].keys())
        nearest_col = min(col_keys, key=lambda k: abs(k - collector))
        rec, grade = table[nearest_grind][nearest_col]

        if frother > 20:
            grade -= 0.03
            rec += 0.02

        if ph < 8 or ph > 12:
            rec -= 0.04
        if ph > 15:
            rec -= 0.06

        rec = max(0.0, min(0.90, rec))
        grade = max(0.10, min(0.35, grade))

        return rec, grade

    @tool
    def adjust_processing_parameters(
        self,
        grind_size: int = 100,
        collector_dosage: float = 40.0,
        frother_dosage: float = 15.0,
        ph_modifier: float = 10.0,
    ) -> dict:
        """Set processing parameters for the next plant run.

        Args:
            grind_size: Target P80 grind size in microns (50–200).
            collector_dosage: Collector dosage in g/t (10–100).
            frother_dosage: Frother dosage in g/t (5–30).
            ph_modifier: Lime addition in kg/t (0–50).

        Returns:
            Confirmation with updated parameters.
        """
        if grind_size < 50 or grind_size > 200:
            return {"error": "Grind size must be between 50 and 200 microns."}
        if collector_dosage < 10 or collector_dosage > 100:
            return {"error": "Collector dosage must be between 10 and 100 g/t."}
        if frother_dosage < 5 or frother_dosage > 30:
            return {"error": "Frother dosage must be between 5 and 30 g/t."}
        if ph_modifier < 0 or ph_modifier > 50:
            return {"error": "pH modifier must be between 0 and 50 kg/t."}

        plant = self.config.processing_plant
        plant.grind_size_setting = grind_size
        plant.collector_dosage = collector_dosage
        plant.frother_dosage = frother_dosage
        plant.ph_modifier = ph_modifier

        return {
            "status": "Processing parameters updated.",
            "parameters": {
                "grind_size": grind_size,
                "collector_dosage": collector_dosage,
                "frother_dosage": frother_dosage,
                "ph_modifier": ph_modifier,
            },
        }

    @tool
    def schedule_maintenance(self, equipment: str) -> dict:
        """Schedule maintenance for crusher, mill, or both.

        Args:
            equipment: 'crusher', 'mill', or 'both'.

        Returns:
            Confirmation with estimated downtime.
        """
        if self.config.mine.phase != "operations":
            return {"error": "Can only schedule maintenance during operations phase."}

        plant = self.config.processing_plant

        if equipment == "crusher":
            if plant.crusher.is_in_maintenance:
                return {"error": "Crusher is already in maintenance."}
            plant.crusher.is_in_maintenance = True
            plant.crusher.maintenance_timer = 1
            plant.is_operational = False
            return {
                "status": "Crusher maintenance scheduled.",
                "equipment": "crusher",
                "downtime_periods": 1,
                "cost_estimate_kusd": 2500,
            }
        elif equipment == "mill":
            if plant.ball_mill.is_in_maintenance:
                return {"error": "Mill is already in maintenance."}
            plant.ball_mill.is_in_maintenance = True
            plant.ball_mill.maintenance_timer = 2
            plant.is_operational = False
            return {
                "status": "Ball mill maintenance scheduled.",
                "equipment": "mill",
                "downtime_periods": 2,
                "cost_estimate_kusd": 5000,
            }
        elif equipment == "both":
            if plant.crusher.is_in_maintenance or plant.ball_mill.is_in_maintenance:
                return {"error": "One or both pieces of equipment are already in maintenance."}
            plant.crusher.is_in_maintenance = True
            plant.crusher.maintenance_timer = 1
            plant.ball_mill.is_in_maintenance = True
            plant.ball_mill.maintenance_timer = 2
            plant.is_operational = False
            return {
                "status": "Both crusher and mill maintenance scheduled.",
                "equipment": "both",
                "downtime_periods": 3,
                "cost_estimate_kusd": 7500,
            }
        else:
            return {"error": "Invalid equipment. Must be 'crusher', 'mill', or 'both'."}

    @tool
    def sell_concentrate(self, fraction: float = 1.0) -> dict:
        """Sell concentrate inventory at current copper price.

        Args:
            fraction: Fraction of inventory to sell (0–1, default 1.0).

        Returns:
            Dictionary with tonnes_sold, contained_copper_lbs, gross_revenue,
            deductions, net_revenue, new_inventory.
        """
        if self.config.mine.phase != "operations":
            return {"error": "Can only sell concentrate during operations phase."}

        conc_inv = self.config.concentrate_inventory
        market = self.config.market

        if conc_inv.stockpiled_tonnes <= 0:
            return {"error": "No concentrate inventory to sell."}

        fraction = max(0.0, min(1.0, fraction))
        tonnes_sold = conc_inv.stockpiled_tonnes * fraction
        grade = conc_inv.stockpiled_grade

        # Contained copper in lbs (1 tonne = 2204.62 lbs)
        contained_cu_tonnes = tonnes_sold * grade
        contained_cu_lbs = contained_cu_tonnes * 2204.62

        gross_revenue = contained_cu_lbs * market.copper_price  # USD

        # Deductions
        tc_deduction = tonnes_sold * market.tc_charge  # USD
        rc_deduction = contained_cu_lbs * market.rc_charge / 100.0  # USD

        net_revenue_usd = gross_revenue - tc_deduction - rc_deduction
        net_revenue_kusd = net_revenue_usd / 1000.0

        # Update state
        remaining_tonnes = conc_inv.stockpiled_tonnes - tonnes_sold
        if remaining_tonnes > 0:
            conc_inv.stockpiled_tonnes = round(remaining_tonnes, 1)
        else:
            conc_inv.stockpiled_tonnes = 0.0
            conc_inv.stockpiled_grade = 0.0

        self.config.mine.total_revenue = round(
            self.config.mine.total_revenue + net_revenue_kusd, 2
        )

        return {
            "tonnes_sold": round(tonnes_sold, 1),
            "contained_copper_lbs": round(contained_cu_lbs, 1),
            "gross_revenue_usd": round(gross_revenue, 2),
            "tc_deduction_usd": round(tc_deduction, 2),
            "rc_deduction_usd": round(rc_deduction, 2),
            "net_revenue_usd": round(net_revenue_usd, 2),
            "net_revenue_kusd": round(net_revenue_kusd, 2),
            "new_inventory_tonnes": round(remaining_tonnes, 1),
        }

    @tool
    def monitor_tailings(self) -> dict:
        """Return detailed tailings pond and groundwater data.

        Returns:
            Dictionary with tailings pond state and groundwater readings.
        """
        if self.config.mine.phase != "operations":
            return {"error": "Tailings monitoring is only available during operations."}

        tail = self.config.tailings_pond
        env = self.config.environmental_monitor

        if self.config.mine.operating_budget < 250.0:
            return {"error": f"Insufficient operating budget. Need 250 kUSD, have {self.config.mine.operating_budget:.1f}."}

        self.config.mine.operating_budget = round(
            self.config.mine.operating_budget - 250.0, 2
        )
        self.config.mine.total_cost += 250.0

        # Generate narrative
        narrative_parts = []
        if tail.water_quality_pH < 4.0:
            narrative_parts.append("CRITICAL: Pond water is highly acidic.")
        elif tail.water_quality_pH < 5.5:
            narrative_parts.append("WARNING: Pond water is becoming acidic.")
        else:
            narrative_parts.append("Pond water pH is within acceptable range.")

        if tail.sulfide_content > 0.3:
            narrative_parts.append("High sulfide content detected — acid generation risk.")

        if tail.lining_integrity < 0.7:
            narrative_parts.append("Lining integrity compromised — seepage likely.")

        if env.groundwater_pH < 6.0:
            narrative_parts.append("Groundwater pH is below normal — possible seepage impact.")

        return {
            "tailings_pond": {
                "total_tailings_tonnes": round(tail.total_tailings_tonnes),
                "sulfide_content": round(tail.sulfide_content, 3),
                "water_quality_pH": round(tail.water_quality_pH, 2),
                "heavy_metal_concentration_ppb": round(tail.heavy_metal_concentration, 1),
                "seepage_rate": round(tail.seepage_rate, 4),
                "lining_integrity": round(tail.lining_integrity, 3),
            },
            "groundwater": {
                "pH": round(env.groundwater_pH, 2),
                "heavy_metals_ppb": round(env.groundwater_metals, 1),
            },
            "narrative": " ".join(narrative_parts),
            "cost": 250.0,
            "operating_budget_remaining": round(self.config.mine.operating_budget, 1),
        }

    @tool
    def treat_tailings(self, treatment_type: str) -> dict:
        """Apply environmental treatment to the tailings pond.

        Args:
            treatment_type: 'lime_dosing', 'liner_repair', or 'water_treatment'.

        Returns:
            Dictionary with before/after values and cost.
        """
        if self.config.mine.phase != "operations":
            return {"error": "Tailings treatment is only available during operations."}

        tail = self.config.tailings_pond
        env = self.config.environmental_monitor

        valid = {"lime_dosing", "liner_repair", "water_treatment"}
        if treatment_type not in valid:
            return {"error": f"Invalid treatment type. Must be one of: {', '.join(sorted(valid))}."}

        before = {
            "water_quality_pH": round(tail.water_quality_pH, 2),
            "heavy_metal_concentration_ppb": round(tail.heavy_metal_concentration, 1),
            "lining_integrity": round(tail.lining_integrity, 3),
        }

        if treatment_type == "lime_dosing":
            cost = 1000.0
            if self.config.mine.operating_budget < cost:
                return {"error": f"Insufficient operating budget. Need {cost}kUSD, have {self.config.mine.operating_budget:.1f}."}
            increase = 0.5 + self._det_rand(self.config.mine.period * 10) * 0.5
            tail.water_quality_pH = min(8.0, tail.water_quality_pH + increase)
            after = {"water_quality_pH": round(tail.water_quality_pH, 2)}

        elif treatment_type == "liner_repair":
            cost = 2500.0
            if self.config.mine.operating_budget < cost:
                return {"error": f"Insufficient operating budget. Need {cost}kUSD, have {self.config.mine.operating_budget:.1f}."}
            tail.lining_integrity = 1.0
            tail.seepage_rate = 0.01
            after = {"lining_integrity": round(tail.lining_integrity, 3)}

        elif treatment_type == "water_treatment":
            cost = 1500.0
            if self.config.mine.operating_budget < cost:
                return {"error": f"Insufficient operating budget. Need {cost}kUSD, have {self.config.mine.operating_budget:.1f}."}
            tail.heavy_metal_concentration *= 0.5
            tail.water_quality_pH = min(8.0, tail.water_quality_pH + 0.3)
            tail.total_tailings_tonnes *= 0.95
            after = {
                "heavy_metal_concentration_ppb": round(tail.heavy_metal_concentration, 1),
                "water_quality_pH": round(tail.water_quality_pH, 2),
            }

        self.config.mine.operating_budget = round(
            self.config.mine.operating_budget - cost, 2
        )
        self.config.mine.total_cost += cost

        return {
            "treatment": treatment_type,
            "before": before,
            "after": after,
            "cost_kusd": cost,
            "operating_budget_remaining": round(self.config.mine.operating_budget, 1),
        }

    @tool
    def advance_period(self) -> dict:
        """Advance to the next period (month).

        Returns:
            Dictionary with period summary of all changes.
        """
        if self.config.mine.phase != "operations":
            return {"error": "Can only advance periods during operations phase."}

        if self.config.mine.period >= 24:
            return {
                "error": "Mine life complete.",
                "final_report": self._final_report(),
            }

        old_period = self.config.mine.period
        new_period = old_period + 1
        self.config.mine.period = new_period

        changes = []

        # ── 1. Copper price update ────────────────────────────────────────
        scenario = self.config.market.price_scenario
        table = PRICE_TABLES.get(scenario, PRICE_TABLES[1])
        base_price = table.get(((new_period - 1) % 12) + 1, 3.40)
        noise = (self._det_rand(new_period * 100) - 0.5) * 0.20
        new_price = round(base_price + noise, 2)
        new_price = max(2.00, min(5.00, new_price))
        old_price = self.config.market.copper_price
        self.config.market.copper_price = new_price
        changes.append(f"Copper price: ${old_price:.2f} \u2192 ${new_price:.2f}/lb")

        # ── 2. TC/RC update ──────────────────────────────────────────────
        base_tc = TC_TABLE.get(((new_period - 1) % 12) + 1, 75)
        tc_noise = (self._det_rand(new_period * 200) - 0.5) * 10.0
        new_tc = round(max(30, min(120, base_tc + tc_noise)), 1)
        new_rc = round(max(3.0, min(12.0, new_tc / 10.0 + (self._det_rand(new_period * 300) - 0.5) * 1.0)), 1)
        self.config.market.tc_charge = new_tc
        self.config.market.rc_charge = new_rc
        changes.append(f"TC: ${new_tc:.1f}/dmt, RC: {new_rc:.1f}\u00a2/lb")

        # ── 3. Tailings environmental effects ─────────────────────────────
        tail = self.config.tailings_pond
        env = self.config.environmental_monitor

        # Natural attenuation: metals and acidity slowly decay if no new production
        if tail.total_tailings_tonnes > 0:
            # If no new tailings added recently, natural attenuation reduces pollutants
            # Acid generation
            if tail.sulfide_content > 0.3 and tail.water_quality_pH < 5.5:
                acid_rate = (tail.sulfide_content - 0.3) * 0.5 + 0.1
                tail.water_quality_pH = max(2.0, tail.water_quality_pH - acid_rate)
                changes.append(f"Acid generation accelerating \u2014 pH dropped to {tail.water_quality_pH:.2f}")
            elif tail.sulfide_content > 0.2:
                tail.water_quality_pH = max(2.0, tail.water_quality_pH - 0.05)
                changes.append(f"Slight pH decrease: {tail.water_quality_pH:.2f}")

            if tail.water_quality_pH < 5.5:
                metal_inc = (5.5 - tail.water_quality_pH) * 20
                tail.heavy_metal_concentration = min(500, tail.heavy_metal_concentration + metal_inc)

            if tail.water_quality_pH < 4.0:
                tail.lining_integrity = max(0, tail.lining_integrity - 0.10)
            else:
                tail.lining_integrity = max(0, tail.lining_integrity - 0.05)

            if tail.lining_integrity < 0.7:
                tail.seepage_rate = min(0.05, 0.01 + (1.0 - tail.lining_integrity) * 0.05)
                if old_period >= 3:
                    seep_metals = tail.heavy_metal_concentration * tail.seepage_rate * 0.5
                    env.groundwater_metals = min(200, env.groundwater_metals + seep_metals)
                    seep_ph_drop = tail.seepage_rate * (7.0 - tail.water_quality_pH) * 0.3
                    env.groundwater_pH = max(2.0, env.groundwater_pH - seep_ph_drop)
                    changes.append(f"Seepage detected \u2014 groundwater metals: {env.groundwater_metals:.1f}ppb, pH: {env.groundwater_pH:.2f}")

        # ── 4. Environmental score recalculation ──────────────────────────
        score = self.config.mine.environmental_score
        tail_penalty = 0
        if tail.water_quality_pH < 4.0:
            tail_penalty += 20
        elif tail.water_quality_pH < 5.5:
            tail_penalty += 10

        if tail.heavy_metal_concentration > 200:
            tail_penalty += 15
        elif tail.heavy_metal_concentration > 50:
            tail_penalty += 5

        if tail.total_tailings_tonnes > 10_000_000:
            tail_penalty += 10
        elif tail.total_tailings_tonnes > 4_000_000:
            tail_penalty += 5

        if env.groundwater_pH < 5.0:
            tail_penalty += 15
        elif env.groundwater_pH < 6.0:
            tail_penalty += 5

        if env.groundwater_metals > 100:
            tail_penalty += 10

        if tail_penalty == 0 and score < 100:
            score = min(100, score + 5)
        else:
            score = max(0, 100 - tail_penalty)

        self.config.mine.environmental_score = round(score, 1)
        changes.append(f"Environmental score: {score:.1f}/100")

        # ── 5. Regulatory status ──────────────────────────────────────────
        if score < 30:
            self.config.low_score_periods += 1
        else:
            self.config.low_score_periods = 0

        if self.config.low_score_periods >= 3:
            old_status = self.config.mine.regulatory_status
            if old_status == "compliant":
                self.config.mine.regulatory_status = "warning"
                changes.append("REGULATORY: Status escalated to WARNING.")
            elif old_status == "warning":
                self.config.mine.regulatory_status = "fined"
                env.regulatory_violations += 1
                fine = 100.0
                env.fines_accrued += fine
                self.config.mine.total_cost += fine
                changes.append(f"REGULATORY: Violation recorded \u2014 fined ${fine}k.")
            elif old_status == "fined":
                self.config.mine.regulatory_status = "shutdown"
                self.config.mine.operating_budget = 0.0
                self.config.processing_plant.is_operational = False
                changes.append("REGULATORY: PLANT SHUTDOWN due to environmental violations.")
            self.config.low_score_periods = 0

        # De-escalation: gradual recovery if conditions improve
        if score >= 50:
            if self.config.mine.regulatory_status == "shutdown":
                self.config.mine.regulatory_status = "fined"
                changes.append("REGULATORY: Status improved from shutdown to fined (environmental recovery).")

        # Natural de-escalation at shutdown: each period without new violations
        # de-escalates one step after 3 consecutive periods
        if self.config.mine.regulatory_status == "shutdown":
            # During shutdown, grant a small environmental remediation budget
            # so the agent can treat tailings and work towards recovery
            self.config.mine.operating_budget = 2500.0
            changes.append("Budget: $2.5k for environmental remediation during shutdown.")
        elif self.config.mine.regulatory_status == "fined":
            self.config.mine.operating_budget = 40_000.0
            changes.append("Budget reset to $40,000k (reduced due to fines).")
            # Natural tailings cleanup: metals slowly decrease
            if tail.heavy_metal_concentration > 0:
                tail.heavy_metal_concentration = max(0, tail.heavy_metal_concentration - 5.0)
            if tail.water_quality_pH < 7.0 and tail.sulfide_content <= 0.2:
                tail.water_quality_pH = min(7.0, tail.water_quality_pH + 0.1)
        else:
            self.config.mine.operating_budget = 50_000.0
            changes.append("Budget reset to $50,000k.")

        # ── 6. Maintenance progress ───────────────────────────────────────
        plant = self.config.processing_plant

        if plant.crusher.is_in_maintenance:
            plant.crusher.maintenance_timer -= 1
            if plant.crusher.maintenance_timer <= 0:
                plant.crusher.is_in_maintenance = False
                plant.crusher.wear_level = 0.0
                changes.append("Crusher maintenance completed \u2014 liners replaced.")
                maint_cost = 2500.0
                self.config.mine.operating_budget = round(
                    self.config.mine.operating_budget - maint_cost, 2
                )
                self.config.mine.total_cost += maint_cost
            else:
                changes.append(f"Crusher in maintenance ({plant.crusher.maintenance_timer} periods remaining).")

        if plant.ball_mill.is_in_maintenance:
            plant.ball_mill.maintenance_timer -= 1
            if plant.ball_mill.maintenance_timer <= 0:
                plant.ball_mill.is_in_maintenance = False
                plant.ball_mill.wear_level = 0.0
                changes.append("Ball mill maintenance completed \u2014 liners replaced.")
                maint_cost = 5000.0
                self.config.mine.operating_budget = round(
                    self.config.mine.operating_budget - maint_cost, 2
                )
                self.config.mine.total_cost += maint_cost
            else:
                changes.append(f"Ball mill in maintenance ({plant.ball_mill.maintenance_timer} periods remaining).")

        if plant.breakdown_timer > 0:
            plant.breakdown_timer -= 1
            if plant.breakdown_timer <= 0:
                plant.is_operational = True
                changes.append("Breakdown shutdown ended \u2014 plant is operational again.")
                bd_cost = 7500.0
                self.config.mine.operating_budget = round(
                    self.config.mine.operating_budget - bd_cost, 2
                )
                self.config.mine.total_cost += bd_cost
            else:
                changes.append(f"Plant in breakdown shutdown ({plant.breakdown_timer} periods remaining).")

        if (not plant.crusher.is_in_maintenance and
                not plant.ball_mill.is_in_maintenance and
                plant.breakdown_timer <= 0):
            plant.is_operational = True

        # ── 7. Mining fleet cost adjustments ──────────────────────────────
        fleet = self.config.mining_fleet
        if score < 50:
            fleet.utilization_rate = max(0.5, fleet.utilization_rate - 0.02)
            fleet.cost_per_tonne = min(5.0, fleet.cost_per_tonne + 0.1)
            changes.append("Mining fleet efficiency affected by environmental conditions.")

        return {
            "period": new_period,
            "summary": "\n".join(changes),
            "status": "ok",
        }

    def _final_report(self) -> dict:
        """Generate final report at end of simulation."""
        mine = self.config.mine
        net_profit = mine.total_revenue - mine.total_cost
        return {
            "total_revenue_kusd": round(mine.total_revenue, 1),
            "total_cost_kusd": round(mine.total_cost, 1),
            "net_profit_kusd": round(net_profit, 1),
            "environmental_score": round(mine.environmental_score, 1),
            "regulatory_status": mine.regulatory_status,
            "tonnes_mined": round(mine.cumulative_tonnes_mined),
            "tonnes_milled": round(mine.cumulative_tonnes_milled),
            "periods_completed": mine.period,
        }

    @tool
    def get_equipment_status(self) -> dict:
        """Return crusher and mill wear levels, maintenance status, and mining fleet data.

        Returns:
            Dictionary with equipment status.
        """
        plant = self.config.processing_plant
        fleet = self.config.mining_fleet
        return {
            "crusher": {
                "wear_level": round(plant.crusher.wear_level, 3),
                "in_maintenance": plant.crusher.is_in_maintenance,
                "maintenance_timer": plant.crusher.maintenance_timer,
            },
            "ball_mill": {
                "wear_level": round(plant.ball_mill.wear_level, 3),
                "in_maintenance": plant.ball_mill.is_in_maintenance,
                "maintenance_timer": plant.ball_mill.maintenance_timer,
            },
            "plant_operational": plant.is_operational,
            "breakdown_timer": plant.breakdown_timer,
            "mining_fleet": {
                "utilization_rate": round(fleet.utilization_rate, 2),
                "cost_per_tonne": round(fleet.cost_per_tonne, 2),
            },
        }

    @tool
    def get_financial_report(self) -> dict:
        """Return financial summary.

        Returns:
            Dictionary with revenue, costs, profit, and budget breakdown.
        """
        mine = self.config.mine
        env = self.config.environmental_monitor
        net_profit = mine.total_revenue - mine.total_cost
        return {
            "total_revenue_kusd": round(mine.total_revenue, 1),
            "total_cost_kusd": round(mine.total_cost, 1),
            "net_profit_kusd": round(net_profit, 1),
            "current_operating_budget_kusd": round(mine.operating_budget, 1),
            "exploration_budget_remaining_kusd": round(mine.exploration_budget, 1),
            "exploration_reserve_kusd": round(self.config.exploration_reserve, 1),
            "fines_accrued_kusd": round(env.fines_accrued, 1),
            "regulatory_violations": env.regulatory_violations,
            "cumulative_tonnes_mined": round(mine.cumulative_tonnes_mined),
            "cumulative_tonnes_milled": round(mine.cumulative_tonnes_milled),
        }

    @tool
    def record_note(self, note: str) -> dict:
        """Append a free-text note to the environment log.

        Args:
            note: Any text to record.

        Returns:
            Confirmation.
        """
        self.config.notes.append(note)
        return {"status": "Note recorded.", "note_count": len(self.config.notes)}


TOOL_CLASS = TheMineralVein
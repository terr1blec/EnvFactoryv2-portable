"""DeepBlue — A Marine Aquarium Ecosystem Simulation.

Hidden biogeochemical cycles: nitrogen cycle (ammonia -> nitrite -> nitrate via bacterial
colonies), calcium/alkalinity/magnesium interdependency, and delayed-cascade failure modes.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference data (deterministic constants — not random)
# ---------------------------------------------------------------------------

FISH_REF: Dict[str, dict] = {
    "ocellaris_clownfish": {"name": "Ocellaris Clownfish", "sizes": {"small": 0.6, "medium": 0.6}, "cost": 25, "aggression": "peaceful", "tank_min": 20, "notes": "Hardy beginner fish"},
    "blue_green_chromis": {"name": "Blue Green Chromis", "sizes": {"small": 0.3}, "cost": 15, "aggression": "peaceful_school", "tank_min": 30, "notes": "Schooling; needs 3+"},
    "yellow_tang": {"name": "Yellow Tang", "sizes": {"medium": 1.2, "large": 1.2}, "cost": 60, "aggression": "semi_aggressive", "tank_min": 75, "notes": "Conflicts with other tangs"},
    "firefish": {"name": "Firefish", "sizes": {"small": 0.3}, "cost": 30, "aggression": "peaceful", "tank_min": 20, "notes": "Shy; needs hiding spots"},
    "royal_gramma": {"name": "Royal Gramma", "sizes": {"small": 0.3}, "cost": 35, "aggression": "peaceful", "tank_min": 20, "notes": "Territorial with own kind"},
    "pajama_cardinal": {"name": "Pajama Cardinal", "sizes": {"small": 0.3}, "cost": 25, "aggression": "peaceful", "tank_min": 25, "notes": "Schooling; needs 2+"},
    "bangaii_cardinal": {"name": "Banggai Cardinal", "sizes": {"small": 0.3}, "cost": 30, "aggression": "peaceful", "tank_min": 25, "notes": "Can be kept in pairs"},
    "clown_goby": {"name": "Clown Goby", "sizes": {"small": 0.3}, "cost": 20, "aggression": "peaceful", "tank_min": 10, "notes": "Nano-friendly"},
    "neon_goby": {"name": "Neon Goby", "sizes": {"small": 0.3}, "cost": 20, "aggression": "peaceful", "tank_min": 10, "notes": "Cleaner fish"},
    "sixline_wrasse": {"name": "Sixline Wrasse", "sizes": {"small": 0.3}, "cost": 35, "aggression": "semi_aggressive", "tank_min": 30, "notes": "Aggressive toward other wrasses"},
    "dwarf_angelfish_coral": {"name": "Coral Beauty Angelfish", "sizes": {"small": 0.6, "medium": 0.6}, "cost": 50, "aggression": "semi_aggressive", "tank_min": 55, "notes": "May nip at corals"},
    "flame_angelfish": {"name": "Flame Angelfish", "sizes": {"small": 0.6, "medium": 0.6}, "cost": 70, "aggression": "semi_aggressive", "tank_min": 55, "notes": "May nip at LPS corals"},
    "lawnmower_blenny": {"name": "Lawnmower Blenny", "sizes": {"small": 0.3}, "cost": 30, "aggression": "peaceful", "tank_min": 20, "notes": "Eats algae"},
    "watchman_goby": {"name": "Watchman Goby", "sizes": {"small": 0.3}, "cost": 25, "aggression": "peaceful", "tank_min": 20, "notes": "Pair with pistol shrimp"},
    "percula_clownfish": {"name": "Percula Clownfish", "sizes": {"small": 0.6, "medium": 0.6}, "cost": 35, "aggression": "peaceful", "tank_min": 20, "notes": "Similar to ocellaris"},
    "foxface_rabbitfish": {"name": "Foxface Rabbitfish", "sizes": {"medium": 1.2, "large": 1.2}, "cost": 55, "aggression": "peaceful", "tank_min": 70, "notes": "Venomous spines; eats algae"},
    "kole_tang": {"name": "Kole Tang", "sizes": {"medium": 0.8}, "cost": 65, "aggression": "semi_aggressive", "tank_min": 70, "notes": "Conflicts with other tangs"},
    "blue_hippo_tang": {"name": "Blue Hippo Tang", "sizes": {"medium": 1.2, "large": 1.2}, "cost": 80, "aggression": "semi_aggressive", "tank_min": 100, "notes": "Conflicts with other tangs"},
    "dragonet_mandarin": {"name": "Mandarin Dragonet", "sizes": {"small": 0.3}, "cost": 40, "aggression": "peaceful", "tank_min": 30, "notes": "Requires established pod population"},
    "engineer_goby": {"name": "Engineer Goby", "sizes": {"medium": 0.6}, "cost": 20, "aggression": "peaceful", "tank_min": 40, "notes": "Sand sifter"},
}

CORAL_REF: Dict[str, dict] = {
    "hammer_coral": {"name": "Hammer Coral", "type": "LPS", "cost": 45, "alk_consumption": 0.1, "ca_consumption": 2, "light_need": "medium", "notes": "Moderate difficulty"},
    "torch_coral": {"name": "Torch Coral", "type": "LPS", "cost": 50, "alk_consumption": 0.1, "ca_consumption": 2, "light_need": "medium", "notes": "Aggressive sweeper tentacles"},
    "frogspawn": {"name": "Frogspawn Coral", "type": "LPS", "cost": 45, "alk_consumption": 0.1, "ca_consumption": 2, "light_need": "medium", "notes": "Similar to hammer"},
    "zoanthid": {"name": "Zoanthids", "type": "zoanthid", "cost": 20, "alk_consumption": 0.02, "ca_consumption": 0.5, "light_need": "low-medium", "notes": "Easy beginner coral"},
    "mushroom": {"name": "Mushroom Coral", "type": "soft", "cost": 15, "alk_consumption": 0.02, "ca_consumption": 0.5, "light_need": "low", "notes": "Very hardy"},
    "kenya_tree": {"name": "Kenya Tree Coral", "type": "soft", "cost": 20, "alk_consumption": 0.02, "ca_consumption": 0.5, "light_need": "low-medium", "notes": "Fast growing, invasive"},
    "green_star_polyp": {"name": "Green Star Polyps", "type": "soft", "cost": 20, "alk_consumption": 0.02, "ca_consumption": 0.5, "light_need": "medium", "notes": "Carpeting coral"},
    "acropora_staghorn": {"name": "Acropora Staghorn", "type": "SPS", "cost": 65, "alk_consumption": 0.2, "ca_consumption": 4, "light_need": "high", "notes": "Difficult; needs stable params"},
    "montipora_cap": {"name": "Montipora Caps", "type": "SPS", "cost": 50, "alk_consumption": 0.2, "ca_consumption": 4, "light_need": "high", "notes": "Plate-growing; moderate SPS"},
    "birdnest": {"name": "Birdnest Coral", "type": "SPS", "cost": 55, "alk_consumption": 0.2, "ca_consumption": 4, "light_need": "high", "notes": "Branching SPS"},
    "acan": {"name": "Acan Lords", "type": "LPS", "cost": 40, "alk_consumption": 0.1, "ca_consumption": 2, "light_need": "low-medium", "notes": "Fleshy polyp coral"},
    "favites": {"name": "Favites Brain Coral", "type": "LPS", "cost": 35, "alk_consumption": 0.1, "ca_consumption": 2, "light_need": "medium", "notes": "Encrusting brain coral"},
    "goniopora": {"name": "Goniopora", "type": "LPS", "cost": 60, "alk_consumption": 0.15, "ca_consumption": 3, "light_need": "medium", "notes": "Flower pot coral; difficult"},
    "duncanopsammia": {"name": "Duncan Coral", "type": "LPS", "cost": 35, "alk_consumption": 0.1, "ca_consumption": 2, "light_need": "medium", "notes": "Branching; grows well"},
    "leptastrea": {"name": "Leptastrea", "type": "LPS", "cost": 30, "alk_consumption": 0.1, "ca_consumption": 2, "light_need": "low-medium", "notes": "Encrusting; very hardy"},
}

INVERT_REF: Dict[str, dict] = {
    "trochus_snail": {"name": "Trochus Snail", "cost": 8, "algae_rate": 3, "notes": "Best all-around algae eater"},
    "nerite_snail": {"name": "Nerite Snail", "cost": 6, "algae_rate": 2, "notes": "Eats film algae; won't reproduce in saltwater"},
    "astrea_snail": {"name": "Astraea Snail", "cost": 6, "algae_rate": 2, "notes": "Great glass cleaner; can't flip itself"},
    "nassarius_snail": {"name": "Nassarius Snail", "cost": 6, "algae_rate": 1, "notes": "Sand bed cleaner; eats detritus"},
    "blue_leg_hermit": {"name": "Blue Leg Hermit Crab", "cost": 5, "algae_rate": 2, "notes": "Eats hair algae; may kill snails for shells"},
    "scarlet_hermit": {"name": "Scarlet Hermit Crab", "cost": 8, "algae_rate": 2, "notes": "Less aggressive than blue leg"},
    "emerald_crab": {"name": "Emerald Crab", "cost": 12, "algae_rate": 4, "notes": "Eats bubble algae specifically"},
    "skunk_cleaner_shrimp": {"name": "Skunk Cleaner Shrimp", "cost": 25, "algae_rate": 0, "notes": "Cleans parasites off fish"},
    "peppermint_shrimp": {"name": "Peppermint Shrimp", "cost": 15, "algae_rate": 2, "notes": "Eats aiptasia and some algae"},
    "conch": {"name": "Fighting Conch", "cost": 15, "algae_rate": 2, "notes": "Sand sifter; eats algae and detritus"},
    "tuxedo_urchin": {"name": "Tuxedo Urchin", "cost": 20, "algae_rate": 5, "notes": "Very effective; may knock over corals"},
    "brittle_star": {"name": "Brittle Starfish", "cost": 15, "algae_rate": 1, "notes": "Eats detritus and leftover food"},
}

# Tang species keys (for compatibility checking)
TANG_SPECIES = {"yellow_tang", "kole_tang", "blue_hippo_tang"}


# ---------------------------------------------------------------------------
# Pydantic v2 models
# ---------------------------------------------------------------------------

class Fish(BaseModel):
    """A single fish in the aquarium."""
    fish_id: str = Field(..., description="Unique identifier: e.g., 'clownfish_01'")
    species: str = Field(..., description="Species key from reference data")
    size_cm: float = Field(..., ge=0, description="Size in cm; affects bioload and aggression")
    health_status: str = Field(default="healthy", description="'healthy', 'stressed', 'diseased_ich', 'diseased_velvet', 'dead'")
    stress_level: float = Field(default=0.0, ge=0.0, le=1.0, description="0.0–1.0; at 1.0, fish dies")
    days_in_tank: int = Field(default=0, ge=0, description="Days since introduction")
    hunger_level: float = Field(default=0.0, ge=0.0, le=1.0, description="0.0–1.0; at 0.7+ stress increases; at 1.0 starves")
    last_fed_day: int = Field(default=-1, description="Day of last feeding")


class Coral(BaseModel):
    """A coral colony in the aquarium."""
    coral_id: str = Field(..., description="Unique identifier: e.g., 'hammer_01'")
    species: str = Field(..., description="Species key from reference data")
    health_status: str = Field(default="healthy", description="'healthy', 'stressed_bleaching', 'stressed_rtn', 'dead'")
    growth_pct: float = Field(default=0.0, ge=0.0, le=100.0, description="0–100 growth completion")
    color_quality: str = Field(default="good", description="'good', 'fading', 'browned', 'bleached'")
    coral_type: str = Field(..., description="'SPS', 'LPS', 'soft', 'zoanthid'")


class Invertebrate(BaseModel):
    """A cleanup crew invertebrate."""
    invert_id: str = Field(..., description="Unique identifier: e.g., 'snail_trochus_01'")
    species: str = Field(..., description="Species key from reference data")
    is_alive: bool = Field(default=True, description="Alive/dead status")
    algae_consumption_rate: float = Field(..., ge=0, description="Units of algae coverage consumed per day")


class WaterParameters(BaseModel):
    """Water chemistry state (hidden behind qualitative tests)."""
    ammonia_ppm: float = Field(default=0.0, ge=0.0, le=10.0, description="NH3/NH4 concentration")
    nitrite_ppm: float = Field(default=0.0, ge=0.0, le=10.0, description="NO2 concentration")
    nitrate_ppm: float = Field(default=0.0, ge=0.0, le=100.0, description="NO3 concentration")
    phosphate_ppm: float = Field(default=0.0, ge=0.0, le=5.0, description="PO4 concentration")
    ph: float = Field(default=8.2, ge=7.6, le=8.6, description="Acidity")
    alkalinity_dkh: float = Field(default=8.0, ge=2.0, le=16.0, description="Carbonate hardness (dKH)")
    calcium_ppm: float = Field(default=420.0, ge=200.0, le=500.0, description="Ca2+ concentration (ppm)")
    magnesium_ppm: float = Field(default=1350.0, ge=1000.0, le=1600.0, description="Mg2+ concentration (ppm)")
    oxygen_saturation_pct: float = Field(default=95.0, ge=60.0, le=110.0, description="DO saturation (%)")


class BacterialColony(BaseModel):
    """The hidden biological filter."""
    ammonia_oxidizer_population: float = Field(default=0.0, ge=0.0, le=1000.0, description="Nitrosomonas population (0–1000)")
    nitrite_oxidizer_population: float = Field(default=0.0, ge=0.0, le=1000.0, description="Nitrospira population (0–1000)")
    biofilm_maturity: float = Field(default=0.0, ge=0.0, le=1.0, description="Composite filter maturity (0.0–1.0)")
    surface_area_factor: float = Field(default=0.5, ge=0.3, le=2.0, description="Effective biological surface area multiplier")


class Equipment(BaseModel):
    """Tank equipment state."""
    has_protein_skimmer: bool = Field(default=False, description="Protein skimmer present")
    skimmer_efficiency: float = Field(default=0.0, ge=0.0, le=1.0, description="Skimmer efficiency (0.0–1.0)")
    has_heater: bool = Field(default=True, description="Heater present")
    has_filter: bool = Field(default=True, description="Basic mechanical filter present")
    filter_efficiency: float = Field(default=0.8, ge=0.0, le=1.0, description="Filter efficiency (0.0–1.0)")
    has_live_rock_lbs: int = Field(default=0, ge=0, description="Pounds of live rock")
    has_sand_bed: bool = Field(default=False, description="Sand bed present (denitrification)")
    has_quarantine_tank: bool = Field(default=False, description="Quarantine tank present")
    has_bio_media: bool = Field(default=False, description="Bio-media present")


class TankState(BaseModel):
    """Global simulation state."""
    day: int = Field(default=0, ge=0, le=89, description="Current simulation day (0–89)")
    is_active: bool = Field(default=True, description="True while episode runs")
    total_calls: int = Field(default=0, ge=0, description="Cumulative tool calls this episode")
    budget: int = Field(default=500, ge=0, description="Budget units available")
    temperature_f: float = Field(default=78.0, ge=60.0, le=95.0, description="Water temperature °F")
    salinity_ppt: float = Field(default=35.0, ge=30.0, le=40.0, description="Salinity in parts per thousand")
    consecutive_healthy_days: int = Field(default=0, ge=0, description="Days with all params in range and no deaths")
    total_deaths: int = Field(default=0, ge=0, description="Cumulative livestock deaths")
    algae_bloom_type: Optional[str] = Field(default=None, description="Current nuisance algae type")
    algae_coverage_pct: float = Field(default=0.0, ge=0.0, le=100.0, description="Visible surface coverage %")
    disease_active: bool = Field(default=False, description="True if disease outbreak ongoing")
    disease_type: Optional[str] = Field(default=None, description="'ich' or 'velvet' if disease_active")
    light_photoperiod_hours: int = Field(default=8, ge=4, le=16, description="Hours of light per day")
    light_intensity: str = Field(default="medium", description="'low', 'medium', 'high'")
    last_event_log: List[str] = Field(default=[], description="Key events from last advance_time")

    # Counters for deterministic ID generation
    next_fish_num: int = Field(default=0, ge=0, description="Counter for fish ID generation")
    next_coral_num: int = Field(default=0, ge=0, description="Counter for coral ID generation")
    next_invert_num: int = Field(default=0, ge=0, description="Counter for invert ID generation")

    # Tracking for precipitation, maintenance, feeding and disease
    last_maintenance_day: int = Field(default=-1, description="Day of last maintenance action")
    calcium_dosed_day: int = Field(default=-1, description="Day calcium was last dosed")
    alkalinity_dosed_day: int = Field(default=-1, description="Day alkalinity was last dosed")
    cloudy_water_until_day: int = Field(default=-1, description="Day until which water is cloudy")
    pending_ammonia: float = Field(default=0.0, description="Accumulated ammonia from feeding awaiting processing")
    last_feed_day: int = Field(default=-1, description="Day fish were last fed")
    feeding_amount: str = Field(default="normal", description="Last feeding amount ('light', 'normal', 'heavy')")
    disease_incubations: Dict[str, dict] = Field(default={}, description="Map of fish_id -> incubation info")


class DeepBlueScenario(BaseModel):
    """Top-level scenario model holding the full aquarium state."""
    tank: TankState = Field(default_factory=TankState, description="Global simulation state")
    water: WaterParameters = Field(default_factory=WaterParameters, description="Water chemistry")
    bacteria: BacterialColony = Field(default_factory=BacterialColony, description="Biological filter")
    fish: List[Fish] = Field(default=[], description="Fish in the aquarium")
    coral: List[Coral] = Field(default=[], description="Coral colonies")
    invertebrates: List[Invertebrate] = Field(default=[], description="Cleanup crew")
    equipment: Equipment = Field(default_factory=Equipment, description="Tank equipment")


DATABASE_SCHEMA = [Fish, Coral, Invertebrate, WaterParameters, BacterialColony, Equipment, TankState, DeepBlueScenario]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class DeepBlue:
    """Marine aquarium ecosystem simulation."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = DeepBlueScenario(**config)

    # -----------------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------------

    def _tank(self) -> TankState:
        return self.config.tank

    def _water(self) -> WaterParameters:
        return self.config.water

    def _bacteria(self) -> BacterialColony:
        return self.config.bacteria

    def _equip(self) -> Equipment:
        return self.config.equipment

    def _is_active_or_dead(self) -> Optional[str]:
        """Return error message if episode is not active, else None."""
        if not self._tank().is_active:
            return "Episode is no longer active."
        return None

    def _spend(self, amount: int) -> Optional[str]:
        """Try to spend budget; return error or None."""
        if self._tank().budget < amount:
            return "BUDGET EXHAUSTED."
        self._tank().budget -= amount
        return None

    def _next_fish_id(self, species: str) -> str:
        t = self._tank()
        t.next_fish_num += 1
        return f"{species}_{t.next_fish_num:02d}"

    def _next_coral_id(self, species: str) -> str:
        t = self._tank()
        t.next_coral_num += 1
        return f"{species}_{t.next_coral_num:02d}"

    def _next_invert_id(self, species: str) -> str:
        t = self._tank()
        t.next_invert_num += 1
        return f"{species}_{t.next_invert_num:02d}"

    def _qual_band(self, value: float, thresholds: List[tuple]) -> str:
        """Map a numeric value to a qualitative band.

        thresholds: list of (upper_bound, label) sorted ascending.
        Returns the label of the first threshold where value <= upper_bound,
        or the last label if value exceeds all.
        """
        for upper, label in thresholds:
            if value <= upper:
                return label
        return thresholds[-1][1] if thresholds else "unknown"

    def _ammonia_band(self, v: float) -> str:
        return self._qual_band(v, [
            (0.0, "undetectable"), (0.25, "trace"), (0.50, "low"),
            (1.0, "elevated"), (3.0, "high"), (10.0, "dangerous"),
        ])

    def _nitrite_band(self, v: float) -> str:
        return self._qual_band(v, [
            (0.0, "undetectable"), (0.25, "trace"), (0.50, "low"),
            (1.0, "elevated"), (3.0, "high"), (10.0, "dangerous"),
        ])

    def _nitrate_band(self, v: float) -> str:
        return self._qual_band(v, [
            (0.0, "undetectable"), (5.0, "low"), (20.0, "moderate"),
            (50.0, "high"), (100.0, "very high"),
        ])

    def _phosphate_band(self, v: float) -> str:
        return self._qual_band(v, [
            (0.02, "undetectable"), (0.05, "low"), (0.15, "moderate"),
            (0.5, "high"), (5.0, "very high"),
        ])

    def _alkalinity_band(self, v: float) -> str:
        return self._qual_band(v, [
            (4.0, "very low"), (6.0, "low"), (9.0, "moderate"),
            (12.0, "high"), (16.0, "very high"),
        ])

    def _calcium_band(self, v: float) -> str:
        return self._qual_band(v, [
            (350.0, "low"), (400.0, "moderate"), (450.0, "good"),
            (500.0, "high"), (500.0, "very high"),
        ])

    def _magnesium_band(self, v: float) -> str:
        return self._qual_band(v, [
            (1150.0, "low"), (1299.0, "moderate"), (1400.0, "good"),
            (1500.0, "high"), (1600.0, "very high"),
        ])

    def _precise_ammonia_band(self, v: float) -> str:
        """0.25-interval bands."""
        lower = int(v / 0.25) * 0.25
        upper = lower + 0.25
        return f"{lower:.2f}–{upper:.2f}"

    def _precise_nitrite_band(self, v: float) -> str:
        return self._precise_ammonia_band(v)

    def _precise_nitrate_band(self, v: float) -> str:
        lower = int(v / 5.0) * 5.0
        upper = lower + 5.0
        return f"{lower:.0f}–{upper:.0f}"

    def _precise_phosphate_band(self, v: float) -> str:
        lower = int(v / 0.02) * 0.02
        upper = lower + 0.02
        return f"{lower:.2f}–{upper:.2f}"

    def _precise_calcium_band(self, v: float) -> str:
        lower = int(v / 10.0) * 10.0
        upper = lower + 10.0
        return f"{lower:.0f}–{upper:.0f}"

    def _precise_alkalinity_band(self, v: float) -> str:
        lower = int(v / 0.5) * 0.5
        upper = lower + 0.5
        return f"{lower:.1f}–{upper:.1f}"

    def _precise_magnesium_band(self, v: float) -> str:
        lower = int(v / 25.0) * 25.0
        upper = lower + 25.0
        return f"{lower:.0f}–{upper:.0f}"

    def _algae_coverage_band(self, v: float) -> str:
        return self._qual_band(v, [
            (0.0, "none"), (10.0, "trace"), (30.0, "light"),
            (60.0, "moderate"), (100.0, "heavy"),
        ])

    def _filter_condition_band(self) -> str:
        eff = self._equip().filter_efficiency
        if eff >= 0.7:
            return "good"
        elif eff >= 0.4:
            return "fair"
        else:
            return "poor"

    def _compute_total_bioload(self) -> float:
        total = 0.0
        for fish in self.config.fish:
            if fish.health_status != "dead":
                species = fish.species
                ref = FISH_REF.get(species, {})
                sizes = ref.get("sizes", {})
                bioload = min(sizes.values()) if sizes else 0.3
                total += bioload
        return total

    def _max_stocking_level(self) -> int:
        return int(self._bacteria().surface_area_factor * 4)

    def _processing_capacity(self) -> float:
        """Bacterial processing capacity for ammonia."""
        return (self._bacteria().ammonia_oxidizer_population / 100.0) * self._bacteria().surface_area_factor

    def _is_compatible(self, species: str) -> Optional[str]:
        """Check species compatibility with existing fish. Returns warning or None."""
        existing_species = [f.species for f in self.config.fish if f.health_status != "dead"]

        # Tang conflicts
        if species in TANG_SPECIES:
            for s in existing_species:
                if s in TANG_SPECIES:
                    return f"Warning: {species} may conflict with existing tang ({s})."

        # Sixline wrasse conflicts with other wrasses
        if species == "sixline_wrasse":
            for s in existing_species:
                if "wrasse" in s:
                    return f"Warning: Sixline Wrasse may conflict with {s}."

        # Royal gramma territorial with own kind
        if species == "royal_gramma" and any(s == "royal_gramma" for s in existing_species):
            return "Warning: Royal Gramma may be territorial with its own kind."

        # Dwarf angels may nip corals — compatibility warning if corals present
        if species in ("dwarf_angelfish_coral", "flame_angelfish") and len(self.config.coral) > 0:
            return "Warning: This angelfish may nip at corals."

        # Peaceful fish with semi-aggressive
        ref = FISH_REF.get(species, {})
        aggression = ref.get("aggression", "peaceful")
        for s in existing_species:
            s_ref = FISH_REF.get(s, {})
            s_agg = s_ref.get("aggression", "peaceful")
            if aggression == "peaceful" and s_agg in ("semi_aggressive",):
                return f"Warning: Peaceful {species} may be stressed by semi-aggressive {s}."

        return None

    def _check_coral_water_warning(self, species: str) -> Optional[str]:
        """Check if water params are suitable for a coral species. Returns warning or None."""
        ref = CORAL_REF.get(species)
        if not ref:
            return None
        coral_type = ref.get("type", "soft")
        warnings = []
        if coral_type == "SPS":
            if self._water().alkalinity_dkh < 7.0:
                warnings.append("alkalinity too low for SPS")
            if self._water().calcium_ppm < 400:
                warnings.append("calcium too low for SPS")
        elif coral_type == "LPS":
            if self._water().alkalinity_dkh < 6.0:
                warnings.append("alkalinity too low for LPS")
        if warnings:
            return "Water quality warning: " + "; ".join(warnings)
        return None

    def _is_in_target_range(self) -> bool:
        """Check if all water parameters are in the healthy target range."""
        w = self._water()
        t = self._tank()
        return (
            w.ammonia_ppm <= 0.25 and
            w.nitrite_ppm <= 0.5 and
            w.nitrate_ppm <= 20 and
            w.phosphate_ppm <= 0.10 and
            76.0 <= t.temperature_f <= 80.0 and
            34.0 <= t.salinity_ppt <= 36.0 and
            7.8 <= w.ph <= 8.5 and
            7.0 <= w.alkalinity_dkh <= 11.0 and
            380.0 <= w.calcium_ppm <= 450.0 and
            1250.0 <= w.magnesium_ppm <= 1400.0
        )

    # -----------------------------------------------------------------------
    # Tools
    # -----------------------------------------------------------------------

    @tool
    def inspect_tank(self) -> dict:
        """Returns a qualitative snapshot of the aquarium.

        Args:
            None

        Returns:
            Dictionary with day, temperature_f (integer rounded), salinity_ppt
            (integer rounded), algae_bloom_type, algae_coverage_pct (band),
            livestock_counts, consecutive_healthy_days, equipment_status,
            and last_event_log.
        """
        t = self._tank()
        alive_fish = [f for f in self.config.fish if f.health_status != "dead"]
        alive_coral = [c for c in self.config.coral if c.health_status != "dead"]
        alive_inverts = [i for i in self.config.invertebrates if i.is_alive]

        return {
            "day": t.day,
            "temperature_f": round(t.temperature_f),
            "salinity_ppt": round(t.salinity_ppt),
            "algae_bloom_type": t.algae_bloom_type,
            "algae_coverage_pct": self._algae_coverage_band(t.algae_coverage_pct),
            "livestock_counts": {
                "fish_count": len(alive_fish),
                "coral_count": len(alive_coral),
                "invert_count": len(alive_inverts),
                "total_deaths": t.total_deaths,
            },
            "consecutive_healthy_days": t.consecutive_healthy_days,
            "equipment_status": {
                "skimmer": "present" if self._equip().has_protein_skimmer else "absent",
                "filter_condition": self._filter_condition_band(),
                "live_rock_lbs": self._equip().has_live_rock_lbs,
            },
            "last_event_log": t.last_event_log,
        }

    @tool
    def test_water(self) -> dict:
        """Returns qualitative water parameter readings using a test kit metaphor.

        Args:
            None

        Returns:
            Dictionary with each parameter in qualitative bands.
            pH numeric to one decimal, temperature integer °F, salinity one decimal ppt.
        """
        w = self._water()
        t = self._tank()
        return {
            "ammonia": self._ammonia_band(w.ammonia_ppm),
            "nitrite": self._nitrite_band(w.nitrite_ppm),
            "nitrate": self._nitrate_band(w.nitrate_ppm),
            "phosphate": self._phosphate_band(w.phosphate_ppm),
            "alkalinity": self._alkalinity_band(w.alkalinity_dkh),
            "calcium": self._calcium_band(w.calcium_ppm),
            "magnesium": self._magnesium_band(w.magnesium_ppm),
            "ph": round(w.ph, 1),
            "temperature": round(t.temperature_f),
            "salinity": round(t.salinity_ppt, 1),
        }

    @tool
    def test_water_precise(self) -> dict:
        """Returns semi-quantitative readings at a cost of 10 budget.

        Args:
            None

        Returns:
            Dictionary with finer-grained parameter bands.
        """
        err = self._spend(10)
        if err:
            return {"error": err}
        w = self._water()
        t = self._tank()
        return {
            "ammonia": self._precise_ammonia_band(w.ammonia_ppm),
            "nitrite": self._precise_nitrite_band(w.nitrite_ppm),
            "nitrate": self._precise_nitrate_band(w.nitrate_ppm),
            "phosphate": self._precise_phosphate_band(w.phosphate_ppm),
            "alkalinity": self._precise_alkalinity_band(w.alkalinity_dkh),
            "calcium": self._precise_calcium_band(w.calcium_ppm),
            "magnesium": self._precise_magnesium_band(w.magnesium_ppm),
            "ph": round(w.ph, 1),
            "temperature": round(t.temperature_f),
            "salinity": round(t.salinity_ppt, 1),
        }

    @tool
    def add_fish(self, species: str, size: str = "medium") -> dict:
        """Attempts to introduce a fish to the tank.

        Args:
            species: Species key from reference data (e.g., 'ocellaris_clownfish').
            size: 'small', 'medium', or 'large'. Default 'medium'.

        Returns:
            Dictionary with fish_id, species, cost, compatibility_warning (if any).
        """
        err = self._is_active_or_dead()
        if err:
            return {"error": err}

        if species not in FISH_REF:
            return {"error": "Unknown species."}

        ref = FISH_REF[species]
        sizes = ref.get("sizes", {})
        if size not in sizes:
            size = list(sizes.keys())[0]

        cost = ref["cost"]
        err = self._spend(cost)
        if err:
            return {"error": err}

        # Check stocking level
        alive_fish_count = sum(1 for f in self.config.fish if f.health_status != "dead")
        max_stocking = self._max_stocking_level()
        if alive_fish_count >= max_stocking:
            self._tank().budget += cost  # Refund
            return {"error": "Tank cannot support more fish — ammonia risk too high."}

        t = self._tank()

        # Disease introduction — deterministic roll based on day and calls
        roll_seed = (t.day * 13 + t.total_calls * 7 + 11) % 100
        disease_introduced = False
        disease_incubation_days = 0
        disease_type = "ich"
        if not self._equip().has_quarantine_tank:
            disease_introduced = roll_seed < 15
        else:
            disease_introduced = roll_seed < 2

        if disease_introduced:
            disease_incubation_days = 3 + (roll_seed % 3)  # 3, 4, or 5
            disease_type = "ich" if (roll_seed // 3) % 2 == 0 else "velvet"

        # Compatibility check
        warning = self._is_compatible(species)
        initial_stress = 0.3 if warning else 0.1

        fish_id = self._next_fish_id(species)
        fish = Fish(
            fish_id=fish_id,
            species=species,
            size_cm=10.0 if size == "small" else (15.0 if size == "medium" else 20.0),
            health_status="healthy",
            stress_level=initial_stress,
            days_in_tank=0,
            hunger_level=0.0,
            last_fed_day=t.day,
        )
        self.config.fish.append(fish)

        # If disease introduced, record incubation info
        if disease_introduced:
            t.disease_incubations[fish_id] = {
                "appears_on_day": t.day + disease_incubation_days,
                "disease_type": disease_type,
            }

        result = {
            "fish_id": fish_id,
            "species": species,
            "cost": cost,
        }
        if warning:
            result["compatibility_warning"] = warning
        return result

    @tool
    def remove_fish(self, fish_id: str) -> dict:
        """Removes a fish from the tank (simulates rehoming).

        Args:
            fish_id: Fish ID to remove.

        Returns:
            Confirmation message.
        """
        err = self._is_active_or_dead()
        if err:
            return {"error": err}

        for i, fish in enumerate(self.config.fish):
            if fish.fish_id == fish_id:
                # If fish had disease, reduce transmission potential
                if fish.health_status in ("diseased_ich", "diseased_velvet"):
                    has_other_diseased = any(
                        f.health_status in ("diseased_ich", "diseased_velvet")
                        for f in self.config.fish if f.fish_id != fish_id
                    )
                    if not has_other_diseased:
                        self._tank().disease_active = False
                        self._tank().disease_type = None
                # Clean up incubations
                if fish_id in self._tank().disease_incubations:
                    del self._tank().disease_incubations[fish_id]
                self.config.fish.pop(i)
                return {"message": f"Fish {fish_id} removed from tank."}

        return {"error": "Fish not found."}

    @tool
    def add_coral(self, species: str) -> dict:
        """Introduces a coral to the tank.

        Args:
            species: Coral species key from reference data.

        Returns:
            Dictionary with coral_id, cost, water_quality_warning (if any).
        """
        err = self._is_active_or_dead()
        if err:
            return {"error": err}

        if species not in CORAL_REF:
            return {"error": "Unknown coral species."}

        ref = CORAL_REF[species]
        cost = ref["cost"]
        err = self._spend(cost)
        if err:
            return {"error": err}

        warning = self._check_coral_water_warning(species)
        initial_health = "stressed" if warning else "healthy"

        coral_id = self._next_coral_id(species)
        coral = Coral(
            coral_id=coral_id,
            species=species,
            health_status=initial_health,
            growth_pct=0.0,
            color_quality="good",
            coral_type=ref["type"],
        )
        self.config.coral.append(coral)

        result = {
            "coral_id": coral_id,
            "cost": cost,
        }
        if warning:
            result["water_quality_warning"] = warning
        return result

    @tool
    def add_invert(self, species: str) -> dict:
        """Introduces a cleanup crew invertebrate.

        Args:
            species: Invertebrate species key.

        Returns:
            Dictionary with invert_id and cost.
        """
        err = self._is_active_or_dead()
        if err:
            return {"error": err}

        if species not in INVERT_REF:
            return {"error": "Unknown invertebrate species."}

        ref = INVERT_REF[species]
        cost = ref["cost"]
        err = self._spend(cost)
        if err:
            return {"error": err}

        invert_id = self._next_invert_id(species)
        invert = Invertebrate(
            invert_id=invert_id,
            species=species,
            is_alive=True,
            algae_consumption_rate=ref["algae_rate"],
        )
        self.config.invertebrates.append(invert)

        return {"invert_id": invert_id, "cost": cost}

    @tool
    def feed_fish(self, amount: str = "normal") -> dict:
        """Feeds the fish.

        Args:
            amount: 'light', 'normal', or 'heavy'. Default 'normal'.

        Returns:
            Confirmation with amount.
        """
        err = self._is_active_or_dead()
        if err:
            return {"error": err}

        if amount not in ("light", "normal", "heavy"):
            amount = "normal"

        # Reset all fish hunger to 0
        for fish in self.config.fish:
            if fish.health_status != "dead":
                fish.hunger_level = 0.0
                fish.last_fed_day = self._tank().day

        # Add nutrients based on feeding amount
        ammonia_production = {"light": 0.1, "normal": 0.3, "heavy": 0.8}[amount]
        phosphate_add = 0.02 if amount == "heavy" else 0.0

        t = self._tank()
        t.pending_ammonia += ammonia_production
        t.last_feed_day = t.day
        t.feeding_amount = amount

        if phosphate_add > 0:
            self._water().phosphate_ppm = min(5.0, self._water().phosphate_ppm + phosphate_add)

        # Warn if no fish
        alive_fish = [f for f in self.config.fish if f.health_status != "dead"]
        msg = f"Fish fed ({amount} amount)."
        if not alive_fish:
            msg += " Warning: No fish in tank — food will decay and add nutrients."
        return {"message": msg, "amount": amount}

    @tool
    def change_water(self, percentage: int = 20) -> dict:
        """Performs a partial water change.

        Args:
            percentage: 10, 20, or 30 percent. Default 20.

        Returns:
            Confirmation with cost and qualitative before/after on nitrate.
        """
        err = self._is_active_or_dead()
        if err:
            return {"error": err}

        if percentage not in (10, 20, 30):
            return {"error": "Percentage must be 10, 20, or 30."}

        cost = 5 * (percentage // 10)
        err = self._spend(cost)
        if err:
            return {"error": err}

        w = self._water()
        t = self._tank()
        factor = percentage / 100.0

        nitrate_before = self._nitrate_band(w.nitrate_ppm)

        # Reduce nitrate and phosphate
        w.nitrate_ppm = max(0, w.nitrate_ppm * (1 - factor))
        w.phosphate_ppm = max(0, w.phosphate_ppm * (1 - factor))

        # Dilute other toxins proportionally
        w.ammonia_ppm = max(0, w.ammonia_ppm * (1 - factor))
        w.nitrite_ppm = max(0, w.nitrite_ppm * (1 - factor))

        # Replenish calcium, alkalinity, magnesium by 5% of deficit from target ranges
        alk_deficit = max(0, 8.0 - w.alkalinity_dkh)
        w.alkalinity_dkh = min(16.0, w.alkalinity_dkh + alk_deficit * 0.05)

        ca_deficit = max(0, 420.0 - w.calcium_ppm)
        w.calcium_ppm = min(500.0, w.calcium_ppm + ca_deficit * 0.05)

        mg_deficit = max(0, 1350.0 - w.magnesium_ppm)
        w.magnesium_ppm = min(1600.0, w.magnesium_ppm + mg_deficit * 0.05)

        # Fish stress from water change
        stress_add = 0.05 * (percentage / 10)
        for fish in self.config.fish:
            if fish.health_status != "dead":
                fish.stress_level = min(1.0, fish.stress_level + stress_add)

        nitrate_after = self._nitrate_band(w.nitrate_ppm)

        return {
            "message": f"Water change {percentage}% completed.",
            "cost": cost,
            "nitrate_before": nitrate_before,
            "nitrate_after": nitrate_after,
        }

    @tool
    def adjust_temperature(self, target_f: float) -> dict:
        """Sets heater temperature.

        Args:
            target_f: Target temperature in °F (72–84).

        Returns:
            Confirmation message.
        """
        err = self._is_active_or_dead()
        if err:
            return {"error": err}

        if target_f < 72 or target_f > 84:
            return {"error": "Temperature must be between 72 and 84°F."}

        current = self._tank().temperature_f
        diff = abs(target_f - current)

        if diff > 2:
            stress_add = 0.1 * (diff - 2)
            for fish in self.config.fish:
                if fish.health_status != "dead":
                    fish.stress_level = min(1.0, fish.stress_level + stress_add)

        self._tank().temperature_f = target_f
        return {"message": f"Temperature set to {target_f}°F."}

    @tool
    def adjust_lighting(self, photoperiod_hours: int = 8, intensity: str = "medium") -> dict:
        """Sets light photoperiod and intensity.

        Args:
            photoperiod_hours: Hours of light per day (4–16). Default 8.
            intensity: 'low', 'medium', or 'high'. Default 'medium'.

        Returns:
            Confirmation message.
        """
        err = self._is_active_or_dead()
        if err:
            return {"error": err}

        if photoperiod_hours < 4 or photoperiod_hours > 16:
            return {"error": "Photoperiod must be 4–16 hours."}
        if intensity not in ("low", "medium", "high"):
            return {"error": "Intensity must be low, medium, or high."}

        self._tank().light_photoperiod_hours = photoperiod_hours
        self._tank().light_intensity = intensity
        return {"message": f"Lighting set to {photoperiod_hours}h at {intensity} intensity."}

    @tool
    def add_equipment(self, equipment_type: str) -> dict:
        """Purchases and installs equipment.

        Args:
            equipment_type: Equipment type key.

        Returns:
            Confirmation with cost.
        """
        err = self._is_active_or_dead()
        if err:
            return {"error": err}

        costs = {
            "protein_skimmer": 50,
            "live_rock_10lbs": 30,
            "live_rock_20lbs": 55,
            "sand_bed": 25,
            "quarantine_tank": 35,
            "bio_media": 20,
        }

        if equipment_type not in costs:
            return {"error": f"Unknown equipment type: {equipment_type}"}

        cost = costs[equipment_type]
        err = self._spend(cost)
        if err:
            return {"error": err}

        e = self._equip()
        b = self._bacteria()

        if equipment_type == "protein_skimmer":
            if e.has_protein_skimmer:
                self._tank().budget += cost
                return {"error": "Equipment already installed."}
            e.has_protein_skimmer = True
            e.skimmer_efficiency = 1.0

        elif equipment_type == "live_rock_10lbs":
            e.has_live_rock_lbs += 10
            b.surface_area_factor = min(2.0, b.surface_area_factor + 0.3)

        elif equipment_type == "live_rock_20lbs":
            e.has_live_rock_lbs += 20
            b.surface_area_factor = min(2.0, b.surface_area_factor + 0.6)

        elif equipment_type == "sand_bed":
            if e.has_sand_bed:
                self._tank().budget += cost
                return {"error": "Equipment already installed."}
            e.has_sand_bed = True
            b.surface_area_factor = min(2.0, b.surface_area_factor + 0.1)

        elif equipment_type == "quarantine_tank":
            if e.has_quarantine_tank:
                self._tank().budget += cost
                return {"error": "Equipment already installed."}
            e.has_quarantine_tank = True

        elif equipment_type == "bio_media":
            if e.has_bio_media:
                self._tank().budget += cost
                return {"error": "Equipment already installed."}
            e.has_bio_media = True
            b.surface_area_factor = min(2.0, b.surface_area_factor + 0.2)

        return {"message": f"{equipment_type} installed.", "cost": cost}

    @tool
    def clean_equipment(self, item: str) -> dict:
        """Cleans filter or protein skimmer.

        Args:
            item: 'filter' or 'skimmer'.

        Returns:
            Confirmation message.
        """
        err = self._is_active_or_dead()
        if err:
            return {"error": err}

        if item not in ("filter", "skimmer"):
            return {"error": "Item must be filter or skimmer."}

        # Max 1 maintenance action per day
        t = self._tank()
        if t.last_maintenance_day == t.day:
            return {"error": "Already performed maintenance today."}

        t.last_maintenance_day = t.day

        if item == "filter":
            self._equip().filter_efficiency = 0.8
        else:  # skimmer
            self._equip().skimmer_efficiency = 1.0

        return {"message": f"{item} cleaned."}

    @tool
    def dose_supplement(self, supplement: str, amount: str = "standard") -> dict:
        """Doses a chemical supplement.

        Args:
            supplement: 'alkalinity', 'calcium', 'magnesium', 'bacteria_starter'.
            amount: 'light', 'standard', 'heavy'. Default 'standard'.

        Returns:
            Confirmation with before/after qualitative.
        """
        err = self._is_active_or_dead()
        if err:
            return {"error": err}

        if supplement not in ("alkalinity", "calcium", "magnesium", "bacteria_starter"):
            return {"error": "Unknown supplement."}

        if amount not in ("light", "standard", "heavy"):
            amount = "standard"

        effects = {
            "alkalinity": {"light": 0.5, "standard": 1.0, "heavy": 2.0},
            "calcium": {"light": 10, "standard": 20, "heavy": 40},
            "magnesium": {"light": 15, "standard": 30, "heavy": 60},
        }

        costs_map = {
            "alkalinity": {"light": 5, "standard": 8, "heavy": 12},
            "calcium": {"light": 5, "standard": 8, "heavy": 12},
            "magnesium": {"light": 5, "standard": 8, "heavy": 12},
            "bacteria_starter": {"light": 15, "standard": 15, "heavy": 15},
        }

        cost = costs_map[supplement][amount]
        err = self._spend(cost)
        if err:
            return {"error": err}

        w = self._water()
        b = self._bacteria()
        t = self._tank()

        result = {}

        if supplement == "alkalinity":
            before = self._alkalinity_band(w.alkalinity_dkh)
            w.alkalinity_dkh = min(16.0, w.alkalinity_dkh + effects["alkalinity"][amount])
            after = self._alkalinity_band(w.alkalinity_dkh)
            t.alkalinity_dosed_day = t.day
            result = {"message": f"Alkalinity dosed ({amount}).", "before": before, "after": after}

        elif supplement == "calcium":
            before = self._calcium_band(w.calcium_ppm)
            w.calcium_ppm = min(500.0, w.calcium_ppm + effects["calcium"][amount])
            after = self._calcium_band(w.calcium_ppm)
            t.calcium_dosed_day = t.day
            result = {"message": f"Calcium dosed ({amount}).", "before": before, "after": after}

        elif supplement == "magnesium":
            before = self._magnesium_band(w.magnesium_ppm)
            w.magnesium_ppm = min(1600.0, w.magnesium_ppm + effects["magnesium"][amount])
            after = self._magnesium_band(w.magnesium_ppm)
            result = {"message": f"Magnesium dosed ({amount}).", "before": before, "after": after}

        elif supplement == "bacteria_starter":
            b.ammonia_oxidizer_population = min(1000.0, b.ammonia_oxidizer_population + 50)
            b.nitrite_oxidizer_population = min(1000.0, b.nitrite_oxidizer_population + 30)
            result = {"message": "Bacteria starter dosed.", "ammonia_oxidizer_added": 50, "nitrite_oxidizer_added": 30}

        # Check precipitation (if both calcium and alkalinity dosed on same day)
        if (t.alkalinity_dosed_day == t.day and t.calcium_dosed_day == t.day and
                supplement in ("calcium", "alkalinity")):
            if w.alkalinity_dkh > 10 and w.calcium_ppm > 450:
                # Precipitation!
                w.alkalinity_dkh = max(2.0, w.alkalinity_dkh - 2.0)
                w.calcium_ppm = max(200.0, w.calcium_ppm - 40)
                t.cloudy_water_until_day = t.day + 1
                result["precipitation_event"] = True
                result["message"] += " Warning: Precipitation occurred — water turned cloudy."

        return result

    @tool
    def advance_time(self, days: int = 1) -> dict:
        """Advances the simulation by days.

        Args:
            days: Number of days to advance (1–7). Default 1.

        Returns:
            Dictionary with new day, events, deaths, disease_status_change,
            and consecutive_healthy_days.
        """
        err = self._is_active_or_dead()
        if err:
            return {"error": err}

        if days < 1 or days > 7:
            return {"error": "Days must be 1–7."}

        t = self._tank()
        w = self._water()
        b = self._bacteria()
        e = self._equip()

        all_events = []
        all_deaths = []
        disease_changed = False

        for _ in range(days):
            day_events = []
            day_deaths = []
            sim_day = t.day  # The day being simulated (before increment)

            # --- 1. Fish metabolism ---
            for fish in self.config.fish:
                if fish.health_status == "dead":
                    continue
                species = fish.species
                ref = FISH_REF.get(species, {})
                sizes = ref.get("sizes", {})
                bioload = min(sizes.values()) if sizes else 0.3
                # Hunger multiplier
                hunger_mult = 1.5 if fish.hunger_level > 0.5 else 1.0
                ammonia_produced = bioload * hunger_mult
                t.pending_ammonia += ammonia_produced

            # --- 2. Uneaten food decay (pending ammonia from feeding already added) ---

            # --- 3. Ammonia processing ---
            # Convert pending ammonia to actual ammonia
            if t.pending_ammonia > 0:
                w.ammonia_ppm = min(10.0, w.ammonia_ppm + t.pending_ammonia)
                t.pending_ammonia = 0.0

            # Ammonia oxidizers process ammonia -> nitrite
            ammonia_process_rate = b.ammonia_oxidizer_population / 100.0
            ammonia_processed = min(w.ammonia_ppm, ammonia_process_rate)
            w.ammonia_ppm = max(0.0, w.ammonia_ppm - ammonia_processed)
            w.nitrite_ppm = min(10.0, w.nitrite_ppm + ammonia_processed)

            # Ammonia oxidizer growth: depends on available ammonia
            if w.ammonia_ppm > 0 or ammonia_processed > 0:
                growth_factor = min(w.ammonia_ppm + ammonia_processed, 2.0) / 2.0
                b.ammonia_oxidizer_population = min(1000.0,
                    b.ammonia_oxidizer_population + b.ammonia_oxidizer_population * 0.05 * growth_factor)

            # --- 4. Nitrite processing ---
            nitrite_process_rate = b.nitrite_oxidizer_population / 150.0
            nitrite_processed = min(w.nitrite_ppm, nitrite_process_rate)
            w.nitrite_ppm = max(0.0, w.nitrite_ppm - nitrite_processed)
            w.nitrate_ppm = min(100.0, w.nitrate_ppm + nitrite_processed)

            # Nitrite oxidizer growth: depends on available nitrite
            if w.nitrite_ppm > 0 or nitrite_processed > 0:
                growth_factor = min(w.nitrite_ppm + nitrite_processed, 2.0) / 2.0
                b.nitrite_oxidizer_population = min(1000.0,
                    b.nitrite_oxidizer_population + b.nitrite_oxidizer_population * 0.03 * growth_factor)

            # --- 5. Bacterial die-off ---
            if w.ammonia_ppm < 0.1 and len([f for f in self.config.fish if f.health_status != "dead"]) == 0:
                b.ammonia_oxidizer_population *= 0.9
            if w.nitrite_ppm < 0.1:
                b.nitrite_oxidizer_population *= 0.92

            # Update biofilm maturity
            b.biofilm_maturity = min(1.0, (b.ammonia_oxidizer_population + b.nitrite_oxidizer_population) / 2000.0)

            # --- 6. Coral consumption ---
            for coral in self.config.coral:
                if coral.health_status == "dead":
                    continue
                ref = CORAL_REF.get(coral.species, {})
                alk_consumption = ref.get("alk_consumption", 0.02)
                ca_consumption = ref.get("ca_consumption", 0.5)
                w.alkalinity_dkh = max(2.0, w.alkalinity_dkh - alk_consumption)
                w.calcium_ppm = max(200.0, w.calcium_ppm - ca_consumption)
                # Magnesium decreases by 0.3 per dKH consumed
                w.magnesium_ppm = max(1000.0, w.magnesium_ppm - 0.3 * alk_consumption)

            # --- 7. Algae dynamics ---
            if w.nitrate_ppm > 20 or w.phosphate_ppm > 0.10:
                if t.light_photoperiod_hours > 8:
                    intensity_factor = {"low": 0.5, "medium": 1.0, "high": 1.5}[t.light_intensity]
                    growth = (w.nitrate_ppm / 50.0 + w.phosphate_ppm / 0.2) * (t.light_photoperiod_hours / 12.0) * intensity_factor * 0.5
                    t.algae_coverage_pct = min(100.0, t.algae_coverage_pct + growth)

            # Invert consumption
            for invert in self.config.invertebrates:
                if invert.is_alive:
                    t.algae_coverage_pct = max(0.0, t.algae_coverage_pct - invert.algae_consumption_rate)

            # Bloom type transitions
            if t.algae_coverage_pct > 30:
                if t.algae_bloom_type is None:
                    if t.day < 30:
                        t.algae_bloom_type = "diatoms"
                        day_events.append("Diatom bloom developing on surfaces.")
                    else:
                        t.algae_bloom_type = "green_hair"
                        day_events.append("Green hair algae spreading on rockwork.")
                elif t.algae_bloom_type == "diatoms" and t.day >= 30:
                    t.algae_bloom_type = "green_hair"
                    day_events.append("Diatoms receding; green hair algae taking over.")
                elif t.algae_bloom_type == "green_hair" and t.algae_coverage_pct > 60:
                    t.algae_bloom_type = "cyanobacteria"
                    day_events.append("Cyanobacteria bloom forming — red slimy mat.")

            # --- 8. Disease progression ---
            if t.disease_active:
                # Spread to healthy fish — 10% per day
                for fish in self.config.fish:
                    if fish.health_status == "healthy":
                        spread_roll = (sim_day * 17 + len(self.config.fish)) % 100
                        if spread_roll < 10:
                            fish.health_status = f"diseased_{t.disease_type}"
                            fish.stress_level = min(1.0, fish.stress_level + 0.2)
                            day_events.append(f"{fish.fish_id} showing signs of {t.disease_type}.")
                            disease_changed = True

            # Check for new disease symptoms from incubating fish
            incubations = t.disease_incubations
            remove_incubations = []
            for fish_id, info in list(incubations.items()):
                if sim_day >= info["appears_on_day"]:
                    for fish in self.config.fish:
                        if fish.fish_id == fish_id and fish.health_status == "healthy":
                            fish.health_status = f"diseased_{info['disease_type']}"
                            fish.stress_level = min(1.0, fish.stress_level + 0.2)
                            t.disease_active = True
                            t.disease_type = info["disease_type"]
                            disease_changed = True
                            if info['disease_type'] == 'ich':
                                day_events.append(f"{fish_id} showing symptoms of ich — white spots visible.")
                            else:
                                day_events.append(f"{fish_id} showing gold dust sheen — velvet disease.")
                            break
                    remove_incubations.append(fish_id)
            for fid in remove_incubations:
                del incubations[fid]

            # --- 9. Fish stress updates ---
            for fish in self.config.fish:
                if fish.health_status == "dead":
                    continue
                # From water quality
                if w.ammonia_ppm > 0.2:
                    fish.stress_level = min(1.0, fish.stress_level + 0.1)
                if w.nitrite_ppm > 0.5:
                    fish.stress_level = min(1.0, fish.stress_level + 0.05)
                # From temperature
                if t.temperature_f < 76 or t.temperature_f > 80:
                    fish.stress_level = min(1.0, fish.stress_level + 0.05 * abs(t.temperature_f - 78))
                # Recovery if conditions good
                if w.ammonia_ppm <= 0.2 and w.nitrite_ppm <= 0.5 and 76 <= t.temperature_f <= 80:
                    fish.stress_level = max(0.0, fish.stress_level - 0.02)
                # Stress from disease
                if "diseased" in fish.health_status:
                    fish.stress_level = min(1.0, fish.stress_level + 0.1)
                # Stress from hunger
                if fish.hunger_level >= 0.7:
                    fish.stress_level = min(1.0, fish.stress_level + 0.05)
                # Death check
                if fish.stress_level >= 1.0:
                    fish.health_status = "dead"
                    day_deaths.append(fish.fish_id)
                    t.total_deaths += 1
                    t.consecutive_healthy_days = 0
                    day_events.append(f"{fish.fish_id} has died from stress.")

            # --- 10. Evaporation ---
            t.salinity_ppt = min(40.0, t.salinity_ppt + 0.1)

            # --- 11. pH drift ---
            w.ph = max(7.6, w.ph - 0.01)
            # Protein skimmer reverses pH drift
            if e.has_protein_skimmer and e.skimmer_efficiency > 0:
                w.ph = min(8.6, w.ph + 0.01)

            # --- 12. Hunger ---
            fed_on_sim_day = (t.last_feed_day == sim_day)
            for fish in self.config.fish:
                if fish.health_status == "dead":
                    continue
                # Check if fed on this simulated day
                if fed_on_sim_day and fish.last_fed_day == sim_day:
                    # Was fed today — no hunger increase
                    pass
                else:
                    fish.hunger_level = min(1.0, fish.hunger_level + 0.2)
                    if fish.hunger_level >= 0.7:
                        fish.stress_level = min(1.0, fish.stress_level + 0.05)
                        if fish.stress_level >= 0.7:
                            day_events.append(f"{fish.fish_id} appears stressed from hunger.")
                    if fish.hunger_level >= 1.0:
                        fish.health_status = "dead"
                        day_deaths.append(fish.fish_id)
                        t.total_deaths += 1
                        t.consecutive_healthy_days = 0
                        day_events.append(f"{fish.fish_id} has starved to death.")

            # --- 13. Skimmer effects ---
            if e.has_protein_skimmer and e.skimmer_efficiency > 0:
                w.nitrate_ppm = max(0, w.nitrate_ppm - 0.5 * e.skimmer_efficiency)
                w.phosphate_ppm = max(0, w.phosphate_ppm - 0.005 * e.skimmer_efficiency)
                e.skimmer_efficiency = max(0, e.skimmer_efficiency - 0.05)

            # --- 14. Sand bed denitrification ---
            if e.has_sand_bed:
                w.nitrate_ppm = max(0, w.nitrate_ppm - 1.0)

            # --- 15. Temperature drift ---
            ambient = 76.0
            if e.has_heater:
                # Heater maintains within 1°F of setpoint
                if abs(t.temperature_f - ambient) > 1:
                    if t.temperature_f > ambient:
                        t.temperature_f = max(ambient, t.temperature_f - 0.3)
                    else:
                        t.temperature_f = min(ambient, t.temperature_f + 0.3)
            else:
                # No heater — drift faster
                if t.temperature_f > ambient:
                    t.temperature_f = max(ambient, t.temperature_f - 0.5)
                else:
                    t.temperature_f = min(ambient, t.temperature_f + 0.5)

            # --- 16. Magnesium threshold check (R3) ---
            if w.magnesium_ppm < 1200 and sim_day >= 0:
                # Spontaneous precipitation of calcium and alkalinity
                if w.calcium_ppm > 200 and w.alkalinity_dkh > 2:
                    precip_ca = min(40.0, w.calcium_ppm - 200.0)
                    precip_alk = min(2.0, w.alkalinity_dkh - 2.0)
                    w.calcium_ppm = max(200.0, w.calcium_ppm - precip_ca)
                    w.alkalinity_dkh = max(2.0, w.alkalinity_dkh - precip_alk)
                    t.cloudy_water_until_day = sim_day + 1
                    day_events.append(
                        f"Water turned cloudy — calcium ({precip_ca:.0f} ppm) and alkalinity "
                        f"({precip_alk:.1f} dKH) precipitated out. Magnesium is low."
                    )

            # --- 17. Bioload vs bacterial capacity check (C1) ---
            total_bioload = sum(
                min(FISH_REF.get(f.species, {}).get("sizes", {}).values(), default=0.3)
                for f in self.config.fish if f.health_status != "dead"
            )
            capacity = self._processing_capacity()
            if total_bioload > capacity and capacity > 0:
                # Excess bioload creates additional ammonia
                excess = total_bioload - capacity
                t.pending_ammonia += excess * 0.1

            # Filter efficiency decay
            e.filter_efficiency = max(0, e.filter_efficiency - 0.05)

            # --- 18. Check win condition ---
            any_death_today = len(day_deaths) > 0
            if not any_death_today and self._is_in_target_range():
                t.consecutive_healthy_days += 1
                day_events.append(f"Day {sim_day}: Water parameters in range — {t.consecutive_healthy_days} consecutive healthy days.")

            # --- 19. Budget subsidies ---
            if sim_day == 30 or sim_day == 60:
                t.budget += 100
                day_events.append(f"Subsidy received: +100 budget (day {sim_day}).")

            # Water clarity recovery
            if t.cloudy_water_until_day <= sim_day:
                pass  # No longer cloudy (already processed)

            # Increment day
            t.day += 1

            # Collect events
            all_events.extend(day_events)
            all_deaths.extend(day_deaths)

            # Check for ammonia/nitrite spikes for event log
            if w.ammonia_ppm > 0.5:
                all_events.append(f"Ammonia spike detected: {self._ammonia_band(w.ammonia_ppm)}")
            if w.nitrite_ppm > 0.5:
                all_events.append(f"Nitrite rising: {self._nitrite_band(w.nitrite_ppm)}")
            if w.nitrate_ppm > 20:
                all_events.append(f"Nitrate elevated: {self._nitrate_band(w.nitrate_ppm)} — water change may be needed.")

            # Check if all fish dead — end episode
            alive_fish = [f for f in self.config.fish if f.health_status != "dead"]
            if len(alive_fish) == 0 and len(self.config.fish) > 0:
                all_events.append("All fish have died. Episode over.")
                t.is_active = False
                break

            # Check win condition: 30 consecutive healthy days AND day >= 30
            if t.consecutive_healthy_days >= 30 and t.day >= 30:
                all_events.append("SUCCESS — Reef ecosystem stable for 30 consecutive days!")
                t.is_active = False
                break

        t.last_event_log = all_events[-10:] if len(all_events) > 10 else all_events[:]

        return {
            "day": t.day,
            "events": all_events,
            "deaths": all_deaths,
            "disease_status_change": disease_changed,
            "consecutive_healthy_days": t.consecutive_healthy_days,
        }

    @tool
    def add_live_rock(self, pounds: int) -> dict:
        """Alias/convenience for add_equipment('live_rock_10lbs' or 'live_rock_20lbs').

        Args:
            pounds: '10' or '20' for 10 lbs or 20 lbs.

        Returns:
            Confirmation with cost.
        """
        if pounds == 10:
            return self.add_equipment("live_rock_10lbs")
        elif pounds == 20:
            return self.add_equipment("live_rock_20lbs")
        else:
            return {"error": "Pounds must be 10 or 20."}

    @tool
    def declare_success(self) -> dict:
        """Attempts to win the episode.

        Args:
            None

        Returns:
            Success or failure message.
        """
        t = self._tank()
        if t.consecutive_healthy_days >= 30 and t.day >= 30:
            t.is_active = False
            return {"message": "SUCCESS — Reef ecosystem stable for 30 consecutive days."}
        else:
            reasons = []
            if t.consecutive_healthy_days < 30:
                reasons.append(f"Only {t.consecutive_healthy_days} consecutive healthy days (need 30).")
            if t.day < 30:
                reasons.append(f"Only day {t.day} (need at least day 30).")
            return {"message": "Cannot declare success: " + "; ".join(reasons)}


TOOL_CLASS = DeepBlue

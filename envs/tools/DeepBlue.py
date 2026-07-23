"""
DeepBlue — A Marine Aquarium Ecosystem Simulation

A closed aquatic ecosystem management environment where the agent must establish
a stable reef over 90 simulated days, discovering hidden biogeochemical cycles.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Tuple
import random

from src.utils.decorator import tool

# ═══════════════════════════════════════════════════════════════════════════
# Reference Data
# ═══════════════════════════════════════════════════════════════════════════

FISH_REFERENCE = {
    "ocellaris_clownfish":        {"name": "Ocellaris Clownfish",      "size_options": ("small", "medium"), "bioload": 0.6, "cost": 25,  "aggression": "peaceful",       "tank_min": 20, "notes": "Hardy beginner fish"},
    "blue_green_chromis":         {"name": "Blue Green Chromis",       "size_options": ("small",),           "bioload": 0.3, "cost": 15,  "aggression": "peaceful_school", "tank_min": 30, "notes": "Schooling; needs 3+"},
    "yellow_tang":                {"name": "Yellow Tang",              "size_options": ("medium", "large"),  "bioload": 1.2, "cost": 60,  "aggression": "semi_aggressive",  "tank_min": 75, "notes": "Conflicts with other tangs"},
    "firefish":                   {"name": "Firefish",                 "size_options": ("small",),           "bioload": 0.3, "cost": 30,  "aggression": "peaceful",        "tank_min": 20, "notes": "Shy; needs hiding spots"},
    "royal_gramma":               {"name": "Royal Gramma",             "size_options": ("small",),           "bioload": 0.3, "cost": 35,  "aggression": "peaceful",        "tank_min": 20, "notes": "Territorial with own kind"},
    "pajama_cardinal":            {"name": "Pajama Cardinal",          "size_options": ("small",),           "bioload": 0.3, "cost": 25,  "aggression": "peaceful",        "tank_min": 25, "notes": "Schooling; needs 2+"},
    "bangaii_cardinal":           {"name": "Banggai Cardinal",         "size_options": ("small",),           "bioload": 0.3, "cost": 30,  "aggression": "peaceful",        "tank_min": 25, "notes": "Can be kept in pairs"},
    "clown_goby":                 {"name": "Clown Goby",               "size_options": ("small",),           "bioload": 0.3, "cost": 20,  "aggression": "peaceful",        "tank_min": 10, "notes": "Nano-friendly"},
    "neon_goby":                  {"name": "Neon Goby",                "size_options": ("small",),           "bioload": 0.3, "cost": 20,  "aggression": "peaceful",        "tank_min": 10, "notes": "Cleaner fish"},
    "sixline_wrasse":             {"name": "Sixline Wrasse",           "size_options": ("small",),           "bioload": 0.3, "cost": 35,  "aggression": "semi_aggressive",  "tank_min": 30, "notes": "Aggressive toward other wrasses"},
    "dwarf_angelfish_coral":      {"name": "Coral Beauty Angelfish",   "size_options": ("small", "medium"), "bioload": 0.6, "cost": 50,  "aggression": "semi_aggressive",  "tank_min": 55, "notes": "May nip at corals"},
    "flame_angelfish":            {"name": "Flame Angelfish",          "size_options": ("small", "medium"), "bioload": 0.6, "cost": 70,  "aggression": "semi_aggressive",  "tank_min": 55, "notes": "May nip at LPS corals"},
    "lawnmower_blenny":           {"name": "Lawnmower Blenny",         "size_options": ("small",),           "bioload": 0.3, "cost": 30,  "aggression": "peaceful",        "tank_min": 20, "notes": "Eats algae"},
    "watchman_goby":              {"name": "Watchman Goby",            "size_options": ("small",),           "bioload": 0.3, "cost": 25,  "aggression": "peaceful",        "tank_min": 20, "notes": "Pair with pistol shrimp"},
    "percula_clownfish":          {"name": "Percula Clownfish",        "size_options": ("small", "medium"), "bioload": 0.6, "cost": 35,  "aggression": "peaceful",        "tank_min": 20, "notes": "Similar to ocellaris"},
    "foxface_rabbitfish":         {"name": "Foxface Rabbitfish",       "size_options": ("medium", "large"),  "bioload": 1.2, "cost": 55,  "aggression": "peaceful",        "tank_min": 70, "notes": "Venomous spines; eats algae"},
    "kole_tang":                  {"name": "Kole Tang",                "size_options": ("medium",),          "bioload": 0.8, "cost": 65,  "aggression": "semi_aggressive",  "tank_min": 70, "notes": "Conflicts with other tangs"},
    "blue_hippo_tang":            {"name": "Blue Hippo Tang",          "size_options": ("medium", "large"),  "bioload": 1.2, "cost": 80,  "aggression": "semi_aggressive",  "tank_min": 100,"notes": "Conflicts with other tangs"},
    "dragonet_mandarin":          {"name": "Mandarin Dragonet",        "size_options": ("small",),           "bioload": 0.3, "cost": 40,  "aggression": "peaceful",        "tank_min": 30, "notes": "Requires established pod population"},
    "engineer_goby":              {"name": "Engineer Goby",            "size_options": ("medium",),          "bioload": 0.6, "cost": 20,  "aggression": "peaceful",        "tank_min": 40, "notes": "Sand sifter"},
}

CORAL_REFERENCE = {
    "hammer_coral":       {"name": "Hammer Coral",       "type": "LPS",       "cost": 45, "alk_consumption": 0.1,  "ca_consumption": 2,   "light": "medium",     "notes": "Moderate difficulty"},
    "torch_coral":        {"name": "Torch Coral",        "type": "LPS",       "cost": 50, "alk_consumption": 0.1,  "ca_consumption": 2,   "light": "medium",     "notes": "Aggressive sweeper tentacles"},
    "frogspawn":          {"name": "Frogspawn Coral",    "type": "LPS",       "cost": 45, "alk_consumption": 0.1,  "ca_consumption": 2,   "light": "medium",     "notes": "Similar to hammer"},
    "zoanthid":           {"name": "Zoanthids",          "type": "zoanthid",  "cost": 20, "alk_consumption": 0.02, "ca_consumption": 0.5, "light": "low-medium", "notes": "Easy beginner coral"},
    "mushroom":           {"name": "Mushroom Coral",     "type": "soft",      "cost": 15, "alk_consumption": 0.02, "ca_consumption": 0.5, "light": "low",        "notes": "Very hardy"},
    "kenya_tree":         {"name": "Kenya Tree Coral",   "type": "soft",      "cost": 20, "alk_consumption": 0.02, "ca_consumption": 0.5, "light": "low-medium", "notes": "Fast growing, invasive"},
    "green_star_polyp":   {"name": "Green Star Polyps",  "type": "soft",      "cost": 20, "alk_consumption": 0.02, "ca_consumption": 0.5, "light": "medium",     "notes": "Carpeting coral"},
    "acropora_staghorn":  {"name": "Acropora Staghorn",  "type": "SPS",       "cost": 65, "alk_consumption": 0.2,  "ca_consumption": 4,   "light": "high",       "notes": "Difficult; needs stable params"},
    "montipora_cap":      {"name": "Montipora Caps",     "type": "SPS",       "cost": 50, "alk_consumption": 0.2,  "ca_consumption": 4,   "light": "high",       "notes": "Plate-growing; moderate SPS"},
    "birdnest":           {"name": "Birdnest Coral",     "type": "SPS",       "cost": 55, "alk_consumption": 0.2,  "ca_consumption": 4,   "light": "high",       "notes": "Branching SPS"},
    "acan":               {"name": "Acan Lords",         "type": "LPS",       "cost": 40, "alk_consumption": 0.1,  "ca_consumption": 2,   "light": "low-medium", "notes": "Fleshy polyp coral"},
    "favites":            {"name": "Favites Brain Coral","type": "LPS",       "cost": 35, "alk_consumption": 0.1,  "ca_consumption": 2,   "light": "medium",     "notes": "Encrusting brain coral"},
    "goniopora":          {"name": "Goniopora",          "type": "LPS",       "cost": 60, "alk_consumption": 0.15, "ca_consumption": 3,   "light": "medium",     "notes": "Flower pot coral; difficult"},
    "duncanopsammia":     {"name": "Duncan Coral",       "type": "LPS",       "cost": 35, "alk_consumption": 0.1,  "ca_consumption": 2,   "light": "medium",     "notes": "Branching; grows well"},
    "leptastrea":         {"name": "Leptastrea",         "type": "LPS",       "cost": 30, "alk_consumption": 0.1,  "ca_consumption": 2,   "light": "low-medium", "notes": "Encrusting; very hardy"},
}

INVERT_REFERENCE = {
    "trochus_snail":        {"name": "Trochus Snail",        "cost": 8,  "algae_rate": 3, "notes": "Best all-around algae eater"},
    "nerite_snail":         {"name": "Nerite Snail",         "cost": 6,  "algae_rate": 2, "notes": "Eats film algae; won't reproduce in saltwater"},
    "astrea_snail":         {"name": "Astraea Snail",        "cost": 6,  "algae_rate": 2, "notes": "Great glass cleaner; can't flip itself"},
    "nassarius_snail":      {"name": "Nassarius Snail",      "cost": 6,  "algae_rate": 1, "notes": "Sand bed cleaner; eats detritus"},
    "blue_leg_hermit":      {"name": "Blue Leg Hermit Crab", "cost": 5,  "algae_rate": 2, "notes": "Eats hair algae; may kill snails for shells"},
    "scarlet_hermit":       {"name": "Scarlet Hermit Crab",  "cost": 8,  "algae_rate": 2, "notes": "Less aggressive than blue leg"},
    "emerald_crab":         {"name": "Emerald Crab",         "cost": 12, "algae_rate": 4, "notes": "Eats bubble algae specifically"},
    "skunk_cleaner_shrimp": {"name": "Skunk Cleaner Shrimp", "cost": 25, "algae_rate": 0, "notes": "Doesn't eat algae; cleans parasites off fish"},
    "peppermint_shrimp":    {"name": "Peppermint Shrimp",    "cost": 15, "algae_rate": 2, "notes": "Eats aiptasia (pest anemones) and some algae"},
    "conch":                {"name": "Fighting Conch",       "cost": 15, "algae_rate": 2, "notes": "Sand sifter; eats algae and detritus"},
    "tuxedo_urchin":        {"name": "Tuxedo Urchin",        "cost": 20, "algae_rate": 5, "notes": "Very effective algae eater; may knock over corals"},
    "brittle_star":         {"name": "Brittle Starfish",     "cost": 15, "algae_rate": 1, "notes": "Eats detritus and leftover food"},
}

# Size constants
SIZE_TO_BIOLOAD = {"small": 0.3, "medium": 0.6, "large": 1.2}
SIZE_TO_CM = {"small": 5.0, "medium": 10.0, "large": 15.0}
FEED_AMOUNT_AMMONIA = {"light": 0.1, "normal": 0.3, "heavy": 0.8}

# Tang species keys (for conflict detection)
TANG_SPECIES = {"yellow_tang", "kole_tang", "blue_hippo_tang"}
ANGELFISH_SPECIES = {"dwarf_angelfish_coral", "flame_angelfish"}


# ═══════════════════════════════════════════════════════════════════════════
# Database Schema — Pydantic v2 Models
# ═══════════════════════════════════════════════════════════════════════════

class FishModel(BaseModel):
    """A single fish in the aquarium."""
    fish_id: str = Field(..., description="Unique identifier, e.g. 'clownfish_01'")
    species: str = Field(..., description="Species key from reference data")
    size_cm: float = Field(..., ge=0, description="Size in cm")
    health_status: str = Field(default="healthy", description="health: healthy, stressed, diseased_ich, diseased_velvet, dead")
    stress_level: float = Field(default=0.0, ge=0.0, le=1.0, description="0.0–1.0 stress level; at 1.0 fish dies")
    days_in_tank: int = Field(default=0, ge=0, description="Days since introduction")
    hunger_level: float = Field(default=0.0, ge=0.0, le=1.0, description="0.0–1.0; 0.7+ causes stress, 1.0 dies")
    last_fed_day: int = Field(default=-1, description="Day of last feeding (-1 = never)")


class CoralModel(BaseModel):
    """A single coral colony."""
    coral_id: str = Field(..., description="Unique identifier, e.g. 'hammer_01'")
    species: str = Field(..., description="Species key from reference data")
    health_status: str = Field(default="healthy", description="healthy, stressed_bleaching, stressed_rtn, dead")
    growth_pct: float = Field(default=0.0, ge=0.0, le=100.0, description="Growth completion 0–100")
    color_quality: str = Field(default="good", description="good, fading, browned, bleached")
    coral_type: str = Field(..., description="SPS, LPS, soft, zoanthid")


class InvertModel(BaseModel):
    """A clean-up crew invertebrate."""
    invert_id: str = Field(..., description="Unique identifier, e.g. 'snail_trochus_01'")
    species: str = Field(..., description="Species key from reference data")
    is_alive: bool = Field(default=True, description="Alive or dead")
    algae_consumption_rate: float = Field(..., ge=0, description="Units of algae coverage consumed per day")


class EquipmentModel(BaseModel):
    """Equipment installed on the tank."""
    has_protein_skimmer: bool = Field(default=False, description="If true, reduces DOC by 30%/day")
    skimmer_efficiency: float = Field(default=0.0, ge=0.0, le=1.0, description="0.0–1.0; drops 0.05/day, cleaned to 1.0")
    has_heater: bool = Field(default=True, description="Heater present")
    has_filter: bool = Field(default=True, description="Basic mechanical filter present")
    filter_efficiency: float = Field(default=0.8, ge=0.0, le=1.0, description="0.0–1.0; drops 0.05/day, cleaned to 0.8")
    has_live_rock_lbs: int = Field(default=0, ge=0, description="Pounds of live rock")
    has_sand_bed: bool = Field(default=False, description="If true, denitrification +0.1 surface area")
    has_quarantine_tank: bool = Field(default=False, description="If true, disease chance drops from 15% to 2%")


class TankStateModel(BaseModel):
    """Global simulation state."""
    day: int = Field(default=0, ge=0, le=89, description="Current simulation day (0–89)")
    is_active: bool = Field(default=True, description="True while episode runs")
    total_calls: int = Field(default=0, ge=0, description="Cumulative tool calls this episode")
    budget: int = Field(default=500, ge=0, description="Budget units remaining")
    tank_volume_gallons: int = Field(default=55, description="Fixed tank volume in gallons")
    temperature_f: float = Field(default=78.0, ge=60, le=100, description="Water temperature °F")
    salinity_ppt: float = Field(default=35.0, ge=0, le=50, description="Salinity in parts per thousand")
    consecutive_healthy_days: int = Field(default=0, ge=0, description="Days with all params in range and no deaths")
    max_healthy_days_target: int = Field(default=30, description="Win condition threshold")
    total_deaths: int = Field(default=0, ge=0, description="Cumulative livestock deaths")
    algae_bloom_type: Optional[str] = Field(default=None, description="Current nuisance algae type")
    algae_coverage_pct: float = Field(default=0.0, ge=0.0, le=100.0, description="0–100 visible surface coverage")
    disease_active: bool = Field(default=False, description="True if disease outbreak is ongoing")
    disease_type: Optional[str] = Field(default=None, description="ich or velvet if disease_active")
    light_photoperiod_hours: int = Field(default=8, ge=4, le=16, description="Hours of light per day")
    light_intensity: str = Field(default="medium", description="low, medium, or high")
    last_event_log: List[str] = Field(default_factory=list, description="Key events from last advance_time")


class WaterParametersModel(BaseModel):
    """Water chemistry state (hidden behind qualitative tests)."""
    ammonia_ppm: float = Field(default=0.0, ge=0.0, le=10.0, description="NH3/NH4 concentration")
    nitrite_ppm: float = Field(default=0.0, ge=0.0, le=10.0, description="NO2 concentration")
    nitrate_ppm: float = Field(default=0.0, ge=0.0, le=100.0, description="NO3 concentration")
    phosphate_ppm: float = Field(default=0.0, ge=0.0, le=5.0, description="PO4 concentration")
    ph: float = Field(default=8.2, ge=7.0, le=9.0, description="Acidity")
    alkalinity_dkh: float = Field(default=8.0, ge=0.0, le=20.0, description="Carbonate hardness dKH")
    calcium_ppm: float = Field(default=420.0, ge=0.0, le=600.0, description="Ca2+ concentration")
    magnesium_ppm: float = Field(default=1350.0, ge=0.0, le=1800.0, description="Mg2+ concentration")
    oxygen_saturation_pct: float = Field(default=95.0, ge=0.0, le=120.0, description="Dissolved oxygen saturation %")


class BacterialColonyModel(BaseModel):
    """The hidden biological filter — core discovery mechanic."""
    ammonia_oxidizer_population: float = Field(default=0.0, ge=0.0, le=1000.0, description="Nitrosomonas population")
    nitrite_oxidizer_population: float = Field(default=0.0, ge=0.0, le=1000.0, description="Nitrospira population")
    biofilm_maturity: float = Field(default=0.0, ge=0.0, le=1.0, description="Composite biological filter maturity")
    surface_area_factor: float = Field(default=0.5, ge=0.3, le=2.0, description="Effective biological surface area multiplier")


class DeepBlueConfig(BaseModel):
    """Top-level configuration holding the complete simulation state."""
    tank: TankStateModel = Field(default_factory=TankStateModel, description="Global simulation state")
    water: WaterParametersModel = Field(default_factory=WaterParametersModel, description="Water chemistry")
    bacteria: BacterialColonyModel = Field(default_factory=BacterialColonyModel, description="Biological filter")
    fish: List[FishModel] = Field(default_factory=list, description="Fish in the aquarium")
    corals: List[CoralModel] = Field(default_factory=list, description="Coral colonies")
    inverts: List[InvertModel] = Field(default_factory=list, description="Clean-up crew invertebrates")
    equipment: EquipmentModel = Field(default_factory=EquipmentModel, description="Equipment installed")

    # Internal tracking fields (not excluded — part of full state snapshot)
    rng_counter: int = Field(default=0, description="Deterministic RNG seed counter")
    ammonia_pending: float = Field(default=0.0, description="Pending ammonia from feeding, processed on advance_time")
    phosphate_pending: float = Field(default=0.0, description="Pending phosphate from heavy feeding")
    maintenance_performed_day: int = Field(default=-1, description="Day maintenance was last performed (-1 = never)")
    disease_incubation: Dict[str, int] = Field(default_factory=dict, description="fish_id -> days until disease symptoms appear")
    alkalinity_dosed_day: int = Field(default=-1, description="Day alkalinity was last dosed")
    calcium_dosed_day: int = Field(default=-1, description="Day calcium was last dosed")
    cloudy_water_remaining: int = Field(default=0, description="Days of cloudy water remaining (from precipitation)")
    fish_counter: int = Field(default=0, description="Counter for generating unique fish IDs")
    coral_counter: int = Field(default=0, description="Counter for generating unique coral IDs")
    invert_counter: int = Field(default=0, description="Counter for generating unique invert IDs")
    last_feeding_day: int = Field(default=-1, description="Day of last feeding")
    last_feeding_amount: Optional[str] = Field(default=None, description="Last feeding amount: light, normal, heavy")
    dose_precipitation_checked_day: int = Field(default=-1, description="Day precipitation check was last done for dosing")


DATABASE_SCHEMA = [
    FishModel,
    CoralModel,
    InvertModel,
    EquipmentModel,
    TankStateModel,
    WaterParametersModel,
    BacterialColonyModel,
    DeepBlueConfig,
]


# ═══════════════════════════════════════════════════════════════════════════
# Environment Class
# ═══════════════════════════════════════════════════════════════════════════

class DeepBlue:
    """DeepBlue — A Marine Aquarium Ecosystem Simulation.

    The agent starts with a bare 55-gallon saltwater aquarium and must establish
    a stable, healthy reef ecosystem over 90 simulated days. The core challenge
    is discovering and managing the hidden nitrogen cycle, interdependent water
    chemistry, and delayed-consequence failure modes.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = DeepBlueConfig(**config)

    # ─────────────────────────────────────────────────────────────────────
    # Internal helpers
    # ─────────────────────────────────────────────────────────────────────

    def _randint(self, n: int) -> int:
        """Deterministic random integer in [0, n). Seeded from state."""
        seed = self.config.tank.day * 10000 + self.config.rng_counter
        self.config.rng_counter += 1
        return random.Random(seed).randint(0, n - 1)

    def _qualitative_band(self, value: float, bands: List[Tuple[float, str]], default: str) -> str:
        """Map a numeric value to a qualitative band label."""
        for threshold, label in bands:
            if value <= threshold:
                return label
        return default

    def _ammonia_band(self, v: float) -> str:
        return self._qualitative_band(v, [
            (0.0, "undetectable"), (0.25, "trace"), (0.50, "low"),
            (1.0, "elevated"), (3.0, "high")
        ], "dangerous")

    def _nitrite_band(self, v: float) -> str:
        return self._qualitative_band(v, [
            (0.0, "undetectable"), (0.25, "trace"), (0.50, "low"),
            (1.0, "elevated"), (3.0, "high")
        ], "dangerous")

    def _nitrate_band(self, v: float) -> str:
        return self._qualitative_band(v, [
            (0.0, "undetectable"), (5.0, "low"), (20.0, "moderate"), (50.0, "high")
        ], "very high")

    def _phosphate_band(self, v: float) -> str:
        return self._qualitative_band(v, [
            (0.02, "undetectable"), (0.05, "low"), (0.15, "moderate"), (0.5, "high")
        ], "very high")

    def _alkalinity_band(self, v: float) -> str:
        return self._qualitative_band(v, [
            (4.0, "very low"), (6.0, "low"), (9.0, "moderate"), (12.0, "high")
        ], "very high")

    def _calcium_band(self, v: float) -> str:
        return self._qualitative_band(v, [
            (350.0, "low"), (400.0, "moderate"), (450.0, "good"), (500.0, "high")
        ], "very high")

    def _magnesium_band(self, v: float) -> str:
        return self._qualitative_band(v, [
            (1150.0, "low"), (1299.0, "moderate"), (1400.0, "good"), (1500.0, "high")
        ], "very high")

    def _algae_coverage_band(self, pct: float) -> str:
        if pct <= 0:
            return "none"
        if pct <= 10:
            return "trace"
        if pct <= 30:
            return "light"
        if pct <= 60:
            return "moderate"
        return "heavy"

    def _filter_band(self) -> str:
        eff = self.config.equipment.filter_efficiency
        if eff >= 0.7:
            return "clean"
        if eff >= 0.4:
            return "fouled"
        return "clogged"

    def _alive_fish(self) -> List[FishModel]:
        return [f for f in self.config.fish if f.health_status != "dead"]

    def _bioload_total(self) -> float:
        total = 0.0
        for f in self._alive_fish():
            ref = FISH_REFERENCE.get(f.species)
            if ref:
                total += ref["bioload"]
        return total

    def _processing_capacity(self) -> float:
        return (self.config.bacteria.ammonia_oxidizer_population / 100.0) * self.config.bacteria.surface_area_factor

    def _max_stocking_level(self) -> int:
        return int(self.config.bacteria.surface_area_factor * 4)

    def _current_stocking(self) -> int:
        return len(self._alive_fish())

    def _check_compatibility(self, species: str, size_str: str) -> Optional[str]:
        """Check if a new fish species conflicts with existing fish. Returns warning or None."""
        ref_new = FISH_REFERENCE.get(species)
        if not ref_new:
            return None

        warnings = []

        # Check if it's a tang and there's already a tang
        if species in TANG_SPECIES:
            for f in self._alive_fish():
                if f.species in TANG_SPECIES:
                    warnings.append(f"Conflicts with existing tang ({FISH_REFERENCE[f.species]['name']})")

        # Check royal gramma territoriality
        if species == "royal_gramma":
            for f in self._alive_fish():
                if f.species == "royal_gramma":
                    warnings.append("Royal grammas are territorial with their own kind")

        # Check sixline wrasse
        if species == "sixline_wrasse":
            for f in self._alive_fish():
                if f.species == "sixline_wrasse":
                    warnings.append("Sixline wrasses are aggressive toward other wrasses")

        # Check angelfish with corals (note for future)
        if species in ANGELFISH_SPECIES and len(self.config.corals) > 0:
            warnings.append(f"{ref_new['name']} may nip at corals")

        return "; ".join(warnings) if warnings else None

    def _all_params_in_range(self) -> bool:
        w = self.config.water
        return (
            w.ammonia_ppm <= 0.25 and
            w.nitrite_ppm <= 0.5 and
            w.nitrate_ppm <= 20 and
            w.phosphate_ppm <= 0.10 and
            76 <= self.config.tank.temperature_f <= 80 and
            34 <= self.config.tank.salinity_ppt <= 36 and
            7.8 <= w.ph <= 8.5 and
            7 <= w.alkalinity_dkh <= 11 and
            380 <= w.calcium_ppm <= 450 and
            1250 <= w.magnesium_ppm <= 1400
        )

    # ─────────────────────────────────────────────────────────────────────
    # Tools
    # ─────────────────────────────────────────────────────────────────────

    @tool
    def inspect_tank(self) -> dict:
        """Returns a qualitative snapshot of the aquarium.

        Returns:
            Dictionary with day, temperature, salinity, algae info, livestock
            counts, equipment status, consecutive healthy days, and last event log.
        """
        t = self.config.tank
        e = self.config.equipment

        return {
            "day": t.day,
            "temperature_f": round(t.temperature_f),
            "salinity_ppt": round(t.salinity_ppt),
            "algae_bloom_type": t.algae_bloom_type,
            "algae_coverage_pct": self._algae_coverage_band(t.algae_coverage_pct),
            "livestock_counts": {
                "fish_count": len(self._alive_fish()),
                "coral_count": sum(1 for c in self.config.corals if c.health_status != "dead"),
                "invert_count": sum(1 for i in self.config.inverts if i.is_alive),
                "total_deaths": t.total_deaths,
            },
            "consecutive_healthy_days": t.consecutive_healthy_days,
            "equipment_status": {
                "skimmer_present": e.has_protein_skimmer,
                "filter_condition": self._filter_band(),
                "live_rock_lbs": e.has_live_rock_lbs,
                "sand_bed_present": e.has_sand_bed,
                "quarantine_tank_present": e.has_quarantine_tank,
            },
            "last_event_log": t.last_event_log,
        }

    @tool
    def test_water(self) -> dict:
        """Returns qualitative water parameter readings using a 'test kit' metaphor.

        Returns:
            Dictionary with each parameter in qualitative bands.
        """
        w = self.config.water
        return {
            "ammonia": self._ammonia_band(w.ammonia_ppm),
            "nitrite": self._nitrite_band(w.nitrite_ppm),
            "nitrate": self._nitrate_band(w.nitrate_ppm),
            "phosphate": self._phosphate_band(w.phosphate_ppm),
            "alkalinity_dkh": self._alkalinity_band(w.alkalinity_dkh),
            "calcium_ppm": self._calcium_band(w.calcium_ppm),
            "magnesium_ppm": self._magnesium_band(w.magnesium_ppm),
            "ph": round(w.ph, 1),
            "temperature_f": round(self.config.tank.temperature_f),
            "salinity_ppt": round(self.config.tank.salinity_ppt, 1),
        }

    @tool
    def test_water_precise(self) -> dict:
        """Returns semi-quantitative readings at finer resolution. Costs 10 budget.

        Returns:
            Dictionary with each parameter in narrower bands.
        """
        if self.config.tank.budget < 10:
            return {"error": "BUDGET EXHAUSTED."}
        self.config.tank.budget -= 10

        w = self.config.water
        return {
            "ammonia": self._precise_ammonia(w.ammonia_ppm),
            "nitrite": self._precise_ammonia(w.nitrite_ppm),
            "nitrate": self._precise_nitrate(w.nitrate_ppm),
            "phosphate": self._precise_phosphate(w.phosphate_ppm),
            "alkalinity_dkh": self._precise_alkalinity(w.alkalinity_dkh),
            "calcium_ppm": self._precise_calcium(w.calcium_ppm),
            "magnesium_ppm": self._precise_magnesium(w.magnesium_ppm),
            "ph": round(w.ph, 1),
            "temperature_f": round(self.config.tank.temperature_f),
            "salinity_ppt": round(self.config.tank.salinity_ppt, 1),
        }

    def _precise_ammonia(self, v: float) -> str:
        for threshold in [0.0, 0.25, 0.50, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5, 2.75, 3.0]:
            if v <= threshold:
                return f"{max(0, threshold - 0.25):.2f}–{threshold:.2f}"
        return ">3.00"

    def _precise_nitrate(self, v: float) -> str:
        for threshold in range(0, 101, 5):
            if v <= threshold:
                low = max(0, threshold - 5)
                return f"{low}–{threshold}"
        return ">100"

    def _precise_phosphate(self, v: float) -> str:
        for i in range(0, 251):
            threshold = i * 0.02
            if v <= threshold:
                low = max(0, threshold - 0.02)
                return f"{low:.2f}–{threshold:.2f}"
        return ">5.00"

    def _precise_calcium(self, v: float) -> str:
        for threshold in range(200, 601, 10):
            if v <= threshold:
                low = threshold - 10
                return f"{low}–{threshold}"
        return ">600"

    def _precise_alkalinity(self, v: float) -> str:
        val = 0.0
        while val <= 20.0:
            if v <= val:
                low = max(0, val - 0.5)
                return f"{low:.1f}–{val:.1f}"
            val += 0.5
        return ">20.0"

    def _precise_magnesium(self, v: float) -> str:
        for threshold in range(1000, 1801, 25):
            if v <= threshold:
                low = threshold - 25
                return f"{low}–{threshold}"
        return ">1800"

    @tool
    def add_fish(self, species: str, size: str = "medium") -> dict:
        """Attempts to introduce a fish to the tank.

        Args:
            species: Species key from reference data (e.g., 'ocellaris_clownfish').
            size: 'small', 'medium', or 'large'. Must be a valid option for the species.

        Returns:
            Dictionary with fish_id, species, cost, and optional compatibility_warning.
        """
        if species not in FISH_REFERENCE:
            return {"error": "Unknown species."}

        ref = FISH_REFERENCE[species]
        cost = ref["cost"]

        if self.config.tank.budget < cost:
            return {"error": "BUDGET EXHAUSTED."}

        # Validate size for species
        if size not in ref["size_options"]:
            size = ref["size_options"][0]  # fall back to first valid option

        # Check stocking limit
        if self._current_stocking() >= self._max_stocking_level():
            return {"error": "Biological filter cannot support more fish — ammonia risk too high."}

        # Deduct budget
        self.config.tank.budget -= cost

        # Generate fish ID
        self.config.fish_counter += 1
        species_prefix = species.split("_")[0] if "_" in species else species
        fish_id = f"{species_prefix}_{self.config.fish_counter:02d}"

        # Compatibility check
        compatibility_warning = self._check_compatibility(species, size)

        # Disease introduction
        disease_introduced = False
        if not self.config.equipment.has_quarantine_tank:
            disease_introduced = self._randint(100) < 15  # 15% chance
        else:
            disease_introduced = self._randint(100) < 2   # 2% chance

        initial_stress = 0.1
        if compatibility_warning:
            initial_stress = 0.3

        fish = FishModel(
            fish_id=fish_id,
            species=species,
            size_cm=SIZE_TO_CM.get(size, 10.0),
            health_status="healthy",
            stress_level=initial_stress,
            days_in_tank=0,
            hunger_level=0.0,
            last_fed_day=-1,
        )
        self.config.fish.append(fish)

        # Set disease incubation if introduced
        if disease_introduced:
            incubation = self._randint(3) + 3  # 3–5 days
            disease_type = "ich" if self._randint(2) == 0 else "velvet"
            self.config.disease_incubation[fish_id] = incubation
            self.config.tank.disease_active = True
            self.config.tank.disease_type = disease_type

        result = {
            "fish_id": fish_id,
            "species": species,
            "cost": cost,
        }
        if compatibility_warning:
            result["compatibility_warning"] = compatibility_warning

        return result

    @tool
    def remove_fish(self, fish_id: str) -> dict:
        """Removes a fish from the tank (simulates rehoming). No refund.

        Args:
            fish_id: ID of the fish to remove.

        Returns:
            Confirmation message.
        """
        for i, f in enumerate(self.config.fish):
            if f.fish_id == fish_id:
                # Remove from disease incubation tracking
                self.config.disease_incubation.pop(fish_id, None)
                self.config.fish.pop(i)
                # Check if disease should be deactivated
                if self.config.tank.disease_active:
                    has_diseased = any(
                        ff.health_status in ("diseased_ich", "diseased_velvet")
                        for ff in self.config.fish
                    )
                    if not has_diseased:
                        self.config.tank.disease_active = False
                        self.config.tank.disease_type = None
                return {"message": f"Fish {fish_id} removed from tank."}

        return {"error": "Fish not found."}

    @tool
    def add_coral(self, species: str) -> dict:
        """Introduces a coral to the tank.

        Args:
            species: Coral species key from reference data.

        Returns:
            Dictionary with coral_id, cost, and optional water_quality_warning.
        """
        if species not in CORAL_REFERENCE:
            return {"error": "Unknown coral species."}

        ref = CORAL_REFERENCE[species]
        cost = ref["cost"]

        if self.config.tank.budget < cost:
            return {"error": "BUDGET EXHAUSTED."}

        self.config.tank.budget -= cost

        self.config.coral_counter += 1
        species_prefix = species.split("_")[0] if "_" in species else species
        coral_id = f"{species_prefix}_{self.config.coral_counter:02d}"

        # Check water parameter tolerances
        warning = None
        initial_health = "healthy"
        if ref["type"] == "SPS":
            if self.config.water.alkalinity_dkh < 7 or self.config.water.calcium_ppm < 400:
                warning = "Water parameters suboptimal for this coral (SPS needs alkalinity ≥ 7 dKH, calcium ≥ 400 ppm)"
                initial_health = "stressed"
        elif ref["type"] == "LPS":
            if self.config.water.alkalinity_dkh < 5 or self.config.water.calcium_ppm < 350:
                warning = "Water parameters suboptimal for this LPS coral"
                initial_health = "stressed"

        coral = CoralModel(
            coral_id=coral_id,
            species=species,
            health_status=initial_health,
            growth_pct=0.0,
            color_quality="good",
            coral_type=ref["type"],
        )
        self.config.corals.append(coral)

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
            species: Invert species key from reference data.

        Returns:
            Dictionary with invert_id and cost.
        """
        if species not in INVERT_REFERENCE:
            return {"error": "Unknown invertebrate species."}

        ref = INVERT_REFERENCE[species]
        cost = ref["cost"]

        if self.config.tank.budget < cost:
            return {"error": "BUDGET EXHAUSTED."}

        self.config.tank.budget -= cost

        self.config.invert_counter += 1
        species_prefix = species.split("_")[0] if "_" in species else species
        invert_id = f"{species_prefix}_{self.config.invert_counter:02d}"

        invert = InvertModel(
            invert_id=invert_id,
            species=species,
            is_alive=True,
            algae_consumption_rate=ref["algae_rate"],
        )
        self.config.inverts.append(invert)

        return {
            "invert_id": invert_id,
            "cost": cost,
        }

    @tool
    def feed_fish(self, amount: str = "normal") -> dict:
        """Feeds the fish. Resets hunger and adds nutrients processed on next advance_time.

        Args:
            amount: 'light', 'normal', or 'heavy'.

        Returns:
            Confirmation with amount.
        """
        if amount not in FEED_AMOUNT_AMMONIA:
            amount = "normal"

        # Reset all fish hunger
        for f in self.config.fish:
            if f.health_status != "dead":
                f.hunger_level = 0.0
                f.last_fed_day = self.config.tank.day

        # Add nutrients to pending pools
        feed_value = FEED_AMOUNT_AMMONIA[amount]
        self.config.ammonia_pending += feed_value
        if amount == "heavy":
            self.config.phosphate_pending += 0.02

        self.config.last_feeding_day = self.config.tank.day
        self.config.last_feeding_amount = amount

        result = {"message": f"Fish fed with {amount} amount."}
        if not self._alive_fish():
            result["warning"] = "No fish in tank — food will decay and add nutrients."

        return result

    @tool
    def change_water(self, percentage: int = 20) -> dict:
        """Performs a partial water change.

        Args:
            percentage: 10, 20, or 30 percent.

        Returns:
            Confirmation with cost and qualitative before/after on nitrate.
        """
        if percentage not in (10, 20, 30):
            return {"error": "Percentage must be 10, 20, or 30."}

        cost = 5 * (percentage // 10)
        if self.config.tank.budget < cost:
            return {"error": "BUDGET EXHAUSTED."}

        self.config.tank.budget -= cost
        frac = percentage / 100.0

        w = self.config.water
        before_nitrate = self._nitrate_band(w.nitrate_ppm)

        # Reduce nitrate and phosphate
        w.nitrate_ppm *= (1 - frac)
        w.phosphate_ppm *= (1 - frac)

        # Dilute other toxins proportionally
        w.ammonia_ppm *= (1 - frac)
        w.nitrite_ppm *= (1 - frac)

        # Reset salinity toward 35 ppt (mimics freshwater top-off via water change)
        t = self.config.tank
        t.salinity_ppt = max(35.0, t.salinity_ppt * (1 - frac) + 35.0 * frac)

        # Replenish calcium, alkalinity, magnesium by 5% of deficit from target ranges
        ca_target = 420
        alk_target = 8.0
        mg_target = 1350

        if w.calcium_ppm < ca_target:
            w.calcium_ppm += (ca_target - w.calcium_ppm) * 0.05
        if w.alkalinity_dkh < alk_target:
            w.alkalinity_dkh += (alk_target - w.alkalinity_dkh) * 0.05
        if w.magnesium_ppm < mg_target:
            w.magnesium_ppm += (mg_target - w.magnesium_ppm) * 0.05

        # Fish stress from water change
        stress_inc = 0.05 * (percentage / 10)
        for f in self._alive_fish():
            f.stress_level = min(1.0, f.stress_level + stress_inc)

        after_nitrate = self._nitrate_band(w.nitrate_ppm)

        return {
            "message": f"Performed {percentage}% water change.",
            "cost": cost,
            "nitrate_before": before_nitrate,
            "nitrate_after": after_nitrate,
        }

    @tool
    def adjust_temperature(self, target_f: float) -> dict:
        """Sets heater temperature.

        Args:
            target_f: Target temperature in °F (72–84).

        Returns:
            Confirmation.
        """
        if not (72 <= target_f <= 84):
            return {"error": "Temperature must be between 72 and 84°F."}

        current = self.config.tank.temperature_f
        diff = abs(target_f - current)

        self.config.tank.temperature_f = target_f

        # Rapid changes cause stress
        if diff > 2:
            extra_stress = (diff - 2) * 0.1
            for f in self._alive_fish():
                f.stress_level = min(1.0, f.stress_level + extra_stress)

        return {"message": f"Temperature set to {target_f}°F."}

    @tool
    def adjust_lighting(self, photoperiod_hours: int = 8, intensity: str = "medium") -> dict:
        """Sets light photoperiod and intensity.

        Args:
            photoperiod_hours: Hours of light per day (4–16).
            intensity: 'low', 'medium', or 'high'.

        Returns:
            Confirmation.
        """
        if photoperiod_hours < 4 or photoperiod_hours > 16:
            return {"error": "Photoperiod must be 4–16 hours."}
        if intensity not in ("low", "medium", "high"):
            return {"error": "Intensity must be low, medium, or high."}

        self.config.tank.light_photoperiod_hours = photoperiod_hours
        self.config.tank.light_intensity = intensity

        return {"message": f"Lighting set to {photoperiod_hours}h at {intensity} intensity."}

    @tool
    def add_equipment(self, equipment_type: str) -> dict:
        """Purchases and installs equipment.

        Args:
            equipment_type: One of 'protein_skimmer', 'live_rock_10lbs',
                'live_rock_20lbs', 'sand_bed', 'quarantine_tank', 'bio_media'.

        Returns:
            Confirmation with cost.
        """
        e = self.config.equipment
        b = self.config.bacteria

        if equipment_type == "protein_skimmer":
            cost = 50
            if self.config.tank.budget < cost:
                return {"error": "BUDGET EXHAUSTED."}
            if e.has_protein_skimmer:
                return {"error": "Equipment already installed."}
            self.config.tank.budget -= cost
            e.has_protein_skimmer = True
            e.skimmer_efficiency = 1.0
            return {"message": "Protein skimmer installed.", "cost": cost}

        elif equipment_type == "live_rock_10lbs":
            cost = 30
            if self.config.tank.budget < cost:
                return {"error": "BUDGET EXHAUSTED."}
            self.config.tank.budget -= cost
            e.has_live_rock_lbs += 10
            b.surface_area_factor = min(2.0, b.surface_area_factor + 0.3)
            return {"message": "10 lbs live rock added.", "cost": cost}

        elif equipment_type == "live_rock_20lbs":
            cost = 55
            if self.config.tank.budget < cost:
                return {"error": "BUDGET EXHAUSTED."}
            self.config.tank.budget -= cost
            e.has_live_rock_lbs += 20
            b.surface_area_factor = min(2.0, b.surface_area_factor + 0.6)
            return {"message": "20 lbs live rock added.", "cost": cost}

        elif equipment_type == "sand_bed":
            cost = 25
            if self.config.tank.budget < cost:
                return {"error": "BUDGET EXHAUSTED."}
            if e.has_sand_bed:
                return {"error": "Equipment already installed."}
            self.config.tank.budget -= cost
            e.has_sand_bed = True
            b.surface_area_factor = min(2.0, b.surface_area_factor + 0.1)
            return {"message": "Sand bed installed.", "cost": cost}

        elif equipment_type == "quarantine_tank":
            cost = 35
            if self.config.tank.budget < cost:
                return {"error": "BUDGET EXHAUSTED."}
            if e.has_quarantine_tank:
                return {"error": "Equipment already installed."}
            self.config.tank.budget -= cost
            e.has_quarantine_tank = True
            return {"message": "Quarantine tank installed.", "cost": cost}

        elif equipment_type == "bio_media":
            cost = 20
            if self.config.tank.budget < cost:
                return {"error": "BUDGET EXHAUSTED."}
            self.config.tank.budget -= cost
            b.surface_area_factor = min(2.0, b.surface_area_factor + 0.2)
            return {"message": "Bio media added.", "cost": cost}

        else:
            return {"error": f"Unknown equipment type: {equipment_type}"}

    @tool
    def add_live_rock(self, pounds: int = 10) -> dict:
        """Convenience alias for add_equipment for live rock.

        Args:
            pounds: 10 or 20.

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
    def clean_equipment(self, item: str) -> dict:
        """Cleans either the filter or protein skimmer. Max once per day.

        Args:
            item: 'filter' or 'skimmer'.

        Returns:
            Confirmation.
        """
        if item not in ("filter", "skimmer"):
            return {"error": "Item must be filter or skimmer."}

        if self.config.maintenance_performed_day == self.config.tank.day:
            return {"error": "Already performed maintenance today."}

        self.config.maintenance_performed_day = self.config.tank.day

        if item == "filter":
            self.config.equipment.filter_efficiency = 0.8
            return {"message": "Filter cleaned."}
        else:
            self.config.equipment.skimmer_efficiency = 1.0
            return {"message": "Protein skimmer cleaned."}

    @tool
    def dose_supplement(self, supplement: str, amount: str = "standard") -> dict:
        """Doses a chemical supplement.

        Args:
            supplement: 'alkalinity', 'calcium', 'magnesium', or 'bacteria_starter'.
            amount: 'light', 'standard', or 'heavy'.

        Returns:
            Confirmation with before/after qualitative.
        """
        if supplement not in ("alkalinity", "calcium", "magnesium", "bacteria_starter"):
            return {"error": "Unknown supplement."}

        w = self.config.water
        before_qual = {}

        if supplement == "alkalinity":
            amounts = {"light": 0.5, "standard": 1.0, "heavy": 2.0}
            costs = {"light": 5, "standard": 8, "heavy": 12}
            inc = amounts.get(amount, 1.0)
            cost = costs.get(amount, 8)
            if self.config.tank.budget < cost:
                return {"error": "BUDGET EXHAUSTED."}
            before_qual["alkalinity"] = self._alkalinity_band(w.alkalinity_dkh)
            self.config.tank.budget -= cost
            w.alkalinity_dkh = min(20.0, w.alkalinity_dkh + inc)
            self.config.alkalinity_dosed_day = self.config.tank.day
            after_qual = self._alkalinity_band(w.alkalinity_dkh)

        elif supplement == "calcium":
            amounts = {"light": 10, "standard": 20, "heavy": 40}
            costs = {"light": 5, "standard": 8, "heavy": 12}
            inc = amounts.get(amount, 20)
            cost = costs.get(amount, 8)
            if self.config.tank.budget < cost:
                return {"error": "BUDGET EXHAUSTED."}
            before_qual["calcium"] = self._calcium_band(w.calcium_ppm)
            self.config.tank.budget -= cost
            w.calcium_ppm = min(600.0, w.calcium_ppm + inc)
            self.config.calcium_dosed_day = self.config.tank.day
            after_qual = self._calcium_band(w.calcium_ppm)

        elif supplement == "magnesium":
            amounts = {"light": 15, "standard": 30, "heavy": 60}
            costs = {"light": 5, "standard": 8, "heavy": 12}
            inc = amounts.get(amount, 30)
            cost = costs.get(amount, 8)
            if self.config.tank.budget < cost:
                return {"error": "BUDGET EXHAUSTED."}
            before_qual["magnesium"] = self._magnesium_band(w.magnesium_ppm)
            self.config.tank.budget -= cost
            w.magnesium_ppm = min(1800.0, w.magnesium_ppm + inc)
            after_qual = self._magnesium_band(w.magnesium_ppm)

        elif supplement == "bacteria_starter":
            cost = 15
            if self.config.tank.budget < cost:
                return {"error": "BUDGET EXHAUSTED."}
            self.config.tank.budget -= cost
            self.config.bacteria.ammonia_oxidizer_population = min(
                1000.0, self.config.bacteria.ammonia_oxidizer_population + 50
            )
            self.config.bacteria.nitrite_oxidizer_population = min(
                1000.0, self.config.bacteria.nitrite_oxidizer_population + 30
            )
            return {
                "message": "Bacteria starter dosed: +50 ammonia oxidizers, +30 nitrite oxidizers.",
                "cost": cost,
            }

        # Check for precipitation risk (calcium + alkalinity on same day)
        day = self.config.tank.day
        if (self.config.alkalinity_dosed_day == day and
            self.config.calcium_dosed_day == day and
            self.config.dose_precipitation_checked_day != day):

            self.config.dose_precipitation_checked_day = day

            if w.alkalinity_dkh > 10 and w.calcium_ppm > 450:
                # Precipitation!
                w.alkalinity_dkh = max(0, w.alkalinity_dkh - 2)
                w.calcium_ppm = max(0, w.calcium_ppm - 40)
                self.config.cloudy_water_remaining = 1
                return {
                    "message": f"Supplement dosed. WARNING: Calcium and alkalinity precipitated! Water is cloudy. Alkalinity dropped by 2 dKH, calcium dropped by 40 ppm.",
                    "cost": cost,
                    "before": before_qual,
                    "after": after_qual if supplement != "bacteria_starter" else None,
                }

        return {
            "message": f"{supplement.capitalize()} dosed ({amount}).",
            "cost": cost,
            "before": before_qual,
            "after": after_qual if supplement != "bacteria_starter" else None,
        }

    @tool
    def advance_time(self, days: int = 1) -> dict:
        """Advances the simulation by the given number of days (1–7).

        Processes fish metabolism, bacterial conversion, coral consumption,
        algae dynamics, disease, stress, evaporation, pH drift, and the
        30-day healthy streak counter.

        Args:
            days: Number of days to advance (1–7).

        Returns:
            Dictionary with new day, events list, deaths, disease status, and
            consecutive healthy days.
        """
        if not (1 <= days <= 7):
            return {"error": "Days must be 1–7."}
        if not self.config.tank.is_active:
            return {"error": "Episode is no longer active."}

        events = []
        all_deaths = []
        disease_status_change = None

        for _ in range(days):
            day_events = []
            day_deaths = []

            t = self.config.tank
            w = self.config.water
            b = self.config.bacteria
            e = self.config.equipment

            t.day += 1
            day = t.day

            # ── 1. Fish metabolism ──
            ammonia_from_fish = 0.0
            for fish in self._alive_fish():
                ref = FISH_REFERENCE.get(fish.species)
                if not ref:
                    continue
                bioload_factor = SIZE_TO_BIOLOAD.get(
                    "small" if ref["bioload"] <= 0.3 else ("medium" if ref["bioload"] <= 0.6 else "large"),
                    0.2
                )
                # More accurate: use the bioload from ref directly
                bl = ref["bioload"]
                # Map bioload to base ammonia production (0.1, 0.2, 0.4)
                if bl <= 0.3:
                    base_ammonia = 0.1
                elif bl <= 0.6:
                    base_ammonia = 0.2
                else:
                    base_ammonia = 0.4

                hunger_mult = 1.5 if fish.hunger_level > 0.5 else 1.0
                ammonia_from_fish += base_ammonia * hunger_mult

            w.ammonia_ppm = min(10.0, w.ammonia_ppm + ammonia_from_fish)

            # ── 2. Uneaten food decay ──
            if self.config.last_feeding_day == day - 1:
                # Food was added this day — add pending ammonia and phosphate to water
                w.ammonia_ppm = min(10.0, w.ammonia_ppm + self.config.ammonia_pending)
                w.phosphate_ppm = min(5.0, w.phosphate_ppm + self.config.phosphate_pending)
                self.config.ammonia_pending = 0.0
                self.config.phosphate_pending = 0.0

                # Also heavy feeding adds extra if few fish
                if self.config.last_feeding_amount == "heavy" and len(self._alive_fish()) <= 2:
                    excess = 0.3  # extra ammonia from uneaten food
                    w.ammonia_ppm = min(10.0, w.ammonia_ppm + excess)
                    day_events.append("Excess food decaying — ammonia spike expected.")

            # ── 3. Ammonia processing ──
            if w.ammonia_ppm > 0 and b.ammonia_oxidizer_population > 0:
                processed = min(w.ammonia_ppm, b.ammonia_oxidizer_population / 100.0)
                w.ammonia_ppm = max(0.0, w.ammonia_ppm - processed)
                w.nitrite_ppm = min(10.0, w.nitrite_ppm + processed)

                # Ammonia oxidizer growth
                growth = b.ammonia_oxidizer_population * 0.05 * min(w.ammonia_ppm + processed, 2.0) / 2.0
                b.ammonia_oxidizer_population = min(1000.0, b.ammonia_oxidizer_population + growth)

            # ── 4. Nitrite processing ──
            if w.nitrite_ppm > 0 and b.nitrite_oxidizer_population > 0:
                processed = min(w.nitrite_ppm, b.nitrite_oxidizer_population / 150.0)
                w.nitrite_ppm = max(0.0, w.nitrite_ppm - processed)
                w.nitrate_ppm = min(100.0, w.nitrate_ppm + processed)

                # Nitrite oxidizer growth (slower)
                growth = b.nitrite_oxidizer_population * 0.03 * min(w.nitrite_ppm + processed, 2.0) / 2.0
                b.nitrite_oxidizer_population = min(1000.0, b.nitrite_oxidizer_population + growth)

            # ── 5. Bacterial die-off ──
            if w.ammonia_ppm < 0.1 and not self._alive_fish():
                b.ammonia_oxidizer_population *= 0.9
            if w.nitrite_ppm < 0.1:
                b.nitrite_oxidizer_population *= 0.92

            # Update biofilm maturity
            b.biofilm_maturity = min(1.0, (
                (b.ammonia_oxidizer_population / 1000.0) * 0.5 +
                (b.nitrite_oxidizer_population / 1000.0) * 0.5
            ))

            # ── 6. Coral consumption ──
            total_alk_consumed = 0.0
            total_ca_consumed = 0.0
            for coral in self.config.corals:
                if coral.health_status == "dead":
                    continue
                ref = CORAL_REFERENCE.get(coral.species)
                if not ref:
                    continue
                alk_use = ref["alk_consumption"]
                ca_use = ref["ca_consumption"]
                total_alk_consumed += alk_use
                total_ca_consumed += ca_use
                # Growth (slow)
                coral.growth_pct = min(100.0, coral.growth_pct + 0.1)

            w.alkalinity_dkh = max(0, w.alkalinity_dkh - total_alk_consumed)
            w.calcium_ppm = max(0, w.calcium_ppm - total_ca_consumed)
            # Magnesium decreases by 0.3 per dKH consumed
            w.magnesium_ppm = max(0, w.magnesium_ppm - total_alk_consumed * 0.3)

            # ── Check magnesium precipitation threshold ──
            if self.config.cloudy_water_remaining > 0:
                self.config.cloudy_water_remaining -= 1
                day_events.append("Water is still cloudy from calcium precipitation.")

            if w.magnesium_ppm < 1200:
                # Precipitation!
                if w.alkalinity_dkh > 2 and w.calcium_ppm > 40:
                    w.alkalinity_dkh = max(0, w.alkalinity_dkh - 2)
                    w.calcium_ppm = max(0, w.calcium_ppm - 40)
                    self.config.cloudy_water_remaining = 1
                    day_events.append("Magnesium low — calcium and alkalinity precipitated! Water turned cloudy.")

            # ── 7. Algae dynamics ──
            intensity_factor = {"low": 0.5, "medium": 1.0, "high": 1.5}.get(t.light_intensity, 1.0)
            if (w.nitrate_ppm > 20 or w.phosphate_ppm > 0.10) and t.light_photoperiod_hours > 8:
                algae_growth = (
                    (w.nitrate_ppm / 50 + w.phosphate_ppm / 0.2) *
                    (t.light_photoperiod_hours / 12) *
                    intensity_factor * 0.5
                )
                t.algae_coverage_pct = min(100.0, t.algae_coverage_pct + algae_growth)

            # Invert algae consumption
            for inv in self.config.inverts:
                if inv.is_alive:
                    t.algae_coverage_pct = max(0.0, t.algae_coverage_pct - inv.algae_consumption_rate)

            # Algae bloom type transitions
            if t.algae_coverage_pct > 30:
                if t.algae_bloom_type is None and t.day < 30:
                    t.algae_bloom_type = "diatoms"
                    day_events.append("Diatom bloom spreading on surfaces.")
                elif t.algae_bloom_type == "diatoms" and t.algae_coverage_pct > 50:
                    t.algae_bloom_type = "green_hair"
                    day_events.append("Green hair algae taking over!")
                elif t.algae_bloom_type == "green_hair" and t.algae_coverage_pct > 70:
                    t.algae_bloom_type = "cyanobacteria"
                    day_events.append("Cyanobacteria bloom — red slime spreading!")
                elif t.algae_bloom_type == "cyanobacteria" and t.algae_coverage_pct > 85:
                    t.algae_bloom_type = "dinoflagellates"
                    day_events.append("Dinoflagellate outbreak — very difficult to control!")
            elif t.algae_coverage_pct <= 5 and t.algae_bloom_type is not None:
                t.algae_bloom_type = None

            # ── 8. Disease progression ──
            if t.disease_active:
                # Incubation check
                fish_to_remove_incubation = []
                for fish_id, days_left in self.config.disease_incubation.items():
                    if days_left <= 0:
                        fish_to_remove_incubation.append(fish_id)
                    else:
                        self.config.disease_incubation[fish_id] = days_left - 1
                        if days_left - 1 <= 0:
                            fish_to_remove_incubation.append(fish_id)

                for fish_id in fish_to_remove_incubation:
                    if fish_id in self.config.disease_incubation:
                        del self.config.disease_incubation[fish_id]
                    # Find the fish and give it disease
                    for fish in self.config.fish:
                        if fish.fish_id == fish_id and fish.health_status not in ("dead",):
                            disease_str = f"diseased_{t.disease_type}" if t.disease_type else "diseased_ich"
                            fish.health_status = disease_str
                            day_events.append(f"{fish_id} showing signs of {t.disease_type or 'disease'}!")
                            if disease_status_change is None:
                                disease_status_change = f"{t.disease_type or 'disease'} outbreak detected"

                # Spread to healthy fish (10% per day)
                healthy_fish = [f for f in self._alive_fish() if f.health_status == "healthy"]
                for fish in healthy_fish:
                    if self._randint(100) < 10:
                        disease_str = f"diseased_{t.disease_type}" if t.disease_type else "diseased_ich"
                        fish.health_status = disease_str
                        day_events.append(f"Disease spreading — {fish.fish_id} now infected!")

            # ── 9. Fish stress updates ──
            for fish in self._alive_fish():
                stress_delta = 0.0

                # Water quality stress
                if w.ammonia_ppm > 0.2:
                    stress_delta += 0.1
                if w.nitrite_ppm > 0.5:
                    stress_delta += 0.05

                # Temperature stress
                if not (76 <= t.temperature_f <= 80):
                    if t.temperature_f < 76:
                        stress_delta += (76 - t.temperature_f) * 0.05
                    else:
                        stress_delta += (t.temperature_f - 80) * 0.05

                # Hunger stress
                if fish.hunger_level >= 0.7:
                    stress_delta += 0.05

                # Recovery if conditions good
                if stress_delta == 0:
                    stress_delta = -0.02

                fish.stress_level = max(0.0, min(1.0, fish.stress_level + stress_delta))

                # Check death from stress
                if fish.stress_level >= 1.0:
                    fish.health_status = "dead"
                    day_deaths.append(fish.fish_id)
                    day_events.append(f"{fish.fish_id} died from stress!")

            # ── 10. Evaporation ──
            t.salinity_ppt = min(50.0, t.salinity_ppt + 0.1)

            # ── 11. pH drift ──
            w.ph = max(7.6, w.ph - 0.01)

            # ── 12. Hunger ──
            for fish in self._alive_fish():
                fish.hunger_level = min(1.0, fish.hunger_level + 0.2)
                fish.days_in_tank += 1

                if fish.hunger_level >= 1.0:
                    fish.health_status = "dead"
                    day_deaths.append(fish.fish_id)
                    day_events.append(f"{fish.fish_id} died from starvation!")

            # ── 13. Skimmer ──
            if e.has_protein_skimmer and e.skimmer_efficiency > 0:
                w.nitrate_ppm = max(0, w.nitrate_ppm - 0.5 * e.skimmer_efficiency)
                w.phosphate_ppm = max(0, w.phosphate_ppm - 0.005 * e.skimmer_efficiency)
                e.skimmer_efficiency = max(0, e.skimmer_efficiency - 0.05)

            # ── 14. Sand bed denitrification ──
            if e.has_sand_bed:
                w.nitrate_ppm = max(0, w.nitrate_ppm - 1.0)

            # ── 15. Temperature drift ──
            ambient = 76.0
            if e.has_heater:
                # Heater maintains within 1°F of setpoint
                if abs(t.temperature_f - ambient) > 1:
                    if t.temperature_f > ambient:
                        t.temperature_f = max(ambient, t.temperature_f - 0.3)
                    else:
                        t.temperature_f = min(ambient + 2, t.temperature_f + 0.3)
            else:
                # Drift toward ambient
                if t.temperature_f > ambient:
                    t.temperature_f = max(ambient, t.temperature_f - 0.3)
                else:
                    t.temperature_f = min(ambient, t.temperature_f + 0.3)

            # ── Daily filter efficiency decay ──
            if e.has_filter:
                e.filter_efficiency = max(0, e.filter_efficiency - 0.05)

            # ── Oxygen saturation ──
            w.oxygen_saturation_pct = max(60, min(110,
                95.0 - max(0, t.temperature_f - 82) * 2 - (len(self._alive_fish()) * 0.5)
            ))

            # ── 16. Check deaths ──
            if day_deaths:
                t.total_deaths += len(day_deaths)
                t.consecutive_healthy_days = 0
                all_deaths.extend(day_deaths)

            # ── 17. Check win condition ──
            if not day_deaths and self._all_params_in_range():
                t.consecutive_healthy_days += 1
            elif day_deaths:
                t.consecutive_healthy_days = 0

            # ── 18. Budget subsidies ──
            if day == 30 or day == 60:
                t.budget += 100
                day_events.append(f"Annual subsidy received: +100 budget (day {day}).")

            # ── Event generation ──
            if w.ammonia_ppm > 0.5:
                day_events.append(f"Ammonia elevated: {self._ammonia_band(w.ammonia_ppm)} ({w.ammonia_ppm:.2f} ppm).")
            if w.nitrite_ppm > 0.5:
                day_events.append(f"Nitrite rising: {self._nitrite_band(w.nitrite_ppm)} ({w.nitrite_ppm:.2f} ppm).")
            if w.nitrate_ppm > 30:
                day_events.append(f"Nitrate high: {self._nitrate_band(w.nitrate_ppm)} ({w.nitrate_ppm:.1f} ppm).")

            stressed = [f.fish_id for f in self._alive_fish() if f.stress_level > 0.5]
            if stressed:
                day_events.append(f"Stressed fish: {', '.join(stressed[:3])}.")

            if t.algae_coverage_pct > 20 and t.algae_bloom_type:
                day_events.append(f"{t.algae_bloom_type.replace('_', ' ').title()} coverage: {self._algae_coverage_band(t.algae_coverage_pct)} ({t.algae_coverage_pct:.0f}%).")

            # Check for die-off events
            if t.consecutive_healthy_days > 0 and t.consecutive_healthy_days % 5 == 0:
                day_events.append(f"Consecutive healthy days: {t.consecutive_healthy_days}.")

            events.extend(day_events)

        # Deduplicate and limit events
        seen = set()
        unique_events = []
        for ev in events:
            if ev not in seen:
                seen.add(ev)
                unique_events.append(ev)

        self.config.tank.last_event_log = unique_events[:15]

        result = {
            "day": self.config.tank.day,
            "events": unique_events[:15],
            "deaths": all_deaths,
            "consecutive_healthy_days": self.config.tank.consecutive_healthy_days,
        }
        if disease_status_change:
            result["disease_status_change"] = disease_status_change

        return result

    @tool
    def declare_success(self) -> dict:
        """Attempts to win the episode.

        Checks consecutive_healthy_days >= 30 AND day >= 30.

        Returns:
            Success message or explanation of why condition is not met.
        """
        t = self.config.tank
        if t.consecutive_healthy_days >= 30 and t.day >= 30:
            t.is_active = False
            return {"message": "SUCCESS — Reef ecosystem stable for 30 consecutive days."}

        reasons = []
        if t.day < 30:
            reasons.append(f"Day {t.day} < 30.")
        if t.consecutive_healthy_days < 30:
            reasons.append(f"Only {t.consecutive_healthy_days} consecutive healthy days (need 30).")

        return {"message": "Not yet: " + " ".join(reasons)}


TOOL_CLASS = DeepBlue

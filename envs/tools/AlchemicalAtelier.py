"""
Alchemical Atelier — A hidden-rule discovery environment.
An apprentice must uncover latent qualities, operation-chaining rules, and resource
constraints through trial-and-error experimentation in a medieval alchemical workshop.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# =============================================================================
# DATABASE SCHEMA — Pydantic v2 models
# =============================================================================

class Atelier(BaseModel):
    """The workshop itself — tracks global state and history."""
    aether: int = Field(
        default=50, ge=0, le=100,
        description="Ambient magical energy (0–100). Consumed by operations, recovers on every 3rd operation."
    )
    work_stage: str = Field(
        default="nigredo",
        pattern=r"^(nigredo|albedo|citrinitas|rubedo)$",
        description="Hidden progression stage. Advanced by accumulating diverse operations."
    )
    operation_count: Dict[str, int] = Field(
        default_factory=lambda: {
            "calcination": 0, "distillation": 0, "digestion": 0,
            "sublimation": 0, "trituration": 0, "dissolution": 0,
            "coagulation": 0, "separation": 0, "conjunction": 0, "fermentation": 0
        },
        description="Hidden count of each operation type performed."
    )
    last_operation_type: Optional[str] = Field(
        default=None,
        description="Hidden: the operation type used on the most recent successful operation."
    )
    consecutive_same_operation: int = Field(
        default=0, ge=0,
        description="Hidden: consecutive uses of the same operation type."
    )
    day_phase: int = Field(
        default=1, ge=1, le=7,
        description="Hidden simulated planetary day (1=Saturn … 7=Moon)."
    )
    total_operations: int = Field(
        default=0, ge=0,
        description="Total number of successful operations performed."
    )
    operations_since_recovery: int = Field(
        default=0, ge=0,
        description="Operations counter since last Aether recovery (every 3rd)."
    )


class Substance(BaseModel):
    """A material available in the atelier — base or compound."""
    id: str = Field(..., description="Unique internal identifier.")
    name: str = Field(..., description="Display name with alchemical symbol.")
    category: str = Field(
        ..., description="One of: element, tria_prima, planetary_metal, compound, intermediate, product."
    )
    quantity: int = Field(
        default=1, description="Units available. -1 = infinite (base substances)."
    )
    state: str = Field(
        default="solid",
        description="Physical form: solid, powder, liquid, vapor, ash, fixed, solution, putrefied."
    )
    purity: float = Field(
        default=1.0, ge=0.0, le=1.0,
        description="Hidden (0.0–1.0). Below 0.3 causes side-reactions."
    )
    qualities: Dict[str, int] = Field(
        default_factory=lambda: {"hot": 5, "cold": 5, "dry": 5, "wet": 5},
        description='Hidden: four elemental qualities hot/cold/dry/wet (1–10).'
    )
    planetary_correspondence: Optional[str] = Field(
        default=None,
        description="Hidden: associated celestial body for planetary metals."
    )
    is_catalyst: bool = Field(
        default=False,
        description="Hidden: if true, amplifies effects without being consumed."
    )
    discovered: bool = Field(
        default=True,
        description="Whether the substance's true name and properties are known."
    )


class Apparatus(BaseModel):
    """Equipment used to perform operations."""
    id: str = Field(..., description="Internal identifier.")
    name: str = Field(..., description="Display name.")
    description: str = Field(default="", description="Flavour text visible on examine.")
    contents: List[str] = Field(
        default_factory=list,
        description="Substance IDs currently loaded in the apparatus."
    )
    temperature: str = Field(
        default="ambient",
        description="Current setting (varies by apparatus type)."
    )
    state: str = Field(
        default="ready",
        description="Operational state: ready, busy, ruined."
    )


class Journal(BaseModel):
    """Record of discovered recipes, compounds, and observations."""
    entries: List[str] = Field(
        default_factory=list,
        description="Discovered recipes and compounds."
    )
    recipe_hints: List[str] = Field(
        default_factory=list,
        description="Vague observations from failed combinations."
    )


class AlchemicalAtelierConfig(BaseModel):
    """Top-level configuration holding the complete atelier state."""
    atelier: Atelier = Field(default_factory=Atelier)
    substances: Dict[str, Substance] = Field(
        default_factory=lambda: _default_substances()
    )
    apparatus: Dict[str, Apparatus] = Field(
        default_factory=lambda: _default_apparatus()
    )
    journal: Journal = Field(default_factory=Journal)


DATABASE_SCHEMA = [Atelier, Substance, Apparatus, Journal, AlchemicalAtelierConfig]


# =============================================================================
# DEFAULT STATE FACTORIES
# =============================================================================

def _default_substances() -> Dict[str, Substance]:
    """Create the starting inventory of base substances."""
    subs = {
        # Elements
        "fire_element": Substance(
            id="fire_element", name="Fire \U0001f702", category="element",
            quantity=-1, state="vapor", purity=1.0,
            qualities={"hot": 9, "cold": 1, "dry": 7, "wet": 1},
            planetary_correspondence=None, is_catalyst=False, discovered=True,
        ),
        "earth_element": Substance(
            id="earth_element", name="Earth \U0001f703", category="element",
            quantity=-1, state="solid", purity=1.0,
            qualities={"hot": 1, "cold": 7, "dry": 8, "wet": 2},
            planetary_correspondence=None, is_catalyst=False, discovered=True,
        ),
        "air_element": Substance(
            id="air_element", name="Air \U0001f701", category="element",
            quantity=-1, state="vapor", purity=1.0,
            qualities={"hot": 7, "cold": 2, "dry": 1, "wet": 8},
            planetary_correspondence=None, is_catalyst=False, discovered=True,
        ),
        "water_element": Substance(
            id="water_element", name="Water \U0001f704", category="element",
            quantity=-1, state="liquid", purity=1.0,
            qualities={"hot": 1, "cold": 8, "dry": 2, "wet": 7},
            planetary_correspondence=None, is_catalyst=False, discovered=True,
        ),
        # Tria Prima
        "salt": Substance(
            id="salt", name="Salt \U0001f714", category="tria_prima",
            quantity=-1, state="solid", purity=1.0,
            qualities={"hot": 3, "cold": 6, "dry": 6, "wet": 3},
            planetary_correspondence=None, is_catalyst=True, discovered=True,
        ),
        "sulphur": Substance(
            id="sulphur", name="Sulphur \U0001f70d", category="tria_prima",
            quantity=-1, state="solid", purity=1.0,
            qualities={"hot": 8, "cold": 2, "dry": 6, "wet": 2},
            planetary_correspondence=None, is_catalyst=False, discovered=True,
        ),
        "mercury": Substance(
            id="mercury", name="Mercury \u263f", category="tria_prima",
            quantity=-1, state="liquid", purity=1.0,
            qualities={"hot": 4, "cold": 4, "dry": 2, "wet": 8},
            planetary_correspondence="Mercury", is_catalyst=True, discovered=True,
        ),
        # Planetary metals
        "lead": Substance(
            id="lead", name="Lead \u2644", category="planetary_metal",
            quantity=-1, state="solid", purity=1.0,
            qualities={"hot": 2, "cold": 7, "dry": 6, "wet": 3},
            planetary_correspondence="Saturn", is_catalyst=False, discovered=True,
        ),
        "tin": Substance(
            id="tin", name="Tin \u2643", category="planetary_metal",
            quantity=-1, state="solid", purity=1.0,
            qualities={"hot": 5, "cold": 3, "dry": 4, "wet": 6},
            planetary_correspondence="Jupiter", is_catalyst=False, discovered=True,
        ),
        "iron": Substance(
            id="iron", name="Iron \u2642", category="planetary_metal",
            quantity=-1, state="solid", purity=1.0,
            qualities={"hot": 7, "cold": 2, "dry": 7, "wet": 2},
            planetary_correspondence="Mars", is_catalyst=False, discovered=True,
        ),
        "copper": Substance(
            id="copper", name="Copper \u2640", category="planetary_metal",
            quantity=-1, state="solid", purity=1.0,
            qualities={"hot": 5, "cold": 4, "dry": 3, "wet": 6},
            planetary_correspondence="Venus", is_catalyst=False, discovered=True,
        ),
        "silver": Substance(
            id="silver", name="Silver \u263d", category="planetary_metal",
            quantity=-1, state="solid", purity=1.0,
            qualities={"hot": 3, "cold": 5, "dry": 3, "wet": 7},
            planetary_correspondence="Moon", is_catalyst=False, discovered=True,
        ),
        "gold": Substance(
            id="gold", name="Gold \u2609", category="planetary_metal",
            quantity=-1, state="solid", purity=1.0,
            qualities={"hot": 5, "cold": 4, "dry": 5, "wet": 4},
            planetary_correspondence="Sun", is_catalyst=False, discovered=True,
        ),
    }
    return subs


def _default_apparatus() -> Dict[str, Apparatus]:
    """Create the starting apparatus in the atelier."""
    return {
        "crucible": Apparatus(
            id="crucible",
            name="Crucible",
            description="A heavy clay crucible, heat-blackened from countless operations. "
                        "Sits over a small furnace that can be stoked to various temperatures.",
            temperature="ambient",
            state="ready",
        ),
        "alembic": Apparatus(
            id="alembic",
            name="Alembic",
            description="A glass distillation apparatus with a long, swan-necked tube. "
                        "Used for separating spirits from bodies.",
            temperature="ambient",
            state="ready",
        ),
        "athanor": Apparatus(
            id="athanor",
            name="Athanor",
            description="A tall, self-feeding furnace that maintains a constant, "
                        "gentle heat. The alchemist's most trusted companion.",
            temperature="ambient",
            state="ready",
        ),
        "mortar": Apparatus(
            id="mortar",
            name="Mortar and Pestle",
            description="A heavy stone mortar with a well-worn pestle. "
                        "Used for grinding and triturating substances.",
            temperature="dry",
            state="ready",
        ),
        "sublimation_flask": Apparatus(
            id="sublimation_flask",
            name="Sublimation Flask",
            description="A pear-shaped glass flask with a wide base and narrow neck, "
                        "designed to collect purified vapours as crystalline solids.",
            temperature="ambient",
            state="ready",
        ),
    }


# =============================================================================
# RECIPE DATABASE (hidden from the assistant, used by the rule engine)
# =============================================================================

# Day-phase to planetary correspondence mapping
DAY_PLANET_MAP = {
    1: "Saturn",
    2: "Jupiter",
    3: "Mars",
    4: "Sun",
    5: "Venus",
    6: "Mercury",
    7: "Moon",
}

# Operation type → canonical operation key in operation_count
OP_TYPE_KEY = {
    "calcine": "calcination",
    "distill": "distillation",
    "digest": "digestion",
    "sublimate": "sublimation",
    "triturate": "trituration",
    "dissolve": "dissolution",
    "coagulate": "coagulation",
    "separate": "separation",
    "conjoin": "conjunction",
    "ferment": "fermentation",
}

# Operation → valid apparatus
OP_APPARATUS = {
    "calcine": "crucible",
    "distill": "alembic",
    "digest": "athanor",
    "sublimate": "sublimation_flask",
    "triturate": "mortar",
    "dissolve": "crucible",
    "coagulate": "athanor",
    "separate": "alembic",
    "conjoin": "crucible",
    "ferment": "athanor",
}

# Base Aether cost per operation
OP_BASE_COST = {
    "calcine": 8,
    "distill": 7,
    "digest": 5,
    "sublimate": 9,
    "triturate": 3,
    "dissolve": 4,
    "coagulate": 6,
    "separate": 6,
    "conjoin": 10,
    "ferment": 7,
}

# Valid state transitions for single-substance operations
# Maps: operation → {input_state: output_state}
STATE_TRANSITIONS = {
    "calcine": {"solid": "ash"},
    "triturate": {"solid": "powder"},
    "sublimate": {"solid": "vapor"},
    "dissolve": {"solid": "solution", "powder": "solution", "ash": "solution"},
    "coagulate": {"liquid": "solid", "vapor": "solid", "solution": "fixed"},
    # distill and separate are special (handled separately)
    # digest and ferment are special (no simple state change, or specific)
}

# Specific recipes: (operation, [ingredient IDs]) → result substance data
# Order of ingredient IDs matters for conjunctions
SINGLE_SUBSTANCE_RECIPES = {
    ("calcine", ("lead",)): {
        "id": "calx_of_lead", "name": "Calx of Lead",
        "category": "intermediate", "state": "ash",
        "qualities": {"hot": 3, "cold": 6, "dry": 7, "wet": 2},
    },
    ("calcine", ("tin",)): {
        "id": "calx_of_tin", "name": "Calx of Tin",
        "category": "intermediate", "state": "ash",
        "qualities": {"hot": 4, "cold": 4, "dry": 5, "wet": 5},
    },
    ("calcine", ("iron",)): {
        "id": "calx_of_iron", "name": "Calx of Iron",
        "category": "intermediate", "state": "ash",
        "qualities": {"hot": 6, "cold": 3, "dry": 6, "wet": 3},
    },
    ("calcine", ("copper",)): {
        "id": "calx_of_copper", "name": "Calx of Copper",
        "category": "intermediate", "state": "ash",
        "qualities": {"hot": 4, "cold": 5, "dry": 4, "wet": 5},
    },
    ("sublimate", ("mercury",)): {
        "id": "mercury_sublimate", "name": "Mercury Sublimate",
        "category": "intermediate", "state": "solid",
        "qualities": {"hot": 5, "cold": 3, "dry": 3, "wet": 7},
    },
    ("coagulate", ("essence_of_lead",)): {
        "id": "fixed_salt_of_lead", "name": "Fixed Salt of Lead",
        "category": "intermediate", "state": "fixed",
        "qualities": {"hot": 3, "cold": 5, "dry": 6, "wet": 4},
    },
    ("coagulate", ("essence_of_tin",)): {
        "id": "fixed_salt_of_tin", "name": "Fixed Salt of Tin",
        "category": "intermediate", "state": "fixed",
        "qualities": {"hot": 4, "cold": 4, "dry": 5, "wet": 5},
    },
}

# Two-substance recipes: (operation, frozenset([ingredient IDs])) → result
TWO_SUBSTANCE_RECIPES = {
    ("conjoin", frozenset({"salt", "sulphur"})): {
        "id": "salt_of_sulphur", "name": "Salt of Sulphur",
        "category": "compound", "state": "solid",
        "qualities": {"hot": 5, "cold": 5, "dry": 6, "wet": 3},
    },
    ("conjoin", frozenset({"mercury", "sulphur"})): {
        "id": "cinnabar", "name": "Cinnabar",
        "category": "compound", "state": "solid",
        "qualities": {"hot": 6, "cold": 3, "dry": 4, "wet": 5},
    },
    ("conjoin", frozenset({"fixed_salt_of_lead", "mercury_sublimate"})): {
        "id": "philosophers_stone_precursor", "name": "Philosopher's Stone Precursor",
        "category": "intermediate", "state": "solid",
        "qualities": {"hot": 4, "cold": 5, "dry": 5, "wet": 4},
        "min_stage": "citrinitas",
    },
    ("conjoin", frozenset({"philosophers_stone_precursor", "gold"})): {
        "id": "philosophers_stone", "name": "Philosopher's Stone",
        "category": "product", "state": "fixed",
        "qualities": {"hot": 5, "cold": 5, "dry": 5, "wet": 5},
        "min_stage": "rubedo",
    },
    # Dissolve recipes (ingredient + water)
    ("dissolve", frozenset({"calx_of_lead", "water_element"})): {
        "id": "essence_of_lead", "name": "Essence of Lead",
        "category": "intermediate", "state": "solution",
        "qualities": {"hot": 2, "cold": 6, "dry": 5, "wet": 5},
    },
    ("dissolve", frozenset({"calx_of_tin", "water_element"})): {
        "id": "essence_of_tin", "name": "Essence of Tin",
        "category": "intermediate", "state": "solution",
        "qualities": {"hot": 3, "cold": 5, "dry": 4, "wet": 6},
    },
    # Distill recipes (substance + air/vapor element)
    ("distill", frozenset({"sulphur", "air_element"})): {
        "id": "oil_of_sulphur", "name": "Oil of Sulphur",
        "category": "compound", "state": "liquid",
        "qualities": {"hot": 7, "cold": 2, "dry": 5, "wet": 4},
    },
    ("distill", frozenset({"salt", "water_element"})): {
        "id": "aqua_vitae", "name": "Aqua Vitae",
        "category": "compound", "state": "liquid",
        "qualities": {"hot": 3, "cold": 6, "dry": 3, "wet": 6},
    },
    # Digest recipes
    ("digest", frozenset({"iron", "sulphur"})): {
        "id": "vitriol", "name": "Vitriol",
        "category": "compound", "state": "liquid",
        "qualities": {"hot": 6, "cold": 3, "dry": 5, "wet": 4},
    },

}

# Work stage advancement thresholds: (total_ops, unique_types) needed
STAGE_THRESHOLDS = [
    ("albedo", 15, 4),
    ("citrinitas", 30, 6),
    ("rubedo", 50, 8),
]

STAGE_ORDER = ["nigredo", "albedo", "citrinitas", "rubedo"]

# Quality bands for inspect tool
QUALITY_BANDS = [
    (0.9, "pristine"),
    (0.7, "pure"),
    (0.5, "slightly tainted"),
    (0.3, "impure"),
    (0.0, "corrupted"),
]

# Allowed settings per apparatus
APPARATUS_SETTINGS = {
    "crucible": ["cool", "warm", "hot", "fierce"],
    "athanor": ["cool", "warm", "hot", "fierce"],
    "alembic": ["slow_fire", "brisk_fire"],
    "mortar": ["dry", "wet"],
    "sublimation_flask": ["gentle", "strong"],
}


# =============================================================================
# ENVIRONMENT CLASS
# =============================================================================

class AlchemicalAtelier:
    """A medieval alchemical workshop where the apprentice experiments
    to uncover hidden rules and advance the Great Work.

    ALL state lives in self.config.
    """

    def __init__(self, config: dict):
        self.config = AlchemicalAtelierConfig(**config)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _find_substance_by_name(self, name: str) -> Optional[Substance]:
        """Look up a substance by its display name (case-insensitive)."""
        for s in self.config.substances.values():
            if s.name.lower() == name.lower():
                return s
        return None

    def _find_substance_by_id(self, sid: str) -> Optional[Substance]:
        """Look up a substance by its id."""
        return self.config.substances.get(sid)

    def _find_apparatus_by_name(self, name: str) -> Optional[Apparatus]:
        """Look up apparatus by name (case-insensitive)."""
        name_lower = name.lower().replace(" and ", "_").replace(" ", "_")
        for a in self.config.apparatus.values():
            if a.name.lower() == name_lower or a.name.lower().replace(" and ", "_").replace(" ", "_") == name_lower:
                return a
            if a.id == name_lower:
                return a
        return None

    def _get_substance(self, name_or_id: str) -> Optional[Substance]:
        """Get a substance by name (preferred) or id."""
        s = self._find_substance_by_name(name_or_id)
        if s is not None:
            return s
        return self._find_substance_by_id(name_or_id)

    def _add_or_increment_substance(self, sub_data: dict) -> Substance:
        """Add a new substance or increment quantity if it already exists."""
        sid = sub_data["id"]
        existing = self._find_substance_by_id(sid)
        if existing is not None:
            existing.quantity += 1 if existing.quantity != -1 else 0
            return existing
        else:
            sub = Substance(**sub_data)
            self.config.substances[sid] = sub
            return sub

    def _consume_substance(self, substance_id: str) -> bool:
        """Decrement quantity of a finite substance. Returns True if available."""
        sub = self._find_substance_by_id(substance_id)
        if sub is None:
            return False
        if sub.quantity == -1:
            return True  # infinite
        if sub.quantity <= 0:
            return False
        sub.quantity -= 1
        return True

    def _calculate_aether_cost(self, operation: str, substance_ids: List[str]) -> int:
        """Calculate the actual Aether cost considering hidden modifiers."""
        base = OP_BASE_COST.get(operation, 5)
        cost = base

        # Repetition penalty
        atelier = self.config.atelier
        if atelier.last_operation_type == operation and atelier.consecutive_same_operation > 1:
            cost += 3 * (atelier.consecutive_same_operation - 1)

        # Work stage discount
        stage_idx = STAGE_ORDER.index(atelier.work_stage)
        discount = stage_idx  # 0 for nigredo, 1 for albedo, 2 for citrinitas, 3 for rubedo
        cost = max(1, cost - discount)

        # Planetary correspondence bonus (hidden)
        for sid in substance_ids:
            sub = self._find_substance_by_id(sid)
            if sub and sub.planetary_correspondence:
                day_planet = DAY_PLANET_MAP.get(atelier.day_phase)
                if sub.planetary_correspondence == day_planet:
                    cost = max(1, cost - 1)

        # Low purity penalty
        for sid in substance_ids:
            sub = self._find_substance_by_id(sid)
            if sub and sub.purity < 0.3:
                cost += 3

        return cost

    def _check_work_stage_advancement(self):
        """Check and advance the work stage if thresholds are met."""
        atelier = self.config.atelier
        current_idx = STAGE_ORDER.index(atelier.work_stage)
        if current_idx >= len(STAGE_ORDER) - 1:
            return  # already at max

        next_stage, req_ops, req_types = STAGE_THRESHOLDS[current_idx]
        if atelier.total_operations >= req_ops:
            # Count unique operation types used
            used_types = sum(1 for v in atelier.operation_count.values() if v > 0)
            if used_types >= req_types:
                # Special check for rubedo: need precursor
                if next_stage == "rubedo":
                    precursor = self._find_substance_by_id("philosophers_stone_precursor")
                    if precursor is None or precursor.quantity <= 0:
                        return
                atelier.work_stage = next_stage

    _last_recovery_msg: str = ""

    def _aether_recovery_check(self):
        """Every 3rd successful operation restores 2 Aether.
        Stores recovery message on self._last_recovery_msg.
        """
        atelier = self.config.atelier
        atelier.operations_since_recovery += 1
        if atelier.operations_since_recovery >= 3:
            atelier.operations_since_recovery = 0
            atelier.aether = min(100, atelier.aether + 2)
            self._last_recovery_msg = (" A gentle warmth spreads through the atelier as the "
                                       "ambient Aether replenishes slightly.")
        else:
            self._last_recovery_msg = ""

    def _advance_day_phase(self):
        """Advance the hidden day phase by 1."""
        self.config.atelier.day_phase = (self.config.atelier.day_phase % 7) + 1

    def _update_operation_tracking(self, operation: str):
        """Update operation tracking after a successful operation.
        Sets self._last_recovery_msg if Aether recovery occurred.
        """
        atelier = self.config.atelier
        op_key = OP_TYPE_KEY.get(operation, operation)

        # Update operation count
        atelier.operation_count[op_key] = atelier.operation_count.get(op_key, 0) + 1
        atelier.total_operations += 1

        # Track consecutive same operation
        if atelier.last_operation_type == operation:
            atelier.consecutive_same_operation += 1
        else:
            atelier.consecutive_same_operation = 1
        atelier.last_operation_type = operation

        # Advance day phase
        self._advance_day_phase()

        # Aether recovery (sets self._last_recovery_msg)
        self._aether_recovery_check()

        # Check work stage advancement
        self._check_work_stage_advancement()

    def _quality_compatible(self, sub_a: Substance, sub_b: Substance) -> tuple:
        """Check if two substances are quality-compatible for conjunction.

        Returns: (compatible: bool, bonus: bool, message: str)
        """
        hot_a, cold_a = sub_a.qualities["hot"], sub_a.qualities["cold"]
        dry_a, wet_a = sub_a.qualities["dry"], sub_a.qualities["wet"]
        hot_b, cold_b = sub_b.qualities["hot"], sub_b.qualities["cold"]
        dry_b, wet_b = sub_b.qualities["dry"], sub_b.qualities["wet"]

        # Check active quality opposition (hot vs cold)
        active_ok = abs(hot_a - cold_b) >= 4 and abs(cold_a - hot_b) >= 4
        # Check passive quality opposition (dry vs wet)
        passive_ok = abs(dry_a - wet_b) >= 4 and abs(wet_a - dry_b) >= 4

        # Determine which qualities are conflicting
        conflicts = []
        if not active_ok:
            if hot_a > cold_a and hot_b > cold_b:
                conflicts.append("Both substances are hot-natured and repel each other")
            elif cold_a > hot_a and cold_b > hot_b:
                conflicts.append("Both substances are cold-natured and resist merging")
            else:
                conflicts.append("The active qualities are not in opposition")
        if not passive_ok:
            if dry_a > wet_a and dry_b > wet_b:
                conflicts.append("Both are dry and refuse to bind")
            elif wet_a > dry_a and wet_b > dry_b:
                conflicts.append("Both are wet and slip apart")
            else:
                conflicts.append("The passive qualities are not in opposition")

        if active_ok or passive_ok:
            # Bonus if both strongly met
            bonus = active_ok and passive_ok and abs(hot_a - cold_b) >= 6 and abs(cold_a - hot_b) >= 6 \
                    and abs(dry_a - wet_b) >= 6 and abs(wet_a - dry_b) >= 6
            return (True, bonus, "The substances are compatible.")
        else:
            return (False, False,
                    "The substances repel each other. " + " ".join(conflicts))

    def _purify_effect(self, operation: str, substance: Substance):
        """Apply purity changes based on operation correctness and type."""
        # Correct operations raise purity slightly
        correct_ops_for_state = {
            "solid": ["calcine", "triturate", "sublimate", "conjoin"],
            "powder": ["dissolve"],
            "ash": ["dissolve"],
            "liquid": ["distill", "coagulate"],
            "vapor": ["coagulate"],
            "solution": ["coagulate", "separate"],
            "fixed": ["conjoin"],
        }

        is_correct = substance.state in correct_ops_for_state and \
                     operation in correct_ops_for_state[substance.state]

        if operation == "sublimate":
            substance.purity = min(1.0, substance.purity + 0.2)
        elif operation == "distill":
            substance.purity = min(1.0, substance.purity + 0.15)
        elif operation == "calcine" and substance.state not in ("solid",):
            # Wrong operation for state
            substance.purity = max(0.0, substance.purity - 0.2)
        elif not is_correct and substance.state not in ("solid", "liquid", "powder", "ash", "vapor", "solution", "fixed"):
            # Unknown state, wrong operation
            substance.purity = max(0.0, substance.purity - 0.15)
        elif is_correct:
            substance.purity = min(1.0, substance.purity + 0.05)
        else:
            substance.purity = max(0.0, substance.purity - 0.1)

    def _side_reaction_check(self, substance: Substance) -> bool:
        """Check if a side-reaction occurs (40% chance when purity < 0.3).
        Uses a deterministic check based on substance ID and operation count.
        """
        if substance.purity >= 0.3:
            return False
        # Deterministic seed from character codes (no builtin hash())
        seed = sum(ord(c) for c in substance.id) + self.config.atelier.total_operations * 7
        # Use modulo to get deterministic 40% chance
        return (seed % 10) < 4

    def _journal_entry(self, text: str):
        """Add an entry to the journal."""
        if text not in self.config.journal.entries:
            self.config.journal.entries.append(text)

    def _hint_entry(self, text: str):
        """Add a hint to the journal."""
        if text not in self.config.journal.recipe_hints:
            self.config.journal.recipe_hints.append(text)

    # ------------------------------------------------------------------
    # Quality description helpers (for inspect)
    # ------------------------------------------------------------------

    def _describe_qualities(self, qualities: Dict[str, int]) -> str:
        """Convert numeric qualities to vague descriptive text."""
        hot, cold, dry, wet = qualities["hot"], qualities["cold"], qualities["dry"], qualities["wet"]

        desc_parts = []
        if hot >= 7:
            desc_parts.append("burns hot to the touch")
        elif hot >= 4:
            desc_parts.append("feels warm")
        else:
            desc_parts.append("feels cool")

        if cold >= 7:
            desc_parts.append("radiates a biting cold")
        elif cold >= 4:
            desc_parts.append("is slightly chilly")

        if dry >= 7:
            desc_parts.append("crumbles easily in your fingers")
        elif dry >= 4:
            desc_parts.append("feels somewhat dry")

        if wet >= 7:
            desc_parts.append("leaves a dampness on your skin")
        elif wet >= 4:
            desc_parts.append("feels slightly moist")

        return "It " + ", ".join(desc_parts) + "."

    def _describe_purity(self, purity: float) -> str:
        """Convert numeric purity to a quality band."""
        for threshold, band in QUALITY_BANDS:
            if purity >= threshold:
                return band
        return "corrupted"

    # ------------------------------------------------------------------
    # Operation execution
    # ------------------------------------------------------------------

    def _execute_operation(self, operation: str, apparatus: Apparatus) -> str:
        """Execute an operation on the loaded apparatus contents.

        Returns a descriptive result string.
        """
        atelier = self.config.atelier
        contents = list(apparatus.contents)  # copy

        if not contents:
            return f"The {apparatus.name} is empty. Load a substance first."

        # Validate operation-apparatus mapping
        expected_app = OP_APPARATUS.get(operation)
        if expected_app != apparatus.id:
            return f"You cannot {operation} in a {apparatus.name}."

        # Check apparatus state
        if apparatus.state != "ready":
            return f"The {apparatus.name} is not ready."

        # Check Aether sufficiency
        cost = self._calculate_aether_cost(operation, contents)
        if atelier.aether < cost:
            # Hidden cushion: if aether < 10 and not rubedo, restore 1 before failing
            if atelier.aether < 10 and atelier.work_stage != "rubedo":
                atelier.aether = min(100, atelier.aether + 1)
                if atelier.aether < cost:
                    return ("The athanor's flame gutters. There is not enough Aether in the "
                            "atelier to perform this operation. The Aether is depleted.")
            else:
                return ("The athanor's flame gutters. There is not enough Aether in the "
                        "atelier to perform this operation. The Aether is depleted.")

        # Check work stage gates for special operations
        if operation == "ferment":
            stage_idx = STAGE_ORDER.index(atelier.work_stage)
            if stage_idx < 2:  # Need at least Citrinitas
                return ("You attempt the fermentation, but the atelier is not ready. "
                        "The substance merely spoils without transformation. "
                        "More diverse work is needed to advance the ambient state.")

        # Additional checks for operations with two substances
        if operation == "conjoin" and len(contents) < 2:
            return "Conjunction requires two substances loaded. Load a second substance first."

        # ----------------------------------------------------------------
        # Resolve operation
        # ----------------------------------------------------------------

        self._last_recovery_msg = ""

        # Check for specific single-substance recipes (any operation, any count)
        recipe_key = (operation, tuple(contents))
        if recipe_key in SINGLE_SUBSTANCE_RECIPES:
            result = self._execute_single_recipe(operation, apparatus, recipe_key,
                                                  SINGLE_SUBSTANCE_RECIPES[recipe_key])
            return result + self._last_recovery_msg

        # Check for specific two-substance recipes (frozenset for order-independence)
        contents_set = frozenset(contents)
        recipe_key_2 = (operation, contents_set)
        if recipe_key_2 in TWO_SUBSTANCE_RECIPES:
            recipe = TWO_SUBSTANCE_RECIPES[recipe_key_2]
            # Check min_stage requirement
            min_stage = recipe.get("min_stage")
            if min_stage:
                stage_idx = STAGE_ORDER.index(atelier.work_stage)
                min_idx = STAGE_ORDER.index(min_stage)
                if stage_idx < min_idx:
                    return (f"The substances resist combination. The current ambient state of "
                            f"the atelier is not refined enough for this working. "
                            f"Continue your diverse operations to advance the work.")

            # Known recipe — skip quality compatibility check (that is for generic conjunctions)
            # only check for side reactions
            for sid in contents:
                sub = self._find_substance_by_id(sid)
                if sub and self._side_reaction_check(sub):
                    # Side reaction - produce tarry mess
                    self._hint_entry(
                        f"A foul green smoke billowed from the {apparatus.name}. Impure substances react unpredictably."
                    )
                    # Consume Aether (no recovery for failure)
                    atelier.aether -= cost
                    return (f"A foul green smoke billows from the {apparatus.name}. "
                            f"What remains is an impure, tarry mess. The substances are ruined.")

            # Execute the recipe (no quality bonus for known recipes)
            result = self._execute_two_substance_recipe(operation, apparatus, recipe_key_2,
                                                         recipe, False)
            return result + self._last_recovery_msg

        # Generic / state-based operations
        if operation == "calcine" and len(contents) == 1:
            result = self._generic_calcine(operation, apparatus, contents[0])
        elif operation == "triturate" and len(contents) == 1:
            result = self._generic_triturate(operation, apparatus, contents[0])
        elif operation == "sublimate" and len(contents) == 1:
            result = self._generic_sublimate(operation, apparatus, contents[0])
        elif operation == "dissolve" and len(contents) >= 1:
            result = self._generic_dissolve(operation, apparatus, contents)
        elif operation == "coagulate" and len(contents) == 1:
            result = self._generic_coagulate(operation, apparatus, contents[0])
        elif operation == "distill" and len(contents) >= 1:
            result = self._generic_distill(operation, apparatus, contents)
        elif operation == "digest" and len(contents) >= 1:
            result = self._generic_digest(operation, apparatus, contents)
        elif operation == "separate" and len(contents) >= 1:
            result = self._generic_separate(operation, apparatus, contents)
        elif operation == "ferment" and len(contents) == 1:
            result = self._generic_ferment(operation, apparatus, contents[0])
        elif operation == "conjoin" and len(contents) >= 2:
            result = self._generic_conjoin(operation, apparatus, contents)
        else:
            result = f"Nothing happens. The {operation} cannot be performed on the current contents of the {apparatus.name}."

        return result + self._last_recovery_msg

    def _execute_single_recipe(self, operation: str, apparatus: Apparatus,
                               recipe_key: tuple, recipe: dict) -> str:
        """Execute a single-substance recipe."""
        input_id = recipe_key[1][0]
        input_sub = self._find_substance_by_id(input_id)

        if not input_sub:
            return f"The substance is not available."

        # Check for side reactions
        if self._side_reaction_check(input_sub):
            atelier = self.config.atelier
            cost = self._calculate_aether_cost(operation, [input_id])
            atelier.aether -= cost
            self._hint_entry(
                f"A foul green smoke billowed from the {apparatus.name}. Impure substances react unpredictably."
            )
            return (f"A foul green smoke billows from the {apparatus.name}. "
                    f"What remains is an impure, tarry mess. The {input_sub.name} is ruined.")

        # Consume Aether
        atelier = self.config.atelier
        cost = self._calculate_aether_cost(operation, [input_id])
        atelier.aether -= cost

        # Apply purity changes
        self._purify_effect(operation, input_sub)

        # Create result substance
        result_data = dict(recipe)
        result_data["purity"] = input_sub.purity  # inherit purity
        result_data["discovered"] = True
        result_sub = self._add_or_increment_substance(result_data)

        # Update apparatus contents
        apparatus.contents = [result_sub.id]

        # Update operation tracking
        self._update_operation_tracking(operation)

        # Planetary correspondence effect
        day_planet = DAY_PLANET_MAP.get(atelier.day_phase)
        bonus_msg = ""
        if input_sub.planetary_correspondence and input_sub.planetary_correspondence == day_planet:
            result_sub.purity = min(1.0, result_sub.purity + 0.05)
            bonus_msg = " The substance gleams with an inner light — as if the stars themselves smile upon this labour."

        # Journal entry
        self._journal_entry(f"Discovered: {result_sub.name} — produced by {operation} on {input_sub.name}.")

        # Side-reaction check on output (if input was very impure, output might be too)
        if result_sub.purity < 0.3:
            return (f"The {input_sub.name} in the {apparatus.name} transforms, but the result is "
                    f"impure and unreliable. You have produced {result_sub.name}, though it is tainted.{bonus_msg}")

        return (f"The {input_sub.name} in the {apparatus.name} transforms! "
                f"You have produced {result_sub.name}.{bonus_msg}")

    def _execute_two_substance_recipe(self, operation: str, apparatus: Apparatus,
                                      recipe_key: tuple, recipe: dict, bonus: bool) -> str:
        """Execute a two-substance recipe (conjoin, dissolve, distill, digest)."""
        contents_set = recipe_key[1]
        contents_list = list(contents_set)
        input_a = self._find_substance_by_id(contents_list[0])
        input_b = self._find_substance_by_id(contents_list[1])

        if not input_a or not input_b:
            return "One of the required substances is not available."

        # Consume Aether
        atelier = self.config.atelier
        cost = self._calculate_aether_cost(operation, contents_list)
        atelier.aether -= cost

        # Apply purity changes to inputs
        self._purify_effect(operation, input_a)
        self._purify_effect(operation, input_b)

        # Check if either substance is a catalyst (not consumed)
        result_quantity = 1
        for sid in contents_list:
            sub = self._find_substance_by_id(sid)
            if sub and sub.is_catalyst:
                # Catalyst is not consumed; return to inventory
                pass  # stay in inventory

        # Create result substance
        result_data = dict(recipe)
        # Average the purity of inputs
        result_data["purity"] = round((input_a.purity + input_b.purity) / 2, 2)
        if bonus:
            result_data["purity"] = min(1.0, result_data["purity"] + 0.1)
        result_data["discovered"] = True

        # Check if catalyst is involved (not consumed means we still have it)
        has_catalyst = input_a.is_catalyst or input_b.is_catalyst

        result_sub = self._add_or_increment_substance(result_data)

        # Update apparatus contents to the result
        apparatus.contents = [result_sub.id]

        # Update operation tracking
        self._update_operation_tracking(operation)

        # Planetary correspondence effect
        day_planet = DAY_PLANET_MAP.get(atelier.day_phase)
        bonus_msg = ""
        for sid in contents_list:
            sub = self._find_substance_by_id(sid)
            if sub and sub.planetary_correspondence and sub.planetary_correspondence == day_planet:
                result_sub.purity = min(1.0, result_sub.purity + 0.05)
                bonus_msg = " A celestial harmony blesses the working — the result shines with unusual purity!"
                break

        # Journal entry
        self._journal_entry(
            f"Discovered: {result_sub.name} — produced by {operation} of "
            f"{input_a.name} and {input_b.name}."
        )

        consumption_note = ""
        if has_catalyst:
            consumption_note = " The catalyst remains unconsumed."

        return (f"The substances merge in the {apparatus.name}. "
                f"You have produced {result_sub.name}!{consumption_note}{bonus_msg}")

    # ------------------------------------------------------------------
    # Generic / state-based operations
    # ------------------------------------------------------------------

    def _generic_calcine(self, operation: str, apparatus: Apparatus, substance_id: str) -> str:
        sub = self._find_substance_by_id(substance_id)
        if not sub:
            return "The substance is not available."

        if sub.state not in STATE_TRANSITIONS.get("calcine", {}):
            return (f"The {sub.name} is in a {sub.state} state and cannot be calcined. "
                    f"Only solid substances can be calcined.")

        # Check side reactions
        if self._side_reaction_check(sub):
            atelier = self.config.atelier
            cost = self._calculate_aether_cost(operation, [substance_id])
            atelier.aether -= cost
            self._hint_entry(f"A foul green smoke billowed from the {apparatus.name}.")
            return f"A foul green smoke billows from the {apparatus.name}. The {sub.name} is ruined."

        atelier = self.config.atelier
        cost = self._calculate_aether_cost(operation, [substance_id])
        atelier.aether -= cost

        new_state = STATE_TRANSITIONS["calcine"][sub.state]
        self._purify_effect(operation, sub)

        # Create calcined version
        result_id = f"calcined_{substance_id}"
        result_data = {
            "id": result_id,
            "name": f"Calcined {sub.name}",
            "category": "intermediate",
            "state": new_state,
            "purity": sub.purity,
            "qualities": dict(sub.qualities),  # inherit qualities approximately
            "discovered": True,
        }
        # Slightly shift qualities
        result_data["qualities"]["hot"] = min(10, sub.qualities["hot"] + 1)
        result_data["qualities"]["dry"] = min(10, sub.qualities["dry"] + 1)

        result_sub = self._add_or_increment_substance(result_data)
        apparatus.contents = [result_sub.id]
        self._update_operation_tracking(operation)

        return (f"The {sub.name} blackens and crumbles in the {apparatus.name}, "
                f"transforming into {result_sub.name}.")

    def _generic_triturate(self, operation: str, apparatus: Apparatus, substance_id: str) -> str:
        sub = self._find_substance_by_id(substance_id)
        if not sub:
            return "The substance is not available."

        if sub.state not in STATE_TRANSITIONS.get("triturate", {}):
            return (f"The {sub.name} is in a {sub.state} state and cannot be triturated. "
                    f"Only solid substances can be ground to powder.")

        if self._side_reaction_check(sub):
            atelier = self.config.atelier
            cost = self._calculate_aether_cost(operation, [substance_id])
            atelier.aether -= cost
            self._hint_entry(f"The mortar produced a foul-smelling dust.")
            return f"A foul-smelling dust rises from the {apparatus.name}. The {sub.name} is tainted."

        atelier = self.config.atelier
        cost = self._calculate_aether_cost(operation, [substance_id])
        atelier.aether -= cost

        new_state = STATE_TRANSITIONS["triturate"][sub.state]
        self._purify_effect(operation, sub)

        result_id = f"powdered_{substance_id}"
        result_data = {
            "id": result_id,
            "name": f"Powdered {sub.name}",
            "category": "intermediate",
            "state": new_state,
            "purity": sub.purity,
            "qualities": dict(sub.qualities),
            "discovered": True,
        }
        result_sub = self._add_or_increment_substance(result_data)
        apparatus.contents = [result_sub.id]
        self._update_operation_tracking(operation)

        return (f"You grind the {sub.name} in the {apparatus.name} until it becomes a fine "
                f"powder. You have produced {result_sub.name}.")

    def _generic_sublimate(self, operation: str, apparatus: Apparatus, substance_id: str) -> str:
        sub = self._find_substance_by_id(substance_id)
        if not sub:
            return "The substance is not available."

        if sub.state not in STATE_TRANSITIONS.get("sublimate", {}):
            return (f"The {sub.name} is in a {sub.state} state and cannot be sublimated. "
                    f"Only solid substances can be sublimated.")

        if self._side_reaction_check(sub):
            atelier = self.config.atelier
            cost = self._calculate_aether_cost(operation, [substance_id])
            atelier.aether -= cost
            self._hint_entry(f"The sublimation flask filled with foul vapours.")
            return f"Foul vapours fill the {apparatus.name}. The {sub.name} is corrupted."

        atelier = self.config.atelier
        cost = self._calculate_aether_cost(operation, [substance_id])
        atelier.aether -= cost

        self._purify_effect(operation, sub)

        result_id = f"sublimed_{substance_id}"
        result_data = {
            "id": result_id,
            "name": f"Sublimed {sub.name}",
            "category": "intermediate",
            "state": "solid",
            "purity": min(1.0, sub.purity + 0.2),  # sublimation purifies
            "qualities": dict(sub.qualities),
            "discovered": True,
        }
        result_sub = self._add_or_increment_substance(result_data)
        apparatus.contents = [result_sub.id]
        self._update_operation_tracking(operation)

        return (f"The {sub.name} rises as a vapour and condenses into purified crystals "
                f"in the {apparatus.name}. You have produced {result_sub.name}.")

    def _generic_dissolve(self, operation: str, apparatus: Apparatus, contents: List[str]) -> str:
        # Check if one of the loaded substances is water
        has_water = any(self._find_substance_by_id(sid) and
                        self._find_substance_by_id(sid).id == "water_element" for sid in contents)
        other_sids = [sid for sid in contents if not (
            self._find_substance_by_id(sid) and self._find_substance_by_id(sid).id == "water_element"
        )]

        if not other_sids:
            return "You need a substance to dissolve, and a liquid medium (like Water)."

        target = self._find_substance_by_id(other_sids[0])
        if not target:
            return "The substance to dissolve is not available."

        if target.state not in STATE_TRANSITIONS.get("dissolve", {}):
            return (f"The {target.name} is in a {target.state} state and cannot be dissolved. "
                    f"Only solid, powder, or ash substances can be dissolved.")

        if not has_water:
            return f"You need a liquid medium (such as Water) to dissolve the {target.name}."

        if self._side_reaction_check(target):
            atelier = self.config.atelier
            cost = self._calculate_aether_cost(operation, contents)
            atelier.aether -= cost
            self._hint_entry(f"A foul green smoke billowed from the {apparatus.name}.")
            return f"A foul green smoke billows from the {apparatus.name}. The dissolution fails."

        atelier = self.config.atelier
        cost = self._calculate_aether_cost(operation, contents)
        atelier.aether -= cost

        self._purify_effect(operation, target)

        result_id = f"solution_of_{other_sids[0]}"
        result_data = {
            "id": result_id,
            "name": f"Solution of {target.name}",
            "category": "intermediate",
            "state": "solution",
            "purity": target.purity,
            "qualities": dict(target.qualities),
            "discovered": True,
        }
        # Blend qualities with water
        water = self._find_substance_by_id("water_element")
        if water:
            for q in ["hot", "cold", "dry", "wet"]:
                result_data["qualities"][q] = (target.qualities[q] + water.qualities[q]) // 2

        result_sub = self._add_or_increment_substance(result_data)
        apparatus.contents = [result_sub.id]
        self._update_operation_tracking(operation)

        return (f"The {target.name} dissolves in the water within the {apparatus.name}, "
                f"forming a liquid solution. You have produced {result_sub.name}.")

    def _generic_coagulate(self, operation: str, apparatus: Apparatus, substance_id: str) -> str:
        sub = self._find_substance_by_id(substance_id)
        if not sub:
            return "The substance is not available."

        if sub.state not in STATE_TRANSITIONS.get("coagulate", {}):
            return (f"The {sub.name} is in a {sub.state} state and cannot be coagulated. "
                    f"Only liquid, vapour, or solution substances can be coagulated.")

        # Check apparatus temperature
        if apparatus.temperature not in ("cool", "ambient"):
            return (f"The {apparatus.name} is too warm for coagulation. "
                    f"Set it to a cool temperature first.")

        if self._side_reaction_check(sub):
            atelier = self.config.atelier
            cost = self._calculate_aether_cost(operation, [substance_id])
            atelier.aether -= cost
            self._hint_entry(f"A foul green smoke billowed from the {apparatus.name}.")
            return f"A foul green smoke billows from the {apparatus.name}. The coagulation fails."

        atelier = self.config.atelier
        cost = self._calculate_aether_cost(operation, [substance_id])
        atelier.aether -= cost

        new_state = STATE_TRANSITIONS["coagulate"][sub.state]
        self._purify_effect(operation, sub)

        result_id = f"fixed_{substance_id}"
        result_data = {
            "id": result_id,
            "name": f"Fixed {sub.name.replace('Solution of ', '')}",
            "category": "intermediate",
            "state": new_state,
            "purity": sub.purity,
            "qualities": dict(sub.qualities),
            "discovered": True,
        }
        result_sub = self._add_or_increment_substance(result_data)
        apparatus.contents = [result_sub.id]
        self._update_operation_tracking(operation)

        return (f"The solution crystallizes in the cool {apparatus.name}, forming a fixed solid. "
                f"You have produced {result_sub.name}.")

    def _generic_distill(self, operation: str, apparatus: Apparatus, contents: List[str]) -> str:
        sub = self._find_substance_by_id(contents[0])
        if not sub:
            return "The substance is not available."

        if sub.state not in ("liquid", "solution"):
            return (f"The {sub.name} is in a {sub.state} state and cannot be distilled. "
                    f"Only liquids and solutions can be distilled.")

        if self._side_reaction_check(sub):
            atelier = self.config.atelier
            cost = self._calculate_aether_cost(operation, contents)
            atelier.aether -= cost
            self._hint_entry(f"The alembic filled with foul vapours.")
            return f"Foul vapours fill the {apparatus.name}. The distillation fails."

        atelier = self.config.atelier
        cost = self._calculate_aether_cost(operation, contents)
        atelier.aether -= cost

        self._purify_effect(operation, sub)

        # Distill splits into volatile (vapor) and fixed (liquid residue)
        volatile_id = f"spirit_of_{contents[0]}"
        volatile_data = {
            "id": volatile_id,
            "name": f"Spirit of {sub.name}",
            "category": "intermediate",
            "state": "vapor",
            "purity": min(1.0, sub.purity + 0.15),
            "qualities": dict(sub.qualities),
            "discovered": True,
        }
        fixed_id = f"residue_of_{contents[0]}"
        fixed_data = {
            "id": fixed_id,
            "name": f"Fixed Residue of {sub.name}",
            "category": "intermediate",
            "state": "liquid",
            "purity": max(0.0, sub.purity - 0.05),
            "qualities": dict(sub.qualities),
            "discovered": True,
        }

        volatile = self._add_or_increment_substance(volatile_data)
        fixed = self._add_or_increment_substance(fixed_data)

        apparatus.contents = [volatile.id, fixed.id]
        self._update_operation_tracking(operation)

        return (f"The {sub.name} separates in the {apparatus.name}. A volatile spirit rises "
                f"as vapour, leaving a fixed residue behind. You have produced "
                f"{volatile.name} and {fixed.name}.")

    def _generic_digest(self, operation: str, apparatus: Apparatus, contents: List[str]) -> str:
        if len(contents) == 1:
            sub = self._find_substance_by_id(contents[0])
            if not sub:
                return "The substance is not available."

            if self._side_reaction_check(sub):
                atelier = self.config.atelier
                cost = self._calculate_aether_cost(operation, contents)
                atelier.aether -= cost
                self._hint_entry(f"The athanor produced a foul odour.")
                return f"A foul odour rises from the {apparatus.name}. The digestion fails."

            atelier = self.config.atelier
            cost = self._calculate_aether_cost(operation, contents)
            atelier.aether -= cost

            self._purify_effect(operation, sub)

            result_id = f"matured_{contents[0]}"
            result_data = {
                "id": result_id,
                "name": f"Matured {sub.name}",
                "category": "intermediate",
                "state": sub.state,
                "purity": min(1.0, sub.purity + 0.05),
                "qualities": dict(sub.qualities),
                "discovered": True,
            }
            result_sub = self._add_or_increment_substance(result_data)
            apparatus.contents = [result_sub.id]
            self._update_operation_tracking(operation)

            return (f"The {sub.name} matures slowly in the gentle warmth of the {apparatus.name}. "
                    f"It has been transformed into {result_sub.name}.")

        # Two-substance digestion
        return self._generic_two_substance_digest(operation, apparatus, contents)

    def _generic_two_substance_digest(self, operation: str, apparatus: Apparatus, contents: List[str]) -> str:
        """Handle two-substance digestion (e.g., iron + sulphur → vitriol)."""
        # Try to find a matching recipe first
        contents_set = frozenset(contents)
        recipe_key = (operation, contents_set)
        if recipe_key in TWO_SUBSTANCE_RECIPES:
            return self._execute_two_substance_recipe(operation, apparatus, recipe_key,
                                                      TWO_SUBSTANCE_RECIPES[recipe_key], False)

        # Generic two-substance digestion
        sub_a = self._find_substance_by_id(contents[0])
        sub_b = self._find_substance_by_id(contents[1])
        if not sub_a or not sub_b:
            return "One of the substances is not available."

        atelier = self.config.atelier
        cost = self._calculate_aether_cost(operation, contents)
        atelier.aether -= cost

        self._purify_effect(operation, sub_a)
        self._purify_effect(operation, sub_b)

        result_id = f"digested_{contents[0]}_{contents[1]}"
        result_data = {
            "id": result_id,
            "name": f"Digested Compound of {sub_a.name} and {sub_b.name}",
            "category": "compound",
            "state": "liquid",
            "purity": round((sub_a.purity + sub_b.purity) / 2, 2),
            "qualities": {
                "hot": (sub_a.qualities["hot"] + sub_b.qualities["hot"]) // 2,
                "cold": (sub_a.qualities["cold"] + sub_b.qualities["cold"]) // 2,
                "dry": (sub_a.qualities["dry"] + sub_b.qualities["dry"]) // 2,
                "wet": (sub_a.qualities["wet"] + sub_b.qualities["wet"]) // 2,
            },
            "discovered": True,
        }
        result_sub = self._add_or_increment_substance(result_data)
        apparatus.contents = [result_sub.id]
        self._update_operation_tracking(operation)

        return (f"The {sub_a.name} and {sub_b.name} merge slowly in the warmth of the "
                f"{apparatus.name}, forming {result_sub.name}.")

    def _generic_separate(self, operation: str, apparatus: Apparatus, contents: List[str]) -> str:
        # Separate mixed contents into individual components
        if len(contents) < 2:
            return f"The {apparatus.name} only holds one substance. There is nothing to separate."

        atelier = self.config.atelier
        cost = self._calculate_aether_cost(operation, contents)
        atelier.aether -= cost

        # Return both substances to inventory (they were already consumed on load)
        # Actually, the substances are still referenced by the apparatus contents.
        # We just need to make them available again.
        results = []
        for sid in contents:
            sub = self._find_substance_by_id(sid)
            if sub:
                sub.quantity += 1 if sub.quantity != -1 else 0
                results.append(sub.name)

        apparatus.contents = []
        self._update_operation_tracking(operation)

        return (f"The mixture separates in the {apparatus.name}. You recover "
                f"{' and '.join(results)}.")

    def _generic_ferment(self, operation: str, apparatus: Apparatus, substance_id: str) -> str:
        sub = self._find_substance_by_id(substance_id)
        if not sub:
            return "The substance is not available."

        # Need warm/gentle temperature for fermentation
        if apparatus.temperature not in ("warm", "gentle", "slow_fire"):
            return (f"The {apparatus.name} is not at the right temperature for fermentation. "
                    f"Set it to a warm, gentle heat.")

        if self._side_reaction_check(sub):
            atelier = self.config.atelier
            cost = self._calculate_aether_cost(operation, [substance_id])
            atelier.aether -= cost
            self._hint_entry(f"The athanor produced a foul odour of decay.")
            return f"A foul odour of decay rises from the {apparatus.name}. The fermentation fails."

        atelier = self.config.atelier
        cost = self._calculate_aether_cost(operation, [substance_id])
        atelier.aether -= cost

        self._purify_effect(operation, sub)

        result_id = f"putrefied_{substance_id}"
        result_data = {
            "id": result_id,
            "name": f"Putrefied {sub.name}",
            "category": "intermediate",
            "state": "putrefied",
            "purity": max(0.0, sub.purity - 0.1),  # fermentation reduces purity
            "qualities": dict(sub.qualities),
            "discovered": True,
        }
        result_sub = self._add_or_increment_substance(result_data)
        apparatus.contents = [result_sub.id]
        self._update_operation_tracking(operation)

        return (f"The {sub.name} darkens and softens in the warm {apparatus.name}, "
                f"putrefying into a black, earthy mass. You have produced {result_sub.name}.")

    def _generic_conjoin(self, operation: str, apparatus: Apparatus, contents: List[str]) -> str:
        """Generic conjunction of two substances without a specific recipe."""
        sub_a = self._find_substance_by_id(contents[0])
        sub_b = self._find_substance_by_id(contents[1])
        if not sub_a or not sub_b:
            return "One of the substances is not available."

        # Check quality compatibility
        compatible, bonus, compat_msg = self._quality_compatible(sub_a, sub_b)
        if not compatible:
            for sid in contents:
                sub = self._find_substance_by_id(sid)
                if sub:
                    sub.purity = max(0.0, sub.purity - 0.05)
            self._hint_entry(
                f"The combination of {sub_a.name} and {sub_b.name} failed due to quality incompatibility."
            )
            return (f"The {sub_a.name} and {sub_b.name} hiss and refuse to merge. "
                    f"{compat_msg} They separate back into their components.")

        # Check for extreme opposition
        hot_a, cold_a = sub_a.qualities["hot"], sub_a.qualities["cold"]
        hot_b, cold_b = sub_b.qualities["hot"], sub_b.qualities["cold"]
        dry_a, wet_a = sub_a.qualities["dry"], sub_a.qualities["wet"]
        dry_b, wet_b = sub_b.qualities["dry"], sub_b.qualities["wet"]
        if abs(hot_a - cold_b) > 6 or abs(cold_a - hot_b) > 6 \
                or abs(dry_a - wet_b) > 6 or abs(wet_a - dry_b) > 6:
            for sid in contents:
                sub = self._find_substance_by_id(sid)
                if sub:
                    sub.purity = max(0.0, sub.purity - 0.1)
            return ("The substances violently repel each other. Some is lost in the "
                    "ensuing flare of conflicting energies.")

        # Side reaction check
        for sid in contents:
            sub = self._find_substance_by_id(sid)
            if sub and self._side_reaction_check(sub):
                atelier = self.config.atelier
                cost = self._calculate_aether_cost(operation, contents)
                atelier.aether -= cost
                self._hint_entry(f"A foul green smoke billowed from the {apparatus.name}.")
                return f"A foul green smoke billows from the {apparatus.name}. The conjunction fails."

        atelier = self.config.atelier
        cost = self._calculate_aether_cost(operation, contents)
        atelier.aether -= cost

        self._purify_effect(operation, sub_a)
        self._purify_effect(operation, sub_b)

        # Create generic compound
        result_id = f"compound_{contents[0]}_{contents[1]}"
        result_data = {
            "id": result_id,
            "name": f"Compound of {sub_a.name} and {sub_b.name}",
            "category": "compound",
            "state": "solid",
            "purity": round((sub_a.purity + sub_b.purity) / 2, 2),
            "qualities": {
                "hot": (sub_a.qualities["hot"] + sub_b.qualities["hot"]) // 2,
                "cold": (sub_a.qualities["cold"] + sub_b.qualities["cold"]) // 2,
                "dry": (sub_a.qualities["dry"] + sub_b.qualities["dry"]) // 2,
                "wet": (sub_a.qualities["wet"] + sub_b.qualities["wet"]) // 2,
            },
            "discovered": True,
        }
        if bonus:
            result_data["purity"] = min(1.0, result_data["purity"] + 0.1)

        result_sub = self._add_or_increment_substance(result_data)
        apparatus.contents = [result_sub.id]
        self._update_operation_tracking(operation)

        return (f"The {sub_a.name} and {sub_b.name} merge in the {apparatus.name}, "
                f"forming {result_sub.name}.")

    # ------------------------------------------------------------------
    # TOOLS
    # ------------------------------------------------------------------

    @tool
    def examine(self, target: str) -> str:
        """Examine a target in the atelier to get a detailed description.

        Args:
            target: One of 'atelier', a substance name, an apparatus name, or 'journal'.

        Returns:
            A detailed text description of the target.
        """
        target_lower = target.strip().lower()

        if target_lower == "atelier":
            return self._examine_atelier()
        elif target_lower == "journal":
            return self._examine_journal()
        else:
            # Try substance first
            sub = self._get_substance(target)
            if sub is not None:
                return self._examine_substance(sub)
            # Try apparatus
            app = self._find_apparatus_by_name(target)
            if app is not None:
                return self._examine_apparatus(app)

        return "You see nothing by that name."

    def _examine_atelier(self) -> str:
        atelier = self.config.atelier
        lines = []

        # Ambient description based on work_stage
        stage_descriptions = {
            "nigredo": "A black pall hangs over the room. The shadows seem to deepen in the corners.",
            "albedo": "The walls have taken on a pale, silvery sheen. A gentle white light permeates the workshop.",
            "citrinitas": "A golden warmth suffuses the air. The workshop glows with a mellow, amber light.",
            "rubedo": "Deep crimson flares at the edges of your vision. The very air seems charged with a blood-red hue.",
        }
        lines.append(stage_descriptions.get(atelier.work_stage, ""))

        # Aether level (vague)
        if atelier.aether >= 40:
            lines.append("The air feels charged with ambient Aether. The athanor burns bright and steady.")
        elif atelier.aether >= 20:
            lines.append("The glow of the athanor is steady but not as bright as it once was. The Aether is moderate.")
        elif atelier.aether >= 10:
            lines.append("The athanor's flame sputters. The Aether is running low.")
        else:
            lines.append("The athanor's flame is barely a flicker. The Aether is nearly depleted.")

        lines.append("")

        # Available apparatus
        lines.append("Apparatus:")
        for app_id, app in sorted(self.config.apparatus.items(), key=lambda x: x[0]):
            state_str = "ready" if app.state == "ready" else app.state
            contents_str = ""
            if app.contents:
                sub_names = []
                for sid in app.contents:
                    s = self._find_substance_by_id(sid)
                    sub_names.append(s.name if s else sid)
                contents_str = f" [holds: {', '.join(sub_names)}]"
            lines.append(f"  - {app.name} ({state_str}, {app.temperature}){contents_str}")

        lines.append("")

        # Available substances
        lines.append("Substances at hand:")
        for sid, sub in sorted(self.config.substances.items(), key=lambda x: x[0]):
            if sub.quantity == 0:
                continue
            qty_str = "infinite" if sub.quantity == -1 else str(sub.quantity)
            disc_str = "" if sub.discovered else " [undiscovered]"
            lines.append(f"  - {sub.name} ({sub.category}, {sub.state}, qty: {qty_str}){disc_str}")

        return "\n".join(lines)

    def _examine_substance(self, sub: Substance) -> str:
        qty_str = "infinite" if sub.quantity == -1 else str(sub.quantity)
        return (f"{sub.name}\n"
                f"  Category: {sub.category}\n"
                f"  State: {sub.state}\n"
                f"  Quantity: {qty_str}")

    def _examine_apparatus(self, app: Apparatus) -> str:
        lines = [f"{app.name}", f"  {app.description}"]
        lines.append(f"  Temperature: {app.temperature}")
        lines.append(f"  State: {app.state}")
        if app.contents:
            sub_names = []
            for sid in app.contents:
                s = self._find_substance_by_id(sid)
                sub_names.append(s.name if s else sid)
            lines.append(f"  Contents: {', '.join(sub_names)}")
        else:
            lines.append("  Contents: empty")
        return "\n".join(lines)

    def _examine_journal(self) -> str:
        lines = []
        lines.append("=== Alchemical Journal ===")
        if not self.config.journal.entries:
            lines.append("The journal is empty. Perform operations to discover new knowledge.")
        else:
            lines.append("Discovered Recipes and Compounds:")
            for entry in self.config.journal.entries:
                lines.append(f"  - {entry}")

        if self.config.journal.recipe_hints:
            lines.append("")
            lines.append("Failed attempts (hints):")
            for hint in self.config.journal.recipe_hints:
                lines.append(f"  - {hint}")

        return "\n".join(lines)

    @tool
    def prepare(self, apparatus: str, setting: str) -> str:
        """Change the temperature or setting of an apparatus.

        Args:
            apparatus: Which apparatus to prepare (e.g. crucible, alembic, athanor, mortar, sublimation flask).
            setting: The desired setting. For crucible/athanor: cool, warm, hot, fierce.
                     For alembic: slow_fire, brisk_fire. For mortar: dry, wet.
                     For sublimation flask: gentle, strong.

        Returns:
            A description of the result.
        """
        app = self._find_apparatus_by_name(apparatus)
        if app is None:
            return f"You see no apparatus by that name."

        if app.state != "ready":
            return f"The {app.name} is not ready."

        # Check if setting is valid for this apparatus
        valid_settings = APPARATUS_SETTINGS.get(app.id, [])
        if not valid_settings:
            # Try matching by name prefix
            for key, settings in APPARATUS_SETTINGS.items():
                if key in app.id or app.id in key:
                    valid_settings = settings
                    break

        if setting not in valid_settings:
            return f"The {app.name} cannot be set to {setting}."

        app.temperature = setting
        return f"You set the {app.name} to {setting}."

    @tool
    def load(self, apparatus: str, substance: str) -> str:
        """Load a substance into an apparatus.

        Args:
            apparatus: Which apparatus to load into.
            substance: The name of the substance to load.

        Returns:
            A description of the result.
        """
        app = self._find_apparatus_by_name(apparatus)
        if app is None:
            return f"You see no apparatus by that name."

        if app.state != "ready":
            return f"The {app.name} is not ready."

        sub = self._get_substance(substance)
        if sub is None:
            return f"You have no substance called '{substance}'."

        if sub.quantity == 0:
            return f"You have no {sub.name} left."

        if len(app.contents) >= 2:
            existing_names = []
            for sid in app.contents:
                s = self._find_substance_by_id(sid)
                existing_names.append(s.name if s else sid)
            return (f"The {app.name} already holds {', '.join(existing_names)}. "
                    f"Unload some first.")

        # Consume substance (if finite)
        if sub.quantity != -1:
            if sub.quantity <= 0:
                return f"You have no {sub.name} left."
            sub.quantity -= 1

        app.contents.append(sub.id)
        return f"You place the {sub.name} into the {app.name}."

    @tool
    def unload(self, apparatus: str) -> str:
        """Remove contents from an apparatus and return them to inventory.

        Args:
            apparatus: Which apparatus to unload.

        Returns:
            A description of the result.
        """
        app = self._find_apparatus_by_name(apparatus)
        if app is None:
            return f"You see no apparatus by that name."

        if not app.contents:
            return f"The {app.name} holds nothing."

        # Get the contents
        result_names = []
        for sid in app.contents:
            sub = self._find_substance_by_id(sid)
            if sub:
                sub.quantity += 1 if sub.quantity != -1 else 0
                result_names.append(sub.name)
            else:
                # Unknown substance - create it as a generic
                new_sub = Substance(
                    id=sid,
                    name=f"Unknown Substance ({sid})",
                    category="compound",
                    quantity=1,
                )
                self.config.substances[sid] = new_sub
                result_names.append(new_sub.name)

        mass_desc = " and ".join(result_names)
        app.contents = []
        return f"You remove {mass_desc} from the {app.name}."

    @tool
    def operate(self, operation: str, apparatus: str) -> str:
        """Perform an alchemical operation on the loaded substance(s).

        Args:
            operation: One of calcine, distill, digest, sublimate, triturate,
                      dissolve, coagulate, separate, conjoin, ferment.
            apparatus: The apparatus to use. Must match the operation type.

        Returns:
            A flavour description of the result.
        """
        app = self._find_apparatus_by_name(apparatus)
        if app is None:
            return f"You see no apparatus by that name."

        if app.state != "ready":
            return f"The {app.name} is not ready."

        if not app.contents:
            return f"The {app.name} is empty. Load a substance first."

        result = self._execute_operation(operation, app)

        return result

    @tool
    def combine(self, substance_a: str, substance_b: str, apparatus: str = "crucible") -> str:
        """Combine two substances via conjunction in the specified apparatus.
        This is a shortcut for loading both substances and operating conjoin.

        Args:
            substance_a: First substance name.
            substance_b: Second substance name.
            apparatus: Apparatus to use (default: crucible). Crucible is required for conjoin.

        Returns:
            A flavour description of the result.
        """
        app = self._find_apparatus_by_name(apparatus)
        if app is None:
            return f"You see no apparatus by that name."

        if app.state != "ready":
            return f"The {app.name} is not ready."

        # Validate substances exist and are available before mutating state
        sub_a = self._get_substance(substance_a)
        if sub_a is None:
            return f"You have no substance called '{substance_a}'."
        if sub_a.quantity == 0:
            return f"You have no {sub_a.name} left."

        sub_b = self._get_substance(substance_b)
        if sub_b is None:
            return f"You have no substance called '{substance_b}'."
        if sub_b.quantity == 0:
            return f"You have no {sub_b.name} left."

        # Check the apparatus is valid for conjoin BEFORE loading anything
        expected_app = OP_APPARATUS.get("conjoin")
        if expected_app and app.id != expected_app:
            return f"You cannot conjoin in a {app.name}. A crucible is required."

        # Check for adequate Aether before loading (rough check using base cost)
        atelier = self.config.atelier
        rough_cost = OP_BASE_COST.get("conjoin", 10)
        if atelier.aether < rough_cost:
            return ("The athanor's flame gutters. There is not enough Aether in the "
                    "atelier to perform this operation.")

        # Unload any existing contents first (return to inventory)
        if app.contents:
            for sid in app.contents:
                sub = self._find_substance_by_id(sid)
                if sub:
                    sub.quantity += 1 if sub.quantity != -1 else 0
            app.contents = []

        # Now it is safe to mutate state
        if sub_a.quantity != -1:
            sub_a.quantity -= 1
        app.contents.append(sub_a.id)

        if sub_b.quantity != -1:
            sub_b.quantity -= 1
        app.contents.append(sub_b.id)

        result = self._execute_operation("conjoin", app)

        return result

    @tool
    def inspect(self, substance: str) -> str:
        """Perform a deeper analysis of a substance, revealing quality hints and purity band.
        Consumes 1 Aether.

        Args:
            substance: The name of the substance to inspect.

        Returns:
            A text description with qualitative hints about the substance's properties.
        """
        sub = self._get_substance(substance)
        if sub is None:
            return f"You have no such substance."

        # Consume Aether
        atelier = self.config.atelier
        if atelier.aether < 1:
            return "There is not enough Aether to perform the inspection."

        atelier.aether -= 1

        quality_desc = self._describe_qualities(sub.qualities)
        purity_band = self._describe_purity(sub.purity)

        # Additional tactile descriptions based on state
        state_desc = {
            "solid": "It feels dense and solid in your hand.",
            "powder": "It is a fine powder that coats your fingers.",
            "liquid": "It flows like water between your fingers.",
            "vapor": "It is ethereal, barely perceptible to the touch.",
            "ash": "It is light and ashen, crumbling at the slightest touch.",
            "fixed": "It feels hard and crystalline, resistant to change.",
            "solution": "It is a liquid, cool and wet to the touch.",
            "putrefied": "It is a soft, dark mass that smells of decay.",
        }.get(sub.state, "")

        return (f"You examine the {sub.name} closely.\n"
                f"{quality_desc}\n"
                f"{state_desc}\n"
                f"Purity: {purity_band}\n"
                f"It appears to be a {sub.category}.")


TOOL_CLASS = AlchemicalAtelier

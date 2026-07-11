"""
The Alchemist's Laboratory — a hidden-mechanics environment for discovering
alchemical transmutation rules through experimentation.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional

from src.utils.decorator import tool


# =============================================================================
# Database Schema — Pydantic v2 models
# =============================================================================

class Substance(BaseModel):
    """An alchemical substance tracked in the laboratory."""
    id: str = Field(..., pattern=r"^[a-z_]+$", description="Unique key identifier, lowercase, non-empty")
    name: str = Field(..., description="Human-readable display name")
    symbol: str = Field(..., description="Unicode alchemical symbol")
    quantity: int = Field(default=0, ge=0, description="Current stock on the shelf (not counting what's in the alembic)")
    max_quantity: int = Field(default=0, ge=0, description="Restorable maximum quantity")
    discovered: bool = Field(default=False, description="Whether the assistant has ever held this substance")
    description: str = Field(default="", description="Flavor text, grows richer with analysis_count")
    analysis_count: int = Field(default=0, ge=0, le=3, description="How many times analyze() has been called (0-3)")
    qualities: List[str] = Field(default_factory=list, description="Hidden — never exposed directly. Two of hot/cold/wet/dry.")


class Alembic(BaseModel):
    """The single reaction vessel. Only one operation at a time."""
    contents: Optional[str] = Field(default=None, description="ID of substance inside the alembic, or null")
    contents_name: Optional[str] = Field(default=None, description="Display name of contents, or null")
    contents_quantity: int = Field(default=0, ge=0, le=1, description="Whether the alembic holds 1 unit (0 or 1)")
    temperature: str = Field(default="ambient", pattern=r"^(cold|ambient|hot)$", description="Current temperature")
    temp_cycles: int = Field(default=0, ge=0, description="Consecutive operations since temperature last changed")
    residue: Optional[str] = Field(default=None, description="ID of the most recently extracted substance, or null")


class Lab(BaseModel):
    """Top-level laboratory state."""
    phase: str = Field(
        default="calcination",
        pattern=r"^(calcination|dissolution|separation|conjunction|fermentation|distillation|coagulation)$",
        description="Current Magnum Opus phase"
    )
    phase_epoch: int = Field(default=0, ge=0, description="Successful combines since last phase advancement")
    total_combinations_attempted: int = Field(default=0, ge=0, description="Running count of all combine() calls that made it past basic validation")
    total_combinations_succeeded: int = Field(default=0, ge=0, description="Running count of successful combine() calls")
    log: List[dict] = Field(default_factory=list, description="History of operations, max 200 entries")


class Registry(BaseModel):
    """The assistant's discovered knowledge."""
    known_substances: List[str] = Field(default_factory=list, description="Substance IDs that have been discovered")
    known_combinations: List[List[str]] = Field(default_factory=list, description="Known successful combinations [a, b, temp, result_id]")
    failed_combinations: List[List[str]] = Field(default_factory=list, description="Failed combinations [a, b, temp]")
    discovery_notes: List[str] = Field(default_factory=list, description="Auto-generated notes from discoveries")


class AlchemistsLaboratoryState(BaseModel):
    """Complete state of the alchemist's laboratory."""
    current_time: str = Field(default="Anno Domini 1472, the Ides of March", description="In-game time string")
    substances: Dict[str, Substance] = Field(default_factory=dict, description="All substances, keyed by id")
    alembic: Alembic = Field(default_factory=Alembic, description="The reaction vessel")
    lab: Lab = Field(default_factory=Lab, description="The laboratory state")
    registry: Registry = Field(default_factory=Registry, description="Discovered knowledge")


DATABASE_SCHEMA = [Substance, Alembic, Lab, Registry, AlchemistsLaboratoryState]


# =============================================================================
# Reference Data
# =============================================================================

# Analysis description tiers: substance_id -> { tier_num -> description }
ANALYSIS_TIERS: Dict[str, Dict[int, str]] = {
    "fire": {
        0: "A shimmering, restless substance that radiates warmth. It seems to consume all it touches.",
        1: "It crackles and dances. When brought near moisture, the moisture recoils.",
        2: "Its nature is twofold: it carries heat and repels the damp. It is aligned with what is hot and what is dry.",
        3: "You perceive clearly: Fire's essence is **Hot** and **Dry**."
    },
    "water": {
        0: "A clear, flowing liquid. Cool to the touch, it takes the shape of any container.",
        1: "It flows cool and clear. It quenches thirst and settles dust.",
        2: "Water is cold to the core and carries moisture within. It is aligned with cold and wet.",
        3: "You perceive clearly: Water's essence is **Cold** and **Wet**."
    },
    "air": {
        0: "An invisible presence. You feel movement and a sense of lightness near it.",
        1: "It moves invisibly. It carries scents and seems to embrace both warmth and moisture.",
        2: "Air shares heat's quickness and water's fluidity. It is aligned with hot and wet.",
        3: "You perceive clearly: Air's essence is **Hot** and **Wet**."
    },
    "earth": {
        0: "A dark, crumbly solid. It feels stable and grounded, resistant to change.",
        1: "It sits heavy and still. It is cool to the touch and crumbles into dust.",
        2: "Earth is cold like water but dry like fire. It is aligned with cold and dry.",
        3: "You perceive clearly: Earth's essence is **Cold** and **Dry**."
    },
    "sulfur": {
        0: "A bright yellow, brittle stone. It smells faintly of brimstone and feels eager to burn.",
        1: "It is yellow and brittle. When heated, it gives off a sharp, penetrating fume.",
        2: "Sulfur is kin to fire — hot and dry — but carries a more fixed, material nature.",
        3: "You perceive clearly: Sulfur's essence is **Hot** and **Dry**, like Fire but more corporeal."
    },
    "mercury": {
        0: "A strange, silvery liquid that flows like water but beads like metal. It seems alive.",
        1: "It is mercurial — fluid and elusive. It resists heat and seeks cool surfaces.",
        2: "Mercury is water's kin — cold and wet — but more volatile and quick.",
        3: "You perceive clearly: Mercury's essence is **Cold** and **Wet**, like Water but more spirited."
    },
    "salt": {
        0: "White crystalline grains. They preserve and fix, resisting both fire and dissolution.",
        1: "It forms perfect crystals. It is stable, fixed, and preserves against decay.",
        2: "Salt is earth's cousin — cold and dry — but more ordered and resistant to change.",
        3: "You perceive clearly: Salt's essence is **Cold** and **Dry**, like Earth but more refined."
    },
    "vitriol": {
        0: "A green, oily liquid that smokes faintly. It bites at the skin with acidic hunger.",
        1: "A green, oily acid. It smokes and bites. It seems to hold heat and moisture locked together.",
        2: "Vitriol is like air — hot and wet — but more concentrated and corrosive.",
        3: "You perceive clearly: Vitriol's essence is **Hot** and **Wet**, like Air but more potent."
    },
    "nitre": {
        0: "White prismatic crystals that spark when struck. They carry the essence of air and fire together.",
        1: "Colorless prisms. When struck, they spark. They carry an affinity for fire.",
        2: "Nitre is fire's ally — hot and dry — but crystallized and calm until provoked.",
        3: "You perceive clearly: Nitre's essence is **Hot** and **Dry**, like Fire but sleeping."
    },
    "cinnabar": {
        0: "A heavy scarlet mineral, the color of dried blood. It holds mercury locked within stone.",
        1: "A deep red stone, heavy in the hand. It feels ancient and settled.",
        2: "Cinnabar is earth's kin — cold and dry — but carries a hidden inner fire.",
        3: "You perceive clearly: Cinnabar's essence is **Cold** and **Dry**, like Earth but with a secret."
    },
    "steam": {
        0: "A billowing white vapor, hot and moist. It rises and fills any space it inhabits.",
        1: "The vapor is dense and warm. It condenses on cool surfaces, forming droplets.",
        2: "Steam carries both heat and moisture — the essence of hot and wet united.",
        3: "You perceive clearly: Steam's essence is **Hot** and **Wet**."
    },
    "ash": {
        0: "A fine grey powder, light and dry. It retains a faint warmth from its fiery birth.",
        1: "The ash is soft and powdery. It is completely dry and carries no moisture.",
        2: "Ash is the fixed remnant of fire — hot and dry, but cold in its stillness.",
        3: "You perceive clearly: Ash's essence is **Hot** and **Dry**."
    },
    "mist": {
        0: "A cool, clinging vapor that drifts low to the ground. It feels damp and chill.",
        1: "The mist is cold and wet. It obscures vision and leaves a fine dew on everything.",
        2: "Mist carries cold and wet together — water's qualities diffused through air.",
        3: "You perceive clearly: Mist's essence is **Cold** and **Wet**."
    },
    "brine": {
        0: "A clear, salty liquid. It feels cold and leaves a crystalline residue when dried.",
        1: "The brine is cold and dense. It preserves what is placed within it.",
        2: "Brine is water fixed with salt — cold and wet, but with a hidden crystalline order.",
        3: "You perceive clearly: Brine's essence is **Cold** and **Wet**."
    },
    "aqua_fortis": {
        0: "A clear, fuming liquid with a sharp, biting odor. It dissolves many things.",
        1: "The liquid is warm to the touch and gives off corrosive vapors. It eats through most materials.",
        2: "Aqua Fortis is hot and dry — fire's essence dissolved into liquid form, powerful and corrosive.",
        3: "You perceive clearly: Aqua Fortis's essence is **Hot** and **Dry**."
    },
    "sal_ammoniac": {
        0: "White, needle-like crystals that fume slightly in open air. They taste sharp and saline.",
        1: "The crystals are cool and dry. They sublimate when heated, turning directly to vapor.",
        2: "Sal Ammoniac is cold and dry — salt's nature refined by the essence of mist.",
        3: "You perceive clearly: Sal Ammoniac's essence is **Cold** and **Dry**."
    },
    "philosophers_mercury": {
        0: "A luminous, viscous fluid that glows with an inner light. It flows like mercury but gleams like gold.",
        1: "The fluid is warm to the touch and moves with a will of its own. It seems to bridge the material and spiritual.",
        2: "Philosopher's Mercury is hot and wet — the perfect balance of fire and water, the true hermetic essence.",
        3: "You perceive clearly: Philosopher's Mercury's essence is **Hot** and **Wet**."
    },
    "the_elixir": {
        0: "A small piece of the Philosopher's Stone — a crimson, glass-like substance that glows with an inner radiance. It feels warm and hums with power.",
        1: "The Stone is warm and heavy. It seems to contain all qualities within it, perfectly balanced.",
        2: "The Elixir partakes of all four qualities — hot, cold, wet, and dry — in perfect harmony. It is the union of all opposites.",
        3: "You perceive clearly: The Elixir's essence is **Hot**, **Cold**, **Wet**, and **Dry** — all four qualities in one."
    }
}

# Hidden quality map: substance_id -> [quality1, quality2]
QUALITY_MAP: Dict[str, List[str]] = {
    "fire":                ["hot", "dry"],
    "water":               ["cold", "wet"],
    "air":                 ["hot", "wet"],
    "earth":               ["cold", "dry"],
    "sulfur":              ["hot", "dry"],
    "mercury":             ["cold", "wet"],
    "salt":                ["cold", "dry"],
    "vitriol":             ["hot", "wet"],
    "nitre":               ["hot", "dry"],
    "cinnabar":            ["cold", "dry"],
    "steam":               ["hot", "wet"],
    "ash":                 ["hot", "dry"],
    "mist":                ["cold", "wet"],
    "brine":               ["cold", "wet"],
    "aqua_fortis":         ["hot", "dry"],
    "sal_ammoniac":        ["cold", "dry"],
    "philosophers_mercury":["hot", "wet"],
    "the_elixir":          ["hot", "cold", "wet", "dry"],
}

# Base substances data
BASE_SUBSTANCES: Dict[str, dict] = {
    "fire":    {"name": "Fire",    "symbol": "\U0001F702", "initial_qty": 3, "max_qty": 3},
    "water":   {"name": "Water",   "symbol": "\U0001F704", "initial_qty": 3, "max_qty": 3},
    "air":     {"name": "Air",     "symbol": "\U0001F701", "initial_qty": 3, "max_qty": 3},
    "earth":   {"name": "Earth",   "symbol": "\U0001F703", "initial_qty": 3, "max_qty": 3},
    "sulfur":  {"name": "Sulfur",  "symbol": "\U0001F70D", "initial_qty": 2, "max_qty": 2},
    "mercury": {"name": "Mercury", "symbol": "\u263F",     "initial_qty": 2, "max_qty": 2},
    "salt":    {"name": "Salt",    "symbol": "\U0001F714", "initial_qty": 2, "max_qty": 2},
    "vitriol": {"name": "Vitriol", "symbol": "\U0001F716", "initial_qty": 1, "max_qty": 1},
    "nitre":   {"name": "Nitre",   "symbol": "\U0001F715", "initial_qty": 1, "max_qty": 1},
    "cinnabar":{"name": "Cinnabar","symbol": "\U0001F713", "initial_qty": 1, "max_qty": 1},
}

# Compound definitions
COMPOUND_DEFS: Dict[str, dict] = {
    "steam": {
        "a": "fire", "b": "air", "temp": "ambient", "phase": "calcination",
        "initial_qty": 0, "max_qty": 3,
        "name": "Steam", "symbol": "\U0001F4A7"
    },
    "ash": {
        "a": "fire", "b": "earth", "temp": "hot", "phase": "calcination",
        "initial_qty": 0, "max_qty": 3,
        "name": "Ash", "symbol": "\U0001F70F"
    },
    "mist": {
        "a": "water", "b": "air", "temp": "ambient", "phase": "dissolution",
        "initial_qty": 0, "max_qty": 3,
        "name": "Mist", "symbol": "\U0001F32B"
    },
    "brine": {
        "a": "salt", "b": "water", "temp": "cold", "phase": "separation",
        "initial_qty": 0, "max_qty": 2,
        "name": "Brine", "symbol": "\U0001F9CA"
    },
    "aqua_fortis": {
        "a": "nitre", "b": "vitriol", "temp": "hot", "phase": "conjunction",
        "initial_qty": 0, "max_qty": 1,
        "name": "Aqua Fortis", "symbol": "\U0001F705"
    },
    "sal_ammoniac": {
        "a": "salt", "b": "mist", "temp": "cold", "phase": "conjunction",
        "initial_qty": 0, "max_qty": 2,
        "name": "Sal Ammoniac", "symbol": "\U0001F739"
    },
    "philosophers_mercury": {
        "a": "aqua_fortis", "b": "mercury", "temp": "hot", "phase": "fermentation",
        "initial_qty": 0, "max_qty": 1,
        "name": "Philosopher's Mercury", "symbol": "\U0001F710"
    },
    "the_elixir": {
        "a": "philosophers_mercury", "b": "brine", "temp": "hot", "phase": "distillation",
        "initial_qty": 0, "max_qty": 1,
        "name": "The Elixir", "symbol": "\U0001F700"
    },
}

# Phase advancement triggers
PHASE_TRIGGERS: List[dict] = [
    {"from": "calcination", "to": "dissolution",     "key_substance": "steam",              "min_success": 3},
    {"from": "dissolution", "to": "separation",      "key_substance": "ash",                "min_success": 5},
    {"from": "separation",  "to": "conjunction",     "key_substance": "mist",               "min_success": 7},
    {"from": "conjunction", "to": "fermentation",    "key_substance": "brine",              "min_success": 10},
    {"from": "fermentation","to": "distillation",    "key_substance": "aqua_fortis",        "min_success": 12},
    {"from": "distillation","to": "coagulation",     "key_substance": "philosophers_mercury","min_success": 15},
]

PHASE_ORDER = ["calcination", "dissolution", "separation", "conjunction", "fermentation", "distillation", "coagulation"]

# Regeneration rules: substance_id -> { temperature -> recovered_base_id }
# When a substance sits in the alembic and the temperature is changed to the
# specified value, it is consumed and 1 unit of the base substance is recovered.
REGENERATION_MAP: Dict[str, Dict[str, str]] = {
    "steam": {"cold": "water"},
    "ash":   {"hot": "fire",  "cold": "earth"},
    "mist":  {"hot": "air"},
    "brine": {"hot": "water"},
}


# =============================================================================
# Helper: build the default base-substance dict and registry
# =============================================================================

def _build_default_substances() -> Dict[str, Substance]:
    """Build the dict of ten base substances with their starting values."""
    substances: Dict[str, Substance] = {}
    for sid, info in BASE_SUBSTANCES.items():
        substances[sid] = Substance(
            id=sid,
            name=info["name"],
            symbol=info["symbol"],
            quantity=info["initial_qty"],
            max_quantity=info["max_qty"],
            discovered=True,
            description=ANALYSIS_TIERS[sid][0],
            analysis_count=0,
            qualities=QUALITY_MAP[sid],
        )
    return substances


# =============================================================================
# Environment Class
# =============================================================================

class AlchemistsLaboratory:
    """The Alchemist's Laboratory — a discovery-driven environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config.

        Faithfully restores state from a full config dict (e.g. the output
        of model_dump()), filling in defaults only for missing keys.
        """
        data = dict(config)  # shallow copy

        # Substances
        if "substances" in data and isinstance(data["substances"], dict):
            substances = {}
            for sid, sdata in data["substances"].items():
                if isinstance(sdata, Substance):
                    substances[sid] = sdata
                elif isinstance(sdata, dict):
                    substances[sid] = Substance(**sdata)
                else:
                    substances[sid] = Substance(**sdata)
            data["substances"] = substances
        else:
            data["substances"] = _build_default_substances()

        # Alembic
        if "alembic" in data:
            a = data["alembic"]
            if isinstance(a, Alembic):
                data["alembic"] = a
            elif isinstance(a, dict):
                data["alembic"] = Alembic(**a)
        else:
            data["alembic"] = Alembic()

        # Lab
        if "lab" in data:
            lb = data["lab"]
            if isinstance(lb, Lab):
                data["lab"] = lb
            elif isinstance(lb, dict):
                data["lab"] = Lab(**lb)
        else:
            data["lab"] = Lab()

        # Registry
        if "registry" in data:
            r = data["registry"]
            if isinstance(r, Registry):
                data["registry"] = r
            elif isinstance(r, dict):
                data["registry"] = Registry(**r)
        else:
            data["registry"] = Registry(
                known_substances=list(BASE_SUBSTANCES.keys()),
                known_combinations=[],
                failed_combinations=[],
                discovery_notes=[],
            )

        data.setdefault("current_time", "Anno Domini 1472, the Ides of March")

        self.config = AlchemistsLaboratoryState(**data)

    # ============== Private helpers ==============

    def _get_substance(self, sid: str) -> Optional[Substance]:
        return self.config.substances.get(sid)

    def _ensure_substance_record(self, sid: str) -> None:
        """Create a substance record from reference data if it does not exist."""
        if sid in self.config.substances:
            return
        if sid in COMPOUND_DEFS:
            info = COMPOUND_DEFS[sid]
            qualities = QUALITY_MAP.get(sid, [])
            desc0 = ANALYSIS_TIERS.get(sid, {}).get(0, "An unknown substance.")
            self.config.substances[sid] = Substance(
                id=sid,
                name=info["name"],
                symbol=info["symbol"],
                quantity=0,
                max_quantity=info["max_qty"],
                discovered=False,
                description=desc0,
                analysis_count=0,
                qualities=qualities,
            )

    def _discover_substance(self, sid: str) -> None:
        """Mark a substance as discovered and add to registry if new."""
        self._ensure_substance_record(sid)
        sub = self.config.substances[sid]
        if not sub.discovered:
            sub.discovered = True
            if sid not in self.config.registry.known_substances:
                self.config.registry.known_substances.append(sid)

    def _increment_temp_cycles(self) -> None:
        self.config.alembic.temp_cycles += 1

    def _add_log(self, operation: str, details: str) -> None:
        log = self.config.lab.log
        entry = {"operation": operation, "timestamp": self.config.current_time, "details": details}
        log.append(entry)
        if len(log) > 200:
            self.config.lab.log = log[-200:]

    def _check_phase_advancement(self) -> Optional[str]:
        """Check and perform phase advancement. Returns announcement or None."""
        lab = self.config.lab
        current_idx = PHASE_ORDER.index(lab.phase)
        if current_idx >= len(PHASE_ORDER) - 1:
            return None

        for trigger in PHASE_TRIGGERS:
            if trigger["from"] != lab.phase:
                continue
            key_sid = trigger["key_substance"]
            self._ensure_substance_record(key_sid)
            key_sub = self.config.substances.get(key_sid)
            key_discovered = key_sub is not None and key_sub.discovered
            enough = lab.total_combinations_succeeded >= trigger["min_success"]

            if key_discovered and enough:
                lab.phase = trigger["to"]
                lab.phase_epoch = 0
                msg = f"A shift in the Great Work. You sense the phase of **{trigger['to']}** has begun."
                self._add_log("phase_advance", f"Advanced to {trigger['to']}")
                return msg
        return None

    def _qualities_share(self, sid_a: str, sid_b: str) -> bool:
        qa = set(QUALITY_MAP.get(sid_a, []))
        qb = set(QUALITY_MAP.get(sid_b, []))
        return bool(qa & qb)

    def _check_residue_effect(self, sid_a: str, sid_b: str) -> Optional[str]:
        """
        Determine the residue effect on a reaction.

        Returns:
            "catalyze"   — residue shares at least one quality with BOTH reactants.
            "antagonize"  — residue has a quality opposite to a quality shared by the reactants.
            None          — neutral.
        """
        residue = self.config.alembic.residue
        if residue is None or residue not in QUALITY_MAP:
            return None

        res_quals = set(QUALITY_MAP[residue])
        quals_a = set(QUALITY_MAP.get(sid_a, []))
        quals_b = set(QUALITY_MAP.get(sid_b, []))
        shared = quals_a & quals_b

        if not shared:
            return None

        # Catalyze: residue shares a quality with both reactants
        if res_quals & quals_a and res_quals & quals_b:
            return "catalyze"

        # Antagonize: residue has the opposite of any shared quality
        opp = {"hot": "cold", "cold": "hot", "wet": "dry", "dry": "wet"}
        for sq in shared:
            if opp.get(sq) in res_quals:
                return "antagonize"

        return None

    def _get_compound_recipe(self, sid_a: str, sid_b: str) -> Optional[dict]:
        """Look up recipe for (sid_a, sid_b) in either order."""
        for prod_id, info in COMPOUND_DEFS.items():
            if (info["a"] == sid_a and info["b"] == sid_b) or \
               (info["a"] == sid_b and info["b"] == sid_a):
                return {"product_id": prod_id, "temp": info["temp"], "phase": info["phase"]}
        return None

    def _try_regeneration(self) -> Optional[str]:
        """
        If the alembic holds a substance that can be regenerated by the current
        temperature, consume the contents and recover 1 unit of a base substance.
        Returns a description if regeneration occurred, else None.
        """
        alembic = self.config.alembic
        sid = alembic.contents
        if sid is None:
            return None

        temp = alembic.temperature
        regen_target = REGENERATION_MAP.get(sid, {}).get(temp)
        if regen_target is None:
            return None

        self._ensure_substance_record(regen_target)
        target_sub = self.config.substances[regen_target]
        if target_sub.quantity < target_sub.max_quantity:
            target_sub.quantity += 1
        self._discover_substance(regen_target)

        old_name = alembic.contents_name or sid
        alembic.contents = None
        alembic.contents_name = None
        alembic.contents_quantity = 0

        return f"The {old_name} in the alembic transforms under the {temp}! You recover 1 unit of {target_sub.name}."

    def _get_tier_description(self, sid: str, tier: int) -> str:
        tiers = ANALYSIS_TIERS.get(sid, {})
        if tier in tiers:
            return tiers[tier]
        if tiers:
            return tiers[max(tiers.keys())]
        return "An indescribable substance."

    # ============== Tools ==============

    @tool
    def examine_lab(self) -> str:
        """Returns a rich description of the laboratory's current state.

        Includes the phase of the Great Work, alembic contents and temperature,
        residue traces, combination statistics, and known substances from the registry.

        Also triggers phase advancement if conditions are met.

        Returns:
            A formatted string describing the laboratory state.
        """
        alembic = self.config.alembic
        lab = self.config.lab
        registry = self.config.registry

        advancement_msg = self._check_phase_advancement()

        lines = []
        lines.append("=" * 60)
        lines.append(f"  THE ALCHEMIST'S LABORATORY — {self.config.current_time}")
        lines.append("=" * 60)
        lines.append("")

        phase_colors = {
            "calcination": "Black (Nigredo)",
            "dissolution": "Black (Nigredo)",
            "separation": "Black (Nigredo)",
            "conjunction": "White (Albedo)",
            "fermentation": "White (Albedo)",
            "distillation": "Yellow (Citrinitas)",
            "coagulation": "Red (Rubedo)",
        }
        color = phase_colors.get(lab.phase, "Unknown")
        lines.append(f"\U0001F56F  The Great Work — Phase of **{lab.phase.capitalize()}** ({color})")
        lines.append("")

        lines.append("\u2500\u2500 Alembic \u2500\u2500")
        if alembic.contents:
            lines.append(f"  Contents: {alembic.contents_name} ({alembic.contents})")
        else:
            lines.append("  Contents: Empty")
        lines.append(f"  Temperature: {alembic.temperature.capitalize()}")
        lines.append(f"  Thermal Cycles: {alembic.temp_cycles}")
        if alembic.residue:
            rs = self._get_substance(alembic.residue)
            rn = rs.name if rs else alembic.residue
            lines.append(f"  Residue: {rn}")
        else:
            lines.append("  Residue: None")
        lines.append("")

        lines.append("\u2500\u2500 Operations \u2500\u2500")
        lines.append(f"  Attempted Combinations: {lab.total_combinations_attempted}")
        lines.append(f"  Successful Combinations: {lab.total_combinations_succeeded}")
        lines.append(f"  Failed Combinations: {len(registry.failed_combinations)}")
        lines.append(f"  Phase Epoch: {lab.phase_epoch}")
        lines.append("")

        lines.append("\u2500\u2500 Registry of Substances \u2500\u2500")
        known = registry.known_substances
        if known:
            for sid in known:
                sub = self._get_substance(sid)
                if sub:
                    qty_str = f"{sub.quantity}/{sub.max_quantity}"
                    if sub.quantity == 0:
                        qty_str += " (depleted)"
                    desc = self._get_tier_description(sid, 0)
                    lines.append(f"  {sub.symbol} **{sub.name}** ({sid}) \u2014 {qty_str}")
                    lines.append(f"    {desc}")
        else:
            lines.append("  No substances discovered yet.")
        lines.append("")

        if registry.discovery_notes:
            lines.append("\u2500\u2500 Recent Discoveries \u2500\u2500")
            for note in registry.discovery_notes[-3:]:
                lines.append(f"  \u2726 {note}")
            lines.append("")

        if advancement_msg:
            lines.append(f"\u2728 **{advancement_msg}** \u2728")
            lines.append("")

        lines.append("=" * 60)

        self._increment_temp_cycles()
        self._add_log("examine_lab", "Examined laboratory state")

        return "\n".join(lines)

    @tool
    def inventory(self) -> str:
        """Returns a table of all discovered substances with their symbol, name, and remaining quantity.

        Substances with quantity 0 are shown as 'depleted'. Never fails.

        Returns:
            A formatted string table of the inventory.
        """
        lines = []
        lines.append("=" * 50)
        lines.append("  INVENTORY OF DISCOVERED SUBSTANCES")
        lines.append("=" * 50)

        known = self.config.registry.known_substances
        if not known:
            lines.append("  Nothing has been discovered yet.")
        else:
            lines.append(f"  {'Symbol':<8} {'Name':<25} {'Qty':<8} {'Status':<12}")
            lines.append("  " + "-" * 53)
            for sid in known:
                sub = self._get_substance(sid)
                if sub:
                    status = "full"
                    if sub.quantity == 0:
                        status = "DEPLETED"
                    elif sub.quantity < sub.max_quantity:
                        status = "partial"
                    qty_str = f"{sub.quantity}/{sub.max_quantity}"
                    lines.append(f"  {sub.symbol:<8} {sub.name:<25} {qty_str:<8} {status:<12}")

        lines.append("=" * 50)
        self._increment_temp_cycles()
        self._add_log("inventory", "Checked inventory")
        return "\n".join(lines)

    @tool
    def analyze(self, substance: str) -> str:
        """Analyze a substance to learn more about its properties.

        Increments analysis_count (max 3) and returns increasingly detailed
        descriptions. Does NOT consume the substance.

        Args:
            substance: ID of the substance to analyze. Must be discovered.

        Returns:
            A description string with hints about the substance's qualities.
        """
        known = self.config.registry.known_substances
        if substance not in known:
            sub = self._get_substance(substance)
            display = sub.name if sub else substance
            return f"You have not yet encountered {display}. Seek to create it first."

        sub = self._get_substance(substance)
        if sub is None:
            return f"You have not yet encountered that substance. Seek to create it first."

        if sub.quantity == 0:
            note = f"Your stores of {sub.name} are empty, but you examine the residual traces in your registry."
        else:
            note = f"You take a sample of {sub.name} and examine it closely."

        new_count = min(sub.analysis_count + 1, 3)
        sub.analysis_count = new_count
        desc = self._get_tier_description(substance, new_count)

        self._increment_temp_cycles()
        self._add_log("analyze", f"Analyzed {sub.name} (tier {new_count})")

        return f"{note}\n\n{desc}"

    @tool
    def combine(self, substance_a: str, substance_b: str) -> str:
        """Attempt to combine two substances in the alembic.

        Checks quality compatibility, temperature, temperature memory,
        phase gate, and residue effects. Successful reactions consume
        1 unit of each ingredient and produce a new compound in the alembic.

        Args:
            substance_a: ID of the first substance (must be discovered, qty >= 1).
            substance_b: ID of the second substance (must be discovered, qty >= 1).

        Returns:
            A message describing the outcome.
        """
        lab = self.config.lab
        alembic = self.config.alembic
        registry = self.config.registry

        # --- Fast-reject checks: no state mutation on these ---

        # Same-substance check
        if substance_a == substance_b:
            return "Combining a substance with itself yields nothing new."

        # Discovered check
        for sid in (substance_a, substance_b):
            if sid not in registry.known_substances:
                sub = self._get_substance(sid)
                display = sub.name if sub else sid
                return f"You have not yet encountered {display}."

        # Quantity check
        for sid in (substance_a, substance_b):
            sub = self._get_substance(sid)
            if sub is None or sub.quantity < 1:
                display = sub.name if sub else sid
                return f"You have no {display} remaining."

        sub_a = self._get_substance(substance_a)
        sub_b = self._get_substance(substance_b)

        # --- Basic validation passed; this is a real attempt ---
        lab.total_combinations_attempted += 1

        # --- Quality compatibility (R1) ---
        if not self._qualities_share(substance_a, substance_b):
            registry.failed_combinations.append([substance_a, substance_b, alembic.temperature])
            self._increment_temp_cycles()
            self._add_log("combine", f"Quality mismatch: {substance_a} + {substance_b}")
            return f"The {sub_a.name} and {sub_b.name} resist one another and refuse to mingle. They have nothing in common."

        # --- Look up recipe ---
        recipe = self._get_compound_recipe(substance_a, substance_b)
        if recipe is None:
            registry.failed_combinations.append([substance_a, substance_b, alembic.temperature])
            self._increment_temp_cycles()
            self._add_log("combine", f"No recipe: {substance_a} + {substance_b}")
            return f"The {sub_a.name} and {sub_b.name} mingle briefly but produce nothing of value. Perhaps they are not meant to combine."

        prod_id = recipe["product_id"]
        req_temp = recipe["temp"]
        req_phase = recipe["phase"]

        # --- Alembic clobber ---
        clobber = ""
        if alembic.contents is not None:
            old_name = alembic.contents_name or alembic.contents
            clobber = f"The alembic was not empty. {old_name} has been discarded."
            alembic.contents = None
            alembic.contents_name = None
            alembic.contents_quantity = 0

        # --- Temperature check ---
        if alembic.temperature != req_temp:
            registry.failed_combinations.append([substance_a, substance_b, alembic.temperature])
            self._increment_temp_cycles()
            hints = {
                "hot": "They seem to need the intensity of fire to complete their union.",
                "cold": "They seem to need icy cold to come together.",
            }
            hint = hints.get(req_temp, "Perhaps the temperature is not right.")
            msg = f"They begin to combine but the reaction falters. {hint}"
            if clobber:
                msg = f"{clobber}\n{msg}"
            self._add_log("combine", f"Wrong temp for {substance_a}+{substance_b} (need {req_temp})")
            return msg

        # --- Temperature memory check (R2) ---
        if req_temp != "ambient" and alembic.temp_cycles < 2:
            registry.failed_combinations.append([substance_a, substance_b, alembic.temperature])
            self._increment_temp_cycles()
            msg = "They mingle slowly but do not fully unite. They need more time to digest at this temperature."
            if clobber:
                msg = f"{clobber}\n{msg}"
            self._add_log("combine", f"Need more temp_cycles for {substance_a}+{substance_b} (have {alembic.temp_cycles})")
            return msg

        # --- Phase gate check (R4) ---
        req_idx = PHASE_ORDER.index(req_phase) if req_phase in PHASE_ORDER else 0
        cur_idx = PHASE_ORDER.index(lab.phase)
        if cur_idx < req_idx:
            registry.failed_combinations.append([substance_a, substance_b, alembic.temperature])
            self._increment_temp_cycles()
            msg = "The substances dance around each other, almost merging \u2014 but your understanding of the Work is not yet deep enough to complete the union."
            if clobber:
                msg = f"{clobber}\n{msg}"
            self._add_log("combine", f"Phase gate blocks {substance_a}+{substance_b} (need {req_phase})")
            return msg

        # --- Residue antagonism check (R3) ---
        residue_effect = self._check_residue_effect(substance_a, substance_b)
        if residue_effect == "antagonize":
            rs = self._get_substance(alembic.residue)
            rn = rs.name if rs else alembic.residue
            registry.failed_combinations.append([substance_a, substance_b, alembic.temperature])
            self._increment_temp_cycles()
            msg = f"The residue of {rn} lingers and disrupts the reaction. The substances fail to unite. Try cleaning the alembic first."
            if clobber:
                msg = f"{clobber}\n{msg}"
            self._add_log("combine", f"Residue antagonism blocks {substance_a}+{substance_b}")
            return msg

        # ========== SUCCESS ==========

        # Consume ingredients from shelf stock
        sub_a.quantity -= 1
        sub_b.quantity -= 1

        # Ensure product record exists
        self._ensure_substance_record(prod_id)
        prod_sub = self._get_substance(prod_id)

        # Determine yield (residue catalysis can double)
        yield_qty = 1
        bonus = ""
        if residue_effect == "catalyze":
            yield_qty = 2
            rs = self._get_substance(alembic.residue)
            rn = rs.name if rs else alembic.residue
            bonus = f"The residue of {rn} resonates in sympathy! The reaction produces twice the expected amount."
            note = f"The residue of {rn} seems to have affected the reaction."
            if note not in registry.discovery_notes:
                registry.discovery_notes.append(note)

        # The product lands in the alembic. It does NOT go to shelf stock yet;
        # extract() is the only way to move it from the alembic to inventory.
        # However, for a catalyzed yield of 2, the extra unit goes directly
        # to shelf stock (the alembic can only hold 1).
        if yield_qty > 1:
            extra = yield_qty - 1  # 1 stays in alembic, the rest goes to shelf
            prod_sub.quantity += extra
            if prod_sub.quantity > prod_sub.max_quantity:
                prod_sub.quantity = prod_sub.max_quantity

        self._discover_substance(prod_id)

        # Set alembic contents (exactly 1 unit)
        alembic.contents = prod_id
        alembic.contents_name = prod_sub.name
        alembic.contents_quantity = 1

        # Update counters
        lab.total_combinations_succeeded += 1
        lab.phase_epoch += 1

        # Record success
        registry.known_combinations.append([substance_a, substance_b, alembic.temperature, prod_id])

        msg = f"The {sub_a.name} and {sub_b.name} mingle and transform! From the alembic, you obtain **{prod_sub.name}**!"
        if yield_qty > 1:
            msg += f" (x{yield_qty})"
        if bonus:
            msg += f"\n{bonus}"
        if clobber:
            msg = f"{clobber}\n{msg}"

        self._increment_temp_cycles()
        self._add_log("combine", f"Success: {substance_a}+{substance_b} -> {prod_id} x{yield_qty}")

        return msg

    @tool
    def heat(self) -> str:
        """Stoke the furnace to heat the alembic.

        Sets the temperature to 'hot', resets temp_cycles to 0, then increments to 1.
        May trigger regeneration of certain substances in the alembic.

        Returns:
            A description of the action.
        """
        alembic = self.config.alembic
        was_hot = (alembic.temperature == "hot")
        alembic.temperature = "hot"
        alembic.temp_cycles = 0
        self._increment_temp_cycles()

        lines = []
        if was_hot:
            lines.append("The fire is already blazing. You keep it stoked.")
        else:
            lines.append("You stoke the furnace. The alembic grows hot.")

        regen_msg = self._try_regeneration()
        if regen_msg:
            lines.append(regen_msg)

        self._add_log("heat", "Heated the alembic")
        return "\n".join(lines)

    @tool
    def cool(self) -> str:
        """Cool the alembic by packing ice and salt around the condenser.

        Sets the temperature to 'cold', resets temp_cycles to 0, then increments to 1.
        May trigger regeneration of certain substances in the alembic.

        Returns:
            A description of the action.
        """
        alembic = self.config.alembic
        was_cold = (alembic.temperature == "cold")
        alembic.temperature = "cold"
        alembic.temp_cycles = 0
        self._increment_temp_cycles()

        lines = []
        if was_cold:
            lines.append("The alembic is already cold. You refresh the ice.")
        else:
            lines.append("You pack ice and salt around the condenser. The alembic grows cold.")

        regen_msg = self._try_regeneration()
        if regen_msg:
            lines.append(regen_msg)

        self._add_log("cool", "Cooled the alembic")
        return "\n".join(lines)

    @tool
    def temper(self) -> str:
        """Allow the alembic to return to ambient temperature.

        Returns the temperature to 'ambient', which is required for certain
        reactions. Resets temp_cycles to 0, then increments to 1.

        Returns:
            A description of the action.
        """
        alembic = self.config.alembic
        was_ambient = (alembic.temperature == "ambient")
        alembic.temperature = "ambient"
        alembic.temp_cycles = 0
        self._increment_temp_cycles()

        if was_ambient:
            msg = "The alembic is already at ambient temperature. You let it be."
        else:
            msg = "You let the fire die and the ice melt. The alembic returns to ambient temperature."

        self._add_log("temper", "Returned alembic to ambient temperature")
        return msg

    @tool
    def extract(self) -> str:
        """Extract the contents of the alembic.

        Removes the current contents, adds 1 unit to shelf inventory, sets residue,
        and clears the alembic. Returns early with no state mutation when empty.

        Returns:
            A description of the extraction.
        """
        alembic = self.config.alembic
        if alembic.contents is None:
            return "The alembic is empty. There is nothing to extract."

        sid = alembic.contents
        name = alembic.contents_name or sid

        # Set residue for future reactions
        alembic.residue = sid

        # Add 1 unit to shelf inventory
        self._ensure_substance_record(sid)
        sub = self._get_substance(sid)
        sub.quantity += 1
        if sub.quantity > sub.max_quantity:
            sub.quantity = sub.max_quantity
        self._discover_substance(sid)

        # Clear alembic
        alembic.contents = None
        alembic.contents_name = None
        alembic.contents_quantity = 0

        self._increment_temp_cycles()
        self._add_log("extract", f"Extracted {sid}")

        return f"You carefully extract {name} from the alembic and place it in a phial."

    @tool
    def status(self) -> str:
        """Returns a compact technical readout of the laboratory state.

        Includes alembic contents, temperature, temp_cycles, residue,
        lab phase, and combination counters.

        Returns:
            A formatted status string.
        """
        alembic = self.config.alembic
        lab = self.config.lab

        lines = [
            "\u2500\u2500 LABORATORY STATUS \u2500\u2500",
            f"Alembic: {alembic.contents or 'Empty'}",
            f"Temperature: {alembic.temperature}",
            f"Thermal Cycles: {alembic.temp_cycles}",
            f"Residue: {alembic.residue or 'None'}",
            f"Phase: {lab.phase}",
            f"Combinations Attempted: {lab.total_combinations_attempted}",
            f"Combinations Succeeded: {lab.total_combinations_succeeded}",
            f"Phase Epoch: {lab.phase_epoch}",
            "\u2501" * 30,
        ]

        self._increment_temp_cycles()
        self._add_log("status", "Checked status")
        return "\n".join(lines)


TOOL_CLASS = AlchemistsLaboratory

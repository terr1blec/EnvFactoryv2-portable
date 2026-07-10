from pydantic import BaseModel, Field
from typing import Dict, List, Optional
import random

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------


class Ingredient(BaseModel):
    """A substance available in the atelier — base, refined, compound, essence, or catalyst."""
    id: str = Field(..., pattern=r"^ing_", description="Unique identifier, prefix ing_")
    name: str = Field(..., min_length=2, max_length=50, description="Human-readable name (unique, 2-50 chars)")
    category: str = Field(..., pattern=r"^(base|refined|compound|essence|catalyst)$",
                          description="One of: base, refined, compound, essence, catalyst")
    tier: int = Field(..., ge=1, le=10, description="Complexity tier 1-10 (1=basic, 10=magnum opus)")
    purity: float = Field(default=0.8, ge=0.0, le=1.0, description="Quality 0.0-1.0, inherited from parents")
    yield_quantity: int = Field(default=1, ge=1, le=10, description="Units produced when created (1-10)")
    is_catalyst: bool = Field(default=False, description="If true, enables reactions without being consumed")
    catalyst_uses_remaining: Optional[int] = Field(default=None, description="Uses left before depletion (null = not a catalyst or unlimited)")
    decay_timer: Optional[int] = Field(default=None, description="Experiments this ingredient survives before degrading (null = never decays)")
    created_at_step: int = Field(default=0, description="Step number when first discovered")

    class Config:
        extra = "forbid"


class Experiment(BaseModel):
    """A single alchemical experiment combining two ingredients with a tool."""
    id: str = Field(..., pattern=r"^exp_", description="Unique identifier, prefix exp_")
    step_number: int = Field(..., ge=0, description="Sequential experiment number")
    ingredient_a_id: str = Field(..., description="ID of first ingredient used")
    ingredient_b_id: str = Field(..., description="ID of second ingredient used")
    tool_id: str = Field(..., description="ID of tool used")
    result_ingredient_id: Optional[str] = Field(default=None, description="ID of resulting ingredient (null if failed)")
    success: bool = Field(default=False, description="Whether combination produced a new substance")
    byproduct: Optional[str] = Field(default=None, description="Any byproduct created (e.g., 'residue'; null if none)")
    essence_cost: int = Field(default=0, ge=0, description="How much essence was consumed")
    observation: str = Field(default="", description="Textual description of what happened")

    class Config:
        extra = "forbid"


class Tool(BaseModel):
    """An alchemical apparatus used in experiments."""
    id: str = Field(..., pattern=r"^tl_", description="Unique identifier, prefix tl_")
    name: str = Field(..., min_length=2, max_length=40, description="Tool name (2-40 chars)")
    description: str = Field(default="", description="What the tool does")
    required_tier: int = Field(default=1, ge=1, le=10, description="Minimum ingredient tier this tool can handle")
    essence_multiplier: float = Field(default=1.0, ge=0.5, description="Modifies essence cost")
    available: bool = Field(default=True, description="Whether the tool is unlocked")

    class Config:
        extra = "forbid"


class AtelierState(BaseModel):
    """Overall state of the alchemical laboratory."""
    essence: int = Field(default=30, ge=0, le=100, description="Mana-like resource (max 100, regenerates 1/step)")
    discovery_count: int = Field(default=0, ge=0, description="Total unique ingredients discovered")
    step_count: int = Field(default=0, ge=0, description="Total experiments performed")
    milestones_unlocked: List[str] = Field(default_factory=list, description="List of milestone strings reached")
    residue_stored: int = Field(default=0, ge=0, description="Accumulated from failed experiments")
    essence_regeneration_rate: int = Field(default=1, ge=0, description="Essence recovered per step (base 1)")

    class Config:
        extra = "forbid"


class Recipe(BaseModel):
    """A discovered alchemical formula linking two ingredients and an optional tool to a result."""
    id: str = Field(..., pattern=r"^rcp_", description="Unique identifier, prefix rcp_")
    ingredient_a_id: str = Field(..., description="ID of first ingredient")
    ingredient_b_id: str = Field(..., description="ID of second ingredient")
    optional_tool_id: Optional[str] = Field(default=None, description="ID of required tool (null = any works)")
    result_id: str = Field(..., description="ID of resulting ingredient")
    discovered_at_step: int = Field(default=0, description="Step when recipe was first used successfully")

    class Config:
        extra = "forbid"


class AtelierScenario(BaseModel):
    """Top-level scenario model holding the full atelier state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as an ISO-8601 string")
    ingredients: Dict[str, Ingredient] = Field(default_factory=dict, description="All known ingredients keyed by ID")
    experiments: Dict[str, Experiment] = Field(default_factory=dict, description="Past experiments keyed by ID")
    tools: Dict[str, Tool] = Field(default_factory=dict, description="All tools keyed by ID")
    state: AtelierState = Field(default_factory=AtelierState, description="Laboratory state")
    recipes: Dict[str, Recipe] = Field(default_factory=dict, description="Discovered recipes keyed by ID")


DATABASE_SCHEMA = [Ingredient, Experiment, Tool, AtelierState, Recipe, AtelierScenario]

# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------


class TheAlchemistsAtelier:
    """An alchemical crafting laboratory where the assistant discovers hidden
    recipes and alchemical principles by combining ingredients, observing
    results, and inferring the underlying rules of transmutation.
    """

    # --- Hidden recipe book -------------------------------------------------
    # (ingredient_a_id, ingredient_b_id, tool_id | None) -> result_ingredient_id
    _RECIPES: Dict[tuple, str] = {
        # Base + Base -> Refined (tier 2)  — any tool works
        ("ing_earth", "ing_water", None):   "ing_clay",
        ("ing_earth", "ing_air", None):     "ing_dust",
        ("ing_earth", "ing_fire", None):    "ing_sand",
        ("ing_water", "ing_air", None):     "ing_mist",
        ("ing_water", "ing_fire", None):    "ing_steam",
        ("ing_air", "ing_fire", None):      "ing_spark",

        # Refined + Base/Refined -> Compound (tier 3) — requires crucible
        ("ing_clay", "ing_fire", "tl_crucible"):    "ing_brick",
        ("ing_clay", "ing_water", "tl_crucible"):   "ing_pottery",
        ("ing_sand", "ing_fire", "tl_crucible"):    "ing_glass",
        ("ing_sand", "ing_earth", "tl_crucible"):   "ing_stone",
        ("ing_mist", "ing_earth", "tl_crucible"):   "ing_mud",
        ("ing_mist", "ing_water", "tl_crucible"):   "ing_dew",
        ("ing_steam", "ing_air", "tl_crucible"):    "ing_cloud",
        ("ing_steam", "ing_water", "tl_crucible"):  "ing_pure_water",
        ("ing_spark", "ing_air", "tl_crucible"):    "ing_lightning",
        ("ing_spark", "ing_fire", "tl_crucible"):   "ing_flame",

        # Compound + Compound -> Essence / higher (tier 4+) — requires alembic
        ("ing_brick", "ing_stone", "tl_alembic"):       "ing_foundation",
        ("ing_glass", "ing_lightning", "tl_alembic"):   "ing_lens",
        ("ing_mud", "ing_dew", "tl_alembic"):           "ing_fertile_soil",
        ("ing_flame", "ing_cloud", "tl_alembic"):       "ing_skyfire",
        ("ing_pure_water", "ing_lightning", "tl_alembic"): "ing_essence_lightning",
        ("ing_glass", "ing_pure_water", "tl_alembic"):  "ing_crystal_vial",

        # Catalyst recipes (catalyst MUST be ingredient_a)
        ("ing_philosophers_mercury", "ing_earth", None):   "ing_quicksilver_earth",
        ("ing_philosophers_mercury", "ing_water", None):   "ing_philosophical_water",
        ("ing_philosophers_mercury", "ing_fire", None):    "ing_philosophical_fire",
        ("ing_azoth", "ing_clay", None):                   "ing_azoth_clay",
        ("ing_azoth", "ing_glass", None):                  "ing_azoth_glass",
        ("ing_azoth", "ing_essence_lightning", None):      "ing_primal_spark",

        # Essence -> Catalyst
        ("ing_essence_lightning", "ing_pure_water", "tl_alembic"): "ing_philosophers_mercury",

        # Tier 5+ advanced
        ("ing_foundation", "ing_lens", "tl_alembic"):          "ing_seers_stone",
        ("ing_fertile_soil", "ing_skyfire", "tl_alembic"):     "ing_phoenix_ash",
        ("ing_crystal_vial", "ing_primal_spark", "tl_alembic"): "ing_azoth",
    }

    # Recipes that require a minimum number of discovered ingredients
    _RECIPE_MILESTONES: Dict[str, int] = {
        "ing_philosophers_mercury": 15,
        "ing_azoth": 30,
        "ing_seers_stone": 25,
        "ing_phoenix_ash": 35,
        "ing_primal_spark": 40,
    }

    # Tools unlocked at discovery milestones
    _TOOL_MILESTONES: Dict[int, dict] = {
        10:  {"id": "tl_crucible", "name": "Crucible",
              "description": "For high-temperature reactions, can handle tier 3-4 substances",
              "required_tier": 2, "essence_multiplier": 1.5},
        25:  {"id": "tl_alembic", "name": "Alembic",
              "description": "For distillation and refinement, handles tier 4-5 substances",
              "required_tier": 3, "essence_multiplier": 2.0},
        50:  {"id": "tl_philosophers_stove", "name": "Philosopher's Stove",
              "description": "Provides precise heat control, handles tier 5-6 substances",
              "required_tier": 4, "essence_multiplier": 2.5},
        100: {"id": "tl_astrolabe", "name": "Astrolabe",
              "description": "Charts celestial alignments for reactions, handles tier 6-7 substances",
              "required_tier": 5, "essence_multiplier": 3.0},
        150: {"id": "tl_rebis_vessel", "name": "Rebis Vessel",
              "description": "The dual-nature container, handles tier 7-8 substances",
              "required_tier": 6, "essence_multiplier": 3.5},
        200: {"id": "tl_homunculus_chamber", "name": "Homunculus Chamber",
              "description": "For the creation of artificial life, handles tier 8-9 substances",
              "required_tier": 7, "essence_multiplier": 4.0},
        300: {"id": "tl_magnum_opus_furnace", "name": "Magnum Opus Furnace",
              "description": "The ultimate alchemical apparatus, handles all tiers",
              "required_tier": 8, "essence_multiplier": 5.0},
    }

    # Base ingredients unlocked at discovery milestones
    _INGREDIENT_MILESTONES: Dict[int, dict] = {
        25:  {"id": "ing_salt", "name": "Salt", "category": "base", "tier": 1,
              "purity": 0.85, "yield_quantity": 3},
        50:  {"id": "ing_sulfur", "name": "Sulfur", "category": "base", "tier": 1,
              "purity": 0.85, "yield_quantity": 3},
        100: {"id": "ing_mercury_base", "name": "Mercury", "category": "base", "tier": 1,
              "purity": 0.90, "yield_quantity": 2},
        150: {"id": "ing_philosophers_wool", "name": "Philosopher's Wool", "category": "base", "tier": 1,
              "purity": 0.92, "yield_quantity": 2},
        200: {"id": "ing_universal_solvent", "name": "Universal Solvent", "category": "base", "tier": 1,
              "purity": 0.95, "yield_quantity": 1},
        300: {"id": "ing_prima_materia", "name": "Prima Materia", "category": "base", "tier": 1,
              "purity": 1.0, "yield_quantity": 1},
    }

    # Essence base cost per experiment
    _BASE_ESSENCE_COST: int = 5

    # Number of experiments before a non-base ingredient decays
    _DECAY_TIMERS: Dict[str, int] = {
        "ing_clay": 15, "ing_dust": 15, "ing_sand": 15, "ing_mist": 10,
        "ing_steam": 10, "ing_spark": 8,
        "ing_brick": 25, "ing_pottery": 25, "ing_glass": 30, "ing_stone": 30,
        "ing_mud": 20, "ing_dew": 15, "ing_cloud": 12, "ing_pure_water": 20,
        "ing_lightning": 8, "ing_flame": 8,
        "ing_foundation": 40, "ing_lens": 35, "ing_fertile_soil": 30,
        "ing_skyfire": 15, "ing_essence_lightning": 20, "ing_crystal_vial": 40,
        "ing_quicksilver_earth": 20, "ing_philosophical_water": 20,
        "ing_philosophical_fire": 20, "ing_azoth_clay": 25, "ing_azoth_glass": 25,
        "ing_primal_spark": 10,
        "ing_seers_stone": 50, "ing_phoenix_ash": 45,
        "ing_philosophers_mercury": 30, "ing_azoth": 35,
        "ing_primordial_slime": 20,
    }

    # Catalyst use limits
    _CATALYST_USES: Dict[str, int] = {
        "ing_philosophers_mercury": 5,
        "ing_azoth": 3,
    }

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = AtelierScenario(**config)
        # Populate defaults if not already set
        if not self.config.ingredients:
            self._seed_initial_ingredients()
        if not self.config.tools:
            self._seed_initial_tools()

    # -----------------------------------------------------------------------
    # Seed helpers
    # -----------------------------------------------------------------------

    def _seed_initial_ingredients(self) -> None:
        """Create the four classical base elements."""
        bases = [
            ("ing_earth", "Earth", 0.80),
            ("ing_water", "Water", 0.80),
            ("ing_air", "Air", 0.80),
            ("ing_fire", "Fire", 0.80),
        ]
        for ing_id, name, purity in bases:
            ing = Ingredient(
                id=ing_id,
                name=name,
                category="base",
                tier=1,
                purity=purity,
                yield_quantity=5,
                is_catalyst=False,
                created_at_step=0,
            )
            self.config.ingredients[ing_id] = ing

    def _seed_initial_tools(self) -> None:
        """Create the starting tool (mortar and pestle)."""
        mortar = Tool(
            id="tl_mortar_and_pestle",
            name="Mortar & Pestle",
            description="The simplest alchemical tool for grinding and mixing base materials.",
            required_tier=1,
            essence_multiplier=1.0,
            available=True,
        )
        self.config.tools[mortar.id] = mortar

    # -----------------------------------------------------------------------
    # Internal helpers
    # -----------------------------------------------------------------------

    def _next_experiment_id(self) -> str:
        return f"exp_{len(self.config.experiments)}"

    def _next_recipe_id(self) -> str:
        return f"rcp_{len(self.config.recipes)}"

    def _tool_available(self, tool_id: str) -> Optional[Tool]:
        t = self.config.tools.get(tool_id)
        if t is not None and t.available:
            return t
        return None

    def _ingredient_available(self, ing_id: str) -> Optional[Ingredient]:
        ing = self.config.ingredients.get(ing_id)
        if ing is None:
            return None
        # Check if decayed
        if ing.decay_timer is not None and ing.decay_timer <= 0:
            return None  # crumbled to dust
        return ing

    def _tier_gate_passes(self, tool: Tool, ing_a: Ingredient, ing_b: Ingredient) -> bool:
        """A tool can handle ingredients only up to two tiers above its required_tier."""
        max_tier = max(ing_a.tier, ing_b.tier)
        return max_tier <= tool.required_tier + 2

    def _catalyst_order_check(self, ing_a: Ingredient, ing_b: Ingredient) -> Optional[str]:
        """If either ingredient is a catalyst, it must be in position A.
        Returns an error observation if the order is wrong, else None."""
        if ing_b.is_catalyst and not ing_a.is_catalyst:
            return (f"The {ing_b.name} is a catalyst and must be presented as the first ingredient. "
                    f"The base ingredient cannot accept the catalyst's influence when presented second.")
        return None

    def _check_purity_threshold(self, ing: Ingredient, target_tier: int) -> bool:
        """High-tier reactions may silently fail if an ingredient's purity is too low.
        Returns True if purity is sufficient."""
        thresholds = {3: 0.5, 4: 0.6, 5: 0.7, 7: 0.8, 9: 0.9}
        needed = 0.0
        for t, min_purity in sorted(thresholds.items()):
            if target_tier >= t:
                needed = min_purity
        return ing.purity >= needed

    def _purity_fail_observation(self, ing: Ingredient) -> str:
        return (f"The {ing.name} seems faded and lacks its characteristic luster. "
                f"The reaction falters — perhaps the ingredient's purity is insufficient.")

    def _regenerate_essence(self) -> None:
        st = self.config.state
        st.essence = min(100, st.essence + st.essence_regeneration_rate)

    def _decrement_all_decay_timers(self) -> None:
        """Every experiment decrements decay timers of all non-base ingredients above tier 1."""
        for ing in self.config.ingredients.values():
            if ing.tier > 1 and ing.decay_timer is not None and ing.decay_timer > 0:
                ing.decay_timer -= 1

    def _remove_decayed_ingredients(self) -> None:
        """Remove any ingredients whose decay timer has hit zero."""
        to_remove = []
        for ing_id, ing in self.config.ingredients.items():
            if ing.decay_timer is not None and ing.decay_timer <= 0:
                to_remove.append(ing_id)
        for ing_id in to_remove:
            del self.config.ingredients[ing_id]

    def _apply_milestone_unlocks(self) -> None:
        """Check if discovery count has crossed new milestones and unlock tools / ingredients."""
        dc = self.config.state.discovery_count
        # Check tool milestones
        for threshold, tool_spec in sorted(self._TOOL_MILESTONES.items()):
            if dc >= threshold:
                milestone_key = f"milestone_tool_{threshold}"
                if milestone_key not in self.config.state.milestones_unlocked:
                    if tool_spec["id"] not in self.config.tools:
                        tool = Tool(
                            id=tool_spec["id"],
                            name=tool_spec["name"],
                            description=tool_spec.get("description", ""),
                            required_tier=tool_spec["required_tier"],
                            essence_multiplier=tool_spec["essence_multiplier"],
                            available=True,
                        )
                        self.config.tools[tool.id] = tool
                    else:
                        self.config.tools[tool_spec["id"]].available = True
                    self.config.state.milestones_unlocked.append(milestone_key)

        # Check ingredient milestones
        for threshold, ing_spec in sorted(self._INGREDIENT_MILESTONES.items()):
            if dc >= threshold:
                milestone_key = f"milestone_ingredient_{threshold}"
                if milestone_key not in self.config.state.milestones_unlocked:
                    if ing_spec["id"] not in self.config.ingredients:
                        ing = Ingredient(
                            id=ing_spec["id"],
                            name=ing_spec["name"],
                            category=ing_spec["category"],
                            tier=ing_spec["tier"],
                            purity=ing_spec["purity"],
                            yield_quantity=ing_spec["yield_quantity"],
                            is_catalyst=False,
                            created_at_step=self.config.state.step_count,
                        )
                        self.config.ingredients[ing.id] = ing
                    self.config.state.milestones_unlocked.append(milestone_key)

        # Recompute discovery count to include any newly unlocked ingredients
        active_ingredients = [
            i for i in self.config.ingredients.values()
            if i.decay_timer is None or i.decay_timer > 0
        ]
        self.config.state.discovery_count = len(active_ingredients)

    def _compute_result_purity(self, ing_a: Ingredient, ing_b: Ingredient) -> float:
        """Purity inheritance: average of the two parents' purities."""
        return round((ing_a.purity + ing_b.purity) / 2.0, 4)

    def _lookup_recipe(self, ing_a_id: str, ing_b_id: str, tool_id: str) -> Optional[str]:
        """Check the hidden recipe book for a matching recipe.
        Returns result ingredient id or None."""
        # First check exact tool match
        key_exact = (ing_a_id, ing_b_id, tool_id)
        if key_exact in self._RECIPES:
            return self._RECIPES[key_exact]

        # Check any-tool variant
        key_any = (ing_a_id, ing_b_id, None)
        if key_any in self._RECIPES:
            return self._RECIPES[key_any]

        # Try reversed order (non-catalyst recipes are symmetric)
        key_exact_rev = (ing_b_id, ing_a_id, tool_id)
        if key_exact_rev in self._RECIPES:
            return self._RECIPES[key_exact_rev]

        key_any_rev = (ing_b_id, ing_a_id, None)
        if key_any_rev in self._RECIPES:
            return self._RECIPES[key_any_rev]

        return None

    def _recipe_is_unlocked(self, result_id: str) -> bool:
        """Check milestone gating on the recipe's result."""
        threshold = self._RECIPE_MILESTONES.get(result_id)
        if threshold is None:
            return True
        return self.config.state.discovery_count >= threshold

    def _catalyst_depleted(self, ing: Ingredient) -> bool:
        """Check if a catalyst has run out of uses."""
        if ing.is_catalyst and ing.catalyst_uses_remaining is not None:
            return ing.catalyst_uses_remaining <= 0
        return False

    def _generate_observation_based_on_failure(self,
                                               ing_a: Ingredient,
                                               ing_b: Ingredient,
                                               tool: Tool,
                                               reason: str) -> str:
        """Generate flavourful observation text for a failed experiment."""
        if reason == "tier_gate":
            max_tier = max(ing_a.tier, ing_b.tier)
            return (f"You attempt to combine {ing_a.name} and {ing_b.name} with the {tool.name}, "
                    f"but the {tool.name} cannot contain substances of tier {max_tier}. "
                    f"The mixture spills and is lost. Essence is consumed but no product is formed.")
        if reason == "order":
            return (f"The {ing_b.name} is a catalyst and must be presented as the first ingredient. "
                    f"The base ingredient cannot accept the catalyst's influence when presented second.")
        if reason == "no_recipe":
            return (f"You combine {ing_a.name} and {ing_b.name} with the {tool.name}, "
                    f"but nothing remarkable happens. The substances refuse to react.")
        if reason == "milestone_locked":
            return (f"The combination of {ing_a.name} and {ing_b.name} seems promising, "
                    f"but the laboratory's current mastery is insufficient to unlock its potential. "
                    f"Perhaps with more discoveries this reaction will become possible.")
        if reason == "purity":
            faded = ing_a if ing_a.purity < ing_b.purity else ing_b
            return (f"The {faded.name} seems faded and lacks its characteristic luster. "
                    f"The reaction falters — perhaps the ingredient's purity is insufficient.")
        if reason == "catalyst_depleted":
            cat = ing_a if ing_a.is_catalyst else ing_b
            return (f"The {cat.name} appears dull and lifeless. Its catalytic properties have been depleted "
                    f"and it can no longer facilitate transmutations.")
        if reason == "no_essence":
            return (f"You prepare to combine {ing_a.name} and {ing_b.name}, "
                    f"but the atelier's essence reserves are empty. The reaction cannot be fueled. "
                    f"Wait for regeneration or perform cheaper experiments.")
        return f"The experiment with {ing_a.name} and {ing_b.name} using the {tool.name} fails."

    def _generate_success_observation(self, ing_a: Ingredient, ing_b: Ingredient,
                                      tool: Tool, result: Ingredient) -> str:
        """Generate flavourful observation text for a successful experiment."""
        lines = []
        lines.append(f"You combine {ing_a.name} and {ing_b.name} in the {tool.name}.")

        if result.tier <= 2:
            lines.append(f"The mixture transforms into {result.name}! A simple but useful substance.")
        elif result.tier <= 4:
            lines.append(f"A remarkable reaction occurs! The substances merge to form {result.name}.")
        elif result.tier <= 6:
            lines.append(f"The {tool.name} glows with an inner light as {result.name} crystallizes before your eyes!")
        else:
            lines.append(f"A brilliant flash illuminates the atelier! You have created {result.name}, "
                         f"a substance of immense power!")

        if result.is_catalyst:
            lines.append(f"Upon inspection, {result.name} possesses catalytic properties — "
                         f"it can enable reactions without being consumed, at least for a time.")

        if result.purity < 0.5:
            lines.append(f"The {result.name} appears somewhat impure, its qualities diminished.")
        elif result.purity >= 0.9:
            lines.append(f"The {result.name} is exceptionally pure, gleaming with a near-perfect essence.")

        if result.decay_timer is not None:
            lines.append(f"You sense that {result.name} will not last forever — "
                         f"it will degrade after approximately {result.decay_timer} more experiments.")

        return " ".join(lines)

    def _estimate_result_tier(self, result_id: str, ing_a: Ingredient, ing_b: Ingredient) -> int:
        """Estimate the tier of a result ingredient based on the recipe and parents."""
        known_tiers = {
            "ing_clay": 2, "ing_dust": 2, "ing_sand": 2, "ing_mist": 2,
            "ing_steam": 2, "ing_spark": 2,
            "ing_brick": 3, "ing_pottery": 3, "ing_glass": 3, "ing_stone": 3,
            "ing_mud": 3, "ing_dew": 3, "ing_cloud": 3, "ing_pure_water": 3,
            "ing_lightning": 3, "ing_flame": 3,
            "ing_foundation": 4, "ing_lens": 4, "ing_fertile_soil": 4,
            "ing_skyfire": 4, "ing_essence_lightning": 4, "ing_crystal_vial": 4,
            "ing_quicksilver_earth": 3, "ing_philosophical_water": 3,
            "ing_philosophical_fire": 3, "ing_azoth_clay": 4, "ing_azoth_glass": 4,
            "ing_primal_spark": 5,
            "ing_seers_stone": 5, "ing_phoenix_ash": 5,
            "ing_philosophers_mercury": 5, "ing_azoth": 7,
            "ing_primordial_slime": 3,
        }
        if result_id in known_tiers:
            return known_tiers[result_id]
        # Fallback: average of parents + 1
        return min(10, max(ing_a.tier, ing_b.tier) + 1)

    def _build_result_ingredient(self, result_id: str, purity: float,
                                  ing_a: Ingredient, ing_b: Ingredient) -> Ingredient:
        """Construct an Ingredient object for a result, using predefined specs."""
        specs = {
            "ing_clay":           ("Clay", "refined", 2, 3),
            "ing_dust":           ("Dust", "refined", 2, 3),
            "ing_sand":           ("Sand", "refined", 2, 3),
            "ing_mist":           ("Mist", "refined", 2, 2),
            "ing_steam":          ("Steam", "refined", 2, 2),
            "ing_spark":          ("Spark", "refined", 2, 2),
            "ing_brick":          ("Brick", "compound", 3, 3),
            "ing_pottery":        ("Pottery", "compound", 3, 2),
            "ing_glass":          ("Glass", "compound", 3, 2),
            "ing_stone":          ("Stone", "compound", 3, 3),
            "ing_mud":            ("Mud", "compound", 3, 3),
            "ing_dew":            ("Dew", "compound", 3, 2),
            "ing_cloud":          ("Cloud", "compound", 3, 2),
            "ing_pure_water":     ("Pure Water", "compound", 3, 3),
            "ing_lightning":      ("Lightning", "compound", 3, 1),
            "ing_flame":          ("Flame", "compound", 3, 1),
            "ing_foundation":     ("Foundation", "compound", 4, 2),
            "ing_lens":           ("Lens", "compound", 4, 2),
            "ing_fertile_soil":   ("Fertile Soil", "compound", 4, 3),
            "ing_skyfire":        ("Skyfire", "compound", 4, 1),
            "ing_essence_lightning": ("Essence of Lightning", "essence", 4, 2),
            "ing_crystal_vial":   ("Crystal Vial", "compound", 4, 2),
            "ing_quicksilver_earth": ("Quicksilver Earth", "compound", 3, 2),
            "ing_philosophical_water": ("Philosophical Water", "compound", 3, 2),
            "ing_philosophical_fire": ("Philosophical Fire", "compound", 3, 2),
            "ing_azoth_clay":     ("Azoth Clay", "compound", 4, 2),
            "ing_azoth_glass":    ("Azoth Glass", "compound", 4, 2),
            "ing_primal_spark":   ("Primal Spark", "essence", 5, 1),
            "ing_seers_stone":    ("Seer's Stone", "compound", 5, 1),
            "ing_phoenix_ash":    ("Phoenix Ash", "compound", 5, 2),
            "ing_philosophers_mercury": ("Philosopher's Mercury", "catalyst", 5, 1),
            "ing_azoth":          ("Azoth", "catalyst", 7, 1),
        }

        if result_id in specs:
            name, category, tier, yield_qty = specs[result_id]
            is_catalyst = category == "catalyst"
            catalyst_uses = self._CATALYST_USES.get(result_id)
            decay = self._DECAY_TIMERS.get(result_id)

            return Ingredient(
                id=result_id,
                name=name,
                category=category,
                tier=tier,
                purity=purity,
                yield_quantity=yield_qty,
                is_catalyst=is_catalyst,
                catalyst_uses_remaining=catalyst_uses,
                decay_timer=decay,
                created_at_step=self.config.state.step_count,
            )
        # Fallback for unknown results
        return Ingredient(
            id=result_id,
            name=result_id.replace("ing_", "").replace("_", " ").title(),
            category="compound",
            tier=self._estimate_result_tier(result_id, ing_a, ing_b),
            purity=purity,
            yield_quantity=1,
            is_catalyst=False,
            created_at_step=self.config.state.step_count,
        )

    def _record_failed_experiment(self, ing_a: Ingredient, ing_b: Ingredient,
                                   tool: Tool, essence_cost: int, reason: str,
                                   custom_obs: Optional[str] = None) -> dict:
        """Record a failed experiment and return the failure dict."""
        st = self.config.state

        # Deduct essence
        st.essence -= essence_cost

        # Generate observation
        obs = custom_obs if custom_obs else self._generate_observation_based_on_failure(
            ing_a, ing_b, tool, reason)

        # Record experiment
        exp_id = self._next_experiment_id()
        exp = Experiment(
            id=exp_id,
            step_number=st.step_count,
            ingredient_a_id=ing_a.id,
            ingredient_b_id=ing_b.id,
            tool_id=tool.id,
            result_ingredient_id=None,
            success=False,
            byproduct="residue",
            essence_cost=essence_cost,
            observation=obs,
        )
        self.config.experiments[exp_id] = exp
        st.step_count += 1
        st.residue_stored += 1

        # Decay timers
        self._decrement_all_decay_timers()
        self._remove_decayed_ingredients()
        self._regenerate_essence()

        # Check milestone unlocks (new ingredients may appear)
        self._apply_milestone_unlocks()

        return {
            "success": False,
            "observation": obs,
            "essence_cost": essence_cost,
            "essence_remaining": st.essence,
            "byproduct": "residue",
            "residue_stored": st.residue_stored,
        }

    # -----------------------------------------------------------------------
    # Agent Tools
    # -----------------------------------------------------------------------

    @tool
    def examine_atelier(self) -> dict:
        """Returns the current atelier state: essence, step count, discovery count, available tools, known ingredients, known recipes, and residue stored.

        Returns:
            Dictionary containing the full atelier overview.
        """
        st = self.config.state

        # Build summary of ingredients
        ingredients_summary = []
        for ing in self.config.ingredients.values():
            if ing.decay_timer is not None and ing.decay_timer <= 0:
                continue
            ingredients_summary.append({
                "id": ing.id,
                "name": ing.name,
                "category": ing.category,
                "tier": ing.tier,
                "yield_quantity": ing.yield_quantity,
            })

        # Build summary of available tools
        tools_summary = []
        for tl in self.config.tools.values():
            if tl.available:
                tools_summary.append({
                    "id": tl.id,
                    "name": tl.name,
                    "description": tl.description,
                    "required_tier": tl.required_tier,
                })

        # Build summary of discovered recipes
        recipes_summary = []
        for rcp in self.config.recipes.values():
            ing_a = self.config.ingredients.get(rcp.ingredient_a_id)
            ing_b = self.config.ingredients.get(rcp.ingredient_b_id)
            res = self.config.ingredients.get(rcp.result_id)
            recipes_summary.append({
                "id": rcp.id,
                "ingredients": f"{(ing_a.name if ing_a else rcp.ingredient_a_id)} + "
                               f"{(ing_b.name if ing_b else rcp.ingredient_b_id)}",
                "tool": rcp.optional_tool_id or "any",
                "result": res.name if res else rcp.result_id,
                "discovered_at_step": rcp.discovered_at_step,
            })

        return {
            "essence": st.essence,
            "max_essence": 100,
            "step_count": st.step_count,
            "discovery_count": st.discovery_count,
            "residue_stored": st.residue_stored,
            "milestones_unlocked": st.milestones_unlocked,
            "tools": tools_summary,
            "ingredients": ingredients_summary,
            "recipes": recipes_summary,
        }

    @tool
    def examine_ingredient(self, ingredient_id: str) -> dict:
        """Inspects a specific ingredient in detail. Returns visible properties (name, category, tier) and a descriptive observation that may hint at hidden properties like purity or decay.

        Args:
            ingredient_id: ID of the ingredient to examine.

        Returns:
            Dictionary with visible fields and a flavourful observation string.
        """
        ing = self._ingredient_available(ingredient_id)
        if ing is None:
            # Check if it exists but decayed
            existing = self.config.ingredients.get(ingredient_id)
            if existing is not None and existing.decay_timer is not None and existing.decay_timer <= 0:
                return {
                    "error": f"The {existing.name} has crumbled to dust and is no longer usable.",
                    "name": existing.name,
                    "category": existing.category,
                    "tier": existing.tier,
                    "decayed": True,
                }
            return {"error": f"Ingredient '{ingredient_id}' not found."}

        # Build observation hints
        hints = []
        hints.append(f"You examine the {ing.name} carefully.")
        hints.append(f"It is a {ing.category}-tier substance (tier {ing.tier}).")

        # Hint at purity
        if ing.purity >= 0.9:
            hints.append("It radiates exceptional purity, almost flawless.")
        elif ing.purity >= 0.75:
            hints.append("It seems of good quality, with a consistent form.")
        elif ing.purity >= 0.5:
            hints.append("It appears somewhat uneven in quality.")
        else:
            hints.append("It looks faded and impure, lacking the characteristic luster of a fine substance.")

        # Hint at decay
        if ing.decay_timer is not None and ing.decay_timer > 0:
            if ing.decay_timer <= 5:
                hints.append("It flickers with instability — you sense it will not last much longer.")
            elif ing.decay_timer <= 15:
                hints.append("You perceive a slow deterioration; its form is not permanent.")
            else:
                hints.append("It seems stable for now, though nothing lasts forever in the atelier.")
        elif ing.decay_timer is None and ing.tier > 1:
            hints.append("It appears remarkably stable, as if it will endure indefinitely.")

        # Hint at catalyst
        if ing.is_catalyst:
            if ing.catalyst_uses_remaining is not None and ing.catalyst_uses_remaining > 0:
                hints.append(f"It hums with latent catalytic energy ({ing.catalyst_uses_remaining} uses remaining).")
            elif ing.catalyst_uses_remaining is not None and ing.catalyst_uses_remaining <= 0:
                hints.append("It is dull and lifeless — its catalytic properties have been exhausted.")
            else:
                hints.append("It possesses permanent catalytic properties.")

        return {
            "id": ing.id,
            "name": ing.name,
            "category": ing.category,
            "tier": ing.tier,
            "purity": ing.purity,
            "observation": " ".join(hints),
        }

    @tool
    def combine(self, ingredient_a: str, ingredient_b: str, tool: str = "mortar_and_pestle") -> dict:
        """Attempts to combine two ingredients using a tool. Consumes essence. May succeed (produce a new ingredient) or fail (produce residue). The observation text reveals insights about hidden mechanics.

        Args:
            ingredient_a: ID of first ingredient.
            ingredient_b: ID of second ingredient.
            tool: Tool to use (default: mortar_and_pestle).

        Returns:
            Dictionary with success status, observation, and any byproduct info.
        """
        st = self.config.state
        tool_id = f"tl_{tool}" if not tool.startswith("tl_") else tool

        # --- Pre-flight checks ---

        # Resolve tool
        t = self._tool_available(tool_id)
        if t is None:
            return {"success": False,
                    "observation": f"The {tool_id} is not available. Perhaps it hasn't been unlocked yet."}

        # Resolve ingredients
        ing_a = self._ingredient_available(ingredient_a)
        ing_b = self._ingredient_available(ingredient_b)

        if ing_a is None:
            return {"success": False,
                    "observation": f"Ingredient '{ingredient_a}' is not available (may have decayed)."}
        if ing_b is None:
            return {"success": False,
                    "observation": f"Ingredient '{ingredient_b}' is not available (may have decayed)."}

        # Essence check
        essence_cost = max(1, int(self._BASE_ESSENCE_COST * t.essence_multiplier))
        if st.essence < essence_cost:
            return {"success": False,
                    "observation": self._generate_observation_based_on_failure(
                        ing_a, ing_b, t, "no_essence"),
                    "essence_cost": essence_cost,
                    "essence_available": st.essence}

        # Tier gating
        if not self._tier_gate_passes(t, ing_a, ing_b):
            return self._record_failed_experiment(ing_a, ing_b, t, essence_cost, "tier_gate")

        # Catalyst order check
        order_error = self._catalyst_order_check(ing_a, ing_b)
        if order_error:
            return self._record_failed_experiment(ing_a, ing_b, t, essence_cost, "order",
                                                  custom_obs=order_error)

        # Catalyst depletion check
        if ing_a.is_catalyst and self._catalyst_depleted(ing_a):
            return self._record_failed_experiment(ing_a, ing_b, t, essence_cost, "catalyst_depleted")
        if ing_b.is_catalyst and self._catalyst_depleted(ing_b):
            return self._record_failed_experiment(ing_a, ing_b, t, essence_cost, "catalyst_depleted")

        # --- Special rule: Primordial Slime ---
        # When residue >= 15, any base+base in a crucible produces Primordial Slime
        if st.residue_stored >= 15 and tool_id == "tl_crucible":
            if ing_a.category == "base" and ing_b.category == "base":
                result_id = "ing_primordial_slime"
                if result_id not in self.config.ingredients:
                    purity = self._compute_result_purity(ing_a, ing_b)
                    result_ing = Ingredient(
                        id=result_id,
                        name="Primordial Slime",
                        category="compound",
                        tier=3,
                        purity=purity,
                        yield_quantity=2,
                        is_catalyst=False,
                        decay_timer=self._DECAY_TIMERS.get(result_id, 20),
                        created_at_step=st.step_count,
                    )
                    self.config.ingredients[result_id] = result_ing

                result_ing = self.config.ingredients[result_id]

                # Deduct essence
                st.essence -= essence_cost

                # Consume catalyst uses if catalyst involved
                if ing_a.is_catalyst and ing_a.catalyst_uses_remaining is not None:
                    ing_a.catalyst_uses_remaining -= 1
                if ing_b.is_catalyst and ing_b.catalyst_uses_remaining is not None:
                    ing_b.catalyst_uses_remaining -= 1

                # Record experiment
                exp_id = self._next_experiment_id()
                obs = (f"The ambient residue in the atelier responds to the {t.name}!"
                       f" The {ing_a.name} and {ing_b.name} merge with the surrounding residue, "
                       f"coalescing into a bubbling mass of {result_ing.name}!")
                exp = Experiment(
                    id=exp_id,
                    step_number=st.step_count,
                    ingredient_a_id=ingredient_a,
                    ingredient_b_id=ingredient_b,
                    tool_id=tool_id,
                    result_ingredient_id=result_id,
                    success=True,
                    byproduct=None,
                    essence_cost=essence_cost,
                    observation=obs,
                )
                self.config.experiments[exp_id] = exp
                st.step_count += 1
                st.residue_stored = max(0, st.residue_stored - 5)  # consume some residue

                # Record recipe
                rcp_id = self._next_recipe_id()
                rcp = Recipe(
                    id=rcp_id,
                    ingredient_a_id=ingredient_a,
                    ingredient_b_id=ingredient_b,
                    optional_tool_id=tool_id,
                    result_id=result_id,
                    discovered_at_step=st.step_count,
                )
                self.config.recipes[rcp_id] = rcp

                # Update discovery count
                active_ingredients = [
                    i for i in self.config.ingredients.values()
                    if i.decay_timer is None or i.decay_timer > 0
                ]
                st.discovery_count = len(active_ingredients)

                # Decay timers and regeneration
                self._decrement_all_decay_timers()
                self._remove_decayed_ingredients()
                self._regenerate_essence()
                self._apply_milestone_unlocks()

                return {
                    "success": True,
                    "result_id": result_id,
                    "result_name": result_ing.name,
                    "observation": obs,
                    "essence_cost": essence_cost,
                    "essence_remaining": st.essence,
                }

        # --- Look up recipe ---
        result_id = self._lookup_recipe(ingredient_a, ingredient_b, tool_id)

        if result_id is None:
            return self._record_failed_experiment(ing_a, ing_b, t, essence_cost, "no_recipe")

        # Milestone gating
        if not self._recipe_is_unlocked(result_id):
            return self._record_failed_experiment(ing_a, ing_b, t, essence_cost, "milestone_locked")

        # Determine target tier for purity check
        result_tier = self._estimate_result_tier(result_id, ing_a, ing_b)

        # Purity threshold check
        if not self._check_purity_threshold(ing_a, result_tier) or not self._check_purity_threshold(ing_b, result_tier):
            faded = ing_a if ing_a.purity < ing_b.purity else ing_b
            return self._record_failed_experiment(ing_a, ing_b, t, essence_cost, "purity",
                                                  custom_obs=self._purity_fail_observation(faded))

        # --- Success path ---
        new_purity = self._compute_result_purity(ing_a, ing_b)
        ing_spec = self._build_result_ingredient(result_id, new_purity, ing_a, ing_b)

        # Deduct essence
        st.essence -= essence_cost

        # Consume catalyst uses
        if ing_a.is_catalyst and ing_a.catalyst_uses_remaining is not None:
            ing_a.catalyst_uses_remaining -= 1
        if ing_b.is_catalyst and ing_b.catalyst_uses_remaining is not None:
            ing_b.catalyst_uses_remaining -= 1

        # Add ingredient (or update yield if already known)
        if result_id not in self.config.ingredients:
            self.config.ingredients[result_id] = ing_spec
        else:
            existing = self.config.ingredients[result_id]
            existing.yield_quantity += ing_spec.yield_quantity

        # Generate observation
        result_ing = self.config.ingredients[result_id]
        obs = self._generate_success_observation(ing_a, ing_b, t, result_ing)

        # Record experiment
        exp_id = self._next_experiment_id()
        exp = Experiment(
            id=exp_id,
            step_number=st.step_count,
            ingredient_a_id=ingredient_a,
            ingredient_b_id=ingredient_b,
            tool_id=tool_id,
            result_ingredient_id=result_id,
            success=True,
            byproduct=None,
            essence_cost=essence_cost,
            observation=obs,
        )
        self.config.experiments[exp_id] = exp
        st.step_count += 1

        # Record recipe if not already discovered
        already_recorded = any(
            r.ingredient_a_id == ingredient_a and r.ingredient_b_id == ingredient_b
            and (r.optional_tool_id == tool_id or r.optional_tool_id is None)
            for r in self.config.recipes.values()
        )
        if not already_recorded:
            rcp_id = self._next_recipe_id()
            rcp = Recipe(
                id=rcp_id,
                ingredient_a_id=ingredient_a,
                ingredient_b_id=ingredient_b,
                optional_tool_id=tool_id,
                result_id=result_id,
                discovered_at_step=st.step_count,
            )
            self.config.recipes[rcp_id] = rcp

        # Update discovery count
        active_ingredients = [
            i for i in self.config.ingredients.values()
            if i.decay_timer is None or i.decay_timer > 0
        ]
        st.discovery_count = len(active_ingredients)

        # Decay timers and regeneration
        self._decrement_all_decay_timers()
        self._remove_decayed_ingredients()
        self._regenerate_essence()
        self._apply_milestone_unlocks()

        return {
            "success": True,
            "result_id": result_id,
            "result_name": result_ing.name,
            "result_tier": result_ing.tier,
            "observation": obs,
            "essence_cost": essence_cost,
            "essence_remaining": st.essence,
        }

    @tool
    def describe_experiment(self, experiment_id: str) -> dict:
        """Returns the full experiment record for a past experiment, including the detailed observation text that may contain clues about hidden rules.

        Args:
            experiment_id: ID of the experiment to inspect.

        Returns:
            Dictionary with full experiment details.
        """
        exp = self.config.experiments.get(experiment_id)
        if exp is None:
            return {"error": f"Experiment '{experiment_id}' not found."}
        # Resolve ingredient names
        ing_a = self.config.ingredients.get(exp.ingredient_a_id)
        ing_b = self.config.ingredients.get(exp.ingredient_b_id)
        return {
            "id": exp.id,
            "step_number": exp.step_number,
            "ingredient_a_id": exp.ingredient_a_id,
            "ingredient_a_name": ing_a.name if ing_a else exp.ingredient_a_id,
            "ingredient_b_id": exp.ingredient_b_id,
            "ingredient_b_name": ing_b.name if ing_b else exp.ingredient_b_id,
            "tool_id": exp.tool_id,
            "result_ingredient_id": exp.result_ingredient_id,
            "success": exp.success,
            "byproduct": exp.byproduct,
            "essence_cost": exp.essence_cost,
            "observation": exp.observation,
        }

    @tool
    def list_experiments(self, success_only: bool = False, ingredient_id: Optional[str] = None,
                         limit: int = 25) -> dict:
        """Lists experiments performed, with optional filters. Returns a chronological list with summary info.

        Args:
            success_only: Filter to only successful experiments.
            ingredient_id: Filter to experiments involving this ingredient.
            limit: Maximum number of results.

        Returns:
            Dictionary containing a list of experiment summaries.
        """
        exps = list(self.config.experiments.values())

        # Filter by success
        if success_only:
            exps = [e for e in exps if e.success]

        # Filter by ingredient
        if ingredient_id:
            exps = [e for e in exps
                    if e.ingredient_a_id == ingredient_id or e.ingredient_b_id == ingredient_id]

        # Sort by step_number
        exps.sort(key=lambda e: e.step_number)

        # Apply limit
        exps = exps[:limit]

        results = []
        for e in exps:
            ing_a_name = self.config.ingredients.get(e.ingredient_a_id)
            ing_a_name = ing_a_name.name if ing_a_name else e.ingredient_a_id
            ing_b_name = self.config.ingredients.get(e.ingredient_b_id)
            ing_b_name = ing_b_name.name if ing_b_name else e.ingredient_b_id
            result_name = None
            if e.result_ingredient_id:
                res_ing = self.config.ingredients.get(e.result_ingredient_id)
                result_name = res_ing.name if res_ing else e.result_ingredient_id

            results.append({
                "id": e.id,
                "step": e.step_number,
                "ingredients": f"{ing_a_name} + {ing_b_name}",
                "tool": e.tool_id,
                "success": e.success,
                "result": result_name,
                "byproduct": e.byproduct,
                "essence_cost": e.essence_cost,
            })

        return {"experiments": results, "total": len(results)}

    @tool
    def transmute_residue(self) -> dict:
        """Attempts to transmute accumulated residue into a useful substance. Consumes 5 residue. Only available when residue_stored >= 5. Produces a random low-tier ingredient on success.

        Returns:
            Dictionary with the result of the transmutation.
        """
        st = self.config.state
        if st.residue_stored < 5:
            return {"success": False,
                    "observation": "Not enough residue stored. Need at least 5 units.",
                    "residue_stored": st.residue_stored}

        # Consume 5 residue
        st.residue_stored -= 5

        # Random low-tier ingredient from a pool
        pool = [
            ("ing_clay", "Clay"),
            ("ing_dust", "Dust"),
            ("ing_sand", "Sand"),
            ("ing_mist", "Mist"),
            ("ing_steam", "Steam"),
            ("ing_spark", "Spark"),
            ("ing_mud", "Mud"),
            ("ing_dew", "Dew"),
        ]
        choice = random.choice(pool)
        result_id, result_name = choice

        # Create or add to existing
        if result_id not in self.config.ingredients:
            purity = round(random.uniform(0.4, 0.7), 4)
            ing = Ingredient(
                id=result_id,
                name=result_name,
                category="refined",
                tier=2,
                purity=purity,
                yield_quantity=1,
                is_catalyst=False,
                decay_timer=self._DECAY_TIMERS.get(result_id),
                created_at_step=st.step_count,
            )
            self.config.ingredients[result_id] = ing
        else:
            self.config.ingredients[result_id].yield_quantity += 1

        obs = (f"You focus the ambient magical energy on the accumulated residue. "
               f"It coalesces and transforms into a usable substance: {result_name}!")

        # Record as an experiment-like event
        exp_id = self._next_experiment_id()
        exp = Experiment(
            id=exp_id,
            step_number=st.step_count,
            ingredient_a_id="residue",
            ingredient_b_id="residue",
            tool_id="transmutation",
            result_ingredient_id=result_id,
            success=True,
            byproduct=None,
            essence_cost=0,
            observation=obs,
        )
        self.config.experiments[exp_id] = exp
        st.step_count += 1

        # Update discovery count
        active_ingredients = [
            i for i in self.config.ingredients.values()
            if i.decay_timer is None or i.decay_timer > 0
        ]
        st.discovery_count = len(active_ingredients)

        # Decay timers and regeneration
        self._decrement_all_decay_timers()
        self._remove_decayed_ingredients()
        self._regenerate_essence()
        self._apply_milestone_unlocks()

        return {
            "success": True,
            "result_id": result_id,
            "result_name": result_name,
            "observation": obs,
            "residue_remaining": st.residue_stored,
        }


TOOL_CLASS = TheAlchemistsAtelier

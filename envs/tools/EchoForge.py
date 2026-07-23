"""
EchoForge — A legendary transmutation forge environment.

The forge transmutes elemental essences into creations, tracks stain buildup,
supports purification and master creation, and enforces catalyst requirements
and resonance pairing mechanics.
"""

from typing import Dict, List, Optional, Union
from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ──────────────────────────────────────────────────────────────
# Constants
# ──────────────────────────────────────────────────────────────

_STAIN_TRANSMUTE = 10      # Stain added on a successful transmutation
_STAIN_PURIFY = 10         # Stain added on a successful purification
_STAIN_MASTER = 20         # Stain added on a successful master creation
_STAIN_FAILURE = 5         # Stain added on any failed attempt
_STAIN_THRESHOLD = 50      # Max stain allowed before forge is blocked (normal ops)
_STAIN_THRESHOLD_MASTER = 10  # Max stain allowed for master creation

# Temperature constants
_AMBIENT_TEMP = 25
_SHUTDOWN_TEMP = 120
_HEAT_DISSIPATION = 2
_CRUCIBLE_MAX = 4

# Base essences available in the forge
BASE_ESSENCES = ["Fire", "Water", "Earth", "Air", "Aether"]

# Heat contributed per essence when used
ESSENCE_HEAT: Dict[str, int] = {
    "Fire": 30,
    "Water": -10,
    "Earth": 5,
    "Air": 0,
    "Aether": 15,
}

# Transmutation recipes
# Each recipe may require a specific catalyst and has a valid temperature range.
# Light has special crucible-ordering logic for producing Gleam.
RECIPES: Dict[str, dict] = {
    "Mud": {
        "element1": "Earth", "element2": "Water",
        "required_catalyst": "earth",
        "temp_min": 20, "temp_max": 60,
    },
    "Dust": {
        "element1": "Earth", "element2": "Air",
        "required_catalyst": "air",
        "temp_min": 30, "temp_max": 70,
    },
    "Crystal": {
        "element1": "Earth", "element2": "Fire",
        "required_catalyst": "crystal",
        "temp_min": 50, "temp_max": 90,
    },
    "Steam": {
        "element1": "Fire", "element2": "Water",
        "required_catalyst": "steam",
        "temp_min": 80, "temp_max": 120,
    },
    "Smoke": {
        "element1": "Fire", "element2": "Air",
        "required_catalyst": "smoke",
        "temp_min": 60, "temp_max": 100,
    },
    "Frost": {
        "element1": "Water", "element2": "Air",
        "required_catalyst": "frost",
        "temp_min": 0, "temp_max": 40,
    },
    "Light": {
        "element1": "Aether", "element2": "Fire",
        "required_catalyst": "aether",
        "temp_min": 70, "temp_max": 110,
    },
    "Life": {
        "element1": "Aether", "element2": "Water",
        "required_catalyst": "aether",
        "temp_min": 40, "temp_max": 80,
        "order_sensitive": True,
        "order_variant": "Void",
    },
    "Void": {
        "element1": "Water", "element2": "Aether",
        "required_catalyst": "aether",
        "temp_min": 40, "temp_max": 80,
    },
}

# Categories of creations used for resonance grouping
RESONANCE_GROUPS: Dict[str, List[str]] = {
    "Crystalline": ["Crystal", "Quartz"],
    "Vaporous": ["Steam", "Smoke", "Frost"],
    "Earthen": ["Mud", "Dust"],
    "Ethereal": ["Light", "Life", "Gleam", "Void"],
}

# Master recipe produces the legendary Philosopher's Stone from 4 pure essences
_MASTER_RECIPE: Dict[str, Union[str, int, List[str]]] = {
    "output": "Philosopher's Stone",
    "required_pure_count": 4,
}

# Default catalyst inventory (how many uses each catalyst type provides)
_DEFAULT_CATALYSTS: Dict[str, int] = {
    "earth": 3,
    "air": 3,
    "fire": 3,
    "water": 3,
    "aether": 3,
    "crystal": 3,
    "steam": 3,
    "smoke": 3,
    "frost": 3,
}


# ──────────────────────────────────────────────────────────────
# Pydantic models
# ──────────────────────────────────────────────────────────────

class TransmutationRecord(BaseModel):
    """Record of a single forge operation."""
    operation: str = Field(..., description="Type of operation: transmute, purify, master, clean")
    input1: Optional[str] = Field(default=None, description="First input essence/creation")
    input2: Optional[str] = Field(default=None, description="Second input essence/creation")
    output: Optional[str] = Field(default=None, description="Resulting creation or essence")
    success: bool = Field(default=True, description="Whether the operation succeeded")
    stain_before: int = Field(default=0, description="Stain level before the operation")
    stain_after: int = Field(default=0, description="Stain level after the operation")


class EchoForgeScenario(BaseModel):
    """Complete state of the EchoForge environment."""
    current_time: str = Field(
        default="Spring Morning, Year of the Crystal",
        description="Current in-game time"
    )
    forge_temperature: int = Field(
        default=25,
        ge=0,
        description="Current forge temperature in Celsius"
    )
    active_catalyst: Optional[str] = Field(
        default=None,
        description="Name of the currently active catalyst, if any"
    )
    catalyst_uses: int = Field(
        default=0,
        ge=0,
        description="Remaining uses of the active catalyst"
    )
    catalyst_inventory: Dict[str, int] = Field(
        default_factory=lambda: dict(_DEFAULT_CATALYSTS),
        description="Catalyst types and their remaining total uses"
    )
    stain: int = Field(
        default=0,
        ge=0,
        description="Current stain level (blocks forge at thresholds)"
    )
    essences: Dict[str, int] = Field(
        default_factory=lambda: {e: 5 for e in BASE_ESSENCES},
        description="Regular essence counts (Fire, Water, Earth, Air, Aether)"
    )
    pure_essences: Dict[str, int] = Field(
        default_factory=lambda: {f"Pure {e}": 0 for e in BASE_ESSENCES},
        description="Purified essence counts"
    )
    creations: List[Dict[str, Union[str, int]]] = Field(
        default_factory=list,
        description="List of created items, each with name and id"
    )
    next_creation_id: int = Field(
        default=1,
        ge=0,
        description="Monotonically increasing ID for the next creation"
    )
    forge_shutdown: bool = Field(
        default=False,
        description="Whether the forge has shut down due to excessive heat"
    )
    crucible: List[str] = Field(
        default_factory=list,
        description="Ingredients loaded into the crucible (max 4)"
    )
    log: List[TransmutationRecord] = Field(
        default_factory=list,
        description="History of all forge operations"
    )


DATABASE_SCHEMA = [TransmutationRecord, EchoForgeScenario]


# ──────────────────────────────────────────────────────────────
# Environment class
# ──────────────────────────────────────────────────────────────

class EchoForge:
    """The EchoForge transmutation environment."""

    def __init__(self, config: dict):
        self.config = EchoForgeScenario(**config)

    # ── helpers ──────────────────────────────────────────────

    def _has_active_catalyst(self, catalyst_name: str) -> bool:
        """Check whether a specific catalyst is currently active and has uses."""
        return (
            self.config.active_catalyst == catalyst_name
            and self.config.catalyst_uses > 0
        )

    def _consume_catalyst_use(self) -> None:
        """Decrement the active catalyst's remaining uses."""
        if self.config.catalyst_uses > 0:
            self.config.catalyst_uses -= 1
        if self.config.catalyst_uses == 0:
            self.config.active_catalyst = None

    def _add_stain(self, amount: int) -> None:
        """Add stain to the forge."""
        self.config.stain += amount

    def _log(self, operation: str, success: bool,
             input1: str = None, input2: str = None,
             output: str = None,
             stain_before: int = 0,
             stain_after: int = 0) -> None:
        """Append an operation record to the log."""
        rec = TransmutationRecord(
            operation=operation,
            input1=input1,
            input2=input2,
            output=output,
            success=success,
            stain_before=stain_before,
            stain_after=stain_after,
        )
        self.config.log.append(rec)

    def _match_recipe(self, elem1: str, elem2: str
                      ) -> Optional[Dict[str, Union[str, List[str]]]]:
        """Find a recipe matching the given pair of element names.

        For order-sensitive recipes, the exact order (elem1, elem2) must match
        the recipe's (element1, element2). For non-sensitive recipes, any order
        works. If an order-sensitive recipe's order is reversed, the order_variant
        recipe name is returned instead.
        """
        for name, info in RECIPES.items():
            e1 = info["element1"]
            e2 = info["element2"]
            order_sensitive = info.get("order_sensitive", False)
            if order_sensitive:
                # Exact order must match
                if elem1 == e1 and elem2 == e2:
                    return {"name": name, **info}
            else:
                # Set-based matching (any order)
                if {elem1, elem2} == {e1, e2}:
                    return {"name": name, **info}
        return None

    def _find_resonance_group(self, creation_name: str) -> Optional[str]:
        """Return the resonance group name a creation belongs to, or None."""
        for group, members in RESONANCE_GROUPS.items():
            if creation_name in members:
                return group
        return None

    def _check_resonance_pair(self, creation1: str, creation2: str,
                              base_essence: str) -> Optional[str]:
        """
        Check if two creations form a resonance pair with a base essence.

        If they belong to the same resonance group and the base essence
        matches a recipe that could combine them, return the resonant creation name.
        """
        group1 = self._find_resonance_group(creation1)
        group2 = self._find_resonance_group(creation2)
        if group1 is None or group2 is None or group1 != group2:
            return None

        # They share a resonance group. Check if combining them with the
        # base essence yields a known resonant result.
        # The resonant result is named "Resonant <group>".
        return f"Resonant {group1}"

    def _check_temperature_range(self, temp: int, temp_min: int, temp_max: int) -> bool:
        """Return True if temperature is within the valid range."""
        return temp_min <= temp <= temp_max

    def _apply_heat(self, delta: int) -> None:
        """Apply heat change from an operation, then dissipate toward ambient.

        Heat contribution plus dissipation toward ambient temperature.
        Temperature is clamped to non-negative values.
        """
        new_temp = self.config.forge_temperature + delta
        # Dissipate toward ambient
        if new_temp > _AMBIENT_TEMP:
            new_temp = max(new_temp - _HEAT_DISSIPATION, _AMBIENT_TEMP)
        elif new_temp < _AMBIENT_TEMP:
            new_temp = min(new_temp + _HEAT_DISSIPATION, _AMBIENT_TEMP)
        self.config.forge_temperature = max(0, new_temp)

    def _check_shutdown(self) -> bool:
        """Check if the forge is shut down; if so, return True (blocked)."""
        return self.config.forge_shutdown

    def _check_overheat(self) -> None:
        """Check if temperature exceeds shutdown threshold and set flag."""
        if self.config.forge_temperature > _SHUTDOWN_TEMP:
            self.config.forge_shutdown = True

    def _check_crucible_gleam(self) -> Optional[str]:
        """Check crucible ordering for Gleam production.

        Gleam requires that Void's essence (Water) be added to the crucible
        before Light's essence (Fire). If the crucible contains Water before
        Fire, returns 'Gleam'. If Fire appears before Water, returns None
        (failure). If neither or only one is in the crucible, returns 'Light'.
        """
        try:
            idx_water = self.config.crucible.index("Water")
        except ValueError:
            idx_water = None
        try:
            idx_fire = self.config.crucible.index("Fire")
        except ValueError:
            idx_fire = None

        if idx_water is not None and idx_fire is not None:
            if idx_water < idx_fire:
                return "Gleam"
            else:
                # Fire (Light) before Water (Void) — failure
                return None
        # If neither or only one is present, produce Light normally
        return "Light"

    def _calc_essence_heat(self, essence_name: str, units: int = 1) -> int:
        """Calculate the heat contributed by consuming units of an essence."""
        return ESSENCE_HEAT.get(essence_name, 0) * units

    # ── tools ────────────────────────────────────────────────

    @tool
    def echoforge_load_catalyst(self, catalyst_name: str) -> dict:
        """Load a catalyst into the forge chamber, consuming one from inventory.

        Args:
            catalyst_name: Name of the catalyst to load (e.g., 'earth', 'fire').

        Returns:
            Dict with status and remaining uses.
        """
        name = catalyst_name.lower().strip()
        if name not in self.config.catalyst_inventory:
            return {
                "status": "error",
                "message": f"Unknown catalyst '{catalyst_name}'."
            }
        if self.config.catalyst_inventory[name] <= 0:
            return {
                "status": "error",
                "message": f"No '{catalyst_name}' catalyst remaining in inventory."
            }

        # Consume one from inventory and set it as active
        self.config.catalyst_inventory[name] -= 1
        self.config.active_catalyst = name
        self.config.catalyst_uses = 3  # Each catalyst load provides 3 uses

        return {
            "status": "loaded",
            "catalyst": name,
            "remaining_uses": self.config.catalyst_uses,
            "inventory_remaining": self.config.catalyst_inventory[name],
        }

    @tool
    def echoforge_transmute(self, element1: str, element2: str,
                            temperature: int) -> dict:
        """Transmute two elemental essences into a creation.

        Consumes one of each essence, checks stain threshold (must be < 50),
        checks required catalyst is active, validates temperature range for
        the recipe, and creates the resulting item.
        For the Light recipe (Aether+Fire), the crucible ordering of Water
        (Void) and Fire determines whether Gleam is produced instead.
        Heat contribution from consumed essences is applied to the forge.
        On success: +10 stain. On failure: +5 stain.

        Args:
            element1: Name of the first essence (e.g., 'Fire').
            element2: Name of the second essence (e.g., 'Water').
            temperature: Forge temperature in Celsius.

        Returns:
            Dict with result, creation name, and stain level.
        """
        # Check forge is not shut down
        if self._check_shutdown():
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("transmute", False, input1=element1, input2=element2,
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": "Forge is shut down. Use restart_forge to resume.",
                "stain": self.config.stain,
            }

        cap1 = element1.capitalize()
        cap2 = element2.capitalize()

        # Check both essences are available
        if self.config.essences.get(cap1, 0) < 1:
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("transmute", False, input1=element1, input2=element2,
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": f"Not enough '{element1}' essence.",
                "stain": self.config.stain,
            }
        if self.config.essences.get(cap2, 0) < 1:
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("transmute", False, input1=element1, input2=element2,
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": f"Not enough '{element2}' essence.",
                "stain": self.config.stain,
            }

        # Check stain threshold (50 for normal creations)
        if self.config.stain >= _STAIN_THRESHOLD:
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("transmute", False, input1=element1, input2=element2,
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": "Forge stain is too high for transmutation (max 50).",
                "stain": self.config.stain,
            }

        # Find the recipe
        recipe = self._match_recipe(cap1, cap2)
        if recipe is None:
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("transmute", False, input1=element1, input2=element2,
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": f"No known recipe for {element1} + {element2}.",
                "stain": self.config.stain,
            }

        creation_name = recipe["name"]

        # Check temperature range for this recipe
        temp_min = recipe.get("temp_min", 0)
        temp_max = recipe.get("temp_max", 200)
        if not self._check_temperature_range(temperature, temp_min, temp_max):
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("transmute", False, input1=element1, input2=element2,
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": (
                    f"Temperature {temperature}°C is outside the valid range "
                    f"({temp_min}-{temp_max}°C) for this recipe."
                ),
                "stain": self.config.stain,
            }

        # Check catalyst requirement
        required_cat = recipe.get("required_catalyst")
        if required_cat and not self._has_active_catalyst(required_cat):
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("transmute", False, input1=element1, input2=element2,
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": (
                    f"Recipe '{creation_name}' requires catalyst "
                    f"'{required_cat}' to be active."
                ),
                "stain": self.config.stain,
            }

        # Special crucible-ordering check for Light recipe (Aether+Fire)
        if creation_name == "Light":
            gleam_result = self._check_crucible_gleam()
            if gleam_result is None:
                # Fire before Water in crucible — failure
                stain_before = self.config.stain
                self._add_stain(_STAIN_FAILURE)
                self._log("transmute", False, input1=element1, input2=element2,
                          stain_before=stain_before, stain_after=self.config.stain)
                return {
                    "status": "error",
                    "message": (
                        "Gleam requires that Void (Water) be added to the "
                        "crucible before Light (Fire); adding Fire first yields "
                        "a failure."
                    ),
                    "stain": self.config.stain,
                }
            elif gleam_result == "Gleam":
                creation_name = "Gleam"

        # Consume essences and catalyst use
        self.config.essences[cap1] -= 1
        self.config.essences[cap2] -= 1
        if required_cat:
            self._consume_catalyst_use()

        # Apply heat from consumed essences
        heat_delta = self._calc_essence_heat(cap1) + self._calc_essence_heat(cap2)
        self._apply_heat(heat_delta)

        # Check for overheat after applying heat
        self._check_overheat()

        # Create the item
        creation_id = self.config.next_creation_id
        self.config.next_creation_id += 1

        self.config.creations.append({
            "id": creation_id,
            "name": creation_name,
        })

        # Add stain
        stain_before = self.config.stain
        self._add_stain(_STAIN_TRANSMUTE)
        self._log("transmute", True, input1=element1, input2=element2,
                  output=creation_name,
                  stain_before=stain_before, stain_after=self.config.stain)

        return {
            "status": "success",
            "creation": creation_name,
            "id": creation_id,
            "stain": self.config.stain,
            "forge_temperature": self.config.forge_temperature,
        }

    @tool
    def echoforge_purify(self, essence_name: str, temperature: int) -> dict:
        """Purify a regular essence into its pure form.

        Consumes 2 units of the regular essence and produces 1 unit of the
        corresponding pure essence. Requires a purification-capable catalyst
        ('aether') to be active. Valid temperature range: 30-100°C.
        On success: +10 stain. On failure: +5 stain.

        Args:
            essence_name: Name of the essence to purify (e.g., 'Fire').
            temperature: Forge temperature in Celsius.

        Returns:
            Dict with result, pure essence name, and stain level.
        """
        # Check forge is not shut down
        if self._check_shutdown():
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("purify", False, input1=essence_name,
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": "Forge is shut down. Use restart_forge to resume.",
                "stain": self.config.stain,
            }

        cap = essence_name.capitalize()
        pure_name = f"Pure {cap}"

        # Check essence availability (need 2)
        if self.config.essences.get(cap, 0) < 2:
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("purify", False, input1=essence_name,
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": f"Need at least 2 units of '{essence_name}' to purify.",
                "stain": self.config.stain,
            }

        # Check stain threshold
        if self.config.stain >= _STAIN_THRESHOLD:
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("purify", False, input1=essence_name,
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": "Forge stain is too high for purification (max 50).",
                "stain": self.config.stain,
            }

        # Validate temperature range for purification
        if not self._check_temperature_range(temperature, 30, 100):
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("purify", False, input1=essence_name,
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": (
                    f"Temperature {temperature}°C is outside the valid range "
                    f"(30-100°C) for purification."
                ),
                "stain": self.config.stain,
            }

        # Need aether catalyst active (purification-capable)
        if not self._has_active_catalyst("aether"):
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("purify", False, input1=essence_name,
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": "Purification requires the 'aether' catalyst to be active.",
                "stain": self.config.stain,
            }

        # Consume essences and catalyst use
        self.config.essences[cap] -= 2
        self.config.pure_essences[pure_name] += 1
        self._consume_catalyst_use()

        # Apply heat from consumed essences (2 units)
        heat_delta = self._calc_essence_heat(cap, 2)
        self._apply_heat(heat_delta)

        # Check for overheat
        self._check_overheat()

        # Add stain
        stain_before = self.config.stain
        self._add_stain(_STAIN_PURIFY)
        self._log("purify", True, input1=essence_name, output=pure_name,
                  stain_before=stain_before, stain_after=self.config.stain)

        return {
            "status": "success",
            "pure_essence": pure_name,
            "quantity": self.config.pure_essences[pure_name],
            "stain": self.config.stain,
            "forge_temperature": self.config.forge_temperature,
        }

    @tool
    def echoforge_attempt_master(self, pure_essences: List[str],
                                 temperature: int) -> dict:
        """Attempt to create the legendary Philosopher's Stone.

        Requires exactly 4 distinct pure essences, stain < 10, temp 50-80°C,
        and a catalyst with stability effect ('aether') active.
        On success: +20 stain. On failure: +5 stain.

        Args:
            pure_essences: List of 4 pure essence names to combine.
            temperature: Forge temperature in Celsius.

        Returns:
            Dict with result and creation details.
        """
        # Check forge is not shut down
        if self._check_shutdown():
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("master", False, input1=str(pure_essences),
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": "Forge is shut down. Use restart_forge to resume.",
                "stain": self.config.stain,
            }

        # Validate input: exactly 4 distinct pure essences
        if len(pure_essences) != _MASTER_RECIPE["required_pure_count"]:
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("master", False, input1=str(pure_essences),
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": (
                    f"Need exactly {_MASTER_RECIPE['required_pure_count']} "
                    f"pure essences for the master recipe."
                ),
                "stain": self.config.stain,
            }

        # Check distinctness
        unique = set(pure_essences)
        if len(unique) != _MASTER_RECIPE["required_pure_count"]:
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("master", False, input1=str(pure_essences),
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": "All pure essences must be distinct.",
                "stain": self.config.stain,
            }

        # Check each is a valid pure essence and we have at least 1
        for pe in pure_essences:
            if pe not in self.config.pure_essences:
                stain_before = self.config.stain
                self._add_stain(_STAIN_FAILURE)
                self._log("master", False, input1=str(pure_essences),
                          stain_before=stain_before, stain_after=self.config.stain)
                return {
                    "status": "error",
                    "message": f"Unknown pure essence '{pe}'.",
                    "stain": self.config.stain,
                }
            if self.config.pure_essences[pe] < 1:
                stain_before = self.config.stain
                self._add_stain(_STAIN_FAILURE)
                self._log("master", False, input1=str(pure_essences),
                          stain_before=stain_before, stain_after=self.config.stain)
                return {
                    "status": "error",
                    "message": f"Not enough '{pe}' (need at least 1).",
                    "stain": self.config.stain,
                }

        # Check stain threshold (10 for master)
        if self.config.stain >= _STAIN_THRESHOLD_MASTER:
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("master", False, input1=str(pure_essences),
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": (
                    "Forge stain must be below 10 for master creation."
                ),
                "stain": self.config.stain,
            }

        # Validate temperature range for master creation
        if not self._check_temperature_range(temperature, 50, 80):
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("master", False, input1=str(pure_essences),
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": (
                    f"Temperature {temperature}°C is outside the valid range "
                    f"(50-80°C) for master creation."
                ),
                "stain": self.config.stain,
            }

        # Need aether catalyst active (stability effect)
        if not self._has_active_catalyst("aether"):
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("master", False, input1=str(pure_essences),
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": "Master creation requires the 'aether' catalyst to be active.",
                "stain": self.config.stain,
            }

        # Consume pure essences and catalyst use
        for pe in pure_essences:
            self.config.pure_essences[pe] -= 1
        self._consume_catalyst_use()

        # Apply heat from pure essences (each contributes same as base essence)
        total_heat = 0
        for pe in pure_essences:
            base_name = pe.replace("Pure ", "")
            total_heat += self._calc_essence_heat(base_name)
        self._apply_heat(total_heat)

        # Check for overheat
        self._check_overheat()

        # Create the Philosopher's Stone
        output_name = str(_MASTER_RECIPE["output"])
        creation_id = self.config.next_creation_id
        self.config.next_creation_id += 1

        self.config.creations.append({
            "id": creation_id,
            "name": output_name,
            "masterwork": True,
        })

        # Add stain
        stain_before = self.config.stain
        self._add_stain(_STAIN_MASTER)
        self._log("master", True, input1=str(pure_essences),
                  output=output_name,
                  stain_before=stain_before, stain_after=self.config.stain)

        return {
            "status": "success",
            "creation": output_name,
            "id": creation_id,
            "stain": self.config.stain,
            "forge_temperature": self.config.forge_temperature,
        }

    @tool
    def echoforge_clean_forge(self) -> dict:
        """Clean the forge, resetting stain to 0.

        Requires an active catalyst with at least 1 use; consumes that use.

        Args:
            None.

        Returns:
            Dict with result and new stain level.
        """
        if self.config.active_catalyst is None or self.config.catalyst_uses <= 0:
            return {
                "status": "error",
                "message": "No active catalyst to power the cleaning cycle.",
                "stain": self.config.stain,
            }

        self._consume_catalyst_use()
        old_stain = self.config.stain
        self.config.stain = 0
        self._log("clean", True, output=f"cleaned {old_stain} stain",
                  stain_before=old_stain, stain_after=0)

        return {
            "status": "success",
            "stain_removed": old_stain,
            "stain": self.config.stain,
        }

    @tool
    def echoforge_resonance_combine(self, creation_id_1: int,
                                    creation_id_2: int,
                                    base_essence: str) -> dict:
        """Combine two creations from the same resonance group with a base essence.

        If both creations share a resonance group and the base essence is
        available, produces a special Resonant creation.

        Args:
            creation_id_1: ID of the first creation.
            creation_id_2: ID of the second creation.
            base_essence: Name of the base essence to combine (e.g., 'Fire').

        Returns:
            Dict with result and resonant creation name.
        """
        # Check forge is not shut down
        if self._check_shutdown():
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("resonance", False,
                      input1=str(creation_id_1), input2=str(creation_id_2),
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": "Forge is shut down. Use restart_forge to resume.",
                "stain": self.config.stain,
            }

        # Look up creations by ID
        c1 = None
        c2 = None
        for c in self.config.creations:
            if c["id"] == creation_id_1:
                c1 = c
            if c["id"] == creation_id_2:
                c2 = c

        if c1 is None or c2 is None:
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("resonance", False,
                      input1=str(creation_id_1), input2=str(creation_id_2),
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": "One or both creation IDs not found.",
                "stain": self.config.stain,
            }

        name1 = c1["name"] if isinstance(c1, dict) else c1.name
        name2 = c2["name"] if isinstance(c2, dict) else c2.name

        # Check they belong to the same resonance group
        group = self._check_resonance_pair(name1, name2, base_essence)
        if group is None:
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("resonance", False, input1=name1, input2=name2,
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": (
                    f"'{name1}' and '{name2}' are not in the same "
                    f"resonance group."
                ),
                "stain": self.config.stain,
            }

        # Check base essence is available
        cap_essence = base_essence.capitalize()
        if self.config.essences.get(cap_essence, 0) < 1:
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("resonance", False, input1=name1, input2=name2,
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": f"Not enough '{base_essence}' essence.",
                "stain": self.config.stain,
            }

        # Check stain threshold
        if self.config.stain >= _STAIN_THRESHOLD:
            stain_before = self.config.stain
            self._add_stain(_STAIN_FAILURE)
            self._log("resonance", False, input1=name1, input2=name2,
                      stain_before=stain_before, stain_after=self.config.stain)
            return {
                "status": "error",
                "message": "Forge stain is too high for resonance combining.",
                "stain": self.config.stain,
            }

        # Consume the base essence
        self.config.essences[cap_essence] -= 1

        # Apply heat from consumed base essence
        heat_delta = self._calc_essence_heat(cap_essence)
        self._apply_heat(heat_delta)
        self._check_overheat()

        # Create the resonant creation
        resonant_name = group
        creation_id = self.config.next_creation_id
        self.config.next_creation_id += 1

        self.config.creations.append({
            "id": creation_id,
            "name": resonant_name,
            "resonant": True,
        })

        # Add stain (successful operation)
        stain_before = self.config.stain
        self._add_stain(_STAIN_TRANSMUTE)
        self._log("resonance", True, input1=name1, input2=name2,
                  output=resonant_name,
                  stain_before=stain_before, stain_after=self.config.stain)

        return {
            "status": "success",
            "creation": resonant_name,
            "id": creation_id,
            "stain": self.config.stain,
            "forge_temperature": self.config.forge_temperature,
        }

    @tool
    def echoforge_restart_forge(self) -> dict:
        """Restart the forge after a heat-related shutdown.

        Resets the forge_shutdown flag and cools the forge toward ambient.

        Args:
            None.

        Returns:
            Dict with result and new temperature.
        """
        if not self.config.forge_shutdown:
            return {
                "status": "error",
                "message": "Forge is not shut down.",
                "forge_temperature": self.config.forge_temperature,
            }

        self.config.forge_shutdown = False
        # Cool toward ambient by a fixed amount
        if self.config.forge_temperature > _AMBIENT_TEMP:
            self.config.forge_temperature = max(
                _AMBIENT_TEMP,
                self.config.forge_temperature - 20
            )

        return {
            "status": "restarted",
            "forge_temperature": self.config.forge_temperature,
        }

    @tool
    def echoforge_add_ingredient(self, essence_name: str) -> dict:
        """Add an essence to the crucible (max 4 ingredients).

        The crucible holds ingredients for batch transmutation.

        Args:
            essence_name: Name of the essence to add.

        Returns:
            Dict with result and current crucible contents.
        """
        cap = essence_name.capitalize()
        if cap not in self.config.essences:
            return {
                "status": "error",
                "message": f"Unknown essence '{essence_name}'.",
            }
        if self.config.essences[cap] < 1:
            return {
                "status": "error",
                "message": f"Not enough '{essence_name}' essence in stock.",
            }
        if len(self.config.crucible) >= _CRUCIBLE_MAX:
            return {
                "status": "error",
                "message": f"Crucible is full (max {_CRUCIBLE_MAX} ingredients).",
            }

        # Move essence from stock to crucible
        self.config.essences[cap] -= 1
        self.config.crucible.append(cap)

        return {
            "status": "added",
            "essence": cap,
            "crucible": list(self.config.crucible),
            "count": len(self.config.crucible),
        }

    @tool
    def echoforge_remove_ingredient(self, index: int) -> dict:
        """Remove an ingredient from the crucible by its position (0-based).

        Returns the essence to stock.

        Args:
            index: 0-based index of the ingredient to remove.

        Returns:
            Dict with result and current crucible contents.
        """
        if not self.config.crucible:
            return {
                "status": "error",
                "message": "Crucible is empty.",
            }
        if index < 0 or index >= len(self.config.crucible):
            return {
                "status": "error",
                "message": (
                    f"Index {index} out of range. Crucible has "
                    f"{len(self.config.crucible)} items (0-{len(self.config.crucible) - 1})."
                ),
            }

        essence = self.config.crucible.pop(index)
        self.config.essences[essence] += 1

        return {
            "status": "removed",
            "essence": essence,
            "crucible": list(self.config.crucible),
            "count": len(self.config.crucible),
        }

    @tool
    def echoforge_get_status(self) -> dict:
        """Get the full status of the EchoForge.

        Args:
            None.

        Returns:
            Dict with all forge state information.
        """
        creations_sorted = sorted(
            self.config.creations,
            key=lambda c: c["id"] if isinstance(c, dict) else c.id
        )
        return {
            "current_time": self.config.current_time,
            "forge_temperature": self.config.forge_temperature,
            "forge_shutdown": self.config.forge_shutdown,
            "stain": self.config.stain,
            "active_catalyst": self.config.active_catalyst,
            "catalyst_uses": self.config.catalyst_uses,
            "catalyst_inventory": dict(self.config.catalyst_inventory),
            "essences": dict(self.config.essences),
            "pure_essences": dict(self.config.pure_essences),
            "creations": creations_sorted,
            "next_creation_id": self.config.next_creation_id,
            "crucible": list(self.config.crucible),
        }


TOOL_CLASS = EchoForge

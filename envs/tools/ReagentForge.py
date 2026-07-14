"""
ReagentForge — a chemistry laboratory synthesis discovery environment
where the agent must discover a hidden reaction network to synthesize
a target compound (Copper(II) Sulfate).
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Internal hidden reaction data (not exposed to the agent via any tool)
# ---------------------------------------------------------------------------

_REACTIONS = [
    # R1: Cu + S -> CuS  (hot)
    {
        "reactants": {"copper": 1.0, "sulfur": 1.0},
        "products": {"copper_sulfide": 1.0},
        "required_temperature": "hot",
        "catalyst_required": None,
        "hazard": None,
        "yield_base": 0.90,
    },
    # R2: 2CuS + 3O2 -> 2CuO + 2SO2  (very_hot, toxic_gas)
    {
        "reactants": {"copper_sulfide": 2.0, "oxygen": 3.0},
        "products": {"copper_oxide": 2.0, "sulfur_dioxide": 2.0},
        "required_temperature": "very_hot",
        "catalyst_required": None,
        "hazard": "toxic_gas",
        "yield_base": 0.85,
    },
    # R3: CuO + 2HCl -> CuCl2 + H2O  (room_temp)
    {
        "reactants": {"copper_oxide": 1.0, "hydrochloric_acid": 2.0},
        "products": {"copper_chloride": 1.0, "water": 1.0},
        "required_temperature": "room_temp",
        "catalyst_required": None,
        "hazard": None,
        "yield_base": 0.95,
    },
    # R4: CuCl2 + 2NaOH -> Cu(OH)2 + 2NaCl  (room_temp)
    {
        "reactants": {"copper_chloride": 1.0, "sodium_hydroxide": 2.0},
        "products": {"copper_hydroxide": 1.0, "sodium_chloride": 2.0},
        "required_temperature": "room_temp",
        "catalyst_required": None,
        "hazard": None,
        "yield_base": 0.95,
    },
    # R5: Cu(OH)2 -> CuO + H2O  (hot)
    {
        "reactants": {"copper_hydroxide": 1.0},
        "products": {"copper_oxide": 1.0, "water": 1.0},
        "required_temperature": "hot",
        "catalyst_required": None,
        "hazard": None,
        "yield_base": 0.90,
    },
    # R6: CuO + H2SO4 -> CuSO4 + H2O  (room_temp)
    {
        "reactants": {"copper_oxide": 1.0, "sulfuric_acid": 1.0},
        "products": {"copper_sulfate": 1.0, "water": 1.0},
        "required_temperature": "room_temp",
        "catalyst_required": None,
        "hazard": None,
        "yield_base": 0.95,
    },
    # R7: 2SO2 + O2 + H2O -> 2H2SO4  (hot, catalyst: copper)
    {
        "reactants": {"sulfur_dioxide": 2.0, "oxygen": 1.0, "water": 1.0},
        "products": {"sulfuric_acid": 2.0},
        "required_temperature": "hot",
        "catalyst_required": "copper",
        "hazard": None,
        "yield_base": 0.80,
    },
    # R8: 2H2 + O2 -> 2H2O  (hot, explosive)
    {
        "reactants": {"hydrogen": 2.0, "oxygen": 1.0},
        "products": {"water": 2.0},
        "required_temperature": "hot",
        "catalyst_required": None,
        "hazard": "explosive",
        "yield_base": 0.70,
    },
    # R9: 2Cu + O2 -> CuO  (very_hot)
    {
        "reactants": {"copper": 2.0, "oxygen": 1.0},
        "products": {"copper_oxide": 1.0},
        "required_temperature": "very_hot",
        "catalyst_required": None,
        "hazard": None,
        "yield_base": 0.85,
    },
    # R10: Cu + 2HCl -> CuCl2 + H2  (hot)
    {
        "reactants": {"copper": 1.0, "hydrochloric_acid": 2.0},
        "products": {"copper_chloride": 1.0, "hydrogen": 1.0},
        "required_temperature": "hot",
        "catalyst_required": None,
        "hazard": None,
        "yield_base": 0.85,
    },
    # R11: Cu(OH)2 + 2HCl -> CuCl2 + 2H2O  (room_temp)
    {
        "reactants": {"copper_hydroxide": 1.0, "hydrochloric_acid": 2.0},
        "products": {"copper_chloride": 1.0, "water": 2.0},
        "required_temperature": "room_temp",
        "catalyst_required": None,
        "hazard": None,
        "yield_base": 0.95,
    },
    # R12: CuSO4 + 2NaOH -> Cu(OH)2 + Na2SO4  (room_temp)
    {
        "reactants": {"copper_sulfate": 1.0, "sodium_hydroxide": 2.0},
        "products": {"copper_hydroxide": 1.0, "sodium_sulfate": 1.0},
        "required_temperature": "room_temp",
        "catalyst_required": None,
        "hazard": None,
        "yield_base": 0.95,
    },
]

# Substance catalog — default properties for every known substance.
_SUBSTANCE_CATALOG = {
    "copper":           {"name": "Copper metal",          "formula": "Cu",      "state": "solid",   "is_elemental": True,  "is_hazardous": False, "hazard_type": None,       "max_quantity": 6.0},
    "sulfur":           {"name": "Sulfur powder",         "formula": "S",       "state": "solid",   "is_elemental": True,  "is_hazardous": False, "hazard_type": None,       "max_quantity": 5.0},
    "oxygen":           {"name": "Oxygen gas",            "formula": "O\u2082",  "state": "gas",     "is_elemental": True,  "is_hazardous": False, "hazard_type": None,       "max_quantity": 999.0},
    "water":            {"name": "Water",                 "formula": "H\u2082O", "state": "liquid",  "is_elemental": False, "is_hazardous": False, "hazard_type": None,       "max_quantity": 999.0},
    "hydrochloric_acid":{"name": "Hydrochloric Acid",     "formula": "HCl",     "state": "aqueous", "is_elemental": False, "is_hazardous": True,  "hazard_type": "corrosive","max_quantity": 8.0},
    "sodium_hydroxide": {"name": "Sodium Hydroxide",      "formula": "NaOH",    "state": "solid",   "is_elemental": False, "is_hazardous": True,  "hazard_type": "corrosive","max_quantity": 5.0},
    "hydrogen":         {"name": "Hydrogen gas",          "formula": "H\u2082",  "state": "gas",     "is_elemental": True,  "is_hazardous": False, "hazard_type": None,       "max_quantity": 5.0},
    "copper_sulfide":   {"name": "Copper(II) Sulfide",    "formula": "CuS",     "state": "solid",   "is_elemental": False, "is_hazardous": False, "hazard_type": None,       "max_quantity": 999.0},
    "copper_oxide":     {"name": "Copper(II) Oxide",      "formula": "CuO",     "state": "solid",   "is_elemental": False, "is_hazardous": False, "hazard_type": None,       "max_quantity": 999.0},
    "copper_chloride":  {"name": "Copper(II) Chloride",   "formula": "CuCl\u2082","state": "solid",   "is_elemental": False, "is_hazardous": False, "hazard_type": None,       "max_quantity": 999.0},
    "copper_hydroxide": {"name": "Copper(II) Hydroxide",  "formula": "Cu(OH)\u2082","state": "solid","is_elemental": False, "is_hazardous": False, "hazard_type": None,       "max_quantity": 999.0},
    "copper_sulfate":   {"name": "Copper(II) Sulfate",    "formula": "CuSO\u2084","state": "solid",  "is_elemental": False, "is_hazardous": False, "hazard_type": None,       "max_quantity": 999.0},
    "sulfur_dioxide":   {"name": "Sulfur Dioxide",        "formula": "SO\u2082", "state": "gas",     "is_elemental": False, "is_hazardous": True,  "hazard_type": "toxic_gas","max_quantity": 999.0},
    "sulfuric_acid":    {"name": "Sulfuric Acid",         "formula": "H\u2082SO\u2084","state": "liquid","is_elemental": False,"is_hazardous": True,  "hazard_type": "corrosive","max_quantity": 999.0},
    "sodium_chloride":  {"name": "Sodium Chloride",       "formula": "NaCl",    "state": "solid",   "is_elemental": False, "is_hazardous": False, "hazard_type": None,       "max_quantity": 999.0},
    "sodium_sulfate":   {"name": "Sodium Sulfate",        "formula": "Na\u2082SO\u2084","state": "solid","is_elemental": False,"is_hazardous": False,"hazard_type": None,       "max_quantity": 999.0},
}

_STARTING_SUBSTANCES = [
    "copper", "sulfur", "oxygen", "water",
    "hydrochloric_acid", "sodium_hydroxide", "hydrogen",
]

# ---------------------------------------------------------------------------
# Pydantic v2 schema models
# ---------------------------------------------------------------------------

class Substance(BaseModel):
    """A chemical substance in inventory."""
    substance_id: str = Field(..., description="Unique identifier, e.g. 'copper'")
    name: str = Field(..., description="Display name, e.g. 'Copper metal'")
    formula: str = Field(..., description="Chemical formula, e.g. 'Cu'")
    state: str = Field(..., description="One of: solid, liquid, gas, aqueous")
    is_elemental: bool = Field(..., description="True if this is a starting elemental reagent")
    is_hazardous: bool = Field(..., description="True if this substance is hazardous")
    hazard_type: Optional[str] = Field(None, description="One of: toxic_gas, explosive, corrosive, or null")
    quantity: float = Field(default=0.0, ge=0, description="Current quantity in inventory")
    max_quantity: float = Field(default=999.0, ge=0, description="Starting quantity; 999.0 sentinel for unlimited")


class Equipment(BaseModel):
    """Lab equipment that can be applied to the vessel."""
    equipment_id: str = Field(..., description="Unique ID: burner, chiller, catalyst_rack, ventilation_hood")
    name: str = Field(..., description="Display name")
    available: bool = Field(default=True, description="Whether the equipment is usable")


class LabState(BaseModel):
    """Global singleton holding the entire lab's status."""
    is_active: bool = Field(default=True, description="True while the episode runs")
    total_calls: int = Field(default=0, ge=0, le=250, description="Count of all tool calls made")
    target_compound: str = Field(default="copper_sulfate", description="The substance the agent must synthesize")
    safety_score: int = Field(default=100, ge=0, le=100, description="Lab safety score; 0 = episode fails")
    ventilation_active: bool = Field(default=False, description="Whether the fume hood is on")
    cleaning_solution: int = Field(default=5, ge=0, description="Units of cleaning solution remaining")
    known_substances: List[str] = Field(
        default_factory=lambda: list(_STARTING_SUBSTANCES),
        description="Substance_ids the agent has synthesized or started with"
    )
    safety_incidents: List[str] = Field(
        default_factory=list,
        description="Log of safety events"
    )


class Vessel(BaseModel):
    """The single reaction container where all mixing occurs."""
    contents: Dict[str, float] = Field(
        default_factory=dict,
        description="Maps substance_id to quantity currently in the vessel"
    )
    temperature: str = Field(
        default="room_temp",
        description="One of: cryogenic, cold, room_temp, warm, hot, very_hot"
    )
    contamination_level: float = Field(
        default=0.0, ge=0.0, le=1.0,
        description="Accumulates from reactions; reduces yield by (1 - contamination_level)"
    )
    catalyst_present: List[str] = Field(
        default_factory=list,
        description="Substance_ids of catalysts currently in the vessel"
    )
    last_mix_result: str = Field(
        default="Vessel is empty.",
        description="Human-readable description of the most recent mix outcome"
    )


class ReagentForgeScenario(BaseModel):
    """Top-level scenario model holding the complete lab state."""
    lab: LabState = Field(default_factory=LabState, description="Global lab state")
    vessel: Vessel = Field(default_factory=Vessel, description="Reaction vessel state")
    inventory: Dict[str, Substance] = Field(
        default_factory=lambda: {
            sid: Substance(
                substance_id=sid,
                **_SUBSTANCE_CATALOG[sid],
                quantity=_SUBSTANCE_CATALOG[sid]["max_quantity"],
            )
            for sid in _STARTING_SUBSTANCES
        },
        description="All substances the agent holds, keyed by substance_id"
    )
    equipment: Dict[str, Equipment] = Field(
        default_factory=lambda: {
            "burner": Equipment(equipment_id="burner", name="Burner", available=True),
            "chiller": Equipment(equipment_id="chiller", name="Chiller", available=True),
            "catalyst_rack": Equipment(equipment_id="catalyst_rack", name="Catalyst Rack", available=True),
            "ventilation_hood": Equipment(equipment_id="ventilation_hood", name="Ventilation Hood", available=True),
        },
        description="Lab equipment keyed by equipment_id"
    )


DATABASE_SCHEMA = [Substance, Equipment, LabState, Vessel, ReagentForgeScenario]

# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class ReagentForge:
    """A chemistry laboratory synthesis discovery environment.

    The agent must discover a hidden reaction network by systematically mixing
    substances, controlling temperature, using catalysts, and managing
    contamination, in order to synthesize a target compound (Copper(II) Sulfate).
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = ReagentForgeScenario(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _inventory_has(self, substance_id: str, quantity: float) -> bool:
        """Return True if inventory holds at least *quantity* of *substance_id*."""
        sub = self.config.inventory.get(substance_id)
        if sub is None:
            return False
        return sub.quantity >= quantity - 1e-9

    def _consume_inventory(self, substance_id: str, quantity: float) -> None:
        """Remove *quantity* from inventory (caller must verify sufficient stock)."""
        sub = self.config.inventory[substance_id]
        sub.quantity = max(0.0, sub.quantity - quantity)
        if sub.quantity < 1e-9:
            sub.quantity = 0.0

    def _add_to_vessel(self, substance_id: str, quantity: float) -> None:
        """Add *quantity* of *substance_id* to vessel contents."""
        contents = self.config.vessel.contents
        contents[substance_id] = contents.get(substance_id, 0.0) + quantity

    def _add_to_inventory(self, substance_id: str, quantity: float) -> None:
        """Add *quantity* of *substance_id* to inventory, creating entry if new."""
        if substance_id in self.config.inventory:
            self.config.inventory[substance_id].quantity += quantity
        else:
            cat = _SUBSTANCE_CATALOG.get(substance_id, {
                "name": substance_id,
                "formula": substance_id,
                "state": "solid",
                "is_elemental": False,
                "is_hazardous": False,
                "hazard_type": None,
                "max_quantity": 999.0,
            })
            self.config.inventory[substance_id] = Substance(
                substance_id=substance_id,
                quantity=quantity,
                **cat,
            )

    def _trigger_explosion(self) -> None:
        """Handle an explosion: destroy vessel contents, damage equipment, reduce safety."""
        self.config.vessel.contents = {}
        self.config.vessel.last_mix_result = (
            "VIOLENT EXPLOSION! The vessel contents are destroyed. "
            "Safety score drops by 40 points."
        )
        self.config.lab.safety_score = max(0, self.config.lab.safety_score - 40)
        self.config.lab.safety_incidents.append("Explosion occurred in the vessel.")
        # Deterministic 50% chance per equipment to be damaged
        damage_seed = self.config.lab.total_calls
        for idx, eq_key in enumerate(sorted(self.config.equipment.keys())):
            eq_obj = self.config.equipment[eq_key]
            if (damage_seed + idx) % 2 == 0:
                eq_obj.available = False
                self.config.lab.safety_incidents.append(
                    f"{eq_obj.name} was damaged by explosion."
                )

    def _trigger_toxic_gas(self) -> None:
        """Handle toxic gas release.
        Appends to vessel.last_mix_result (must already hold the fresh reaction message).
        """
        if not self.config.lab.ventilation_active:
            self.config.lab.safety_score = max(0, self.config.lab.safety_score - 20)
            msg = "TOXIC GAS RELEASED! Safety score drops by 20 points."
            self.config.vessel.last_mix_result += " " + msg
            self.config.lab.safety_incidents.append("Toxic gas release detected!")
        else:
            self.config.vessel.last_mix_result += (
                " (Toxic gas contained by fume hood.)"
            )

    def _check_explosive_mixture(self) -> bool:
        """Return True if vessel contains H\u2082 + O\u2082 and temp is hot/very_hot."""
        contents = self.config.vessel.contents
        temp = self.config.vessel.temperature
        has_h2 = contents.get("hydrogen", 0.0) >= 1.0
        has_o2 = contents.get("oxygen", 0.0) >= 1.0
        is_hot = temp in ("hot", "very_hot")
        return has_h2 and has_o2 and is_hot

    def _find_matching_reaction(self):
        """Return the first reaction whose conditions are satisfied by current vessel state.

        Checks: reactant quantities, temperature, and catalyst presence.
        Returns None if no reaction matches.
        """
        contents = self.config.vessel.contents
        temp = self.config.vessel.temperature
        catalysts = set(self.config.vessel.catalyst_present)

        for r in _REACTIONS:
            if r["required_temperature"] != temp:
                continue
            cat_req = r["catalyst_required"]
            if cat_req is not None and cat_req not in catalysts:
                continue
            match = True
            for rid, rqty in r["reactants"].items():
                if contents.get(rid, 0.0) < rqty - 1e-9:
                    match = False
                    break
            if match:
                return r
        return None

    def _execute_reaction(self, reaction) -> dict:
        """Execute a matched reaction: consume reactants, produce products, handle side effects."""
        vessel = self.config.vessel
        lab = self.config.lab
        cont_level = vessel.contamination_level
        yield_mult = max(0.0, 1.0 - cont_level)

        # Consume reactants from vessel
        for rid, rqty in reaction["reactants"].items():
            new_qty = vessel.contents[rid] - rqty
            if new_qty < 1e-9:
                del vessel.contents[rid]
            else:
                vessel.contents[rid] = new_qty

        # Check for explosion hazard BEFORE producing products
        if reaction["hazard"] == "explosive":
            self._trigger_explosion()
            if lab.safety_score <= 0:
                lab.is_active = False
            return {
                "result": vessel.last_mix_result,
                "vessel_contents": dict(vessel.contents),
                "contamination_level": vessel.contamination_level,
                "safety_score": lab.safety_score,
            }

        # Produce products with yield multiplier
        new_substance_produced = False
        for pid, pqty in reaction["products"].items():
            actual_qty = pqty * reaction["yield_base"] * yield_mult
            if actual_qty > 1e-9:
                self._add_to_vessel(pid, actual_qty)
            if pid not in lab.known_substances:
                lab.known_substances.append(pid)
                new_substance_produced = True

        # Build result message
        prod_descs = []
        for pid, pqty in reaction["products"].items():
            actual_qty = pqty * reaction["yield_base"] * yield_mult
            prod_descs.append(f"{actual_qty:.2f} units of {pid}")
        product_str = " and ".join(prod_descs)
        result_msg = f"Reaction produced {product_str}."

        # Set fresh message BEFORE hazard handling so _trigger_toxic_gas appends correctly
        vessel.last_mix_result = result_msg

        # Handle toxic gas hazard
        if reaction["hazard"] == "toxic_gas":
            self._trigger_toxic_gas()
            result_msg = vessel.last_mix_result

        # Update contamination
        if new_substance_produced:
            vessel.contamination_level = min(1.0, cont_level + 0.1)
        else:
            vessel.contamination_level = min(1.0, cont_level + 0.05)

        # Check if safety score dropped to zero
        if lab.safety_score <= 0:
            lab.is_active = False
            result_msg += " Lab safety score reached 0. Shutting down."

        return {
            "result": result_msg,
            "vessel_contents": dict(vessel.contents),
            "contamination_level": vessel.contamination_level,
            "safety_score": lab.safety_score,
        }

    # ------------------------------------------------------------------
    # Tools — every tool uses the same guard pattern:
    #   1. if not is_active -> return early (no increment)
    #   2. if total_calls >= 250 -> deactivate + return (no increment)
    #   3. validate params -> return early on failure (no increment)
    #   4. total_calls += 1
    #   5. perform work
    # ------------------------------------------------------------------

    @tool
    def mix(self, substance_a: str, substance_b: str,
             quantity_a: float = 1.0, quantity_b: float = 1.0) -> dict:
        """Mix two substances in the reaction vessel.

        Args:
            substance_a: Substance_id of the first substance to mix.
            substance_b: Substance_id of the second substance to mix.
            quantity_a: Quantity of substance_a to transfer (default 1.0).
            quantity_b: Quantity of substance_b to transfer (default 1.0).

        Returns:
            A dict with keys: result, vessel_contents, contamination_level, safety_score.
        """
        if not self.config.lab.is_active:
            return self._error_dict("Lab is not active.")
        if self.config.lab.total_calls >= 250:
            self.config.lab.is_active = False
            return self._error_dict("Call limit exceeded (250). Lab shut down.")

        if not self._inventory_has(substance_a, quantity_a):
            return self._error_dict(f"Not enough {substance_a} in inventory.")
        if not self._inventory_has(substance_b, quantity_b):
            return self._error_dict(f"Not enough {substance_b} in inventory.")

        self.config.lab.total_calls += 1

        # Transfer from inventory to vessel
        self._consume_inventory(substance_a, quantity_a)
        self._consume_inventory(substance_b, quantity_b)
        self._add_to_vessel(substance_a, quantity_a)
        self._add_to_vessel(substance_b, quantity_b)

        # Check for explosive mixture FIRST (R8: H\u2082 + O\u2082 at hot/very_hot)
        if self._check_explosive_mixture():
            for r in _REACTIONS:
                if r["hazard"] == "explosive" and r["required_temperature"] in ("hot", "very_hot"):
                    return self._execute_reaction(r)

        # Find matching reaction
        reaction = self._find_matching_reaction()
        if reaction is not None:
            return self._execute_reaction(reaction)

        # No reaction matched
        result_msg = "No visible reaction occurs."
        self.config.vessel.last_mix_result = result_msg
        self.config.vessel.contamination_level = min(
            1.0, self.config.vessel.contamination_level + 0.05
        )

        return {
            "result": result_msg,
            "vessel_contents": dict(self.config.vessel.contents),
            "contamination_level": self.config.vessel.contamination_level,
            "safety_score": self.config.lab.safety_score,
        }

    def _error_dict(self, msg: str) -> dict:
        """Build a standard error dict from the current vessel/lab state."""
        return {
            "result": msg,
            "vessel_contents": dict(self.config.vessel.contents),
            "contamination_level": self.config.vessel.contamination_level,
            "safety_score": self.config.lab.safety_score,
        }

    @tool
    def apply_heat(self, level: str = "hot") -> str:
        """Heat the vessel to a specified temperature level.

        Args:
            level: Target temperature — one of 'warm', 'hot', 'very_hot'.

        Returns:
            A message describing the result.
        """
        if not self.config.lab.is_active:
            return "Lab is not active."
        if self.config.lab.total_calls >= 250:
            self.config.lab.is_active = False
            return "Call limit exceeded. Lab shut down."

        burner = self.config.equipment.get("burner")
        if burner is not None and not burner.available:
            return "Burner is damaged. Use repair_equipment first."

        self.config.lab.total_calls += 1
        self.config.vessel.temperature = level

        # Check for explosive mixture after changing temperature
        if level in ("hot", "very_hot"):
            if self._check_explosive_mixture():
                self._trigger_explosion()
                if self.config.lab.safety_score <= 0:
                    self.config.lab.is_active = False
                return self.config.vessel.last_mix_result

        return f"Vessel temperature is now {level}."

    @tool
    def apply_cool(self, level: str = "cold") -> str:
        """Cool the vessel to a specified temperature level.

        Args:
            level: Target temperature — one of 'cold', 'cryogenic'.

        Returns:
            A message describing the result.
        """
        if not self.config.lab.is_active:
            return "Lab is not active."
        if self.config.lab.total_calls >= 250:
            self.config.lab.is_active = False
            return "Call limit exceeded. Lab shut down."

        chiller = self.config.equipment.get("chiller")
        if chiller is not None and not chiller.available:
            return "Chiller is damaged. Use repair_equipment first."

        self.config.lab.total_calls += 1
        self.config.vessel.temperature = level
        return f"Vessel temperature is now {level}."

    @tool
    def add_catalyst(self, substance_id: str, quantity: float = 1.0) -> str:
        """Add a substance to the vessel as a catalyst.

        Catalysts are not consumed by reactions and persist across mixes
        until the vessel is cleaned. The substance is removed from inventory
        and tracked separately from vessel contents so it will not be
        available as a reactant.

        Args:
            substance_id: Substance_id of the catalyst to add.
            quantity: Quantity to transfer from inventory (default 1.0).

        Returns:
            A message describing the result.
        """
        if not self.config.lab.is_active:
            return "Lab is not active."
        if self.config.lab.total_calls >= 250:
            self.config.lab.is_active = False
            return "Call limit exceeded. Lab shut down."

        if not self._inventory_has(substance_id, quantity):
            return f"Not enough {substance_id} in inventory."

        self.config.lab.total_calls += 1
        self._consume_inventory(substance_id, quantity)

        # Track catalyst presence separately from vessel contents
        if substance_id not in self.config.vessel.catalyst_present:
            self.config.vessel.catalyst_present.append(substance_id)

        return f"{substance_id} added as catalyst. It will not be consumed during reactions."

    @tool
    def clean_vessel(self) -> str:
        """Clean the reaction vessel.

        Consumes 1 unit of cleaning_solution. Resets contamination to 0,
        removes all contents and catalysts, resets temperature to room_temp.

        Returns:
            A message describing the result.
        """
        if not self.config.lab.is_active:
            return "Lab is not active."
        if self.config.lab.total_calls >= 250:
            self.config.lab.is_active = False
            return "Call limit exceeded. Lab shut down."

        if self.config.lab.cleaning_solution <= 0:
            return "No cleaning solution remaining. Cannot clean vessel."

        self.config.lab.total_calls += 1
        self.config.lab.cleaning_solution -= 1
        self.config.vessel.contamination_level = 0.0
        self.config.vessel.contents = {}
        self.config.vessel.catalyst_present = []
        self.config.vessel.temperature = "room_temp"
        self.config.vessel.last_mix_result = "Vessel cleaned."
        return "Vessel cleaned. Contamination reset to 0. All contents and catalysts removed."

    @tool
    def prepare_cleaning_solution(self) -> str:
        """Prepare cleaning solution from water and sodium hydroxide.

        Consumes 2 units of water and 1 unit of sodium hydroxide to
        produce 2 units of cleaning_solution. This allows regeneration
        of the cleaning budget.

        Returns:
            A message describing the result.
        """
        if not self.config.lab.is_active:
            return "Lab is not active."
        if self.config.lab.total_calls >= 250:
            self.config.lab.is_active = False
            return "Call limit exceeded. Lab shut down."

        # Check required resources
        if not self._inventory_has("water", 2.0):
            return "Not enough water. Need 2 units."
        if not self._inventory_has("sodium_hydroxide", 1.0):
            return "Not enough sodium_hydroxide. Need 1 unit."

        self.config.lab.total_calls += 1
        self._consume_inventory("water", 2.0)
        self._consume_inventory("sodium_hydroxide", 1.0)
        self.config.lab.cleaning_solution += 2
        self.config.lab.safety_incidents.append(
            "Cleaning solution prepared from water and sodium hydroxide."
        )
        return (
            "Prepared 2 units of cleaning solution "
            "(consumed 2 water, 1 sodium hydroxide)."
        )

    @tool
    def empty_vessel(self) -> str:
        """Empty the vessel and return all contents to inventory.

        Does NOT reset contamination_level, temperature, or remove catalysts.

        Returns:
            A message describing the result.
        """
        if not self.config.lab.is_active:
            return "Lab is not active."
        if self.config.lab.total_calls >= 250:
            self.config.lab.is_active = False
            return "Call limit exceeded. Lab shut down."

        self.config.lab.total_calls += 1
        contents = self.config.vessel.contents
        for sid in sorted(contents.keys()):
            qty = contents[sid]
            if qty > 1e-9:
                self._add_to_inventory(sid, qty)
        self.config.vessel.contents = {}
        self.config.vessel.last_mix_result = "Vessel emptied. Contents returned to inventory."
        return "Vessel emptied. Contents returned to inventory."

    @tool
    def activate_ventilation(self) -> str:
        """Activate the fume hood.

        Once activated, stays active for the rest of the episode and
        prevents safety_score loss from toxic gas hazards.

        Returns:
            A message describing the result.
        """
        if not self.config.lab.is_active:
            return "Lab is not active."
        if self.config.lab.total_calls >= 250:
            self.config.lab.is_active = False
            return "Call limit exceeded. Lab shut down."

        self.config.lab.total_calls += 1
        self.config.lab.ventilation_active = True
        return "Fume hood activated. Toxic gas hazards will be contained."

    @tool
    def inspect_vessel(self) -> dict:
        """Return the full state of the reaction vessel.

        Returns:
            Dict with keys: contents, temperature, contamination_level,
            catalyst_present, last_mix_result.
        """
        if not self.config.lab.is_active:
            return {"error": "Lab is not active."}
        if self.config.lab.total_calls >= 250:
            self.config.lab.is_active = False
            return {"error": "Call limit exceeded. Lab shut down."}
        self.config.lab.total_calls += 1
        v = self.config.vessel
        return {
            "contents": dict(sorted(v.contents.items())),
            "temperature": v.temperature,
            "contamination_level": v.contamination_level,
            "catalyst_present": list(v.catalyst_present),
            "last_mix_result": v.last_mix_result,
        }

    @tool
    def inspect_inventory(self) -> list:
        """Return all substances in inventory with details.

        Returns:
            A list of dicts, each with keys: substance_id, name, formula,
            state, quantity, is_elemental, is_hazardous, hazard_type.
        """
        if not self.config.lab.is_active:
            return [{"error": "Lab is not active."}]
        if self.config.lab.total_calls >= 250:
            self.config.lab.is_active = False
            return [{"error": "Call limit exceeded. Lab shut down."}]
        self.config.lab.total_calls += 1
        result = []
        for sid in sorted(self.config.inventory.keys()):
            sub = self.config.inventory[sid]
            result.append({
                "substance_id": sub.substance_id,
                "name": sub.name,
                "formula": sub.formula,
                "state": sub.state,
                "quantity": sub.quantity,
                "is_elemental": sub.is_elemental,
                "is_hazardous": sub.is_hazardous,
                "hazard_type": sub.hazard_type,
            })
        return result

    @tool
    def inspect_lab(self) -> dict:
        """Return the global lab state.

        Returns:
            Dict with keys: safety_score, ventilation_active,
            cleaning_solution, known_substances (sorted), equipment status,
            and safety_incidents log.
        """
        if not self.config.lab.is_active:
            return {"error": "Lab is not active."}
        if self.config.lab.total_calls >= 250:
            self.config.lab.is_active = False
            return {"error": "Call limit exceeded. Lab shut down."}
        self.config.lab.total_calls += 1
        lab = self.config.lab
        return {
            "safety_score": lab.safety_score,
            "ventilation_active": lab.ventilation_active,
            "cleaning_solution": lab.cleaning_solution,
            "known_substances": sorted(lab.known_substances),
            "equipment": {
                eid: {"name": eq.name, "available": eq.available}
                for eid, eq in sorted(self.config.equipment.items())
            },
            "safety_incidents": list(lab.safety_incidents),
        }

    @tool
    def examine_substance(self, substance_id: str) -> dict:
        """Return detailed information about a substance.

        Args:
            substance_id: The substance_id to examine.

        Returns:
            A dict with substance information, or an error message dict.
        """
        if not self.config.lab.is_active:
            return {"error": "Lab is not active."}
        if self.config.lab.total_calls >= 250:
            self.config.lab.is_active = False
            return {"error": "Call limit exceeded. Lab shut down."}

        if substance_id not in self.config.lab.known_substances:
            return {"error": f"Unknown substance: {substance_id}"}

        self.config.lab.total_calls += 1

        cat = _SUBSTANCE_CATALOG.get(substance_id)
        if cat is None:
            return {"error": f"Unknown substance: {substance_id}"}

        return {
            "substance_id": substance_id,
            "name": cat["name"],
            "formula": cat["formula"],
            "state": cat["state"],
            "is_elemental": cat["is_elemental"],
            "is_hazardous": cat["is_hazardous"],
            "hazard_type": cat["hazard_type"],
        }

    @tool
    def declare_complete(self, substance_id: str) -> str:
        """Declare the synthesis complete by submitting the target compound.

        Args:
            substance_id: The substance_id to submit.

        Returns:
            A success message or an explanation of what's missing.
        """
        if not self.config.lab.is_active:
            return "Lab is not active."
        if self.config.lab.total_calls >= 250:
            self.config.lab.is_active = False
            return "Call limit exceeded. Lab shut down."

        self.config.lab.total_calls += 1
        target = self.config.lab.target_compound
        if substance_id != target:
            return (
                f"Incorrect substance. You need to synthesize {target}, "
                f"but submitted {substance_id}."
            )

        inv = self.config.inventory.get(target)
        if inv is None or inv.quantity < 0.5:
            return (
                f"Not yet — you need at least 0.5 units of {target} "
                f"in your inventory. Current quantity: {inv.quantity if inv else 0.0}."
            )

        self.config.lab.is_active = False
        return (
            f"Success! You have synthesized {target} and completed the experiment!"
        )

    @tool
    def repair_equipment(self, equipment_id: str) -> str:
        """Repair damaged lab equipment.

        Args:
            equipment_id: The ID of the equipment to repair.

        Returns:
            A message describing the result.
        """
        if not self.config.lab.is_active:
            return "Lab is not active."
        if self.config.lab.total_calls >= 250:
            self.config.lab.is_active = False
            return "Call limit exceeded. Lab shut down."

        eq = self.config.equipment.get(equipment_id)
        if eq is None:
            return f"Unknown equipment: {equipment_id}."

        if eq.available:
            return f"{eq.name} is not damaged."

        if self.config.lab.cleaning_solution < 2:
            return "Not enough cleaning solution. Need 2 units."

        self.config.lab.total_calls += 1
        self.config.lab.cleaning_solution -= 2
        eq.available = True
        self.config.lab.safety_incidents.append(f"{eq.name} was repaired.")
        return f"{eq.name} repaired."


TOOL_CLASS = ReagentForge

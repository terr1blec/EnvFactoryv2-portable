"""
ReagentForge — a chemistry laboratory synthesis discovery environment.

The agent discovers a hidden reaction network by systematically mixing substances,
controlling temperature, using catalysts, and managing contamination, in order to
synthesize a target compound (Copper(II) Sulfate).
"""

from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# =============================================================================
# Database Schema — Pydantic v2 Models
# =============================================================================

class Substance(BaseModel):
    """A chemical substance the agent can hold in inventory or place in the vessel."""
    substance_id: str = Field(..., description="Unique identifier, e.g., 'copper', 'copper_sulfide'")
    name: str = Field(..., description="Display name, e.g., 'Copper metal'")
    formula: str = Field(..., description="Chemical formula, e.g., 'Cu', 'CuS'")
    state: str = Field(..., description="One of: 'solid', 'liquid', 'gas', 'aqueous'")
    is_elemental: bool = Field(default=False, description="True if this is a starting elemental reagent")
    is_hazardous: bool = Field(default=False, description="True if this substance is toxic, corrosive, or explosive")
    hazard_type: Optional[str] = Field(default=None, description="One of: 'toxic_gas', 'explosive', 'corrosive', or null")
    quantity: float = Field(default=0.0, ge=0.0, description="Current quantity in inventory (units)")
    max_quantity: float = Field(default=0.0, ge=0.0, description="Starting quantity; unlimited substances use sentinel 999.0")


class Equipment(BaseModel):
    """Lab equipment that can be applied to the vessel to change conditions."""
    equipment_id: str = Field(..., description="Unique ID: 'burner', 'chiller', 'catalyst_rack', 'ventilation_hood'")
    name: str = Field(..., description="Display name")
    available: bool = Field(default=True, description="True if the equipment is functional")


class Vessel(BaseModel):
    """The single reaction container where all mixing occurs."""
    contents: Dict[str, float] = Field(default={}, description="Maps substance_id to quantity (units) currently in the vessel")
    temperature: str = Field(default="room_temp", description="One of: 'cryogenic', 'cold', 'room_temp', 'warm', 'hot', 'very_hot'")
    contamination_level: float = Field(default=0.0, ge=0.0, le=1.0, description="Accumulates by 0.05-0.10 per mix; reduces yield by (1.0 - level)")
    catalyst_present: List[str] = Field(default=[], description="List of substance_id values of catalysts in the vessel")
    last_mix_result: str = Field(default="Vessel is empty.", description="Human-readable description of the most recent mix outcome")


class LabState(BaseModel):
    """Global singleton representing the entire lab's state."""
    is_active: bool = Field(default=True, description="True while the episode runs")
    total_calls: int = Field(default=0, ge=0, le=250, description="Count of all tool calls since episode start")
    target_compound: str = Field(default="copper_sulfate", description="The substance the agent must synthesize and submit")
    safety_score: int = Field(default=100, ge=0, le=100, description="Starts at 100; reduced by hazardous events")
    ventilation_active: bool = Field(default=False, description="Whether the fume hood is on")
    cleaning_solution: int = Field(default=5, ge=0, description="Units of cleaning solution remaining")
    known_substances: List[str] = Field(default_factory=lambda: [
        "copper", "sulfur", "oxygen", "water", "hydrochloric_acid",
        "sodium_hydroxide", "hydrogen"
    ], description="Substances the agent has discovered")
    safety_incidents: List[str] = Field(default=[], description="Log of safety events")


class MainModel(BaseModel):
    """Top-level model holding the complete laboratory state."""
    lab: LabState = Field(default_factory=LabState, description="Global lab state")
    vessel: Vessel = Field(default_factory=Vessel, description="Reaction vessel state")
    inventory: Dict[str, Substance] = Field(default_factory=lambda: {
        "copper": Substance(
            substance_id="copper", name="Copper metal", formula="Cu", state="solid",
            is_elemental=True, is_hazardous=False, hazard_type=None,
            quantity=5.0, max_quantity=5.0
        ),
        "sulfur": Substance(
            substance_id="sulfur", name="Sulfur powder", formula="S", state="solid",
            is_elemental=True, is_hazardous=False, hazard_type=None,
            quantity=5.0, max_quantity=5.0
        ),
        "oxygen": Substance(
            substance_id="oxygen", name="Oxygen gas", formula="O₂", state="gas",
            is_elemental=True, is_hazardous=False, hazard_type=None,
            quantity=999.0, max_quantity=999.0
        ),
        "water": Substance(
            substance_id="water", name="Water", formula="H₂O", state="liquid",
            is_elemental=False, is_hazardous=False, hazard_type=None,
            quantity=999.0, max_quantity=999.0
        ),
        "hydrochloric_acid": Substance(
            substance_id="hydrochloric_acid", name="Hydrochloric Acid", formula="HCl",
            state="aqueous", is_elemental=False, is_hazardous=True, hazard_type="corrosive",
            quantity=8.0, max_quantity=8.0
        ),
        "sodium_hydroxide": Substance(
            substance_id="sodium_hydroxide", name="Sodium Hydroxide", formula="NaOH",
            state="solid", is_elemental=False, is_hazardous=True, hazard_type="corrosive",
            quantity=5.0, max_quantity=5.0
        ),
        "hydrogen": Substance(
            substance_id="hydrogen", name="Hydrogen gas", formula="H₂", state="gas",
            is_elemental=True, is_hazardous=False, hazard_type=None,
            quantity=5.0, max_quantity=5.0
        ),
    }, description="Inventory of substances the agent holds")
    equipment: Dict[str, Equipment] = Field(default_factory=lambda: {
        "burner": Equipment(equipment_id="burner", name="Bunsen Burner", available=True),
        "chiller": Equipment(equipment_id="chiller", name="Cryogenic Chiller", available=True),
        "catalyst_rack": Equipment(equipment_id="catalyst_rack", name="Catalyst Rack", available=True),
        "ventilation_hood": Equipment(equipment_id="ventilation_hood", name="Fume Hood", available=True),
    }, description="Lab equipment available")
    substance_registry: Dict[str, Substance] = Field(default_factory=lambda: {
        # Starting reagents
        "copper": Substance(substance_id="copper", name="Copper metal", formula="Cu", state="solid", is_elemental=True, is_hazardous=False, hazard_type=None, quantity=0.0, max_quantity=5.0),
        "sulfur": Substance(substance_id="sulfur", name="Sulfur powder", formula="S", state="solid", is_elemental=True, is_hazardous=False, hazard_type=None, quantity=0.0, max_quantity=5.0),
        "oxygen": Substance(substance_id="oxygen", name="Oxygen gas", formula="O₂", state="gas", is_elemental=True, is_hazardous=False, hazard_type=None, quantity=0.0, max_quantity=999.0),
        "water": Substance(substance_id="water", name="Water", formula="H₂O", state="liquid", is_elemental=False, is_hazardous=False, hazard_type=None, quantity=0.0, max_quantity=999.0),
        "hydrochloric_acid": Substance(substance_id="hydrochloric_acid", name="Hydrochloric Acid", formula="HCl", state="aqueous", is_elemental=False, is_hazardous=True, hazard_type="corrosive", quantity=0.0, max_quantity=8.0),
        "sodium_hydroxide": Substance(substance_id="sodium_hydroxide", name="Sodium Hydroxide", formula="NaOH", state="solid", is_elemental=False, is_hazardous=True, hazard_type="corrosive", quantity=0.0, max_quantity=5.0),
        "hydrogen": Substance(substance_id="hydrogen", name="Hydrogen gas", formula="H₂", state="gas", is_elemental=True, is_hazardous=False, hazard_type=None, quantity=0.0, max_quantity=5.0),
        # Synthesizable substances
        "copper_sulfide": Substance(substance_id="copper_sulfide", name="Copper(II) Sulfide", formula="CuS", state="solid", is_elemental=False, is_hazardous=False, hazard_type=None, quantity=0.0, max_quantity=999.0),
        "copper_oxide": Substance(substance_id="copper_oxide", name="Copper(II) Oxide", formula="CuO", state="solid", is_elemental=False, is_hazardous=False, hazard_type=None, quantity=0.0, max_quantity=999.0),
        "copper_chloride": Substance(substance_id="copper_chloride", name="Copper(II) Chloride", formula="CuCl₂", state="solid", is_elemental=False, is_hazardous=False, hazard_type=None, quantity=0.0, max_quantity=999.0),
        "copper_hydroxide": Substance(substance_id="copper_hydroxide", name="Copper(II) Hydroxide", formula="Cu(OH)₂", state="solid", is_elemental=False, is_hazardous=False, hazard_type=None, quantity=0.0, max_quantity=999.0),
        "copper_sulfate": Substance(substance_id="copper_sulfate", name="Copper(II) Sulfate", formula="CuSO₄", state="solid", is_elemental=False, is_hazardous=False, hazard_type=None, quantity=0.0, max_quantity=999.0),
        "sulfur_dioxide": Substance(substance_id="sulfur_dioxide", name="Sulfur Dioxide", formula="SO₂", state="gas", is_elemental=False, is_hazardous=True, hazard_type="toxic_gas", quantity=0.0, max_quantity=999.0),
        "sulfuric_acid": Substance(substance_id="sulfuric_acid", name="Sulfuric Acid", formula="H₂SO₄", state="liquid", is_elemental=False, is_hazardous=True, hazard_type="corrosive", quantity=0.0, max_quantity=999.0),
        "sodium_chloride": Substance(substance_id="sodium_chloride", name="Sodium Chloride", formula="NaCl", state="solid", is_elemental=False, is_hazardous=False, hazard_type=None, quantity=0.0, max_quantity=999.0),
        "sodium_sulfate": Substance(substance_id="sodium_sulfate", name="Sodium Sulfate", formula="Na₂SO₄", state="solid", is_elemental=False, is_hazardous=False, hazard_type=None, quantity=0.0, max_quantity=999.0),
    }, description="Full substance catalog (hidden — internal reference)")
    internal_reactions: List[dict] = Field(default_factory=lambda: [
        # R1: Cu + S → CuS (hot)
        {"reactants": {"copper": 1.0, "sulfur": 1.0}, "products": {"copper_sulfide": 1.0}, "required_temperature": "hot", "catalyst_required": None, "hazard": None, "yield_base": 0.90},
        # R2: 2CuS + 3O₂ → 2CuO + 2SO₂ (very_hot, toxic_gas)
        {"reactants": {"copper_sulfide": 2.0, "oxygen": 3.0}, "products": {"copper_oxide": 2.0, "sulfur_dioxide": 2.0}, "required_temperature": "very_hot", "catalyst_required": None, "hazard": "toxic_gas", "yield_base": 0.85},
        # R3: CuO + 2HCl → CuCl₂ + H₂O (room_temp)
        {"reactants": {"copper_oxide": 1.0, "hydrochloric_acid": 2.0}, "products": {"copper_chloride": 1.0, "water": 1.0}, "required_temperature": "room_temp", "catalyst_required": None, "hazard": None, "yield_base": 0.95},
        # R4: CuCl₂ + 2NaOH → Cu(OH)₂ + 2NaCl (room_temp)
        {"reactants": {"copper_chloride": 1.0, "sodium_hydroxide": 2.0}, "products": {"copper_hydroxide": 1.0, "sodium_chloride": 2.0}, "required_temperature": "room_temp", "catalyst_required": None, "hazard": None, "yield_base": 0.95},
        # R5: Cu(OH)₂ → CuO + H₂O (hot)
        {"reactants": {"copper_hydroxide": 1.0}, "products": {"copper_oxide": 1.0, "water": 1.0}, "required_temperature": "hot", "catalyst_required": None, "hazard": None, "yield_base": 0.90},
        # R6: CuO + H₂SO₄ → CuSO₄ + H₂O (room_temp)
        {"reactants": {"copper_oxide": 1.0, "sulfuric_acid": 1.0}, "products": {"copper_sulfate": 1.0, "water": 1.0}, "required_temperature": "room_temp", "catalyst_required": None, "hazard": None, "yield_base": 0.95},
        # R7: 2SO₂ + O₂ + H₂O → 2H₂SO₄ (hot, catalyst: copper)
        {"reactants": {"sulfur_dioxide": 2.0, "oxygen": 1.0, "water": 1.0}, "products": {"sulfuric_acid": 2.0}, "required_temperature": "hot", "catalyst_required": "copper", "hazard": None, "yield_base": 0.80},
        # R8: 2H₂ + O₂ → 2H₂O (hot, explosive)
        {"reactants": {"hydrogen": 2.0, "oxygen": 1.0}, "products": {"water": 2.0}, "required_temperature": "hot", "catalyst_required": None, "hazard": "explosive", "yield_base": 0.70},
        # R9: 2Cu + O₂ → 2CuO (very_hot)
        {"reactants": {"copper": 2.0, "oxygen": 1.0}, "products": {"copper_oxide": 1.0}, "required_temperature": "very_hot", "catalyst_required": None, "hazard": None, "yield_base": 0.85},
        # R10: Cu + 2HCl → CuCl₂ + H₂ (hot)
        {"reactants": {"copper": 1.0, "hydrochloric_acid": 2.0}, "products": {"copper_chloride": 1.0, "hydrogen": 1.0}, "required_temperature": "hot", "catalyst_required": None, "hazard": None, "yield_base": 0.85},
        # R11: Cu(OH)₂ + 2HCl → CuCl₂ + 2H₂O (room_temp)
        {"reactants": {"copper_hydroxide": 1.0, "hydrochloric_acid": 2.0}, "products": {"copper_chloride": 1.0, "water": 2.0}, "required_temperature": "room_temp", "catalyst_required": None, "hazard": None, "yield_base": 0.95},
        # R12: CuSO₄ + 2NaOH → Cu(OH)₂ + Na₂SO₄ (room_temp)
        {"reactants": {"copper_sulfate": 1.0, "sodium_hydroxide": 2.0}, "products": {"copper_hydroxide": 1.0, "sodium_sulfate": 1.0}, "required_temperature": "room_temp", "catalyst_required": None, "hazard": None, "yield_base": 0.95},
    ], description="Hidden reaction table (never exposed to the agent)")


DATABASE_SCHEMA = [Substance, Equipment, Vessel, LabState, MainModel]


# =============================================================================
# Environment Class
# =============================================================================

class ReagentForge:
    """Chemistry laboratory synthesis discovery environment.

    The agent discovers a hidden reaction network by mixing substances,
    controlling temperature, using catalysts, and managing contamination
    and safety hazards, aiming to synthesize Copper(II) Sulfate.
    """

    VALID_TEMPERATURES = ["cryogenic", "cold", "room_temp", "warm", "hot", "very_hot"]
    HEAT_LEVELS = {"warm": 1, "hot": 2, "very_hot": 3}

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        # Ensure we have all default fields populated
        merged = dict(config)
        # Fill in defaults for nested structure if not provided
        if "lab" not in merged:
            merged["lab"] = {}
        if "vessel" not in merged:
            merged["vessel"] = {}
        if "inventory" not in merged:
            merged["inventory"] = {}
        if "equipment" not in merged:
            merged["equipment"] = {}
        if "substance_registry" not in merged:
            merged["substance_registry"] = {}
        if "internal_reactions" not in merged:
            merged["internal_reactions"] = []

        self.config = MainModel(**merged)

    def _ensure_active(self) -> bool:
        """Check if the lab is active and increment call count. Return True if active."""
        if not self.config.lab.is_active:
            return False
        self.config.lab.total_calls += 1
        if self.config.lab.total_calls >= 250:
            self.config.lab.is_active = False
            return False
        return True

    def _check_explosion_hazard(self) -> Optional[str]:
        """Check if vessel contents have an explosive hazard at current temp.
        Returns a result message if explosion occurs, None otherwise."""
        temp = self.config.vessel.temperature
        if temp not in ("hot", "very_hot"):
            return None

        # Check if contents match an explosive reaction
        contents = self.config.vessel.contents
        for rxn in self.config.internal_reactions:
            if rxn["hazard"] != "explosive":
                continue
            # Check if the required temperature range includes current temp
            rxn_temp = rxn["required_temperature"]
            if rxn_temp not in ("hot", "very_hot"):
                continue
            # Check if reactants are present in sufficient quantity
            if self._check_reactants_present(contents, rxn["reactants"]):
                # Trigger explosion
                self._trigger_explosion()
                return "VIOLENT EXPLOSION! The vessel contents are destroyed. Safety score drops by 40 points."
        return None

    def _check_reactants_present(self, contents: Dict[str, float], reactants: Dict[str, float]) -> bool:
        """Check if the vessel contents contain at least the required quantities."""
        for sid, qty in reactants.items():
            if contents.get(sid, 0.0) < qty - 1e-6:
                return False
        return True

    def _trigger_explosion(self):
        """Handle explosion: reduce safety, destroy contents, possibly damage equipment."""
        self.config.lab.safety_score = max(0, self.config.lab.safety_score - 40)
        self.config.lab.safety_incidents.append("Explosion occurred!")
        self.config.vessel.contents = {}
        self.config.vessel.last_mix_result = "VIOLENT EXPLOSION! Vessel contents destroyed."
        self._maybe_damage_equipment()
        if self.config.lab.safety_score <= 0:
            self.config.lab.is_active = False

    def _maybe_damage_equipment(self):
        """50% chance per equipment piece to be damaged by explosion."""
        import random as _random
        from_state = self.config.model_dump()
        rng = _random.Random(str(from_state))
        for equip_id in ("burner", "chiller", "catalyst_rack", "ventilation_hood"):
            if rng.random() < 0.5:
                self.config.equipment[equip_id].available = False

    def _check_toxic_gas_hazard(self, hazard_type: Optional[str]) -> bool:
        """Check and apply toxic gas hazard. Returns True if safety penalty was applied."""
        if hazard_type != "toxic_gas":
            return False
        if not self.config.lab.ventilation_active:
            self.config.lab.safety_score = max(0, self.config.lab.safety_score - 20)
            self.config.lab.safety_incidents.append("Toxic gas release detected!")
            if self.config.lab.safety_score <= 0:
                self.config.lab.is_active = False
            return True
        return False

    def _find_matching_reaction(self) -> Optional[dict]:
        """Find a reaction that matches the current vessel contents, temperature, and catalysts."""
        contents = self.config.vessel.contents
        temp = self.config.vessel.temperature
        catalysts = self.config.vessel.catalyst_present

        for rxn in self.config.internal_reactions:
            # Check temperature
            if rxn["required_temperature"] != temp:
                continue

            # Check catalyst requirement
            required_cat = rxn.get("catalyst_required")
            if required_cat is not None and required_cat not in catalysts:
                continue

            # Check if all reactants are present in at least the required quantities
            if not self._check_reactants_present(contents, rxn["reactants"]):
                continue

            return rxn

        return None

    def _consume_reactants(self, reactants: Dict[str, float]):
        """Remove reactant quantities from vessel contents."""
        for sid, qty in reactants.items():
            self.config.vessel.contents[sid] = self.config.vessel.contents.get(sid, 0.0) - qty
            if self.config.vessel.contents[sid] <= 1e-6:
                del self.config.vessel.contents[sid]

    def _add_products(self, products: Dict[str, float], yield_mult: float):
        """Add product quantities to vessel contents at given yield multiplier."""
        new_substances = []
        for sid, qty in products.items():
            actual_qty = round(qty * yield_mult, 4)
            if actual_qty <= 0:
                continue
            self.config.vessel.contents[sid] = self.config.vessel.contents.get(sid, 0.0) + actual_qty

            # Check if this is a new substance discovery
            if sid not in self.config.lab.known_substances:
                new_substances.append(sid)
                self.config.lab.known_substances.append(sid)

        return new_substances

    def _contaminate_after_mix(self, first_time: bool):
        """Increase contamination level after a successful mix."""
        if first_time:
            self.config.vessel.contamination_level = round(
                min(1.0, self.config.vessel.contamination_level + 0.10), 4
            )
        else:
            self.config.vessel.contamination_level = round(
                min(1.0, self.config.vessel.contamination_level + 0.05), 4
            )

    def _transfer_to_vessel(self, substance_id: str, quantity: float) -> Optional[str]:
        """Transfer substance from inventory to vessel. Returns error message or None."""
        if substance_id not in self.config.inventory:
            return f"Unknown substance '{substance_id}'."
        inv = self.config.inventory[substance_id]
        if inv.quantity < quantity - 1e-6:
            return f"Not enough {substance_id} in inventory."
        inv.quantity = round(inv.quantity - quantity, 4)
        self.config.vessel.contents[substance_id] = self.config.vessel.contents.get(substance_id, 0.0) + quantity
        return None

    # -------------------------------------------------------------------------
    # Tools
    # -------------------------------------------------------------------------

    @tool
    def mix(self, substance_a: str, substance_b: str, quantity_a: float = 1.0, quantity_b: float = 1.0) -> dict:
        """Mix two substances in the reaction vessel.

        Transfers specified quantities from inventory into the vessel, then checks
        if the combined vessel contents match a known reaction at the current
        temperature. If a match is found, products are created, reactants consumed,
        and contamination increases. If no match, substances remain unmixed.

        Args:
            substance_a: ID of first substance to add.
            substance_b: ID of second substance to add.
            quantity_a: Units of substance_a to transfer (default 1.0).
            quantity_b: Units of substance_b to transfer (default 1.0).

        Returns:
            Dictionary with result description, vessel_contents, contamination_level,
            and safety_score.
        """
        if not self._ensure_active():
            return {"result": "Lab is no longer active.", "vessel_contents": dict(self.config.vessel.contents),
                    "contamination_level": self.config.vessel.contamination_level,
                    "safety_score": self.config.lab.safety_score}

        # Check inventory
        err_a = self._transfer_to_vessel(substance_a, quantity_a)
        if err_a:
            return {"result": err_a, "vessel_contents": dict(self.config.vessel.contents),
                    "contamination_level": self.config.vessel.contamination_level,
                    "safety_score": self.config.lab.safety_score}

        err_b = self._transfer_to_vessel(substance_b, quantity_b)
        if err_b:
            # Return substance_a since we already transferred it
            self.config.inventory[substance_a].quantity = round(
                self.config.inventory[substance_a].quantity + quantity_a, 4
            )
            self.config.vessel.contents[substance_a] = self.config.vessel.contents.get(substance_a, 0.0) - quantity_a
            if self.config.vessel.contents[substance_a] <= 1e-6:
                del self.config.vessel.contents[substance_a]
            return {"result": err_b, "vessel_contents": dict(self.config.vessel.contents),
                    "contamination_level": self.config.vessel.contamination_level,
                    "safety_score": self.config.lab.safety_score}

        # Check for explosive hazard first
        explosion_msg = self._check_explosion_hazard()
        if explosion_msg:
            self.config.vessel.last_mix_result = explosion_msg
            return {"result": explosion_msg, "vessel_contents": dict(self.config.vessel.contents),
                    "contamination_level": self.config.vessel.contamination_level,
                    "safety_score": self.config.lab.safety_score}

        # Find matching reaction
        rxn = self._find_matching_reaction()
        if rxn is None:
            msg = "No visible reaction occurs."
            self.config.vessel.last_mix_result = msg
            return {"result": msg, "vessel_contents": dict(self.config.vessel.contents),
                    "contamination_level": self.config.vessel.contamination_level,
                    "safety_score": self.config.lab.safety_score}

        # Perform the reaction
        yield_mult = round(rxn["yield_base"] * (1.0 - self.config.vessel.contamination_level), 4)

        # Consume reactants from vessel
        self._consume_reactants(rxn["reactants"])

        # Produce products
        new_subs = self._add_products(rxn["products"], yield_mult)

        # Contamination
        first_time = len(new_subs) > 0
        self._contaminate_after_mix(first_time)

        # Safety hazards
        safety_warning = ""
        toxic_penalty = self._check_toxic_gas_hazard(rxn.get("hazard"))
        if toxic_penalty:
            safety_warning = " WARNING: Toxic gas detected! Safety procedures engaged. Safety score reduced by 20."

        # Build result message
        prod_desc = ", ".join(
            f"{round(qty * yield_mult, 4)} units of {sid}"
            for sid, qty in sorted(rxn["products"].items())
            if round(qty * yield_mult, 4) > 0
        )
        msg = f"Reaction produced {prod_desc}.{safety_warning}"
        self.config.vessel.last_mix_result = msg

        return {"result": msg, "vessel_contents": dict(self.config.vessel.contents),
                "contamination_level": self.config.vessel.contamination_level,
                "safety_score": self.config.lab.safety_score}

    @tool
    def apply_heat(self, level: str = "hot") -> dict:
        """Apply heat to the reaction vessel using the burner.

        Sets vessel temperature to the specified level. If the burner is damaged,
        returns a warning. If vessel contains explosive mixtures at hot/very_hot,
        triggers an explosion immediately.

        Args:
            level: Target temperature: 'warm', 'hot', or 'very_hot' (default 'hot').

        Returns:
            Dictionary with a result message.
        """
        if not self._ensure_active():
            return {"result": "Lab is no longer active."}

        if level not in ("warm", "hot", "very_hot"):
            return {"result": f"Invalid temperature level '{level}'. Use 'warm', 'hot', or 'very_hot'."}

        if not self.config.equipment["burner"].available:
            return {"result": "Burner is damaged. Use repair_equipment first."}

        self.config.vessel.temperature = level

        # Check for explosion from heating
        explosion_msg = self._check_explosion_hazard()
        if explosion_msg:
            self.config.vessel.last_mix_result = explosion_msg
            return {"result": explosion_msg}

        return {"result": f"Vessel temperature is now {level}."}

    @tool
    def apply_cool(self, level: str = "cold") -> dict:
        """Cool the reaction vessel using the chiller.

        Sets vessel temperature to 'cold' or 'cryogenic'. If the chiller is damaged,
        returns a warning.

        Args:
            level: Target temperature: 'cold' or 'cryogenic' (default 'cold').

        Returns:
            Dictionary with a result message.
        """
        if not self._ensure_active():
            return {"result": "Lab is no longer active."}

        if level not in ("cold", "cryogenic"):
            return {"result": f"Invalid temperature level '{level}'. Use 'cold' or 'cryogenic'."}

        if not self.config.equipment["chiller"].available:
            return {"result": "Chiller is damaged. Use repair_equipment first."}

        self.config.vessel.temperature = level
        return {"result": f"Vessel temperature is now {level}."}

    @tool
    def add_catalyst(self, substance_id: str, quantity: float = 1.0) -> dict:
        """Add a substance as a catalyst in the vessel.

        Transfers the substance from inventory into the vessel, marked as a catalyst.
        Catalysts are not consumed by reactions and persist until removed by clean_vessel.

        Args:
            substance_id: ID of the substance to add as catalyst.
            quantity: Units to add (default 1.0).

        Returns:
            Dictionary with a result message.
        """
        if not self._ensure_active():
            return {"result": "Lab is no longer active."}

        if substance_id not in self.config.inventory:
            return {"result": f"Unknown substance '{substance_id}'."}

        if self.config.inventory[substance_id].quantity < quantity - 1e-6:
            return {"result": f"Not enough {substance_id} in inventory."}

        # Transfer from inventory
        self.config.inventory[substance_id].quantity = round(
            self.config.inventory[substance_id].quantity - quantity, 4
        )

        # Add as catalyst (not to contents — catalysts are not consumed by reactions)
        if substance_id not in self.config.vessel.catalyst_present:
            self.config.vessel.catalyst_present.append(substance_id)
        # Note: catalyst quantity beyond "present" does not affect reaction rate

        return {"result": f"{substance_id} added as catalyst. It will not be consumed during reactions."}

    @tool
    def clean_vessel(self) -> dict:
        """Clean the reaction vessel.

        Consumes 1 unit of cleaning_solution. Resets contamination_level to 0.
        Removes all contents and catalysts from the vessel. Resets temperature to room_temp.

        Returns:
            Dictionary with a result message.
        """
        if not self._ensure_active():
            return {"result": "Lab is no longer active."}

        if self.config.lab.cleaning_solution <= 0:
            return {"result": "No cleaning solution remaining. Cannot clean vessel."}

        self.config.lab.cleaning_solution -= 1
        self.config.vessel.contamination_level = 0.0
        self.config.vessel.contents = {}
        self.config.vessel.catalyst_present = []
        self.config.vessel.temperature = "room_temp"
        self.config.vessel.last_mix_result = "Vessel cleaned."

        return {"result": "Vessel cleaned. Contamination reset to 0. All contents and catalysts removed."}

    @tool
    def empty_vessel(self) -> dict:
        """Empty the vessel and return contents to inventory.

        Removes all contents from the vessel and transfers them back to inventory.
        Does NOT reset contamination_level, temperature, or remove catalysts.

        Returns:
            Dictionary with a result message.
        """
        if not self._ensure_active():
            return {"result": "Lab is no longer active."}

        # Transfer vessel contents back to inventory
        for sid, qty in list(self.config.vessel.contents.items()):
            if sid not in self.config.inventory:
                # Create entry from registry if possible, else placeholder
                if sid in self.config.substance_registry:
                    reg = self.config.substance_registry[sid]
                    self.config.inventory[sid] = Substance(
                        substance_id=sid, name=reg.name, formula=reg.formula, state=reg.state,
                        is_elemental=reg.is_elemental, is_hazardous=reg.is_hazardous,
                        hazard_type=reg.hazard_type, quantity=0.0, max_quantity=999.0
                    )
                else:
                    self.config.inventory[sid] = Substance(
                        substance_id=sid, name=sid, formula=sid, state="unknown",
                        quantity=0.0, max_quantity=999.0
                    )
            self.config.inventory[sid].quantity = round(
                self.config.inventory[sid].quantity + qty, 4
            )
            del self.config.vessel.contents[sid]

        self.config.vessel.last_mix_result = "Vessel emptied. Contents returned to inventory."
        return {"result": "Vessel emptied. Contents returned to inventory."}

    @tool
    def activate_ventilation(self) -> dict:
        """Activate the fume hood ventilation system.

        Once activated, stays on for the rest of the episode. Prevents safety_score
        loss from toxic gas hazards.

        Returns:
            Dictionary with a result message.
        """
        if not self._ensure_active():
            return {"result": "Lab is no longer active."}

        self.config.lab.ventilation_active = True
        return {"result": "Fume hood activated. Toxic gas hazards will be contained."}

    @tool
    def inspect_vessel(self) -> dict:
        """Inspect the current state of the reaction vessel.

        Returns full vessel state with no side effects.

        Returns:
            Dictionary with contents, temperature, contamination_level,
            catalyst_present, and last_mix_result.
        """
        if not self._ensure_active():
            return {"result": "Lab is no longer active."}

        return {
            "contents": dict(self.config.vessel.contents),
            "temperature": self.config.vessel.temperature,
            "contamination_level": self.config.vessel.contamination_level,
            "catalyst_present": list(self.config.vessel.catalyst_present),
            "last_mix_result": self.config.vessel.last_mix_result,
        }

    @tool
    def inspect_inventory(self) -> dict:
        """Inspect all substances in inventory.

        Returns a list of all substances with their quantities, formulas, and states.

        Returns:
            Dictionary with 'inventory' list of substance info dicts.
        """
        if not self._ensure_active():
            return {"result": "Lab is no longer active."}

        substances = []
        for sid in sorted(self.config.inventory.keys()):
            sub = self.config.inventory[sid]
            substances.append({
                "substance_id": sub.substance_id,
                "name": sub.name,
                "formula": sub.formula,
                "state": sub.state,
                "quantity": sub.quantity,
                "is_elemental": sub.is_elemental,
                "is_hazardous": sub.is_hazardous,
                "hazard_type": sub.hazard_type,
            })
        return {"inventory": substances}

    @tool
    def inspect_lab(self) -> dict:
        """Inspect the global lab state.

        Returns safety_score, ventilation_active, cleaning_solution remaining,
        known_substances list, equipment status, and safety_incidents log.

        Returns:
            Dictionary with lab state fields.
        """
        if not self._ensure_active():
            return {"result": "Lab is no longer active."}

        return {
            "safety_score": self.config.lab.safety_score,
            "ventilation_active": self.config.lab.ventilation_active,
            "cleaning_solution": self.config.lab.cleaning_solution,
            "known_substances": sorted(self.config.lab.known_substances),
            "equipment": {
                eid: {"name": eq.name, "available": eq.available}
                for eid, eq in sorted(self.config.equipment.items())
            },
            "safety_incidents": list(self.config.lab.safety_incidents),
            "total_calls": self.config.lab.total_calls,
            "is_active": self.config.lab.is_active,
        }

    @tool
    def examine_substance(self, substance_id: str) -> dict:
        """Examine detailed information about a substance.

        Shows name, formula, state. For substances the agent has discovered or
        synthesized, also shows hazardous flags.

        Args:
            substance_id: ID of the substance to examine.

        Returns:
            Dictionary with substance info.
        """
        if not self._ensure_active():
            return {"result": "Lab is no longer active."}

        if substance_id not in self.config.lab.known_substances:
            return {"result": "Unknown substance."}

        # Get info from registry
        if substance_id in self.config.substance_registry:
            sub = self.config.substance_registry[substance_id]
        else:
            # Fallback to inventory if not in registry
            sub = self.config.inventory.get(substance_id)
            if sub is None:
                return {"result": "Unknown substance."}

        return {
            "substance_id": sub.substance_id,
            "name": sub.name,
            "formula": sub.formula,
            "state": sub.state,
            "is_elemental": sub.is_elemental,
            "is_hazardous": sub.is_hazardous,
            "hazard_type": sub.hazard_type,
        }

    @tool
    def declare_complete(self, substance_id: str) -> dict:
        """Declare the synthesis complete by submitting a substance.

        Checks if the specified substance is in inventory with quantity >= 1.0
        AND equals the target compound ('copper_sulfate'). If yes, sets is_active=false
        and returns success. Otherwise returns a message explaining what's missing.

        Args:
            substance_id: ID of the substance to submit.

        Returns:
            Dictionary with result message.
        """
        if not self._ensure_active():
            return {"result": "Lab is no longer active."}

        target = self.config.lab.target_compound

        if substance_id not in self.config.inventory:
            return {"result": f"Not yet — you need at least 1 unit of {target} in your inventory."}

        inv_qty = self.config.inventory[substance_id].quantity
        if substance_id == target and inv_qty >= 1.0:
            self.config.lab.is_active = False
            return {"result": f"Success! You have synthesized {target} and completed the challenge."}

        if substance_id != target:
            return {"result": f"Not yet — you need at least 1 unit of {target} in your inventory (submitted '{substance_id}')."}

        return {"result": f"Not yet — you need at least 1 unit of {target} in your inventory (you have {inv_qty})."}

    @tool
    def repair_equipment(self, equipment_id: str) -> dict:
        """Repair damaged lab equipment.

        Consumes 2 units of cleaning_solution. Sets equipment.available to true.

        Args:
            equipment_id: ID of the equipment to repair ('burner', 'chiller',
                         'catalyst_rack', 'ventilation_hood').

        Returns:
            Dictionary with result message.
        """
        if not self._ensure_active():
            return {"result": "Lab is no longer active."}

        if equipment_id not in self.config.equipment:
            return {"result": f"Unknown equipment '{equipment_id}'."}

        if self.config.equipment[equipment_id].available:
            return {"result": f"{equipment_id} is not damaged."}

        if self.config.lab.cleaning_solution < 2:
            return {"result": "Not enough cleaning solution. Need 2 units."}

        self.config.lab.cleaning_solution -= 2
        self.config.equipment[equipment_id].available = True
        return {"result": f"{equipment_id} repaired."}


TOOL_CLASS = ReagentForge

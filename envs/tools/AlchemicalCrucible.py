"""
The Alchemical Crucible — an alchemical transmutation workshop environment.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Helper: material lookup table
# ---------------------------------------------------------------------------

MATERIAL_TABLE: Dict[Tuple[int, int, int], dict] = {
    (2, 9, 4):  {"name": "Quicksilver",     "state": "liquid", "is_base": True},
    (8, 1, 6):  {"name": "Brimstone",        "state": "solid",  "is_base": True},
    (1, 2, 12): {"name": "Sea Salt",         "state": "solid",  "is_base": True},
    (4, 7, 4):  {"name": "Aqua Vitae",       "state": "liquid", "is_base": True},
    (3, 4, 8):  {"name": "Vinegar",          "state": "liquid", "is_base": True},
    (2, 3, 10): {"name": "Potash",           "state": "solid",  "is_base": True},
    (6, 4, 5):  {"name": "Vitriol",          "state": "liquid", "is_base": True},
    (9, 2, 4):  {"name": "Orpiment",         "state": "solid",  "is_base": True},
    (7, 6, 2):  {"name": "Cinnabar",         "state": "solid",  "is_base": True},
    (3, 5, 7):  {"name": "Sal Ammoniac",     "state": "solid",  "is_base": True},
    (1, 1, 13): {"name": "Calx",             "state": "solid",  "is_base": False},
    (4, 1, 10): {"name": "Fixed Brimstone",  "state": "solid",  "is_base": False},
    (7, 4, 4):  {"name": "Sulfurous Oil",    "state": "liquid", "is_base": False},
    (5, 5, 5):  {"name": "Philosopher's Wort", "state": "solid", "is_base": False},
    (2, 7, 6):  {"name": "Green Vitriol",    "state": "liquid", "is_base": False},
    (8, 3, 4):  {"name": "Red Orpiment",     "state": "solid",  "is_base": False},
    (5, 2, 8):  {"name": "Calcined Potash",  "state": "solid",  "is_base": False},
    (3, 8, 4):  {"name": "Spirit of Wine",   "state": "liquid", "is_base": False},
    (4, 5, 6):  {"name": "Aludel Salt",      "state": "solid",  "is_base": False},
    (6, 5, 4):  {"name": "Oil of Vitriol",   "state": "liquid", "is_base": False},
    (5, 7, 3):  {"name": "Essence of Mercury", "state": "liquid", "is_base": False},
    (1, 9, 5):  {"name": "Pure Quicksilver", "state": "liquid", "is_base": False},
    (10, 1, 4): {"name": "Pure Brimstone",   "state": "solid",  "is_base": False},
    (7, 3, 5):  {"name": "Martial Regulus",  "state": "solid",  "is_base": False},
    (8, 2, 5):  {"name": "Golden Sulfur",    "state": "solid",  "is_base": False},
    (4, 6, 5):  {"name": "Philosophical Mercury", "state": "liquid", "is_base": False},
    (2, 6, 7):  {"name": "Lunar Salt",       "state": "solid",  "is_base": False},
    (6, 2, 7):  {"name": "Fixed Vitriol",    "state": "solid",  "is_base": False},
    (3, 10, 2): {"name": "Volatile Spirit",  "state": "gas",    "is_base": False},
    (7, 5, 3):  {"name": "Oleum",            "state": "liquid", "is_base": False},
    (1, 7, 7):  {"name": "Mild Salt",        "state": "solid",  "is_base": False},
    (5, 3, 7):  {"name": "Alum",             "state": "solid",  "is_base": False},
    (9, 4, 2):  {"name": "Burning Essence",  "state": "gas",    "is_base": False},
    (4, 4, 7):  {"name": "Neutral Salt",     "state": "solid",  "is_base": False},
    (6, 7, 2):  {"name": "Fugitive Spirit",  "state": "gas",    "is_base": False},
    (3, 6, 6):  {"name": "Digestive Salt",   "state": "solid",  "is_base": False},
    (5, 8, 2):  {"name": "Aerial Essence",   "state": "gas",    "is_base": False},
}

# Build name -> (S, M, A) reverse lookup, including common aliases
_NAME_TO_TRIPLE: Dict[str, Tuple[int, int, int]] = {}
for triple, info in MATERIAL_TABLE.items():
    _NAME_TO_TRIPLE[info["name"]] = triple

# Common aliases that map to existing materials
_ALIASES: Dict[str, Tuple[int, int, int]] = {
    "mercury": (2, 9, 4),   # → Quicksilver
    "sulfur":  (8, 1, 6),   # → Brimstone
    "salt":    (1, 2, 12),  # → Sea Salt
}

# Default triples for common alchemical materials that may appear in seed worlds
# but are not in the canonical reference table.  These are assigned reasonable
# (S, M, A) values following the principle that S+M+A = 15.
_DEFAULT_MATERIAL_TRIPLES: Dict[str, Tuple[int, int, int]] = {
    "lead":       (2, 4, 9),
    "copper":     (6, 5, 4),
    "iron":       (6, 3, 6),
    "tin":        (4, 5, 6),
    "zinc":       (5, 5, 5),
    "charcoal":   (7, 2, 6),
    "water":      (2, 7, 6),
    "viridian_powder": (4, 4, 7),
    "novum-1":    (5, 5, 5),
}

def _register_default_material(name: str, triple: Tuple[int, int, int]):
    """Register a material into the lookup tables if not already present."""
    if name not in _NAME_TO_TRIPLE:
        _NAME_TO_TRIPLE[name] = triple
        MATERIAL_TABLE[triple] = {"name": name, "state": "solid", "is_base": True}


# Pre-register aliases and defaults
for name, triple in _ALIASES.items():
    _register_default_material(name, triple)
for name, triple in _DEFAULT_MATERIAL_TRIPLES.items():
    _register_default_material(name, triple)


# Starting store quantities – only used as the *default* when no seed is given.
# When a seed state provides its own stock, that overrides this entirely.
BASE_MATERIAL_NAMES = [
    info["name"] for info in MATERIAL_TABLE.values() if info["is_base"]
]

# Catalyst data
CATALYST_DATA = {
    "quicklime":    {"uses": 5,  "secondary": "salt"},
    "tartar":       {"uses": 3,  "secondary": "mercury"},
    "sal_ammoniac": {"uses": 4,  "secondary": "sulfur"},
}

# Temperature ordering
_TEMP_ORDER = ["cold", "cool", "warm", "hot", "scorching"]

# Qualitative hint table
def _qualitative_hint(s: int, m: int, a: int) -> str:
    """Return a qualitative hint based on dominant principle."""
    if s == 5 and m == 5 and a == 5:
        return "A perfect balance of all essences; glows with an inner light"
    if s > m and s > a:
        return "Burns readily with a bright flame; crackles when thrown on coals"
    if m > s and m > a:
        return "Flows like living quicksilver; evades the tongs; resists solidification"
    if a > s and a > m:
        return "Forms hard crystalline structures; feels heavy and stable"
    return "Seems poised between qualities; neither purely volatile nor purely fixed"


# ---------------------------------------------------------------------------
# Pydantic schema models
# ---------------------------------------------------------------------------

class MaterialInstance(BaseModel):
    """A specific quantity of a material, either in the crucible or workspace."""
    material_name: str = Field(..., description="Name of the material")
    quantity: float = Field(default=1.0, ge=0.1, le=10.0, description="Amount present")
    purity: float = Field(default=1.0, ge=0.0, le=1.0, description="Purity fraction; impurities increase residue")


class Crucible(BaseModel):
    """The central transmutation vessel."""
    temperature: str = Field(default="cool", description="Current thermal state: cold/cool/warm/hot/scorching")
    contents: List[MaterialInstance] = Field(default=[], description="Materials currently inside (max 3)")
    residue_level: int = Field(default=0, ge=0, le=100, description="Buildup from previous activations")
    activation_count: int = Field(default=0, ge=0, description="Activations since last clean")
    catalyst: Optional[str] = Field(default=None, description="Catalyst added and awaiting activation")


class IngredientStore(BaseModel):
    """Limited stock of starting materials."""
    stock: Dict[str, float] = Field(
        default_factory=lambda: {name: 10.0 for name in BASE_MATERIAL_NAMES},
        description="Material name -> remaining quantity"
    )


class CatalystDrawer(BaseModel):
    """Single-use reagents that modify reactions."""
    catalysts: Dict[str, int] = Field(
        default_factory=lambda: {
            "quicklime": 5,
            "tartar": 3,
            "sal_ammoniac": 4,
        },
        description="Catalyst name -> remaining uses"
    )


class Formula(BaseModel):
    """A discovered transmutation formula."""
    inputs: List[str] = Field(..., description="Names of input materials")
    temperature: str = Field(..., description="Crucible temperature")
    catalyst: Optional[str] = Field(default=None, description="Catalyst used (if any)")
    output: str = Field(..., description="Output material name")


class Catalog(BaseModel):
    """Records of discovered formulas and analyzed materials."""
    formulas: List[Formula] = Field(default=[], description="Discovered transmutation formulas")
    analyzed_materials: Dict[str, str] = Field(default={}, description="Material name -> qualitative notes")


class Workspace(BaseModel):
    """The assistant's workspace area."""
    inventory: List[MaterialInstance] = Field(default=[], description="Materials on hand (max 20)")
    notes: List[str] = Field(default=[], description="Free-text observations")


class AlchemicalCrucibleState(BaseModel):
    """Top-level state model for the Alchemical Crucible environment."""
    crucible: Crucible = Field(default=Crucible(), description="The central transmutation vessel")
    ingredient_store: IngredientStore = Field(default=IngredientStore(), description="Stock of starting materials")
    catalyst_drawer: CatalystDrawer = Field(default=CatalystDrawer(), description="Available catalysts")
    catalog: Catalog = Field(default=Catalog(), description="Discovered formulas and analyzed materials")
    workspace: Workspace = Field(default=Workspace(), description="Assistant's workspace")
    novel_counter: int = Field(default=0, ge=0, description="Counter for naming novel substances")


DATABASE_SCHEMA = [
    MaterialInstance, Crucible, IngredientStore, CatalystDrawer,
    Formula, Catalog, Workspace, AlchemicalCrucibleState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class AlchemicalCrucible:
    """An alchemical transmutation workshop environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = AlchemicalCrucibleState(**config)
        # After loading, ensure every material name present in the seed state
        # is registered in the lookup tables (with a default triple if unknown).
        self._register_seed_materials()

    # ---- helpers ----------------------------------------------------------

    def _register_seed_materials(self):
        """Register any material names from the seed state that are not yet in
        the lookup tables, assigning them a reasonable default triple."""
        seen: set = set()
        # Collect all material names from store, inventory, crucible, and catalog
        for name in self.config.ingredient_store.stock:
            if name not in _NAME_TO_TRIPLE:
                seen.add(name)
        for inst in self.config.workspace.inventory:
            if inst.material_name not in _NAME_TO_TRIPLE:
                seen.add(inst.material_name)
        for inst in self.config.crucible.contents:
            if inst.material_name not in _NAME_TO_TRIPLE:
                seen.add(inst.material_name)
        for name in self.config.catalog.analyzed_materials:
            if name not in _NAME_TO_TRIPLE:
                seen.add(name)

        # Assign default triples for unknown seed materials.
        # Use a deterministic hash of the name to generate principles that sum to 15.
        for name in seen:
            code = sum(ord(c) for c in name)
            s = (code % 9) + 1          # 1..9
            m = ((code // 9) % 9) + 1   # 1..9
            a = 15 - s - m
            if a < 1:
                a = 1
                # rebalance: give excess to the smallest of s,m
                excess = 15 - s - m - a
                if s <= m:
                    s += excess
                else:
                    m += excess
            elif a > 10:
                a = 10
                # rebalance: take excess from the largest of s,m
                excess = s + m + a - 15
                if s >= m:
                    s -= excess
                else:
                    m -= excess
            triple = (s, m, a)
            _NAME_TO_TRIPLE[name] = triple
            MATERIAL_TABLE[triple] = {"name": name, "state": "solid", "is_base": True}

    def _get_material_triple(self, name: str) -> Optional[Tuple[int, int, int]]:
        """Look up the (S, M, A) triple for a material name.
        Checks the static table, aliases, and any material registered from the seed."""
        return _NAME_TO_TRIPLE.get(name)

    def _material_exists_in_state(self, name: str) -> bool:
        """Return True if the material name appears anywhere in the current state."""
        if name in self.config.ingredient_store.stock:
            return True
        for inst in self.config.workspace.inventory:
            if inst.material_name == name:
                return True
        for inst in self.config.crucible.contents:
            if inst.material_name == name:
                return True
        if name in self.config.catalog.analyzed_materials:
            return True
        return False

    def _triple_to_name(self, s: int, m: int, a: int) -> str:
        """Return the material name for a triple, creating a novel substance if needed."""
        key = (s, m, a)
        if key in MATERIAL_TABLE:
            return MATERIAL_TABLE[key]["name"]
        # Check reverse lookup — may have been added from a previous novel creation
        for nm, tr in _NAME_TO_TRIPLE.items():
            if tr == key:
                return nm
        # Create a novel substance name
        self.config.novel_counter += 1
        name = f"Novel Substance {self.config.novel_counter}"
        MATERIAL_TABLE[key] = {"name": name, "state": "solid", "is_base": False}
        _NAME_TO_TRIPLE[name] = key
        return name

    def _redistribute_single(self, s: int, m: int, a: int, temp: str) -> Tuple[int, int, int]:
        """Apply single-material principle redistribution by temperature.
        Returns new (S, M, A).  Sum of three principles always stays 15.
        """
        if temp == "cold":
            if a > 1:
                a -= 1
                m += 1
        elif temp == "cool":
            if a > 1:
                a -= 1
                s += 1
        elif temp == "warm":
            if m > 1:
                m -= 1
                s += 1
        elif temp == "hot":
            if s > 1:
                s -= 1
                a += 1
        elif temp == "scorching":
            decrease = min(s - 1, 2)
            if decrease > 0:
                s -= decrease
                a += decrease
        # Ensure sum = 15
        total = s + m + a
        if total != 15:
            if total > 15:
                diff = total - 15
                max_val = max(s, m, a)
                if s == max_val and s - diff >= 1:
                    s -= diff
                elif m == max_val and m - diff >= 1:
                    m -= diff
                else:
                    a -= diff
            else:
                diff = 15 - total
                max_val = max(s, m, a)
                if s == max_val:
                    s += diff
                elif m == max_val:
                    m += diff
                else:
                    a += diff
        return s, m, a

    def _check_compatibility(self, s1: int, m1: int, a1: int,
                             s2: int, m2: int, a2: int,
                             has_catalyst: bool = False) -> bool:
        """Check if two materials are compatible for fusion."""
        threshold = 5 if has_catalyst else 3
        s_ratio = max(s1 / s2, s2 / s1) if s1 > 0 and s2 > 0 else float('inf')
        m_ratio = max(m1 / m2, m2 / m1) if m1 > 0 and m2 > 0 else float('inf')
        return s_ratio <= threshold and m_ratio <= threshold

    def _average_principles(self, principles: List[Tuple[int, int, int]],
                            catalyst: Optional[str] = None) -> Tuple[int, int, int]:
        """Compute rounded average of multiple principle triples.
        Applies catalyst secondary effect afterwards.
        Adjusts so sum == 15, clamping each to 1..10.
        """
        n = len(principles)
        s_total = sum(p[0] for p in principles)
        m_total = sum(p[1] for p in principles)
        a_total = sum(p[2] for p in principles)

        s = round(s_total / n)
        m = round(m_total / n)
        a = round(a_total / n)

        # Apply catalyst secondary effect
        if catalyst == "quicklime":
            a += 1
        elif catalyst == "tartar":
            m += 1
        elif catalyst == "sal_ammoniac":
            s += 1

        # Clamp to 1-10
        s = max(1, min(10, s))
        m = max(1, min(10, m))
        a = max(1, min(10, a))

        # Adjust to sum to 15
        total = s + m + a
        if total != 15:
            diff = 15 - total
            if diff > 0:
                candidates = [(s, "s"), (m, "m"), (a, "a")]
                candidates.sort(key=lambda x: x[0])
                for i in range(diff):
                    idx = i % 3
                    name = candidates[idx][1]
                    if name == "s" and s < 10:
                        s += 1
                    elif name == "m" and m < 10:
                        m += 1
                    elif name == "a" and a < 10:
                        a += 1
            else:
                diff = -diff
                candidates = [(s, "s"), (m, "m"), (a, "a")]
                candidates.sort(key=lambda x: -x[0])
                for i in range(diff):
                    idx = i % 3
                    name = candidates[idx][1]
                    if name == "s" and s > 1:
                        s -= 1
                    elif name == "m" and m > 1:
                        m -= 1
                    elif name == "a" and a > 1:
                        a -= 1

        s = max(1, min(10, s))
        m = max(1, min(10, m))
        a = max(1, min(10, a))

        return s, m, a

    def _find_in_inventory(self, material_name: str) -> Optional[int]:
        """Find index of a material in workspace inventory by name."""
        for i, inst in enumerate(self.config.workspace.inventory):
            if inst.material_name == material_name:
                return i
        return None

    def _remove_material_from_source(self, material_name: str, quantity: float) -> Tuple[bool, float]:
        """Remove material from workspace inventory or ingredient store.
        Returns (success, purity_of_removed_material).
        """
        idx = self._find_in_inventory(material_name)
        if idx is not None:
            inst = self.config.workspace.inventory[idx]
            if inst.quantity >= quantity:
                inst.quantity -= quantity
                purity = inst.purity
                if inst.quantity < 0.01:
                    self.config.workspace.inventory.pop(idx)
                return True, purity
        if material_name in self.config.ingredient_store.stock:
            avail = self.config.ingredient_store.stock[material_name]
            if avail >= quantity:
                self.config.ingredient_store.stock[material_name] -= quantity
                return True, 1.0
        return False, 0.0

    def _add_to_workspace(self, material_name: str, quantity: float, purity: float = 1.0):
        """Add a material instance to workspace inventory."""
        for inst in self.config.workspace.inventory:
            if inst.material_name == material_name:
                total_q = inst.quantity + quantity
                inst.purity = (inst.purity * inst.quantity + purity * quantity) / total_q
                inst.quantity = total_q
                return
        if len(self.config.workspace.inventory) < 20:
            self.config.workspace.inventory.append(
                MaterialInstance(material_name=material_name, quantity=quantity, purity=purity)
            )

    def _add_to_crucible_internal(self, material_name: str, quantity: float, purity: float = 1.0):
        """Add a material instance to the crucible."""
        for inst in self.config.crucible.contents:
            if inst.material_name == material_name:
                total_q = inst.quantity + quantity
                inst.purity = (inst.purity * inst.quantity + purity * quantity) / total_q
                inst.quantity = total_q
                return
        if len(self.config.crucible.contents) < 3:
            self.config.crucible.contents.append(
                MaterialInstance(material_name=material_name, quantity=quantity, purity=purity)
            )

    def _increment_residue(self, amount: int):
        """Increment residue level by amount (1-3)."""
        self.config.crucible.residue_level = min(100, self.config.crucible.residue_level + amount)

    def _apply_residue_effects(self, purity: float) -> float:
        """Apply residue-based purity degradation to a product.
        Uses deterministic checks based on activation count and residue level.
        """
        residue = self.config.crucible.residue_level
        if residue > 80:
            purity *= 0.5
            if (self.config.crucible.activation_count * 7 + residue) % 10 == 0:
                purity *= 0.01
        elif residue > 50:
            if (self.config.crucible.activation_count * 3 + residue) % 5 == 0:
                purity *= 0.75
        return purity

    def _record_formula(self, inputs: List[str], temperature: str,
                        catalyst: Optional[str], output: str):
        """Record a discovered formula in the catalog (if not already present)."""
        for f in self.config.catalog.formulas:
            if (f.inputs == inputs and f.temperature == temperature
                    and f.catalyst == catalyst and f.output == output):
                return
        self.config.catalog.formulas.append(
            Formula(inputs=inputs, temperature=temperature, catalyst=catalyst, output=output)
        )

    def _get_material_state(self, triple: Tuple[int, int, int]) -> str:
        """Get the physical state for a triple."""
        key = triple
        if key in MATERIAL_TABLE:
            return MATERIAL_TABLE[key]["state"]
        return "solid"

    # ---- tools ------------------------------------------------------------

    @tool
    def inspect_crucible(self) -> dict:
        """Returns the Crucible's current state — temperature, contents, residue, activation count.

        Returns:
            A dictionary with temperature, contents (list of dicts with name, quantity, purity, state),
            residue_level, and activation_count.
        """
        contents_info = []
        for inst in self.config.crucible.contents:
            triple = self._get_material_triple(inst.material_name)
            state = self._get_material_state(triple) if triple else "solid"
            contents_info.append({
                "name": inst.material_name,
                "quantity": inst.quantity,
                "purity": inst.purity,
                "state": state,
            })
        result = {
            "temperature": self.config.crucible.temperature,
            "contents": contents_info,
            "residue_level": self.config.crucible.residue_level,
            "activation_count": self.config.crucible.activation_count,
        }
        if self.config.crucible.catalyst:
            result["catalyst_present"] = self.config.crucible.catalyst
        return result

    @tool
    def inspect_material(self, material_name: str) -> dict:
        """Inspect a known material to learn its visible properties and qualitative hints.

        Args:
            material_name: Name of the material to inspect.

        Returns:
            A dict with name, state, description/qualitative hint, or 'unknown substance'.
        """
        if not self._material_exists_in_state(material_name):
            triple = self._get_material_triple(material_name)
            if triple is None:
                return {"result": f"Unknown substance: {material_name}"}
        # Material is known either from state or from the hardcoded table
        triple = self._get_material_triple(material_name)
        if triple is None:
            # Material exists in state but somehow has no triple (shouldn't happen after seed registration)
            return {
                "name": material_name,
                "state": "solid",
                "description": "An unfamiliar substance of unknown composition.",
            }

        s, m, a = triple
        state = self._get_material_state(triple)
        hint = _qualitative_hint(s, m, a)

        if material_name not in self.config.catalog.analyzed_materials:
            self.config.catalog.analyzed_materials[material_name] = hint

        return {
            "name": material_name,
            "state": state,
            "description": hint,
        }

    @tool
    def add_to_crucible(self, material_name: str, quantity: float = 1.0) -> dict:
        """Transfer material from workspace inventory (or ingredient store) into the Crucible.

        Args:
            material_name: Name of the material to add.
            quantity: Amount to transfer (0.1–10.0). Default 1.0.

        Returns:
            Confirmation message with new crucible contents.
        """
        # Check crucible capacity
        current_count = len(self.config.crucible.contents)
        already_present = any(
            inst.material_name == material_name for inst in self.config.crucible.contents
        )
        if not already_present and current_count >= 3:
            return {"error": "The crucible already holds 3 distinct materials; cannot add more."}

        # Validate the material exists in workspace inventory or ingredient store
        # (no hardcoded-table check needed — any name appearing in the state is valid)
        in_inventory = any(
            inst.material_name == material_name for inst in self.config.workspace.inventory
        )
        in_store = material_name in self.config.ingredient_store.stock

        if not in_inventory and not in_store:
            return {"error": f"Unknown material: {material_name}"}

        # Try to remove from workspace first, then store
        success, purity = self._remove_material_from_source(material_name, quantity)
        if not success:
            avail_inv = 0.0
            idx = self._find_in_inventory(material_name)
            if idx is not None:
                avail_inv = self.config.workspace.inventory[idx].quantity
            avail_store = self.config.ingredient_store.stock.get(material_name, 0.0)
            return {
                "error": f"Insufficient {material_name}. Available: {avail_inv:.1f} in inventory, "
                         f"{avail_store:.1f} in store."
            }

        self._add_to_crucible_internal(material_name, quantity, purity)

        return {
            "result": f"Added {quantity} of {material_name} to the crucible.",
            "contents": [
                {"name": inst.material_name, "quantity": inst.quantity}
                for inst in self.config.crucible.contents
            ],
        }

    @tool
    def remove_from_crucible(self, material_name: str, quantity: float = 1.0) -> dict:
        """Remove material from the Crucible and add it to workspace inventory.

        Args:
            material_name: Name of the material to remove.
            quantity: Amount to transfer (0.1–10.0). Default 1.0.

        Returns:
            Confirmation message.
        """
        idx = None
        for i, inst in enumerate(self.config.crucible.contents):
            if inst.material_name == material_name:
                idx = i
                break

        if idx is None:
            return {"error": f"{material_name} is not in the crucible."}

        inst = self.config.crucible.contents[idx]
        if inst.quantity < quantity:
            return {
                "error": f"Insufficient {material_name} in crucible. "
                         f"Available: {inst.quantity:.1f}"
            }

        inst.quantity -= quantity
        removed_purity = inst.purity
        if inst.quantity < 0.01:
            self.config.crucible.contents.pop(idx)

        self._add_to_workspace(material_name, quantity, removed_purity)

        return {
            "result": f"Removed {quantity} of {material_name} from the crucible.",
        }

    @tool
    def heat(self) -> dict:
        """Increase Crucible temperature by one step.

        Returns:
            New temperature reading.
        """
        current = self.config.crucible.temperature
        try:
            idx = _TEMP_ORDER.index(current)
        except ValueError:
            return {"error": f"Unknown temperature '{current}'."}
        if idx >= len(_TEMP_ORDER) - 1:
            return {"error": "The flames cannot burn any hotter."}
        new_temp = _TEMP_ORDER[idx + 1]
        self.config.crucible.temperature = new_temp
        return {"result": f"The crucible is now {new_temp}."}

    @tool
    def cool(self) -> dict:
        """Decrease Crucible temperature by one step.

        Returns:
            New temperature reading.
        """
        current = self.config.crucible.temperature
        try:
            idx = _TEMP_ORDER.index(current)
        except ValueError:
            return {"error": f"Unknown temperature '{current}'."}
        if idx <= 0:
            return {"error": "The crucible is already ice-cold."}
        new_temp = _TEMP_ORDER[idx - 1]
        self.config.crucible.temperature = new_temp
        return {"result": f"The crucible is now {new_temp}."}

    @tool
    def activate(self) -> dict:
        """Trigger transmutation based on Crucible contents and temperature.

        The core operation. Behavior depends on how many materials are in the crucible,
        their compatibility, the temperature, and any catalyst present.

        Returns:
            A narrative description of what happened and the new crucible contents.
        """
        crucible = self.config.crucible
        contents = crucible.contents
        temp = crucible.temperature
        catalyst = crucible.catalyst

        if not contents:
            return {"error": "The crucible is empty; there is nothing to transmute."}

        # Increment activation count
        crucible.activation_count += 1

        has_catalyst = catalyst is not None
        used_catalyst = catalyst
        crucible.catalyst = None

        num_materials = len(contents)

        # Gather triples, skipping any material whose triple is unknown.
        # If ALL materials have unknown triples, return an error instead of crashing.
        known_triples: List[Tuple[int, int, int]] = []
        known_quantities: List[float] = []
        known_purities: List[float] = []
        unknown_names: List[str] = []

        for inst in contents:
            triple = self._get_material_triple(inst.material_name)
            if triple is not None:
                known_triples.append(triple)
                known_quantities.append(inst.quantity)
                known_purities.append(inst.purity)
            else:
                unknown_names.append(inst.material_name)

        if len(known_triples) == 0:
            return {
                "error": "The crucible contains unknown substances whose composition cannot be "
                         "determined. Transmutation is not possible."
            }

        # Work with the known materials; any unknown ones are treated as inert / ejected.
        triples = known_triples
        quantities = known_quantities
        purities = known_purities
        effective_num = len(triples)

        result_description = ""
        new_product_name = None
        new_product_quantity = 0.0
        new_product_purity = 1.0
        kept_materials: List[Tuple[str, float, float]] = []
        residue_amount = 1

        if effective_num == 1:
            # Single known material: principle redistribution
            s, m, a = triples[0]
            new_s, new_m, new_a = self._redistribute_single(s, m, a, temp)
            new_product_name = self._triple_to_name(new_s, new_m, new_a)
            new_product_quantity = quantities[0]
            new_product_purity = purities[0]
            residue_amount = 1

            if (new_s, new_m, new_a) == triples[0]:
                result_description = "The contents shimmer briefly but nothing changes."
            else:
                result_description = "The contents shimmer and change."
                self._record_formula(
                    [contents[0].material_name], temp, used_catalyst, new_product_name
                )

        elif effective_num == 2:
            # Two known materials: attempt combination
            s1, m1, a1 = triples[0]
            s2, m2, a2 = triples[1]
            q1, q2 = quantities[0], quantities[1]
            p1, p2 = purities[0], purities[1]

            if self._check_compatibility(s1, m1, a1, s2, m2, a2, has_catalyst):
                new_s, new_m, new_a = self._average_principles(triples, used_catalyst)
                new_product_name = self._triple_to_name(new_s, new_m, new_a)
                new_product_quantity = min(q1, q2)
                new_product_purity = (p1 * q1 + p2 * q2) / (q1 + q2)
                residue_amount = 2
                result_description = f"The materials fuse together into {new_product_name}."
                self._record_formula(
                    [contents[0].material_name, contents[1].material_name],
                    temp, used_catalyst, new_product_name
                )
            else:
                # Incompatible — the one with lower Salt is ejected
                if a1 < a2:
                    ejected = contents[0].material_name
                    survivor_name = contents[1].material_name
                    survivor_s, survivor_m, survivor_a = s2, m2, a2
                    survivor_qty = q2
                    survivor_purity = p2
                elif a2 < a1:
                    ejected = contents[1].material_name
                    survivor_name = contents[0].material_name
                    survivor_s, survivor_m, survivor_a = s1, m1, a1
                    survivor_qty = q1
                    survivor_purity = p1
                else:
                    ejected = contents[0].material_name
                    survivor_name = contents[1].material_name
                    survivor_s, survivor_m, survivor_a = s2, m2, a2
                    survivor_qty = q2
                    survivor_purity = p2

                if has_catalyst:
                    residue_amount = 3
                    kept_materials = [(inst.material_name, inst.quantity, inst.purity)
                                      for inst in contents]
                    result_description = (
                        f"The materials refuse to combine, but the {used_catalyst} stabilizes the "
                        f"reaction, preventing any loss. The materials remain in the crucible "
                        f"unchanged."
                    )
                    new_product_name = None
                else:
                    residue_amount = 3
                    new_product_name = survivor_name
                    new_product_quantity = survivor_qty
                    new_product_purity = survivor_purity
                    result_description = (
                        f"The materials refuse to combine; {ejected} is ejected from the crucible "
                        f"and lost."
                    )

        elif effective_num >= 3:
            # Three or more known materials – take first 3
            triples = triples[:3]
            quantities = quantities[:3]
            purities = purities[:3]
            names_used = [inst.material_name for inst in contents[:3]]

            if temp in ("hot", "scorching"):
                new_s, new_m, new_a = self._average_principles(triples, used_catalyst)
                new_product_name = self._triple_to_name(new_s, new_m, new_a)
                new_product_quantity = min(quantities)
                total_q = sum(quantities)
                new_product_purity = sum(p * q for p, q in zip(purities, quantities)) / total_q
                residue_amount = 2
                result_description = (
                    f"The three materials fuse together into a single substance: "
                    f"{new_product_name}."
                )
                self._record_formula(names_used, temp, used_catalyst, new_product_name)
            else:
                best_pair = None
                best_compat = -1.0
                for i in range(min(3, len(triples))):
                    for j in range(i + 1, min(3, len(triples))):
                        s1, m1, a1 = triples[i]
                        s2, m2, a2 = triples[j]
                        compat = self._check_compatibility(s1, m1, a1, s2, m2, a2, has_catalyst)
                        if compat:
                            s_ratio = max(s1 / s2, s2 / s1) if s1 > 0 and s2 > 0 else 999.0
                            m_ratio = max(m1 / m2, m2 / m1) if m1 > 0 and m2 > 0 else 999.0
                            compat_score = -(s_ratio + m_ratio)
                            if best_pair is None or compat_score > best_compat:
                                best_compat = compat_score
                                best_pair = (i, j)

                if best_pair is not None:
                    i, j = best_pair
                    ejected_idx = 3 - i - j

                    new_s, new_m, new_a = self._average_principles(
                        [triples[i], triples[j]], used_catalyst
                    )
                    pair_product = self._triple_to_name(new_s, new_m, new_a)
                    pair_qty = min(quantities[i], quantities[j])
                    pair_purity = (purities[i] * quantities[i] + purities[j] * quantities[j]) / \
                                  (quantities[i] + quantities[j])

                    ejected_name = contents[ejected_idx].material_name if ejected_idx < len(contents) else "an unknown substance"
                    residue_amount = 3
                    new_product_name = pair_product
                    new_product_quantity = pair_qty
                    new_product_purity = pair_purity
                    result_description = (
                        f"Only two of the three materials react, forming {pair_product}. "
                        f"{ejected_name} is ejected from the crucible and lost."
                    )
                    self._record_formula(
                        [contents[i].material_name, contents[j].material_name],
                        temp, used_catalyst, pair_product
                    )
                else:
                    if has_catalyst:
                        residue_amount = 3
                        kept_materials = [(inst.material_name, inst.quantity, inst.purity)
                                          for inst in contents[:3]]
                        result_description = (
                            f"None of the materials are compatible, but the {used_catalyst} "
                            f"stabilizes them. All materials remain in the crucible unchanged."
                        )
                        new_product_name = None
                    else:
                        residue_amount = 3
                        result_description = (
                            "None of the materials are compatible; all three are ejected and lost."
                        )
                        new_product_name = None

        # Apply residue increment
        self._increment_residue(residue_amount)

        if new_product_name is not None:
            new_product_purity = self._apply_residue_effects(new_product_purity)

        # Replace crucible contents
        crucible.contents.clear()

        if len(kept_materials) > 0:
            for mat_name, qty, pur in kept_materials:
                crucible.contents.append(
                    MaterialInstance(material_name=mat_name, quantity=qty, purity=pur)
                )
        elif new_product_name is not None:
            crucible.contents.append(
                MaterialInstance(
                    material_name=new_product_name,
                    quantity=new_product_quantity,
                    purity=new_product_purity,
                )
            )

        return {
            "result": result_description,
            "contents": [
                {"name": inst.material_name, "quantity": inst.quantity, "purity": inst.purity}
                for inst in crucible.contents
            ],
        }

    @tool
    def retrieve(self) -> dict:
        """Extract all contents from the Crucible and transfer them to workspace inventory.

        Returns:
            List of materials retrieved (names, quantities, purity).
        """
        if not self.config.crucible.contents:
            return {"error": "The crucible is empty; there is nothing to retrieve."}

        retrieved = []
        for inst in list(self.config.crucible.contents):
            self._add_to_workspace(inst.material_name, inst.quantity, inst.purity)
            retrieved.append({
                "name": inst.material_name,
                "quantity": inst.quantity,
                "purity": inst.purity,
            })

        self.config.crucible.contents.clear()

        return {"result": "Retrieved contents from crucible.", "materials": retrieved}

    @tool
    def consult_catalog(self) -> dict:
        """Return the Catalog: discovered formulas and analyzed materials.

        Returns:
            Dictionary with formulas, analyzed_materials, and unique_substance_count.
        """
        formulas_list = []
        for f in self.config.catalog.formulas:
            formulas_list.append({
                "inputs": list(f.inputs),
                "temperature": f.temperature,
                "catalyst": f.catalyst,
                "output": f.output,
            })

        unique_count = len(set(
            f.output for f in self.config.catalog.formulas
        ))

        return {
            "formulas": formulas_list,
            "analyzed_materials": dict(self.config.catalog.analyzed_materials),
            "unique_substances_discovered": unique_count,
        }

    @tool
    def add_catalyst(self, catalyst_name: str, quantity: int = 1) -> dict:
        """Add a catalyst from the Catalyst Drawer into the Crucible.

        Args:
            catalyst_name: One of: quicklime, tartar, sal_ammoniac.
            quantity: Number of catalyst uses to consume (default 1).

        Returns:
            Confirmation message.
        """
        if catalyst_name not in CATALYST_DATA:
            return {"error": f"Unknown catalyst: {catalyst_name}. "
                             f"Choose from: quicklime, tartar, sal_ammoniac."}

        remaining = self.config.catalyst_drawer.catalysts.get(catalyst_name, 0)
        if remaining < quantity:
            return {"error": f"Insufficient {catalyst_name}. Only {remaining} use(s) remaining."}

        if len(self.config.crucible.contents) >= 3:
            return {"error": "The crucible already holds 3 distinct materials; "
                             "cannot add a catalyst."}

        self.config.catalyst_drawer.catalysts[catalyst_name] -= quantity
        self.config.crucible.catalyst = catalyst_name

        return {
            "result": f"Added {catalyst_name} to the crucible. "
                      f"It will be consumed on the next activation.",
        }

    @tool
    def clean_crucible(self) -> dict:
        """Remove ALL contents from the Crucible, discard them, and reset residue/activation count.

        Returns:
            Confirmation message.
        """
        self.config.crucible.contents.clear()
        self.config.crucible.residue_level = 0
        self.config.crucible.activation_count = 0
        self.config.crucible.catalyst = None
        return {"result": "The crucible is now clean and empty."}

    @tool
    def take_from_store(self, material_name: str, quantity: float = 1.0) -> dict:
        """Move material from the Ingredient Store to the workspace inventory.

        Args:
            material_name: Name of a base material in the store.
            quantity: Amount to take (0.1–10.0). Default 1.0.

        Returns:
            Confirmation message.
        """
        if material_name not in self.config.ingredient_store.stock:
            return {"error": f"'{material_name}' is not available in the ingredient store."}

        available = self.config.ingredient_store.stock[material_name]
        if available < quantity:
            return {
                "error": f"Insufficient {material_name} in store. "
                         f"Only {available:.1f} units remaining."
            }

        self.config.ingredient_store.stock[material_name] -= quantity
        self._add_to_workspace(material_name, quantity)

        return {
            "result": f"Took {quantity} of {material_name} from the store.",
        }

    @tool
    def record_note(self, note_text: str) -> dict:
        """Append a free-text note to the workspace notes list.

        Args:
            note_text: Text to record as a note.

        Returns:
            Confirmation message.
        """
        self.config.workspace.notes.append(note_text)
        return {"result": "Note recorded."}

    @tool
    def get_workspace_status(self) -> dict:
        """Return the workspace state: inventory contents and notes.

        Returns:
            Dictionary with inventory (list of materials) and notes (list of strings).
        """
        return {
            "inventory": [
                {
                    "name": inst.material_name,
                    "quantity": inst.quantity,
                    "purity": inst.purity,
                }
                for inst in self.config.workspace.inventory
            ],
            "notes": list(self.config.workspace.notes),
        }


TOOL_CLASS = AlchemicalCrucible

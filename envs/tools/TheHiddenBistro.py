"""
The Hidden Bistro — A restaurant management simulation environment.
Single module: Pydantic v2 state schema + environment class with all tools.
"""
from __future__ import annotations

import random
from typing import Any, Dict, List, Optional, Tuple, Union

from pydantic import BaseModel, Field
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference Data — ingredient catalog, recipes, suppliers, cost constants
# ---------------------------------------------------------------------------

# Decay rates per day (derived from FDA/USDA cold storage charts)
INGREDIENT_DECAY_RATES: Dict[str, float] = {
    # freezer
    "chicken_breast": 0.5,
    "salmon_fillet": 0.5,
    "beef_steak": 0.5,
    "shrimp": 0.8,
    # fridge
    "milk": 5.0,
    "cream": 4.0,
    "butter": 2.0,
    "eggs": 1.5,
    "fresh_herbs": 8.0,
    "lettuce": 6.0,
    "tomatoes": 4.0,
    "mushrooms": 5.0,
    "lemons": 3.0,
    # pantry
    "garlic": 2.0,
    "onions": 2.0,
    "flour": 0.3,
    "sugar": 0.3,
    "cocoa": 0.5,
    "olive_oil": 1.0,
    "rice": 0.3,
    "pasta": 1.0,
    "salt": 0.1,
    "pepper": 0.1,
}

INGREDIENT_STORAGE: Dict[str, str] = {
    "chicken_breast": "freezer",
    "salmon_fillet": "freezer",
    "beef_steak": "freezer",
    "shrimp": "freezer",
    "milk": "fridge",
    "cream": "fridge",
    "butter": "fridge",
    "eggs": "fridge",
    "fresh_herbs": "fridge",
    "lettuce": "fridge",
    "tomatoes": "fridge",
    "mushrooms": "fridge",
    "lemons": "fridge",
    "garlic": "pantry",
    "onions": "pantry",
    "flour": "pantry",
    "sugar": "pantry",
    "cocoa": "pantry",
    "olive_oil": "pantry",
    "rice": "pantry",
    "pasta": "pantry",
    "salt": "pantry",
    "pepper": "pantry",
}

# Recipe catalog
# Dishes: (name, ingredients_list, base_prep_time, expected_price, popularity, elasticity)
DISH_RECIPES: Dict[str, Dict] = {
    "herb_crusted_chicken": {
        "ingredients": [
            {"ingredient_name": "chicken_breast", "quantity": 1.0},
            {"ingredient_name": "fresh_herbs", "quantity": 0.5},
            {"ingredient_name": "butter", "quantity": 0.5},
            {"ingredient_name": "garlic", "quantity": 0.2},
        ],
        "base_prep_time": 25,
        "expected_price": 18.00,
        "popularity": 75,
        "elasticity": -1.2,
    },
    "lemon_herb_salmon": {
        "ingredients": [
            {"ingredient_name": "salmon_fillet", "quantity": 1.0},
            {"ingredient_name": "lemons", "quantity": 1.0},
            {"ingredient_name": "fresh_herbs", "quantity": 0.3},
            {"ingredient_name": "olive_oil", "quantity": 0.2},
        ],
        "base_prep_time": 20,
        "expected_price": 22.00,
        "popularity": 60,
        "elasticity": -1.5,
    },
    "classic_steak": {
        "ingredients": [
            {"ingredient_name": "beef_steak", "quantity": 1.0},
            {"ingredient_name": "butter", "quantity": 0.3},
            {"ingredient_name": "tomatoes", "quantity": 0.5},
            {"ingredient_name": "eggs", "quantity": 1.0},
        ],
        "base_prep_time": 18,
        "expected_price": 28.00,
        "popularity": 80,
        "elasticity": -1.8,
    },
    "garlic_shrimp": {
        "ingredients": [
            {"ingredient_name": "shrimp", "quantity": 1.0},
            {"ingredient_name": "garlic", "quantity": 0.3},
            {"ingredient_name": "olive_oil", "quantity": 0.2},
        ],
        "base_prep_time": 12,
        "expected_price": 20.00,
        "popularity": 65,
        "elasticity": -1.3,
    },
    "creamy_mushroom_soup": {
        "ingredients": [
            {"ingredient_name": "mushrooms", "quantity": 2.0},
            {"ingredient_name": "cream", "quantity": 1.0},
            {"ingredient_name": "milk", "quantity": 0.5},
            {"ingredient_name": "onions", "quantity": 0.5},
        ],
        "base_prep_time": 15,
        "expected_price": 10.00,
        "popularity": 55,
        "elasticity": -0.8,
    },
    "garden_salad": {
        "ingredients": [
            {"ingredient_name": "lettuce", "quantity": 1.0},
            {"ingredient_name": "tomatoes", "quantity": 1.0},
            {"ingredient_name": "olive_oil", "quantity": 0.1},
        ],
        "base_prep_time": 8,
        "expected_price": 8.00,
        "popularity": 70,
        "elasticity": -0.6,
    },
    "chocolate_cake": {
        "ingredients": [
            {"ingredient_name": "flour", "quantity": 0.5},
            {"ingredient_name": "sugar", "quantity": 0.5},
            {"ingredient_name": "cocoa", "quantity": 0.3},
            {"ingredient_name": "eggs", "quantity": 2.0},
            {"ingredient_name": "butter", "quantity": 0.5},
            {"ingredient_name": "milk", "quantity": 0.3},
        ],
        "base_prep_time": 30,
        "expected_price": 8.00,
        "popularity": 40,
        "elasticity": -0.5,
    },
}

# Supplier data
SUPPLIER_DATA: Dict[str, Dict] = {
    "FreshFields": {
        "offered_ingredients": [
            "chicken_breast", "salmon_fillet", "beef_steak", "shrimp",
            "milk", "cream", "butter", "eggs", "fresh_herbs",
            "lettuce", "tomatoes", "mushrooms", "lemons",
            "garlic", "onions", "olive_oil",
        ],
        "base_price_multiplier": 1.0,
        "reliability": 90,
        "quality_multiplier": 0.95,
        "delivery_delay": 1,
    },
    "BulkGoods": {
        "offered_ingredients": [
            "flour", "sugar", "cocoa", "rice", "pasta", "olive_oil",
            "onions", "garlic", "lemons",
        ],
        "base_price_multiplier": 0.7,
        "reliability": 65,
        "quality_multiplier": 0.70,
        "delivery_delay": 2,
    },
    "PrimeCuts": {
        "offered_ingredients": [
            "chicken_breast", "beef_steak", "salmon_fillet", "shrimp",
            "butter", "cream", "eggs",
        ],
        "base_price_multiplier": 1.4,
        "reliability": 98,
        "quality_multiplier": 1.0,
        "delivery_delay": 0,
    },
    "GreenLeaf": {
        "offered_ingredients": [
            "lettuce", "tomatoes", "mushrooms", "fresh_herbs",
            "lemons", "garlic", "onions",
        ],
        "base_price_multiplier": 0.85,
        "reliability": 80,
        "quality_multiplier": 0.85,
        "delivery_delay": 1,
    },
}

# Base market prices (before supplier multiplier, seasonal fluctuation, shocks)
BASE_MARKET_PRICES: Dict[str, float] = {
    "chicken_breast": 4.50,
    "salmon_fillet": 7.00,
    "beef_steak": 9.00,
    "shrimp": 8.00,
    "milk": 2.00,
    "cream": 3.00,
    "butter": 2.50,
    "eggs": 3.00,
    "fresh_herbs": 2.00,
    "lettuce": 1.50,
    "tomatoes": 2.00,
    "mushrooms": 3.00,
    "lemons": 1.50,
    "garlic": 1.50,
    "onions": 1.00,
    "flour": 1.00,
    "sugar": 1.00,
    "cocoa": 3.00,
    "olive_oil": 5.00,
    "rice": 1.50,
    "pasta": 1.50,
    "salt": 0.50,
    "pepper": 0.50,
}

# Seasonal price multipliers (by month, approximated by day of year)
# Winter (days 0-59, 335-365): certain produce more expensive
# We'll cycle by day number modulo 365
SEASONAL_FACTORS: Dict[str, List[float]] = {
    # Ingredient -> [multiplier for each "month" (30-day blocks)]
    "tomatoes": [1.3, 1.3, 1.2, 1.0, 0.8, 0.8, 0.8, 0.8, 0.9, 1.0, 1.1, 1.3],
    "lettuce": [1.3, 1.3, 1.1, 0.9, 0.8, 0.8, 0.8, 0.8, 0.9, 1.0, 1.1, 1.3],
    "fresh_herbs": [1.2, 1.2, 1.1, 1.0, 0.9, 0.8, 0.8, 0.8, 0.9, 1.0, 1.1, 1.2],
    "lemons": [1.2, 1.2, 1.1, 1.0, 0.9, 0.9, 0.9, 0.9, 1.0, 1.0, 1.1, 1.2],
    "garlic": [1.1, 1.1, 1.0, 1.0, 0.9, 0.9, 0.9, 0.9, 1.0, 1.0, 1.1, 1.1],
    "onions": [1.1, 1.1, 1.0, 1.0, 0.9, 0.9, 0.9, 0.9, 1.0, 1.0, 1.1, 1.1],
    "mushrooms": [1.1, 1.1, 1.0, 1.0, 1.0, 0.9, 0.9, 0.9, 1.0, 1.0, 1.1, 1.1],
}

# ---------------------------------------------------------------------------
# Pydantic v2 Models
# ---------------------------------------------------------------------------

class IngredientInStorage(BaseModel):
    """An ingredient currently in the bistro's storage."""
    name: str = Field(..., description="Ingredient name e.g. 'chicken_breast'")
    quantity: float = Field(default=0.0, ge=0, description="Units in stock")
    freshness: float = Field(default=100.0, ge=0, le=100, description="Numeric freshness 0-100")
    storage_location: str = Field(..., pattern="^(fridge|freezer|pantry)$", description="Storage area")
    days_in_storage: int = Field(default=0, ge=0, description="Days since delivery (hidden)")
    decay_rate: float = Field(default=1.0, ge=0.1, le=15.0, description="Freshness lost per day (hidden)")


class DishOnMenu(BaseModel):
    """A dish available on the menu."""
    name: str = Field(..., description="Dish name")
    price: float = Field(default=15.0, ge=1.0, le=100.0, description="Current selling price")
    ingredients: List[Dict[str, Any]] = Field(default_factory=list, description="Recipe ingredients list")
    times_ordered: int = Field(default=0, ge=0, description="Running count of orders")
    base_prep_time: int = Field(default=15, ge=1, description="Minutes to prepare (hidden)")
    popularity: float = Field(default=50.0, ge=0, le=100, description="Base popularity weight (hidden)")
    elasticity: float = Field(default=-1.0, le=0, description="Price elasticity of demand (hidden)")
    expected_price: float = Field(default=15.0, ge=1.0, description="Hidden expected price baseline (hidden)")


class StaffMember(BaseModel):
    """A bistro employee."""
    name: str = Field(..., description="Staff member name")
    role: str = Field(..., pattern="^(chef|waiter|cleaner)$", description="Role: chef, waiter, or cleaner")
    visible_skill: int = Field(default=3, ge=1, le=10, description="Displayed skill level 1-10")
    actual_skill: int = Field(default=3, ge=1, le=10, description="True skill level (hidden)")
    morale: float = Field(default=70.0, ge=0, le=100, description="Staff morale 0-100 (hidden)")
    skill_ceiling: int = Field(default=7, ge=5, le=9, description="Max actual_skill (hidden)")
    shifts_worked: int = Field(default=0, ge=0, description="Consecutive shifts worked")
    wage: float = Field(default=80.0, ge=0, description="Daily wage cost")
    is_on_shift: bool = Field(default=False, description="Assigned to today's service")


class SupplierState(BaseModel):
    """A supplier's current state."""
    name: str = Field(..., description="Supplier name")
    offered_ingredients: List[str] = Field(default_factory=list, description="Ingredients this supplier sells")
    base_prices: Dict[str, float] = Field(default_factory=dict, description="Current prices per ingredient")
    contract_remaining: int = Field(default=3, ge=0, description="Remaining deliveries under contract")
    reliability: float = Field(default=90.0, ge=0, le=100, description="Delivery reliability % (hidden)")
    quality_multiplier: float = Field(default=0.95, ge=0.5, le=1.0, description="Starting freshness multiplier (hidden)")
    delivery_delay: int = Field(default=1, ge=0, le=2, description="Days between order and delivery (hidden)")
    satisfaction: float = Field(default=50.0, ge=0, le=100, description="Cumulative satisfaction (hidden)")


class PendingDelivery(BaseModel):
    """An ingredient order that is in transit."""
    supplier_name: str = Field(..., description="Supplier the order was placed with")
    ingredient_name: str = Field(..., description="Ingredient ordered")
    quantity_ordered: float = Field(..., ge=0, description="Quantity ordered")
    arrival_day: int = Field(..., ge=0, description="Day the order arrives")


class ServiceReport(BaseModel):
    """Report returned after a service day."""
    day: int = Field(..., ge=0, description="Day of service")
    customers_served: int = Field(..., ge=0, description="Number of customers served")
    revenue: float = Field(..., ge=0, description="Total revenue from food sales")
    costs: float = Field(..., ge=0, description="Total costs incurred")
    profit: float = Field(..., description="Profit (revenue - costs)")
    average_satisfaction: str = Field(..., description="Qualitative satisfaction label")
    incidents: List[str] = Field(default_factory=list, description="Incident strings")
    health_inspection_result: Optional[str] = Field(default=None, description="Health inspection grade if one occurred")
    tips_earned: float = Field(default=0.0, ge=0, description="Additional revenue from tips")


class TheHiddenBistroState(BaseModel):
    """Complete state of The Hidden Bistro simulation."""
    # Bistro global state
    cash: float = Field(default=2000.0, ge=0, description="Available operating funds")
    reputation: float = Field(default=50.0, ge=0, le=100, description="Numeric reputation 0-100")
    cleanliness: float = Field(default=80.0, ge=0, le=100, description="Kitchen cleanliness 0-100")
    day: int = Field(default=0, ge=0, le=30, description="Current day of operation")
    health_violations: int = Field(default=0, ge=0, description="Accumulated violation points (hidden)")
    last_inspection_day: int = Field(default=-5, description="Day of last health inspection (hidden)")
    next_inspection_day: int = Field(default=5, description="Day next health inspection is scheduled (hidden)")
    total_customers_served: int = Field(default=0, ge=0, description="Running total of customers served")
    cumulative_profit: float = Field(default=0.0, description="Running cumulative profit")
    ambiance_rating: float = Field(default=5.0, ge=0, le=10, description="Ambiance rating 0-10")

    # Storage
    ingredients: Dict[str, IngredientInStorage] = Field(
        default_factory=dict, description="Ingredients in storage, keyed by name"
    )

    # Menu
    menu: Dict[str, DishOnMenu] = Field(default_factory=dict, description="Dishes on menu, keyed by name")

    # Staff
    staff: Dict[str, StaffMember] = Field(default_factory=dict, description="Staff members, keyed by name")

    # Suppliers
    suppliers: Dict[str, SupplierState] = Field(default_factory=dict, description="Suppliers, keyed by name")

    # Pending deliveries
    pending_deliveries: List[PendingDelivery] = Field(default_factory=list, description="Orders in transit")

    # Random state — deterministic from seed counter
    rng_counter: int = Field(default=0, description="Internal counter for deterministic RNG (hidden)")
    hypothesis_notes: List[str] = Field(default_factory=list, description="Free-text notes (hidden)")


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class TheHiddenBistro:
    """The Hidden Bistro — restaurant management simulation.

    Runs a small bistro over up to 30 service days. The assistant makes
    operational decisions (menu, staff, ordering, cleaning, training) and
    receives service reports. Hidden mechanics must be inferred through
    repeated cycles.
    """

    def __init__(self, config: dict):
        self.config = TheHiddenBistroState(**config)
        self._init_default_data()

    def _rng(self) -> random.Random:
        """Get a deterministic RNG seeded from the config state."""
        seed = 42 + self.config.rng_counter
        rng = random.Random(seed)
        return rng

    def _advance_rng(self):
        """Increment the RNG counter after a random call."""
        self.config.rng_counter += 1

    def _randint(self, a: int, b: int) -> int:
        rng = self._rng()
        result = rng.randint(a, b)
        self._advance_rng()
        return result

    def _uniform(self, a: float, b: float) -> float:
        rng = self._rng()
        result = rng.uniform(a, b)
        self._advance_rng()
        return result

    def _random(self) -> float:
        rng = self._rng()
        result = rng.random()
        self._advance_rng()
        return result

    def _choice(self, seq: list) -> Any:
        rng = self._rng()
        result = rng.choice(seq)
        self._advance_rng()
        return result

    def _init_default_data(self):
        """Populate initial state with default dishes, staff, and suppliers if empty."""
        cfg = self.config

        # Initialize suppliers if not present
        if not cfg.suppliers:
            for sname, sdata in SUPPLIER_DATA.items():
                prices = {}
                for ing in sdata["offered_ingredients"]:
                    prices[ing] = self._compute_current_price(ing, sdata["base_price_multiplier"], 0)
                cfg.suppliers[sname] = SupplierState(
                    name=sname,
                    offered_ingredients=list(sdata["offered_ingredients"]),
                    base_prices=prices,
                    contract_remaining=3,
                    reliability=sdata["reliability"],
                    quality_multiplier=sdata["quality_multiplier"],
                    delivery_delay=sdata["delivery_delay"],
                    satisfaction=50.0,
                )

        # Initialize default menu dishes if empty
        if not cfg.menu:
            default_dishes = [
                ("herb_crusted_chicken", 18.00),
                ("lemon_herb_salmon", 22.00),
                ("classic_steak", 28.00),
                ("garden_salad", 8.00),
            ]
            for dname, dprice in default_dishes:
                if dname in DISH_RECIPES:
                    recipe = DISH_RECIPES[dname]
                    cfg.menu[dname] = DishOnMenu(
                        name=dname,
                        price=dprice,
                        ingredients=list(recipe["ingredients"]),
                        base_prep_time=recipe["base_prep_time"],
                        popularity=recipe["popularity"],
                        elasticity=recipe["elasticity"],
                        expected_price=recipe["expected_price"],
                    )

        # Initialize default staff if empty
        if not cfg.staff:
            default_staff = [
                ("Mario", "chef"),
                ("Sofia", "waiter"),
                ("Jules", "cleaner"),
            ]
            for sname, srole in default_staff:
                actual = self._randint(2, 5)
                ceiling = self._randint(5, 9)
                cfg.staff[sname] = StaffMember(
                    name=sname,
                    role=srole,
                    visible_skill=3,
                    actual_skill=actual,
                    skill_ceiling=ceiling,
                    morale=70.0,
                    wage=80.0,
                    is_on_shift=False,
                )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _compute_current_price(self, ingredient: str, base_multiplier: float, day: int) -> float:
        """Compute current price for an ingredient incorporating seasonal and random factors."""
        base = BASE_MARKET_PRICES.get(ingredient, 1.0)
        # Seasonal factor
        month_idx = (day % 365) // 30
        if month_idx >= 12:
            month_idx = 11
        seasonal = SEASONAL_FACTORS.get(ingredient, [1.0] * 12)[month_idx]
        # Random shock — using deterministic RNG based on day and ingredient
        rng = random.Random(f"price_{ingredient}_{day}")
        shock = 1.0 + (rng.random() - 0.5) * 0.2  # ±10%
        return round(base * base_multiplier * seasonal * shock, 2)

    def _compute_all_supplier_prices(self):
        """Refresh all supplier prices for the current day."""
        cfg = self.config
        for sname, supplier in cfg.suppliers.items():
            mult = SUPPLIER_DATA[sname]["base_price_multiplier"]
            for ing in supplier.offered_ingredients:
                supplier.base_prices[ing] = self._compute_current_price(ing, mult, cfg.day)

    def _reputation_label(self) -> str:
        r = self.config.reputation
        if r < 20:
            return "struggling"
        elif r < 40:
            return "acceptable"
        elif r < 60:
            return "popular"
        elif r < 80:
            return "renowned"
        else:
            return "legendary"

    def _freshness_label(self, freshness: float) -> str:
        if freshness >= 70:
            return "fresh"
        elif freshness >= 30:
            return "aging"
        elif freshness >= 10:
            return "wilted"
        else:
            return "spoiled"

    def _morale_label(self, morale: float) -> str:
        if morale <= 30:
            return "demoralized"
        elif morale <= 55:
            return "subdued"
        elif morale <= 75:
            return "content"
        else:
            return "energetic"

    def _satisfaction_label(self, score: float) -> str:
        if score < 20:
            return "dismal"
        elif score < 40:
            return "poor"
        elif score < 55:
            return "okay"
        elif score < 70:
            return "good"
        elif score < 85:
            return "great"
        else:
            return "excellent"

    def _supplier_reliability_label(self, reliability: float) -> str:
        if reliability >= 95:
            return "always reliable"
        elif reliability >= 80:
            return "mostly dependable"
        elif reliability >= 65:
            return "sometimes late"
        else:
            return "unpredictable"

    def _resolve_ingredient_usage(self, dish: DishOnMenu) -> Tuple[float, float, List[str]]:
        """Compute average freshness, min freshness, and issues for a dish's ingredients.

        Returns (avg_freshness, min_freshness, issue_strings).
        Deducts ingredient quantities from storage.
        """
        cfg = self.config
        total_freshness = 0.0
        count = 0
        min_freshness = 100.0
        issues = []

        for req in dish.ingredients:
            ing_name = req["ingredient_name"]
            qty_needed = req["quantity"]
            if ing_name in cfg.ingredients:
                ing = cfg.ingredients[ing_name]
                use_qty = min(qty_needed, ing.quantity)
                if use_qty > 0:
                    # Weight freshness by proportion used
                    total_freshness += ing.freshness * (use_qty / qty_needed)
                    count += 1
                    if ing.freshness < min_freshness:
                        min_freshness = ing.freshness
                    ing.quantity -= use_qty
                    if ing.freshness < 10:
                        issues.append(f"Using nearly spoiled {ing_name}")
            else:
                # Missing ingredient — mark issue
                issues.append(f"Missing {ing_name} for {dish.name}")
                count += 1  # count it as 0 freshness

        avg_freshness = total_freshness / count if count > 0 else 0.0
        return avg_freshness, min_freshness, issues

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def inspect_bistro(self) -> dict:
        """Return current state of the bistro including cash, day, reputation, cleanliness, and inspection status.

        Returns:
            Dictionary with bistro overview.
        """
        cfg = self.config
        staff_on_shift = [s.name for s in cfg.staff.values() if s.is_on_shift]
        # Check if inspection is due (within next 2 days)
        inspection_imminent = (cfg.next_inspection_day - cfg.day) <= 2
        if inspection_imminent:
            inspection_note = "The inspector may visit within the next 1-2 days."
        else:
            inspection_note = "No inspection expected soon."

        return {
            "cash": round(cfg.cash, 2),
            "day": cfg.day,
            "reputation": self._reputation_label(),
            "cleanliness": round(cfg.cleanliness, 1),
            "staff_on_shift_today": staff_on_shift,
            "inspection_status": inspection_note,
        }

    @tool
    def inspect_storage(self) -> Union[dict, str]:
        """List all ingredients in storage with name, quantity, storage location, and freshness label.

        Returns:
            List of ingredient summaries, or a string if storage is empty.
        """
        cfg = self.config
        if not cfg.ingredients:
            return "The pantry, fridge, and freezer are all empty."

        result = []
        # Sort deterministically by name
        for name in sorted(cfg.ingredients.keys()):
            ing = cfg.ingredients[name]
            if ing.quantity > 0:
                result.append({
                    "name": ing.name,
                    "quantity": round(ing.quantity, 2),
                    "storage_location": ing.storage_location,
                    "freshness": self._freshness_label(ing.freshness),
                })
        if not result:
            return "The pantry, fridge, and freezer are all empty."
        return {"ingredients": result}

    @tool
    def inspect_staff(self, staff_name: Optional[str] = None) -> Union[dict, str]:
        """Inspect staff members. Without arguments returns list of all staff.
        With a name returns detailed info including morale and performance notes.

        Args:
            staff_name: Optional staff member name for detailed view.

        Returns:
            Staff list or detailed staff info.
        """
        cfg = self.config
        if staff_name is None:
            result = []
            for name in sorted(cfg.staff.keys()):
                s = cfg.staff[name]
                result.append({
                    "name": s.name,
                    "role": s.role,
                    "visible_skill": s.visible_skill,
                    "wage": s.wage,
                    "is_on_shift": s.is_on_shift,
                })
            return {"staff": result}
        else:
            if staff_name not in cfg.staff:
                return f"No staff member by that name."
            s = cfg.staff[staff_name]
            notes = []
            if s.shifts_worked >= 4:
                notes.append(f"{s.name} appears fatigued from working {s.shifts_worked} consecutive shifts.")
            # Check if nearing skill ceiling
            if s.visible_skill >= s.skill_ceiling - 1:
                notes.append(f"{s.name} seems to be hitting a ceiling in training.")
            return {
                "name": s.name,
                "role": s.role,
                "visible_skill": s.visible_skill,
                "wage": s.wage,
                "is_on_shift": s.is_on_shift,
                "morale": self._morale_label(s.morale),
                "notes": " ".join(notes) if notes else "Doing well.",
            }

    @tool
    def inspect_supplier(self, supplier_name: Optional[str] = None) -> Union[dict, str]:
        """Inspect suppliers. Without arguments returns list of all supplier names.
        With a name returns offered ingredients, current prices, contract info, and reliability note.

        Args:
            supplier_name: Optional supplier name for details.

        Returns:
            Supplier list or detailed supplier info.
        """
        cfg = self.config
        if supplier_name is None:
            return {"suppliers": sorted(cfg.suppliers.keys())}
        else:
            if supplier_name not in cfg.suppliers:
                return f"No supplier by that name."
            s = cfg.suppliers[supplier_name]
            return {
                "name": s.name,
                "offered_ingredients": [
                    {
                        "ingredient": ing,
                        "current_price": s.base_prices.get(ing, 0.0),
                    }
                    for ing in sorted(s.offered_ingredients)
                ],
                "contract_remaining": s.contract_remaining,
                "reliability_note": self._supplier_reliability_label(s.reliability),
            }

    @tool
    def view_menu(self) -> dict:
        """View the current menu with prices, ingredients, and order counts.

        Returns:
            Menu list.
        """
        cfg = self.config
        result = []
        for name in sorted(cfg.menu.keys()):
            d = cfg.menu[name]
            result.append({
                "name": d.name,
                "price": d.price,
                "ingredients": d.ingredients,
                "times_ordered": d.times_ordered,
            })
        return {"menu": result}

    @tool
    def set_menu_price(self, dish_name: str, new_price: float) -> str:
        """Change the price of a dish on the menu.

        Args:
            dish_name: Name of the dish to update.
            new_price: New price (min 1.0, max 100.0).

        Returns:
            Confirmation string.
        """
        cfg = self.config
        if new_price < 1.0:
            return "Price must be at least $1.00."
        if dish_name not in cfg.menu:
            return "Unknown dish."
        cfg.menu[dish_name].price = new_price
        return f"{dish_name} price updated to ${new_price:.2f}."

    @tool
    def add_dish_to_menu(self, dish_name: str, price: float) -> str:
        """Add a new dish to the menu from the recipe catalog.

        Args:
            dish_name: Name of the dish (must be a known recipe).
            price: Initial selling price.

        Returns:
            Confirmation or error message.
        """
        cfg = self.config
        if dish_name not in DISH_RECIPES:
            return "Unknown recipe."
        if dish_name in cfg.menu:
            return "That dish is already on the menu."
        if len(cfg.menu) >= 8:
            return "Menu is full (max 8 dishes)."
        recipe = DISH_RECIPES[dish_name]
        cfg.menu[dish_name] = DishOnMenu(
            name=dish_name,
            price=price,
            ingredients=list(recipe["ingredients"]),
            base_prep_time=recipe["base_prep_time"],
            popularity=recipe["popularity"],
            elasticity=recipe["elasticity"],
            expected_price=recipe["expected_price"],
        )
        return f"{dish_name} added to menu at ${price:.2f}."

    @tool
    def remove_dish_from_menu(self, dish_name: str) -> str:
        """Remove a dish from the menu.

        Args:
            dish_name: Name of the dish to remove.

        Returns:
            Confirmation or error message.
        """
        cfg = self.config
        if dish_name not in cfg.menu:
            return "That dish is not on the menu."
        del cfg.menu[dish_name]
        return f"{dish_name} removed from menu."

    @tool
    def order_ingredients(self, supplier_name: str, ingredient_name: str, quantity: float) -> str:
        """Place an order for ingredients from a supplier.

        Cash is deducted immediately. Delivery occurs after the supplier's
        hidden delivery delay.

        Args:
            supplier_name: Name of the supplier.
            ingredient_name: Ingredient to order.
            quantity: Quantity to order.

        Returns:
            Confirmation or error message.
        """
        cfg = self.config
        if supplier_name not in cfg.suppliers:
            return f"No supplier by that name."
        supplier = cfg.suppliers[supplier_name]
        if ingredient_name not in supplier.offered_ingredients:
            return f"{supplier_name} does not sell {ingredient_name}."
        if supplier.contract_remaining <= 0:
            return "Contract exhausted. Use negotiate_contract to renew."

        price_per_unit = supplier.base_prices.get(ingredient_name, 1.0)
        total_cost = price_per_unit * quantity
        if cfg.cash < total_cost:
            return f"Not enough cash. Need ${total_cost:.2f}, have ${cfg.cash:.2f}."

        cfg.cash -= total_cost
        supplier.contract_remaining -= 1

        # Place in pending deliveries
        arrival_day = cfg.day + supplier.delivery_delay
        cfg.pending_deliveries.append(PendingDelivery(
            supplier_name=supplier_name,
            ingredient_name=ingredient_name,
            quantity_ordered=quantity,
            arrival_day=arrival_day,
        ))
        return f"Order placed: {quantity} {ingredient_name} from {supplier_name} for ${total_cost:.2f}. Delivery expected on day {arrival_day}."

    @tool
    def negotiate_contract(self, supplier_name: str) -> Union[dict, str]:
        """Renew or negotiate a new contract with a supplier.

        If satisfaction is high, prices may improve by 5-15%.
        Resets contract_remaining to 5.

        Args:
            supplier_name: Name of the supplier.

        Returns:
            Confirmation with new prices or error.
        """
        cfg = self.config
        if supplier_name not in cfg.suppliers:
            return f"No supplier by that name."
        supplier = cfg.suppliers[supplier_name]
        supplier.contract_remaining = 5

        # If satisfaction >= 60, improve prices
        if supplier.satisfaction >= 60:
            discount = self._uniform(0.05, 0.15)
            supplier_data = SUPPLIER_DATA[supplier_name]
            for ing in supplier.offered_ingredients:
                current = supplier.base_prices.get(ing, 1.0)
                supplier.base_prices[ing] = round(current * (1 - discount), 2)

        return {
            "message": f"Contract renewed with {supplier_name} for 5 deliveries.",
            "new_prices": {
                ing: supplier.base_prices.get(ing, 0.0)
                for ing in sorted(supplier.offered_ingredients)
            },
        }

    @tool
    def schedule_shift(self, staff_names: List[str]) -> str:
        """Assign staff to today's shift.

        Staff who are assigned get is_on_shift=True and shifts_worked increments.
        Staff not assigned get a rest day (morale improves).

        Args:
            staff_names: List of staff member names to assign.

        Returns:
            Confirmation or error message.
        """
        cfg = self.config
        if len(staff_names) > 5:
            return "Maximum 5 staff per shift."

        for name in staff_names:
            if name not in cfg.staff:
                return f"Unknown staff member: {name}."

        # First, give rest day to everyone not assigned (morale improves)
        for s in cfg.staff.values():
            if s.name not in staff_names:
                if s.is_on_shift:
                    # Was working, now resting
                    s.is_on_shift = False
                    s.shifts_worked = 0
                    s.morale = min(100, s.morale + self._uniform(5, 10))

        # Then assign the selected staff
        for name in staff_names:
            s = cfg.staff[name]
            s.is_on_shift = True
            s.shifts_worked += 1

        return f"Shift scheduled: {', '.join(staff_names)}."

    @tool
    def train_staff(self, staff_name: str) -> str:
        """Conduct a training session for a staff member ($50 cost).

        Improves visible_skill by 0.5 per session toward the hidden skill ceiling.
        When nearing the ceiling, training becomes less effective.

        Args:
            staff_name: Name of staff member to train.

        Returns:
            Result message.
        """
        cfg = self.config
        if staff_name not in cfg.staff:
            return "Unknown staff member."

        s = cfg.staff[staff_name]
        if cfg.cash < 50:
            return "Not enough cash for training ($50)."

        cfg.cash -= 50

        # If skill_ceiling is already reached
        if s.actual_skill >= s.skill_ceiling and s.visible_skill >= s.skill_ceiling:
            return f"{s.name} doesn't seem to be improving further with training."

        # Increase actual_skill toward ceiling
        if s.actual_skill < s.skill_ceiling:
            s.actual_skill = min(s.skill_ceiling, s.actual_skill + 0.5)

        # Increase visible_skill toward actual_skill (or ceiling if actual is already there)
        target = min(s.actual_skill, s.skill_ceiling)
        s.visible_skill = min(target, s.visible_skill + 0.5)

        # Check if nearing ceiling
        if s.visible_skill >= s.skill_ceiling - 1:
            return f"Training seems less effective than expected — {s.name} may be reaching their potential."

        return f"{s.name} trained successfully. Skill is now {s.visible_skill:.1f}."

    @tool
    def hire_staff(self, role: str, name: str) -> str:
        """Hire a new staff member ($200 fee).

        Args:
            role: Role — 'chef', 'waiter', or 'cleaner'.
            name: Name for the new staff member.

        Returns:
            Confirmation or error message.
        """
        cfg = self.config
        if role not in ("chef", "waiter", "cleaner"):
            return "Role must be chef, waiter, or cleaner."
        if name in cfg.staff:
            return "A staff member with that name already exists."
        if cfg.cash < 200:
            return "Not enough cash to hire ($200 fee)."

        cfg.cash -= 200
        actual_skill = self._randint(2, 5)
        skill_ceiling = self._randint(5, 9)
        cfg.staff[name] = StaffMember(
            name=name,
            role=role,
            visible_skill=3,
            actual_skill=actual_skill,
            skill_ceiling=skill_ceiling,
            morale=70.0,
            wage=80.0,
            is_on_shift=False,
        )
        return f"{name} hired as {role}."

    @tool
    def fire_staff(self, staff_name: str) -> str:
        """Fire a staff member ($100 severance).

        Args:
            staff_name: Name of staff member to fire.

        Returns:
            Confirmation or error message.
        """
        cfg = self.config
        if staff_name not in cfg.staff:
            return "Unknown staff member."
        if cfg.cash < 100:
            return "Not enough cash for severance."
        cfg.cash -= 100
        del cfg.staff[staff_name]
        return f"{staff_name} has been let go."

    @tool
    def start_service(self) -> Union[dict, str]:
        """Run a full day of service.

        Requires scheduled staff and at least one dish on the menu.
        Simulates customer volume, ordering, preparation, service, satisfaction,
        and optionally a health inspection.

        Returns:
            ServiceReport dictionary or error string.
        """
        cfg = self.config

        # Validate prerequisites
        staff_on_shift = [s for s in cfg.staff.values() if s.is_on_shift]
        if not staff_on_shift:
            return "Cannot open: no staff scheduled for today."
        if not cfg.menu:
            return "Cannot open: menu is empty."

        cfg.day += 1
        if cfg.day > 30:
            return "The 30-day simulation has ended."

        # Determine if weekend (every 7th day)
        is_weekend = (cfg.day % 7 == 0)

        # Compute customer volume
        base_volume = self._randint(10, 30)
        # Reputation multiplier
        rep = cfg.reputation
        if rep < 20:
            rep_mult = 0.5
        elif rep < 40:
            rep_mult = 0.8
        elif rep < 60:
            rep_mult = 1.0
        elif rep < 80:
            rep_mult = 1.3
        else:
            rep_mult = 1.6

        volume = int(base_volume * rep_mult)
        if is_weekend:
            volume = int(volume * 1.5)

        if volume < 1:
            volume = 1

        # Count staff roles
        chefs = [s for s in staff_on_shift if s.role == "chef"]
        waiters = [s for s in staff_on_shift if s.role == "waiter"]
        cleaners = [s for s in staff_on_shift if s.role == "cleaner"]

        n_chefs = max(len(chefs), 1)
        n_waiters = max(len(waiters), 1)

        # Order distribution — weighted by popularity and price elasticity
        menu_items = list(cfg.menu.values())
        weights = []
        for dish in menu_items:
            # Base popularity
            w = dish.popularity
            # Price elasticity effect: how far from expected price
            price_ratio = dish.price / dish.expected_price if dish.expected_price > 0 else 1.0
            # Elasticity < 0, so higher price = lower demand
            elasticity_factor = price_ratio ** dish.elasticity  # e.g., 1.2^(-1.2) ≈ 0.78
            w *= elasticity_factor
            weights.append(max(w, 0.1))

        # Normalize weights
        total_w = sum(weights)
        if total_w <= 0:
            weights = [1.0 / len(menu_items)] * len(menu_items)
        else:
            weights = [w / total_w for w in weights]

        # Menu cognitive load penalty
        n_dishes = len(menu_items)
        if n_dishes <= 4:
            menu_penalty = 0.0
        elif n_dishes == 5:
            menu_penalty = 0.05
        elif n_dishes == 6:
            menu_penalty = 0.12
        elif n_dishes == 7:
            menu_penalty = 0.20
        else:  # 8
            menu_penalty = 0.30

        # Distribute orders
        orders: List[DishOnMenu] = []
        for _ in range(volume):
            r = self._random()
            cum = 0.0
            chosen = menu_items[0]
            for i, dish in enumerate(menu_items):
                cum += weights[i]
                if r <= cum:
                    chosen = dish
                    break
            orders.append(chosen)
            chosen.times_ordered += 1

        # Count dishes sold (some customers may end up not ordering due to issues)
        # For simplicity, all customers order
        dishes_sold = len(orders)

        # Compute prep time
        total_prep_time = sum(d.base_prep_time for d in orders)
        # Effective chefs skill — compute average effective skill
        chef_skill_sum = 0.0
        for chef in chefs:
            effective = chef.actual_skill
            if chef.morale < 40:
                effective *= (0.6 + 0.4 * (chef.morale / 40.0))
            chef_skill_sum += effective
        avg_chef_skill = chef_skill_sum / n_chefs if n_chefs > 0 else 1.0

        # Cook time: total_prep_time / (n_chefs * skill_factor)
        prep_minutes = total_prep_time / (n_chefs * (0.5 + 0.5 * avg_chef_skill / 10.0))
        prep_minutes *= (1 + menu_penalty)

        # Service time
        waiter_skill_sum = 0.0
        for waiter in waiters:
            effective = waiter.actual_skill
            if waiter.morale < 40:
                effective *= (0.6 + 0.4 * (waiter.morale / 40.0))
            waiter_skill_sum += effective
        avg_waiter_skill = waiter_skill_sum / n_waiters if n_waiters > 0 else 1.0

        service_minutes = dishes_sold * 3.0 / (n_waiters * (0.5 + 0.5 * avg_waiter_skill / 10.0))

        total_wait_minutes = prep_minutes + service_minutes
        # Wait time satisfaction: lower is better. 15 min = perfect, 60+ min = terrible
        wait_score = max(0, 100 - (total_wait_minutes * 1.5))

        # Food quality — average freshness across all ingredients used
        all_freshness = []
        min_freshness_overall = 100.0
        food_incidents = []
        for dish in orders:
            avg_f, min_f, issues = self._resolve_ingredient_usage(dish)
            if avg_f > 0:
                all_freshness.append(avg_f)
            if min_f < min_freshness_overall:
                min_freshness_overall = min_f
            food_incidents.extend(issues)

        avg_food_freshness = sum(all_freshness) / len(all_freshness) if all_freshness else 0
        food_quality = avg_food_freshness  # 0-100

        # Clean ingredients that dropped to zero
        cfg.ingredients = {k: v for k, v in cfg.ingredients.items() if v.quantity > 0}

        # Price fairness — compare dish prices to expected prices
        price_fairness_sum = 0.0
        for dish in orders:
            ratio = dish.price / dish.expected_price if dish.expected_price > 0 else 1.0
            if ratio <= 1.0:
                fairness = 100.0
            elif ratio <= 1.2:
                fairness = 80.0
            elif ratio <= 1.5:
                fairness = 50.0
            else:
                fairness = 20.0
            price_fairness_sum += fairness
        avg_price_fairness = price_fairness_sum / len(orders) if orders else 50.0

        # Satisfaction weighted sum (HIDDEN WEIGHTS)
        satisfaction = (
            0.4 * food_quality +
            0.3 * wait_score +
            0.2 * avg_price_fairness +
            0.1 * (cfg.ambiance_rating * 10)  # ambiance 0-10 mapped to 0-100
        )
        satisfaction = max(0, min(100, satisfaction))

        # Revenue
        revenue = sum(d.price for d in orders)

        # Tips
        tips = revenue * (0.05 + 0.10 * (satisfaction / 100.0))
        tips = round(tips, 2)

        # Ingredient cost at current market prices (accounting cost)
        ingredient_cost = 0.0
        for dish in orders:
            for req in dish.ingredients:
                ing_name = req["ingredient_name"]
                qty = req["quantity"]
                # Find the best available price across suppliers
                best_price = BASE_MARKET_PRICES.get(ing_name, 1.0)
                for sup in cfg.suppliers.values():
                    if ing_name in sup.base_prices:
                        p = sup.base_prices[ing_name]
                        if p < best_price:
                            best_price = p
                ingredient_cost += best_price * qty

        staff_wages = len(staff_on_shift) * 80.0
        overhead = 50.0
        total_costs = ingredient_cost + staff_wages + overhead

        profit = revenue + tips - total_costs

        # Cleanliness decay
        decay = min(8, max(2, dishes_sold // 3))
        cfg.cleanliness = max(0, cfg.cleanliness - decay)

        # Staff morale decay
        incidents = list(food_incidents)
        for s in staff_on_shift:
            decay_morale = self._uniform(2, 5)
            if s.shifts_worked > 4:
                decay_morale *= 2
            s.morale = max(0, s.morale - decay_morale)
            if s.morale < 30:
                incidents.append(f"{s.name} is working with very low morale")

        # Build incident list from service issues
        if total_wait_minutes > 40:
            incidents.append("A customer complained about slow service")
        if avg_food_freshness < 30:
            incidents.append("A customer complained about food quality")
        if avg_price_fairness < 40:
            incidents.append("A customer thought the prices were too high")
        if n_dishes > 6:
            incidents.append("Customers seemed overwhelmed by the menu")

        # Health inspection
        inspection_result = None
        if cfg.day >= cfg.next_inspection_day:
            # 60% chance of inspection on eligible days
            rng = random.Random(f"inspection_{cfg.day}_{cfg.last_inspection_day}")
            if rng.random() < 0.6:
                score = 100
                # Check violations
                # Spoiled ingredient used (freshness < 10)
                if min_freshness_overall < 10:
                    score -= 7
                    incidents.append("Health inspector found evidence of spoiled ingredients used")
                # Cleanliness < 50
                if cfg.cleanliness < 50:
                    score -= 5
                    incidents.append("Health inspector noted kitchen cleanliness issues")
                # Any fridge ingredient with freshness < 20
                fridge_low = False
                for ing in cfg.ingredients.values():
                    if ing.storage_location == "fridge" and ing.freshness < 20:
                        fridge_low = True
                        break
                if fridge_low:
                    score -= 3
                    incidents.append("Health inspector flagged improper cold holding temperatures")
                # Cleanliness < 30
                if cfg.cleanliness < 30:
                    score -= 10
                    incidents.append("Health inspector found evidence of pest issues")
                # Staff with morale < 30
                low_morale_staff = [s for s in staff_on_shift if s.morale < 30]
                if low_morale_staff:
                    score -= 2 * len(low_morale_staff)
                    incidents.append("Health inspector noted staff fitness concerns")

                score = max(0, score)

                if score >= 94:
                    grade = "A"
                    rep_change = 2
                elif score >= 80:
                    grade = "B"
                    rep_change = -5
                elif score >= 60:
                    grade = "C"
                    rep_change = -15
                    if score < 70:
                        incidents.append("Health inspection score below 70 — bistro closed for 1 day")
                else:  # < 60
                    grade = "C"
                    rep_change = -15
                    incidents.append("Health inspection score below 60 — bistro closed for 2 days")

                inspection_result = f"Grade {grade}"
                cfg.reputation = max(0, min(100, cfg.reputation + rep_change))
                cfg.last_inspection_day = cfg.day
                cfg.next_inspection_day = cfg.day + self._randint(5, 10)
                cfg.health_violations = 100 - score

        # Update reputation based on satisfaction (moving average)
        sat_effect = (satisfaction - 50) * 0.1
        cfg.reputation = max(0, min(100, cfg.reputation + sat_effect))

        # Update totals
        cfg.total_customers_served += dishes_sold
        cfg.cumulative_profit += profit
        # Actual cash change: revenue + tips - wages - overhead (ingredients already paid at order)
        cfg.cash += revenue + tips - staff_wages - overhead

        sat_label = self._satisfaction_label(satisfaction)
        # Deduplicate incidents while preserving order
        seen = set()
        unique_incidents = []
        for inc in incidents:
            if inc not in seen:
                seen.add(inc)
                unique_incidents.append(inc)

        report = ServiceReport(
            day=cfg.day,
            customers_served=dishes_sold,
            revenue=round(revenue, 2),
            costs=round(total_costs, 2),
            profit=round(profit, 2),
            average_satisfaction=sat_label,
            incidents=unique_incidents,
            health_inspection_result=inspection_result,
            tips_earned=round(tips, 2),
        )
        return report.model_dump()

    @tool
    def clean_kitchen(self, intensity: str) -> str:
        """Clean the kitchen and dining area.

        'quick' costs $20 (+10 cleanliness) or $10 with a cleaner on shift.
        'deep' costs $80 (+30 cleanliness) or $40 with a cleaner on shift.

        Args:
            intensity: 'quick' or 'deep'.

        Returns:
            Confirmation with new cleanliness level, or error.
        """
        cfg = self.config
        if cfg.cleanliness >= 100:
            return "Kitchen is already spotless."

        has_cleaner = any(
            s.is_on_shift and s.role == "cleaner" for s in cfg.staff.values()
        )

        if intensity == "quick":
            cost = 10 if has_cleaner else 20
            gain = 10
        elif intensity == "deep":
            cost = 40 if has_cleaner else 80
            gain = 30
        else:
            return "Intensity must be 'quick' or 'deep'."

        if cfg.cash < cost:
            return f"Not enough cash. Need ${cost}."

        cfg.cash -= cost
        cfg.cleanliness = min(100, cfg.cleanliness + gain)
        return f"Kitchen cleaned. Cleanliness is now {cfg.cleanliness:.1f}. Cost: ${cost}."

    @tool
    def invest_ambiance(self) -> str:
        """Invest in restaurant ambiance ($100). Improves ambiance rating by 0.5-1.5.

        Returns:
            New ambiance rating or error.
        """
        cfg = self.config
        if cfg.cash < 100:
            return "Not enough cash."
        cfg.cash -= 100
        improvement = self._uniform(0.5, 1.5)
        cfg.ambiance_rating = min(10, cfg.ambiance_rating + improvement)
        return f"Ambiance improved. Rating is now {cfg.ambiance_rating:.1f}."

    @tool
    def advance_day(self) -> str:
        """Advance to the next day without running a service.

        Deducts $30 daily overhead, triggers freshness decay for all
        ingredients, and processes any deliveries that arrive today.

        Returns:
            Summary string.
        """
        cfg = self.config
        cfg.day += 1
        if cfg.day > 30:
            return "The 30-day simulation has ended."

        # Deduct overhead
        cfg.cash -= 30
        cfg.cumulative_profit -= 30

        # Age ingredients — decay freshness
        for ing in cfg.ingredients.values():
            ing.days_in_storage += 1
            ing.freshness = max(0, ing.freshness - ing.decay_rate)

        # Remove fully spoiled ingredients with zero quantity? Keep them for visibility.
        # But ingredients with freshness <= 0 are still there, just "spoiled"

        # Process deliveries
        deliveries_arrived = 0
        remaining_deliveries = []
        for delivery in cfg.pending_deliveries:
            if delivery.arrival_day <= cfg.day:
                # Process this delivery
                supplier = cfg.suppliers.get(delivery.supplier_name)
                if supplier is None:
                    continue
                # Apply reliability
                reliability = supplier.reliability / 100.0
                rng = random.Random(f"delivery_{cfg.day}_{delivery.ingredient_name}_{delivery.supplier_name}")
                if rng.random() < reliability:
                    qty_received = delivery.quantity_ordered
                else:
                    # Short delivery — random fraction
                    qty_received = delivery.quantity_ordered * rng.uniform(0.3, 0.9)

                quality_mult = supplier.quality_multiplier
                start_freshness = 100.0 * quality_mult

                # Add to storage
                ing_name = delivery.ingredient_name
                if ing_name in cfg.ingredients:
                    # Add to existing stock — weighted freshness
                    existing = cfg.ingredients[ing_name]
                    total_qty = existing.quantity + qty_received
                    if total_qty > 0:
                        existing.freshness = (
                            (existing.quantity * existing.freshness + qty_received * start_freshness)
                            / total_qty
                        )
                    existing.quantity = total_qty
                else:
                    storage_loc = INGREDIENT_STORAGE.get(ing_name, "pantry")
                    decay_rate = INGREDIENT_DECAY_RATES.get(ing_name, 1.0)
                    cfg.ingredients[ing_name] = IngredientInStorage(
                        name=ing_name,
                        quantity=qty_received,
                        freshness=start_freshness,
                        storage_location=storage_loc,
                        days_in_storage=0,
                        decay_rate=decay_rate,
                    )
                deliveries_arrived += 1
            else:
                remaining_deliveries.append(delivery)

        cfg.pending_deliveries = remaining_deliveries

        # Refresh supplier prices
        self._compute_all_supplier_prices()

        return f"Day {cfg.day}: ingredients aged, $30 overhead deducted. {deliveries_arrived} deliveries arrived."

    @tool
    def record_hypothesis(self, text: str) -> str:
        """Record a free-text hypothesis or note. Has no effect on the environment.

        Args:
            text: Note text to record.

        Returns:
            Confirmation.
        """
        self.config.hypothesis_notes.append(text)
        return "Hypothesis recorded."


DATABASE_SCHEMA = [
    IngredientInStorage,
    DishOnMenu,
    StaffMember,
    SupplierState,
    PendingDelivery,
    ServiceReport,
    TheHiddenBistroState,
]

TOOL_CLASS = TheHiddenBistro

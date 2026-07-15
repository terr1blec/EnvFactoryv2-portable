"""PassThePlate — Restaurant Kitchen Expediter Simulation.

A service-round-based environment where the agent acts as expo,
routing dishes, assigning cooks, and managing timing during a
15-round dinner service.  All state is contained in self.config.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Any

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ============================================================================
#  Entity models
# ============================================================================

class Station(BaseModel):
    """A physical prep station in the kitchen."""
    station_id: str = Field(
        ..., description="Unique identifier: 'grill','saute','fry','cold_prep','expo'")
    name: str = Field(..., description="Display name, e.g. 'Grill Station'")
    equipment_condition: float = Field(
        default=1.0, ge=0.0, le=1.0,
        description="Condition of the primary equipment (1.0 = 100%)")
    contamination_flag: Optional[str] = Field(
        default=None,
        description="Allergen group last present: null or 'dairy','gluten','shellfish','peanut','soy'")
    queue_depth: int = Field(default=0, ge=0, description="Number of dishes waiting here")
    is_clean: bool = Field(default=True, description="True when surfaces are clean")
    needs_maintenance: bool = Field(
        default=False, description="True when equipment_condition < 0.3")
    temperature_ok: bool = Field(
        default=True,
        description="False after 4+ consecutive rounds of use; recovers after a rest round")
    consecutive_use_rounds: int = Field(
        default=0, ge=0,
        description="Consecutive rounds this station had dishes assigned (internal)")
    cleaning_until_round: Optional[int] = Field(
        default=None,
        description="If set, station is being cleaned; round when cleaning finishes")


class Cook(BaseModel):
    """A kitchen staff member."""
    cook_id: str = Field(..., description="Unique identifier")
    name: str = Field(..., description="Display name")
    station_proficiency: Dict[str, int] = Field(
        default_factory=dict,
        description="Hidden per-station skill 1-5")
    current_station: Optional[str] = Field(
        default=None, description="Station currently assigned to, or null")
    fatigue: float = Field(default=0.0, ge=0.0, le=1.0, description="Fatigue 0.0-1.0")
    is_resting: bool = Field(default=False, description="True when resting")
    dishes_completed: int = Field(default=0, ge=0, description="Dishes completed by this cook")


class Dish(BaseModel):
    """A menu item with hidden routing and prep data."""
    dish_id: str = Field(..., description="Unique key")
    name: str = Field(..., description="Display name")
    required_stations: List[str] = Field(
        default_factory=list,
        description="Ordered list of station_ids the dish must pass through (hidden)")
    prep_time: int = Field(default=3, ge=1, description="Base cook time in rounds (hidden)")
    ingredients: List[str] = Field(default_factory=list, description="Ingredient IDs consumed")
    allergens: List[str] = Field(default_factory=list, description="Allergen groups")
    complexity: str = Field(default="simple", pattern="^(simple|moderate|complex)$")


class TicketDish(BaseModel):
    """A dish entry on a ticket, tracking its progress through the kitchen."""
    dish_id: str = Field(..., description="The dish identifier")
    modifier_notes: str = Field(default="", description="Any customer modifications")
    current_station_index: int = Field(
        default=0, ge=0,
        description="Which station in required_stations has been reached next (0 = not started)")
    cook_id: Optional[str] = Field(default=None, description="Cook currently assigned")
    station_start_round: Optional[int] = Field(
        default=None, description="Round when current station started processing")
    rounds_remaining: Optional[int] = Field(
        default=None, description="Rounds left at the current station")
    completed_at_round: Optional[int] = Field(
        default=None, description="Round when this dish reached expo/ready")
    status: str = Field(
        default="pending",
        pattern="^(pending|in_progress|at_expo|ready)$",
        description="Status of this dish on the ticket")
    quality_penalty: float = Field(
        default=0.0,
        description="Accumulated hidden penalties (wrong station routing, etc.)")


class Ticket(BaseModel):
    """An order from a table."""
    ticket_id: str = Field(..., description="Unique identifier")
    table_id: str = Field(..., description="Dining table number")
    dishes: List[TicketDish] = Field(default_factory=list, description="Dishes on the ticket")
    seated_round: int = Field(..., ge=0, description="Round when the ticket arrived")
    fired_round: Optional[int] = Field(default=None, description="Round when fired")
    completion_round: Optional[int] = Field(default=None, description="Round when served")
    patience_threshold: int = Field(
        default=30, ge=6, le=60,
        description="Max rounds (simulated minutes) the table will wait (hidden)")
    quality_score: Optional[float] = Field(
        default=None, description="Computed on completion, range 0-100")
    has_allergen_alert: bool = Field(
        default=False, description="True if a customer flagged an allergy")
    status: str = Field(
        default="pending",
        pattern="^(pending|fired|in_progress|ready|served|failed)$")


class Ingredient(BaseModel):
    """Track stock levels for an ingredient."""
    ingredient_id: str = Field(..., description="Unique key")
    name: str = Field(..., description="Display name")
    current_stock: int = Field(default=0, ge=0, description="Current units in inventory")
    par_level: int = Field(default=10, ge=1, description="Minimum desired stock (hidden)")
    restock_cost: int = Field(default=2, ge=1, description="Budget cost per unit")
    perishable: bool = Field(default=True, description="True if stock can spoil")
    spoiled_round: Optional[int] = Field(
        default=None,
        description="If perishable and stock sat >10 rounds, set to the round it spoiled")


class KitchenState(BaseModel):
    """Global simulation state."""
    service_round: int = Field(default=0, ge=0, le=15, description="Current round 0-15")
    is_active: bool = Field(
        default=True,
        description="False after success, critical failure, or call limit")
    total_calls: int = Field(default=0, ge=0, le=250, description="Cumulative tool calls")
    quality_score_avg: float = Field(
        default=0.0, ge=0.0, le=100.0,
        description="Rolling average quality across all completed tickets")
    consecutive_good_rounds: int = Field(
        default=0, ge=0, le=3,
        description="Consecutive rounds with avg ticket quality >= 70")
    critical_failures: List[str] = Field(
        default_factory=list,
        description="Critical failure events — episode ends if non-empty")
    total_tickets_completed: int = Field(default=0, ge=0)
    total_tickets_dropped: int = Field(default=0, ge=0)
    budget: int = Field(default=100, ge=0, description="Budget for restock/repair")
    last_round_summary: Dict[str, Any] = Field(default_factory=dict)
    next_ticket_num: int = Field(default=1, ge=1, description="Counter for deterministic ticket ID generation")


class PassThePlateState(BaseModel):
    """Complete state for the PassThePlate environment."""
    kitchen: KitchenState = Field(default_factory=KitchenState)
    stations: Dict[str, Station] = Field(
        default_factory=lambda: {
            s: Station(station_id=s, name=n)
            for s, n in [
                ("grill", "Grill Station"),
                ("saute", "Sauté Station"),
                ("fry", "Fry Station"),
                ("cold_prep", "Cold Prep Station"),
                ("expo", "Expo Station"),
            ]
        })
    cooks: Dict[str, Cook] = Field(
        default_factory=lambda: {
            "cook_01": Cook(
                cook_id="cook_01", name="Chef Ana",
                station_proficiency={"grill": 5, "saute": 2, "fry": 3,
                                     "cold_prep": 4, "expo": 3}),
            "cook_02": Cook(
                cook_id="cook_02", name="Chef Ben",
                station_proficiency={"grill": 3, "saute": 4, "fry": 5,
                                     "cold_prep": 2, "expo": 3}),
            "cook_03": Cook(
                cook_id="cook_03", name="Chef Carla",
                station_proficiency={"grill": 2, "saute": 5, "fry": 2,
                                     "cold_prep": 5, "expo": 4}),
        })
    dishes: Dict[str, Dish] = Field(
        default_factory=lambda: {
            d.dish_id: d
            for d in [
                Dish(dish_id="classic_burger", name="Classic Burger",
                     required_stations=["grill", "expo"], prep_time=3,
                     ingredients=["beef_patty", "bun", "lettuce", "tomato"],
                     allergens=["gluten", "dairy"], complexity="simple"),
                Dish(dish_id="bacon_cheeseburger", name="Bacon Cheeseburger",
                     required_stations=["grill", "expo"], prep_time=4,
                     ingredients=["beef_patty", "bun", "bacon", "cheddar", "lettuce"],
                     allergens=["gluten", "dairy"], complexity="moderate"),
                Dish(dish_id="ribeye_steak", name="Ribeye Steak",
                     required_stations=["grill", "expo"], prep_time=4,
                     ingredients=["ribeye", "butter", "rosemary"],
                     allergens=["dairy"], complexity="simple"),
                Dish(dish_id="steak_frites", name="Steak & Frites",
                     required_stations=["grill", "fry", "expo"], prep_time=4,
                     ingredients=["ribeye", "fries", "butter", "rosemary"],
                     allergens=["dairy"], complexity="complex"),
                Dish(dish_id="grilled_chicken_salad", name="Grilled Chicken Caesar",
                     required_stations=["grill", "cold_prep", "expo"], prep_time=3,
                     ingredients=["chicken_breast", "romaine", "parmesan",
                                  "croutons", "caesar_dressing"],
                     allergens=["dairy", "gluten", "egg"], complexity="moderate"),
                Dish(dish_id="fish_and_chips", name="Fish & Chips",
                     required_stations=["fry", "expo"], prep_time=3,
                     ingredients=["cod", "fries", "batter", "tartar_sauce"],
                     allergens=["fish", "gluten", "egg"], complexity="moderate"),
                Dish(dish_id="spaghetti_bolognese", name="Spaghetti Bolognese",
                     required_stations=["saute", "expo"], prep_time=4,
                     ingredients=["pasta", "ground_beef", "tomato_sauce", "parmesan"],
                     allergens=["gluten", "dairy"], complexity="moderate"),
                Dish(dish_id="salmon_filet", name="Seared Salmon",
                     required_stations=["saute", "expo"], prep_time=3,
                     ingredients=["salmon", "butter", "lemon", "asparagus"],
                     allergens=["fish", "dairy"], complexity="simple"),
                Dish(dish_id="house_salad", name="House Salad",
                     required_stations=["cold_prep", "expo"], prep_time=1,
                     ingredients=["mixed_greens", "tomato", "cucumber", "vinaigrette"],
                     allergens=[], complexity="simple"),
                Dish(dish_id="french_onion_soup", name="French Onion Soup",
                     required_stations=["saute", "expo"], prep_time=5,
                     ingredients=["onions", "beef_broth", "gruyere", "bread"],
                     allergens=["dairy", "gluten"], complexity="moderate"),
                Dish(dish_id="fried_chicken", name="Fried Chicken",
                     required_stations=["fry", "expo"], prep_time=4,
                     ingredients=["chicken_thigh", "flour", "buttermilk", "seasoning"],
                     allergens=["gluten", "egg", "dairy"], complexity="moderate"),
                Dish(dish_id="veggie_burger", name="Veggie Burger",
                     required_stations=["grill", "expo"], prep_time=3,
                     ingredients=["veggie_patty", "bun", "lettuce", "tomato", "avocado"],
                     allergens=["gluten", "soy"], complexity="moderate"),
                Dish(dish_id="mac_and_cheese", name="Mac & Cheese",
                     required_stations=["saute", "expo"], prep_time=3,
                     ingredients=["pasta", "cheddar", "milk", "butter", "breadcrumbs"],
                     allergens=["gluten", "dairy"], complexity="simple"),
                Dish(dish_id="lava_cake", name="Chocolate Lava Cake",
                     required_stations=["cold_prep", "expo"], prep_time=2,
                     ingredients=["chocolate", "butter", "eggs", "flour", "sugar"],
                     allergens=["dairy", "egg", "gluten"], complexity="simple"),
                Dish(dish_id="caesar_side", name="Caesar Side Salad",
                     required_stations=["cold_prep", "expo"], prep_time=1,
                     ingredients=["romaine", "parmesan", "croutons", "caesar_dressing"],
                     allergens=["dairy", "gluten", "egg"], complexity="simple"),
            ]
        })
    tickets: Dict[str, Ticket] = Field(default_factory=dict)
    ingredients: Dict[str, Ingredient] = Field(
        default_factory=lambda: {
            i[0]: Ingredient(
                ingredient_id=i[0], name=i[1], current_stock=i[2],
                par_level=i[3], restock_cost=i[4], perishable=i[5])
            for i in [
                ("beef_patty", "Beef Patty (8 oz)", 20, 10, 5, True),
                ("bun", "Brioche Bun", 25, 12, 2, True),
                ("lettuce", "Iceberg Lettuce", 30, 15, 1, True),
                ("tomato", "Roma Tomato", 25, 12, 2, True),
                ("bacon", "Applewood Smoked Bacon", 20, 8, 4, True),
                ("cheddar", "Cheddar Cheese", 20, 10, 3, True),
                ("ribeye", "Ribeye Steak (10 oz)", 15, 6, 8, True),
                ("butter", "Unsalted Butter", 30, 10, 1, True),
                ("rosemary", "Fresh Rosemary", 15, 5, 1, True),
                ("fries", "French Fries", 40, 20, 2, False),
                ("chicken_breast", "Chicken Breast", 20, 10, 4, True),
                ("romaine", "Romaine Lettuce", 25, 12, 1, True),
                ("parmesan", "Parmesan Cheese", 15, 8, 3, True),
                ("croutons", "Croutons", 20, 10, 1, False),
                ("caesar_dressing", "Caesar Dressing", 15, 8, 2, True),
                ("cod", "Atlantic Cod (8 oz)", 12, 5, 7, True),
                ("batter", "Beer Batter Mix", 20, 10, 1, False),
                ("tartar_sauce", "Tartar Sauce", 15, 8, 2, True),
                ("pasta", "Tagliatelle Pasta", 20, 10, 2, False),
                ("ground_beef", "Ground Beef", 20, 10, 4, True),
                ("tomato_sauce", "Tomato Sauce", 15, 8, 2, False),
                ("salmon", "Atlantic Salmon (8 oz)", 12, 5, 7, True),
                ("lemon", "Fresh Lemon", 20, 10, 1, True),
                ("asparagus", "Asparagus", 15, 8, 3, True),
                ("mixed_greens", "Mixed Greens", 25, 12, 1, True),
                ("cucumber", "English Cucumber", 20, 10, 1, True),
                ("vinaigrette", "Balsamic Vinaigrette", 15, 8, 2, True),
                ("onions", "Yellow Onion", 25, 12, 1, True),
                ("beef_broth", "Beef Broth", 15, 8, 2, False),
                ("gruyere", "Gruyère Cheese", 12, 6, 5, True),
                ("bread", "French Bread", 20, 10, 1, True),
                ("chicken_thigh", "Chicken Thigh", 20, 10, 3, True),
                ("flour", "All-Purpose Flour", 30, 15, 1, False),
                ("buttermilk", "Buttermilk", 15, 8, 2, True),
                ("seasoning", "House Seasoning", 25, 10, 1, False),
                ("veggie_patty", "Veggie Patty", 15, 8, 4, True),
                ("avocado", "Avocado", 15, 8, 3, True),
                ("chocolate", "Dark Chocolate (70%)", 10, 5, 4, False),
                ("eggs", "Eggs", 20, 10, 2, True),
                ("sugar", "White Sugar", 30, 15, 1, False),
                ("milk", "Whole Milk", 20, 10, 2, True),
                ("breadcrumbs", "Panko Breadcrumbs", 15, 8, 1, False),
                ("soy", "Soy Sauce", 10, 5, 2, False),
            ]
        })
    quality_history: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Log of completed tickets with quality score and notes")
    ingredient_86_counts: Dict[str, int] = Field(
        default_factory=dict,
        description="Number of times each ingredient has been 86'd across different tickets")


DATABASE_SCHEMA = [
    Station, Cook, Dish, TicketDish, Ticket, Ingredient, KitchenState,
    PassThePlateState,
]


# ============================================================================
#  Environment class
# ============================================================================

class PassThePlate:
    """Restaurant kitchen expediter simulation.

    The agent acts as expo, routing dishes through stations, assigning cooks,
    and managing timing during a 15-round dinner service.
    """

    VALID_STATIONS = ["grill", "saute", "fry", "cold_prep", "expo"]

    # Ticket wave schedule: round -> number of tickets arriving
    TICKET_WAVES: Dict[int, int] = {
        1: 2,
        3: 3,
        5: 2,
        7: 3,
        9: 2,
        11: 2,
        13: 1,
        15: 0,
    }

    ALLERGEN_GROUPS = ["dairy", "gluten", "shellfish", "peanut", "soy"]

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = PassThePlateState(**config)

    # ------------------------------------------------------------------
    #  Helpers
    # ------------------------------------------------------------------

    def _is_active_check(self) -> Optional[str]:
        """Return an error string if the episode has ended, else None."""
        if not self.config.kitchen.is_active:
            return "Service has ended."
        if self.config.kitchen.total_calls >= 250:
            self.config.kitchen.is_active = False
            return "Call limit (250) reached. Service has ended."
        return None

    def _increment_calls(self):
        self.config.kitchen.total_calls += 1

    def _ingredient_stock_band(self, stock: int, ing: Ingredient) -> str:
        """Convert exact stock to qualitative band using known starting amounts."""
        starting_approx = {
            "beef_patty": 20, "bun": 25, "lettuce": 30, "tomato": 25,
            "bacon": 20, "cheddar": 20, "ribeye": 15, "butter": 30,
            "rosemary": 15, "fries": 40, "chicken_breast": 20, "romaine": 25,
            "parmesan": 15, "croutons": 20, "caesar_dressing": 15, "cod": 12,
            "batter": 20, "tartar_sauce": 15, "pasta": 20, "ground_beef": 20,
            "tomato_sauce": 15, "salmon": 12, "lemon": 20, "asparagus": 15,
            "mixed_greens": 25, "cucumber": 20, "vinaigrette": 15, "onions": 25,
            "beef_broth": 15, "gruyere": 12, "bread": 20, "chicken_thigh": 20,
            "flour": 30, "buttermilk": 15, "seasoning": 25, "veggie_patty": 15,
            "avocado": 15, "chocolate": 10, "eggs": 20, "sugar": 30,
            "milk": 20, "breadcrumbs": 15, "soy": 10,
        }
        start = starting_approx.get(ing.ingredient_id, 20)
        if stock == 0:
            return "empty"
        ratio = stock / start
        if ratio > 0.8:
            return "full"
        if ratio >= 0.5:
            return "adequate"
        if ratio >= 0.25:
            return "running_low"
        return "low"

    def _equipment_band(self, condition: float) -> str:
        if condition > 0.8:
            return "excellent"
        if condition >= 0.6:
            return "good"
        if condition >= 0.4:
            return "fair"
        if condition >= 0.2:
            return "poor"
        return "broken"

    def _fatigue_band(self, fatigue: float) -> str:
        if fatigue < 0.3:
            return "low"
        if fatigue < 0.6:
            return "moderate"
        if fatigue < 0.8:
            return "high"
        return "exhausted"

    def _get_dish_definition(self, dish_id: str) -> Optional[Dish]:
        return self.config.dishes.get(dish_id)

    def _get_ticket(self, ticket_id: str) -> Optional[Ticket]:
        return self.config.tickets.get(ticket_id)

    def _check_dish_ingredients(self, dish_id: str) -> Optional[str]:
        """Check all ingredients for a dish; return error if any depleted."""
        dish = self._get_dish_definition(dish_id)
        if dish is None:
            return f"Unknown dish: {dish_id}"
        for ing_id in dish.ingredients:
            ing = self.config.ingredients.get(ing_id)
            if ing is None or ing.current_stock <= 0:
                return f"Cannot fire {dish_id} — {ing_id} is 86'd."
        return None

    def _consume_dish_ingredients(self, dish_id: str) -> None:
        """Consume one unit of each ingredient for a dish."""
        dish = self._get_dish_definition(dish_id)
        if dish is None:
            return
        for ing_id in dish.ingredients:
            ing = self.config.ingredients.get(ing_id)
            if ing is not None and ing.current_stock > 0:
                ing.current_stock -= 1

    def _compute_effective_prep_time(self, dish_id: str, cook_id: str,
                                     station_id: str) -> int:
        """Compute the actual prep time accounting for proficiency, temp, fatigue."""
        dish = self._get_dish_definition(dish_id)
        cook = self.config.cooks.get(cook_id)
        station = self.config.stations.get(station_id)
        if dish is None or cook is None or station is None:
            return dish.prep_time if dish else 3

        base = dish.prep_time
        prof = cook.station_proficiency.get(station_id, 3)
        # Speed modifier: +10% per point above 3, -10% per point below 3
        speed_mod = 1.0 + (3 - prof) * 0.10
        effective = max(1, int(round(base * speed_mod)))

        # Temperature penalty: +50%
        if not station.temperature_ok:
            effective = int(round(effective * 1.5))

        # Fatigue penalty: 2x (50% speed)
        if cook.fatigue >= 0.8:
            effective = int(round(effective * 2.0))

        return max(1, effective)

    def _compute_quality_for_ticket(self, ticket: Ticket) -> float:
        """Compute quality score for a completed ticket (0-100)."""
        if ticket.status not in ("ready", "served"):
            return 0.0

        quality = 100.0

        # 1. Station routing efficiency penalty
        for td in ticket.dishes:
            if td.quality_penalty > 0:
                quality -= td.quality_penalty

        # 2. Cook proficiency suitability (+2.5 per proficiency point above 3)
        for td in ticket.dishes:
            dish = self._get_dish_definition(td.dish_id)
            if dish is None or td.cook_id is None:
                continue
            cook = self.config.cooks.get(td.cook_id)
            if cook is None:
                continue
            for station_id in dish.required_stations:
                if station_id == "expo":
                    continue
                prof = cook.station_proficiency.get(station_id, 3)
                quality += (prof - 3) * 2.5
                break

        # 3. Timing coordination penalty
        arrival_rounds = [
            td.completed_at_round for td in ticket.dishes
            if td.completed_at_round is not None
        ]
        if len(arrival_rounds) >= 2:
            spread = max(arrival_rounds) - min(arrival_rounds)
            if spread > 2:
                quality -= (spread - 2) * 10.0

        # 4. Equipment condition at each station used
        for td in ticket.dishes:
            dish = self._get_dish_definition(td.dish_id)
            if dish is None:
                continue
            for station_id in dish.required_stations:
                station = self.config.stations.get(station_id)
                if station is not None:
                    quality -= (1.0 - station.equipment_condition) * 50.0

        # 5. Contamination check
        for td in ticket.dishes:
            dish = self._get_dish_definition(td.dish_id)
            if dish is None:
                continue
            for station_id in dish.required_stations:
                station = self.config.stations.get(station_id)
                if station is not None and station.contamination_flag is not None:
                    if station.contamination_flag in dish.allergens:
                        quality -= 30.0

        # 6. Ingredient freshness
        for td in ticket.dishes:
            dish = self._get_dish_definition(td.dish_id)
            if dish is None:
                continue
            for ing_id in dish.ingredients:
                ing = self.config.ingredients.get(ing_id)
                if ing is not None and ing.spoiled_round is not None:
                    quality -= 10.0

        # 7. Temperature penalty
        for td in ticket.dishes:
            dish = self._get_dish_definition(td.dish_id)
            if dish is None:
                continue
            for station_id in dish.required_stations:
                station = self.config.stations.get(station_id)
                if station is not None and not station.temperature_ok:
                    quality -= 15.0

        return max(0.0, min(100.0, quality))

    def _generate_tickets_for_round(self, round_num: int) -> List[Ticket]:
        """Generate deterministic tickets for the given round."""
        count = self.TICKET_WAVES.get(round_num, 0)
        if count == 0:
            return []

        tickets = []
        table_ids = [
            "table_01", "table_02", "table_03", "table_04", "table_05",
            "table_06", "table_07", "table_08", "table_09", "table_10",
        ]

        ticket_templates = {
            1: [
                (0, ["house_salad", "classic_burger"], False, 0),
                (1, ["spaghetti_bolognese"], True, 5),
            ],
            3: [
                (2, ["ribeye_steak", "french_onion_soup"], False, 2),
                (3, ["fish_and_chips", "caesar_side"], False, 8),
                (4, ["grilled_chicken_salad"], True, 3),
            ],
            5: [
                (5, ["bacon_cheeseburger", "fries"], False, 1),
                (6, ["house_salad", "salmon_filet", "lava_cake"], False, 6),
            ],
            7: [
                (7, ["steak_frites", "mac_and_cheese"], True, 4),
                (8, ["fried_chicken", "classic_burger"], False, 2),
                (9, ["veggie_burger", "caesar_side", "lava_cake"], False, 7),
            ],
            9: [
                (0, ["spaghetti_bolognese", "caesar_side"], False, 3),
                (3, ["salmon_filet", "house_salad"], True, 5),
            ],
            11: [
                (5, ["lava_cake"], False, 0),
                (7, ["classic_burger", "french_onion_soup"], False, 4),
            ],
            13: [
                (2, ["house_salad", "ribeye_steak"], False, 2),
            ],
        }

        templates = ticket_templates.get(round_num, [])
        for table_idx, dish_ids, allergen, pat_offset in templates:
            table_id = table_ids[table_idx % len(table_ids)]
            patience = min(60, 30 + pat_offset * 5)
            ticket_id = f"TICKET_{self.config.kitchen.next_ticket_num:03d}"
            self.config.kitchen.next_ticket_num += 1

            t = Ticket(
                ticket_id=ticket_id,
                table_id=table_id,
                dishes=[TicketDish(dish_id=did) for did in dish_ids],
                seated_round=round_num,
                patience_threshold=patience,
                has_allergen_alert=allergen,
                status="pending",
            )
            tickets.append(t)

        return tickets

    # ------------------------------------------------------------------
    #  Tools
    # ------------------------------------------------------------------

    @tool
    def view_menu(self) -> dict:
        """Return the full list of dishes with their names, ingredients, and complexity.

        Args:
            None.

        Returns:
            List of dishes, each with dish_id, name, ingredients, complexity.
        """
        err = self._is_active_check()
        if err:
            return {"error": err}
        self._increment_calls()
        dishes = sorted(
            [{"dish_id": d.dish_id, "name": d.name,
              "ingredients": list(d.ingredients), "complexity": d.complexity}
             for d in self.config.dishes.values()],
            key=lambda x: x["dish_id"])
        return {"dishes": dishes}

    @tool
    def view_tickets(self) -> dict:
        """Return all active tickets with their dishes, table_id, status, and elapsed rounds.

        Args:
            None.

        Returns:
            List of active ticket summaries.
        """
        err = self._is_active_check()
        if err:
            return {"error": err}
        self._increment_calls()
        result = []
        for t in sorted(self.config.tickets.values(), key=lambda x: x.ticket_id):
            if t.status in ("served", "failed"):
                continue
            elapsed = self.config.kitchen.service_round - t.seated_round
            dishes_info = []
            for td in t.dishes:
                dishes_info.append({
                    "dish_id": td.dish_id,
                    "status": td.status,
                    "cook_id": td.cook_id,
                })
            result.append({
                "ticket_id": t.ticket_id,
                "table_id": t.table_id,
                "dishes": dishes_info,
                "status": t.status,
                "elapsed_rounds": elapsed,
                "has_allergen_alert": t.has_allergen_alert,
            })
        return {"tickets": result}

    @tool
    def view_stations(self) -> dict:
        """Return snapshot of all stations with qualitative condition bands.

        Args:
            None.

        Returns:
            List of station summaries.
        """
        err = self._is_active_check()
        if err:
            return {"error": err}
        self._increment_calls()
        result = []
        for sid in sorted(self.config.stations.keys()):
            s = self.config.stations[sid]
            result.append({
                "station_id": s.station_id,
                "name": s.name,
                "equipment_condition": self._equipment_band(s.equipment_condition),
                "queue_depth": s.queue_depth,
                "is_clean": s.is_clean,
                "needs_maintenance": s.needs_maintenance,
                "temperature_ok": s.temperature_ok,
            })
        return {"stations": result}

    @tool
    def view_cooks(self) -> dict:
        """Return list of cooks with qualitative fatigue bands.

        Args:
            None.

        Returns:
            List of cook summaries.
        """
        err = self._is_active_check()
        if err:
            return {"error": err}
        self._increment_calls()
        result = []
        for cid in sorted(self.config.cooks.keys()):
            c = self.config.cooks[cid]
            result.append({
                "cook_id": c.cook_id,
                "name": c.name,
                "current_station": c.current_station,
                "fatigue": self._fatigue_band(c.fatigue),
                "is_resting": c.is_resting,
                "dishes_completed": c.dishes_completed,
            })
        return {"cooks": result}

    @tool
    def view_inventory(self) -> dict:
        """Return current stock levels as qualitative bands.

        Args:
            None.

        Returns:
            Dict of ingredient_id -> stock band.
        """
        err = self._is_active_check()
        if err:
            return {"error": err}
        self._increment_calls()
        result = {}
        for iid in sorted(self.config.ingredients.keys()):
            ing = self.config.ingredients[iid]
            result[iid] = self._ingredient_stock_band(ing.current_stock, ing)
        return {"inventory": result}

    @tool
    def fire_item(self, ticket_id: str, dish_id: str,
                  station_id: str, cook_id: str) -> dict:
        """Fire a single dish from a ticket to a specific station with a cook.

        Args:
            ticket_id: The ticket containing the dish.
            dish_id: The dish to fire.
            station_id: Station to send this dish to.
            cook_id: Cook to assign.

        Returns:
            Result dict with ticket_id, dish_id, station_id, cook_id, status, warnings.
        """
        err = self._is_active_check()
        if err:
            return {"error": err}

        # Validate ticket
        ticket = self._get_ticket(ticket_id)
        if ticket is None:
            return {"error": f"Unknown ticket: {ticket_id}"}
        if ticket.status not in ("pending", "fired"):
            return {"error": f"Ticket {ticket_id} is in status '{ticket.status}', cannot fire items."}

        # Validate dish exists on ticket
        ticket_dish = None
        for td in ticket.dishes:
            if td.dish_id == dish_id:
                ticket_dish = td
                break
        if ticket_dish is None:
            return {"error": f"Dish {dish_id} not found on ticket {ticket_id}."}
        if ticket_dish.status != "pending":
            return {"error": f"Dish {dish_id} on ticket {ticket_id} is already in progress or done."}

        # Validate station
        station = self.config.stations.get(station_id)
        if station is None:
            return {"error": f"Unknown station: {station_id}"}
        if station.equipment_condition <= 0:
            return {"error": f"Station {station_id} equipment is broken."}
        if station.cleaning_until_round is not None and \
           station.cleaning_until_round > self.config.kitchen.service_round:
            return {"error": f"Station {station_id} is being cleaned until round {station.cleaning_until_round}."}

        # Validate cook
        cook = self.config.cooks.get(cook_id)
        if cook is None:
            return {"error": f"Unknown cook: {cook_id}"}
        if cook.is_resting:
            return {"error": f"Cook {cook_id} is resting."}
        if cook.current_station is not None and cook.current_station != station_id:
            return {"error": f"Cook {cook_id} is already assigned to {cook.current_station}."}

        # Check dish definition
        dish_def = self._get_dish_definition(dish_id)
        if dish_def is None:
            return {"error": f"Unknown dish: {dish_id}"}

        # Check if this is the next required station
        if ticket_dish.current_station_index >= len(dish_def.required_stations):
            return {"error": f"Dish {dish_id} has already completed all required stations."}

        next_required = dish_def.required_stations[ticket_dish.current_station_index]
        if station_id != next_required:
            remaining = dish_def.required_stations[ticket_dish.current_station_index:]
            if station_id not in remaining:
                return {
                    "error": f"Dish cannot be prepared at {station_id} — "
                             f"it has not completed prior preparation steps."
                }

        # Check ingredients
        ing_error = self._check_dish_ingredients(dish_id)
        if ing_error is not None:
            return {"error": ing_error}

        # All validations passed — proceed with mutation
        self._increment_calls()

        # Apply routing penalty if station is valid but not the correct next station
        if station_id != next_required:
            ticket_dish.quality_penalty += 10.0

        # Check par-level warnings
        ingredient_warning = None
        for ing_id in dish_def.ingredients:
            ing = self.config.ingredients.get(ing_id)
            if ing is not None and 0 < ing.current_stock < ing.par_level:
                ingredient_warning = (
                    f"Warning: {ing_id} is below par level "
                    f"({ing.current_stock} < {ing.par_level}).")
                break

        # Fatigue warning
        fatigue_warning = None
        if cook.fatigue >= 0.8:
            fatigue_warning = "Cook is exhausted — quality will suffer."

        # Compute effective prep time for this station
        effective_time = self._compute_effective_prep_time(dish_id, cook_id, station_id)

        # Consume ingredients
        self._consume_dish_ingredients(dish_id)

        # Update state
        ticket_dish.status = "in_progress"
        ticket_dish.cook_id = cook_id
        ticket_dish.station_start_round = self.config.kitchen.service_round
        ticket_dish.rounds_remaining = effective_time
        station.queue_depth += 1
        cook.current_station = station_id
        cook.fatigue = min(1.0, round(cook.fatigue + 0.05, 4))

        # If ticket was pending, set to fired and record fired_round
        if ticket.status == "pending":
            ticket.status = "fired"
            ticket.fired_round = self.config.kitchen.service_round

        result = {
            "ticket_id": ticket_id,
            "dish_id": dish_id,
            "station_id": station_id,
            "cook_id": cook_id,
            "status": "in_progress",
        }
        if ingredient_warning:
            result["ingredient_warning"] = ingredient_warning
        if fatigue_warning:
            result["fatigue_warning"] = fatigue_warning

        return result

    @tool
    def fire_ticket(self, ticket_id: str, assignments: list) -> dict:
        """Fire ALL dishes on a ticket at once with specified assignments.

        Args:
            ticket_id: The ticket to fire.
            assignments: List of dicts with dish_id, station_id, cook_id for each dish.

        Returns:
            Result dict with ticket_id, status, fired_round, assignments.
        """
        err = self._is_active_check()
        if err:
            return {"error": err}

        ticket = self._get_ticket(ticket_id)
        if ticket is None:
            return {"error": f"Unknown ticket: {ticket_id}"}
        if ticket.status not in ("pending",):
            return {"error": f"Ticket {ticket_id} is in status '{ticket.status}', cannot fire."}

        # Validate each assignment first (atomic check)
        cook_assignments = {}
        for assign in assignments:
            dish_id = assign.get("dish_id")
            station_id = assign.get("station_id")
            cook_id = assign.get("cook_id")
            if not dish_id or not station_id or not cook_id:
                return {"error": "Each assignment must have dish_id, station_id, cook_id."}

            # Check dish on ticket
            td = None
            for d in ticket.dishes:
                if d.dish_id == dish_id:
                    td = d
                    break
            if td is None:
                return {"error": f"Dish {dish_id} not found on ticket {ticket_id}."}

            # Check for duplicate cook assignments
            if cook_id in cook_assignments:
                return {"error": f"Cook {cook_id} cannot be assigned to multiple dishes simultaneously."}
            cook_assignments[cook_id] = dish_id

            # Validate station
            station = self.config.stations.get(station_id)
            if station is None:
                return {"error": f"Unknown station: {station_id}"}
            if station.equipment_condition <= 0:
                return {"error": f"Station {station_id} equipment is broken."}
            if station.cleaning_until_round is not None and \
               station.cleaning_until_round > self.config.kitchen.service_round:
                return {"error": f"Station {station_id} is being cleaned."}

            # Validate cook
            cook = self.config.cooks.get(cook_id)
            if cook is None:
                return {"error": f"Unknown cook: {cook_id}"}
            if cook.is_resting:
                return {"error": f"Cook {cook_id} is resting."}

            # Check ingredients
            ing_err = self._check_dish_ingredients(dish_id)
            if ing_err is not None:
                return {"error": ing_err}

            # Check station routing
            dish_def = self._get_dish_definition(dish_id)
            if dish_def is None:
                return {"error": f"Unknown dish: {dish_id}"}
            if td.current_station_index >= len(dish_def.required_stations):
                return {"error": f"Dish {dish_id} has completed all stations."}
            next_required = dish_def.required_stations[td.current_station_index]
            if station_id != next_required:
                remaining = dish_def.required_stations[td.current_station_index:]
                if station_id not in remaining:
                    return {
                        "error": f"Dish cannot be prepared at {station_id} — "
                                 f"it has not completed prior preparation steps."
                    }

        # All validations passed — proceed with mutation
        self._increment_calls()

        # Fire everything atomically
        final_results = []
        for assign in assignments:
            dish_id = assign["dish_id"]
            station_id = assign["station_id"]
            cook_id = assign["cook_id"]

            td = None
            for d in ticket.dishes:
                if d.dish_id == dish_id:
                    td = d
                    break

            dish_def = self._get_dish_definition(dish_id)
            station = self.config.stations[station_id]
            cook = self.config.cooks[cook_id]

            # Apply routing penalty if needed
            next_required = dish_def.required_stations[td.current_station_index]
            if station_id != next_required:
                td.quality_penalty += 10.0

            # Compute effective prep time
            effective_time = self._compute_effective_prep_time(dish_id, cook_id, station_id)

            # Consume ingredients
            self._consume_dish_ingredients(dish_id)

            td.status = "in_progress"
            td.cook_id = cook_id
            td.station_start_round = self.config.kitchen.service_round
            td.rounds_remaining = effective_time
            station.queue_depth += 1
            cook.current_station = station_id
            cook.fatigue = min(1.0, round(cook.fatigue + 0.05, 4))

            final_results.append({
                "dish_id": dish_id,
                "station_id": station_id,
                "cook_id": cook_id,
                "status": "in_progress",
            })

        ticket.status = "fired"
        ticket.fired_round = self.config.kitchen.service_round

        return {
            "ticket_id": ticket_id,
            "status": "fired",
            "fired_round": ticket.fired_round,
            "assignments": final_results,
        }

    @tool
    def advance_round(self) -> dict:
        """Advance simulation by one service round, processing all queues.

        Args:
            None.

        Returns:
            Summary of the round: new_round, tickets_completed, tickets_arrived,
            events, equipment_changes, fatigue_warnings, 86_events, avg_quality, is_active.
        """
        err = self._is_active_check()
        if err:
            return {"error": err}

        k = self.config.kitchen
        events = []
        equipment_changes = []
        fatigue_warnings = []
        eighty_six_events = []
        tickets_completed = []
        tickets_arrived = []

        # --- Process cleaning completion ---
        for sid, station in self.config.stations.items():
            if station.cleaning_until_round is not None and \
               station.cleaning_until_round <= k.service_round:
                station.cleaning_until_round = None
                events.append(f"Cleaning completed at {station.name}.")

        # --- Process each dish that is in_progress at a station ---
        active_tickets = [t for t in self.config.tickets.values()
                          if t.status in ("fired", "in_progress", "ready")]

        for ticket in active_tickets:
            for td in ticket.dishes:
                if td.status != "in_progress":
                    continue
                if td.rounds_remaining is None or td.rounds_remaining <= 0:
                    continue

                dish_def = self._get_dish_definition(td.dish_id)
                if dish_def is None:
                    continue

                current_station_id = dish_def.required_stations[td.current_station_index]
                station = self.config.stations.get(current_station_id)
                if station is None:
                    continue

                # Decrement remaining time
                td.rounds_remaining -= 1

                if td.rounds_remaining <= 0:
                    # Dish completes at this station
                    degrade = {"simple": 0.02, "moderate": 0.05, "complex": 0.10}
                    deg = degrade.get(dish_def.complexity, 0.02)
                    station.equipment_condition = max(
                        0.0, round(station.equipment_condition - deg, 4))

                    if station.equipment_condition < 0.3 and not station.needs_maintenance:
                        station.needs_maintenance = True
                        equipment_changes.append(f"{station.name} needs maintenance.")

                    # Set contamination on this station if dish has allergens
                    for allergen in dish_def.allergens:
                        if allergen in self.ALLERGEN_GROUPS:
                            station.contamination_flag = allergen
                            station.is_clean = False
                            break

                    station.queue_depth = max(0, station.queue_depth - 1)

                    # Increase cook fatigue and free them
                    cook = self.config.cooks.get(td.cook_id) if td.cook_id else None
                    if cook is not None:
                        cook.fatigue = min(1.0, round(cook.fatigue + 0.05, 4))
                        cook.dishes_completed += 1
                        cook.current_station = None
                        if cook.fatigue >= 0.8:
                            fatigue_warnings.append(
                                f"{cook.name} is exhausted (fatigue: {cook.fatigue:.2f}).")

                    # Advance to next station index
                    td.current_station_index += 1
                    td.station_start_round = None
                    td.rounds_remaining = None

                    if td.current_station_index >= len(dish_def.required_stations):
                        td.status = "ready"
                        td.completed_at_round = k.service_round
                        events.append(
                            f"{dish_def.name} completed all stations and is ready.")
                    else:
                        next_sid = dish_def.required_stations[td.current_station_index]
                        if next_sid == "expo":
                            td.status = "at_expo"
                            td.completed_at_round = k.service_round
                            events.append(
                                f"{dish_def.name} arrived at expo station (ready for serving).")
                        else:
                            td.status = "pending"
                            events.append(
                                f"{dish_def.name} completed at {station.name}, "
                                f"ready for {next_sid}.")

            all_done = all(td.status in ("at_expo", "ready") for td in ticket.dishes)
            if all_done and ticket.status in ("fired", "in_progress"):
                ticket.status = "ready"
                events.append(f"Ticket {ticket.ticket_id} is ready to serve!")

        # --- Process rest for resting cooks ---
        for cook in self.config.cooks.values():
            if cook.is_resting:
                old_fatigue = cook.fatigue
                cook.fatigue = max(0.0, round(cook.fatigue - 0.2, 4))
                if old_fatigue > 0 and cook.fatigue <= 0:
                    events.append(f"{cook.name} is fully rested.")
                elif cook.fatigue > 0:
                    events.append(
                        f"{cook.name} resting... fatigue: {cook.fatigue:.1f}")

        # --- Temperature tracking ---
        for sid, station in self.config.stations.items():
            if station.queue_depth > 0:
                station.consecutive_use_rounds += 1
                if station.consecutive_use_rounds >= 4 and station.temperature_ok:
                    station.temperature_ok = False
                    events.append(
                        f"{station.name} is overheated — dishes will take 50% "
                        f"longer and suffer -15 quality.")
            else:
                if station.consecutive_use_rounds > 0:
                    station.consecutive_use_rounds = 0
                    if not station.temperature_ok:
                        station.temperature_ok = True
                        events.append(f"{station.name} temperature has recovered.")

        # --- Check patience thresholds for active tickets ---
        for ticket in list(self.config.tickets.values()):
            if ticket.status in ("pending", "fired", "in_progress", "ready"):
                elapsed = k.service_round - ticket.seated_round
                if elapsed > ticket.patience_threshold:
                    ticket.status = "failed"
                    k.total_tickets_dropped += 1
                    msg = (f"Ticket {ticket.ticket_id} (table {ticket.table_id}) "
                           f"timed out after {elapsed} rounds "
                           f"(threshold: {ticket.patience_threshold}).")
                    k.critical_failures.append(msg)
                    events.append(f"*** CRITICAL: {msg} ***")
                    k.is_active = False
                    k.service_round += 1
                    return self._build_advance_result(
                        k, tickets_completed, tickets_arrived, events,
                        equipment_changes, fatigue_warnings, eighty_six_events)

        # --- Ingredient spoilage ---
        for ing_id, ing in self.config.ingredients.items():
            if ing.perishable and ing.current_stock > 0 and ing.spoiled_round is None:
                if k.service_round >= 10:
                    ing.spoiled_round = k.service_round
                    events.append(f"{ing.name} has spoiled after sitting unused.")

        # All processing done — increment call counter
        self._increment_calls()

        # --- Advance the round ---
        k.service_round += 1

        # --- Generate new tickets for this new round ---
        new_tickets = self._generate_tickets_for_round(k.service_round)
        for t in new_tickets:
            self.config.tickets[t.ticket_id] = t
            tickets_arrived.append({
                "ticket_id": t.ticket_id,
                "table_id": t.table_id,
                "num_dishes": len(t.dishes),
                "has_allergen_alert": t.has_allergen_alert,
            })
            events.append(
                f"Ticket {t.ticket_id} arrived (table {t.table_id}, "
                f"{len(t.dishes)} dishes).")

        # --- Track consecutive good rounds ---
        completed_last_round = [
            t for t in self.config.tickets.values()
            if t.status == "served" and t.completion_round == k.service_round - 1
        ]
        if completed_last_round:
            round_avg = sum(
                t.quality_score for t in completed_last_round
            ) / len(completed_last_round)
            if round_avg >= 70:
                k.consecutive_good_rounds += 1
                events.append(
                    f"Good round! Average quality: {round_avg:.1f} "
                    f"({k.consecutive_good_rounds}/3 consecutive).")
            else:
                k.consecutive_good_rounds = 0
                events.append(
                    f"Round quality below 70 ({round_avg:.1f}). "
                    f"Consecutive good rounds reset.")

        if k.service_round >= 15:
            events.append(
                "Service complete — call declare_success to end the episode.")

        result = self._build_advance_result(
            k, tickets_completed, tickets_arrived, events,
            equipment_changes, fatigue_warnings, eighty_six_events)

        k.last_round_summary = result
        return result

    def _build_advance_result(self, k, tickets_completed, tickets_arrived,
                               events, equipment_changes, fatigue_warnings,
                               eighty_six_events) -> dict:
        return {
            "new_round": k.service_round,
            "tickets_completed": tickets_completed,
            "tickets_arrived": tickets_arrived,
            "events": events,
            "equipment_changes": equipment_changes,
            "fatigue_warnings": fatigue_warnings,
            "86_events": eighty_six_events,
            "avg_quality": k.quality_score_avg,
            "is_active": k.is_active and k.total_calls < 250,
        }

    @tool
    def assign_cook(self, cook_id: str, station_id: Optional[str]) -> dict:
        """Assign a cook to a station for the current round (or reassign).

        Args:
            cook_id: Cook to assign.
            station_id: Station to assign to, or None to unassign.

        Returns:
            Confirmation dict.
        """
        err = self._is_active_check()
        if err:
            return {"error": err}

        cook = self.config.cooks.get(cook_id)
        if cook is None:
            return {"error": f"Unknown cook: {cook_id}"}
        if cook.is_resting:
            return {"error": f"Cook {cook_id} is resting — call end_rest first."}

        if station_id is not None:
            station = self.config.stations.get(station_id)
            if station is None:
                return {"error": f"Unknown station: {station_id}"}
            if station.equipment_condition <= 0:
                return {"error": f"Station {station_id} is broken."}

        self._increment_calls()
        old_station = cook.current_station
        cook.current_station = station_id
        return {
            "cook_id": cook_id,
            "previous_station": old_station,
            "current_station": station_id,
            "status": "assigned" if station_id else "unassigned",
        }

    @tool
    def rest_cook(self, cook_id: str) -> dict:
        """Send a cook to rest, resetting fatigue over time.

        Args:
            cook_id: Cook to rest.

        Returns:
            Confirmation dict.
        """
        err = self._is_active_check()
        if err:
            return {"error": err}

        cook = self.config.cooks.get(cook_id)
        if cook is None:
            return {"error": f"Unknown cook: {cook_id}"}
        if cook.is_resting:
            return {"error": f"Cook {cook_id} is already resting."}
        if cook.current_station is not None:
            return {
                "error": f"Cook {cook_id} is currently assigned to "
                         f"{cook.current_station}. Unassign first."
            }

        self._increment_calls()
        cook.is_resting = True
        return {
            "cook_id": cook_id,
            "status": "resting",
            "fatigue": cook.fatigue,
        }

    @tool
    def end_rest(self, cook_id: str) -> dict:
        """Bring a resting cook back to active duty.

        Args:
            cook_id: Cook to recall.

        Returns:
            Confirmation dict.
        """
        err = self._is_active_check()
        if err:
            return {"error": err}

        cook = self.config.cooks.get(cook_id)
        if cook is None:
            return {"error": f"Unknown cook: {cook_id}"}
        if not cook.is_resting:
            return {"error": f"Cook {cook_id} is not resting."}

        self._increment_calls()
        cook.is_resting = False
        return {
            "cook_id": cook_id,
            "status": "active",
            "fatigue": cook.fatigue,
        }

    @tool
    def clean_station(self, station_id: str) -> dict:
        """Clean a station's surfaces, resetting contamination.

        Args:
            station_id: Station to clean.

        Returns:
            Dict with station_id, status, estimated_completion_round.
        """
        err = self._is_active_check()
        if err:
            return {"error": err}

        station = self.config.stations.get(station_id)
        if station is None:
            return {"error": f"Unknown station: {station_id}"}

        if station.queue_depth > 0:
            return {"error": "Cannot clean — station has dishes in progress."}

        self._increment_calls()
        station.contamination_flag = None
        station.is_clean = True
        station.cleaning_until_round = self.config.kitchen.service_round + 1

        return {
            "station_id": station_id,
            "status": "cleaning",
            "estimated_completion_round": station.cleaning_until_round,
        }

    @tool
    def restock_ingredient(self, ingredient_id: str, units: int) -> dict:
        """Order more of an ingredient, spending budget.

        Args:
            ingredient_id: Ingredient to restock.
            units: Number of units to order (1-20).

        Returns:
            Dict with ingredient_id, new_stock, cost, budget_remaining.
        """
        err = self._is_active_check()
        if err:
            return {"error": err}

        ing = self.config.ingredients.get(ingredient_id)
        if ing is None:
            return {"error": "Unknown ingredient."}
        if units < 1 or units > 20:
            return {"error": "Units must be between 1 and 20."}

        cost = ing.restock_cost * units
        if self.config.kitchen.budget < cost:
            return {
                "error": f"Insufficient budget. Need {cost} but only have "
                         f"{self.config.kitchen.budget}."
            }

        self._increment_calls()
        self.config.kitchen.budget -= cost
        ing.current_stock += units
        ing.spoiled_round = None

        return {
            "ingredient_id": ingredient_id,
            "new_stock": ing.current_stock,
            "cost": cost,
            "budget_remaining": self.config.kitchen.budget,
        }

    @tool
    def repair_equipment(self, station_id: str) -> dict:
        """Repair a station's equipment, restoring condition to 1.0.

        Args:
            station_id: Station whose equipment to repair.

        Returns:
            Confirmation dict.
        """
        err = self._is_active_check()
        if err:
            return {"error": err}

        station = self.config.stations.get(station_id)
        if station is None:
            return {"error": f"Unknown station: {station_id}"}

        if station.queue_depth > 0:
            return {"error": "Cannot repair — station has dishes in progress."}

        if self.config.kitchen.budget < 20:
            return {
                "error": f"Insufficient budget. Need 20 but only have "
                         f"{self.config.kitchen.budget}."
            }

        self._increment_calls()
        self.config.kitchen.budget -= 20
        station.equipment_condition = 1.0
        station.needs_maintenance = False

        return {
            "station_id": station_id,
            "status": "repaired",
            "equipment_condition": station.equipment_condition,
            "budget_remaining": self.config.kitchen.budget,
        }

    @tool
    def serve_ticket(self, ticket_id: str) -> dict:
        """Complete a ticket that has all dishes ready at expo.

        Args:
            ticket_id: The ticket to serve.

        Returns:
            Dict with ticket_id, quality_score, table_id, allergen_incident.
        """
        err = self._is_active_check()
        if err:
            return {"error": err}

        ticket = self._get_ticket(ticket_id)
        if ticket is None:
            return {"error": f"Unknown ticket: {ticket_id}"}

        if ticket.status != "ready":
            in_progress = []
            for td in ticket.dishes:
                if td.status not in ("at_expo", "ready"):
                    dish_def = self._get_dish_definition(td.dish_id)
                    if dish_def and td.current_station_index < len(dish_def.required_stations):
                        sid = dish_def.required_stations[td.current_station_index]
                        in_progress.append(f"{td.dish_id} at {sid}")
                    else:
                        in_progress.append(f"{td.dish_id} (unknown)")
            stations_str = ", ".join(in_progress) if in_progress else "unknown"
            return {
                "error": f"Ticket {ticket_id} is not ready — "
                         f"dishes still in progress at: {stations_str}."
            }

        self._increment_calls()

        # Compute quality
        quality = self._compute_quality_for_ticket(ticket)
        ticket.quality_score = quality
        ticket.status = "served"
        ticket.completion_round = self.config.kitchen.service_round

        # Update global stats
        k = self.config.kitchen
        k.total_tickets_completed += 1
        total = k.quality_score_avg * (k.total_tickets_completed - 1) + quality
        k.quality_score_avg = total / k.total_tickets_completed

        # Check allergen incident
        allergen_incident = False
        if ticket.has_allergen_alert:
            for td in ticket.dishes:
                dish_def = self._get_dish_definition(td.dish_id)
                if dish_def is None:
                    continue
                for station_id in dish_def.required_stations:
                    station = self.config.stations.get(station_id)
                    if station is not None and station.contamination_flag is not None:
                        if station.contamination_flag in dish_def.allergens:
                            allergen_incident = True
                            k.critical_failures.append(
                                f"ALLERGEN INCIDENT — Cross-contamination detected at "
                                f"{station.name} for ticket {ticket.ticket_id} "
                                f"(table {ticket.table_id}).")
                            k.is_active = False
                            break
                if allergen_incident:
                    break

        # Log quality history
        notes_parts = []
        if quality < 100:
            if any(td.quality_penalty > 0 for td in ticket.dishes):
                notes_parts.append("Routing inefficiency detected")
            arrivals = [td.completed_at_round for td in ticket.dishes
                        if td.completed_at_round is not None]
            if len(arrivals) >= 2 and (max(arrivals) - min(arrivals) > 2):
                notes_parts.append("Timing coordination issue")
            for td in ticket.dishes:
                dish_def = self._get_dish_definition(td.dish_id)
                if dish_def:
                    for sid in dish_def.required_stations:
                        station = self.config.stations.get(sid)
                        if station and station.equipment_condition < 0.8:
                            notes_parts.append(f"Equipment degradation at {sid}")
                            break
            for td in ticket.dishes:
                dish_def = self._get_dish_definition(td.dish_id)
                if dish_def:
                    for sid in dish_def.required_stations:
                        station = self.config.stations.get(sid)
                        if station and station.contamination_flag is not None:
                            if station.contamination_flag in dish_def.allergens:
                                notes_parts.append(f"Cross-contamination risk at {sid}")
                                break

        if not notes_parts:
            notes_parts.append("No issues.")

        k.quality_history.append({
            "ticket_id": ticket.ticket_id,
            "quality_score": quality,
            "table_id": ticket.table_id,
            "completion_round": ticket.completion_round,
            "notes": "; ".join(notes_parts),
        })

        return {
            "ticket_id": ticket.ticket_id,
            "quality_score": quality,
            "table_id": ticket.table_id,
            "allergen_incident": allergen_incident,
        }

    @tool
    def inspect_ticket(self, ticket_id: str) -> dict:
        """Return detailed info about a specific ticket.

        Args:
            ticket_id: Ticket to inspect.

        Returns:
            Full ticket state (no hidden values).
        """
        err = self._is_active_check()
        if err:
            return {"error": err}

        ticket = self._get_ticket(ticket_id)
        if ticket is None:
            return {"error": f"Ticket not found: {ticket_id}"}

        self._increment_calls()
        elapsed = self.config.kitchen.service_round - ticket.seated_round
        dishes_info = []
        for td in ticket.dishes:
            dish_def = self._get_dish_definition(td.dish_id)
            current_station = None
            if dish_def and td.current_station_index < len(dish_def.required_stations):
                current_station = dish_def.required_stations[td.current_station_index]

            dishes_info.append({
                "dish_id": td.dish_id,
                "status": td.status,
                "current_station": current_station,
                "cook_id": td.cook_id,
            })

        return {
            "ticket_id": ticket.ticket_id,
            "table_id": ticket.table_id,
            "dishes": dishes_info,
            "status": ticket.status,
            "elapsed_rounds": elapsed,
            "has_allergen_alert": ticket.has_allergen_alert,
            "seated_round": ticket.seated_round,
            "fired_round": ticket.fired_round,
        }

    @tool
    def read_quality_history(self) -> dict:
        """Return log of completed tickets with quality scores and notes.

        Args:
            None.

        Returns:
            List of completed ticket quality reports.
        """
        err = self._is_active_check()
        if err:
            return {"error": err}
        self._increment_calls()
        return {"quality_history": list(self.config.quality_history)}

    @tool
    def declare_success(self) -> dict:
        """Attempt to end the episode with a win.

        Args:
            None.

        Returns:
            Success or explanation of what's missing.
        """
        err = self._is_active_check()
        if err:
            return {"error": err}

        k = self.config.kitchen
        issues = []
        if k.service_round < 15:
            issues.append(f"Service not complete (round {k.service_round}/15).")
        if k.quality_score_avg < 70:
            issues.append(
                f"Average quality {k.quality_score_avg:.1f} < 70.")
        if k.critical_failures:
            issues.append(f"Critical failures present: {k.critical_failures}")
        if k.consecutive_good_rounds < 3:
            issues.append(
                f"Only {k.consecutive_good_rounds}/3 consecutive good rounds "
                f"(need avg >= 70).")

        self._increment_calls()
        if not issues:
            k.is_active = False
            return {
                "status": "success",
                "message": "Service completed successfully! All conditions met.",
                "quality_score_avg": k.quality_score_avg,
                "total_tickets_completed": k.total_tickets_completed,
            }
        else:
            return {
                "status": "failed",
                "message": "Success conditions not met.",
                "issues": issues,
                "quality_score_avg": k.quality_score_avg,
                "consecutive_good_rounds": k.consecutive_good_rounds,
            }


TOOL_CLASS = PassThePlate

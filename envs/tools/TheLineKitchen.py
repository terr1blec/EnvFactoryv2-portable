"""
TheLineKitchen — A professional kitchen management environment.

Database Schema (Pydantic v2) and Environment Class.
"""
from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Set, Tuple
import random

from src.utils.decorator import tool

# =============================================================================
# DATABASE SCHEMA
# =============================================================================

class HeatZone(BaseModel):
    """A single heating zone on a piece of equipment."""
    set_temp: float = Field(default=0.0, description="Temperature set by the assistant (°F)")
    actual_temp: float = Field(default=0.0, description="Real temperature: set_temp + calibration_offset")
    calibration_offset: float = Field(default=0.0, ge=-50.0, le=50.0, description="Hidden per-zone offset")
    temp_stability: float = Field(default=1.0, ge=0.0, le=1.0, description="Hidden stability (0.0–1.0)")

class Equipment(BaseModel):
    """A piece of kitchen equipment with heating zones."""
    equip_id: str = Field(default="", description="Unique equipment identifier")
    station: str = Field(default="", description="Station this equipment belongs to")
    type: str = Field(default="", description="One of: range, grill, fryer, flat_top, cold_table")
    heat_zones: Dict[str, HeatZone] = Field(default_factory=dict, description="Zone-name → HeatZone mapping")
    usage_counter: int = Field(default=0, ge=0, description="Total ticks of active use")
    needs_maintenance: bool = Field(default=False, description="Hidden flag: when true, offset doubles and stability halves")
    oil_quality: float = Field(default=1.0, ge=0.0, le=1.0, description="Hidden fryer oil quality (1.0 pristine → 0.0 acrid)")
    maintenance_threshold: int = Field(default=50, description="Hidden threshold for needs_maintenance")

class ActiveItem(BaseModel):
    """An item currently being cooked at a station."""
    item_name: str = Field(default="", description="Name of the menu item")
    recipe_name: str = Field(default="", description="Recipe name")
    start_tick: int = Field(default=0, ge=0, description="Tick when cooking started")
    target_temp: float = Field(default=0.0, description="Target internal temperature (°F)")
    current_temp: float = Field(default=70.0, description="Current internal temperature (°F)")
    removed_from_heat: bool = Field(default=False, description="Whether removed from heat source")
    carryover_remaining: int = Field(default=0, description="Ticks of carryover cooking remaining (0–2)")
    carryover_rate: float = Field(default=0.0, description="Temperature rise per tick from carryover")
    overcooked: bool = Field(default=False, description="Flagged as overcooked (>15°F above target)")

class MiseEnPlace(BaseModel):
    """A batch of prepped ingredient."""
    batch_id: str = Field(default="", description="Auto-generated batch ID")
    ingredient_name: str = Field(default="", description="Name of the ingredient")
    quantity: float = Field(default=1.0, ge=0.1, le=10.0, description="Units available")
    prep_tick: int = Field(default=0, ge=0, description="Tick when prepped")
    freshness: float = Field(default=1.0, ge=0.0, le=1.0, description="Hidden freshness (0.0–1.0)")
    storage_condition: str = Field(default="station", description="'station' (room temp) or 'reach_in' (refrigerated)")

class Station(BaseModel):
    """A kitchen station with equipment and mise en place."""
    station_id: str = Field(default="", description="Station identifier")
    equipment: Equipment = Field(default_factory=Equipment, description="Equipment at this station")
    mise_en_place: List[MiseEnPlace] = Field(default_factory=list, description="Prepped ingredient batches")
    current_load: int = Field(default=0, ge=0, description="Items currently cooking")
    max_capacity: int = Field(default=3, description="Maximum concurrent items (hidden constraint)")
    active_items: List[ActiveItem] = Field(default_factory=list, description="Items being cooked")

class IngredientData(BaseModel):
    """An ingredient in the catalog."""
    name: str = Field(default="", description="Ingredient name")
    category: str = Field(default="", description="Category: protein, vegetable, dairy, grain, spice, sauce, oil")
    base_freshness_decay: float = Field(default=1.0, ge=0.1, le=10.0, description="Hidden decay rate per tick")
    storage: str = Field(default="dry", description="Storage type: dry, cold, frozen")
    flavor_compounds: List[str] = Field(default_factory=list, description="Hidden flavor compound IDs")
    size_class: str = Field(default="medium", description="Hidden size class: small, medium, large")
    target_doneness_temp: Dict[str, float] = Field(default_factory=dict, description="Hidden doneness → target temp mapping")
    visible_description: str = Field(default="", description="Visible qualitative description")

class RecipeIngredient(BaseModel):
    """An ingredient entry in a recipe."""
    ingredient_name: str = Field(default="", description="Ingredient name")
    quantity: float = Field(default=1.0, ge=0.0, description="Quantity required")

class RecipeData(BaseModel):
    """A menu recipe."""
    name: str = Field(default="", description="Recipe name")
    station: str = Field(default="", description="Primary station")
    ingredients: List[RecipeIngredient] = Field(default_factory=list, description="Required ingredients")
    base_prep_time: int = Field(default=1, ge=0, description="Visible prep time (ticks)")
    base_cook_time: int = Field(default=0, ge=0, description="Hidden cook time (ticks)")
    cook_method: str = Field(default="", description="grill, pan_sear, deep_fry, assemble")
    target_temp: float = Field(default=0.0, description="Hidden target internal temp (°F)")
    flavor_synergy_score: float = Field(default=1.0, ge=0.0, le=1.5, description="Hidden synergy multiplier")
    flavor_clash_penalty: float = Field(default=0.0, ge=0.0, le=0.5, description="Hidden clash penalty")
    description: str = Field(default="", description="Visible description")

class TicketItem(BaseModel):
    """An item on an order ticket."""
    item_name: str = Field(default="", description="Menu item name")
    recipe_name: str = Field(default="", description="Recipe name")
    station: str = Field(default="", description="Station to cook at")
    modifiers: str = Field(default="", description="Modifiers (e.g., 'medium_rare')")
    status: str = Field(default="pending", description="pending, cooking, plated, served")
    expected_doneness: Optional[str] = Field(default=None, description="Hidden: customer-expected doneness for proteins")

class CourseGroup(BaseModel):
    """A course within a ticket."""
    course: int = Field(default=1, ge=1, description="Course number")
    items: List[str] = Field(default_factory=list, description="Item names in this course")

class OrderTicket(BaseModel):
    """A customer order ticket."""
    ticket_id: str = Field(default="", description="Ticket ID, e.g., T-001")
    table_id: str = Field(default="", description="Table ID, e.g., Table-4")
    arrival_tick: int = Field(default=0, ge=0, description="Tick when arrived")
    items: List[TicketItem] = Field(default_factory=list, description="Items on the ticket")
    courses: List[CourseGroup] = Field(default_factory=list, description="Course groupings")
    customer_patience: int = Field(default=18, ge=10, le=25, description="Hidden max wait ticks")
    wait_time: int = Field(default=0, ge=0, description="Total wait time in ticks")
    status: str = Field(default="pending", description="pending, in_progress, ready, served")

class Kitchen(BaseModel):
    """Main kitchen state."""
    kitchen_id: str = Field(default="TheLineKitchen", description="Fixed identifier")
    phase: str = Field(default="prep", description="Current phase: prep, service, closed")
    tick: int = Field(default=0, ge=0, description="Discrete time counter")
    reputation: float = Field(default=100.0, ge=0.0, le=100.0, description="Running reputation (0–100)")
    service_tickets_handled: int = Field(default=0, ge=0, description="Tickets fully served")
    total_quality_score: float = Field(default=0.0, description="Sum of dish quality scores")
    ticket_queue: List[str] = Field(default_factory=list, description="Ticket IDs awaiting attention")
    active_tickets: List[str] = Field(default_factory=list, description="Ticket IDs being worked on")
    completed_tickets: List[str] = Field(default_factory=list, description="Ticket IDs fully served")
    cook_skill: int = Field(default=3, ge=1, le=5, description="Crew skill level (1–5)")
    notes: List[str] = Field(default_factory=list, description="Free-text notes")

class TicketItemQuality(BaseModel):
    """Stores quality score for a plated ticket item."""
    ticket_id: str = Field(default="", description="Ticket ID")
    item_name: str = Field(default="", description="Item name")
    quality: float = Field(default=0.0, ge=0.0, le=10.0, description="Quality score")


class TheLineKitchenState(BaseModel):
    """Top-level model holding the complete kitchen state."""
    kitchen: Kitchen = Field(default_factory=Kitchen, description="Kitchen state")
    stations: Dict[str, Station] = Field(default_factory=dict, description="Station-ID → Station")
    ingredients_catalog: Dict[str, IngredientData] = Field(default_factory=dict, description="Ingredient name → data")
    recipes_catalog: Dict[str, RecipeData] = Field(default_factory=dict, description="Recipe name → data")
    tickets: Dict[str, OrderTicket] = Field(default_factory=dict, description="Ticket-ID → OrderTicket")
    pantry: Dict[str, float] = Field(default_factory=dict, description="Ingredient → available quantity")
    batch_counter: int = Field(default=0, description="Counter for generating batch IDs")
    ticket_counter: int = Field(default=0, description="Counter for generating ticket IDs")
    last_action_tick: int = Field(default=-1, description="Tick when last prep/oil-change occurred (for cooldown)")
    service_started: bool = Field(default=False, description="Whether start_service() has been called")
    ticket_schedule_index: int = Field(default=0, description="Index into ticket schedule for deterministic arrival")
    item_qualities: List[TicketItemQuality] = Field(default_factory=list, description="Record of plated item quality scores")

DATABASE_SCHEMA = [
    HeatZone, Equipment, ActiveItem, MiseEnPlace, Station,
    IngredientData, RecipeIngredient, RecipeData,
    TicketItem, CourseGroup, OrderTicket, Kitchen,
    TheLineKitchenState,
]

# =============================================================================
# CONSTANTS — Reference Data
# =============================================================================

# Flavor compound definitions for synergy computation
# Explicit synergy pairs (complementary regardless of compound overlap)
SYNERGY_PAIRS: Set[Tuple[str, str]] = {
    ("ribeye_steak", "mushrooms"),
    ("tomato", "olive_oil"),
    ("lemon", "herbs"),
    ("salmon_fillet", "lemon"),
    ("chicken_breast", "mushrooms"),
    ("potatoes", "olive_oil"),
}

# Known clash pairs (strongly opposing profiles)
CLASH_PAIRS: Set[Tuple[str, str]] = {
    ("salmon_fillet", "parmesan"),
    ("ribeye_steak", "lemon"),
    ("fish_fillet", "bell_pepper"),
}

_INITIAL_INGREDIENTS = {
    "ribeye_steak": {
        "category": "protein", "base_freshness_decay": 1.2, "storage": "cold",
        "size_class": "large",
        "target_doneness_temp": {"rare": 120.0, "medium_rare": 130.0, "medium": 140.0, "well": 155.0},
        "flavor_compounds": ["FC001", "FC002", "FC003", "FC004"],
        "visible_description": "A thick-cut, well-marbled ribeye steak with a rich, beefy aroma and subtle grassy notes.",
    },
    "chicken_breast": {
        "category": "protein", "base_freshness_decay": 1.5, "storage": "cold",
        "size_class": "medium",
        "target_doneness_temp": {"rare": 155.0, "medium_rare": 160.0, "medium": 165.0, "well": 175.0},
        "flavor_compounds": ["FC001", "FC005", "FC006"],
        "visible_description": "A boneless, skinless chicken breast, lean and mild-flavored with a clean aroma.",
    },
    "salmon_fillet": {
        "category": "protein", "base_freshness_decay": 1.3, "storage": "cold",
        "size_class": "medium",
        "target_doneness_temp": {"rare": 115.0, "medium_rare": 125.0, "medium": 135.0, "well": 145.0},
        "flavor_compounds": ["FC007", "FC008", "FC009", "FC010"],
        "visible_description": "A fresh Atlantic salmon fillet with vibrant orange flesh and a clean, briny scent.",
    },
    "fish_fillet": {
        "category": "protein", "base_freshness_decay": 1.4, "storage": "cold",
        "size_class": "medium",
        "target_doneness_temp": {"rare": 120.0, "medium_rare": 130.0, "medium": 140.0, "well": 150.0},
        "flavor_compounds": ["FC007", "FC009", "FC011"],
        "visible_description": "A white, flaky fish fillet with a mild, delicate flavor and faint oceanic aroma.",
    },
    "ground_beef_burger": {
        "category": "protein", "base_freshness_decay": 1.8, "storage": "cold",
        "size_class": "medium",
        "target_doneness_temp": {"rare": 125.0, "medium_rare": 135.0, "medium": 145.0, "well": 160.0},
        "flavor_compounds": ["FC001", "FC002", "FC003"],
        "visible_description": "Freshly ground beef chuck, bright red with a rich, meaty smell.",
    },
    "romaine_lettuce": {
        "category": "vegetable", "base_freshness_decay": 4.5, "storage": "cold",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC012", "FC013"],
        "visible_description": "Crisp, elongated romaine hearts with vibrant green leaves and a slightly bitter edge.",
    },
    "mixed_greens": {
        "category": "vegetable", "base_freshness_decay": 5.0, "storage": "cold",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC012", "FC013", "FC014"],
        "visible_description": "A delicate blend of baby lettuces, arugula, and spinach with peppery notes.",
    },
    "zucchini": {
        "category": "vegetable", "base_freshness_decay": 2.0, "storage": "cold",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC015", "FC016"],
        "visible_description": "Firm dark-green summer squash with a mild, slightly sweet flavor.",
    },
    "bell_pepper": {
        "category": "vegetable", "base_freshness_decay": 2.5, "storage": "cold",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC015", "FC017", "FC018"],
        "visible_description": "A bright red bell pepper, crisp and juicy with sweet vegetal notes.",
    },
    "eggplant": {
        "category": "vegetable", "base_freshness_decay": 2.0, "storage": "cold",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC015", "FC016", "FC019"],
        "visible_description": "A glossy purple eggplant with a spongy texture and mild, earthy flavor.",
    },
    "mushrooms": {
        "category": "vegetable", "base_freshness_decay": 2.0, "storage": "cold",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC020", "FC003", "FC021"],
        "visible_description": "Earthy cremini mushrooms with a deep, umami-rich aroma.",
    },
    "onion": {
        "category": "vegetable", "base_freshness_decay": 3.0, "storage": "cold",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC022", "FC023"],
        "visible_description": "A firm yellow onion with a pungent, sharp aroma and papery skin.",
    },
    "tomato": {
        "category": "vegetable", "base_freshness_decay": 3.5, "storage": "cold",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC013", "FC024"],
        "visible_description": "Ripe Roma tomatoes, deep red and fragrant with sun-ripened sweetness.",
    },
    "lemon": {
        "category": "vegetable", "base_freshness_decay": 3.0, "storage": "cold",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC025", "FC026"],
        "visible_description": "Bright yellow lemons with a zesty, citrus-forward aroma.",
    },
    "potatoes": {
        "category": "vegetable", "base_freshness_decay": 0.5, "storage": "dry",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC027", "FC028"],
        "visible_description": "Sturdy Russet potatoes with earthy, starchy flesh and rough brown skin.",
    },
    "butter": {
        "category": "dairy", "base_freshness_decay": 1.0, "storage": "cold",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC029", "FC030"],
        "visible_description": "Creamy unsalted butter, pale gold with a rich, milky fragrance.",
    },
    "cream": {
        "category": "dairy", "base_freshness_decay": 0.8, "storage": "cold",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC029", "FC030", "FC031"],
        "visible_description": "Thick heavy cream, velvety smooth with a luscious dairy sweetness.",
    },
    "parmesan": {
        "category": "dairy", "base_freshness_decay": 1.5, "storage": "cold",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC032", "FC033", "FC034"],
        "visible_description": "Aged Parmigiano-Reggiano with a crystalline texture and nutty, savory depth.",
    },
    "herbs": {
        "category": "spice", "base_freshness_decay": 2.0, "storage": "dry",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC035", "FC036"],
        "visible_description": "A fragrant bouquet of fresh thyme, rosemary, and parsley with an herbal aroma.",
    },
    "olive_oil": {
        "category": "oil", "base_freshness_decay": 0.3, "storage": "dry",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC015", "FC037"],
        "visible_description": "Golden extra-virgin olive oil with a peppery finish and fruity notes.",
    },
    # Additional ingredients needed for recipes
    "salt": {
        "category": "spice", "base_freshness_decay": 0.1, "storage": "dry",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC038"],
        "visible_description": "Fine sea salt, pure and clean with a bright salinity.",
    },
    "pepper": {
        "category": "spice", "base_freshness_decay": 1.0, "storage": "dry",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC039"],
        "visible_description": "Freshly cracked black peppercorns with a pungent, piney heat.",
    },
    "bun": {
        "category": "grain", "base_freshness_decay": 1.5, "storage": "dry",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC040", "FC041"],
        "visible_description": "A soft, toasted brioche bun, golden and slightly sweet.",
    },
    "croutons": {
        "category": "grain", "base_freshness_decay": 1.0, "storage": "dry",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC040", "FC041"],
        "visible_description": "Crispy, garlic-rubbed croutons with a satisfying crunch.",
    },
    "caesar_dressing": {
        "category": "sauce", "base_freshness_decay": 2.0, "storage": "cold",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC044", "FC045"],
        "visible_description": "Creamy Caesar dressing with anchovy, garlic, and lemon notes.",
    },
    "flour": {
        "category": "grain", "base_freshness_decay": 0.5, "storage": "dry",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC046"],
        "visible_description": "All-purpose wheat flour, fine and powdery with a neutral aroma.",
    },
    "eggs": {
        "category": "dairy", "base_freshness_decay": 1.5, "storage": "cold",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC047", "FC048"],
        "visible_description": "Farm-fresh large eggs with rich orange yolks.",
    },
    "breadcrumbs": {
        "category": "grain", "base_freshness_decay": 0.5, "storage": "dry",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC049"],
        "visible_description": "Panko breadcrumbs, light and flaky with a golden toast.",
    },
    "cooking_oil": {
        "category": "oil", "base_freshness_decay": 0.3, "storage": "dry",
        "size_class": "small",
        "target_doneness_temp": {},
        "flavor_compounds": ["FC042", "FC043"],
        "visible_description": "Neutral vegetable oil with a high smoke point, odorless and clear.",
    },
}

_INITIAL_RECIPES = {
    "Grilled Ribeye": {
        "station": "grill",
        "ingredients": [
            {"ingredient_name": "ribeye_steak", "quantity": 1.0},
            {"ingredient_name": "salt", "quantity": 0.1},
            {"ingredient_name": "pepper", "quantity": 0.1},
            {"ingredient_name": "olive_oil", "quantity": 0.2},
        ],
        "base_prep_time": 1,
        "base_cook_time": 4,
        "cook_method": "grill",
        "target_temp": 130.0,
        "description": "A beautifully seared ribeye steak, charred on the outside and perfectly pink within.",
    },
    "Pan-Seared Salmon": {
        "station": "saute",
        "ingredients": [
            {"ingredient_name": "salmon_fillet", "quantity": 1.0},
            {"ingredient_name": "butter", "quantity": 0.3},
            {"ingredient_name": "lemon", "quantity": 0.5},
            {"ingredient_name": "herbs", "quantity": 0.1},
        ],
        "base_prep_time": 1,
        "base_cook_time": 3,
        "cook_method": "pan_sear",
        "target_temp": 125.0,
        "description": "Pan-seared salmon fillet with a crispy skin, finished with brown butter and fresh herbs.",
    },
    "Classic Burger": {
        "station": "grill",
        "ingredients": [
            {"ingredient_name": "ground_beef_burger", "quantity": 1.0},
            {"ingredient_name": "bun", "quantity": 1.0},
            {"ingredient_name": "romaine_lettuce", "quantity": 0.2},
            {"ingredient_name": "tomato", "quantity": 0.3},
            {"ingredient_name": "onion", "quantity": 0.2},
        ],
        "base_prep_time": 2,
        "base_cook_time": 3,
        "cook_method": "grill",
        "target_temp": 155.0,
        "description": "A classic grilled burger with all the fixings — juicy, hearty, and satisfying.",
    },
    "French Fries": {
        "station": "fry",
        "ingredients": [
            {"ingredient_name": "potatoes", "quantity": 2.0},
            {"ingredient_name": "salt", "quantity": 0.1},
            {"ingredient_name": "cooking_oil", "quantity": 0.5},
        ],
        "base_prep_time": 2,
        "base_cook_time": 3,
        "cook_method": "deep_fry",
        "target_temp": 0.0,
        "description": "Crispy golden fries, perfectly salted and served hot.",
    },
    "Caesar Salad": {
        "station": "cold_prep",
        "ingredients": [
            {"ingredient_name": "romaine_lettuce", "quantity": 1.0},
            {"ingredient_name": "parmesan", "quantity": 0.3},
            {"ingredient_name": "croutons", "quantity": 0.5},
            {"ingredient_name": "caesar_dressing", "quantity": 0.3},
        ],
        "base_prep_time": 1,
        "base_cook_time": 0,
        "cook_method": "assemble",
        "target_temp": 0.0,
        "description": "Crisp romaine tossed in house-made Caesar dressing, topped with shaved parmesan and croutons.",
    },
    "Mushroom Chicken": {
        "station": "saute",
        "ingredients": [
            {"ingredient_name": "chicken_breast", "quantity": 1.0},
            {"ingredient_name": "mushrooms", "quantity": 0.5},
            {"ingredient_name": "cream", "quantity": 0.3},
            {"ingredient_name": "butter", "quantity": 0.2},
            {"ingredient_name": "herbs", "quantity": 0.1},
        ],
        "base_prep_time": 2,
        "base_cook_time": 4,
        "cook_method": "pan_sear",
        "target_temp": 165.0,
        "description": "Pan-seared chicken breast in a creamy mushroom sauce with fresh thyme.",
    },
    "Fried Fish & Chips": {
        "station": "fry",
        "ingredients": [
            {"ingredient_name": "fish_fillet", "quantity": 1.0},
            {"ingredient_name": "potatoes", "quantity": 2.0},
            {"ingredient_name": "flour", "quantity": 0.3},
            {"ingredient_name": "eggs", "quantity": 1.0},
            {"ingredient_name": "breadcrumbs", "quantity": 0.3},
            {"ingredient_name": "cooking_oil", "quantity": 0.5},
        ],
        "base_prep_time": 3,
        "base_cook_time": 4,
        "cook_method": "deep_fry",
        "target_temp": 145.0,
        "description": "Beer-battered cod fillets fried golden, served with thick-cut chips and tartar sauce.",
    },
    "Grilled Vegetable Plate": {
        "station": "grill",
        "ingredients": [
            {"ingredient_name": "zucchini", "quantity": 0.5},
            {"ingredient_name": "bell_pepper", "quantity": 0.5},
            {"ingredient_name": "eggplant", "quantity": 0.5},
            {"ingredient_name": "olive_oil", "quantity": 0.3},
            {"ingredient_name": "herbs", "quantity": 0.1},
        ],
        "base_prep_time": 2,
        "base_cook_time": 3,
        "cook_method": "grill",
        "target_temp": 0.0,
        "description": "A colorful medley of grilled seasonal vegetables, lightly charred and herb-infused.",
    },
}

_INITIAL_STATIONS = {
    "grill": {
        "station_id": "grill",
        "equipment": {
            "equip_id": "grill_range",
            "station": "grill",
            "type": "grill",
            "heat_zones": {
                "left": {"set_temp": 0.0, "actual_temp": 0.0, "calibration_offset": -15.0, "temp_stability": 1.0},
                "center": {"set_temp": 0.0, "actual_temp": 0.0, "calibration_offset": 5.0, "temp_stability": 1.0},
                "right": {"set_temp": 0.0, "actual_temp": 0.0, "calibration_offset": -25.0, "temp_stability": 1.0},
            },
            "usage_counter": 0,
            "needs_maintenance": False,
            "oil_quality": 1.0,
            "maintenance_threshold": 50,
        },
        "max_capacity": 3,
    },
    "saute": {
        "station_id": "saute",
        "equipment": {
            "equip_id": "saute_range",
            "station": "saute",
            "type": "flat_top",
            "heat_zones": {
                "burner_1": {"set_temp": 0.0, "actual_temp": 0.0, "calibration_offset": 10.0, "temp_stability": 1.0},
                "burner_2": {"set_temp": 0.0, "actual_temp": 0.0, "calibration_offset": -5.0, "temp_stability": 1.0},
                "burner_3": {"set_temp": 0.0, "actual_temp": 0.0, "calibration_offset": 20.0, "temp_stability": 1.0},
                "burner_4": {"set_temp": 0.0, "actual_temp": 0.0, "calibration_offset": 0.0, "temp_stability": 1.0},
            },
            "usage_counter": 0,
            "needs_maintenance": False,
            "oil_quality": 1.0,
            "maintenance_threshold": 45,
        },
        "max_capacity": 4,
    },
    "fry": {
        "station_id": "fry",
        "equipment": {
            "equip_id": "deep_fryer",
            "station": "fry",
            "type": "fryer",
            "heat_zones": {
                "vat_1": {"set_temp": 0.0, "actual_temp": 0.0, "calibration_offset": -10.0, "temp_stability": 1.0},
                "vat_2": {"set_temp": 0.0, "actual_temp": 0.0, "calibration_offset": 15.0, "temp_stability": 1.0},
            },
            "usage_counter": 0,
            "needs_maintenance": False,
            "oil_quality": 1.0,
            "maintenance_threshold": 40,
        },
        "max_capacity": 2,
    },
    "cold_prep": {
        "station_id": "cold_prep",
        "equipment": {
            "equip_id": "prep_table",
            "station": "cold_prep",
            "type": "cold_table",
            "heat_zones": {
                "surface": {"set_temp": 0.0, "actual_temp": 0.0, "calibration_offset": 3.0, "temp_stability": 1.0},
            },
            "usage_counter": 0,
            "needs_maintenance": False,
            "oil_quality": 1.0,
            "maintenance_threshold": 60,
        },
        "max_capacity": 3,
    },
}

# Initial pantry quantities
_INITIAL_PANTRY = {
    "ribeye_steak": 10.0,
    "chicken_breast": 10.0,
    "salmon_fillet": 10.0,
    "fish_fillet": 10.0,
    "ground_beef_burger": 10.0,
    "romaine_lettuce": 10.0,
    "mixed_greens": 10.0,
    "zucchini": 10.0,
    "bell_pepper": 10.0,
    "eggplant": 10.0,
    "mushrooms": 10.0,
    "onion": 10.0,
    "tomato": 10.0,
    "lemon": 10.0,
    "potatoes": 20.0,
    "butter": 10.0,
    "cream": 10.0,
    "parmesan": 10.0,
    "herbs": 10.0,
    "olive_oil": 10.0,
    "salt": 10.0,
    "pepper": 10.0,
    "bun": 10.0,
    "croutons": 10.0,
    "caesar_dressing": 10.0,
    "flour": 10.0,
    "eggs": 12.0,
    "breadcrumbs": 10.0,
    "cooking_oil": 10.0,
}

# Ticket schedule: tick → list of ticket definitions
# Deterministic tickets for the service
_TICKET_SCHEDULE = [
    # (arrival_tick, ticket_data)
    (1, {
        "ticket_id": "T-001",
        "table_id": "Table-4",
        "customer_patience": 18,
        "courses": [{"course": 1, "items": ["Caesar Salad"]}],
        "items": [
            {"item_name": "Caesar Salad", "recipe_name": "Caesar Salad", "station": "cold_prep",
             "modifiers": "", "expected_doneness": None},
        ],
    }),
    (3, {
        "ticket_id": "T-002",
        "table_id": "Table-7",
        "customer_patience": 20,
        "courses": [{"course": 2, "items": ["Grilled Ribeye"]}],
        "items": [
            {"item_name": "Grilled Ribeye", "recipe_name": "Grilled Ribeye", "station": "grill",
             "modifiers": "", "expected_doneness": "medium_rare"},
        ],
    }),
    (5, {
        "ticket_id": "T-003",
        "table_id": "Table-4",
        "customer_patience": 22,
        "courses": [{"course": 2, "items": ["Grilled Ribeye", "French Fries"]}],
        "items": [
            {"item_name": "Grilled Ribeye", "recipe_name": "Grilled Ribeye", "station": "grill",
             "modifiers": "", "expected_doneness": "medium"},
            {"item_name": "French Fries", "recipe_name": "French Fries", "station": "fry",
             "modifiers": "", "expected_doneness": None},
        ],
    }),
    (7, {
        "ticket_id": "T-004",
        "table_id": "Table-2",
        "customer_patience": 16,
        "courses": [
            {"course": 1, "items": ["Caesar Salad"]},
            {"course": 2, "items": ["Pan-Seared Salmon"]},
        ],
        "items": [
            {"item_name": "Caesar Salad", "recipe_name": "Caesar Salad", "station": "cold_prep",
             "modifiers": "", "expected_doneness": None},
            {"item_name": "Pan-Seared Salmon", "recipe_name": "Pan-Seared Salmon", "station": "saute",
             "modifiers": "", "expected_doneness": "medium"},
        ],
    }),
    (9, {
        "ticket_id": "T-005",
        "table_id": "Table-5",
        "customer_patience": 15,
        "courses": [{"course": 1, "items": ["French Fries"]}, {"course": 2, "items": ["Classic Burger"]}],
        "items": [
            {"item_name": "French Fries", "recipe_name": "French Fries", "station": "fry",
             "modifiers": "", "expected_doneness": None},
            {"item_name": "Classic Burger", "recipe_name": "Classic Burger", "station": "grill",
             "modifiers": "", "expected_doneness": "medium"},
        ],
    }),
    (12, {
        "ticket_id": "T-006",
        "table_id": "Table-3",
        "customer_patience": 19,
        "courses": [{"course": 2, "items": ["Mushroom Chicken", "Grilled Vegetable Plate"]}],
        "items": [
            {"item_name": "Mushroom Chicken", "recipe_name": "Mushroom Chicken", "station": "saute",
             "modifiers": "", "expected_doneness": "medium"},
            {"item_name": "Grilled Vegetable Plate", "recipe_name": "Grilled Vegetable Plate", "station": "grill",
             "modifiers": "", "expected_doneness": None},
        ],
    }),
    (15, {
        "ticket_id": "T-007",
        "table_id": "Table-8",
        "customer_patience": 24,
        "courses": [{"course": 2, "items": ["Fried Fish & Chips"]}],
        "items": [
            {"item_name": "Fried Fish & Chips", "recipe_name": "Fried Fish & Chips", "station": "fry",
             "modifiers": "", "expected_doneness": "medium"},
        ],
    }),
]

# Helper to normalize pair ordering
def _normalize_pair(a: str, b: str) -> Tuple[str, str]:
    return (a, b) if a <= b else (b, a)

# Compute synergy and clash scores for each recipe
def _compute_recipe_flavor_scores(recipe_name: str, ingredients_list: List[dict],
                                  catalog: Dict[str, IngredientData]) -> Tuple[float, float]:
    """Compute flavor_synergy_score and flavor_clash_penalty for a recipe."""
    names = [ing["ingredient_name"] for ing in ingredients_list]
    seen_pairs: Set[Tuple[str, str]] = set()
    synergy_bonus = 0.0
    clash_penalty = 0.0

    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = names[i], names[j]
            pair = _normalize_pair(a, b)
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)

            ing_a = catalog.get(a)
            ing_b = catalog.get(b)
            if ing_a is None or ing_b is None:
                continue

            # Compound-based synergy: shared compounds
            set_a = set(ing_a.flavor_compounds)
            set_b = set(ing_b.flavor_compounds)
            shared = set_a & set_b
            if len(shared) >= 2:
                synergy_bonus += 0.1

            # Explicit synergy pairs
            if pair in SYNERGY_PAIRS:
                synergy_bonus += 0.2

            # Clash pairs
            if pair in CLASH_PAIRS:
                clash_penalty += 0.25

    synergy_score = min(1.0 + synergy_bonus, 1.5)
    clash = min(clash_penalty, 0.5)
    return synergy_score, clash


# =============================================================================
# ENVIRONMENT CLASS
# =============================================================================

class TheLineKitchen:
    """A professional kitchen management environment.

    The assistant acts as Executive Chef running dinner service, managing
    four stations (Grill, Sauté, Fry, Cold Prep), prepping ingredients,
    cooking items, and assembling plates while discovering hidden mechanics
    (equipment drift, carryover cooking, flavor compatibility, freshness decay,
    station capacity bottlenecks).
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = TheLineKitchenState(**config)
        if not self.config.stations:
            self._initialize_defaults()

    def _initialize_defaults(self) -> None:
        """Populate the default state with all reference data."""
        # Build ingredient catalog
        catalog = {}
        for name, data in _INITIAL_INGREDIENTS.items():
            catalog[name] = IngredientData(name=name, **data)
        self.config.ingredients_catalog = catalog

        # Build recipe catalog with computed flavor scores
        recipes = {}
        for name, data in _INITIAL_RECIPES.items():
            ing_list = data["ingredients"]
            syn, clash = _compute_recipe_flavor_scores(name, ing_list, catalog)
            recipes[name] = RecipeData(
                name=name,
                station=data["station"],
                ingredients=[RecipeIngredient(**i) for i in ing_list],
                base_prep_time=data["base_prep_time"],
                base_cook_time=data["base_cook_time"],
                cook_method=data["cook_method"],
                target_temp=data["target_temp"],
                flavor_synergy_score=syn,
                flavor_clash_penalty=clash,
                description=data["description"],
            )
        self.config.recipes_catalog = recipes

        # Build stations with equipment
        stations = {}
        for sid, sdata in _INITIAL_STATIONS.items():
            equip_data = sdata["equipment"]
            zones = {}
            for zname, zdata in equip_data["heat_zones"].items():
                offset = zdata["calibration_offset"]
                zones[zname] = HeatZone(
                    set_temp=zdata["set_temp"],
                    actual_temp=zdata["set_temp"] + offset,
                    calibration_offset=offset,
                    temp_stability=zdata["temp_stability"],
                )
            equip = Equipment(
                equip_id=equip_data["equip_id"],
                station=equip_data["station"],
                type=equip_data["type"],
                heat_zones=zones,
                usage_counter=equip_data["usage_counter"],
                needs_maintenance=equip_data["needs_maintenance"],
                oil_quality=equip_data["oil_quality"],
                maintenance_threshold=equip_data["maintenance_threshold"],
            )
            stations[sid] = Station(
                station_id=sid,
                equipment=equip,
                max_capacity=sdata["max_capacity"],
            )
        self.config.stations = stations

        # Set pantry
        self.config.pantry = dict(_INITIAL_PANTRY)

        # Reset counters
        self.config.batch_counter = 0
        self.config.ticket_counter = 0
        self.config.last_action_tick = -1
        self.config.ticket_schedule_index = 0

    # ------------------------------------------------------------------
    # Helper Methods
    # ------------------------------------------------------------------

    def _next_batch_id(self) -> str:
        """Generate a deterministic batch ID."""
        self.config.batch_counter += 1
        return f"BATCH-{self.config.batch_counter:03d}"

    def _next_ticket_id(self) -> str:
        """Generate a deterministic ticket ID."""
        self.config.ticket_counter += 1
        return f"T-{self.config.ticket_counter:03d}"

    def _get_station(self, station_id: str) -> Optional[Station]:
        """Get a station by ID, or None if invalid."""
        return self.config.stations.get(station_id)

    def _get_equipment(self, equip_id: str) -> Optional[Equipment]:
        """Get equipment by ID across all stations."""
        for stn in self.config.stations.values():
            if stn.equipment.equip_id == equip_id:
                return stn.equipment
        return None

    def _get_ingredient(self, name: str) -> Optional[IngredientData]:
        """Look up an ingredient in the catalog."""
        return self.config.ingredients_catalog.get(name)

    def _get_recipe(self, name: str) -> Optional[RecipeData]:
        """Look up a recipe."""
        return self.config.recipes_catalog.get(name)

    def _get_ticket(self, ticket_id: str) -> Optional[OrderTicket]:
        """Look up a ticket."""
        return self.config.tickets.get(ticket_id)

    def _get_active_item(self, item_name: str, station_id: str) -> Optional[ActiveItem]:
        """Find an active item by name at a station."""
        stn = self._get_station(station_id)
        if stn is None:
            return None
        for ai in stn.active_items:
            if ai.item_name == item_name:
                return ai
        return None

    def _reputation_band(self) -> str:
        """Return qualitative reputation band."""
        r = self.config.kitchen.reputation
        if r >= 85:
            return "excellent"
        elif r >= 70:
            return "good"
        elif r >= 50:
            return "fair"
        elif r >= 30:
            return "poor"
        else:
            return "critical"

    def _qualify_freshness(self, freshness: float) -> str:
        """Qualitative freshness band."""
        if freshness > 0.7:
            return "fresh"
        elif freshness > 0.4:
            return "aging"
        elif freshness > 0.2:
            return "old"
        else:
            return "spoiled"

    def _qualify_calibration(self, offset: float) -> str:
        """Qualitative calibration note."""
        abs_off = abs(offset)
        if abs_off < 10:
            return "seems accurate"
        elif abs_off <= 25:
            return "might be slightly off"
        else:
            return "runs noticeably hot or cold"

    def _get_doneness_description(self, current_temp: float, target_temp: float,
                                  is_protein: bool) -> str:
        """Qualitative doneness description for check_item."""
        if not is_protein or target_temp <= 0:
            # Non-protein items
            if current_temp < 90:
                return "not ready"
            elif current_temp < target_temp - 10:
                return "almost ready"
            elif current_temp <= target_temp + 5:
                return "ready"
            else:
                return "overcooked"

        # Protein descriptions
        if current_temp < 90:
            return "still cool inside"
        elif current_temp < 110:
            return "beginning to warm"
        elif current_temp < 130:
            return "warming through"
        elif current_temp < target_temp - 5:
            return "warming through"
        elif abs(current_temp - target_temp) <= 5:
            return "at target"
        elif current_temp > target_temp + 5:
            return "above target"
        else:
            return "approaching target"

    def _find_mise_en_place(self, station_id: str, ingredient_name: str,
                            required_qty: float) -> Optional[MiseEnPlace]:
        """Find a suitable mise en place batch at a station.
        Returns the first non-spoiled batch with sufficient quantity.
        """
        stn = self._get_station(station_id)
        if stn is None:
            return None
        for mep in stn.mise_en_place:
            if mep.ingredient_name == ingredient_name and mep.quantity >= required_qty:
                if mep.freshness >= 0.1:
                    return mep
        return None

    def _consume_mise_en_place(self, station_id: str, ingredient_name: str,
                               quantity: float) -> bool:
        """Consume quantity from a mise en place batch. Returns success."""
        mep = self._find_mise_en_place(station_id, ingredient_name, quantity)
        if mep is None:
            return False
        mep.quantity -= quantity
        return True

    def _get_mise_en_place_avg_freshness(self, station_id: str, recipe: RecipeData) -> float:
        """Get average freshness of mise en place needed for a recipe at a station."""
        total = 0.0
        count = 0
        for ri in recipe.ingredients:
            mep = self._find_mise_en_place(station_id, ri.ingredient_name, ri.quantity)
            if mep is not None and mep.freshness >= 0.1:
                total += mep.freshness
                count += 1
        if count == 0:
            return 0.0
        return total / count

    def _check_overcooked(self, item: ActiveItem, recipe: RecipeData) -> bool:
        """Check if item is overcooked (15°F above target)."""
        if recipe.target_temp <= 0:
            return False
        return item.current_temp > recipe.target_temp + 15

    def _check_burned(self, item: ActiveItem, recipe: RecipeData) -> bool:
        """Check if item is burned (20°F above target)."""
        if recipe.target_temp <= 0:
            return False
        return item.current_temp > recipe.target_temp + 20

    def _compute_doneness_temp(self, recipe: RecipeData, doneness: Optional[str],
                               ingredient_name: str) -> float:
        """Get target temperature for a specific doneness level."""
        if doneness is None:
            return recipe.target_temp
        ing = self._get_ingredient(ingredient_name)
        if ing is None:
            return recipe.target_temp
        return ing.target_doneness_temp.get(doneness, recipe.target_temp)

    def _size_class_multiplier(self, ingredient_name: str) -> float:
        """Get carryover size multiplier."""
        ing = self._get_ingredient(ingredient_name)
        if ing is None:
            return 1.0
        return {"small": 0.5, "medium": 1.0, "large": 1.5}.get(ing.size_class, 1.0)

    # ------------------------------------------------------------------
    # TOOLS
    # ------------------------------------------------------------------

    @tool
    def get_kitchen_status(self) -> dict:
        """Returns current kitchen state: phase, tick, reputation band, tickets, and station summaries.

        Returns:
            Dictionary with kitchen status information.
        """
        k = self.config.kitchen
        stations_info = []
        for sid in ["grill", "saute", "fry", "cold_prep"]:
            stn = self._get_station(sid)
            if stn:
                stations_info.append({
                    "station_id": sid,
                    "current_load": stn.current_load,
                    "mise_en_place_count": len(stn.mise_en_place),
                    "active_items_count": len(stn.active_items),
                })
        return {
            "phase": k.phase,
            "tick": k.tick,
            "reputation": self._reputation_band(),
            "reputation_score": round(k.reputation, 1),
            "ticket_queue": list(k.ticket_queue),
            "active_tickets": list(k.active_tickets),
            "completed_tickets_count": len(k.completed_tickets),
            "tickets_handled": k.service_tickets_handled,
            "stations": stations_info,
        }

    @tool
    def inspect_station(self, station_id: str) -> dict:
        """Returns details about a kitchen station.

        Args:
            station_id: Station identifier: 'grill', 'saute', 'fry', or 'cold_prep'.

        Returns:
            Station details including load, capacity, equipment, mise en place, and active items.
        """
        stn = self._get_station(station_id)
        if stn is None:
            return "Unknown station."

        equip = stn.equipment
        zone_info = {}
        for zname, zdata in equip.heat_zones.items():
            zone_info[zname] = {"set_temp": zdata.set_temp}

        mep_list = []
        for mep in stn.mise_en_place:
            mep_list.append({
                "batch_id": mep.batch_id,
                "ingredient_name": mep.ingredient_name,
                "quantity": mep.quantity,
                "storage_condition": mep.storage_condition,
                "freshness": self._qualify_freshness(mep.freshness),
            })

        active = []
        for ai in stn.active_items:
            recipe = self._get_recipe(ai.recipe_name)
            is_protein = recipe is not None and recipe.target_temp > 0
            active.append({
                "item_name": ai.item_name,
                "recipe_name": ai.recipe_name,
                "current_temp": round(ai.current_temp, 1),
                "doneness": self._get_doneness_description(
                    ai.current_temp, ai.target_temp if recipe else 0, is_protein),
            })

        return {
            "station_id": stn.station_id,
            "current_load": stn.current_load,
            "max_capacity": stn.max_capacity,
            "equipment_type": equip.type,
            "heat_zones": zone_info,
            "mise_en_place": mep_list,
            "active_items": active,
        }

    @tool
    def inspect_equipment(self, equip_id: str) -> dict:
        """Returns equipment specifications and calibration hints.

        Args:
            equip_id: Equipment identifier, e.g., 'grill_range', 'saute_range',
                      'deep_fryer', 'prep_table'.

        Returns:
            Equipment details with qualitative calibration notes.
        """
        equip = self._get_equipment(equip_id)
        if equip is None:
            return "Unknown equipment."

        zones_info = {}
        for zname, zdata in equip.heat_zones.items():
            zones_info[zname] = {
                "set_temp": zdata.set_temp,
                "calibration_note": self._qualify_calibration(zdata.calibration_offset),
            }

        return {
            "equip_id": equip.equip_id,
            "station": equip.station,
            "type": equip.type,
            "heat_zones": zones_info,
            "usage_counter": equip.usage_counter,
        }

    @tool
    def inspect_ingredient(self, ingredient_name: str) -> dict:
        """Returns visible information about an ingredient.

        Args:
            ingredient_name: Ingredient name, e.g., 'ribeye_steak'.

        Returns:
            Ingredient details (does NOT reveal hidden fields).
        """
        ing = self._get_ingredient(ingredient_name)
        if ing is None:
            return "Unknown ingredient."

        # Provide a sensory hint based on flavor compounds (without revealing them)
        hints = {
            "FC001": "savory", "FC002": "fatty", "FC003": "umami", "FC004": "iron-rich",
            "FC005": "mild", "FC006": "lean", "FC007": "briny", "FC008": "oily",
            "FC009": "delicate", "FC010": "sweet", "FC011": "white",
            "FC012": "grassy", "FC013": "bright", "FC014": "peppery",
            "FC015": "earthy", "FC016": "squash-like", "FC017": "fruity",
            "FC018": "floral", "FC019": "smoky", "FC020": "fungal",
            "FC021": "woody", "FC022": "pungent", "FC023": "sharp",
            "FC024": "acidic", "FC025": "citrus", "FC026": "zesty",
            "FC027": "starchy", "FC028": "earthy-root", "FC029": "creamy",
            "FC030": "milky", "FC031": "rich", "FC032": "nutty",
            "FC033": "salty-sharp", "FC034": "savory-aged", "FC035": "pine-like",
            "FC036": "fragrant", "FC037": "peppery-finish", "FC038": "pure",
            "FC039": "pungent-spice", "FC040": "toasty", "FC041": "yeasty",
            "FC042": "neutral", "FC043": "clean", "FC044": "tangy",
            "FC045": "garlicky", "FC046": "powdery", "FC047": "rich-yolk",
            "FC048": "protein", "FC049": "crisp", "FC050": "lemony-herb",
        }
        compound_hints = [hints.get(c, "") for c in ing.flavor_compounds if hints.get(c)]
        unique_hints = sorted(set(compound_hints))[:3]  # 3 most distinct hints

        return {
            "name": ing.name,
            "category": ing.category,
            "storage": ing.storage,
            "description": ing.visible_description,
            "flavor_notes": f"This ingredient has {', '.join(unique_hints)} characteristics."
        }

    @tool
    def inspect_recipe(self, recipe_name: str) -> dict:
        """Returns visible recipe information.

        Args:
            recipe_name: Recipe name, e.g., 'Grilled Ribeye'.

        Returns:
            Recipe details (does NOT reveal hidden fields like base_cook_time or target_temp).
        """
        recipe = self._get_recipe(recipe_name)
        if recipe is None:
            return "Unknown recipe."

        return {
            "name": recipe.name,
            "station": recipe.station,
            "ingredients": [{"name": ri.ingredient_name, "quantity": ri.quantity}
                            for ri in recipe.ingredients],
            "base_prep_time": recipe.base_prep_time,
            "cook_method": recipe.cook_method,
            "description": recipe.description,
        }

    @tool
    def prep_ingredient(self, ingredient_name: str, station_id: str,
                        quantity: float = 1.0, storage: str = "station") -> dict:
        """Creates a MiseEnPlace batch of the named ingredient at the specified station.

        Args:
            ingredient_name: Ingredient to prep.
            station_id: Target station ('grill', 'saute', 'fry', 'cold_prep').
            quantity: Units to prep (0.1–10.0).
            storage: Either 'station' (room temp, decay ×2) or 'reach_in' (refrigerated, decay ×0.5).

        Returns:
            Confirmation with the batch_id.
        """
        stn = self._get_station(station_id)
        if stn is None:
            return "Unknown station."

        ing = self._get_ingredient(ingredient_name)
        if ing is None:
            return "Ingredient not available in sufficient quantity."

        pantry = self.config.pantry
        available = pantry.get(ingredient_name, 0.0)
        if available < quantity:
            return "Ingredient not available in sufficient quantity."

        # Consume from pantry
        pantry[ingredient_name] = available - quantity

        # Create batch
        batch_id = self._next_batch_id()
        mep = MiseEnPlace(
            batch_id=batch_id,
            ingredient_name=ingredient_name,
            quantity=quantity,
            prep_tick=self.config.kitchen.tick,
            freshness=1.0,
            storage_condition=storage,
        )
        stn.mise_en_place.append(mep)

        # Implicit time cost: block next advance_time for 1 tick
        # (tracked as last_action_tick being current tick, and advance_time
        #  will check if too soon)
        self.config.last_action_tick = self.config.kitchen.tick

        return {
            "batch_id": batch_id,
            "ingredient": ingredient_name,
            "quantity": quantity,
            "station": station_id,
            "storage": storage,
            "message": f"Prepped {quantity} units of {ingredient_name} at {station_id} (batch {batch_id}).",
        }

    @tool
    def set_equipment_temp(self, equip_id: str, zone: str, temperature: float) -> dict:
        """Sets the target temperature for a specific zone on a piece of equipment.

        Args:
            equip_id: Equipment identifier.
            zone: Zone name (e.g., 'left', 'center', 'right' for grill_range).
            temperature: Target temperature in °F (100–500 for heated, 0 for cold table).

        Returns:
            Confirmation with zone and set temperature.
        """
        equip = self._get_equipment(equip_id)
        if equip is None:
            return "Unknown equipment."

        if zone not in equip.heat_zones:
            return "Invalid zone for this equipment."

        # Temperature range check
        if equip.type == "cold_table":
            if temperature != 0:
                return "Temperature outside safe operating range."
        else:
            if temperature < 100 or temperature > 500:
                return "Temperature outside safe operating range."

        zdata = equip.heat_zones[zone]
        zdata.set_temp = temperature
        zdata.actual_temp = temperature + zdata.calibration_offset

        return {
            "equip_id": equip_id,
            "zone": zone,
            "set_temperature": temperature,
            "message": f"Set {zone} to {temperature}°F.",
        }

    @tool
    def fire_item(self, ticket_id: str, item_name: str, station_id: str) -> dict:
        """Starts cooking a menu item at the specified station.

        Args:
            ticket_id: OrderTicket ID containing this item.
            item_name: Name of the menu item as listed on the ticket.
            station_id: Station to cook at.

        Returns:
            Confirmation with estimated cook time range.
        """
        ticket = self._get_ticket(ticket_id)
        if ticket is None:
            return "Invalid ticket or item."

        # Find the item on the ticket
        ticket_item = None
        for ti in ticket.items:
            if ti.item_name == item_name:
                ticket_item = ti
                break
        if ticket_item is None:
            return "Invalid ticket or item."

        recipe = self._get_recipe(ticket_item.recipe_name)
        if recipe is None:
            return "Invalid ticket or item."

        stn = self._get_station(station_id)
        if stn is None:
            return "Unknown station."

        # Check mise en place availability
        for ri in recipe.ingredients:
            mep = self._find_mise_en_place(station_id, ri.ingredient_name, ri.quantity)
            if mep is None:
                return "Missing ingredients for this item. Please prep first."

        # Consume mise en place
        for ri in recipe.ingredients:
            self._consume_mise_en_place(station_id, ri.ingredient_name, ri.quantity)

        # Determine target temperature
        target_temp = recipe.target_temp
        if recipe.target_temp > 0 and ticket_item.expected_doneness:
            ing_name = recipe.ingredients[0].ingredient_name  # Primary ingredient
            ing = self._get_ingredient(ing_name)
            if ing and ticket_item.expected_doneness in ing.target_doneness_temp:
                target_temp = ing.target_doneness_temp[ticket_item.expected_doneness]

        # Create active item
        active = ActiveItem(
            item_name=item_name,
            recipe_name=recipe.name,
            start_tick=self.config.kitchen.tick,
            target_temp=target_temp,
            current_temp=70.0,
        )
        stn.active_items.append(active)
        stn.current_load += 1

        # Update ticket item status
        ticket_item.status = "cooking"
        if ticket.status == "pending":
            ticket.status = "in_progress"
        if ticket.ticket_id not in self.config.kitchen.active_tickets:
            self.config.kitchen.active_tickets.append(ticket.ticket_id)
        if ticket.ticket_id in self.config.kitchen.ticket_queue:
            self.config.kitchen.ticket_queue.remove(ticket.ticket_id)

        # Check overload
        overload_note = ""
        if stn.current_load > stn.max_capacity:
            overload_note = " The station is getting crowded."

        # Estimated cook time (visible as a range)
        est_min = recipe.base_prep_time
        est_max = recipe.base_prep_time + recipe.base_cook_time

        return {
            "item_name": item_name,
            "station": station_id,
            "estimated_cook_time": f"{est_min}-{max(est_min + 1, est_max)} ticks",
            "message": f"Fired {item_name} at {station_id}.{overload_note}",
        }

    @tool
    def check_item(self, item_name: str, station_id: str) -> dict:
        """Returns the current temperature and doneness of an item being cooked.

        Args:
            item_name: Name of the item.
            station_id: Station where the item is cooking.

        Returns:
            Current temperature and qualitative doneness description.
        """
        ai = self._get_active_item(item_name, station_id)
        if ai is None:
            return "Item not found at this station."

        recipe = self._get_recipe(ai.recipe_name)
        is_protein = recipe is not None and recipe.target_temp > 0

        return {
            "item_name": item_name,
            "current_temp": round(ai.current_temp, 1),
            "doneness": self._get_doneness_description(
                ai.current_temp, ai.target_temp, is_protein),
        }

    @tool
    def remove_from_heat(self, item_name: str, station_id: str) -> dict:
        """Removes an item from the heat source. Temperature continues to rise (carryover).

        Args:
            item_name: Name of the item.
            station_id: Station where the item is cooking.

        Returns:
            Confirmation with current temperature and carryover note.
        """
        ai = self._get_active_item(item_name, station_id)
        if ai is None:
            return "No such item in progress."

        if ai.removed_from_heat:
            return {"item_name": item_name, "current_temp": round(ai.current_temp, 1),
                    "message": "Item is already off the heat."}

        stn = self._get_station(station_id)
        equip = stn.equipment if stn else None

        # Determine which zone was being used (use first heated zone)
        # For carryover, we need the equipment's actual_temp
        actual_temp = 0.0
        if equip:
            for zname, zdata in equip.heat_zones.items():
                if zdata.actual_temp > 0:
                    actual_temp = zdata.actual_temp
                    break

        # Compute carryover
        recipe = self._get_recipe(ai.recipe_name)
        if recipe is None:
            return "No such item in progress."

        # Items that never use heat (assemble method) cannot be removed from heat
        if recipe.cook_method == "assemble":
            return {"item_name": item_name, "current_temp": round(ai.current_temp, 1),
                    "message": "Item does not require heat and is already ready to plate."}

        # Find primary ingredient for size class
        primary_ing_name = recipe.ingredients[0].ingredient_name if recipe.ingredients else ""
        size_mult = self._size_class_multiplier(primary_ing_name)

        # carryover = size_class_mult * (actual_temp - current_temp) * 0.3
        temp_gradient = max(0, actual_temp - ai.current_temp)
        carryover_per_tick = size_mult * temp_gradient * 0.3

        ai.removed_from_heat = True
        ai.carryover_remaining = 2
        ai.carryover_rate = carryover_per_tick

        return {
            "item_name": item_name,
            "current_temp": round(ai.current_temp, 1),
            "message": "The item continues to cook as it rests.",
        }

    @tool
    def plate_item(self, item_name: str, station_id: str,
                   doneness: Optional[str] = None) -> dict:
        """Plates an item, finalizing cooking and computing quality score.

        Args:
            item_name: Name of the item to plate.
            station_id: Station where the item is.
            doneness: Optional for proteins: 'rare', 'medium_rare', 'medium', 'well'.

        Returns:
            Quality score (0.0–10.0) and qualitative description.
        """
        stn = self._get_station(station_id)
        if stn is None:
            return "Item is not ready to plate."

        ai = self._get_active_item(item_name, station_id)
        if ai is None:
            return "Item is not ready to plate."

        recipe = self._get_recipe(ai.recipe_name)
        if recipe is None:
            return "Item is not ready to plate."

        # Check if item is still cooking (hasn't been removed from heat or has no carryover remaining)
        # For items that don't use heat (assemble), they can be plated immediately.
        if recipe.cook_method != "assemble" and not ai.removed_from_heat:
            return "Item is not ready to plate."

        # Compute quality score components

        # 1. Target accuracy: how close to target temp
        target = ai.target_temp
        temp_deviation = 0.0
        if target > 0:
            temp_deviation = abs(ai.current_temp - target)
            if temp_deviation <= 5:
                temp_score = 10.0
            else:
                temp_score = max(0.0, 10.0 - (temp_deviation - 5) * 0.8)
        else:
            temp_score = 10.0  # Non-protein items

        # 2. Ingredient freshness: average freshness of mise en place used
        freshness_score = self._get_mise_en_place_avg_freshness(station_id, recipe) * 10.0

        # 3. Equipment accuracy: how close actual temp was to set temp during cooking
        equip = stn.equipment
        equip_score = 10.0
        if equip.heat_zones:
            # Average zone accuracy
            total_dev = 0.0
            count = 0
            for zname, zdata in equip.heat_zones.items():
                if zdata.set_temp > 0:
                    dev = abs(zdata.actual_temp - zdata.set_temp)
                    total_dev += dev
                    count += 1
            if count > 0:
                avg_dev = total_dev / count
                equip_score = max(0.0, 10.0 - avg_dev * 0.1)

        # 4. Component base score
        base_score = (temp_score * 0.5 + freshness_score * 0.3 + equip_score * 0.2)

        # 5. Flavor synergy multiplier
        synergy_mult = recipe.flavor_synergy_score

        # 6. Flavor clash penalty
        clash_pen = recipe.flavor_clash_penalty

        # 7. Fryer oil quality penalty
        oil_penalty = 0.0
        if recipe.cook_method == "deep_fry":
            if equip.oil_quality < 0.2:
                oil_penalty = 5.0
            elif equip.oil_quality < 0.5:
                oil_penalty = 2.0

        # 8. Doneness match penalty (for proteins)
        doneness_penalty = 0.0
        if recipe.target_temp > 0:
            # Find the ticket item for expected doneness
            ticket_item = None
            for tid in list(self.config.kitchen.active_tickets) + list(self.config.kitchen.completed_tickets):
                t = self._get_ticket(tid)
                if t:
                    for ti in t.items:
                        if ti.item_name == item_name and ti.status != "served":
                            ticket_item = ti
                            break
            if ticket_item and ticket_item.expected_doneness is not None and doneness is not None:
                if ticket_item.expected_doneness != doneness:
                    doneness_penalty = 3.0

        # Compute final quality
        quality = base_score * synergy_mult - clash_pen - oil_penalty - doneness_penalty
        quality = max(0.0, min(10.0, quality))

        # Generate qualitative description
        if quality >= 8.0:
            desc = "Perfectly cooked! The flavors harmonize beautifully."
        elif quality >= 6.0:
            desc = "Well-prepared with good flavor balance."
        elif quality >= 4.0:
            desc = "Acceptable, but could be improved."
        elif quality >= 2.0:
            desc = "Below expectations. Something was off."
        else:
            desc = "Poor quality. Significant issues with this dish."

        # Add specific feedback
        if target > 0 and temp_deviation > 5:
            if ai.current_temp > target:
                desc += " Slightly overcooked."
            else:
                desc += " Slightly undercooked."
        if freshness_score < 5:
            desc += " The ingredients are past their prime."
        if oil_penalty > 0:
            desc += " The oil quality affected the flavor."
        if doneness_penalty > 0:
            desc += " The doneness was not what the customer expected."

        # Remove from active items and decrement load
        stn.active_items = [a for a in stn.active_items if a.item_name != item_name or a.recipe_name != ai.recipe_name]
        stn.current_load = max(0, stn.current_load - 1)

        # Update ticket item status
        found_ticket_id = None
        for tid in list(self.config.kitchen.active_tickets):
            t = self._get_ticket(tid)
            if t:
                for ti in t.items:
                    if ti.item_name == item_name:
                        ti.status = "plated"
                        found_ticket_id = tid

        # Record quality
        if found_ticket_id:
            self.config.item_qualities.append(
                TicketItemQuality(ticket_id=found_ticket_id, item_name=item_name, quality=quality)
            )

        return {
            "quality_score": round(quality, 2),
            "description": desc,
        }

    @tool
    def serve_ticket(self, ticket_id: str) -> dict:
        """Serves all plated items on a ticket to the table.

        Args:
            ticket_id: OrderTicket ID to serve.

        Returns:
            Table satisfaction rating.
        """
        ticket = self._get_ticket(ticket_id)
        if ticket is None:
            return "Invalid ticket."

        # Check all items are plated
        for ti in ticket.items:
            if ti.status != "plated":
                return "Not all items are ready yet. Please plate all items first."

        k = self.config.kitchen

        quality_sum = 0.0
        n_quality_items = 0
        for ti in ticket.items:
            # Look up stored quality for this item
            for qi in self.config.item_qualities:
                if qi.ticket_id == ticket_id and qi.item_name == ti.item_name:
                    quality_sum += qi.quality
                    n_quality_items += 1
                    break

        avg_item_quality = quality_sum / max(n_quality_items, 1)

        # Wait time penalty
        wait_penalty = max(0, ticket.wait_time - ticket.customer_patience) * 1.0
        final_quality = avg_item_quality - wait_penalty
        final_quality = max(0.0, final_quality)

        # Update reputation
        k.service_tickets_handled += 1

        # Reputation change based on quality
        if final_quality < 4 or wait_penalty > 0:
            k.reputation = max(0, k.reputation - 5)
        elif final_quality < 6:
            k.reputation = max(0, k.reputation - 2)
        elif final_quality >= 8:
            k.reputation = min(100, k.reputation + 1)

        # Track total quality score
        k.total_quality_score += final_quality

        # Move ticket
        if ticket.ticket_id in k.active_tickets:
            k.active_tickets.remove(ticket.ticket_id)
        k.completed_tickets.append(ticket.ticket_id)
        ticket.status = "served"

        for ti in ticket.items:
            ti.status = "served"

        # Satisfaction rating
        if final_quality > 8:
            rating = "delighted"
        elif final_quality >= 6:
            rating = "satisfied"
        elif final_quality >= 4:
            rating = "unimpressed"
        else:
            rating = "disappointed"

        return {
            "ticket_id": ticket_id,
            "satisfaction": rating,
            "average_quality": round(final_quality, 2),
        }

    @tool
    def get_oil_quality(self, equip_id: str) -> str:
        """Returns a qualitative assessment of fryer oil.

        Args:
            equip_id: Equipment identifier.

        Returns:
            Qualitative band: 'pristine', 'good', 'decent', 'dark', 'acrid'.
        """
        equip = self._get_equipment(equip_id)
        if equip is None:
            return "Unknown equipment."
        if equip.type != "fryer":
            return "Not applicable."

        q = equip.oil_quality
        if q >= 0.9:
            return "pristine"
        elif q >= 0.7:
            return "good"
        elif q >= 0.5:
            return "decent"
        elif q >= 0.2:
            return "dark"
        else:
            return "acrid"

    @tool
    def change_oil(self, equip_id: str) -> dict:
        """Replaces fryer oil, resetting oil_quality to 1.0.

        Args:
            equip_id: Equipment identifier.

        Returns:
            Confirmation message.
        """
        equip = self._get_equipment(equip_id)
        if equip is None:
            return "Unknown equipment."
        if equip.type != "fryer":
            return "This equipment does not use oil."

        equip.oil_quality = 1.0

        # Cost 1 tick
        self.config.last_action_tick = self.config.kitchen.tick

        return {
            "message": "Oil changed successfully. The fryer oil is now pristine.",
        }

    @tool
    def advance_time(self, ticks: int = 1) -> str:
        """Advances the kitchen clock by the specified number of ticks (1–3).

        During each tick: cooking progression, carryover effects, mise en place decay,
        equipment drift, station overload penalties, new ticket arrivals, wait time
        accumulation, and overcooking checks.

        Args:
            ticks: Number of ticks to advance (1–3).

        Returns:
            Narrative summary of events during the ticks.
        """
        if ticks < 1 or ticks > 3:
            return "Invalid tick count. Must be between 1 and 3."

        k = self.config.kitchen

        if k.phase == "prep" and not self.config.service_started:
            return "Kitchen is in prep phase. Use start_service() to begin service."

        # Clear cooldown marker — prep/oil-change actions record last_action_tick;
        # advance_time always proceeds and resets the marker after completing.
        # (The guard is removed to prevent unrecoverable deadlock.)

        events = []
        current_phase = k.phase

        for _ in range(ticks):
            k.tick += 1
            tick_num = k.tick

            # --- New ticket arrivals (during service) ---
            if current_phase == "service":
                schedule = _TICKET_SCHEDULE
                idx = self.config.ticket_schedule_index
                while idx < len(schedule) and schedule[idx][0] == tick_num:
                    _, tdata = schedule[idx]
                    ticket = self._create_ticket_from_data(tdata, tick_num)
                    self.config.tickets[ticket.ticket_id] = ticket
                    k.ticket_queue.append(ticket.ticket_id)
                    events.append(f"New ticket {ticket.ticket_id} from {ticket.table_id} arrives.")
                    idx += 1
                self.config.ticket_schedule_index = idx

            # --- Process each station ---
            for sid in ["grill", "saute", "fry", "cold_prep"]:
                stn = self._get_station(sid)
                if stn is None:
                    continue

                equip = stn.equipment
                is_overloaded = stn.current_load > stn.max_capacity

                # Overload penalty
                overload_units = stn.current_load - stn.max_capacity if is_overloaded else 0

                # Process active items
                for ai in list(stn.active_items):
                    recipe = self._get_recipe(ai.recipe_name)

                    if ai.removed_from_heat:
                        # Carryover cooking
                        if ai.carryover_remaining > 0:
                            ai.current_temp += ai.carryover_rate
                            ai.carryover_remaining -= 1
                            if ai.carryover_remaining <= 0:
                                # Start cooling after carryover
                                ai.current_temp = max(70.0, ai.current_temp - 2.0)
                        else:
                            # Cooling down
                            ai.current_temp = max(70.0, ai.current_temp - 5.0)
                    else:
                        # Normal cooking: rise toward actual_temp
                        # Find the zone with actual temp
                        zone_names = sorted(equip.heat_zones.keys())
                        actual_temp = 0.0
                        stability = 1.0
                        for zname in zone_names:
                            zdata = equip.heat_zones[zname]
                            if zdata.actual_temp > 0:
                                actual_temp = zdata.actual_temp
                                stability = zdata.temp_stability
                                break
                        if actual_temp > 0:
                            # Stability effect: actual temp oscillates
                            effective_temp = actual_temp
                            if stability < 1.0:
                                # Oscillation based on tick, deterministically
                                osc = (1.0 - stability) * 15.0
                                # Deterministic phase derived from tick and zone index
                                zi = sorted(equip.heat_zones.keys()).index(zname) if zone_names else 0
                                phase = (tick_num * 7 + zi * 13) % 100
                                osc_offset = osc * ((phase / 50.0) - 1.0)
                                effective_temp = actual_temp + osc_offset

                            # Heat transfer
                            diff = effective_temp - ai.current_temp
                            heat_increase = diff * 0.15

                            # Overload penalty: reduce effective heating
                            if overload_units > 0:
                                heat_increase *= max(0.0, 1.0 - overload_units * 0.3)

                            ai.current_temp += heat_increase

                        # Check overcooked
                        if recipe and self._check_overcooked(ai, recipe):
                            if not ai.overcooked:
                                ai.overcooked = True
                                events.append(f"{ai.item_name} at {sid} is getting overcooked!")

                        # Check burned
                        if recipe and self._check_burned(ai, recipe):
                            ai.current_temp = ai.target_temp + 25  # Flag as burned
                            events.append(f"{ai.item_name} at {sid} has burned!")

                # --- Mise en place decay ---
                for mep in list(stn.mise_en_place):
                    ing = self._get_ingredient(mep.ingredient_name)
                    if ing is None:
                        continue
                    decay_rate = ing.base_freshness_decay * 0.01
                    if mep.storage_condition == "station":
                        decay_rate *= 2.0
                    elif mep.storage_condition == "reach_in":
                        decay_rate *= 0.5
                    mep.freshness = max(0.0, mep.freshness - decay_rate)

                    if mep.freshness < 0.1 and mep.quantity > 0:
                        events.append(f"{mep.ingredient_name} (batch {mep.batch_id}) at {sid} has spoiled.")

                # --- Equipment usage ---
                if stn.current_load > 0:
                    equip.usage_counter += 1
                    # temp_stability degradation
                    zone_names = sorted(equip.heat_zones.keys())
                    for zname in zone_names:
                        zdata = equip.heat_zones[zname]
                        zdata.temp_stability = max(0.0, zdata.temp_stability - 0.01)

                    # Drift every 10 ticks
                    if equip.usage_counter % 10 == 0 and equip.usage_counter > 0:
                        zone_names = sorted(equip.heat_zones.keys())
                        for zi, zname in enumerate(zone_names):
                            zdata = equip.heat_zones[zname]
                            # Deterministic drift direction using arithmetic
                            seed = equip.usage_counter // 10 + zi * 7 + (ord(equip.equip_id[0]) if equip.equip_id else 0)
                            direction = 1 if (seed * 13 + 7) % 2 == 0 else -1
                            zdata.calibration_offset = max(-50.0, min(50.0,
                                zdata.calibration_offset + direction))
                            zdata.actual_temp = zdata.set_temp + zdata.calibration_offset

                    # Maintenance check
                    if equip.usage_counter >= equip.maintenance_threshold and not equip.needs_maintenance:
                        equip.needs_maintenance = True
                        for zname in zone_names:
                            zdata = equip.heat_zones[zname]
                            zdata.calibration_offset *= 2.0
                            zdata.temp_stability *= 0.5
                            zdata.actual_temp = zdata.set_temp + zdata.calibration_offset
                        events.append(f"{equip.equip_id} is now showing signs of wear and may need maintenance.")

                # Oil quality degradation for fryer
                if equip.type == "fryer" and stn.current_load > 0:
                    for ai in stn.active_items:
                        recipe = self._get_recipe(ai.recipe_name)
                        if recipe and recipe.cook_method == "deep_fry":
                            equip.oil_quality = max(0.0, equip.oil_quality - 0.05)

                # Overload event message
                if is_overloaded:
                    events.append(f"The {sid} station is backed up — items are taking longer than expected.")

            # --- Wait time accumulation for tickets ---
            for tid in list(k.ticket_queue) + list(k.active_tickets):
                ticket = self._get_ticket(tid)
                if ticket and ticket.status != "served":
                    ticket.wait_time += 1
                    if ticket.wait_time > ticket.customer_patience:
                        # Customer leaves
                        events.append(f"{ticket.ticket_id} ({ticket.table_id}) has been waiting too long — customer left!")
                        # Auto-fail the ticket
                        for ti in ticket.items:
                            if ti.status != "served":
                                ti.status = "failed"
                        if tid in k.ticket_queue:
                            k.ticket_queue.remove(tid)
                        if tid in k.active_tickets:
                            k.active_tickets.remove(tid)
                        k.completed_tickets.append(tid)
                        ticket.status = "served"
                        k.reputation = max(0, k.reputation - 10)

        # Clear cooldown so next action can be taken immediately
        self.config.last_action_tick = -1

        # Build summary
        if not events:
            return f"Time advanced to tick {k.tick}. Nothing notable happened."
        else:
            summary = f"Time advanced to tick {k.tick}. "
            summary += " ".join(events)
            return summary

    def _create_ticket_from_data(self, tdata: dict, arrival_tick: int) -> OrderTicket:
        """Create an OrderTicket from schedule data."""
        items = []
        for item_data in tdata["items"]:
            items.append(TicketItem(
                item_name=item_data["item_name"],
                recipe_name=item_data["recipe_name"],
                station=item_data["station"],
                modifiers=item_data.get("modifiers", ""),
                expected_doneness=item_data.get("expected_doneness"),
            ))
        courses = [CourseGroup(**cg) for cg in tdata.get("courses", [])]
        return OrderTicket(
            ticket_id=tdata["ticket_id"],
            table_id=tdata["table_id"],
            arrival_tick=arrival_tick,
            items=items,
            courses=courses,
            customer_patience=tdata["customer_patience"],
            status="pending",
        )

    @tool
    def start_service(self) -> str:
        """Transitions the kitchen from prep to service phase.

        Returns:
            Confirmation message.
        """
        k = self.config.kitchen
        if k.phase == "service":
            return "Service is already running."
        if k.phase == "closed":
            return "Kitchen is closed."

        k.phase = "service"
        self.config.service_started = True
        return "Service has started! The first advance_time() will bring in the first tickets."

    @tool
    def end_service(self) -> dict:
        """Ends the dinner service. No new tickets arrive.

        Returns:
            Final report with tickets handled, average quality, and final reputation.
        """
        k = self.config.kitchen
        if k.phase != "service":
            return "Service is not currently running."

        k.phase = "closed"

        # Check if all tickets are cleared
        if k.active_tickets or k.ticket_queue:
            # Still have active tickets - they can still be served
            pass

        avg_quality = 0.0
        if k.service_tickets_handled > 0:
            avg_quality = k.total_quality_score / k.service_tickets_handled

        return {
            "message": "Service has ended.",
            "tickets_handled": k.service_tickets_handled,
            "average_quality": round(avg_quality, 2),
            "final_reputation": round(k.reputation, 1),
            "reputation_band": self._reputation_band(),
        }

    @tool
    def get_flavor_hint(self, ingredient_name_1: str, ingredient_name_2: str) -> str:
        """Returns a qualitative hint about ingredient pairing compatibility.

        Args:
            ingredient_name_1: First ingredient.
            ingredient_name_2: Second ingredient.

        Returns:
            A hint about whether the two ingredients pair well.
        """
        ing1 = self._get_ingredient(ingredient_name_1)
        ing2 = self._get_ingredient(ingredient_name_2)
        if ing1 is None or ing2 is None:
            return "Unknown ingredient."

        pair = _normalize_pair(ingredient_name_1, ingredient_name_2)

        # Check clash first
        if pair in CLASH_PAIRS:
            return "The flavors of these might compete on the palate."

        # Check synergy
        if pair in SYNERGY_PAIRS:
            return "These share some aromatic notes — they could work well together."

        # Check compound overlap
        set1 = set(ing1.flavor_compounds)
        set2 = set(ing2.flavor_compounds)
        shared = set1 & set2
        if len(shared) >= 2:
            return "These share some aromatic notes — they could work well together."
        elif len(shared) == 1:
            return "These have contrasting profiles — an adventurous combination."

        return "These have contrasting profiles — an adventurous combination."

    @tool
    def record_note(self, note_text: str) -> str:
        """Appends free-text to the kitchen notes.

        Args:
            note_text: Text to record.

        Returns:
            Confirmation message.
        """
        self.config.kitchen.notes.append(note_text)
        return "Note recorded."


TOOL_CLASS = TheLineKitchen

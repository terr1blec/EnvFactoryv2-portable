from pydantic import BaseModel, Field
from typing import Dict
from src.utils.decorator import tool

# Database Schema
class Item(BaseModel):
    """A single inventory item."""
    id: int = Field(..., ge=0, description="Item ID (must be non-negative)")
    price: float = Field(..., ge=0, description="Unit price (must be non-negative)")
    quantity: int = Field(default=0, ge=0, description="Units currently in stock")

class InventoryScenario(BaseModel):
    """Top-level scenario model holding the full inventory state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as an ISO-8601 string")
    store_open: bool = Field(default=True, description="Whether the store is open for sales")
    items: Dict[int, Item] = Field(default={}, description="Items in stock, keyed by item ID")
    taxRatesMap: Dict[str, float] = Field(default={
        "NY": 0.088, "CA": 0.072, "TX": 0.062, "FL": 0.060, "IL": 0.062,
        "PA": 0.060, "OH": 0.057, "NJ": 0.066, "MI": 0.060, "GA": 0.040,
        "NC": 0.047, "MA": 0.062, "WA": 0.065, "AZ": 0.056, "VA": 0.043,
        "CO": 0.029, "TN": 0.070, "IN": 0.070, "MO": 0.042, "Default": 0.050
    }, description="Sales-tax rate by region code")
    shippingZonesMap: Dict[str, int] = Field(default={
        "NY": 1, "NJ": 1, "CT": 1, "MA": 1, "RI": 1, "VT": 1, "NH": 1, "ME": 1,
        "CA": 8, "OR": 8, "WA": 8, "NV": 8, "HI": 8, "AK": 8,
        "TX": 5, "OK": 5, "AR": 5, "LA": 5, "NM": 5
    }, description="Shipping-zone number by region code")

    
# Environment Class
class Inventory:
    def __init__(self, config: dict | None = None):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = InventoryScenario(**(config or {}))

    @tool
    def add_item(self, item_id: int, price: float, quantity: int) -> dict:
        """Add a new item or restock an existing one."""
        if item_id in self.config.items:
            self.config.items[item_id].quantity += quantity
        else:
            self.config.items[item_id] = Item(id=item_id, price=price, quantity=quantity)
        return {"id": item_id, "quantity": self.config.items[item_id].quantity}

    @tool
    def record_sale(self, item_id: int, units: int, region: str) -> dict:
        """Sell units of an item, decrement stock, and return the taxed total."""
        item = self.config.items[item_id]
        item.quantity -= units
        return {"charged": units * item.price * (1 + self._tax_rate(region))}

    @tool
    def calculate_total(self, item_id: int, region: str) -> dict:
        """Calculate an item's unit price with regional tax."""
        item = self.config.items[item_id]
        return {"total": item.price * (1 + self._tax_rate(region))}

    def _tax_rate(self, region: str) -> float:
        """Private helper (NOT exposed to the agent), reused by the tools above to resolve a region's tax rate."""
        rates = self.config.taxRatesMap
        return rates.get(region, rates.get("Default", 0.050))
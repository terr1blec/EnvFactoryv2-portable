"""
TheBusyFactory — Manufacturing Plant Operations Simulation

A factory floor simulation where the assistant manages a 4-station paint production line
(Mixer, Press, Kiln, Inspector) producing three products (Alpine, Cobalt, Onyx).
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
import random

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants — Reference Data (deterministic, never mutated)
# ---------------------------------------------------------------------------

PRODUCT_DATA = {
    "Alpine": {
        "color_family": "light",
        "complexity": "low",
        "base_output_rate": 50,
        "material_cost_per_unit": 8.0,
        "description": "A bright white architectural coating for interior and exterior use.",
        "usage_note": "Commonly used for residential and commercial buildings.",
        "complexity_multiplier": 1,
        "base_price": 20.0,
    },
    "Cobalt": {
        "color_family": "medium",
        "complexity": "medium",
        "base_output_rate": 40,
        "material_cost_per_unit": 12.0,
        "description": "A deep blue industrial enamel for machinery and equipment.",
        "usage_note": "Preferred for industrial equipment and marine applications.",
        "complexity_multiplier": 1.5,
        "base_price": 30.0,
    },
    "Onyx": {
        "color_family": "dark",
        "complexity": "high",
        "base_output_rate": 30,
        "material_cost_per_unit": 18.0,
        "description": "A rich black finish for luxury automotive and specialty products.",
        "usage_note": "Used for high-end automotive finishes and luxury goods.",
        "complexity_multiplier": 2,
        "base_price": 40.0,
    },
}

# Hidden changeover matrix: from_color -> to_color -> hours
CHANGEOVER_MATRIX = {
    "light": {"light": 0, "medium": 1, "dark": 2},
    "medium": {"light": 3, "medium": 0, "dark": 1},
    "dark": {"light": 6, "medium": 3, "dark": 0},
}

CUSTOMER_DATA = {
    "BuildRight Construction": {
        "products": {"Alpine", "Cobalt"},
        "price_multiplier": 1.2,
        "reliability": "high",
    },
    "Precision Parts Inc.": {
        "products": {"Cobalt", "Onyx"},
        "price_multiplier": 1.3,
        "reliability": "high",
    },
    "MetroSupply Co.": {
        "products": {"Alpine", "Cobalt", "Onyx"},
        "price_multiplier": 1.0,
        "reliability": "medium",
    },
    "QualityFirst Manufacturing": {
        "products": {"Onyx"},
        "price_multiplier": 1.5,
        "reliability": "high",
    },
    "BudgetBuilders": {
        "products": {"Alpine"},
        "price_multiplier": 0.8,
        "reliability": "low",
    },
    "GlobalTrade Corp.": {
        "products": {"Alpine", "Cobalt", "Onyx"},
        "price_multiplier": 1.4,
        "reliability": "medium",
    },
}

# Station wear rates: normal / high / max (per 10 units)
STATION_WEAR_RATES = {
    "Mixer": {"normal": 0.5, "high": 1.0, "max": 2.0},
    "Press": {"normal": 0.4, "high": 0.8, "max": 1.6},
    "Kiln": {"normal": 0.3, "high": 0.6, "max": 1.2},
    "Inspector": {"normal": 0.1, "high": 0.2, "max": 0.4},
}

# Base defect rate at wear=0 per station
STATION_BASE_DEFECT = {
    "Mixer": 0.02,
    "Press": 0.015,
    "Kiln": 0.01,
    "Inspector": 0.005,
}

INITIAL_ORDERS = [
    {
        "order_id": 1001,
        "customer": "BuildRight Construction",
        "product_name": "Alpine",
        "quantity": 60,
        "deadline_day": 6,
        "is_rush": False,
    },
    {
        "order_id": 1002,
        "customer": "Precision Parts Inc.",
        "product_name": "Cobalt",
        "quantity": 40,
        "deadline_day": 7,
        "is_rush": False,
    },
    {
        "order_id": 1003,
        "customer": "MetroSupply Co.",
        "product_name": "Alpine",
        "quantity": 80,
        "deadline_day": 9,
        "is_rush": False,
    },
    {
        "order_id": 1004,
        "customer": "QualityFirst Manufacturing",
        "product_name": "Onyx",
        "quantity": 30,
        "deadline_day": 8,
        "is_rush": False,
    },
    {
        "order_id": 1005,
        "customer": "BudgetBuilders",
        "product_name": "Alpine",
        "quantity": 50,
        "deadline_day": 10,
        "is_rush": False,
    },
]

# ---------------------------------------------------------------------------
# Pydantic Models — Database Schema
# ---------------------------------------------------------------------------

class Machine(BaseModel):
    """A machine at a production station with hidden wear tracking."""
    name: str = Field(..., description="Machine identifier, e.g. 'Mixer-01'")
    wear: int = Field(default=0, ge=0, description="Hidden wear level 0-100. HIDDEN from agent.")
    max_wear_before_failure: int = Field(default=100, description="Wear threshold at which machine fails. HIDDEN.")
    wear_accumulated_this_run: float = Field(default=0.0, description="Wear added during the current batch. Reset on maintenance. HIDDEN.")
    speed_setting: str = Field(default="normal", description="Speed setting: 'normal', 'high', or 'max'.")
    days_since_maintenance: int = Field(default=0, ge=0, description="Days since last maintenance.")
    is_operational: bool = Field(default=True, description="Whether the machine is operational (wear < 100).")


class Station(BaseModel):
    """A station in the production line, holding a machine."""
    name: str = Field(..., description="Station name: Mixer, Press, Kiln, Inspector.")
    position: int = Field(..., ge=1, le=4, description="Position in production line (1-4).")
    is_online: bool = Field(default=True, description="Whether the station is operational. Mirrors machine.is_operational.")
    machine: Machine = Field(..., description="The machine at this station.")


class Order(BaseModel):
    """A customer order for a product batch."""
    order_id: int = Field(..., ge=1, description="Unique order identifier.")
    product_name: str = Field(..., description="Product being ordered.")
    quantity: int = Field(..., ge=1, description="Number of units requested.")
    remaining_quantity: int = Field(..., ge=0, description="Number of units remaining to fulfill.")
    deadline_day: int = Field(..., ge=1, description="Day by which the order must be fulfilled.")
    is_rush: bool = Field(default=False, description="Whether this is a rush order.")
    status: str = Field(default="pending", description="Current status: pending, in_production, completed, delayed, failed.")
    customer: str = Field(..., description="Customer name.")
    price_per_unit: float = Field(..., ge=0, description="Price per unit paid by this customer.")
    completed_day: Optional[int] = Field(default=None, description="Day the order was completed, if applicable.")
    defect_rate: Optional[float] = Field(default=None, description="Final defect rate for this order, if completed.")
    good_units_fulfilled: int = Field(default=0, ge=0, description="Cumulative good units allocated to this order across all batches.")
    defect_rate_weighted_sum: float = Field(default=0.0, ge=0.0, description="Sum of batch_defect_rate * good_units_from_batch for weighted average.")


class Inventory(BaseModel):
    """Raw materials inventory."""
    raw_materials: Dict[str, int] = Field(
        default={"pigment": 500, "binder": 500, "solvent": 500},
        description="Current stock levels for each raw material.",
    )
    max_capacity: int = Field(default=1000, description="Per-material storage capacity.")


class ProductionLog(BaseModel):
    """Production history log."""
    entries: List[Dict[str, Any]] = Field(
        default=[],
        description="Chronological production log entries.",
    )


class TheBusyFactoryState(BaseModel):
    """Top-level state model for the factory simulation.

    Initializing with empty dict yields a complete valid starting state.
    """
    name: str = Field(default="Alpine Coatings Plant", description="Factory name.")
    current_day: int = Field(default=1, ge=1, description="Current simulation day.")
    current_product: str = Field(default="Alpine", description="Product currently on the production line.")
    total_revenue: float = Field(default=0.0, ge=0, description="Accumulated revenue from completed orders.")
    total_operating_cost: float = Field(default=0.0, ge=0, description="Accumulated operating costs.")
    reputation: int = Field(default=100, ge=0, le=100, description="Factory reputation (0-100).")

    stations: Dict[str, Station] = Field(
        default={
            "Mixer": Station(
                name="Mixer",
                position=1,
                is_online=True,
                machine=Machine(name="Mixer-01", wear=5, speed_setting="normal", is_operational=True),
            ),
            "Press": Station(
                name="Press",
                position=2,
                is_online=True,
                machine=Machine(name="Press-02", wear=3, speed_setting="normal", is_operational=True),
            ),
            "Kiln": Station(
                name="Kiln",
                position=3,
                is_online=True,
                machine=Machine(name="Kiln-03", wear=2, speed_setting="normal", is_operational=True),
            ),
            "Inspector": Station(
                name="Inspector",
                position=4,
                is_online=True,
                machine=Machine(name="Inspector-04", wear=0, speed_setting="normal", is_operational=True),
            ),
        },
        description="All production stations, keyed by station name.",
    )

    orders: List[Order] = Field(
        default=[
            Order(
                order_id=o["order_id"],
                product_name=o["product_name"],
                quantity=o["quantity"],
                remaining_quantity=o["quantity"],
                deadline_day=o["deadline_day"],
                is_rush=o["is_rush"],
                status="pending",
                customer=o["customer"],
                price_per_unit=PRODUCT_DATA[o["product_name"]]["base_price"]
                             * CUSTOMER_DATA[o["customer"]]["price_multiplier"],
            )
            for o in INITIAL_ORDERS
        ],
        description="All orders, past and present.",
    )
    next_order_id: int = Field(default=1006, ge=1006, description="Next available order ID (auto-increment).")
    inventory: Inventory = Field(default=Inventory(), description="Raw materials inventory.")
    production_log: ProductionLog = Field(default=ProductionLog(), description="Production log.")
    batch_counter: int = Field(default=0, ge=0, description="Number of batches run (for deterministic RNG seeding).")

    # --- Rush-order hangover tracking ---
    rush_hangover_active: bool = Field(default=False, description="Whether a rush-order hangover is pending for the next batch.")
    interrupted_batch_penalty: bool = Field(default=False, description="Whether the previous batch was interrupted by a rush changeover.")
    interrupted_product: Optional[str] = Field(default=None, description="Product interrupted by a rush changeover.")

    # --- Last batch data for intermediate quality checks ---
    last_batch_data: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Defect data from the most recent production batch, used by check_intermediate_quality.",
    )


DATABASE_SCHEMA = [Machine, Station, Order, Inventory, ProductionLog, TheBusyFactoryState]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class TheBusyFactory:
    """Manufacturing plant operations simulation.

    Manages a 4-station paint/coatings production line.
    ALL mutable state is held in self.config (a TheBusyFactoryState instance).
    """

    def __init__(self, config: dict):
        """Initialize the environment from a configuration dict."""
        self.config = TheBusyFactoryState(**config)

    # ---- Helpers ----

    def _get_product_color(self, product_name: str) -> str:
        """Return the color family of a product (HIDDEN from agent)."""
        return PRODUCT_DATA[product_name]["color_family"]

    def _get_changeover_hours(self, from_product: str, to_product: str) -> int:
        """Return the changeover duration in hours based on the hidden matrix."""
        from_color = self._get_product_color(from_product)
        to_color = self._get_product_color(to_product)
        return CHANGEOVER_MATRIX[from_color][to_color]

    def _qualitative_wear(self, wear: int) -> str:
        """Convert a numeric wear value to a qualitative description."""
        if wear <= 0:
            return "in excellent condition"
        elif wear <= 30:
            return "seems in good shape"
        elif wear <= 60:
            return "showing some signs of use"
        elif wear <= 85:
            return "appears worn"
        elif wear < 100:
            return "sounds rough / may need attention soon"
        else:
            return "machine has failed / requires repair"

    def _compute_station_defect_prob(self, station_name: str) -> float:
        """Compute the defect probability for a unit passing through a station.

        Formula: base_defect_rate + (wear / 200)
        """
        machine = self.config.stations[station_name].machine
        base = STATION_BASE_DEFECT[station_name]
        wear_factor = machine.wear / 200.0
        return min(1.0, base + wear_factor)

    def _get_wear_increment(self, station_name: str, units: int) -> float:
        """Compute the wear increment for a station after processing `units` units."""
        machine = self.config.stations[station_name].machine
        speed = machine.speed_setting
        rate = STATION_WEAR_RATES[station_name][speed]
        increments = units / 10.0
        return rate * increments

    def _add_log_entry(self, action: str, details: dict):
        """Add an entry to the production log."""
        self.config.production_log.entries.append({
            "day": self.config.current_day,
            "action": action,
            "details": details,
        })

    def _complete_orders_for_product(self, product_name: str, good_units: int, defect_rate: float) -> float:
        """Fulfill pending orders for a product with the produced good units.

        Tracks cumulative good units and defect-rate contributions per order so
        that multi-batch orders receive a weighted-average defect rate.

        Returns the revenue earned from completed orders.
        """
        revenue = 0.0
        remaining = good_units

        # Get pending orders for this product, sorted by deadline (earliest first)
        pending = sorted(
            [o for o in self.config.orders if o.product_name == product_name and o.status == "pending"],
            key=lambda o: o.deadline_day,
        )

        for order in pending:
            if remaining <= 0:
                break
            fulfill = min(order.remaining_quantity, remaining)

            # Track cumulative good units for weighted-average defect rate
            order.good_units_fulfilled += fulfill
            order.defect_rate_weighted_sum += defect_rate * fulfill

            # Check if the order is fully fulfilled
            if fulfill >= order.remaining_quantity:
                order.status = "completed"
                order.completed_day = self.config.current_day
                # Compute weighted-average defect rate across all contributing batches
                if order.good_units_fulfilled > 0:
                    order.defect_rate = order.defect_rate_weighted_sum / order.good_units_fulfilled
                else:
                    order.defect_rate = 0.0
                order.remaining_quantity = 0
                order_revenue = order.quantity * order.price_per_unit
                revenue += order_revenue
                self.config.total_revenue += order_revenue
                remaining -= order.quantity  # consume the full order quantity from remaining good units
                self._add_log_entry("order_completed", {
                    "order_id": order.order_id,
                    "product": product_name,
                    "quantity": order.quantity,
                    "defect_rate": order.defect_rate,
                })
            else:
                # Partial fulfillment — shouldn't normally happen since batches produce enough
                # But if it does, we reduce the remaining quantity
                order.remaining_quantity -= fulfill
                remaining -= fulfill

        # Reputation adjustments
        self._update_reputation()

        return revenue

    def _update_reputation(self):
        """Recalculate reputation based on completed orders."""
        completed = [o for o in self.config.orders if o.status == "completed"]
        pending = [o for o in self.config.orders if o.status == "pending"]

        # Start from base
        rep = 100

        for o in completed:
            # -5 per late order
            if o.completed_day and o.completed_day > o.deadline_day:
                rep -= 5
            # -2 per defective batch above 10% defect rate
            if o.defect_rate is not None and o.defect_rate > 0.10:
                rep -= 2
            # +1 per 3 on-time perfect orders (defect <= 5%)
            if o.defect_rate is not None and o.defect_rate <= 0.05 and o.completed_day and o.completed_day <= o.deadline_day:
                # Count these
                pass

        # Count on-time perfect orders
        perfect_count = sum(
            1 for o in completed
            if o.defect_rate is not None and o.defect_rate <= 0.05
            and o.completed_day and o.completed_day <= o.deadline_day
        )
        rep += perfect_count // 3

        self.config.reputation = max(0, min(100, rep))

    def _check_late_orders(self):
        """Mark any pending orders past their deadline as 'delayed' and apply reputation penalty."""
        for o in self.config.orders:
            if o.status == "pending" and self.config.current_day > o.deadline_day:
                o.status = "delayed"
                self.config.reputation = max(0, self.config.reputation - 5)
                self._add_log_entry("order_delayed", {
                    "order_id": o.order_id,
                    "product": o.product_name,
                    "deadline_day": o.deadline_day,
                    "current_day": self.config.current_day,
                })

    def _pick_customer_for_product(self, product_name: str) -> str:
        """Deterministically pick a customer for a new order based on product and next_order_id."""
        suitable = sorted([
            cname for cname, cdata in CUSTOMER_DATA.items()
            if product_name in cdata["products"]
        ])
        idx = (self.config.next_order_id) % len(suitable)
        return suitable[idx]

    def _simulate_batch_defects(self, quantity: int, seed: int) -> dict:
        """Simulate a production batch and compute defect counts per station origin.

        Returns dict with:
            mixer_defects: count of units with Mixer-origin defects
            press_defects: count of units with Press-origin defects
            kiln_defects: count of units with Kiln-origin defects
            total_units: quantity
        """
        rng = random.Random(seed)

        p_mixer = self._compute_station_defect_prob("Mixer")
        p_press = self._compute_station_defect_prob("Press")
        p_kiln = self._compute_station_defect_prob("Kiln")
        p_inspector = self._compute_station_defect_prob("Inspector")

        mixer_count = 0
        press_count = 0
        kiln_count = 0

        for _ in range(quantity):
            if rng.random() < p_mixer:
                mixer_count += 1
            if rng.random() < p_press:
                press_count += 1
            if rng.random() < p_kiln:
                kiln_count += 1
            # Inspector doesn't introduce defects in the same way; it detects them

        return {
            "mixer_defects": mixer_count,
            "press_defects": press_count,
            "kiln_defects": kiln_count,
            "total_units": quantity,
        }

    def _compute_final_defect_rate(self, defect_data: dict) -> float:
        """Compute the final defect rate detected at Inspector.

        Mixer defects are amplified 1.5x at Kiln.
        All defects are fully detectable at Inspector.
        """
        total = defect_data["total_units"]
        if total == 0:
            return 0.0
        mixer = defect_data["mixer_defects"]
        press = defect_data["press_defects"]
        kiln = defect_data["kiln_defects"]
        # Mixer defects amplified at Kiln: 1.5x
        effective_defects = mixer * 1.5 + press + kiln
        # Cap at total units
        effective_defects = min(effective_defects, total)
        return effective_defects / total

    # ---- Tools ----

    @tool
    def inspect_factory(self) -> dict:
        """Return a summary of the factory floor layout and current operations.

        Provides an overview of the physical production line, station status,
        online/offline machines, current product, and inventory levels.

        Returns:
            Dictionary with factory name, current day, production line layout,
            station status summary, current product, pending order count,
            inventory levels, and the last 5 production log entries.
        """
        station_summary = {}
        for sname in ["Mixer", "Press", "Kiln", "Inspector"]:
            station = self.config.stations[sname]
            machine = station.machine
            station_summary[sname] = {
                "position": station.position,
                "is_online": station.is_online,
                "machine_operational": machine.is_operational,
                "speed": machine.speed_setting,
            }

        recent_log = self.config.production_log.entries[-5:] if self.config.production_log.entries else []

        return {
            "factory_name": self.config.name,
            "current_day": self.config.current_day,
            "current_product": self.config.current_product,
            "production_line": ["Mixer", "Press", "Kiln", "Inspector"],
            "station_status": station_summary,
            "pending_orders": sum(1 for o in self.config.orders if o.status == "pending"),
            "inventory": dict(self.config.inventory.raw_materials),
            "recent_production_log": recent_log,
        }

    @tool
    def inspect_station(self, station_name: str) -> dict:
        """Inspect a station's visible state, including qualitative wear.

        Args:
            station_name: Name of the station ('Mixer', 'Press', 'Kiln', 'Inspector').

        Returns:
            Dictionary with machine name, speed setting, operational status,
            days since maintenance, qualitative wear description, and any WIP info.
        """
        if station_name not in self.config.stations:
            return "Unknown station."

        station = self.config.stations[station_name]
        machine = station.machine

        # Check if there's data from the last batch for WIP info
        wip_info = None
        if self.config.last_batch_data is not None:
            wip_info = f"{self.config.last_batch_data['total_units']} units from last batch"

        return {
            "station": station.name,
            "machine_name": machine.name,
            "speed_setting": machine.speed_setting,
            "is_operational": machine.is_operational,
            "is_online": station.is_online,
            "days_since_maintenance": machine.days_since_maintenance,
            "wear_description": self._qualitative_wear(machine.wear),
            "work_in_progress": wip_info,
        }

    @tool
    def inspect_product(self, product_name: str) -> dict:
        """Return details about a product.

        Args:
            product_name: Product name ('Alpine', 'Cobalt', 'Onyx').

        Returns:
            Dictionary with description, complexity, base_output_rate,
            material_cost_per_unit, and usage notes.
        """
        if product_name not in PRODUCT_DATA:
            return "Unknown product."

        p = PRODUCT_DATA[product_name]
        return {
            "name": product_name,
            "description": p["description"],
            "complexity": p["complexity"],
            "base_output_rate": p["base_output_rate"],
            "material_cost_per_unit": p["material_cost_per_unit"],
            "usage": p["usage_note"],
        }

    @tool
    def set_product(self, product_name: str) -> str:
        """Switch the production line to a different product.

        Changeover duration depends on the hidden color-family transition matrix.
        If switching to a rush-order product, hidden penalties apply (hot changeover:
        +2.0 wear to all machines, interrupted batch penalty, post-rush hangover).

        Args:
            product_name: Target product name ('Alpine', 'Cobalt', 'Onyx').

        Returns:
            Confirmation message with changeover duration and new day.
        """
        if product_name not in PRODUCT_DATA:
            return "Unknown product."

        if product_name == self.config.current_product:
            return f"Already set to {product_name}. No change needed."

        # Check if Mixer is operational
        if not self.config.stations["Mixer"].machine.is_operational:
            return "Cannot change product — the Mixer is down. Perform maintenance first."

        # Compute base changeover hours
        base_hours = self._get_changeover_hours(self.config.current_product, product_name)

        # Check if we're switching to a rush product (hot changeover)
        is_rush_changeover = False
        for o in self.config.orders:
            if (o.product_name == product_name and o.status == "pending" and o.is_rush):
                is_rush_changeover = True
                break

        extra_hours = 0
        if is_rush_changeover:
            # Hot changeover: +2.0 wear to ALL machines
            for sname, station in self.config.stations.items():
                station.machine.wear = min(100, station.machine.wear + 2)
                station.machine.wear_accumulated_this_run += 2
                if station.machine.wear >= 100:
                    station.machine.is_operational = False
                    station.is_online = False
            # Interrupted batch penalty: flag which product was interrupted
            self.config.interrupted_batch_penalty = True
            self.config.interrupted_product = self.config.current_product
            # Post-rush hangover is set AFTER the rush batch completes, not here
            self.config.rush_hangover_active = False
            extra_hours = 2  # Extra time for hot changeover

        total_hours = base_hours + extra_hours

        # Round up to nearest whole day
        days_to_advance = (total_hours + 23) // 24  # Ceiling division
        if days_to_advance < 1 and total_hours > 0:
            days_to_advance = 1

        old_product = self.config.current_product

        self.config.current_day += days_to_advance

        # Log the changeover
        self._add_log_entry("changeover", {
            "from_product": old_product,
            "to_product": product_name,
            "duration_hours": total_hours,
            "days_advanced": days_to_advance,
            "hot_changeover": is_rush_changeover,
        })

        self.config.current_product = product_name

        # Check for late orders
        self._check_late_orders()

        return f"Changeover from {old_product} to {product_name} will take {total_hours} hours. Current day is now {self.config.current_day}."

    @tool
    def run_batch(self, quantity: int) -> dict:
        """Run a production batch of the current product.

        The batch passes through all 4 stations (Mixer → Press → Kiln → Inspector).
        Machine wear contributes defect probability at each station. Defects from the
        Mixer are latent (only detectable at Inspector). After the batch, wear increases
        based on speed settings, days advance, and raw materials are consumed.

        Args:
            quantity: Number of units to produce (1-200).

        Returns:
            Dictionary with production results including units, defects, revenue, costs.
        """
        if quantity < 1 or quantity > 200:
            return {"error": "Quantity must be between 1 and 200."}

        # Check all stations are operational
        for sname, station in self.config.stations.items():
            if not station.machine.is_operational:
                return {"error": f"{sname} is down. Repair it first."}

        product = self.config.current_product
        prod_data = PRODUCT_DATA[product]

        # Check raw materials
        complexity_mult = prod_data["complexity_multiplier"]
        needed_per_material = int(quantity * complexity_mult)
        for mat, stock in self.config.inventory.raw_materials.items():
            if stock < needed_per_material:
                return {
                    "error": (
                        f"Insufficient raw materials. Current stock: "
                        f"pigment={self.config.inventory.raw_materials['pigment']}, "
                        f"binder={self.config.inventory.raw_materials['binder']}, "
                        f"solvent={self.config.inventory.raw_materials['solvent']}."
                    )
                }

        # Increment batch counter for RNG seeding
        self.config.batch_counter += 1
        seed = self.config.batch_counter * 1000 + self.config.current_day

        # Simulate defects
        defect_data = self._simulate_batch_defects(quantity, seed)

        # Apply rush hangover penalties
        # Check if THIS batch is the interrupted one (we're back to the product that was interrupted)
        if self.config.interrupted_batch_penalty and product == self.config.interrupted_product:
            # Interrupted batch: +15pp defect rate
            extra_defects = int(quantity * 0.15)
            defect_data["mixer_defects"] = min(quantity, defect_data["mixer_defects"] + extra_defects)
            self.config.interrupted_batch_penalty = False
            self.config.interrupted_product = None

        # Post-rush hangover: applies to the batch AFTER the rush batch
        if self.config.rush_hangover_active:
            extra_defects = int(quantity * 0.10)
            defect_data["mixer_defects"] = min(quantity, defect_data["mixer_defects"] + extra_defects)
            self.config.rush_hangover_active = False

        # After this batch completes, if it was a rush order, set up the post-rush hangover
        _is_rush_batch = any(
            o.is_rush and o.product_name == product and o.status == "pending"
            for o in self.config.orders
        )
        if _is_rush_batch:
            self.config.rush_hangover_active = True

        # Calculate final defect rate at Inspector
        final_defect_rate = self._compute_final_defect_rate(defect_data)
        units_defective = int(quantity * final_defect_rate)
        units_passed_qc = quantity - units_defective

        # Estimated revenue from good units based on actual pending orders' price_per_unit
        pending_for_revenue = sorted(
            [o for o in self.config.orders if o.product_name == product and o.status == "pending"],
            key=lambda o: o.deadline_day,
        )
        revenue_earned = 0.0
        good_remaining_for_revenue = units_passed_qc
        for o in pending_for_revenue:
            if good_remaining_for_revenue <= 0:
                break
            taken = min(o.remaining_quantity, good_remaining_for_revenue)
            revenue_earned += taken * o.price_per_unit
            good_remaining_for_revenue -= taken

        # Operating cost = materials consumed (raw materials cost) + defect write-off
        raw_material_unit_cost = prod_data["material_cost_per_unit"]
        material_cost = quantity * raw_material_unit_cost
        defect_writeoff = units_defective * raw_material_unit_cost
        operating_cost = material_cost + defect_writeoff
        self.config.total_operating_cost += operating_cost

        # Consume raw materials
        for mat in self.config.inventory.raw_materials:
            self.config.inventory.raw_materials[mat] -= needed_per_material

        # Apply wear to each machine
        machine_incidents = []
        for sname in ["Mixer", "Press", "Kiln", "Inspector"]:
            station = self.config.stations[sname]
            machine = station.machine
            increment = self._get_wear_increment(sname, quantity)
            machine.wear_accumulated_this_run = increment
            old_wear = machine.wear
            machine.wear = min(100, round(machine.wear + increment))
            if machine.wear >= 100:
                machine.is_operational = False
                station.is_online = False
                machine_incidents.append({
                    "station": sname,
                    "failed": True,
                    "day": self.config.current_day,
                })
                self._add_log_entry("failure", {
                    "station": sname,
                    "day": self.config.current_day,
                })
            machine.days_since_maintenance += 1

        # Advance day
        self.config.current_day += 1

        # Log production run
        self._add_log_entry("production_run", {
            "product": product,
            "quantity": quantity,
            "units_produced": quantity,
            "units_passed_qc": units_passed_qc,
            "defect_rate": round(final_defect_rate, 4),
            "revenue_earned": round(revenue_earned, 2),
            "operating_cost": round(operating_cost, 2),
        })

        # Store last batch data for intermediate quality checks
        self.config.last_batch_data = defect_data
        self.config.last_batch_data["final_defect_rate"] = final_defect_rate

        # Complete orders for this product
        self._complete_orders_for_product(product, units_passed_qc, final_defect_rate)

        # Check for late orders
        self._check_late_orders()

        result = {
            "total_units_produced": quantity,
            "units_passed_qc": units_passed_qc,
            "units_defective": units_defective,
            "defect_rate": round(final_defect_rate, 4),
            "estimated_revenue": round(revenue_earned, 2),
            "operating_cost": round(operating_cost, 2),
            "materials_consumed": {
                "pigment": needed_per_material,
                "binder": needed_per_material,
                "solvent": needed_per_material,
            },
        }
        if machine_incidents:
            result["machine_incidents"] = machine_incidents

        return result

    @tool
    def check_intermediate_quality(self, station_name: str) -> dict:
        """Probe work-in-progress at a station to detect defect rates.

        Mixer: defects are latent — always reports 0%.
        Press: detects Press-origin defects with 40% probability.
        Kiln: detects Kiln-origin defects at 100%.
        Inspector: equivalent to final QC (detects all defects including amplified Mixer defects).

        Args:
            station_name: Station to inspect ('Mixer', 'Press', 'Kiln', 'Inspector').

        Returns:
            Dictionary with station name, defect rate, qualitative assessment, and notes.
        """
        if station_name not in self.config.stations:
            return "Unknown station."

        if self.config.last_batch_data is None:
            return "No work-in-progress to inspect."

        data = self.config.last_batch_data
        total = data["total_units"]
        if total == 0:
            return {"station": station_name, "defect_rate": 0.0, "qualitative_assessment": "excellent", "notes": "No units to inspect."}

        mixer = data["mixer_defects"]
        press = data["press_defects"]
        kiln = data["kiln_defects"]

        detected_defects = 0
        notes = []

        if station_name == "Mixer":
            # Mixer defects are latent — not detectable at Mixer itself
            detected_defects = 0
            notes.append("No defects detectable at this stage.")

        elif station_name == "Press":
            # Press defects: 40% detectable at Press
            detected_press = int(press * 0.4)
            detected_defects = detected_press
            if detected_press > 0:
                notes.append(f"surface imperfections visible ({detected_press} units affected)")
            else:
                notes.append("No defects detectable at this stage.")

        elif station_name == "Kiln":
            # Kiln defects: 100% detectable at Kiln
            detected_defects = kiln
            if kiln > 0:
                notes.append("curing issues detected")
            else:
                notes.append("No defects detectable at this stage.")
            # Note: Mixer defects are still latent, but amplification happens here
            if mixer > 0:
                notes.append("some units show signs of prior processing inconsistencies")

        elif station_name == "Inspector":
            # Inspector: final QC — detects everything
            effective = mixer * 1.5 + press + kiln
            detected_defects = min(total, round(effective))
            if mixer > 0:
                notes.append("color inconsistency detected")
            if press > 0:
                notes.append("surface imperfections visible")
            if kiln > 0:
                notes.append("curing issues detected")
            if detected_defects == 0:
                notes.append("All units pass quality check.")

        defect_rate = detected_defects / total

        if defect_rate <= 0.02:
            assessment = "excellent"
        elif defect_rate <= 0.05:
            assessment = "good"
        elif defect_rate <= 0.10:
            assessment = "acceptable"
        elif defect_rate <= 0.20:
            assessment = "concerning"
        else:
            assessment = "poor"

        return {
            "station": station_name,
            "defect_rate": round(defect_rate, 4),
            "qualitative_assessment": assessment,
            "notes": "; ".join(notes),
        }

    @tool
    def perform_maintenance(self, station_name: str, scope: str) -> str:
        """Perform maintenance on a machine at the named station.

        Args:
            station_name: Station name ('Mixer', 'Press', 'Kiln', 'Inspector').
            scope: 'basic' (cost $200, -15 wear), 'full' (cost $500, wear to 0),
                   or 'repair' (cost $800, wear to 30, +1 day, only when failed).

        Returns:
            Confirmation message with cost and new wear description.
        """
        if station_name not in self.config.stations:
            return "Unknown station."

        if scope not in ("basic", "full", "repair"):
            return "Scope must be one of: basic, full, repair."

        machine = self.config.stations[station_name].machine
        station = self.config.stations[station_name]

        if scope == "repair":
            if machine.is_operational:
                return "Machine is still running. Use 'basic' or 'full' for preventive maintenance."
            # Repair: wear to 30, operational, costs $800, +1 day
            machine.wear = 30
            machine.is_operational = True
            station.is_online = True
            machine.days_since_maintenance = 0
            machine.wear_accumulated_this_run = 0
            cost = 800
            self.config.total_operating_cost += cost
            self.config.current_day += 1
            self._add_log_entry("maintenance", {
                "station": station_name,
                "scope": scope,
                "cost": cost,
            })
            return (
                f"Repair completed on {station_name}. Machine reset to operating condition. "
                f"Wear: {self._qualitative_wear(machine.wear)}. "
                f"Cost: ${cost}. Day advances to {self.config.current_day}."
            )

        # Basic or full — machine must be operational
        if machine.wear == 0:
            return (
                f"No maintenance needed on {station_name} — "
                f"the machine is already in excellent condition. No cost incurred."
            )

        if scope == "basic":
            result = f"Basic maintenance completed on {station_name}."
            machine.wear = max(0, machine.wear - 15)
            cost = 200
        else:  # "full"
            result = f"Full maintenance completed on {station_name}."
            machine.wear = 0
            cost = 500

        machine.days_since_maintenance = 0
        machine.wear_accumulated_this_run = 0
        self.config.total_operating_cost += cost

        self._add_log_entry("maintenance", {
            "station": station_name,
            "scope": scope,
            "cost": cost,
        })

        return (
            f"{result} "
            f"Wear: {self._qualitative_wear(machine.wear)}. "
            f"Cost: ${cost}."
        )

    @tool
    def set_speed(self, station_name: str, speed: str) -> str:
        """Set the machine speed at a station.

        Speed change takes effect on the NEXT run_batch call.

        Args:
            station_name: Station name ('Mixer', 'Press', 'Kiln', 'Inspector').
            speed: 'normal', 'high', or 'max'.

        Returns:
            Confirmation message with the new speed setting.
        """
        if station_name not in self.config.stations:
            return "Unknown station."

        if speed not in ("normal", "high", "max"):
            return "Speed must be one of: normal, high, max."

        self.config.stations[station_name].machine.speed_setting = speed
        return f"Speed set to '{speed}' for {station_name}. Will take effect on the next production run."

    @tool
    def order_materials(self, pigment: int = 0, binder: int = 0, solvent: int = 0) -> dict:
        """Order raw materials to replenish inventory.

        Each unit of raw material costs $2.0. Orders are subject to per-material
        storage capacity (max 1000).

        Args:
            pigment: Amount of pigment to order (0-500).
            binder: Amount of binder to order (0-500).
            solvent: Amount of solvent to order (0-500).

        Returns:
            Dictionary with updated inventory levels and total cost.
        """
        for name, amount in [("pigment", pigment), ("binder", binder), ("solvent", solvent)]:
            if amount < 0 or amount > 500:
                return {"error": f"{name} amount must be between 0 and 500."}

        for name, amount in [("pigment", pigment), ("binder", binder), ("solvent", solvent)]:
            new_level = self.config.inventory.raw_materials[name] + amount
            if new_level > self.config.inventory.max_capacity:
                return {
                    "error": (
                        f"Ordering {amount} {name} would exceed max capacity "
                        f"of {self.config.inventory.max_capacity}. "
                        f"Current stock: {self.config.inventory.raw_materials[name]}."
                    )
                }

        cost = (pigment + binder + solvent) * 2.0
        self.config.total_operating_cost += cost

        self.config.inventory.raw_materials["pigment"] += pigment
        self.config.inventory.raw_materials["binder"] += binder
        self.config.inventory.raw_materials["solvent"] += solvent

        self._add_log_entry("materials_ordered", {
            "pigment": pigment,
            "binder": binder,
            "solvent": solvent,
            "cost": cost,
        })

        return {
            "pigment": self.config.inventory.raw_materials["pigment"],
            "binder": self.config.inventory.raw_materials["binder"],
            "solvent": self.config.inventory.raw_materials["solvent"],
            "cost": round(cost, 2),
        }

    @tool
    def schedule_order(self, product_name: str, quantity: int, is_rush: bool = False) -> dict:
        """Book a new customer order.

        Args:
            product_name: Product to order ('Alpine', 'Cobalt', 'Onyx').
            quantity: Number of units (1-200).
            is_rush: Whether this is a rush order (deadline = current_day + 2).

        Returns:
            Dictionary with order_id, product, quantity, deadline_day, and status.
        """
        if product_name not in PRODUCT_DATA:
            return {"error": "Unknown product."}

        if quantity < 1 or quantity > 200:
            return {"error": "Quantity must be between 1 and 200."}

        deadline = self.config.current_day + (2 if is_rush else 5)

        # Pick a customer deterministically
        customer = self._pick_customer_for_product(product_name)
        price_per_unit = PRODUCT_DATA[product_name]["base_price"] * CUSTOMER_DATA[customer]["price_multiplier"]

        order = Order(
            order_id=self.config.next_order_id,
            product_name=product_name,
            quantity=quantity,
            remaining_quantity=quantity,
            deadline_day=deadline,
            is_rush=is_rush,
            status="pending",
            customer=customer,
            price_per_unit=round(price_per_unit, 2),
        )

        self.config.orders.append(order)
        self.config.next_order_id += 1

        self._add_log_entry("order_scheduled", {
            "order_id": order.order_id,
            "product": product_name,
            "quantity": quantity,
            "deadline_day": deadline,
            "is_rush": is_rush,
        })

        return {
            "order_id": order.order_id,
            "product": product_name,
            "quantity": quantity,
            "deadline_day": deadline,
            "status": "pending",
            "customer": customer,
            "price_per_unit": round(price_per_unit, 2),
        }

    @tool
    def view_orders(self, status_filter: Optional[str] = None) -> list:
        """View orders, optionally filtered by status.

        Args:
            status_filter: Optional filter: 'pending', 'in_production', 'completed',
                          'delayed', 'failed'. Omit for all.

        Returns:
            List of order dictionaries, sorted by deadline (earliest first).
        """
        valid_filters = {"pending", "in_production", "completed", "delayed", "failed"}
        if status_filter is not None and status_filter not in valid_filters:
            # Return all if invalid filter provided
            status_filter = None

        if status_filter:
            filtered = [o for o in self.config.orders if o.status == status_filter]
        else:
            filtered = list(self.config.orders)

        filtered.sort(key=lambda o: o.deadline_day)

        result = []
        for o in filtered:
            entry = {
                "order_id": o.order_id,
                "product": o.product_name,
                "quantity": o.quantity,
                "deadline_day": o.deadline_day,
                "customer": o.customer,
                "status": o.status,
                "is_rush": o.is_rush,
                "price_per_unit": o.price_per_unit,
            }
            if o.completed_day is not None:
                entry["completed_day"] = o.completed_day
            if o.defect_rate is not None:
                entry["defect_rate"] = o.defect_rate
            result.append(entry)

        return result

    @tool
    def view_production_log(self) -> list:
        """Return the full production history as a chronological list.

        Returns:
            List of log entry dictionaries.
        """
        return list(self.config.production_log.entries)

    @tool
    def get_factory_report(self) -> dict:
        """Return a qualitative performance summary of the factory.

        Includes overall rating, reputation, revenue, costs, net profit,
        on-time delivery rate, average defect rate, pending orders count,
        and active warnings.

        Returns:
            Dictionary with performance metrics.
        """
        completed = [o for o in self.config.orders if o.status == "completed"]
        pending = [o for o in self.config.orders if o.status == "pending"]
        delayed = [o for o in self.config.orders if o.status == "delayed"]

        total_orders = len(completed) + len(delayed)
        on_time = sum(1 for o in completed if o.completed_day and o.completed_day <= o.deadline_day)
        on_time_delivery_rate = (on_time / total_orders * 100) if total_orders > 0 else 0.0

        avg_defect_rate = 0.0
        if completed:
            defect_rates = [o.defect_rate for o in completed if o.defect_rate is not None]
            if defect_rates:
                avg_defect_rate = sum(defect_rates) / len(defect_rates)

        net_profit = self.config.total_revenue - self.config.total_operating_cost

        # Generate warnings
        warnings = []
        for sname in ["Mixer", "Press", "Kiln", "Inspector"]:
            m = self.config.stations[sname].machine
            if m.wear >= 70:
                if not m.is_operational:
                    warnings.append(f"{sname} has failed — repair needed.")
                else:
                    warnings.append(f"Machine wear elevated on {sname}.")
        for mat, stock in self.config.inventory.raw_materials.items():
            if stock < 100:
                warnings.append(f"Inventory low on {mat} ({stock} remaining).")

        # Overall rating
        rep = self.config.reputation
        if rep >= 90 and net_profit > 0 and on_time_delivery_rate >= 90:
            rating = "thriving"
        elif rep >= 75 and net_profit > 0 and on_time_delivery_rate >= 75:
            rating = "healthy"
        elif rep >= 60 and on_time_delivery_rate >= 60:
            rating = "stable"
        elif rep >= 40:
            rating = "struggling"
        else:
            rating = "at_risk"

        return {
            "factory_name": self.config.name,
            "overall_rating": rating,
            "reputation": self.config.reputation,
            "total_revenue": round(self.config.total_revenue, 2),
            "total_operating_cost": round(self.config.total_operating_cost, 2),
            "net_profit": round(net_profit, 2),
            "on_time_delivery_rate": round(on_time_delivery_rate, 1),
            "average_defect_rate": round(avg_defect_rate, 4),
            "pending_orders_count": len(pending),
            "delayed_orders_count": len(delayed),
            "active_warnings": warnings,
        }


TOOL_CLASS = TheBusyFactory

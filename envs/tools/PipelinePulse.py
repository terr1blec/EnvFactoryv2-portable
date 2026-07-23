from pydantic import BaseModel, Field
from typing import Dict, List, Optional
import math

from src.utils.decorator import tool

# ============================================================
# Database Schema — Pydantic v2 models
# ============================================================

class PipelineEntry(BaseModel):
    """A single shipment in transit between echelons."""
    qty: int = Field(..., ge=0, description="Quantity of units in this shipment")
    weeks_remaining: int = Field(..., ge=0, le=2, description="Weeks until this shipment arrives (0 = arriving now)")

class Echelon(BaseModel):
    """A single echelon in the 4-tier supply chain."""
    echelon_id: str = Field(..., description="One of 'retailer', 'wholesaler', 'distributor', 'factory'")
    inventory: int = Field(default=12, ge=0, description="Units on hand at the start of the week")
    backlog: int = Field(default=0, ge=0, description="Cumulative unfilled orders from downstream")
    pipeline: List[PipelineEntry] = Field(default_factory=list, description="In-transit goods en route to this echelon (FIFO)")
    order_placed: int = Field(default=0, ge=0, le=50, description="Units ordered by this echelon from upstream this week")
    goods_received: int = Field(default=0, ge=0, description="Units arriving this week from pipeline")
    goods_shipped: int = Field(default=0, ge=0, description="Units shipped downstream this week")
    holding_cost_rate: float = Field(default=1.0, ge=0.0, description="Cost per unit per week held")
    backlog_cost_rate: float = Field(default=2.0, ge=0.0, description="Cost per unit per week backlogged")

class WeekHistory(BaseModel):
    """A single week's record for one echelon."""
    week: int = Field(..., ge=1, description="Week number")
    inventory_start: int = Field(..., ge=0, description="Inventory at start of the week before processing")
    goods_received: int = Field(..., ge=0, description="Units received from pipeline this week")
    demand_faced: int = Field(..., ge=0, description="Total demand faced this week (customer demand for retailer, downstream order + backlog for others)")
    goods_shipped: int = Field(..., ge=0, description="Units shipped downstream this week")
    backlog: int = Field(..., ge=0, description="Backlog remaining after fulfillment")
    inventory_end: int = Field(..., ge=0, description="Inventory after all processing (before spoilage)")
    order_placed: int = Field(..., ge=0, description="Units ordered by this echelon in this week")
    holding_cost: float = Field(..., ge=0.0, description="Holding cost incurred this week")
    backlog_cost: float = Field(..., ge=0.0, description="Backlog cost incurred this week")

class PipelinePulseState(BaseModel):
    """Top-level state holding the complete simulation state."""
    current_week: int = Field(default=1, ge=1, le=35, description="Current simulation week index")
    is_active: bool = Field(default=True, description="Whether the episode is still running")
    total_calls: int = Field(default=0, ge=0, le=250, description="Number of tool calls made so far")
    call_limit: int = Field(default=250, ge=1, description="Maximum allowed tool calls")
    cumulative_cost: float = Field(default=0.0, ge=0.0, description="Total accumulated holding + backlog costs")
    win_threshold: float = Field(default=2000.0, ge=0.0, description="Hidden threshold cumulative_cost must be below to win")
    episode_seed: int = Field(default=42, ge=0, description="Random seed for variations (demand step week, win threshold)")
    step_change_week: int = Field(default=5, ge=4, le=6, description="Week when customer demand steps from 4 to 8")
    echelons: Dict[str, Echelon] = Field(default_factory=dict, description="Four echelons keyed by id")
    history: Dict[str, List[WeekHistory]] = Field(default_factory=dict, description="Per-echelon weekly history logs")
    events: List[str] = Field(default_factory=list, description="Events generated during the most recent week processing")

    class Config:
        # Ensure that model_dump() returns a clean dict matching the schema
        pass

DATABASE_SCHEMA = [PipelineEntry, Echelon, WeekHistory, PipelinePulseState]

# ============================================================
# Environment Class
# ============================================================

class PipelinePulse:
    """Multi-echelon supply chain simulation over 35 weeks.

    The agent manages orders for Retailer, Wholesaler, Distributor, and Factory.
    Goods flow downstream through hidden 2-week lead times. Hidden mechanics
    include batch-ordering constraints, capacity limits, spoilage, and a
    step-change customer demand pattern.
    """

    ECHELON_ORDER = ["retailer", "wholesaler", "distributor", "factory"]
    DOWNSTREAM_MAP = {
        "wholesaler": "retailer",
        "distributor": "wholesaler",
        "factory": "distributor",
    }

    def __init__(self, config: dict):
        """Initialize environment; ALL state lives in self.config."""
        # Build default echelons if not provided
        if "echelons" not in config or not config.get("echelons"):
            config["echelons"] = self._default_echelons()

        if "history" not in config or not config.get("history"):
            config["history"] = {eid: [] for eid in self.ECHELON_ORDER}

        # Derive step_change_week and win_threshold from episode_seed if not explicitly set
        if "episode_seed" in config and "step_change_week" not in config:
            config["step_change_week"] = self._derive_step_change_week(config["episode_seed"])
        if "episode_seed" in config and "win_threshold" not in config:
            config["win_threshold"] = self._derive_win_threshold(config["episode_seed"])

        self.config = PipelinePulseState(**config)

    # ----- helpers --------------------------------------------------

    @staticmethod
    def _default_echelons() -> Dict[str, Echelon]:
        """Return the four echelons with initial inventory and pipeline."""
        def _make(ident: str) -> Echelon:
            return Echelon(
                echelon_id=ident,
                inventory=12,
                backlog=0,
                pipeline=[
                    PipelineEntry(qty=4, weeks_remaining=2),
                    PipelineEntry(qty=4, weeks_remaining=1),
                ],
                order_placed=0,
                goods_received=0,
                goods_shipped=0,
                holding_cost_rate=1.0,
                backlog_cost_rate=2.0,
            )
        return {
            "retailer": _make("retailer"),
            "wholesaler": _make("wholesaler"),
            "distributor": _make("distributor"),
            "factory": _make("factory"),
        }

    @staticmethod
    def _derive_step_change_week(seed: int) -> int:
        """Derive the demand step-change week (4, 5, or 6) from the seed."""
        return 4 + (seed % 3)

    @staticmethod
    def _derive_win_threshold(seed: int) -> float:
        """Derive the hidden win threshold ($1800–$2500) from the seed."""
        return 1800.0 + float(seed % 701)

    def _get_customer_demand(self, week: int) -> int:
        """Return the customer demand for the given week."""
        if week < self.config.step_change_week:
            return 4
        return 8

    def _echelon_snapshot(self, eid: str) -> dict:
        """Return a dict snapshot of one echelon's key fields."""
        e = self.config.echelons[eid]
        return {
            "inventory": e.inventory,
            "backlog": e.backlog,
            "goods_received": e.goods_received,
            "goods_shipped": e.goods_shipped,
            "pipeline": [{"qty": p.qty, "weeks_remaining": p.weeks_remaining} for p in e.pipeline],
        }

    def _all_echelons_snapshot(self) -> dict:
        """Return snapshot dict for all echelons."""
        return {eid: self._echelon_snapshot(eid) for eid in self.ECHELON_ORDER}

    # ----- internal week processing --------------------------------

    def _process_week(self, week: int) -> float:
        """Run the internal week-processing routine.

        Steps: A) Advance pipelines, B) Fulfill customer demand,
        C) Fulfill internal orders, D) Process factory production,
        E) Accrue costs, F) Check spoilage.

        Returns the week cost.
        """
        echs = self.config.echelons
        events = []
        # Record inventory_start for history
        inv_start = {eid: echs[eid].inventory for eid in self.ECHELON_ORDER}

        # Reset goods_received and goods_shipped for the new week
        for eid in self.ECHELON_ORDER:
            echs[eid].goods_received = 0
            echs[eid].goods_shipped = 0

        # ---- Step A: Advance pipelines (all echelons simultaneously) ----
        for eid in self.ECHELON_ORDER:
            e = echs[eid]
            arrived_qty = 0
            remaining = []
            for entry in e.pipeline:
                new_wr = entry.weeks_remaining - 1
                if new_wr == 0:
                    arrived_qty += entry.qty
                else:
                    remaining.append(PipelineEntry(qty=entry.qty, weeks_remaining=new_wr))
            e.pipeline = remaining
            e.goods_received = arrived_qty
            e.inventory += arrived_qty

        # ---- Step B: Fulfill customer demand at Retailer ----
        demand = self._get_customer_demand(week)
        ret = echs["retailer"]
        total_demand_retailer = demand + ret.backlog
        shipped_retailer = min(ret.inventory, total_demand_retailer)
        ret.goods_shipped = shipped_retailer
        ret.inventory -= shipped_retailer
        ret.backlog = total_demand_retailer - shipped_retailer

        # ---- Step C: Fulfill internal orders ----
        # Process in order: wholesaler, distributor, factory
        for eid in ["wholesaler", "distributor", "factory"]:
            e = echs[eid]
            downstream_id = self.DOWNSTREAM_MAP[eid]
            downstream_order = echs[downstream_id].order_placed
            total_demand = downstream_order + e.backlog
            shipped = min(e.inventory, total_demand)
            e.goods_shipped = shipped
            e.inventory -= shipped
            e.backlog = total_demand - shipped
            # Shipped goods go into the downstream echelon's pipeline (2-week lead time)
            if shipped > 0:
                echs[downstream_id].pipeline.append(
                    PipelineEntry(qty=shipped, weeks_remaining=2)
                )

        # ---- Step D: Factory production ----
        fac = echs["factory"]
        prod_qty = fac.order_placed
        if prod_qty > 0:
            fac.pipeline.append(
                PipelineEntry(qty=prod_qty, weeks_remaining=2)
            )

        # ---- Step E: Accrue costs ----
        week_cost = 0.0
        cost_details = {}  # Store per-echelon costs for history (pre-spoilage)
        for eid in self.ECHELON_ORDER:
            e = echs[eid]
            holding = e.inventory * e.holding_cost_rate
            backlog = e.backlog * e.backlog_cost_rate
            week_cost += holding + backlog
            cost_details[eid] = {"holding": holding, "backlog": backlog}
        self.config.cumulative_cost += week_cost

        # ---- Step F: Spoilage check ----
        for eid in self.ECHELON_ORDER:
            e = echs[eid]
            if e.inventory > 30:
                excess = e.inventory - 30
                e.inventory = 30
                events.append(
                    f"Inventory capacity exceeded at {eid}. {excess} units discarded as spoilage."
                )

        # ---- Record history ----
        for eid in self.ECHELON_ORDER:
            e = echs[eid]
            # Demand faced: for retailer it's customer demand; for others it's downstream's order_placed
            if eid == "retailer":
                demand_faced = demand
            else:
                downstream_id = self.DOWNSTREAM_MAP[eid]
                demand_faced = echs[downstream_id].order_placed
            # Use costs accrued in Step E (pre-spoilage) for accurate history
            hist_entry = WeekHistory(
                week=week,
                inventory_start=inv_start[eid],
                goods_received=e.goods_received,
                demand_faced=demand_faced,
                goods_shipped=e.goods_shipped,
                backlog=e.backlog,
                inventory_end=e.inventory,
                order_placed=e.order_placed,
                holding_cost=cost_details[eid]["holding"],
                backlog_cost=cost_details[eid]["backlog"],
            )
            self.config.history[eid].append(hist_entry)

        # Store events
        self.config.events = events
        return week_cost

    # ----- Agent-facing tools --------------------------------------

    @tool
    def place_orders(
        self,
        retailer_order: int,
        wholesaler_order: int,
        distributor_order: int,
        factory_order: int,
    ) -> dict:
        """Submit weekly order quantities and advance the simulation by one week.

        Validates all orders are integers 0–50. Applies hidden constraints:
        factory_order must be a multiple of 4 (rounded up if not) and cannot exceed 12 (capped silently).
        Then runs the week-processing routine: advance pipelines, fulfill demand,
        accrue costs, check spoilage. Increments current_week and total_calls.

        Args:
            retailer_order: Units ordered by Retailer from Wholesaler (0–50).
            wholesaler_order: Units ordered by Wholesaler from Distributor (0–50).
            distributor_order: Units ordered by Distributor from Factory (0–50).
            factory_order: Production quantity at Factory (0–50); subject to batch multiple-of-4 and capacity 12.

        Returns:
            A dictionary with the completed week summary: week_completed, customer_demand,
            echelons snapshot, week_cost, cumulative_cost, and events.
        """
        # Check if active
        if not self.config.is_active:
            return {"error": "Episode is not active. Call reset() to start a new episode."}

        # Validate types (basic Python validation)
        for name, val in [
            ("retailer_order", retailer_order),
            ("wholesaler_order", wholesaler_order),
            ("distributor_order", distributor_order),
            ("factory_order", factory_order),
        ]:
            if not isinstance(val, int) or isinstance(val, bool):
                return {"error": f"{name} must be an integer, got {type(val).__name__}."}
            if val < 0 or val > 50:
                return {"error": f"{name} must be between 0 and 50, got {val}."}

        events = []
        factory_original = factory_order

        # -- Factory capacity constraint (cap to 12) --
        if factory_order > 12:
            events.append(
                f"Factory production capacity is limited. Your order of {factory_order} exceeds maximum. Order capped at 12."
            )
            factory_order = 12

        # -- Factory batch constraint (round up to multiple of 4) --
        if factory_order % 4 != 0:
            rounded = math.ceil(factory_order / 4) * 4
            events.append(
                f"Factory production orders must be in batches of 4 units. Your order of {factory_original} has been rounded up to {rounded}."
            )
            factory_order = rounded

        # Store the orders
        self.config.echelons["retailer"].order_placed = retailer_order
        self.config.echelons["wholesaler"].order_placed = wholesaler_order
        self.config.echelons["distributor"].order_placed = distributor_order
        self.config.echelons["factory"].order_placed = factory_order

        week = self.config.current_week
        week_cost = self._process_week(week)

        # Prepend any factory constraint events to the week's events
        self.config.events = events + self.config.events

        # Advance week and calls
        self.config.current_week += 1
        self.config.total_calls += 1

        return {
            "week_completed": week,
            "customer_demand": self._get_customer_demand(week),
            "echelons": self._all_echelons_snapshot(),
            "week_cost": round(week_cost, 2),
            "cumulative_cost": round(self.config.cumulative_cost, 2),
            "events": self.config.events,
        }

    @tool
    def get_snapshot(self) -> dict:
        """Return a complete view of the current state without advancing the simulation.

        Shows the current week, active status, cumulative cost, total calls,
        the customer demand for the upcoming week, and full echelon data.

        Returns:
            A dictionary containing the current state snapshot.
        """
        return {
            "current_week": self.config.current_week,
            "is_active": self.config.is_active,
            "total_calls": self.config.total_calls,
            "call_limit": self.config.call_limit,
            "cumulative_cost": round(self.config.cumulative_cost, 2),
            "customer_demand": self._get_customer_demand(self.config.current_week),
            "echelons": self._all_echelons_snapshot(),
        }

    @tool
    def get_history(self, echelon_id: str) -> dict:
        """Return the chronological activity log for a specific echelon.

        Args:
            echelon_id: One of "retailer", "wholesaler", "distributor", "factory".

        Returns:
            A dictionary with echelon_id and a list of weekly history entries.
        """
        valid_ids = {"retailer", "wholesaler", "distributor", "factory"}
        if echelon_id not in valid_ids:
            return {
                "error": f"Invalid echelon_id '{echelon_id}'. Must be one of: {', '.join(sorted(valid_ids))}."
            }
        history_list = self.config.history.get(echelon_id, [])
        return {
            "echelon_id": echelon_id,
            "history": [
                {
                    "week": h.week,
                    "inventory_start": h.inventory_start,
                    "goods_received": h.goods_received,
                    "customer_demand": h.demand_faced,
                    "goods_shipped": h.goods_shipped,
                    "backlog": h.backlog,
                    "inventory_end": h.inventory_end,
                    "order_placed": h.order_placed,
                    "holding_cost": round(h.holding_cost, 2),
                    "backlog_cost": round(h.backlog_cost, 2),
                }
                for h in history_list
            ],
        }

    @tool
    def get_pipeline_graph(self) -> dict:
        """Return an ASCII table visualization of the current pipeline state for all echelons.

        Shows units in transit with 2 weeks remaining, 1 week remaining, and just arrived.

        Returns:
            A dictionary containing the pipeline graph as a string.
        """
        lines = [f"Pipeline Status (Week {self.config.current_week}):"]
        header = f"{'':>20} | {'In Transit (2 wk)':>17} | {'In Transit (1 wk)':>17} | {'Just Arrived':>12}"
        lines.append(header)
        lines.append("-" * len(header))
        for eid in self.ECHELON_ORDER:
            e = self.config.echelons[eid]
            wr2 = sum(p.qty for p in e.pipeline if p.weeks_remaining == 2)
            wr1 = sum(p.qty for p in e.pipeline if p.weeks_remaining == 1)
            arrived = e.goods_received
            label = eid.capitalize()
            if eid == "factory":
                label = "Factory (Prod)"
            lines.append(f"{label:>20} | {wr2:>17} | {wr1:>17} | {arrived:>12}")
        return {"graph": "\n".join(lines)}

    @tool
    def declare_success(self) -> dict:
        """Check whether the win condition has been met.

        Requires cumulative_cost < win_threshold AND current_week > 35.
        If both conditions are met, sets is_active=False and returns a success message.
        Otherwise returns a descriptive failure message without modifying state.

        Returns:
            A dictionary with a message indicating success or the reason for failure.
        """
        if self.config.current_week <= 35:
            return {
                "success": False,
                "message": f"Cannot declare success yet. Only {self.config.current_week - 1} of 35 weeks completed."
            }
        if self.config.cumulative_cost >= self.config.win_threshold:
            return {
                "success": False,
                "message": f"Cumulative cost ${self.config.cumulative_cost:.2f} exceeds the required threshold. Improve your strategy."
            }
        # Success!
        self.config.is_active = False
        return {
            "success": True,
            "message": f"Success! Cumulative cost ${self.config.cumulative_cost:.2f} is below the threshold."
        }

    @tool
    def reset(self) -> dict:
        """Reinitialize the environment with a fresh random seed.

        Generates a new episode_seed, step_change_week (4–6), and win_threshold ($1800–$2500).
        All state is reset to defaults.

        Returns:
            A confirmation with the initial state snapshot.
        """
        # Generate a new seed deterministically from the current seed
        new_seed = (self.config.episode_seed * 7 + 13) % 1000000
        step_change = self._derive_step_change_week(new_seed)
        threshold = self._derive_win_threshold(new_seed)

        # Build fresh state
        new_config = {
            "current_week": 1,
            "is_active": True,
            "total_calls": 0,
            "call_limit": 250,
            "cumulative_cost": 0.0,
            "win_threshold": threshold,
            "episode_seed": new_seed,
            "step_change_week": step_change,
            "echelons": self._default_echelons(),
            "history": {eid: [] for eid in self.ECHELON_ORDER},
            "events": [],
        }
        self.config = PipelinePulseState(**new_config)

        return {
            "message": "Environment reset successfully.",
            "state": {
                "current_week": self.config.current_week,
                "is_active": self.config.is_active,
                "cumulative_cost": round(self.config.cumulative_cost, 2),
                "total_calls": self.config.total_calls,
                "customer_demand": self._get_customer_demand(1),
                "echelons": self._all_echelons_snapshot(),
            },
        }


TOOL_CLASS = PipelinePulse

from pydantic import BaseModel, Field
from typing import Dict, List
import random
import math

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class Echelon(BaseModel):
    """A single echelon in the supply chain (retailer, wholesaler, distributor, or factory)."""
    echelon_id: str = Field(
        description="Unique identifier: 'retailer', 'wholesaler', 'distributor', or 'factory'"
    )
    inventory: int = Field(
        default=12, ge=0,
        description="Current on-hand inventory at the end of the week"
    )
    backlog: int = Field(
        default=0, ge=0,
        description="Cumulative unfilled orders from the downstream echelon; never negative"
    )
    pipeline: List[dict] = Field(
        default_factory=lambda: [
            {"qty": 4, "weeks_remaining": 2},
            {"qty": 4, "weeks_remaining": 1},
        ],
        description="In-transit goods en route from the upstream supplier. "
                    "Each entry: {'qty': int, 'weeks_remaining': int}. "
                    "Entries with weeks_remaining == 0 have arrived and are summed into goods_received."
    )
    order_placed: int = Field(
        default=0, ge=0,
        description="Order quantity the agent set for this echelon this week "
                    "(after possible rounding or capping)"
    )
    goods_received: int = Field(
        default=0, ge=0,
        description="Units received from the upstream supplier this week "
                    "(sum of pipeline entries that arrived)"
    )
    goods_shipped: int = Field(
        default=0, ge=0,
        description="Units shipped downstream this week "
                    "(min of available inventory and total demand)"
    )


class PipelinePulseState(BaseModel):
    """Top-level scenario model holding the full supply-chain state."""

    current_week: int = Field(
        default=1, ge=1, le=35,
        description="Current simulation week; starts at 1, increments by 1 after each successful place_orders."
    )
    is_active: bool = Field(
        default=True,
        description="True while the episode is ongoing; set to False when declare_success succeeds "
                    "or when total_calls reaches call_limit."
    )
    total_calls: int = Field(
        default=0, ge=0,
        description="Accumulated number of tool calls made this episode."
    )
    call_limit: int = Field(
        default=250, ge=0,
        description="Hard cap on total tool calls per episode."
    )
    customer_demand: int = Field(
        default=4, ge=0,
        description="Customer demand at the Retailer for the current week. "
                    "Changes stepwise from 4 to 8 between weeks 4-6."
    )
    cumulative_cost: float = Field(
        default=0.0, ge=0.0,
        description="Sum of all holding and backlog costs incurred so far."
    )
    win_threshold: float = Field(
        default=2000.0, ge=0.0, exclude=True,
        description="Hidden cost threshold for success (~$1800–$2500)."
    )
    episode_seed: int = Field(
        default=42, ge=0,
        description="Seed used for deterministic RNG (demand step week, win threshold)."
    )
    demand_step_week: int = Field(
        default=5, ge=4, le=6, exclude=True,
        description="Week when customer demand steps from 4 to 8."
    )
    events: List[str] = Field(
        default_factory=list,
        description="Events logged during the current week's processing (cleared each week)."
    )

    # The four echelons
    retailer: Echelon = Field(
        default_factory=lambda: Echelon(echelon_id="retailer")
    )
    wholesaler: Echelon = Field(
        default_factory=lambda: Echelon(echelon_id="wholesaler")
    )
    distributor: Echelon = Field(
        default_factory=lambda: Echelon(echelon_id="distributor")
    )
    factory: Echelon = Field(
        default_factory=lambda: Echelon(echelon_id="factory")
    )

    # Per-echelon historical logs
    retailer_history: List[dict] = Field(default_factory=list)
    wholesaler_history: List[dict] = Field(default_factory=list)
    distributor_history: List[dict] = Field(default_factory=list)
    factory_history: List[dict] = Field(default_factory=list)


DATABASE_SCHEMA = [Echelon, PipelinePulseState]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class PipelinePulse:
    """A 4-echelon serial supply chain simulation over 35 weeks.

    The agent places weekly orders for each echelon, managing inventory, backlog,
    and pipeline flows while discovering hidden lead times, demand patterns, batch
    constraints, capacity limits, and spoilage caps.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = PipelinePulseState(**config)

        # Ensure customer_demand matches the starting week
        self.config.customer_demand = self._demand_for_week(self.config.current_week)

    # -----------------------------------------------------------------------
    # Private helpers
    # -----------------------------------------------------------------------

    def _demand_for_week(self, week: int) -> int:
        """Return the customer demand for a given week (deterministic step function)."""
        return 4 if week < self.config.demand_step_week else 8

    def _get_echelon(self, eid: str):
        """Return the Echelon instance by its id string."""
        return getattr(self.config, eid)

    def _build_echelon_dict(self) -> dict:
        """Build the 'echelons' portion of the output dict from current state."""
        result = {}
        for eid in ("retailer", "wholesaler", "distributor", "factory"):
            e = self._get_echelon(eid)
            result[eid] = {
                "inventory": e.inventory,
                "backlog": e.backlog,
                "goods_received": e.goods_received,
                "goods_shipped": e.goods_shipped,
                "pipeline": list(e.pipeline),
            }
        return result

    def _record_history(self, eid: str, entry: dict):
        """Append a history entry for the given echelon."""
        getattr(self.config, f"{eid}_history").append(entry)

    # -----------------------------------------------------------------------
    # Agent tools
    # -----------------------------------------------------------------------

    @tool
    def place_orders(
        self,
        retailer_order: int,
        wholesaler_order: int,
        distributor_order: int,
        factory_order: int,
    ) -> dict:
        """Advance the simulation by one week.

        Validates inputs, applies hidden batch and capacity constraints, then
        runs the week-processing routine: advance pipelines, fulfill demand,
        produce, accrue costs, and check spoilage.

        Args:
            retailer_order: Units ordered by Retailer from Wholesaler (0–50).
            wholesaler_order: Units ordered by Wholesaler from Distributor (0–50).
            distributor_order: Units ordered by Distributor from Factory (0–50).
            factory_order: Production starts at Factory (0–50). Hidden constraints:
                           must be multiple of 4 (rounded up) and ≤ 12 (capped).

        Returns:
            Dictionary with the completed week's state, costs, and events.
        """
        # --- preconditions ---
        if not self.config.is_active:
            return {"error": "Episode is not active. Call reset to start a new episode."}

        if self.config.current_week > 35:
            return {"error": "All 35 weeks have been completed. Call declare_success or reset."}

        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False
            return {"error": "Call limit reached. Episode terminated."}

        # --- input validation ---
        orders = [
            ("retailer_order", retailer_order),
            ("wholesaler_order", wholesaler_order),
            ("distributor_order", distributor_order),
            ("factory_order", factory_order),
        ]
        for name, val in orders:
            if not isinstance(val, int):
                return {"error": f"{name} must be an integer, got {type(val).__name__}."}
            if val < 0 or val > 50:
                return {"error": f"{name} must be between 0 and 50, got {val}."}

        week_num = self.config.current_week

        # --- apply hidden factory constraints ---
        # Batch constraint (must be multiple of 4)
        if factory_order % 4 != 0:
            rounded = math.ceil(factory_order / 4) * 4
            self.config.events.append(
                f"Factory production orders must be in batches of 4 units. "
                f"Your order of {factory_order} has been rounded up to {rounded}."
            )
            factory_order = rounded

        # Capacity constraint (max 12)
        if factory_order > 12:
            self.config.events.append(
                f"Factory production capacity is limited. Your order of {factory_order} "
                f"exceeds maximum. Order capped at 12."
            )
            factory_order = 12

        # --- store orders ---
        self.config.retailer.order_placed = retailer_order
        self.config.wholesaler.order_placed = wholesaler_order
        self.config.distributor.order_placed = distributor_order
        self.config.factory.order_placed = factory_order

        # --- snapshot pre-week state for history ---
        pre_state = {}
        for eid in ("retailer", "wholesaler", "distributor", "factory"):
            e = self._get_echelon(eid)
            pre_state[eid] = {
                "inventory_start": e.inventory,
                "order_placed": e.order_placed,
            }

        # ----------------------------------------------------------------
        # STEP A — Advance pipelines (all echelons simultaneously)
        # ----------------------------------------------------------------
        for eid in ("retailer", "wholesaler", "distributor", "factory"):
            e = self._get_echelon(eid)
            received = 0
            remaining = []
            for entry in e.pipeline:
                entry["weeks_remaining"] -= 1
                if entry["weeks_remaining"] == 0:
                    received += entry["qty"]
                else:
                    remaining.append(entry)
            e.pipeline = remaining
            e.goods_received = received
            e.inventory += received

        # ----------------------------------------------------------------
        # STEP B — Reveal and fulfill customer demand at Retailer
        # ----------------------------------------------------------------
        demand = self._demand_for_week(week_num)
        self.config.customer_demand = demand

        ret = self.config.retailer
        total_demand_ret = demand + ret.backlog
        shipped_ret = min(ret.inventory, total_demand_ret)
        ret.goods_shipped = shipped_ret
        ret.inventory -= shipped_ret
        ret.backlog = total_demand_ret - shipped_ret

        # ----------------------------------------------------------------
        # STEP C — Fulfill internal orders (Wholesaler → Retailer,
        #          Distributor → Wholesaler, Factory → Distributor)
        # ----------------------------------------------------------------
        # (supplier_eid, downstream_eid)
        fulfillment_chain = [
            ("wholesaler", "retailer"),
            ("distributor", "wholesaler"),
            ("factory", "distributor"),
        ]
        for supplier_eid, downstream_eid in fulfillment_chain:
            sup = self._get_echelon(supplier_eid)
            dwn = self._get_echelon(downstream_eid)

            downstream_order = dwn.order_placed
            total_demand_sup = downstream_order + sup.backlog
            shipped_sup = min(sup.inventory, total_demand_sup)
            sup.goods_shipped = shipped_sup
            sup.inventory -= shipped_sup
            sup.backlog = total_demand_sup - shipped_sup

            # Enqueue shipped goods into downstream's pipeline (2-week lead time)
            if shipped_sup > 0:
                dwn.pipeline.append({"qty": shipped_sup, "weeks_remaining": 2})

        # ----------------------------------------------------------------
        # STEP D — Factory production pipeline
        # ----------------------------------------------------------------
        fac = self.config.factory
        if fac.order_placed > 0:
            fac.pipeline.append({"qty": fac.order_placed, "weeks_remaining": 2})

        # ----------------------------------------------------------------
        # STEP E — Accrue costs
        # ----------------------------------------------------------------
        week_cost = 0.0
        for eid in ("retailer", "wholesaler", "distributor", "factory"):
            e = self._get_echelon(eid)
            holding_cost = e.inventory * 1.0
            backlog_cost = e.backlog * 2.0
            week_cost += holding_cost + backlog_cost
            pre_state[eid]["holding_cost"] = holding_cost
            pre_state[eid]["backlog_cost"] = backlog_cost
            pre_state[eid]["inventory_end"] = e.inventory

        self.config.cumulative_cost = round(
            self.config.cumulative_cost + week_cost, 2
        )

        # ----------------------------------------------------------------
        # STEP F — Spoilage (inventory capacity limit of 30)
        # ----------------------------------------------------------------
        for eid in ("retailer", "wholesaler", "distributor", "factory"):
            e = self._get_echelon(eid)
            if e.inventory > 30:
                excess = e.inventory - 30
                self.config.events.append(
                    f"Inventory capacity exceeded at {eid}. {excess} units discarded as spoilage."
                )
                e.inventory = 30

        # ----------------------------------------------------------------
        # Record history for each echelon
        # ----------------------------------------------------------------
        downstream_map = {
            "wholesaler": "retailer",
            "distributor": "wholesaler",
            "factory": "distributor",
        }
        for eid in ("retailer", "wholesaler", "distributor", "factory"):
            e = self._get_echelon(eid)
            snap = pre_state[eid]
            entry = {
                "week": week_num,
                "inventory_start": snap["inventory_start"],
                "goods_received": e.goods_received,
                "goods_shipped": e.goods_shipped,
                "backlog": e.backlog,
                "inventory_end": e.inventory,
                "order_placed": snap["order_placed"],
                "holding_cost": snap["holding_cost"],
                "backlog_cost": snap["backlog_cost"],
            }
            if eid == "retailer":
                entry["customer_demand"] = demand
            else:
                entry["downstream_order"] = self._get_echelon(
                    downstream_map[eid]
                ).order_placed
            self._record_history(eid, entry)

        # ----------------------------------------------------------------
        # Advance week and counters
        # ----------------------------------------------------------------
        self.config.current_week += 1
        if self.config.current_week <= 35:
            self.config.customer_demand = self._demand_for_week(
                self.config.current_week
            )

        self.config.total_calls += 1

        # --- build response ---
        result = {
            "week_completed": week_num,
            "customer_demand": demand,
            "echelons": self._build_echelon_dict(),
            "week_cost": round(week_cost, 2),
            "cumulative_cost": self.config.cumulative_cost,
            "events": list(self.config.events),
        }
        self.config.events.clear()
        return result

    # -----------------------------------------------------------------------

    @tool
    def get_snapshot(self) -> dict:
        """Return the complete current state without advancing the simulation.

        No side effects. Returns the same structure as place_orders but
        reflecting the state before any orders are placed for the current week.
        The customer_demand field shows the demand that will apply in the
        upcoming week.

        Returns:
            Dictionary with current week, demand, echelon states, and running totals.
        """
        return {
            "current_week": self.config.current_week,
            "customer_demand": self.config.customer_demand,
            "echelons": self._build_echelon_dict(),
            "cumulative_cost": self.config.cumulative_cost,
            "total_calls": self.config.total_calls,
            "is_active": self.config.is_active,
        }

    # -----------------------------------------------------------------------

    @tool
    def get_history(self, echelon_id: str) -> dict:
        """Return a chronological log of the specified echelon's activity.

        Args:
            echelon_id: One of 'retailer', 'wholesaler', 'distributor', 'factory'.

        Returns:
            Dictionary with echelon_id and a list of per-week history entries.
        """
        valid = {"retailer", "wholesaler", "distributor", "factory"}
        if echelon_id not in valid:
            return {
                "error": f"Invalid echelon_id '{echelon_id}'. "
                         f"Must be one of: {', '.join(sorted(valid))}."
            }
        return {
            "echelon_id": echelon_id,
            "history": list(getattr(self.config, f"{echelon_id}_history")),
        }

    # -----------------------------------------------------------------------

    @tool
    def get_pipeline_graph(self) -> dict:
        """Return a human-readable ASCII table of the current pipeline state.

        No side effects.

        Returns:
            Dictionary with a 'graph' string field containing the table.
        """
        lines = [
            f"Pipeline Status (Week {self.config.current_week}):",
            f"{'':20} {'In Transit (2 wk)':>18} | {'In Transit (1 wk)':>18} | {'Just Arrived':>12}",
        ]
        for eid in ("retailer", "wholesaler", "distributor", "factory"):
            e = self._get_echelon(eid)
            in_2 = sum(
                entry["qty"] for entry in e.pipeline if entry["weeks_remaining"] == 2
            )
            in_1 = sum(
                entry["qty"] for entry in e.pipeline if entry["weeks_remaining"] == 1
            )
            arrived = e.goods_received
            label = (
                f"{eid.capitalize()}:{'':8}"
                if eid != "factory"
                else f"{eid.capitalize()} (Prod):"
            )
            lines.append(f"{label:20} {in_2:>18} | {in_1:>18} | {arrived:>12}")
        return {"graph": "\n".join(lines)}

    # -----------------------------------------------------------------------

    @tool
    def declare_success(self) -> dict:
        """Check win condition and declare success if met.

        Conditions: cumulative_cost < hidden win_threshold AND all 35 weeks
        completed (current_week > 35).

        Returns:
            Dictionary with a message describing the result.
        """
        if self.config.current_week <= 35:
            return {
                "message": (
                    f"Cannot declare success yet. Only {self.config.current_week} "
                    f"of 35 weeks completed."
                )
            }
        if self.config.cumulative_cost >= self.config.win_threshold:
            return {
                "message": (
                    f"Cumulative cost ${self.config.cumulative_cost:.2f} exceeds "
                    f"the required threshold. Improve your strategy."
                )
            }
        self.config.is_active = False
        return {
            "message": (
                f"Success! Cumulative cost ${self.config.cumulative_cost:.2f} "
                f"is below the threshold."
            ),
            "success": True,
        }

    # -----------------------------------------------------------------------

    @tool
    def reset(self) -> dict:
        """Reinitialize the environment with a fresh random seed.

        All state reset to defaults with a new demand step week and win threshold.

        Returns:
            Dictionary with confirmation message and initial state snapshot.
        """
        new_seed = self.config.episode_seed + 1
        rng = random.Random(new_seed)
        step_week = rng.choice([4, 5, 6])
        threshold = round(rng.uniform(1800.0, 2500.0), 2)

        self.config = PipelinePulseState(
            episode_seed=new_seed,
            demand_step_week=step_week,
            win_threshold=threshold,
        )
        # Ensure customer_demand is correct for week 1 with the new step_week
        self.config.customer_demand = self._demand_for_week(self.config.current_week)

        return {
            "message": "Environment reset successfully.",
            "initial_state": self.get_snapshot(),
        }


TOOL_CLASS = PipelinePulse

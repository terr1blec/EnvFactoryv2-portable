"""
TheFabLattice — Semiconductor Wafer Fabrication Management Environment.

Implements a re-entrant flow fab simulation with hidden mechanics:
photo dedication, queue time constraints, furnace batch processing,
machine degradation, defect propagation, and metrology sampling.
"""

from __future__ import annotations

import random as _random
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# =============================================================================
# DATABASE SCHEMA — Pydantic v2 models
# =============================================================================

class InspectionResult(BaseModel):
    """Result produced by a completed metrology inspection."""
    lot_id: str = Field(..., description="Which lot was inspected.")
    layer_inspected: int = Field(..., ge=1, description="Layer number when inspected.")
    detected_defects: int = Field(0, ge=0, description="Number of defects found.")
    defect_layers: List[int] = Field(default_factory=list, description="Layers where defects originated.")
    estimated_yield: float = Field(0.0, ge=0.0, le=100.0, description="Estimated remaining good die percentage.")
    recommendation: Optional[str] = Field(default=None, description="'scrap_recommended' if yield < 30%.")


class DefectRecord(BaseModel):
    """A single defect record stored in a lot's defect_map."""
    source_machine: str = Field(..., description="Machine ID that caused the defect.")
    defect_type: str = Field(..., description="Type of defect (e.g., 'particle', 'misalignment').")
    severity: float = Field(0.0, ge=0.0, description="Severity of the defect (0–1).")
    detected_layer: Optional[int] = Field(default=None, description="Layer at which this defect was detected.")


class Lot(BaseModel):
    """A group of 25 wafers moving through the process."""
    lot_id: str = Field(..., description="Unique ID like 'LOT-001'.")
    current_layer: int = Field(1, ge=1, le=4, description="Current layer (1–4).")
    current_step_in_layer: int = Field(0, ge=0, le=3, description="Step within layer (0=Photo,1=Etch,2=Dep,3=Furnace).")
    status: str = Field("active", pattern=r"^(active|queued|processing|completed|scrapped)$",
                        description="Lot status.")
    good_die: int = Field(2500, ge=0, description="Remaining good die count (starts at 2500).")
    defect_map: Dict[int, List[DefectRecord]] = Field(default_factory=dict,
                                                       description="Hidden: layer->defect records.")
    cumulative_defect_rate: float = Field(0.0, ge=0.0, description="Hidden: running defect probability per wafer.")
    queue_time_counter: int = Field(0, ge=0, description="Hidden: steps since finishing Etch.")
    photo_machine_id: Optional[str] = Field(default=None, description="Hidden: Photo machine for layer 1 dedication.")
    queue_time_violation: bool = Field(False, description="Hidden: True if queue_time_counter exceeded limit.")
    yield_at_completion: Optional[float] = Field(default=None, description="Final yield percentage.")
    is_held: bool = Field(False, description="Hidden: prevents dispatch when True.")


class Machine(BaseModel):
    """An individual processing tool at a work center."""
    machine_id: str = Field(..., description="Unique ID like 'Photo-1'.")
    workcenter: str = Field(..., description="Parent work center name.")
    state: str = Field("idle", pattern=r"^(idle|busy|pm|failed)$", description="Machine state.")
    current_lot: Optional[str] = Field(default=None, description="Lot ID being processed.")
    remaining_time: int = Field(0, ge=0, description="Steps until current lot finishes.")
    wafer_count_since_pm: int = Field(0, ge=0, description="Hidden: wafers processed since last PM.")
    pm_interval: int = Field(300, ge=1, description="Hidden: max wafer count before PM due.")
    is_pm_overdue: bool = Field(False, description="Hidden: True when wafer_count > pm_interval.")
    degradation_level: float = Field(0.0, ge=0.0, le=1.0, description="Hidden: 0–1 cumulative wear.")
    dedicated_lots: List[str] = Field(default_factory=list, description="Hidden: lot IDs first processed here (Photo only).")
    dedication_violation_count: int = Field(0, ge=0, description="Hidden: wrong-photo attempts.")
    # Batch processing fields (Furnace only)
    batch_pending: List[str] = Field(default_factory=list, description="Hidden: lot IDs assigned but waiting for batch.")

    @property
    def condition_label(self) -> str:
        """Qualitative condition from wafer_count_since_pm / pm_interval."""
        ratio = self.wafer_count_since_pm / self.pm_interval if self.pm_interval > 0 else 0
        if ratio <= 0.25:
            return "like_new"
        elif ratio <= 0.50:
            return "normal"
        elif ratio <= 0.75:
            return "used"
        elif ratio <= 1.00:
            return "due_for_pm"
        else:
            return "overdue"

    @property
    def wear_label(self) -> str:
        """Qualitative wear from degradation_level."""
        d = self.degradation_level
        if d <= 0.2:
            return "negligible"
        elif d <= 0.4:
            return "slight"
        elif d <= 0.6:
            return "noticeable"
        elif d <= 0.8:
            return "significant"
        else:
            return "severe"


class WorkCenter(BaseModel):
    """A group of identical or similar machines."""
    name: str = Field(..., description="One of: Photolithography, Etch, Deposition, Furnace.")
    machine_count: int = Field(..., ge=1, description="Number of machines.")
    machines: List[Machine] = Field(default_factory=list, description="Machine objects.")
    input_queue: List[str] = Field(default_factory=list, description="Lot IDs waiting at this work center.")
    step_index: int = Field(0, ge=0, le=3, description="Step in process flow (0–3).")


class MetrologyStation(BaseModel):
    """The shared inspection resource."""
    name: str = Field("Metrology", description="Fixed identifier.")
    state: str = Field("idle", pattern=r"^(idle|busy)$", description="State.")
    remaining_time: int = Field(0, ge=0, description="Steps until inspection completes.")
    pending_inspection_lot: Optional[str] = Field(default=None, description="Lot being inspected, if busy.")


class Fab(BaseModel):
    """Top-level scenario model holding the full fab state."""
    name: str = Field("TheFabLattice", description="Fixed fab identifier.")
    current_step: int = Field(0, ge=0, le=60, description="Cumulative time steps advanced.")
    work_centers: List[WorkCenter] = Field(default_factory=list, description="4 work centers: Photo, Etch, Dep, Furnace.")
    metrology_station: MetrologyStation = Field(default_factory=MetrologyStation, description="Shared inspection station.")
    lots: List[Lot] = Field(default_factory=list, description="Active lots in the fab.")
    total_good_die: int = Field(0, ge=0, description="Cumulative good die from completed lots.")
    total_yield_loss: int = Field(0, ge=0, description="Cumulative wafers scrapped.")
    metrology_budget: int = Field(20, ge=0, description="Remaining inspection operations.")
    step_counter: int = Field(0, ge=0, description="Count of advance_step calls.")
    notes: List[str] = Field(default_factory=list, description="Free-text notes recorded by assistant.")
    next_lot_number: int = Field(5, ge=5, description="Internal: next auto-increment lot number.")


DATABASE_SCHEMA = [InspectionResult, DefectRecord, Lot, Machine, WorkCenter, MetrologyStation, Fab]


# =============================================================================
# ENVIRONMENT CLASS
# =============================================================================

class TheFabLattice:
    """Semiconductor wafer fabrication management environment."""

    # Process times per workcenter (steps)
    PROCESS_TIMES = {
        "Photolithography": 2,
        "Etch": 1,
        "Deposition": 2,
        "Furnace": 3,
    }

    # PM intervals (wafers) per workcenter
    PM_INTERVALS = {
        "Photolithography": 300,
        "Etch": 400,
        "Deposition": 350,
        "Furnace": 200,
    }

    # Degradation added per lot (applies to Photo, Etch, Dep; Furnace uses per-batch)
    DEGRADATION_PER_LOT = 0.05
    DEGRADATION_PER_FURNACE_BATCH = 0.05

    # Workcenter names in process order
    WC_NAMES = ["Photolithography", "Etch", "Deposition", "Furnace"]

    # Machine IDs per workcenter
    MACHINE_IDS = {
        "Photolithography": ["Photo-1", "Photo-2", "Photo-3"],
        "Etch": ["Etch-1", "Etch-2"],
        "Deposition": ["Dep-1", "Dep-2"],
        "Furnace": ["Furn-1", "Furn-2"],
    }

    # Step index mapping
    WC_STEP_INDEX = {name: i for i, name in enumerate(WC_NAMES)}

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        # If config is empty or minimal, build the default initial state
        if not config or not config.get("work_centers"):
            config = self._build_default_config(config or {})
        self.config = Fab(**config)

    def _build_default_config(self, base: dict) -> dict:
        """Build a full default config from an (optionally partial) dict."""
        cfg = dict(base)

        # Build workcenters
        work_centers = []
        for wc_name in self.WC_NAMES:
            machine_ids = self.MACHINE_IDS[wc_name]
            pm_int = self.PM_INTERVALS[wc_name]
            machines = [
                Machine(
                    machine_id=mid,
                    workcenter=wc_name,
                    pm_interval=pm_int,
                )
                for mid in machine_ids
            ]
            wc = WorkCenter(
                name=wc_name,
                machine_count=len(machine_ids),
                machines=machines,
                step_index=self.WC_STEP_INDEX[wc_name],
            )
            work_centers.append(wc)

        cfg["work_centers"] = work_centers

        # Metrology station (separate field, not in work_centers list)
        cfg["metrology_station"] = MetrologyStation()

        # Build initial 4 lots
        # Three lots (LOT-001, LOT-002, LOT-003) are seeded at Furnace (layer 4,
        # step 3) so that dispatching them to a Furnace machine immediately forms
        # a batch of 3; one Furnace run then yields 'completed' status and
        # yield_at_completion observables within a short interaction budget.
        lots = [
            # LOT-001: layer 4, step 3 (Furnace), queued
            Lot(lot_id="LOT-001", current_layer=4, current_step_in_layer=3,
                status="queued", good_die=2000, photo_machine_id="Photo-1"),
            # LOT-002: layer 4, step 3 (Furnace), queued
            Lot(lot_id="LOT-002", current_layer=4, current_step_in_layer=3,
                status="queued", good_die=1900, photo_machine_id="Photo-1"),
            # LOT-003: layer 4, step 3 (Furnace), queued
            Lot(lot_id="LOT-003", current_layer=4, current_step_in_layer=3,
                status="queued", good_die=1800, photo_machine_id="Photo-1"),
            # LOT-004: layer 2, step 0 (Photo), queued — was on Photo-2
            Lot(lot_id="LOT-004", current_layer=2, current_step_in_layer=0,
                status="queued", good_die=2500, photo_machine_id="Photo-2"),
        ]
        cfg["lots"] = lots

        # Place lots in appropriate input queues
        # Photo queue: LOT-004 only (others are at Furnace)
        work_centers[0].input_queue = ["LOT-004"]
        # Etch queue: empty
        work_centers[1].input_queue = []
        # Dep queue: empty
        work_centers[2].input_queue = []
        # Furnace queue: LOT-001, LOT-002, LOT-003 (ready for immediate batch)
        work_centers[3].input_queue = ["LOT-001", "LOT-002", "LOT-003"]

        # Set dedication on Photo machines
        photo_wc = work_centers[0]
        photo_wc.machines[0].dedicated_lots = ["LOT-001", "LOT-002", "LOT-003"]  # Photo-1 has all three
        photo_wc.machines[1].dedicated_lots = ["LOT-004"]  # Photo-2 has LOT-004

        # Seed Photo-1 near PM-overdue / failure threshold:
        # pm_interval=300, so 1.2x = 360. Set wafer_count_since_pm=370 to
        # guarantee the failure check evaluates once time advances.
        photo_wc.machines[0].wafer_count_since_pm = 370
        photo_wc.machines[0].is_pm_overdue = True
        photo_wc.machines[0].degradation_level = 0.45  # noticeable wear

        cfg["next_lot_number"] = 5
        return cfg

    # ------------------------------------------------------------------
    # Deterministic helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _make_rng(*seeds: Any) -> _random.Random:
        """Create a deterministic RNG from state-derived seeds."""
        seed_str = "|".join(str(s) for s in seeds)
        numeric_seed = sum(ord(c) * (i + 1) for i, c in enumerate(seed_str)) % (2**31)
        return _random.Random(numeric_seed)

    def _get_defect_rate_from_degradation(self, deg: float) -> float:
        """Return the defect rate added by a machine at a given degradation level."""
        if deg >= 0.9:
            return 0.06
        elif deg >= 0.7:
            return 0.03
        elif deg >= 0.4:
            return 0.01
        return 0.0

    def _good_die_band(self, gd: int) -> str:
        """Qualitative band for good_die."""
        if gd > 2000:
            return "excellent"
        elif gd >= 1500:
            return "good"
        elif gd >= 1000:
            return "fair"
        elif gd >= 500:
            return "poor"
        else:
            return "critical"

    def _find_workcenter(self, name: str) -> Optional[WorkCenter]:
        """Find a work center by name."""
        for wc in self.config.work_centers:
            if wc.name == name:
                return wc
        return None

    def _find_machine(self, machine_id: str) -> Optional[Machine]:
        """Find a machine by ID across all work centers."""
        for wc in self.config.work_centers:
            for m in wc.machines:
                if m.machine_id == machine_id:
                    return m
        return None

    def _find_lot(self, lot_id: str) -> Optional[Lot]:
        """Find a lot by ID."""
        for lot in self.config.lots:
            if lot.lot_id == lot_id:
                return lot
        return None

    def _get_workcenter_for_step(self, step_index: int) -> WorkCenter:
        """Return the work center for a given step index (0–3)."""
        for wc in self.config.work_centers:
            if wc.step_index == step_index:
                return wc
        # Fallback
        return self.config.work_centers[step_index]

    def _remove_lot_from_all_queues(self, lot_id: str):
        """Remove a lot from any work center input queue."""
        for wc in self.config.work_centers:
            if lot_id in wc.input_queue:
                wc.input_queue.remove(lot_id)

    def _compute_congestion_penalties(self) -> Dict[str, int]:
        """Compute extra remaining_time per step for upstream machines due to congestion.

        When a work center's input queue reaches length >= 6, for each lot beyond 6,
        all upstream busy machines get +1 added to remaining_time per step.
        """
        penalties: Dict[str, int] = {}
        for wc in self.config.work_centers:
            qlen = len(wc.input_queue)
            if qlen >= 6:
                extra = qlen - 5  # 6->1, 7->2, etc.
                # Apply to all upstream work centers (lower step_index)
                for other_wc in self.config.work_centers:
                    if other_wc.step_index < wc.step_index:
                        for m in other_wc.machines:
                            if m.state == "busy":
                                penalties[m.machine_id] = penalties.get(m.machine_id, 0) + extra
        return penalties

    def _process_lot_completion(self, machine: Machine, lot: Lot, narrative: List[str], is_batch: bool = False):
        """Process a lot that just finished on a machine.

        Args:
            machine: The machine that processed the lot.
            lot: The lot that finished.
            narrative: List of narrative strings to append to.
            is_batch: If True (Furnace batch), machine wear is handled by the caller.
        """
        # 1. Compute defect addition from degradation + dedication violations
        deg_rate = self._get_defect_rate_from_degradation(machine.degradation_level)
        violation_penalty = machine.dedication_violation_count * 0.02
        step_defect_rate = deg_rate + violation_penalty

        # Add to lot's cumulative defect rate
        lot.cumulative_defect_rate += step_defect_rate

        # Record defect in defect_map if there's any defect contribution
        if step_defect_rate > 0:
            layer = lot.current_layer
            if layer not in lot.defect_map:
                lot.defect_map[layer] = []
            lot.defect_map[layer].append(DefectRecord(
                source_machine=machine.machine_id,
                defect_type="degradation" if deg_rate > 0 else "misalignment",
                severity=min(step_defect_rate * 10, 1.0),
            ))

        # 2. Decrement good_die based on cumulative defect rate
        dies_lost = int(lot.cumulative_defect_rate * 2500)
        if dies_lost > 0 and lot.good_die > 0:
            actual_loss = min(dies_lost, lot.good_die)
            lot.good_die -= actual_loss
            narrative.append(f"  Lot {lot.lot_id} lost {actual_loss} good die (defect rate {lot.cumulative_defect_rate:.4f}).")

        # 3. Increment machine wear (skip for Furnace batch — handled by caller)
        if not is_batch:
            machine.wafer_count_since_pm += 25
            machine.degradation_level = min(1.0, machine.degradation_level + self.DEGRADATION_PER_LOT)
            if machine.wafer_count_since_pm > machine.pm_interval:
                machine.is_pm_overdue = True

        # 4. Move lot to next step
        current_step = lot.current_step_in_layer
        next_step = current_step + 1

        if next_step >= 4:
            # Completed Furnace — check layer completion
            if lot.current_layer >= 4:
                # Lot completed all 4 layers!
                lot.status = "completed"
                lot.yield_at_completion = lot.good_die / 2500.0
                self.config.total_good_die += lot.good_die
                narrative.append(f"  Lot {lot.lot_id} COMPLETED all 4 layers! Final yield: {lot.yield_at_completion:.1%} ({lot.good_die} good die).")
            else:
                # Advance to next layer, back to Photo
                lot.current_layer += 1
                lot.current_step_in_layer = 0
                lot.status = "queued"
                # Send to Photo input queue
                photo_wc = self._get_workcenter_for_step(0)
                photo_wc.input_queue.append(lot.lot_id)
                narrative.append(f"  Lot {lot.lot_id} advanced to layer {lot.current_layer}, step 0 (Photolithography).")
        else:
            # Move to next work center
            lot.current_step_in_layer = next_step
            lot.status = "queued"

            # If moving from Etch (step 1) to Dep (step 2), reset queue_time_counter
            if next_step == 2:
                lot.queue_time_counter = 0
                lot.queue_time_violation = False

            next_wc = self._get_workcenter_for_step(next_step)
            next_wc.input_queue.append(lot.lot_id)
            narrative.append(f"  Lot {lot.lot_id} moved to {next_wc.name} (step {next_step}).")

        # Clear machine from lot (only for non-batch; batch cleared by caller)
        if not is_batch:
            machine.current_lot = None
            machine.state = "idle"
            machine.remaining_time = 0

    # ------------------------------------------------------------------
    # TOOLS
    # ------------------------------------------------------------------

    @tool
    def get_fab_status(self) -> dict:
        """Return a summary of the fab's overall status.

        Returns:
            Dictionary with fab name, current_step, total_good_die, total_yield_loss,
            metrology_budget, work center summaries, and lot list with qualitative bands.
        """
        wc_summaries = []
        for wc in self.config.work_centers:
            machines_info = []
            for m in wc.machines:
                machines_info.append({
                    "machine_id": m.machine_id,
                    "state": m.state,
                    "current_lot": m.current_lot,
                    "remaining_time": m.remaining_time,
                })
            wc_summaries.append({
                "name": wc.name,
                "input_queue_length": len(wc.input_queue),
                "machines": machines_info,
            })

        lots_info = []
        for lot in self.config.lots:
            if lot.status in ("completed", "scrapped"):
                continue
            lots_info.append({
                "lot_id": lot.lot_id,
                "current_layer": lot.current_layer,
                "current_step_in_layer": lot.current_step_in_layer,
                "status": lot.status,
                "good_die_band": self._good_die_band(lot.good_die),
            })

        return {
            "name": self.config.name,
            "current_step": self.config.current_step,
            "total_good_die": self.config.total_good_die,
            "total_yield_loss": self.config.total_yield_loss,
            "metrology_budget": self.config.metrology_budget,
            "work_centers": wc_summaries,
            "lots": lots_info,
        }

    @tool
    def inspect_workcenter(self, workcenter_name: str) -> dict:
        """Inspect a work center, returning machine states and queue info.

        Args:
            workcenter_name: Name of the work center (e.g., 'Photolithography', 'Etch').

        Returns:
            Dictionary with workcenter name, machine_count, machine list,
            input_queue length, and congestion label.
        """
        wc = self._find_workcenter(workcenter_name)
        if wc is None:
            return {"error": f"Unknown work center: {workcenter_name}"}

        machines_info = []
        for m in wc.machines:
            machines_info.append({
                "machine_id": m.machine_id,
                "state": m.state,
                "current_lot": m.current_lot,
                "remaining_time": m.remaining_time,
            })

        qlen = len(wc.input_queue)
        if qlen < 3:
            congestion = "low"
        elif qlen <= 5:
            congestion = "moderate"
        elif qlen <= 8:
            congestion = "high"
        else:
            congestion = "critical"

        return {
            "name": wc.name,
            "machine_count": wc.machine_count,
            "machines": machines_info,
            "input_queue_length": qlen,
            "congestion": congestion,
        }

    @tool
    def inspect_machine(self, machine_id: str) -> dict:
        """Inspect an individual machine's status and health.

        Args:
            machine_id: Machine identifier (e.g., 'Photo-1').

        Returns:
            Dictionary with machine_id, workcenter, state, current_lot,
            remaining_time, condition label, and wear label.
        """
        m = self._find_machine(machine_id)
        if m is None:
            return {"error": f"Unknown machine: {machine_id}"}
        return {
            "machine_id": m.machine_id,
            "workcenter": m.workcenter,
            "state": m.state,
            "current_lot": m.current_lot,
            "remaining_time": m.remaining_time,
            "condition": m.condition_label,
            "wear": m.wear_label,
        }

    @tool
    def inspect_lot(self, lot_id: str) -> dict:
        """Inspect a lot's status and qualitative health.

        Args:
            lot_id: Lot identifier (e.g., 'LOT-001').

        Returns:
            Dictionary with lot_id, current_layer, current_step_in_layer,
            status, good_die_band, and optional queue_time_warning.
        """
        lot = self._find_lot(lot_id)
        if lot is None:
            return {"error": f"Unknown lot: {lot_id}"}

        result = {
            "lot_id": lot.lot_id,
            "current_layer": lot.current_layer,
            "current_step_in_layer": lot.current_step_in_layer,
            "status": lot.status,
            "good_die_band": self._good_die_band(lot.good_die),
        }

        # Queue time warning
        if lot.current_step_in_layer == 2 and lot.queue_time_counter > 0:
            result["queue_time_warning"] = (
                f"Warning: Lot has been waiting {lot.queue_time_counter} steps since etch."
            )

        return result

    @tool
    def dispatch_lot(self, lot_id: str, machine_id: str) -> dict:
        """Dispatch a lot from its current work center queue to an idle machine.

        Args:
            lot_id: Lot to dispatch.
            machine_id: Target machine.

        Returns:
            Confirmation or refusal message.
        """
        lot = self._find_lot(lot_id)
        if lot is None:
            return {"error": f"Unknown lot: {lot_id}"}

        if lot.status in ("completed", "scrapped"):
            return {"error": f"Lot {lot_id} is already {lot.status}."}

        machine = self._find_machine(machine_id)
        if machine is None:
            return {"error": f"Unknown machine: {machine_id}"}

        if machine.state not in ("idle",):
            return {"error": f"Machine {machine_id} is not idle (state={machine.state})."}

        if lot.is_held:
            return {"error": f"Lot {lot_id} is currently on hold. Release it before dispatching."}

        # Determine which work center this lot needs
        step = lot.current_step_in_layer
        needed_wc_name = self.WC_NAMES[step]

        # Check machine belongs to the correct work center
        if machine.workcenter != needed_wc_name:
            return {"error": f"Machine {machine_id} is in {machine.workcenter}, but lot {lot_id} needs {needed_wc_name} (step {step})."}

        # Check lot is in the right input queue
        current_wc = self._get_workcenter_for_step(step)
        if lot.lot_id not in current_wc.input_queue:
            return {"error": f"Lot {lot_id} is not in the {current_wc.name} input queue."}

        # --- Photo dedication check ---
        if needed_wc_name == "Photolithography":
            dedication_conflict = (lot.photo_machine_id is not None and
                                   lot.photo_machine_id != machine_id)
            if dedication_conflict:
                # G1 design mechanic: increment violation counter as a purposeful
                # side-effect of the refusal itself. This is NOT a precondition
                # validation error that must leave state unchanged — the increment
                # IS the intended consequence, increasing the lot's defect rate
                # on subsequent processing steps.
                machine.dedication_violation_count += 1
                return {
                    "error": (
                        f"Dispatch refused: Lot {lot_id} is dedicated to {lot.photo_machine_id} "
                        "for alignment integrity. Routing to a different photo tool risks overlay misalignment."
                    )
                }
            # Set dedication on first use (only reached if no conflict)
            if lot.photo_machine_id is None:
                lot.photo_machine_id = machine_id
                if lot.lot_id not in machine.dedicated_lots:
                    machine.dedicated_lots.append(lot.lot_id)

        # Remove from queue
        current_wc.input_queue.remove(lot.lot_id)

        # --- Furnace batch processing ---
        if needed_wc_name == "Furnace":
            # Add to batch pending
            machine.batch_pending.append(lot.lot_id)
            batch_size = len(machine.batch_pending)

            if batch_size < 3:
                lot.status = "queued"
                return {
                    "message": f"Lot {lot_id} assigned to {machine_id}. Waiting for {3 - batch_size} more lots to form a batch."
                }
            else:
                # Batch is full — start processing all 3 lots
                machine.state = "busy"
                machine.remaining_time = self.PROCESS_TIMES["Furnace"]
                machine.current_lot = lot_id  # Primary lot reference
                lot.status = "processing"
                return {
                    "message": f"Batch of 3 lots assigned to {machine_id}. Processing started ({machine.remaining_time} steps). Lots: {', '.join(machine.batch_pending)}."
                }

        # --- Normal dispatch (Photo, Etch, Dep) ---
        process_time = self.PROCESS_TIMES[needed_wc_name]
        machine.state = "busy"
        machine.current_lot = lot_id
        machine.remaining_time = process_time
        lot.status = "processing"

        return {
            "message": f"Lot {lot_id} dispatched to {machine_id}. Processing time: {process_time} steps."
        }

    @tool
    def release_lot(self) -> dict:
        """Release a new lot into the fab at the Photolithography input queue.

        Only allowed if fewer than 6 lots are currently active
        (not completed or scrapped).

        Returns:
            Dictionary with the new lot_id.
        """
        active_count = sum(1 for lot in self.config.lots
                           if lot.status not in ("completed", "scrapped"))
        if active_count >= 6:
            return {"error": "Cannot release more lots: maximum 6 active lots in the fab."}

        # Auto-increment lot number
        num = self.config.next_lot_number
        self.config.next_lot_number = num + 1
        lot_id = f"LOT-{num:03d}"

        new_lot = Lot(lot_id=lot_id)
        self.config.lots.append(new_lot)

        # Add to Photo input queue
        photo_wc = self._get_workcenter_for_step(0)
        photo_wc.input_queue.append(lot_id)

        return {"lot_id": lot_id, "message": f"New lot {lot_id} released at Photolithography."}

    @tool
    def advance_step(self) -> dict:
        """Advance the fab by one time step, processing all in-progress actions.

        Returns:
            Narrative summary of events during this step.
        """
        if self.config.current_step >= 60:
            return {"message": "Maximum simulation steps (60) reached. No further advancement possible."}

        self.config.current_step += 1
        self.config.step_counter += 1

        narrative = [f"--- Step {self.config.current_step} ---"]

        # ---- Congestion penalties ----
        congestion = self._compute_congestion_penalties()

        # ---- 1. Decrement timers and complete processing ----
        lots_to_process = []  # (machine, lot) pairs where processing finished

        for wc in self.config.work_centers:
            for machine in wc.machines:
                if machine.state == "busy" and machine.remaining_time > 0:
                    # Apply congestion penalty
                    penalty = congestion.get(machine.machine_id, 0)
                    if penalty > 0:
                        machine.remaining_time += penalty

                    machine.remaining_time -= 1

                    if machine.remaining_time <= 0:
                        # Machine completed its lot
                        lot = self._find_lot(machine.current_lot)
                        if lot is not None:
                            lots_to_process.append((machine, lot))
                            narrative.append(f"  Machine {machine.machine_id} completed processing Lot {lot.lot_id}.")
                        else:
                            narrative.append(f"  Machine {machine.machine_id} completed but lot not found (clearing).")
                            machine.current_lot = None
                            machine.state = "idle"

                # PM completion
                elif machine.state == "pm" and machine.remaining_time > 0:
                    machine.remaining_time -= 1
                    if machine.remaining_time <= 0:
                        machine.state = "idle"
                        machine.wafer_count_since_pm = 0
                        machine.degradation_level /= 2.0
                        machine.is_pm_overdue = False
                        narrative.append(f"  Machine {machine.machine_id} PM completed. Now idle.")

        # Process completions
        for machine, lot in lots_to_process:
            is_furnace = (machine.workcenter == "Furnace")
            if is_furnace:
                # Furnace batch: process ALL lots in the batch
                batch_lot_ids = list(machine.batch_pending)
                for bl_id in batch_lot_ids:
                    bl = self._find_lot(bl_id)
                    if bl is not None:
                        self._process_lot_completion(machine, bl, narrative, is_batch=True)
                # Apply batch-level wear once (not per-lot)
                machine.wafer_count_since_pm += 75  # 3 lots x 25 wafers
                machine.degradation_level = min(1.0, machine.degradation_level + self.DEGRADATION_PER_FURNACE_BATCH)
                if machine.wafer_count_since_pm > machine.pm_interval:
                    machine.is_pm_overdue = True
                machine.batch_pending = []
                machine.current_lot = None
                machine.state = "idle"
                machine.remaining_time = 0
                narrative.append(f"  Furnace batch completed on {machine.machine_id}.")
            else:
                self._process_lot_completion(machine, lot, narrative)

        # ---- 1b. Metrology station timer ----
        metrology = self.config.metrology_station
        if metrology.state == "busy" and metrology.remaining_time > 0:
            metrology.remaining_time -= 1
            if metrology.remaining_time <= 0:
                metrology.state = "idle"
                metrology.pending_inspection_lot = None

        # ---- 2. Queue time check (Etch → Deposition) ----
        dep_wc = self._get_workcenter_for_step(2)
        lots_to_scrap = []
        for lot_id in list(dep_wc.input_queue):
            lot = self._find_lot(lot_id)
            if lot is None:
                continue
            # Only check lots that just came from Etch
            if lot.current_step_in_layer == 2 and lot.status == "queued":
                lot.queue_time_counter += 1
                if lot.queue_time_counter > 3:
                    lot.queue_time_violation = True
                    lots_to_scrap.append(lot)

        for lot in lots_to_scrap:
            lot.status = "scrapped"
            self.config.total_yield_loss += 25
            narrative.append(
                f"  Lot {lot.lot_id} SCRAPPED — exceeded queue time limit between etch and deposition. "
                "Native oxide growth compromised gate oxide integrity."
            )
            self._remove_lot_from_all_queues(lot.lot_id)

        # ---- 3. PM/Failure check ----
        for wc in self.config.work_centers:
            for machine in wc.machines:
                if machine.is_pm_overdue and machine.wafer_count_since_pm > machine.pm_interval * 1.2:
                    # 30% chance of failure per step
                    rng = self._make_rng("failure", machine.machine_id, self.config.current_step)
                    if rng.random() < 0.30:
                        # Machine fails
                        machine.state = "failed"
                        ejected_lot_id = machine.current_lot
                        machine.current_lot = None
                        machine.remaining_time = 0

                        # Eject all lots (all batch lots if Furnace, or single lot)
                        all_ejected = []
                        if machine.workcenter == "Furnace" and machine.batch_pending:
                            all_ejected = list(machine.batch_pending)
                            machine.batch_pending = []
                        elif ejected_lot_id:
                            all_ejected = [ejected_lot_id]

                        for el_id in all_ejected:
                            ejected_lot = self._find_lot(el_id)
                            if ejected_lot:
                                # Add severe defect
                                layer = ejected_lot.current_layer
                                if layer not in ejected_lot.defect_map:
                                    ejected_lot.defect_map[layer] = []
                                ejected_lot.defect_map[layer].append(DefectRecord(
                                    source_machine=machine.machine_id,
                                    defect_type="particle_contamination",
                                    severity=0.9,
                                ))
                                # Return lot to queue
                                step = ejected_lot.current_step_in_layer
                                wc_for_lot = self._get_workcenter_for_step(step)
                                if ejected_lot.lot_id not in wc_for_lot.input_queue:
                                    wc_for_lot.input_queue.append(ejected_lot.lot_id)
                                ejected_lot.status = "queued"

                        if all_ejected:
                            narrative.append(
                                f"  Machine {machine.machine_id} has FAILED. "
                                f"Lot(s) {', '.join(all_ejected)} ejected with possible particle contamination."
                            )
                        else:
                            narrative.append(
                                f"  Machine {machine.machine_id} has FAILED (no lot)."
                            )

        # ---- 4. Clean up stale batch_pending on idle Furnace machines ----
        for wc in self.config.work_centers:
            if wc.name == "Furnace":
                furnace_wc = wc
                for machine in wc.machines:
                    if machine.state == "idle" and machine.batch_pending:
                        for bl_id in list(machine.batch_pending):
                            lot = self._find_lot(bl_id)
                            if lot and lot.status != "processing":
                                # Return orphaned lot to Furnace input queue
                                if bl_id not in furnace_wc.input_queue:
                                    furnace_wc.input_queue.append(bl_id)
                                lot.status = "queued"
                        machine.batch_pending = []

        narrative.append(f"  Step complete. Metrology budget: {self.config.metrology_budget}.")

        return {"message": "\n".join(narrative)}

    @tool
    def perform_pm(self, machine_id: str) -> dict:
        """Perform preventive maintenance on a machine.

        Args:
            machine_id: Machine to perform PM on.

        Returns:
            Confirmation with estimated downtime.
        """
        machine = self._find_machine(machine_id)
        if machine is None:
            return {"error": f"Unknown machine: {machine_id}"}

        if machine.state == "busy":
            return {"error": f"Cannot perform PM on {machine_id}: machine is busy processing."}

        if machine.state == "pm":
            return {"error": f"Cannot perform PM on {machine_id}: already in PM."}

        # Determine downtime
        if machine.state == "failed":
            downtime = 3
        else:
            downtime = 2

        machine.state = "pm"
        machine.remaining_time = downtime

        return {
            "message": f"PM initiated on {machine_id}. Estimated downtime: {downtime} steps."
        }

    @tool
    def run_inspection(self, lot_id: str) -> dict:
        """Run a full metrology inspection on a lot, consuming 1 budget.

        Args:
            lot_id: Lot to inspect.

        Returns:
            Confirmation and InspectionResult.
        """
        if self.config.metrology_station.state != "idle":
            return {"error": "Metrology station is already busy with an inspection. Wait for it to complete."}

        if self.config.metrology_budget <= 0:
            return {"error": "Metrology budget exhausted. No inspections remaining."}

        lot = self._find_lot(lot_id)
        if lot is None:
            return {"error": f"Unknown lot: {lot_id}"}
        if lot.status in ("completed", "scrapped"):
            return {"error": f"Lot {lot_id} is already {lot.status}."}

        # Consume budget
        self.config.metrology_budget -= 1

        # Set metrology station busy
        metrology = self.config.metrology_station
        metrology.state = "busy"
        metrology.remaining_time = 1
        metrology.pending_inspection_lot = lot_id

        # Compute inspection result
        result = self._compute_inspection_result(lot, detection_profile="full")

        return {
            "message": f"Inspection initiated on {lot_id}. Metrology budget remaining: {self.config.metrology_budget}.",
            "result": result.model_dump(),
        }

    def _compute_inspection_result(self, lot: Lot, detection_profile: str = "full") -> InspectionResult:
        """Compute an inspection result for a lot with layer-dependent detection rates.

        Args:
            lot: The lot to inspect.
            detection_profile: 'full' (run_inspection) or 'sample' (sample_lot).

        Returns:
            InspectionResult with detected defects and estimated yield.
        """
        # Detection rates by depth from current layer
        if detection_profile == "full":
            rates_by_depth = {0: 0.9, 1: 0.7, 2: 0.5, 3: 0.3}
        else:  # sample
            rates_by_depth = {0: 0.6, 1: 0.4, 2: 0.25, 3: 0.15}

        current_layer = lot.current_layer
        detected_defects = 0
        defect_layers_set: set = set()

        # Iterate through defect_map
        for layer, defects in lot.defect_map.items():
            depth = current_layer - layer
            prob = rates_by_depth.get(depth, 0.1)

            rng = self._make_rng("inspection", lot.lot_id, layer, depth, self.config.current_step)
            for defect in defects:
                if rng.random() < prob:
                    detected_defects += 1
                    defect_layers_set.add(layer)

        defect_layers = sorted(defect_layers_set)

        # Estimated yield = remaining good_die / 2500
        estimated_yield = (lot.good_die / 2500.0) * 100.0

        recommendation = None
        if estimated_yield < 30.0:
            recommendation = "scrap_recommended"

        return InspectionResult(
            lot_id=lot.lot_id,
            layer_inspected=current_layer,
            detected_defects=detected_defects,
            defect_layers=defect_layers,
            estimated_yield=round(estimated_yield, 1),
            recommendation=recommendation,
        )

    @tool
    def sample_lot(self, lot_id: str) -> dict:
        """Run a light, free spot-check inspection on a lot.

        Args:
            lot_id: Lot to sample.

        Returns:
            Simplified quality report.
        """
        lot = self._find_lot(lot_id)
        if lot is None:
            return {"error": f"Unknown lot: {lot_id}"}

        result = self._compute_inspection_result(lot, detection_profile="sample")

        band = self._good_die_band(lot.good_die)
        visible_defects = result.detected_defects if result.detected_defects > 0 else "none"

        return {
            "message": f"Spot check: Estimated yield {band}, visible defects: {visible_defects}."
        }

    @tool
    def hold_lot(self, lot_id: str) -> dict:
        """Hold a lot at its current position, preventing dispatch.

        Args:
            lot_id: Lot to hold.

        Returns:
            Confirmation message.
        """
        lot = self._find_lot(lot_id)
        if lot is None:
            return {"error": f"Unknown lot: {lot_id}"}
        if lot.status in ("completed", "scrapped"):
            return {"error": f"Lot {lot_id} is already {lot.status}."}
        if lot.is_held:
            return {"error": f"Lot {lot_id} is already on hold."}

        lot.is_held = True
        return {"message": f"Lot {lot_id} is now on hold. Note: queue time continues counting after Etch."}

    @tool
    def release_hold(self, lot_id: str) -> dict:
        """Release a held lot, allowing dispatch again.

        Args:
            lot_id: Lot to release.

        Returns:
            Confirmation message.
        """
        lot = self._find_lot(lot_id)
        if lot is None:
            return {"error": f"Unknown lot: {lot_id}"}
        if not lot.is_held:
            return {"error": f"Lot {lot_id} is not currently on hold."}

        lot.is_held = False
        return {"message": f"Lot {lot_id} hold released. It can now be dispatched."}

    @tool
    def get_quality_report(self) -> dict:
        """Return a quality summary of all lots and known defect sources.

        Returns:
            Dictionary with per-lot assessments and defect source histogram.
        """
        assessments = []
        defect_sources: Dict[str, int] = {}

        for lot in self.config.lots:
            if lot.status in ("completed", "scrapped"):
                continue

            # Determine qualitative assessment
            if lot.cumulative_defect_rate > 0.15:
                assessment = "Critical — consider inspection"
            elif lot.cumulative_defect_rate > 0.05:
                assessment = "Yield degradation detected"
            elif lot.defect_map:
                assessment = "Yield degradation detected"
            else:
                assessment = "On track"

            # Count defect sources from defect_map
            for layer, defects in lot.defect_map.items():
                for defect in defects:
                    src = defect.source_machine
                    defect_sources[src] = defect_sources.get(src, 0) + 1

            assessments.append({
                "lot_id": lot.lot_id,
                "layer": lot.current_layer,
                "step": lot.current_step_in_layer,
                "status": lot.status,
                "good_die_band": self._good_die_band(lot.good_die),
                "assessment": assessment,
            })

        # Build histogram
        histogram = []
        for src in sorted(defect_sources.keys()):
            histogram.append({"machine": src, "defect_count": defect_sources[src]})

        return {
            "assessments": assessments,
            "defect_source_histogram": histogram,
        }

    @tool
    def record_note(self, note: str) -> dict:
        """Record a free-text note in the simulation log.

        Args:
            note: Text to record.

        Returns:
            Confirmation message.
        """
        self.config.notes.append(note)
        return {"message": "Note recorded."}


TOOL_CLASS = TheFabLattice

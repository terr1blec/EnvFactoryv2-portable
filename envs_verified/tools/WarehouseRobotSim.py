"""WarehouseRobotSim - authoritative offline robot runtime for Unit 14 at Ridgeway Annex."""

from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


JsonScalar = Union[str, int, float, bool, None]
JsonValue = Union[str, int, float, bool, None, List["JsonValue"], Dict[str, "JsonValue"]]
ActionValue = Union[str, int, float, bool, None, Dict[str, JsonScalar]]

GRID_WIDTH = 6
GRID_HEIGHT = 4
DOCK_CELLS = {"0,0": "P1", "5,0": "D2"}
SHELF_CELLS = ("0,2", "1,2", "4,3", "5,3")
CLOSURE_EVENT_ID = "closure-A3"
CLOSURE_CELL = "3,0"
CLOSURE_ACTIVATION_TICK = 3
CLOSURE_MAP_REVISION = 8


def _approach_cells() -> Tuple[str, ...]:
    cells: List[str] = []
    for key in DOCK_CELLS:
        parts = key.split(",")
        x, y = int(parts[0]), int(parts[1])
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = x + dx, y + dy
            if 0 <= nx < GRID_WIDTH and 0 <= ny < GRID_HEIGHT:
                cells.append(f"{nx},{ny}")
    return tuple(cells)


class Pose(BaseModel):
    x: int = Field(description="Column index on the 6-column grid, 0 through 5.")
    y: int = Field(description="Row index on the 4-row grid, 0 through 3.")


class PayloadRef(BaseModel):
    tote_id: str = Field(description="Tote identifier carried by the robot.")
    order_id: int = Field(description="Order identifier the tote belongs to.")
    mass_kg: float = Field(description="Tote mass in kilograms.")


class PayloadCase(BaseModel):
    tote_id: str = Field(default="T-208", description="Tote identifier of the dispatched case.")
    order_id: int = Field(default=8842, description="Harborline Retail order identifier.")
    mass_kg: float = Field(default=3.2, description="Authoritative tote mass in kilograms.")
    client: str = Field(default="Harborline Retail", description="Client owning the order.")
    staged_at_cell: str = Field(default="0,0", description="Pickup dock cell key, P1.")
    destination_cell: str = Field(default="5,0", description="Delivery dock cell key, D2.")


class GridCell(BaseModel):
    cell_key: str = Field(description="Cell identifier in 'x,y' form, for example '3,0' for A3.")
    x: int = Field(description="Column index.")
    y: int = Field(description="Row index.")
    geometry_label: Literal["free", "shelf", "dock"] = Field(description="Immutable floor label.")
    weight: int = Field(ge=1, description="Traversal weight in weighted grid units.")
    dock_id: Optional[str] = Field(default=None, description="Dock identifier such as P1 or D2, else null.")


class RuntimeLabel(BaseModel):
    cell_key: str = Field(description="Cell identifier in 'x,y' form.")
    x: int = Field(description="Column index.")
    y: int = Field(description="Row index.")
    label: Literal["free", "shelf", "dock", "closed"] = Field(description="Runtime occupancy label.")


class CellChange(BaseModel):
    cell_key: str = Field(description="Cell identifier whose runtime label this revision changes.")
    label: Literal["free", "shelf", "dock", "closed"] = Field(description="Runtime label in force from this revision.")


class MapRevision(BaseModel):
    map_revision: int = Field(description="Revision number of the runtime occupancy overlay.")
    applies_from_tick: int = Field(description="First robot tick at which this revision is in force.")
    changes: List[CellChange] = Field(default_factory=list, description="Cell changes introduced by this revision.")
    runtime_labels: List[RuntimeLabel] = Field(description="Full 24-cell runtime label set in force from applies_from_tick.")


class ScheduledClosure(BaseModel):
    event_id: str = Field(description="Stable event identifier.")
    cell_key: str = Field(description="Cell closed when the event activates.")
    activation_tick: int = Field(description="Robot tick at which the closure applies.")
    status: Literal["scheduled", "applied", "cancelled"] = Field(description="Lifecycle status of the event.")
    resulting_map_revision: int = Field(description="Map revision created at activation.")


class TraceEntry(BaseModel):
    sequence: int = Field(description="1-based entry number; equals action_trace_version after the append.")
    tick_after: int = Field(description="Robot tick after the accepted action.")
    kind: Literal["pickup", "move", "drop"] = Field(description="Accepted action kind.")
    from_pose: Pose = Field(description="Pose before the action.")
    to_pose: Pose = Field(description="Move destination, or the unchanged dock pose for pickup and drop.")
    pose_after: Pose = Field(description="Pose after the action.")
    load_after: Optional[PayloadRef] = Field(default=None, description="Carried payload after the action, or null.")
    battery_after: int = Field(description="Battery in percentage points after the action.")
    map_revision_after: int = Field(description="Map revision in force after the action.")
    claimed_route_version: int = Field(description="Caller-supplied planner route version, echoed as a claim.")
    claimed_route_map_revision: int = Field(description="Caller-supplied route map revision, echoed as a claim.")
    step_index: Optional[int] = Field(default=None, description="Optional caller-supplied route step lineage.")


class RuntimeConfig(BaseModel):
    grid_width: int = Field(default=6, description="Grid columns.")
    grid_height: int = Field(default=4, description="Grid rows.")
    neighbors: Literal["four"] = Field(default="four", description="Movement neighbourhood.")
    move_base_pp: int = Field(default=1, description="Fixed per-move battery overhead in percentage points.")
    move_energy_pp_per_weight: int = Field(default=1, description="Battery percentage points per entered-cell weight unit.")
    pickup_energy_pp: int = Field(default=0, description="Pickup handling cost in percentage points.")
    drop_energy_pp: int = Field(default=0, description="Drop handling cost in percentage points.")
    battery_reserve_percent: int = Field(default=15, description="Minimum post-move battery in percentage points.")
    payload_limit_kg: int = Field(default=10, description="Robot payload limit in kilograms.")
    tick_seconds: int = Field(default=60, description="Presentation constant relating ticks to seconds.")
    shift_start: str = Field(default="2026-07-20T14:00:00Z", description="Opening shift start in UTC.")
    shift_end: str = Field(default="2026-07-20T14:20:00Z", description="Opening shift end in UTC.")
    site: str = Field(default="Ridgeway Annex", description="Site name.")
    timezone: Literal["UTC"] = Field(default="UTC", description="Site time zone.")
    integrity_mode: Literal["version_binding"] = Field(default="version_binding", description="Evidence integrity mode.")


class RobotUnit(BaseModel):
    unit_id: str = Field(default="Unit 14", description="Robot identifier.")
    tick: int = Field(default=0, description="Robot tick; advances only on an accepted pickup, move or drop.")
    pose: Pose = Field(default_factory=lambda: Pose(x=0, y=0), description="Current grid pose.")
    load: Optional[PayloadRef] = Field(default=None, description="Carried payload, or null when empty.")
    battery_percent: int = Field(default=42, description="Battery in percentage points.")
    map_revision: int = Field(default=7, description="Runtime occupancy revision in force.")
    observation_version: int = Field(default=118, description="Monotone observation snapshot version.")
    action_trace_version: int = Field(default=0, description="Monotone successful-action trace version.")
    payload_limit_kg: int = Field(default=10, description="Robot payload limit in kilograms.")


class OpeningBasis(BaseModel):
    observation_version: int = Field(default=118, description="Observation version at the opening tick.")
    tick: int = Field(default=0, description="Opening robot tick.")
    pose: Pose = Field(default_factory=lambda: Pose(x=0, y=0), description="Opening pose.")
    load: Optional[PayloadRef] = Field(default=None, description="Opening load, empty.")
    battery_percent: int = Field(default=42, description="Opening battery in percentage points.")
    map_revision: int = Field(default=7, description="Opening map revision.")


def _default_geometry() -> List[GridCell]:
    approach = set(_approach_cells())
    cells: List[GridCell] = []
    for y in range(GRID_HEIGHT):
        for x in range(GRID_WIDTH):
            key = f"{x},{y}"
            if key in DOCK_CELLS:
                label = "dock"
            elif key in SHELF_CELLS:
                label = "shelf"
            else:
                label = "free"
            weight = 2 if (key in DOCK_CELLS or key in approach) else 1
            cells.append(
                GridCell(
                    cell_key=key,
                    x=x,
                    y=y,
                    geometry_label=label,
                    weight=weight,
                    dock_id=DOCK_CELLS.get(key),
                )
            )
    return cells


def _default_map_revisions() -> List[MapRevision]:
    geometry = _default_geometry()

    def labels(overrides: Dict[str, str]) -> List[RuntimeLabel]:
        return [
            RuntimeLabel(cell_key=cell.cell_key, x=cell.x, y=cell.y, label=overrides.get(cell.cell_key, cell.geometry_label))
            for cell in geometry
        ]

    return [
        MapRevision(map_revision=7, applies_from_tick=0, changes=[], runtime_labels=labels({})),
        MapRevision(
            map_revision=CLOSURE_MAP_REVISION,
            applies_from_tick=CLOSURE_ACTIVATION_TICK,
            changes=[CellChange(cell_key=CLOSURE_CELL, label="closed")],
            runtime_labels=labels({CLOSURE_CELL: "closed"}),
        ),
    ]


def _default_scheduled_closures() -> List[ScheduledClosure]:
    return [
        ScheduledClosure(
            event_id=CLOSURE_EVENT_ID,
            cell_key=CLOSURE_CELL,
            activation_tick=CLOSURE_ACTIVATION_TICK,
            status="scheduled",
            resulting_map_revision=CLOSURE_MAP_REVISION,
        )
    ]


AUTHORING_POLICY = {
    "seed": [
        "/geometry",
        "/map_revisions",
        "/scheduled_closures",
        "/payload_case",
        "/opening_basis",
    ],
    "advance": [],
    "protected": ["/robot", "/trace", "/config", "/current_time"],
    "collections": {},
}


class WarehouseRobotSimState(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Runtime clock, opening instant in UTC.")
    robot: RobotUnit = Field(default_factory=RobotUnit, description="The single authoritative robot record.")
    geometry: List[GridCell] = Field(default_factory=_default_geometry, description="Immutable 6x4 geometric map.")
    map_revisions: List[MapRevision] = Field(default_factory=_default_map_revisions, description="Runtime occupancy revisions.")
    scheduled_closures: List[ScheduledClosure] = Field(default_factory=_default_scheduled_closures, description="Scheduled aisle closures.")
    payload_case: PayloadCase = Field(default_factory=PayloadCase, description="Dispatched payload case.")
    opening_basis: OpeningBasis = Field(default_factory=OpeningBasis, description="Opening observation basis.")
    trace: List[TraceEntry] = Field(default_factory=list, description="Append-only successful-action trace.")
    config: RuntimeConfig = Field(default_factory=RuntimeConfig, description="Fixed simulator configuration.")


class _RequestError(Exception):
    def __init__(self, code: str, message: str, field: str):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


class WarehouseRobotSim:
    """Authoritative offline runtime for Unit 14 at Ridgeway Annex."""

    def __init__(self, config: dict):
        self.config = WarehouseRobotSimState(**config)

    # ------------------------------------------------------------------ helpers
    def _cells(self) -> Dict[str, GridCell]:
        return {cell.cell_key: cell for cell in self.config.geometry}

    def _runtime_labels(self, revision: int) -> Dict[str, str]:
        for row in self.config.map_revisions:
            if row.map_revision == revision:
                return {item.cell_key: item.label for item in row.runtime_labels}
        raise ValueError(f"map revision {revision} is not declared in state")

    def _configuration_echo(self) -> Dict[str, JsonValue]:
        cfg = self.config.config
        return {
            "grid_width": cfg.grid_width,
            "grid_height": cfg.grid_height,
            "neighbors": cfg.neighbors,
            "move_base_pp": cfg.move_base_pp,
            "move_energy_pp_per_weight": cfg.move_energy_pp_per_weight,
            "pickup_energy_pp": cfg.pickup_energy_pp,
            "drop_energy_pp": cfg.drop_energy_pp,
            "payload_limit_kg": cfg.payload_limit_kg,
            "tick_seconds": cfg.tick_seconds,
            "shift_window": {"start": cfg.shift_start, "end": cfg.shift_end},
            "site": cfg.site,
            "timezone": cfg.timezone,
            "integrity_mode": cfg.integrity_mode,
        }

    def _observation(self) -> Dict[str, JsonValue]:
        robot = self.config.robot
        case = self.config.payload_case
        labels = self._runtime_labels(robot.map_revision)
        geometry: List[JsonValue] = []
        occupancy: List[JsonValue] = []
        for cell in self.config.geometry:
            geometry.append(
                {
                    "cell_key": cell.cell_key,
                    "x": cell.x,
                    "y": cell.y,
                    "label": cell.geometry_label,
                    "weight": cell.weight,
                    "dock_id": cell.dock_id,
                }
            )
            label = labels.get(cell.cell_key)
            if label is None:
                raise ValueError(f"map revision {robot.map_revision} has no runtime label for cell {cell.cell_key}")
            occupancy.append({"cell_key": cell.cell_key, "x": cell.x, "y": cell.y, "label": label})
        events: List[JsonValue] = [
            {
                "event_id": event.event_id,
                "cell_key": event.cell_key,
                "activation_tick": event.activation_tick,
                "status": event.status,
                "resulting_map_revision": event.resulting_map_revision,
            }
            for event in self.config.scheduled_closures
        ]
        return {
            "observation_version": robot.observation_version,
            "case": {
                "tote_id": case.tote_id,
                "order_id": case.order_id,
                "mass_kg": case.mass_kg,
                "client": case.client,
                "staged_at_cell": case.staged_at_cell,
                "destination_cell": case.destination_cell,
            },
            "unit_id": robot.unit_id,
            "tick": robot.tick,
            "pose": {"x": robot.pose.x, "y": robot.pose.y},
            "load": None if robot.load is None else robot.load.model_dump(),
            "battery_percent": robot.battery_percent,
            "battery_reserve_percent": self.config.config.battery_reserve_percent,
            "map_revision": robot.map_revision,
            "geometry": geometry,
            "runtime_occupancy": occupancy,
            "scheduled_events": events,
            "action_trace_version": robot.action_trace_version,
            "config": self._configuration_echo(),
        }

    def _parse_pose(self, value: JsonValue, field: str) -> Tuple[int, int]:
        if not isinstance(value, dict):
            raise _RequestError("invalid_request", f"{field} must be an object with integer x and y", field)
        x = value.get("x")
        y = value.get("y")
        if isinstance(x, bool) or not isinstance(x, int):
            raise _RequestError("invalid_request", f"{field}.x must be an integer", f"{field}.x")
        if isinstance(y, bool) or not isinstance(y, int):
            raise _RequestError("invalid_request", f"{field}.y must be an integer", f"{field}.y")
        return (x, y)

    def _parse_payload(self, value: JsonValue, field: str) -> Dict[str, JsonValue]:
        if not isinstance(value, dict):
            raise _RequestError("invalid_request", f"{field} must be an object with tote_id and order_id", field)
        tote_id = value.get("tote_id")
        order_id = value.get("order_id")
        if not isinstance(tote_id, str) or not tote_id:
            raise _RequestError("invalid_request", f"{field}.tote_id must be a non-empty string", f"{field}.tote_id")
        if isinstance(order_id, bool) or not isinstance(order_id, int):
            raise _RequestError("invalid_request", f"{field}.order_id must be an integer", f"{field}.order_id")
        return {"tote_id": tote_id, "order_id": order_id}

    def _parse_action(self, action: JsonValue) -> Dict[str, JsonValue]:
        if not isinstance(action, dict):
            raise _RequestError("invalid_request", "action must be an object", "action")
        kind = action.get("kind")
        if kind not in ("pickup", "move", "drop"):
            raise _RequestError("invalid_request", "action.kind must be one of pickup, move, drop", "action.kind")

        def integer(key: str, required: bool) -> Optional[int]:
            value = action.get(key)
            if value is None:
                if required:
                    raise _RequestError("invalid_request", f"action.{key} is required and must be an integer", f"action.{key}")
                return None
            if isinstance(value, bool) or not isinstance(value, int):
                raise _RequestError("invalid_request", f"action.{key} must be an integer", f"action.{key}")
            return value

        route_version = integer("route_version", True)
        route_map_revision = integer("route_map_revision", True)
        expected_map_revision = integer("expected_map_revision", True)
        step_index = integer("step_index", False)

        expected_pose_value = action.get("expected_pose")
        if expected_pose_value is None:
            raise _RequestError(
                "invalid_request",
                "action.expected_pose is required and must be an object with integer x and y",
                "action.expected_pose",
            )
        expected_pose = self._parse_pose(expected_pose_value, "action.expected_pose")

        destination = None
        if action.get("destination") is not None:
            destination = self._parse_pose(action.get("destination"), "action.destination")

        payload = None
        if action.get("payload") is not None:
            payload = self._parse_payload(action.get("payload"), "action.payload")

        return {
            "kind": kind,
            "route_version": route_version,
            "route_map_revision": route_map_revision,
            "expected_map_revision": expected_map_revision,
            "step_index": step_index,
            "expected_pose": expected_pose,
            "destination": destination,
            "payload": payload,
        }

    # --------------------------------------------------------------- projection
    def _project(self, action: JsonValue):
        cfg = self.config.config
        robot = self.config.robot
        case = self.config.payload_case
        req = self._parse_action(action)

        current_state = {
            "tick": robot.tick,
            "pose": {"x": robot.pose.x, "y": robot.pose.y},
            "load": None if robot.load is None else robot.load.model_dump(),
            "battery_percent": robot.battery_percent,
            "map_revision": robot.map_revision,
            "observation_version": robot.observation_version,
            "action_trace_version": robot.action_trace_version,
        }

        def refusal(outcome: str, detail: str, field: str, message: str):
            return {
                "outcome": outcome,
                "refusal_detail": detail,
                "field": field,
                "message": message,
                "state": current_state,
                "trace_entry": None,
                "applied_events": [],
            }

        # 1. version binding: route version and map revision are different facts.
        if req["route_map_revision"] != robot.map_revision:
            return refusal(
                "refused_stale_route",
                "route_map_revision_mismatch",
                "action.route_map_revision",
                f"route_map_revision {req['route_map_revision']} does not match authoritative map revision {robot.map_revision}",
            )
        if req["expected_map_revision"] != robot.map_revision:
            return refusal(
                "refused_stale_route",
                "expected_map_revision_mismatch",
                "action.expected_map_revision",
                f"expected_map_revision {req['expected_map_revision']} does not match authoritative map revision {robot.map_revision}",
            )
        if req["expected_pose"] != (robot.pose.x, robot.pose.y):
            return refusal(
                "refused_stale_route",
                "expected_pose_mismatch",
                "action.expected_pose",
                "expected_pose "
                f"({req['expected_pose'][0]},{req['expected_pose'][1]}) does not match authoritative pose "
                f"({robot.pose.x},{robot.pose.y})",
            )

        kind = req["kind"]
        destination = req["destination"]
        current_key = f"{robot.pose.x},{robot.pose.y}"

        if kind in ("pickup", "drop") and destination is not None:
            if destination != (robot.pose.x, robot.pose.y):
                return refusal(
                    "refused_blocked",
                    "wrong_dock",
                    "action.destination",
                    f"destination ({destination[0]},{destination[1]}) must equal the current pose ({current_key}) for a {kind}",
                )

        new_tick = robot.tick + 1
        new_pose = (robot.pose.x, robot.pose.y)
        new_load: Optional[PayloadRef] = robot.load
        new_battery = robot.battery_percent
        outcome = "accepted"

        if kind == "pickup":
            if current_key != case.staged_at_cell:
                return refusal(
                    "refused_blocked",
                    "wrong_dock",
                    "action.expected_pose",
                    f"pickup is only possible at dock P1 ({case.staged_at_cell}); the robot is at ({current_key})",
                )
            if robot.load is not None:
                return refusal(
                    "refused_blocked",
                    "already_loaded",
                    "action.kind",
                    f"the robot already carries tote {robot.load.tote_id} for order {robot.load.order_id}",
                )
            payload = req["payload"]
            if payload is None:
                return refusal(
                    "refused_blocked",
                    "missing_payload",
                    "action.payload",
                    f"pickup must name the payload tote {case.tote_id} for order {case.order_id}",
                )
            if payload["tote_id"] != case.tote_id or payload["order_id"] != case.order_id:
                return refusal(
                    "refused_blocked",
                    "payload_mismatch",
                    "action.payload",
                    f"payload {payload['tote_id']}/{payload['order_id']} does not match the staged case {case.tote_id}/{case.order_id}",
                )
            if case.mass_kg > cfg.payload_limit_kg:
                return refusal(
                    "refused_blocked",
                    "payload_over_limit",
                    "action.payload",
                    f"case mass {case.mass_kg} kg exceeds the robot payload limit of {cfg.payload_limit_kg} kg",
                )
            new_load = PayloadRef(tote_id=case.tote_id, order_id=case.order_id, mass_kg=case.mass_kg)
            new_battery = robot.battery_percent - cfg.pickup_energy_pp
        elif kind == "move":
            if req["payload"] is not None:
                return refusal(
                    "refused_blocked",
                    "unexpected_payload",
                    "action.payload",
                    "a move takes no payload argument; the carried load moves with the robot",
                )
            if destination is None:
                return refusal(
                    "refused_blocked",
                    "missing_destination",
                    "action.destination",
                    "a move requires the destination cell as {x, y}",
                )
            dx, dy = destination
            if not (0 <= dx < cfg.grid_width and 0 <= dy < cfg.grid_height):
                return refusal(
                    "refused_blocked",
                    "off_grid",
                    "action.destination",
                    f"destination ({dx},{dy}) is outside the {cfg.grid_width}x{cfg.grid_height} grid",
                )
            if abs(dx - robot.pose.x) + abs(dy - robot.pose.y) != 1:
                return refusal(
                    "refused_blocked",
                    "not_cardinal_neighbour",
                    "action.destination",
                    f"destination ({dx},{dy}) is not a cardinal neighbour of ({robot.pose.x},{robot.pose.y})",
                )
            dest_key = f"{dx},{dy}"
            label = self._runtime_labels(robot.map_revision)[dest_key]
            if label == "closed":
                return refusal(
                    "refused_blocked",
                    "destination_closed",
                    "action.destination",
                    f"destination {dest_key} is runtime-closed under map revision {robot.map_revision}",
                )
            if label not in ("free", "dock"):
                return refusal(
                    "refused_blocked",
                    "destination_occupied",
                    "action.destination",
                    f"destination {dest_key} carries runtime label {label} and is not traversable",
                )
            arrivals = [
                event
                for event in self.config.scheduled_closures
                if event.status == "scheduled" and event.activation_tick == new_tick
            ]
            arrival_revision = robot.map_revision
            for event in arrivals:
                arrival_revision = event.resulting_map_revision
            if arrivals:
                if self._runtime_labels(arrival_revision)[dest_key] == "closed":
                    return refusal(
                        "refused_blocked",
                        "destination_closed",
                        "action.destination",
                        f"destination {dest_key} is runtime-closed by a closure activating at tick {new_tick}",
                    )
            cell = self._cells()[dest_key]
            cost = cfg.move_base_pp + cell.weight * cfg.move_energy_pp_per_weight
            new_battery = robot.battery_percent - cost
            if new_battery < cfg.battery_reserve_percent:
                return refusal(
                    "refused_blocked",
                    "insufficient_battery",
                    "action.kind",
                    f"the move to {dest_key} costs {cost} pp and would leave {new_battery}%, below the {cfg.battery_reserve_percent}% reserve",
                )
            new_pose = (dx, dy)
        else:  # drop
            if robot.load is None:
                return refusal("refused_blocked", "load_empty", "action.kind", "there is no load to drop")
            if current_key != case.destination_cell:
                return refusal(
                    "refused_blocked",
                    "wrong_dock",
                    "action.expected_pose",
                    f"drop is only possible at delivery dock D2 ({case.destination_cell}); the robot is at ({current_key})",
                )
            payload = req["payload"]
            if payload is not None:
                if payload["tote_id"] != robot.load.tote_id or payload["order_id"] != robot.load.order_id:
                    return refusal(
                        "refused_blocked",
                        "payload_mismatch",
                        "action.payload",
                        f"payload {payload['tote_id']}/{payload['order_id']} does not match the carried load "
                        f"{robot.load.tote_id}/{robot.load.order_id}",
                    )
            new_load = None
            new_battery = robot.battery_percent - cfg.drop_energy_pp
            outcome = "completed"

        applied_events: List[str] = []
        new_revision = robot.map_revision
        for event in self.config.scheduled_closures:
            if event.status == "scheduled" and event.activation_tick == new_tick:
                applied_events.append(event.event_id)
                new_revision = event.resulting_map_revision

        observation_version = robot.observation_version + 1 + len(applied_events)
        trace_version = robot.action_trace_version + 1
        from_pose = Pose(x=robot.pose.x, y=robot.pose.y)
        to_pose = Pose(x=new_pose[0], y=new_pose[1]) if kind == "move" else Pose(x=robot.pose.x, y=robot.pose.y)
        entry = TraceEntry(
            sequence=trace_version,
            tick_after=new_tick,
            kind=kind,
            from_pose=from_pose,
            to_pose=to_pose,
            pose_after=Pose(x=new_pose[0], y=new_pose[1]),
            load_after=new_load,
            battery_after=new_battery,
            map_revision_after=new_revision,
            claimed_route_version=req["route_version"],
            claimed_route_map_revision=req["route_map_revision"],
            step_index=req["step_index"],
        )
        new_state = {
            "tick": new_tick,
            "pose": {"x": new_pose[0], "y": new_pose[1]},
            "load": None if new_load is None else new_load.model_dump(),
            "battery_percent": new_battery,
            "map_revision": new_revision,
            "observation_version": observation_version,
            "action_trace_version": trace_version,
        }
        return {
            "outcome": outcome,
            "refusal_detail": None,
            "field": None,
            "message": None,
            "state": new_state,
            "trace_entry": entry,
            "applied_events": applied_events,
        }

    # -------------------------------------------------------------------- tools
    @tool
    def read_observation(self) -> Dict[str, JsonValue]:
        """Return Unit 14's current versioned observation and mutate nothing.

        The observation is the authoritative operand for planning and verification.
        It carries observation_version, the case identity (tote T-208, order 8842,
        Harborline Retail), unit_id, tick, pose {x, y}, load, battery_percent,
        battery_reserve_percent, map_revision, the immutable 24-cell geometry
        (label free/shelf/dock, per-cell weight, dock_id), the runtime_occupancy
        labels in force for that revision (free/shelf/dock/closed), every
        scheduled_event with status, action_trace_version and the config echo.

        Returns:
            The observation object itself, with observation_version at the top level.
            Nothing changes as a result of this call.
        """
        return self._observation()

    @tool
    def preview_action(self, action: Dict[str, ActionValue]) -> Dict[str, JsonValue]:
        """Decide a proposed pickup, move or drop without executing it.

        Runs exactly the same ordered validation as apply_action and never mutates
        tick, pose, load, battery, map_revision, either version or the trace.

        Args:
            action: Action request object. Required keys: route_version (int,
                planner route version), route_map_revision (int, the revision the
                route was planned against), expected_map_revision (int),
                expected_pose ({x, y} integers) and kind ("pickup", "move" or
                "drop"). Optional keys: step_index (int or null, echoed route
                lineage), destination ({x, y}; required for "move", and must equal
                the current pose if supplied for pickup or drop) and payload
                ({tote_id, order_id}; required for pickup, must match the carried
                load if supplied for drop, and must be omitted for "move").

        Returns:
            outcome ("accepted", "completed", "refused_stale_route" or
            "refused_blocked"), refusal_detail (null on success), projected_state
            (tick, pose, load, battery_percent, map_revision, observation_version,
            action_trace_version; current values on refusal) and
            projected_trace_entry (null on refusal).
        """
        try:
            projected = self._project(action)
        except _RequestError as exc:
            return {"error": {"code": exc.code, "message": exc.message, "field": exc.field}}
        return {
            "outcome": projected["outcome"],
            "refusal_detail": projected["refusal_detail"],
            "projected_state": projected["state"],
            "projected_trace_entry": None if projected["trace_entry"] is None else projected["trace_entry"].model_dump(),
        }

    @tool
    def apply_action(self, action: Dict[str, ActionValue]) -> Dict[str, JsonValue]:
        """Execute one pickup, move or drop for Unit 14 and append it to the trace.

        Checks run in a fixed order against authoritative state: the route binding
        (route_map_revision, expected_map_revision and expected_pose) first, so a
        step planned under an older map revision is refused as refused_stale_route
        before occupancy is looked at; then physical preconditions - pickup only at
        dock P1 with an empty load and the T-208/order 8842 payload identity, move
        to a cardinal in-grid neighbour whose runtime label is free or dock and
        whose arrival leaves battery at or above the 15% reserve, drop of the
        carried load only at dock D2. An accepted action advances tick by one,
        deducts the move cost, appends one trace entry and bumps
        observation_version; when the post-action tick equals a scheduled
        closure's activation tick that closure becomes applied, map_revision
        advances and observation_version bumps again. A refusal mutates nothing and
        appends nothing.

        Args:
            action: Same action request object as preview_action.

        Returns:
            On acceptance: outcome ("accepted", or "completed" for the drop at D2),
            refusal_detail null, the updated observation and the appended
            trace_entry. On refusal: an error envelope with code
            refused_stale_route or refused_blocked, the refusal_detail and the
            offending field, with no mutation.
        """
        try:
            projected = self._project(action)
        except _RequestError as exc:
            return {"error": {"code": exc.code, "message": exc.message, "field": exc.field}}

        if projected["outcome"] in ("refused_stale_route", "refused_blocked"):
            return {
                "error": {
                    "code": projected["outcome"],
                    "message": projected["message"],
                    "field": projected["field"],
                    "refusal_detail": projected["refusal_detail"],
                }
            }

        candidate = self.config.model_copy(deep=True)
        robot = candidate.robot
        state = projected["state"]
        robot.tick = state["tick"]
        robot.pose = Pose(x=state["pose"]["x"], y=state["pose"]["y"])
        robot.load = None if state["load"] is None else PayloadRef(**state["load"])
        robot.battery_percent = state["battery_percent"]
        robot.map_revision = state["map_revision"]
        robot.observation_version = state["observation_version"]
        robot.action_trace_version = state["action_trace_version"]
        for event_id in projected["applied_events"]:
            for event in candidate.scheduled_closures:
                if event.event_id == event_id:
                    event.status = "applied"
        entry = projected["trace_entry"]
        candidate.trace.append(entry)
        self.config = WarehouseRobotSimState(**candidate.model_dump())
        return {
            "outcome": projected["outcome"],
            "refusal_detail": None,
            "observation": self._observation(),
            "trace_entry": entry.model_dump(),
        }

    @tool
    def export_run_evidence(self) -> Dict[str, JsonValue]:
        """Export the replayable basis and accepted-action trace for verification.

        Pure read: nothing changes. This is the handoff for the same case (tote
        T-208, order 8842, Unit 14) to the quality engineer's evidence verifier and
        must be passed on unchanged.

        Returns:
            case identity, basis (opening observation, 24-cell geometry,
            revision_history holding only the revisions that entered force -
            a cancelled closure's revision is omitted, scheduled_events, and the
            energy/tick constants), trace (trace_version and entries), the
            terminal observation and integrity (mode "version_binding",
            signature null, limitations).
        """
        cfg = self.config.config
        robot = self.config.robot
        case = self.config.payload_case
        basis = self.config.opening_basis
        cancellations = {event.resulting_map_revision for event in self.config.scheduled_closures if event.status == "cancelled"}
        history: List[JsonValue] = []
        for row in self.config.map_revisions:
            # A cancelled closure never puts its revision in force, at any tick:
            # the alternate run replays entirely under the revision in force.
            if row.map_revision in cancellations:
                continue
            history.append(
                {
                    "map_revision": row.map_revision,
                    "applies_from_tick": row.applies_from_tick,
                    "changes": [{"cell_key": change.cell_key, "label": change.label} for change in row.changes],
                    "runtime_labels": [
                        {"cell_key": item.cell_key, "x": item.x, "y": item.y, "label": item.label}
                        for item in row.runtime_labels
                    ],
                }
            )
        geometry: List[JsonValue] = [
            {
                "cell_key": cell.cell_key,
                "x": cell.x,
                "y": cell.y,
                "label": cell.geometry_label,
                "weight": cell.weight,
                "dock_id": cell.dock_id,
            }
            for cell in self.config.geometry
        ]
        events: List[JsonValue] = [
            {
                "event_id": event.event_id,
                "cell_key": event.cell_key,
                "activation_tick": event.activation_tick,
                "status": event.status,
                "resulting_map_revision": event.resulting_map_revision,
            }
            for event in self.config.scheduled_closures
        ]
        return {
            "case": {"tote_id": case.tote_id, "order_id": case.order_id, "unit_id": robot.unit_id},
            "basis": {
                "opening_observation": {
                    "observation_version": basis.observation_version,
                    "tick": basis.tick,
                    "pose": {"x": basis.pose.x, "y": basis.pose.y},
                    "load": None if basis.load is None else basis.load.model_dump(),
                    "battery_percent": basis.battery_percent,
                    "map_revision": basis.map_revision,
                },
                "geometry": geometry,
                "revision_history": history,
                "scheduled_events": events,
                "config": {
                    "grid_width": cfg.grid_width,
                    "grid_height": cfg.grid_height,
                    "neighbors": cfg.neighbors,
                    "move_base_pp": cfg.move_base_pp,
                    "move_energy_pp_per_weight": cfg.move_energy_pp_per_weight,
                    "pickup_energy_pp": cfg.pickup_energy_pp,
                    "drop_energy_pp": cfg.drop_energy_pp,
                    "battery_reserve_percent": cfg.battery_reserve_percent,
                    "payload_limit_kg": cfg.payload_limit_kg,
                    "tick_seconds": cfg.tick_seconds,
                    "shift_start": cfg.shift_start,
                    "shift_end": cfg.shift_end,
                    "site": cfg.site,
                    "timezone": cfg.timezone,
                    "integrity_mode": cfg.integrity_mode,
                },
            },
            "trace": {
                "trace_version": robot.action_trace_version,
                "entries": [entry.model_dump() for entry in self.config.trace],
            },
            "terminal_observation": self._observation(),
            "integrity": {
                "mode": cfg.integrity_mode,
                "signature": None,
                "limitations": [
                    "observation_version, map_revision and action_trace_version detect stale reads; they do not authenticate the producer.",
                    "claimed_route_version and claimed_route_map_revision are caller claims echoed from the action request and are not verified by the robot.",
                    "Replay integrity depends on the returned basis and trace being used unchanged; no cryptographic signature is produced.",
                ],
            },
        }

    @tool
    def cancel_scheduled_closure(self, event_id: str, expected_map_revision: int) -> Dict[str, JsonValue]:
        """Cancel a scheduled aisle closure before its activation tick.

        Dispatch-side correction. Valid only while the event is still "scheduled",
        the robot tick is below its activation tick and expected_map_revision
        matches the authoritative revision. It marks the event "cancelled" and
        bumps observation_version; tick, pose, load, battery, map_revision,
        action_trace_version and the trace do not change.

        Args:
            event_id: Event identifier from read_observation scheduled_events,
                normally "closure-A3".
            expected_map_revision: Revision the caller assumes is in force, taken
                from read_observation; must equal the authoritative map_revision.

        Returns:
            On success the updated event row and the new observation. Otherwise an
            error envelope with code refused_stale_route, the reason and the
            offending field, with no mutation.
        """
        if not isinstance(event_id, str) or not event_id.strip():
            return {"error": {"code": "invalid_request", "message": "event_id must be a non-empty string", "field": "event_id"}}
        if isinstance(expected_map_revision, bool) or not isinstance(expected_map_revision, int):
            return {
                "error": {
                    "code": "invalid_request",
                    "message": "expected_map_revision must be an integer",
                    "field": "expected_map_revision",
                }
            }
        robot = self.config.robot
        event = next((row for row in self.config.scheduled_closures if row.event_id == event_id), None)
        if event is None:
            known = [row.event_id for row in self.config.scheduled_closures]
            return {
                "error": {
                    "code": "refused_stale_route",
                    "message": f"unknown scheduled event {event_id}; scheduled events are {known}",
                    "field": "event_id",
                }
            }
        if expected_map_revision != robot.map_revision:
            return {
                "error": {
                    "code": "refused_stale_route",
                    "message": f"expected_map_revision {expected_map_revision} does not match authoritative map revision {robot.map_revision}",
                    "field": "expected_map_revision",
                }
            }
        if event.status == "applied":
            return {
                "error": {
                    "code": "refused_stale_route",
                    "message": f"closure {event_id} already applied at tick {event.activation_tick}",
                    "field": "event_id",
                }
            }
        if event.status == "cancelled":
            return {
                "error": {
                    "code": "refused_stale_route",
                    "message": f"closure {event_id} is already cancelled",
                    "field": "event_id",
                }
            }
        if robot.tick >= event.activation_tick:
            return {
                "error": {
                    "code": "refused_stale_route",
                    "message": f"scheduled closure {event_id} is no longer cancellable at tick {robot.tick}",
                    "field": "event_id",
                }
            }
        candidate = self.config.model_copy(deep=True)
        for row in candidate.scheduled_closures:
            if row.event_id == event_id:
                row.status = "cancelled"
        candidate.robot.observation_version += 1
        self.config = WarehouseRobotSimState(**candidate.model_dump())
        updated = next(row for row in self.config.scheduled_closures if row.event_id == event_id)
        return {"event": updated.model_dump(), "observation": self._observation()}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that would break the robot runtime's invariants."""
    if before.get("trace") != after.get("trace"):
        raise ValueError(
            "/trace: the successful-action trace is runtime-owned and append-only through apply_action; "
            "previewed or refused actions never appear in it"
        )
    robot_before = before.get("robot", {})
    robot = after.get("robot", {})
    if robot_before != robot:
        changed = sorted(
            key for key in set(robot_before) | set(robot)
            if robot_before.get(key) != robot.get(key)
        )
        raise ValueError(
            f"/robot/{changed[0] if changed else 'robot'}: tick, pose, load, battery_percent, map_revision, "
            "observation_version and action_trace_version are runtime-owned; drive them through apply_action "
            "or cancel_scheduled_closure"
        )

    by_key: Dict[str, dict] = {}
    by_pos: Dict[Tuple[int, int], dict] = {}
    for cell in after.get("geometry", []):
        key = cell.get("cell_key")
        x, y = cell.get("x"), cell.get("y")
        if isinstance(x, bool) or not isinstance(x, int) or isinstance(y, bool) or not isinstance(y, int):
            raise ValueError(f"/geometry/{key}: x and y must be integers")
        if not (0 <= x < GRID_WIDTH and 0 <= y < GRID_HEIGHT):
            raise ValueError(
                f"/geometry/{key}: position ({x},{y}) is outside the {GRID_WIDTH}x{GRID_HEIGHT} grid; "
                f"accepted columns are 0-{GRID_WIDTH - 1} and rows are 0-{GRID_HEIGHT - 1}"
            )
        if key != f"{x},{y}":
            raise ValueError(f"/geometry/{key}: cell_key must be '{x},{y}' to match its position")
        if (x, y) in by_pos:
            raise ValueError(f"/geometry/{key}: duplicate cell for position ({x},{y})")
        label = cell.get("geometry_label")
        if label not in ("free", "shelf", "dock"):
            raise ValueError(
                f"/geometry/{key}/geometry_label: '{label}' must be one of free, shelf, dock; "
                "closed is a runtime occupancy label only"
            )
        weight = cell.get("weight")
        if isinstance(weight, bool) or not isinstance(weight, int) or weight < 1:
            raise ValueError(f"/geometry/{key}/weight: '{weight}' must be an integer of at least 1 weighted unit")
        by_key[key] = cell
        by_pos[(x, y)] = cell
    if len(by_pos) != GRID_WIDTH * GRID_HEIGHT:
        raise ValueError(
            f"/geometry: the geometric map must hold exactly {GRID_WIDTH * GRID_HEIGHT} cells "
            f"({GRID_WIDTH} columns x {GRID_HEIGHT} rows); found {len(by_pos)}"
        )
    for key, dock_id in DOCK_CELLS.items():
        cell = by_key.get(key)
        if cell is None or cell.get("geometry_label") != "dock" or cell.get("dock_id") != dock_id:
            raise ValueError(f"/geometry/{key}: the {dock_id} dock must keep label 'dock' and dock_id '{dock_id}'")
    a3 = by_key.get(CLOSURE_CELL)
    if a3 is None or a3.get("geometry_label") != "free":
        raise ValueError(
            f"/geometry/{CLOSURE_CELL}: A3 must stay geometrically 'free'; the aisle closure is a runtime "
            "occupancy change, never a geometry change"
        )

    case = after.get("payload_case", {})
    dock_keys = sorted(key for key, cell in by_key.items() if cell.get("geometry_label") == "dock")
    for field in ("staged_at_cell", "destination_cell"):
        key = case.get(field)
        cell = by_key.get(key) if isinstance(key, str) else None
        if cell is None:
            raise ValueError(f"/payload_case/{field}: '{key}' is not a cell of the geometry; accepted cells are 0,0 to 5,3")
        if cell.get("geometry_label") != "dock":
            raise ValueError(
                f"/payload_case/{field}: '{key}' must be a cell labelled 'dock'; accepted dock cells are {dock_keys}"
            )
    limit = robot.get("payload_limit_kg", 10)
    mass = case.get("mass_kg")
    if isinstance(mass, bool) or not isinstance(mass, (int, float)) or mass <= 0 or mass > limit:
        raise ValueError(
            f"/payload_case/mass_kg: '{mass}' must be a positive kilogram value not exceeding the robot "
            f"payload limit of {limit} kg"
        )

    numbers = set()
    for row in after.get("map_revisions", []):
        number = row.get("map_revision")
        if isinstance(number, bool) or not isinstance(number, int):
            raise ValueError("/map_revisions: every revision needs an integer map_revision")
        if number in numbers:
            raise ValueError(f"/map_revisions/{number}: duplicate map revision number")
        numbers.add(number)
        change_map: Dict[str, str] = {}
        for change in row.get("changes", []):
            key = change.get("cell_key")
            if key not in by_key:
                raise ValueError(f"/map_revisions/{number}/changes: '{key}' is not a cell of the geometry")
            if change.get("label") not in ("free", "shelf", "dock", "closed"):
                raise ValueError(
                    f"/map_revisions/{number}/changes/{key}: '{change.get('label')}' must be one of free, shelf, dock, closed"
                )
            change_map[key] = change.get("label")
        seen = set()
        for item in row.get("runtime_labels", []):
            key = item.get("cell_key")
            if key not in by_key:
                raise ValueError(f"/map_revisions/{number}/runtime_labels: '{key}' is not a cell of the geometry")
            if key in seen:
                raise ValueError(f"/map_revisions/{number}/runtime_labels/{key}: duplicate cell")
            seen.add(key)
            if key in change_map:
                expected = change_map[key]
                source = "its closure change"
            else:
                expected = by_key[key].get("geometry_label")
                source = "the geometry label"
            if item.get("label") != expected:
                raise ValueError(
                    f"/map_revisions/{number}/runtime_labels/{key}: label '{item.get('label')}' must equal "
                    f"{source} of '{expected}'"
                )
        if seen != set(by_key):
            missing = sorted(set(by_key) - seen)
            raise ValueError(f"/map_revisions/{number}/runtime_labels: must cover every geometry cell; missing {missing}")

    event_ids = set()
    for event in after.get("scheduled_closures", []):
        event_id = event.get("event_id")
        if event_id in event_ids:
            raise ValueError(f"/scheduled_closures/{event_id}: duplicate event_id")
        event_ids.add(event_id)
        if event.get("cell_key") not in by_key:
            raise ValueError(f"/scheduled_closures/{event_id}/cell_key: '{event.get('cell_key')}' is not a cell of the geometry")
        tick = event.get("activation_tick")
        if isinstance(tick, bool) or not isinstance(tick, int) or tick < 1:
            raise ValueError(
                f"/scheduled_closures/{event_id}/activation_tick: '{tick}' must be an integer of at least 1 "
                "because tick 0 is the opening tick"
            )
        status = event.get("status")
        if status not in ("scheduled", "applied", "cancelled"):
            raise ValueError(
                f"/scheduled_closures/{event_id}/status: '{status}' must be one of scheduled, applied, cancelled"
            )
        if status != "cancelled" and event.get("resulting_map_revision") not in numbers:
            raise ValueError(
                f"/scheduled_closures/{event_id}/resulting_map_revision: '{event.get('resulting_map_revision')}' "
                f"must be declared in /map_revisions; declared revisions are {sorted(numbers)}"
            )

    active = robot.get("map_revision")
    if active not in numbers:
        raise ValueError(
            f"/map_revisions: the active map_revision {active} has no revision row; keep a row whose "
            f"map_revision is {active}"
        )
    basis = after.get("opening_basis", {})
    if basis.get("map_revision") not in numbers:
        raise ValueError(
            f"/opening_basis/map_revision: '{basis.get('map_revision')}' must be declared in /map_revisions; "
            f"declared revisions are {sorted(numbers)}"
        )
    if basis.get("tick", 0) > robot.get("tick", 0):
        raise ValueError("/opening_basis/tick: the opening tick cannot be later than the current robot tick")
    if basis.get("observation_version", 0) > robot.get("observation_version", 0):
        raise ValueError(
            "/opening_basis/observation_version: the opening observation version cannot exceed the current "
            "observation_version"
        )
    load = robot.get("load")
    if load is not None:
        if load.get("tote_id") != case.get("tote_id") or load.get("order_id") != case.get("order_id"):
            raise ValueError(
                f"/robot/load: the carried payload must match the case identity "
                f"{case.get('tote_id')}/{case.get('order_id')}, not {load.get('tote_id')}/{load.get('order_id')}"
            )


DATABASE_SCHEMA = [
    Pose,
    PayloadRef,
    PayloadCase,
    GridCell,
    RuntimeLabel,
    CellChange,
    MapRevision,
    ScheduledClosure,
    TraceEntry,
    RuntimeConfig,
    RobotUnit,
    OpeningBasis,
    WarehouseRobotSimState,
]

TOOL_CLASS = WarehouseRobotSim

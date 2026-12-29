"""WarehouseRoutePlanner state module.

Versioned, revision-bound route planning for Ridgeway Annex's offline warehouse
robot Unit 14. The planner owns a planning mirror of the map, a revision catalog,
a case registry, a monotonic route-version registry and an append-only planning
attempt log. It never owns robot tick, pose, battery, load, occupancy activation
or the robot action trace: those arrive only as caller-supplied observation echoes.
"""

import hashlib
import heapq
import json
import math
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# constants / helpers
# ---------------------------------------------------------------------------

_BINDING_NOTICE = (
    "Route and map revision identifiers bind meaning only: which revision of the known map, "
    "which source pose and which load state a plan applies to. SHA-256 digests over canonical "
    "JSON support change detection, not authentication; there is no signature, key or issuer, "
    "so replay proves recomputation consistency, not provenance."
)

_BASE_ROWS = ["SSSSSS", "SSFFFS", "SFFSFS", "DFFFFD"]
_CHAR_LABELS = {"S": "shelf", "F": "free", "D": "dock"}
_DELTAS = {"E": (1, 0), "N": (0, 1), "W": (-1, 0), "S": (0, -1)}
_TIE_BREAK = "total_weight_units,move_count,lexicographic_pose_sequence"
_EXPANSION_ORDER = "E,N,W,S"
_TRAVERSABLE = ("free", "dock")

JsonScalar = Union[str, int, float, bool, None]
LineageArgument = Dict[
    str,
    Union[JsonScalar, List[str], List[Dict[str, JsonScalar]], Dict[str, JsonScalar]],
]


class _PlannerRefusal(ValueError):
    """Controlled refusal carrying a typed code for the shared error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error, "success": False}


def _fail(code: str, message: str, field: Optional[str] = None) -> None:
    raise _PlannerRefusal(code, message, field)


def _canonical_json(payload: object) -> str:
    """RFC 8785-style canonical JSON: sorted keys, no insignificant whitespace."""

    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def _digest(payload: object) -> str:
    return "sha256:" + hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _int_field(
    value: object,
    field: str,
    code: str,
    minimum: Optional[int] = None,
    maximum: Optional[int] = None,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _fail(code, f"{field} must be a JSON integer.", field)
    if minimum is not None and value < minimum:
        _fail(code, f"{field} must be >= {minimum}.", field)
    if maximum is not None and value > maximum:
        _fail(code, f"{field} must be <= {maximum}.", field)
    return int(value)


def _str_field(value: object, field: str, code: str) -> str:
    if not isinstance(value, str):
        _fail(code, f"{field} must be a JSON string.", field)
    return str(value)


def _pose_field(value: object, field: str, code: str = "invalid_pose") -> Tuple[int, int]:
    if not isinstance(value, dict):
        _fail(code, f"{field} must be an object with integer x and y.", field)
    x = value.get("x")
    y = value.get("y")
    if isinstance(x, bool) or isinstance(y, bool) or not isinstance(x, int) or not isinstance(y, int):
        _fail(code, f"{field} must contain integer x and y.", field)
    return (int(x), int(y))


def _number_field(value: object, field: str, code: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(code, f"{field} must be a JSON number.", field)
    number = float(value)
    if not math.isfinite(number):
        _fail(code, f"{field} must be a finite number.", field)
    return number


def _occupancy_snapshot(
    rows: List[str], height: int, width: int, closed: List[Tuple[int, int]]
) -> Dict[Tuple[int, int], str]:
    """Layer runtime closures over immutable base occupancy for one revision."""

    occupancy: Dict[Tuple[int, int], str] = {}
    for index, row in enumerate(rows):
        y = height - 1 - index
        for x, char in enumerate(row):
            occupancy[(x, y)] = _CHAR_LABELS[char]
    for (cx, cy) in closed:
        if occupancy.get((cx, cy)) != "free":
            _fail(
                "invalid_basis",
                f"Runtime-closed cell ({cx},{cy}) is not a free aisle cell in the geometric map.",
                "runtime_closed_cells",
            )
        occupancy[(cx, cy)] = "closed"
    return occupancy


def _ordered_keys(mapping: Dict[str, object]) -> List[str]:
    """Numeric record keys in ascending order, then any non-numeric keys."""

    numeric: List[Tuple[int, str]] = []
    other: List[str] = []
    for key in mapping.keys():
        text = str(key)
        if text.isdigit():
            numeric.append((int(text), text))
        else:
            other.append(text)
    return [text for _, text in sorted(numeric)] + sorted(other)


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------


class Pose(BaseModel):
    """Integer grid coordinate: x east from 0, y north from 0."""

    x: int = Field(ge=0, description="Column index; 0-5 east.")
    y: int = Field(ge=0, description="Row index; 0-3 north.")


class Dock(BaseModel):
    """A named dock in the fixed geometric map."""

    dock: str = Field(description="Dock name: P1 or D2.")
    kind: Literal["pickup", "delivery"] = Field(description="Dock role.")
    pose: Pose = Field(description="Dock cell.")


class KnownMap(BaseModel):
    """Fixed 6 x 4 geometric warehouse grid used by every plan and replay."""

    width: int = Field(default=6, ge=1, description="Grid width in cells.")
    height: int = Field(default=4, ge=1, description="Grid height in cells.")
    adjacency: Literal["four_neighbor_cardinal"] = Field(
        default="four_neighbor_cardinal", description="Traversal adjacency."
    )
    neighbor_order: List[Literal["E", "N", "W", "S"]] = Field(
        default_factory=lambda: ["E", "N", "W", "S"],
        description="Deterministic neighbor expansion order used for diagnostics.",
    )
    base_occupancy_rows_y3_to_y0: List[str] = Field(
        default_factory=lambda: list(_BASE_ROWS),
        description="Immutable geometric rows, north to south: S shelf, F free aisle, D dock.",
    )
    cell_weights: Dict[str, int] = Field(
        default_factory=lambda: {"ordinary_aisle": 1, "dock_approach": 2},
        description="Entered-cell weights: ordinary aisle and dock approach.",
    )
    docks: List[Dock] = Field(
        default_factory=lambda: [
            Dock(dock="P1", kind="pickup", pose=Pose(x=0, y=0)),
            Dock(dock="D2", kind="delivery", pose=Pose(x=5, y=0)),
        ],
        description="Dock catalog: pickup P1 at (0,0), delivery D2 at (5,0).",
    )

    @field_validator("base_occupancy_rows_y3_to_y0")
    @classmethod
    def _check_rows(cls, rows: List[str], info) -> List[str]:
        height = info.data.get("height")
        width = info.data.get("width")
        if height is not None and len(rows) != height:
            raise ValueError(f"expected exactly {height} occupancy rows, got {len(rows)}")
        for index, row in enumerate(rows):
            if width is not None and len(row) != width:
                raise ValueError(f"occupancy row {index} must have {width} characters, got {row!r}")
            if any(char not in "SFD" for char in row):
                raise ValueError(
                    f"occupancy row {index} may contain only S, F and D characters, got {row!r}"
                )
        return rows


class MapRevision(BaseModel):
    """Planner-known effective occupancy for one map revision."""

    map_revision: int = Field(description="Revision identifier: 7 at opening, 8 after the A3 closure.")
    runtime_closed_cells: List[Pose] = Field(
        default_factory=list, description="Poses closed at runtime for this revision."
    )
    effective_occupancy: Dict[str, Literal["free", "shelf", "dock", "closed"]] = Field(
        default_factory=dict,
        description="Effective occupancy keyed 'x,y' combining base occupancy with runtime closures.",
    )


class Case(BaseModel):
    """Business identity, payload, dock pair and dispatch window for one case."""

    order_id: str = Field(description="Client order identifier; 8842.")
    tote_id: str = Field(description="Light tote identifier; T-208.")
    robot_id: str = Field(description="Assigned robot; Unit 14.")
    client: str = Field(description="Primary client; Harborline Retail.")
    payload_weight_kg: float = Field(description="Tote weight in kg; 3.2.")
    payload_limit_kg: float = Field(description="Robot payload limit in kg; 10.")
    pickup_dock: str = Field(description="Pickup dock name; P1.")
    delivery_dock: str = Field(description="Delivery dock name; D2.")
    window_start: str = Field(description="Dispatch window opening instant, UTC.")
    window_end: str = Field(description="Dispatch window closing instant, UTC.")


class PlannerConfig(BaseModel):
    """Static simulator-local search, energy, reserve and tie-break settings."""

    reserve_percent: int = Field(default=15, ge=0, le=100, description="Required remaining battery points.")
    energy_pp_per_weight_unit: int = Field(default=1, ge=0, description="Battery points per weighted grid unit.")
    pickup_energy_pp: int = Field(default=0, ge=0, description="Energy for a pickup action.")
    drop_energy_pp: int = Field(default=0, ge=0, description="Energy for a drop action.")
    load_penalty_pp: int = Field(default=0, ge=0, description="Payload energy penalty; 0 for T-208.")
    max_expansions: int = Field(default=64, ge=1, description="Bounded-search expansion cap.")
    max_steps: int = Field(default=24, ge=1, description="Maximum move steps in a plan.")
    tie_break: str = Field(default=_TIE_BREAK, description="Deterministic search priority.")
    expansion_order: str = Field(default=_EXPANSION_ORDER, description="Neighbor expansion diagnostic order.")


class RouteStep(BaseModel):
    """One ordered pickup, move or drop instruction inside a RoutePlan."""

    seq: int = Field(ge=1, description="1-based contiguous step sequence.")
    kind: Literal["pickup", "move", "drop"] = Field(description="Shared action kind.")
    from_pose: Pose = Field(description="Starting pose for this step.")
    to_pose: Pose = Field(description="Ending pose; equal to from_pose for pickup and drop.")
    dock: Optional[str] = Field(default=None, description="P1 or D2 for pickup/drop; null for move.")
    payload_tote_id: Optional[str] = Field(
        default=None, description="Case tote identifier for pickup/drop; null for move."
    )
    edge_weight_units: int = Field(
        default=0, ge=0, description="Entered-cell weight for a move; 0 for pickup/drop."
    )
    estimated_energy_pp: int = Field(
        default=0, ge=0, description="Energy for this step in battery percentage points."
    )


class RouteCaseRef(BaseModel):
    """Case identity echoed onto a route plan."""

    order_id: str
    tote_id: str
    robot_id: str
    payload_weight_kg: float
    payload_limit_kg: float


class SearchDiagnostics(BaseModel):
    """Diagnostics for the bounded deterministic search that produced a plan."""

    algorithm: Literal["bounded_dijkstra"] = "bounded_dijkstra"
    bound_max_expansions: int = Field(ge=1)
    bound_max_steps: int = Field(ge=1)
    expansions: int = Field(ge=0)
    tie_break: str
    expansion_order: str


class RouteBinding(BaseModel):
    """Explicit version binding carried by every issued route."""

    kind: Literal["version_reference"] = "version_reference"
    map_revision: int
    source_pose: Pose
    load_state_at_plan: str
    validity: str = Field(description="Plain statement of the revision, pose and load the plan is valid for.")
    authentication: Literal["none"] = "none"


class RoutePlan(BaseModel):
    """Immutable revision-bound ordered route with steps, energy estimate and diagnostics."""

    outcome: Literal["route_planned"] = "route_planned"
    route_version: int = Field(ge=1, description="Monotonic version allocated on issuance.")
    plan_attempt_seq: int = Field(ge=1, description="Seq of the PlanAttempt that issued this route.")
    case: RouteCaseRef
    map_revision: int = Field(description="The single map revision this plan is valid under.")
    source_pose: Pose = Field(description="Planned start pose echoed from the observation.")
    source_pose_label: Optional[str] = Field(default=None, description="P1 or D2 when the source is a dock.")
    destination_dock: str = Field(description="Delivery dock name.")
    destination_pose: Pose = Field(description="Delivery dock cell.")
    load_state_at_plan: str = Field(description="Echoed load state: empty or the case tote.")
    battery_at_plan_percent: int = Field(ge=0, le=100, description="Echoed starting battery in points.")
    observation_version: int = Field(ge=0, description="Echoed robot observation version (lineage metadata).")
    tick: int = Field(ge=0, description="Echoed robot tick (lineage metadata, not a schedule).")
    steps: List[RouteStep] = Field(description="Ordered pickup/move/drop steps.")
    move_count: int = Field(ge=0)
    action_count: int = Field(ge=1)
    total_weight_units: int = Field(ge=0)
    estimated_energy_pp: int = Field(ge=0)
    projected_battery_percent: int
    reserve_percent: int = Field(ge=0, le=100)
    reserve_margin_percent: int
    search: SearchDiagnostics
    binding: RouteBinding


class RequestEcho(BaseModel):
    """Observation and case values echoed onto a planning attempt."""

    order_id: str
    tote_id: str
    robot_id: str
    observation_version: int = Field(ge=0)
    tick: int = Field(ge=0)
    source_pose: Pose
    load_state: str
    battery_percent: int = Field(ge=0, le=100)
    map_revision: int
    destination_dock: str


class PlanAttempt(BaseModel):
    """Append-only planning event: one route issuance or one distinct no-route result."""

    seq: int = Field(ge=1, description="1-based event sequence.")
    event_kind: Literal["route_issued", "no_route"]
    request: RequestEcho
    route_version: Optional[int] = Field(default=None, description="Issued version, null for no_route.")
    reason: Optional[
        Literal[
            "insufficient_battery",
            "no_path",
            "source_not_traversable",
            "destination_not_traversable",
            "search_bound_exhausted",
        ]
    ] = Field(default=None, description="No-route reason; null for route_issued.")
    energy_required_pp: Optional[int] = Field(default=None, ge=0)
    shortfall_pp: Optional[int] = Field(default=None, ge=0)
    steps_digest: Optional[str] = Field(default=None, description="SHA-256 digest of the issued steps.")
    content_digest: str = Field(description="SHA-256 digest of this event's canonical content.")


class RouteRegistry(BaseModel):
    """Monotonic route-version allocator and issuance history."""

    next_route_version: int = Field(default=3, ge=1, description="Next route version to allocate.")
    issued_route_versions: List[int] = Field(
        default_factory=list, description="Ordered route versions actually issued."
    )


class OpeningObservation(BaseModel):
    """Robot-reported opening observation; echoed into lineage as non-authoritative basis."""

    source: Literal["robot_reported"] = "robot_reported"
    authoritative: bool = False
    observation_version: int = Field(default=118, ge=0)
    tick: int = Field(default=0, ge=0)
    pose: Pose = Field(default_factory=lambda: Pose(x=0, y=0))
    load_state: str = "empty"
    battery_percent: int = Field(default=42, ge=0, le=100)
    map_revision: int = 7


def _default_revision_catalog() -> Dict[str, MapRevision]:
    rows = list(_BASE_ROWS)
    open_revision = MapRevision(
        map_revision=7,
        runtime_closed_cells=[],
        effective_occupancy={
            f"{x},{y}": label
            for (x, y), label in _occupancy_snapshot(rows, 4, 6, []).items()
        },
    )
    closed_revision = MapRevision(
        map_revision=8,
        runtime_closed_cells=[Pose(x=3, y=0)],
        effective_occupancy={
            f"{x},{y}": label
            for (x, y), label in _occupancy_snapshot(rows, 4, 6, [(3, 0)]).items()
        },
    )
    return {"7": open_revision, "8": closed_revision}


def _default_cases() -> Dict[str, Case]:
    return {
        "8842": Case(
            order_id="8842",
            tote_id="T-208",
            robot_id="Unit 14",
            client="Harborline Retail",
            payload_weight_kg=3.2,
            payload_limit_kg=10.0,
            pickup_dock="P1",
            delivery_dock="D2",
            window_start="2026-07-20T14:00:00Z",
            window_end="2026-07-20T14:20:00Z",
        )
    }


class WarehouseRoutePlannerState(BaseModel):
    """Complete planner state; an empty dict yields the full opening world."""

    site: str = "Ridgeway Annex"
    timezone: str = "UTC"
    current_time: str = "2026-07-20T14:00:00+00:00"
    lineage_version: int = 1
    known_map: KnownMap = Field(default_factory=KnownMap)
    revision_catalog: Dict[str, MapRevision] = Field(default_factory=_default_revision_catalog)
    cases: Dict[str, Case] = Field(default_factory=_default_cases)
    planner_config: PlannerConfig = Field(default_factory=PlannerConfig)
    route_registry: RouteRegistry = Field(default_factory=RouteRegistry)
    routes: Dict[str, RoutePlan] = Field(default_factory=dict)
    attempts: Dict[str, PlanAttempt] = Field(default_factory=dict)
    opening_observation: OpeningObservation = Field(default_factory=OpeningObservation)


# ---------------------------------------------------------------------------
# shared planning engine (used by create_route_plan and replay_plan_lineage)
# ---------------------------------------------------------------------------


def _basis_from_state(config: WarehouseRoutePlannerState, case: Case) -> dict:
    known = config.known_map
    revisions = []
    for key in _ordered_keys(config.revision_catalog):
        revision = config.revision_catalog[key]
        closed = [(pose.x, pose.y) for pose in revision.runtime_closed_cells]
        occupancy = _occupancy_snapshot(
            list(known.base_occupancy_rows_y3_to_y0), known.height, known.width, closed
        )
        revisions.append(
            {
                "map_revision": revision.map_revision,
                "runtime_closed_cells": [{"x": x, "y": y} for (x, y) in closed],
                "effective_occupancy": {
                    f"{x},{y}": label for (x, y), label in occupancy.items()
                },
            }
        )
    weights = known.cell_weights
    return {
        "grid": {
            "width": known.width,
            "height": known.height,
            "adjacency": known.adjacency,
            "neighbor_order": list(known.neighbor_order),
        },
        "base_occupancy_rows_y3_to_y0": list(known.base_occupancy_rows_y3_to_y0),
        "cell_weights": {
            "ordinary_aisle": int(weights.get("ordinary_aisle", 1)),
            "dock_approach": int(weights.get("dock_approach", 2)),
        },
        "docks": [
            {"dock": dock.dock, "kind": dock.kind, "pose": {"x": dock.pose.x, "y": dock.pose.y}}
            for dock in known.docks
        ],
        "revision_catalog": revisions,
        "planner_config": config.planner_config.model_dump(),
        "case": case.model_dump(),
    }


def _parse_basis(basis: object) -> dict:
    """Validate a planning basis and derive per-revision occupancy from geometry."""

    if not isinstance(basis, dict):
        _fail("invalid_basis", "basis must be an object.", "basis")
    grid = basis.get("grid")
    if not isinstance(grid, dict):
        _fail("invalid_basis", "basis.grid must be an object.", "basis.grid")
    width = _int_field(grid.get("width"), "basis.grid.width", "invalid_basis", minimum=1)
    height = _int_field(grid.get("height"), "basis.grid.height", "invalid_basis", minimum=1)
    adjacency = grid.get("adjacency", "four_neighbor_cardinal")
    if adjacency != "four_neighbor_cardinal":
        _fail(
            "invalid_basis",
            "basis.grid.adjacency must be four_neighbor_cardinal.",
            "basis.grid.adjacency",
        )
    rows = basis.get("base_occupancy_rows_y3_to_y0")
    if not isinstance(rows, list) or len(rows) != height:
        _fail(
            "invalid_basis",
            f"basis.base_occupancy_rows_y3_to_y0 must list exactly {height} rows.",
            "basis.base_occupancy_rows_y3_to_y0",
        )
    for row in rows:
        if (
            not isinstance(row, str)
            or len(row) != width
            or any(char not in "SFD" for char in row)
        ):
            _fail(
                "invalid_basis",
                "Each base occupancy row must be a string of S, F and D characters, one per column.",
                "basis.base_occupancy_rows_y3_to_y0",
            )
    order = grid.get("neighbor_order", ["E", "N", "W", "S"])
    if not isinstance(order, list) or sorted(order) != ["E", "N", "S", "W"]:
        _fail(
            "invalid_basis",
            "basis.grid.neighbor_order must list each of E, N, W and S exactly once.",
            "basis.grid.neighbor_order",
        )
    weights_in = basis.get("cell_weights")
    if not isinstance(weights_in, dict):
        _fail("invalid_basis", "basis.cell_weights must be an object.", "basis.cell_weights")
    weights = {
        "ordinary_aisle": _int_field(
            weights_in.get("ordinary_aisle"),
            "basis.cell_weights.ordinary_aisle",
            "invalid_basis",
            minimum=0,
        ),
        "dock_approach": _int_field(
            weights_in.get("dock_approach"),
            "basis.cell_weights.dock_approach",
            "invalid_basis",
            minimum=0,
        ),
    }
    docks_in = basis.get("docks")
    if not isinstance(docks_in, list) or not docks_in:
        _fail("invalid_basis", "basis.docks must list at least one dock.", "basis.docks")
    docks: Dict[str, dict] = {}
    dock_order: List[str] = []
    for entry in docks_in:
        if not isinstance(entry, dict):
            _fail("invalid_basis", "Each basis dock must be an object.", "basis.docks")
        name = _str_field(entry.get("dock"), "basis.docks[].dock", "invalid_basis")
        kind = entry.get("kind")
        if kind not in ("pickup", "delivery"):
            _fail(
                "invalid_basis",
                f"Dock {name} must have kind pickup or delivery.",
                "basis.docks[].kind",
            )
        pose = _pose_field(entry.get("pose"), "basis.docks[].pose", "invalid_basis")
        if not (0 <= pose[0] < width and 0 <= pose[1] < height):
            _fail(
                "invalid_basis",
                f"Dock {name} pose ({pose[0]},{pose[1]}) is outside the grid.",
                "basis.docks[].pose",
            )
        if name in docks:
            _fail("invalid_basis", f"Dock {name} is listed twice.", "basis.docks")
        docks[name] = {"kind": kind, "pose": pose}
        dock_order.append(name)
    revisions_in = basis.get("revision_catalog")
    if not isinstance(revisions_in, list) or not revisions_in:
        _fail(
            "invalid_basis",
            "basis.revision_catalog must list at least one revision.",
            "basis.revision_catalog",
        )
    revisions: Dict[int, dict] = {}
    for entry in revisions_in:
        if not isinstance(entry, dict):
            _fail("invalid_basis", "Each basis revision must be an object.", "basis.revision_catalog")
        revision_id = _int_field(
            entry.get("map_revision"), "basis.revision_catalog[].map_revision", "invalid_basis"
        )
        closed_in = entry.get("runtime_closed_cells")
        if closed_in is None:
            closed_in = []
        if not isinstance(closed_in, list):
            _fail(
                "invalid_basis",
                "basis.revision_catalog[].runtime_closed_cells must be a list.",
                "basis.revision_catalog[].runtime_closed_cells",
            )
        closed = [
            _pose_field(cell, "basis.revision_catalog[].runtime_closed_cells[]", "invalid_basis")
            for cell in closed_in
        ]
        occupancy = _occupancy_snapshot(list(rows), height, width, closed)
        supplied = entry.get("effective_occupancy")
        derived = {f"{x},{y}": label for (x, y), label in occupancy.items()}
        if supplied is not None:
            if not isinstance(supplied, dict) or supplied != derived:
                _fail(
                    "invalid_basis",
                    f"Revision {revision_id} effective_occupancy must equal the snapshot derived "
                    "from base occupancy plus runtime_closed_cells.",
                    "basis.revision_catalog[].effective_occupancy",
                )
        if revision_id in revisions:
            _fail(
                "invalid_basis", f"Revision {revision_id} is listed twice.", "basis.revision_catalog"
            )
        revisions[revision_id] = {"closed": closed, "occ": occupancy}
    config_in = basis.get("planner_config")
    if not isinstance(config_in, dict):
        _fail("invalid_basis", "basis.planner_config must be an object.", "basis.planner_config")
    config = {
        "reserve_percent": _int_field(
            config_in.get("reserve_percent"),
            "basis.planner_config.reserve_percent",
            "invalid_basis",
            0,
            100,
        ),
        "energy_pp_per_weight_unit": _int_field(
            config_in.get("energy_pp_per_weight_unit"),
            "basis.planner_config.energy_pp_per_weight_unit",
            "invalid_basis",
            minimum=0,
        ),
        "pickup_energy_pp": _int_field(
            config_in.get("pickup_energy_pp"),
            "basis.planner_config.pickup_energy_pp",
            "invalid_basis",
            minimum=0,
        ),
        "drop_energy_pp": _int_field(
            config_in.get("drop_energy_pp"),
            "basis.planner_config.drop_energy_pp",
            "invalid_basis",
            minimum=0,
        ),
        "load_penalty_pp": _int_field(
            config_in.get("load_penalty_pp"),
            "basis.planner_config.load_penalty_pp",
            "invalid_basis",
            minimum=0,
        ),
        "max_expansions": _int_field(
            config_in.get("max_expansions"),
            "basis.planner_config.max_expansions",
            "invalid_basis",
            minimum=1,
        ),
        "max_steps": _int_field(
            config_in.get("max_steps"), "basis.planner_config.max_steps", "invalid_basis", minimum=1
        ),
        "tie_break": config_in.get("tie_break", _TIE_BREAK),
        "expansion_order": config_in.get("expansion_order", _EXPANSION_ORDER),
    }
    case_in = basis.get("case")
    if not isinstance(case_in, dict):
        _fail("invalid_basis", "basis.case must be an object.", "basis.case")
    case = {
        "order_id": _str_field(case_in.get("order_id"), "basis.case.order_id", "invalid_basis"),
        "tote_id": _str_field(case_in.get("tote_id"), "basis.case.tote_id", "invalid_basis"),
        "robot_id": _str_field(case_in.get("robot_id"), "basis.case.robot_id", "invalid_basis"),
        "payload_weight_kg": _number_field(
            case_in.get("payload_weight_kg"), "basis.case.payload_weight_kg", "invalid_basis"
        ),
        "payload_limit_kg": _number_field(
            case_in.get("payload_limit_kg"), "basis.case.payload_limit_kg", "invalid_basis"
        ),
        "pickup_dock": _str_field(
            case_in.get("pickup_dock"), "basis.case.pickup_dock", "invalid_basis"
        ),
        "delivery_dock": _str_field(
            case_in.get("delivery_dock"), "basis.case.delivery_dock", "invalid_basis"
        ),
    }
    pickup = docks.get(case["pickup_dock"])
    delivery = docks.get(case["delivery_dock"])
    if pickup is None or pickup["kind"] != "pickup":
        _fail(
            "invalid_basis",
            f"basis.case.pickup_dock {case['pickup_dock']} must name a pickup dock in basis.docks.",
            "basis.case.pickup_dock",
        )
    if delivery is None or delivery["kind"] != "delivery":
        _fail(
            "invalid_basis",
            f"basis.case.delivery_dock {case['delivery_dock']} must name a delivery dock in basis.docks.",
            "basis.case.delivery_dock",
        )
    return {
        "width": width,
        "height": height,
        "neighbor_order": list(order),
        "rows": list(rows),
        "weights": weights,
        "docks": docks,
        "dock_order": dock_order,
        "revisions": revisions,
        "config": config,
        "case": case,
    }


def _search(
    occupancy: Dict[Tuple[int, int], str],
    width: int,
    height: int,
    start: Tuple[int, int],
    goal: Tuple[int, int],
    weights: Dict[str, int],
    neighbor_order: List[str],
    max_expansions: int,
    max_steps: int,
) -> Tuple[Optional[List[Tuple[int, int]]], int, str]:
    """Bounded deterministic Dijkstra keyed by (weight, moves, lexicographic path)."""

    heap: List[Tuple[int, int, Tuple[Tuple[int, int], ...]]] = [(0, 0, (start,))]
    popped: Dict[Tuple[int, int], bool] = {}
    expansions = 0
    step_pruned = False
    while heap:
        cost, moves, path = heapq.heappop(heap)
        node = path[-1]
        if node in popped:
            continue
        if expansions >= max_expansions:
            return None, expansions, "bound_exhausted"
        popped[node] = True
        expansions += 1
        if node == goal:
            return list(path), expansions, "ok"
        if moves >= max_steps:
            step_pruned = True
            continue
        for direction in neighbor_order:
            dx, dy = _DELTAS[direction]
            neighbour = (node[0] + dx, node[1] + dy)
            if not (0 <= neighbour[0] < width and 0 <= neighbour[1] < height):
                continue
            if neighbour in popped:
                continue
            label = occupancy.get(neighbour)
            if label not in _TRAVERSABLE:
                continue
            weight = weights["dock_approach"] if label == "dock" else weights["ordinary_aisle"]
            heapq.heappush(heap, (cost + weight, moves + 1, path + (neighbour,)))
    if step_pruned:
        return None, expansions, "bound_exhausted"
    return None, expansions, "no_path"


def _compute(parsed: dict, request: object) -> dict:
    """Validate one observation echo and recompute its plan from the parsed basis."""

    if not isinstance(request, dict):
        _fail("invalid_request", "request must be an object.", "request")
    case = parsed["case"]
    width = parsed["width"]
    height = parsed["height"]
    config = parsed["config"]

    order_id = request.get("order_id")
    if not isinstance(order_id, str):
        _fail("unknown_case", "order_id must be a JSON string.", "order_id")
    if order_id != case["order_id"]:
        _fail(
            "unknown_case",
            f"Order {order_id} is not the catalogued planner case {case['order_id']}.",
            "order_id",
        )
    tote_id = request.get("tote_id")
    if not isinstance(tote_id, str) or tote_id != case["tote_id"]:
        _fail(
            "payload_identity_mismatch",
            f"tote_id must be the case tote {case['tote_id']}.",
            "tote_id",
        )
    robot_id = request.get("robot_id")
    if not isinstance(robot_id, str) or robot_id != case["robot_id"]:
        _fail(
            "unknown_case",
            f"robot_id must be the robot assigned to case {case['order_id']}: {case['robot_id']}.",
            "robot_id",
        )
    observation_version = _int_field(
        request.get("observation_version"),
        "observation_version",
        "invalid_observation_version",
        minimum=0,
    )
    tick = _int_field(request.get("tick"), "tick", "invalid_tick", minimum=0)
    source = _pose_field(request.get("source_pose"), "source_pose", "invalid_pose")
    if not (0 <= source[0] < width and 0 <= source[1] < height):
        _fail(
            "invalid_pose",
            f"source_pose ({source[0]},{source[1]}) is outside the {width} x {height} grid.",
            "source_pose",
        )
    battery = _int_field(
        request.get("battery_percent"), "battery_percent", "invalid_battery", 0, 100
    )
    revision = _int_field(request.get("map_revision"), "map_revision", "invalid_map_revision")
    destination_dock = request.get("destination_dock")
    if not isinstance(destination_dock, str):
        _fail(
            "destination_not_a_dock", "destination_dock must be a JSON string.", "destination_dock"
        )
    load_state = request.get("load_state")
    if not isinstance(load_state, str) or load_state not in ("empty", case["tote_id"]):
        _fail(
            "payload_identity_mismatch",
            f'load_state must be "empty" or the case tote {case["tote_id"]}.',
            "load_state",
        )
    if revision not in parsed["revisions"]:
        catalogued = sorted(parsed["revisions"].keys())
        _fail(
            "unknown_map_revision",
            f"Map revision {revision} is not catalogued; catalogued revisions are {catalogued}.",
            "map_revision",
        )
    if destination_dock != case["delivery_dock"]:
        _fail(
            "destination_not_a_dock",
            f"{destination_dock} is not the delivery dock for case {case['order_id']}; "
            f"use {case['delivery_dock']}.",
            "destination_dock",
        )
    delivery = parsed["docks"][destination_dock]
    destination = delivery["pose"]
    if case["payload_weight_kg"] > case["payload_limit_kg"]:
        _fail(
            "payload_over_limit",
            f"Tote {case['tote_id']} weighs {case['payload_weight_kg']} kg and exceeds the "
            f"{case['payload_limit_kg']} kg robot payload limit.",
            "tote_id",
        )
    if load_state == "empty":
        pickup = parsed["docks"][case["pickup_dock"]]
        if source != pickup["pose"]:
            _fail(
                "load_state_incompatible_with_source",
                f"An empty load requires the source pose ({pickup['pose'][0]},{pickup['pose'][1]}) "
                f"at pickup dock {case['pickup_dock']}.",
                "source_pose",
            )

    occupancy = parsed["revisions"][revision]["occ"]
    request_echo = {
        "order_id": order_id,
        "tote_id": tote_id,
        "robot_id": robot_id,
        "observation_version": observation_version,
        "tick": tick,
        "source_pose": {"x": source[0], "y": source[1]},
        "load_state": load_state,
        "battery_percent": battery,
        "map_revision": revision,
        "destination_dock": destination_dock,
    }
    label = None
    for name in parsed["dock_order"]:
        if parsed["docks"][name]["pose"] == source:
            label = name
            break
    base = {
        "request": request_echo,
        "source_pose": {"x": source[0], "y": source[1]},
        "source_pose_label": label,
        "destination_pose": {"x": destination[0], "y": destination[1]},
        "destination_dock": destination_dock,
        "reserve_percent": config["reserve_percent"],
    }
    if occupancy.get(source) not in _TRAVERSABLE:
        return dict(base, status="no_route", reason="source_not_traversable")
    if occupancy.get(destination) not in _TRAVERSABLE:
        return dict(base, status="no_route", reason="destination_not_traversable")
    path, expansions, search_status = _search(
        occupancy,
        width,
        height,
        source,
        destination,
        parsed["weights"],
        parsed["neighbor_order"],
        config["max_expansions"],
        config["max_steps"],
    )
    if search_status != "ok" or path is None:
        reason = "search_bound_exhausted" if search_status == "bound_exhausted" else "no_path"
        return dict(base, status="no_route", reason=reason, expansions=expansions)

    steps: List[dict] = []
    sequence = 1
    total_weight = 0
    move_energy = 0
    if load_state == "empty":
        steps.append(
            {
                "seq": sequence,
                "kind": "pickup",
                "from_pose": {"x": source[0], "y": source[1]},
                "to_pose": {"x": source[0], "y": source[1]},
                "dock": case["pickup_dock"],
                "payload_tote_id": case["tote_id"],
                "edge_weight_units": 0,
                "estimated_energy_pp": config["pickup_energy_pp"],
            }
        )
        sequence += 1
    for index in range(1, len(path)):
        previous = path[index - 1]
        current = path[index]
        cell_label = occupancy[current]
        weight = (
            parsed["weights"]["dock_approach"]
            if cell_label == "dock"
            else parsed["weights"]["ordinary_aisle"]
        )
        step_energy = weight * config["energy_pp_per_weight_unit"]
        total_weight += weight
        move_energy += step_energy
        steps.append(
            {
                "seq": sequence,
                "kind": "move",
                "from_pose": {"x": previous[0], "y": previous[1]},
                "to_pose": {"x": current[0], "y": current[1]},
                "dock": None,
                "payload_tote_id": None,
                "edge_weight_units": weight,
                "estimated_energy_pp": step_energy,
            }
        )
        sequence += 1
    steps.append(
        {
            "seq": sequence,
            "kind": "drop",
            "from_pose": {"x": destination[0], "y": destination[1]},
            "to_pose": {"x": destination[0], "y": destination[1]},
            "dock": destination_dock,
            "payload_tote_id": case["tote_id"],
            "edge_weight_units": 0,
            "estimated_energy_pp": config["drop_energy_pp"],
        }
    )
    energy = (
        move_energy
        + config["pickup_energy_pp"]
        + config["drop_energy_pp"]
        + config["load_penalty_pp"]
    )
    projected = battery - energy
    reserve = config["reserve_percent"]
    if projected < reserve:
        return dict(
            base,
            status="no_route",
            reason="insufficient_battery",
            expansions=expansions,
            energy_required_pp=energy,
            shortfall_pp=reserve + energy - battery,
            estimated_energy_pp=energy,
            projected_battery_percent=projected,
        )
    return dict(
        base,
        status="route_planned",
        steps=steps,
        expansions=expansions,
        move_count=len(path) - 1,
        action_count=len(steps),
        total_weight_units=total_weight,
        estimated_energy_pp=energy,
        projected_battery_percent=projected,
        reserve_margin_percent=projected - reserve,
    )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class WarehouseRoutePlanner:
    """Versioned route planner for Ridgeway Annex's offline warehouse robot."""

    def __init__(self, config: dict):
        self.config = WarehouseRoutePlannerState(**config)

    # -- internal helpers ---------------------------------------------------

    def _case_or_refuse(self, order_id: str) -> Case:
        known = _str_field(order_id, "order_id", "unknown_case")
        case = self.config.cases.get(known)
        if case is None:
            catalogued = sorted(self.config.cases.keys())
            _fail(
                "unknown_case",
                f"Order {known} is not in the planner case registry; catalogued orders are {catalogued}.",
                "order_id",
            )
        return case

    def _revision_occupancy(self, revision: int) -> Dict[Tuple[int, int], str]:
        record = self.config.revision_catalog.get(str(revision))
        if record is None:
            catalogued = _ordered_keys(self.config.revision_catalog)
            _fail(
                "unknown_map_revision",
                f"Map revision {revision} is not catalogued; catalogued revisions are {catalogued}.",
                "map_revision",
            )
        known = self.config.known_map
        return _occupancy_snapshot(
            list(known.base_occupancy_rows_y3_to_y0),
            known.height,
            known.width,
            [(pose.x, pose.y) for pose in record.runtime_closed_cells],
        )

    def _plan_attempt_seq(self) -> int:
        existing = [
            int(key) for key in _ordered_keys(self.config.attempts) if key.isdigit()
        ]
        return (max(existing) + 1) if existing else 1

    def _next_route_version(self) -> int:
        taken = [route.route_version for route in self.config.routes.values()]
        version = self.config.route_registry.next_route_version
        if taken:
            version = max(version, max(taken) + 1)
        return version

    @staticmethod
    def _attempt_content(seq: int, event_kind: str, request: dict, **fields) -> dict:
        return {
            "seq": seq,
            "event_kind": event_kind,
            "request": request,
            "route_version": fields.get("route_version"),
            "reason": fields.get("reason"),
            "energy_required_pp": fields.get("energy_required_pp"),
            "shortfall_pp": fields.get("shortfall_pp"),
            "steps_digest": fields.get("steps_digest"),
        }

    # -- tools --------------------------------------------------------------

    @tool
    def get_planning_context(
        self, map_revision: Optional[int] = None, order_id: Optional[str] = None
    ) -> dict:
        """Read the validated grid, revision catalog, docks, planner configuration, case registry and retained route summaries.

        Args:
            map_revision: Optional revision filter; catalogued revisions are 7 (A3 runtime-open) and 8 (A3 runtime-closed).
            order_id: Optional case filter; the catalogued order is 8842.

        Returns:
            Site, timezone, grid and adjacency, base occupancy rows, cell weights, docks, the revision catalog with effective occupancy, planner config, cases, the robot-reported opening observation, next route version, retained route summaries and the binding notice.
        """

        try:
            selected_revision: Optional[int] = None
            if map_revision is not None:
                selected_revision = _int_field(
                    map_revision, "map_revision", "invalid_map_revision"
                )
                if str(selected_revision) not in self.config.revision_catalog:
                    catalogued = _ordered_keys(self.config.revision_catalog)
                    _fail(
                        "unknown_map_revision",
                        f"Map revision {selected_revision} is not catalogued; "
                        f"catalogued revisions are {catalogued}.",
                        "map_revision",
                    )
            selected_case: Optional[Case] = None
            if order_id is not None:
                selected_case = self._case_or_refuse(order_id)

            known = self.config.known_map
            revisions = []
            for key in _ordered_keys(self.config.revision_catalog):
                record = self.config.revision_catalog[key]
                if selected_revision is not None and record.map_revision != selected_revision:
                    continue
                occupancy = self._revision_occupancy(record.map_revision)
                revisions.append(
                    {
                        "map_revision": record.map_revision,
                        "runtime_closed_cells": [
                            {"x": pose.x, "y": pose.y} for pose in record.runtime_closed_cells
                        ],
                        "effective_occupancy": {
                            f"{x},{y}": label for (x, y), label in occupancy.items()
                        },
                    }
                )
            cases = []
            for key in sorted(self.config.cases.keys()):
                record_case = self.config.cases[key]
                if selected_case is not None and record_case.order_id != selected_case.order_id:
                    continue
                cases.append(record_case.model_dump())
            retained = []
            for key in _ordered_keys(self.config.routes):
                route = self.config.routes[key]
                retained.append(
                    {
                        "route_version": route.route_version,
                        "map_revision": route.map_revision,
                        "source_pose": route.source_pose.model_dump(),
                        "load_state_at_plan": route.load_state_at_plan,
                        "destination_dock": route.destination_dock,
                        "move_count": route.move_count,
                        "estimated_energy_pp": route.estimated_energy_pp,
                        "projected_battery_percent": route.projected_battery_percent,
                    }
                )
            weights = known.cell_weights
            return {
                "site": self.config.site,
                "timezone": self.config.timezone,
                "planner_time": self.config.current_time,
                "grid": {
                    "width": known.width,
                    "height": known.height,
                    "adjacency": known.adjacency,
                    "neighbor_order": list(known.neighbor_order),
                },
                "base_occupancy_rows_y3_to_y0": list(known.base_occupancy_rows_y3_to_y0),
                "cell_weights": {
                    "ordinary_aisle": int(weights.get("ordinary_aisle", 1)),
                    "dock_approach": int(weights.get("dock_approach", 2)),
                },
                "docks": [
                    {
                        "dock": dock.dock,
                        "kind": dock.kind,
                        "pose": {"x": dock.pose.x, "y": dock.pose.y},
                    }
                    for dock in known.docks
                ],
                "revision_catalog": revisions,
                "planner_config": self.config.planner_config.model_dump(),
                "cases": cases,
                "opening_observation": self.config.opening_observation.model_dump(),
                "next_route_version": self.config.route_registry.next_route_version,
                "issued_route_versions": list(self.config.route_registry.issued_route_versions),
                "retained_routes": retained,
                "binding_notice": _BINDING_NOTICE,
            }
        except _PlannerRefusal as refusal:
            return refusal.envelope()

    @tool
    def create_route_plan(
        self,
        order_id: str,
        tote_id: str,
        robot_id: str,
        observation_version: int,
        tick: int,
        source_pose: Dict[str, int],
        load_state: str,
        battery_percent: int,
        map_revision: int,
        destination_dock: str,
    ) -> dict:
        """Plan one revision-bound route from a robot-reported observation, issuing a new route version or a distinct no-route result.

        Validates the case identity and the observation echo, derives effective occupancy from the catalogued revision only (never from caller-supplied occupancy), runs the bounded deterministic search and checks the inclusive 15 percent reserve. This is the only mutating planner operation: an issued route consumes exactly one route version, a no-route result consumes none, and an input refusal changes nothing.

        Args:
            order_id: Case order identifier; must be 8842.
            tote_id: Case tote identifier; must be T-208.
            robot_id: Assigned robot identifier; must be Unit 14.
            observation_version: Robot observation version echoed into the plan and lineage; non-negative.
            tick: Robot tick echoed as lineage metadata; non-negative. It is not an occupancy schedule.
            source_pose: Robot-reported start pose with integer x and y, e.g. {"x": 0, "y": 0} for P1.
            load_state: Current load: "empty" (which requires source P1) or T-208.
            battery_percent: Robot-reported battery in percentage points, integer 0-100.
            map_revision: Active planner-known revision identifier only, 7 or 8.
            destination_dock: Delivery destination; must be D2, the case delivery dock.

        Returns:
            Route planned: route_version, ordered steps with weights and energy, totals, projected battery, reserve margin, search diagnostics and binding. No route: outcome no_route, route_version null, reason, energy_required_pp and shortfall_pp.
        """

        try:
            case = self._case_or_refuse(order_id)
            basis = _basis_from_state(self.config, case)
            request = {
                "order_id": order_id,
                "tote_id": tote_id,
                "robot_id": robot_id,
                "observation_version": observation_version,
                "tick": tick,
                "source_pose": source_pose,
                "load_state": load_state,
                "battery_percent": battery_percent,
                "map_revision": map_revision,
                "destination_dock": destination_dock,
            }
            parsed = _parse_basis(basis)
            result = _compute(parsed, request)
            seq = self._plan_attempt_seq()
            request_echo = result["request"]
            snapshot = self.config.model_dump()
            if result["status"] == "route_planned":
                version = self._next_route_version()
                steps = result["steps"]
                steps_digest = _digest(steps)
                content = self._attempt_content(
                    seq,
                    "route_issued",
                    request_echo,
                    route_version=version,
                    steps_digest=steps_digest,
                )
                attempt = PlanAttempt(**dict(content, content_digest=_digest(content)))
                source_pose_model = Pose(**result["source_pose"])
                validity_pose = result["source_pose_label"] or "({0},{1})".format(
                    result["source_pose"]["x"], result["source_pose"]["y"]
                )
                plan = RoutePlan(
                    outcome="route_planned",
                    route_version=version,
                    plan_attempt_seq=seq,
                    case=RouteCaseRef(
                        order_id=case.order_id,
                        tote_id=case.tote_id,
                        robot_id=case.robot_id,
                        payload_weight_kg=case.payload_weight_kg,
                        payload_limit_kg=case.payload_limit_kg,
                    ),
                    map_revision=request_echo["map_revision"],
                    source_pose=source_pose_model,
                    source_pose_label=result["source_pose_label"],
                    destination_dock=result["destination_dock"],
                    destination_pose=Pose(**result["destination_pose"]),
                    load_state_at_plan=request_echo["load_state"],
                    battery_at_plan_percent=request_echo["battery_percent"],
                    observation_version=request_echo["observation_version"],
                    tick=request_echo["tick"],
                    steps=[RouteStep(**step) for step in steps],
                    move_count=result["move_count"],
                    action_count=result["action_count"],
                    total_weight_units=result["total_weight_units"],
                    estimated_energy_pp=result["estimated_energy_pp"],
                    projected_battery_percent=result["projected_battery_percent"],
                    reserve_percent=result["reserve_percent"],
                    reserve_margin_percent=result["reserve_margin_percent"],
                    search=SearchDiagnostics(
                        algorithm="bounded_dijkstra",
                        bound_max_expansions=self.config.planner_config.max_expansions,
                        bound_max_steps=self.config.planner_config.max_steps,
                        expansions=result["expansions"],
                        tie_break=self.config.planner_config.tie_break,
                        expansion_order=self.config.planner_config.expansion_order,
                    ),
                    binding=RouteBinding(
                        kind="version_reference",
                        map_revision=request_echo["map_revision"],
                        source_pose=source_pose_model,
                        load_state_at_plan=request_echo["load_state"],
                        validity=(
                            f"valid only under map revision {request_echo['map_revision']} "
                            f"from source pose {validity_pose} "
                            f"with load state {request_echo['load_state']}"
                        ),
                        authentication="none",
                    ),
                )
                snapshot["routes"][str(version)] = plan.model_dump()
                snapshot["attempts"][str(seq)] = attempt.model_dump()
                snapshot["route_registry"]["next_route_version"] = version + 1
                snapshot["route_registry"]["issued_route_versions"] = list(
                    self.config.route_registry.issued_route_versions
                ) + [version]
                self.config = WarehouseRoutePlannerState(**snapshot)
                return plan.model_dump()

            energy_required = result.get("energy_required_pp")
            shortfall = result.get("shortfall_pp")
            content = self._attempt_content(
                seq,
                "no_route",
                request_echo,
                route_version=None,
                reason=result["reason"],
                energy_required_pp=energy_required,
                shortfall_pp=shortfall,
                steps_digest=None,
            )
            attempt = PlanAttempt(**dict(content, content_digest=_digest(content)))
            snapshot["attempts"][str(seq)] = attempt.model_dump()
            self.config = WarehouseRoutePlannerState(**snapshot)
            return {
                "outcome": "no_route",
                "route_version": None,
                "plan_attempt_seq": seq,
                "case": {
                    "order_id": case.order_id,
                    "tote_id": case.tote_id,
                    "robot_id": case.robot_id,
                    "payload_weight_kg": case.payload_weight_kg,
                    "payload_limit_kg": case.payload_limit_kg,
                },
                "map_revision": request_echo["map_revision"],
                "source_pose": result["source_pose"],
                "source_pose_label": result["source_pose_label"],
                "destination_dock": result["destination_dock"],
                "load_state_at_plan": request_echo["load_state"],
                "battery_at_plan_percent": request_echo["battery_percent"],
                "reserve_percent": result["reserve_percent"],
                "estimated_energy_pp": result.get("estimated_energy_pp"),
                "projected_battery_percent": result.get("projected_battery_percent"),
                "reason": result["reason"],
                "energy_required_pp": energy_required,
                "shortfall_pp": shortfall,
            }
        except _PlannerRefusal as refusal:
            return refusal.envelope()

    @tool
    def preview_route_step(
        self,
        route_version: int,
        step_seq: int,
        current_pose: Dict[str, int],
        load_state: str,
        battery_percent: int,
        map_revision: int,
    ) -> dict:
        """Predict whether a stored route step is executable from a caller-supplied observation, with all check findings and no mutation.

        Checks resolve in fixed precedence: route revision, step from-pose, load state, entered-cell occupancy under the supplied revision, cardinal adjacency, then battery against the reserve. Revision, pose or load failures yield refused_stale_route; occupancy, adjacency or battery failures yield refused_blocked. Nothing is written, so a refusal cannot advance tick, battery, pose or any trace.

        Args:
            route_version: Stored route version to preview; must already have been issued.
            step_seq: 1-based step sequence within the stored route.
            current_pose: Caller's current robot pose with integer x and y.
            load_state: Caller's current load: "empty" or the case tote T-208.
            battery_percent: Caller's current battery in percentage points, integer 0-100.
            map_revision: Caller's active revision identifier, 7 or 8; must match the route revision.

        Returns:
            route_version, step_seq, the decisive outcome and reason, the checked_against observation echo, and a findings list naming each check with its expected and supplied values so the analyst can replan.
        """

        try:
            version = _int_field(route_version, "route_version", "invalid_route_version")
            sequence = _int_field(step_seq, "step_seq", "invalid_step_seq")
            route = self.config.routes.get(str(version))
            if route is None:
                issued = _ordered_keys(self.config.routes)
                _fail(
                    "unknown_route_version",
                    f"Route version {version} has not been issued; issued versions are {issued}.",
                    "route_version",
                )
            if sequence < 1 or sequence > len(route.steps):
                _fail(
                    "unknown_step_seq",
                    f"Route version {version} has steps 1-{len(route.steps)}; "
                    f"{sequence} is out of range.",
                    "step_seq",
                )
            pose = _pose_field(current_pose, "current_pose", "invalid_pose")
            known = self.config.known_map
            if not (0 <= pose[0] < known.width and 0 <= pose[1] < known.height):
                _fail(
                    "invalid_pose",
                    f"current_pose ({pose[0]},{pose[1]}) is outside the "
                    f"{known.width} x {known.height} grid.",
                    "current_pose",
                )
            tote = route.case.tote_id
            if not isinstance(load_state, str) or load_state not in ("empty", tote):
                _fail(
                    "payload_identity_mismatch",
                    f'load_state must be "empty" or the case tote {tote}.',
                    "load_state",
                )
            battery = _int_field(
                battery_percent, "battery_percent", "invalid_battery", 0, 100
            )
            revision = _int_field(map_revision, "map_revision", "invalid_map_revision")
            occupancy = self._revision_occupancy(revision)

            step = route.steps[sequence - 1]
            carried = route.load_state_at_plan
            for earlier in route.steps[: sequence - 1]:
                if earlier.kind == "pickup":
                    carried = tote
                elif earlier.kind == "drop":
                    carried = "empty"
            if step.kind == "pickup":
                expected_load = "empty"
            elif step.kind == "drop":
                expected_load = tote
            else:
                expected_load = carried

            findings: List[dict] = []
            revision_ok = route.map_revision == revision
            findings.append(
                {
                    "check": "route_revision",
                    "ok": revision_ok,
                    "reason_code": None if revision_ok else "route_revision_stale",
                    "expected": route.map_revision,
                    "supplied": revision,
                }
            )
            step_from = (step.from_pose.x, step.from_pose.y)
            pose_ok = step_from == pose
            findings.append(
                {
                    "check": "pose_match",
                    "ok": pose_ok,
                    "reason_code": None if pose_ok else "pose_mismatch",
                    "expected": {"x": step_from[0], "y": step_from[1]},
                    "supplied": {"x": pose[0], "y": pose[1]},
                }
            )
            load_ok = load_state == expected_load
            findings.append(
                {
                    "check": "load_state_match",
                    "ok": load_ok,
                    "reason_code": None if load_ok else "load_state_mismatch",
                    "expected": expected_load,
                    "supplied": load_state,
                }
            )
            target = (step.to_pose.x, step.to_pose.y)
            target_label = occupancy.get(target)
            occupancy_ok = target_label in _TRAVERSABLE
            findings.append(
                {
                    "check": "destination_occupancy",
                    "ok": occupancy_ok,
                    "reason_code": None if occupancy_ok else "destination_closed",
                    "expected": "free_or_dock",
                    "supplied": target_label,
                }
            )
            dx = step.to_pose.x - step.from_pose.x
            dy = step.to_pose.y - step.from_pose.y
            if step.kind == "move":
                adjacency_ok = abs(dx) + abs(dy) == 1
                adjacency_expected = "cardinal"
            else:
                adjacency_ok = (dx, dy) == (0, 0)
                adjacency_expected = "stationary"
            findings.append(
                {
                    "check": "adjacency",
                    "ok": adjacency_ok,
                    "reason_code": None if adjacency_ok else "not_cardinal",
                    "expected": adjacency_expected,
                    "supplied": {"dx": dx, "dy": dy},
                }
            )
            reserve = self.config.planner_config.reserve_percent
            battery_after = battery - step.estimated_energy_pp
            battery_ok = battery_after >= reserve
            findings.append(
                {
                    "check": "battery_reserve",
                    "ok": battery_ok,
                    "reason_code": None if battery_ok else "insufficient_battery",
                    "expected": f">={reserve}",
                    "supplied": battery_after,
                }
            )

            decisive = next((finding for finding in findings if not finding["ok"]), None)
            if decisive is None:
                outcome = "accepted"
                reason = None
            elif decisive["check"] in ("route_revision", "pose_match", "load_state_match"):
                outcome = "refused_stale_route"
                reason = decisive["reason_code"]
            else:
                outcome = "refused_blocked"
                reason = decisive["reason_code"]
            return {
                "route_version": version,
                "step_seq": sequence,
                "outcome": outcome,
                "reason": reason,
                "checked_against": {
                    "map_revision": revision,
                    "pose": {"x": pose[0], "y": pose[1]},
                    "load_state": load_state,
                    "battery_percent": battery,
                },
                "findings": findings,
            }
        except _PlannerRefusal as refusal:
            return refusal.envelope()

    @tool
    def get_route(self, route_version: int) -> dict:
        """Read a previously issued immutable route with its steps, totals, search diagnostics and explicit revision/pose/load binding.

        It does not revalidate against the current robot state or occupancy; the binding states the single map revision, source pose and load state the plan is valid for.

        Args:
            route_version: Stored route version to retrieve; must already have been issued.

        Returns:
            The complete stored plan: route_version, case echo, map_revision, source and destination poses, ordered steps, move and action counts, weight and energy totals, projected battery, reserve margin, search diagnostics and binding validity statement.
        """

        try:
            version = _int_field(route_version, "route_version", "invalid_route_version")
            route = self.config.routes.get(str(version))
            if route is None:
                issued = _ordered_keys(self.config.routes)
                _fail(
                    "unknown_route_version",
                    f"Route version {version} has not been issued; issued versions are {issued}.",
                    "route_version",
                )
            return route.model_dump()
        except _PlannerRefusal as refusal:
            return refusal.envelope()

    @tool
    def export_plan_lineage(self, order_id: str, tote_id: str, robot_id: str) -> dict:
        """Export the deterministic planning basis, the robot-reported opening state and every planning attempt for independent replay.

        Validates the case identity, then returns the grid and occupancy basis, the full revision catalog, planner configuration, the opening observation labelled non-authoritative, and each route_issued or no_route event with its request echo, steps digest and content digest. Nothing in the planner changes.

        Args:
            order_id: Case order identifier; must be 8842.
            tote_id: Case tote identifier; must be T-208.
            robot_id: Assigned robot identifier; must be Unit 14.

        Returns:
            lineage_version, case, basis, initial_state_basis, the ordered events, a lineage_id digest over canonical JSON and a binding notice stating the digest is change detection, not authentication. Pass the unchanged document to replay_plan_lineage.
        """

        try:
            case = self._case_or_refuse(order_id)
            tote = _str_field(tote_id, "tote_id", "payload_identity_mismatch")
            if tote != case.tote_id:
                _fail(
                    "payload_identity_mismatch",
                    f"tote_id must be the case tote {case.tote_id}.",
                    "tote_id",
                )
            robot = _str_field(robot_id, "robot_id", "unknown_case")
            if robot != case.robot_id:
                _fail(
                    "unknown_case",
                    f"robot_id must be the robot assigned to case {case.order_id}: {case.robot_id}.",
                    "robot_id",
                )
            events = [
                self.config.attempts[key].model_dump()
                for key in _ordered_keys(self.config.attempts)
            ]
            document = {
                "lineage_version": self.config.lineage_version,
                "case": case.model_dump(),
                "basis": _basis_from_state(self.config, case),
                "initial_state_basis": self.config.opening_observation.model_dump(),
                "events": events,
            }
            document["lineage_id"] = _digest(
                {
                    "case": document["case"],
                    "basis": document["basis"],
                    "initial_state_basis": document["initial_state_basis"],
                    "events": document["events"],
                }
            )
            document["exported_at"] = self.config.current_time
            document["binding_notice"] = _BINDING_NOTICE
            return document
        except _PlannerRefusal as refusal:
            return refusal.envelope()

    @tool
    def replay_plan_lineage(self, lineage: LineageArgument) -> dict:
        """Independently recompute a supplied planning lineage from its exported basis and reject any edited, inconsistent or impossible plan event.

        Recomputes each event's route from the basis geometry, weights, energy model and reserve, ignoring supplied steps and costs, then checks event order, monotonic route-version allocation, revisions, poses, loads, batteries, no-route reasons, per-event digests and the lineage digest. This certifies plan-lineage consistency only; it does not certify robot execution and does not mutate the planner.

        Args:
            lineage: A lineage document with lineage_version, case, basis, initial_state_basis, events and lineage_id, typically the object returned by export_plan_lineage and optionally edited.

        Returns:
            verdict (consistent or rejected), the lineage_id recomputed from the supplied content, the checked_event_count and a findings list naming event_seq, check, reason_code, expected and supplied values.
        """

        try:
            if not isinstance(lineage, dict):
                _fail("invalid_lineage", "lineage must be a lineage document object.", "lineage")
            findings: List[dict] = []

            def add(event_seq, check, reason_code, expected, supplied) -> None:
                findings.append(
                    {
                        "event_seq": event_seq,
                        "check": check,
                        "reason_code": reason_code,
                        "expected": expected,
                        "supplied": supplied,
                    }
                )

            events = lineage.get("events")
            if not isinstance(events, list):
                add(None, "document_shape", "events_missing", "list of plan events", events)
                events = []
            recomputed_lineage_id = _digest(
                {
                    "case": lineage.get("case"),
                    "basis": lineage.get("basis"),
                    "initial_state_basis": lineage.get("initial_state_basis"),
                    "events": lineage.get("events"),
                }
            )
            version = lineage.get("lineage_version")
            if isinstance(version, bool) or not isinstance(version, int) or version != 1:
                add(None, "document_shape", "invalid_lineage_version", 1, version)
            if lineage.get("lineage_id") != recomputed_lineage_id:
                add(
                    None,
                    "lineage_id",
                    "lineage_id_mismatch",
                    recomputed_lineage_id,
                    lineage.get("lineage_id"),
                )

            try:
                parsed = _parse_basis(lineage.get("basis"))
            except _PlannerRefusal as refusal:
                add(None, "basis", refusal.code, "a replayable planning basis", refusal.message)
                return {
                    "verdict": "rejected",
                    "lineage_id": recomputed_lineage_id,
                    "checked_event_count": 0,
                    "findings": findings,
                }

            basis_case = parsed["case"]
            supplied_case = lineage.get("case")
            if not isinstance(supplied_case, dict):
                add(None, "case_identity", "case_missing", "case identity object", supplied_case)
            else:
                for field_name in (
                    "order_id",
                    "tote_id",
                    "robot_id",
                    "payload_weight_kg",
                    "payload_limit_kg",
                    "pickup_dock",
                    "delivery_dock",
                ):
                    if supplied_case.get(field_name) != basis_case[field_name]:
                        add(
                            None,
                            "case_identity",
                            "case_identity_mismatch",
                            basis_case[field_name],
                            supplied_case.get(field_name),
                        )
            registered = self.config.cases.get(basis_case["order_id"])
            if (
                registered is None
                or registered.tote_id != basis_case["tote_id"]
                or registered.robot_id != basis_case["robot_id"]
            ):
                add(
                    None,
                    "case_identity",
                    "unknown_case",
                    {"order_id": sorted(self.config.cases.keys())},
                    {basis_case["order_id"]: basis_case["tote_id"]},
                )

            initial = lineage.get("initial_state_basis")
            if not isinstance(initial, dict):
                add(
                    None,
                    "initial_state_basis",
                    "initial_state_missing",
                    "robot-reported opening observation",
                    initial,
                )
            else:
                opening = self.config.opening_observation
                for field_name in (
                    "observation_version",
                    "tick",
                    "load_state",
                    "battery_percent",
                    "map_revision",
                ):
                    if initial.get(field_name) != getattr(opening, field_name):
                        add(
                            None,
                            "initial_state_basis",
                            "initial_state_mismatch",
                            getattr(opening, field_name),
                            initial.get(field_name),
                        )
                if initial.get("pose") != {"x": opening.pose.x, "y": opening.pose.y}:
                    add(
                        None,
                        "initial_state_basis",
                        "initial_state_mismatch",
                        {"x": opening.pose.x, "y": opening.pose.y},
                        initial.get("pose"),
                    )

            expected_version = 3
            checked = 0
            for index, event in enumerate(events):
                ordinal = index + 1
                checked += 1
                if not isinstance(event, dict):
                    add(ordinal, "event_shape", "invalid_event", "plan event object", event)
                    continue
                seq = event.get("seq")
                if seq != ordinal:
                    add(ordinal, "event_order", "event_seq_mismatch", ordinal, seq)
                kind = event.get("event_kind")
                if kind not in ("route_issued", "no_route"):
                    add(ordinal, "event_kind", "unknown_event_kind", "route_issued|no_route", kind)
                    continue
                request = event.get("request")
                if not isinstance(request, dict):
                    add(ordinal, "request", "request_missing", "request echo object", request)
                    continue
                try:
                    result = _compute(parsed, request)
                except _PlannerRefusal as refusal:
                    add(ordinal, "request", refusal.code, "an accepted planning request", refusal.message)
                    continue
                expected_kind = "route_issued" if result["status"] == "route_planned" else "no_route"
                if kind != expected_kind:
                    add(ordinal, "event_kind", "event_kind_mismatch", expected_kind, kind)
                supplied_version = event.get("route_version")
                if kind == "route_issued":
                    if supplied_version != expected_version:
                        add(
                            ordinal,
                            "route_version_allocation",
                            "route_version_mismatch",
                            expected_version,
                            supplied_version,
                        )
                    else:
                        expected_version += 1
                elif supplied_version is not None:
                    add(
                        ordinal,
                        "route_version_allocation",
                        "no_route_consumed_version",
                        None,
                        supplied_version,
                    )

                if result["status"] == "route_planned":
                    steps_digest = _digest(result["steps"])
                    if event.get("steps_digest") != steps_digest:
                        add(
                            ordinal,
                            "route_steps",
                            "steps_digest_mismatch",
                            steps_digest,
                            event.get("steps_digest"),
                        )
                    if event.get("reason") is not None:
                        add(ordinal, "route_event_fields", "unexpected_reason", None, event.get("reason"))
                    if event.get("energy_required_pp") is not None:
                        add(
                            ordinal,
                            "route_event_fields",
                            "unexpected_energy_required",
                            None,
                            event.get("energy_required_pp"),
                        )
                    if event.get("shortfall_pp") is not None:
                        add(
                            ordinal,
                            "route_event_fields",
                            "unexpected_shortfall",
                            None,
                            event.get("shortfall_pp"),
                        )
                    content = self._attempt_content(
                        ordinal,
                        "route_issued",
                        result["request"],
                        route_version=supplied_version,
                        steps_digest=steps_digest,
                    )
                    expected_energy = None
                    expected_shortfall = None
                else:
                    expected_energy = result.get("energy_required_pp")
                    expected_shortfall = result.get("shortfall_pp")
                    if event.get("reason") != result["reason"]:
                        add(
                            ordinal,
                            "no_route_reason",
                            "reason_mismatch",
                            result["reason"],
                            event.get("reason"),
                        )
                    if event.get("energy_required_pp") != expected_energy:
                        add(
                            ordinal,
                            "no_route_energy",
                            "energy_required_mismatch",
                            expected_energy,
                            event.get("energy_required_pp"),
                        )
                    if event.get("shortfall_pp") != expected_shortfall:
                        add(
                            ordinal,
                            "no_route_energy",
                            "shortfall_mismatch",
                            expected_shortfall,
                            event.get("shortfall_pp"),
                        )
                    if event.get("steps_digest") is not None:
                        add(
                            ordinal,
                            "route_steps",
                            "unexpected_steps_digest",
                            None,
                            event.get("steps_digest"),
                        )
                    content = self._attempt_content(
                        ordinal,
                        "no_route",
                        result["request"],
                        route_version=None,
                        reason=result["reason"],
                        energy_required_pp=expected_energy,
                        shortfall_pp=expected_shortfall,
                    )
                expected_content_digest = _digest(content)
                if event.get("content_digest") != expected_content_digest:
                    add(
                        ordinal,
                        "content_digest",
                        "content_digest_mismatch",
                        expected_content_digest,
                        event.get("content_digest"),
                    )

            return {
                "verdict": "consistent" if not findings else "rejected",
                "lineage_id": recomputed_lineage_id,
                "checked_event_count": checked,
                "findings": findings,
            }
        except _PlannerRefusal as refusal:
            return refusal.envelope()


# ---------------------------------------------------------------------------
# authoring policy and domain invariants
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/known_map",
        "/revision_catalog",
        "/cases",
        "/planner_config",
        "/opening_observation",
    ],
    "advance": [],
    "protected": [
        "/routes",
        "/attempts",
        "/route_registry",
        "/current_time",
        "/site",
        "/timezone",
        "/lineage_version",
    ],
    "collections": {
        "/routes": {"key": "route_version", "counter": "/route_registry/next_route_version"},
        "/attempts": {"key": "seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check planner domain invariants that a Seed or Advance edit could break."""

    for collection, key_field in (("routes", "route_version"), ("attempts", "seq")):
        previous = before.get(collection) or {}
        current = after.get(collection) or {}
        if not isinstance(previous, dict) or not isinstance(current, dict):
            raise ValueError(f"/{collection} must remain an object keyed by {key_field} ({mode}).")
        for key, row in previous.items():
            if key not in current:
                raise ValueError(
                    f"/{collection}/{key} is committed planner history and cannot be removed ({mode})."
                )
            if current[key] != row:
                raise ValueError(
                    f"/{collection}/{key} is committed planner history and cannot be edited ({mode})."
                )
        for key, row in current.items():
            if not isinstance(row, dict):
                raise ValueError(f"/{collection}/{key} must be an object ({mode}).")
            if str(row.get(key_field)) != str(key):
                raise ValueError(
                    f"/{collection}/{key} must be keyed by its {key_field} value "
                    f"{row.get(key_field)!r} ({mode})."
                )

    known = after.get("known_map") or {}
    width = known.get("width")
    height = known.get("height")
    rows = known.get("base_occupancy_rows_y3_to_y0") or []
    if not isinstance(width, int) or not isinstance(height, int) or width < 1 or height < 1:
        raise ValueError(f"known_map.width and known_map.height must be positive integers ({mode}).")
    if not isinstance(rows, list) or len(rows) != height:
        raise ValueError(
            f"known_map.base_occupancy_rows_y3_to_y0 must have exactly {height} rows ({mode})."
        )
    for index, row in enumerate(rows):
        if not isinstance(row, str) or len(row) != width or any(char not in "SFD" for char in row):
            raise ValueError(
                f"known_map.base_occupancy_rows_y3_to_y0[{index}] must be {width} characters "
                f"drawn from S, F and D; got {row!r} ({mode})."
            )
    weights = known.get("cell_weights") or {}
    aisle_weight = weights.get("ordinary_aisle")
    dock_weight = weights.get("dock_approach")
    if not isinstance(aisle_weight, int) or not isinstance(dock_weight, int):
        raise ValueError(
            f"known_map.cell_weights.ordinary_aisle and dock_approach must be integers ({mode})."
        )

    catalog = after.get("revision_catalog") or {}
    if not isinstance(catalog, dict) or not catalog:
        raise ValueError(f"/revision_catalog must catalogue at least one revision ({mode}).")
    occupancies: Dict[int, Dict[Tuple[int, int], str]] = {}
    for key, revision in catalog.items():
        if not isinstance(revision, dict):
            raise ValueError(f"/revision_catalog/{key} must be an object ({mode}).")
        revision_id = revision.get("map_revision")
        if not isinstance(revision_id, int) or isinstance(revision_id, bool):
            raise ValueError(
                f"/revision_catalog/{key}.map_revision must be an integer, got {revision_id!r} "
                f"({mode})."
            )
        if str(revision_id) != str(key):
            raise ValueError(
                f"/revision_catalog/{key} must be keyed by its map_revision value "
                f"{revision_id!r} ({mode})."
            )
        closed = []
        for cell in revision.get("runtime_closed_cells") or []:
            if not isinstance(cell, dict):
                raise ValueError(
                    f"/revision_catalog/{key}.runtime_closed_cells entries must be poses ({mode})."
                )
            closed.append((cell.get("x"), cell.get("y")))
        try:
            occupancy = _occupancy_snapshot(rows, height, width, closed)
        except _PlannerRefusal as refusal:
            raise ValueError(f"/revision_catalog/{key}: {refusal.message} ({mode}).")
        derived = {f"{x},{y}": label for (x, y), label in occupancy.items()}
        snapshot = revision.get("effective_occupancy") or {}
        if snapshot and snapshot != derived:
            raise ValueError(
                f"/revision_catalog/{key}.effective_occupancy must equal the snapshot derived from "
                f"base occupancy plus runtime_closed_cells, e.g. cell '3,0' is "
                f"{derived.get('3,0')!r} in that revision ({mode})."
            )
        occupancies[int(revision_id)] = occupancy

    cases = after.get("cases") or {}
    for key, case in cases.items():
        if not isinstance(case, dict):
            raise ValueError(f"/cases/{key} must be an object ({mode}).")
        if str(case.get("order_id")) != str(key):
            raise ValueError(
                f"/cases/{key} must be keyed by its order_id value {case.get('order_id')!r} ({mode})."
            )
        cargo = case.get("payload_weight_kg")
        limit = case.get("payload_limit_kg")
        if (
            isinstance(cargo, bool)
            or isinstance(limit, bool)
            or not isinstance(cargo, (int, float))
            or not isinstance(limit, (int, float))
        ):
            raise ValueError(f"/cases/{key} payload weights must be numbers ({mode}).")
        if cargo > limit:
            raise ValueError(
                f"/cases/{key}.payload_weight_kg {cargo} kg exceeds payload_limit_kg {limit} kg ({mode})."
            )
        for dock_field, kind in (("pickup_dock", "pickup"), ("delivery_dock", "delivery")):
            name = case.get(dock_field)
            match = [dock for dock in known.get("docks") or [] if dock.get("dock") == name]
            if not match or match[0].get("kind") != kind:
                raise ValueError(
                    f"/cases/{key}.{dock_field} {name!r} must name a {kind} dock listed in "
                    f"known_map.docks ({mode})."
                )

    config = after.get("planner_config") or {}
    energy_per_unit = config.get("energy_pp_per_weight_unit")
    if not isinstance(energy_per_unit, int) or isinstance(energy_per_unit, bool):
        raise ValueError(
            f"/planner_config.energy_pp_per_weight_unit must be an integer ({mode})."
        )
    extra_energy = 0
    for field_name in ("pickup_energy_pp", "drop_energy_pp", "load_penalty_pp"):
        value = config.get(field_name)
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(f"/planner_config.{field_name} must be an integer ({mode}).")
        extra_energy += value

    routes = after.get("routes") or {}
    attempts = after.get("attempts") or {}
    for key, route in routes.items():
        revision = route.get("map_revision")
        occupancy = occupancies.get(revision)
        if occupancy is None:
            raise ValueError(f"/routes/{key}.map_revision {revision} is not catalogued ({mode}).")
        steps = route.get("steps") or []
        if not steps:
            raise ValueError(f"/routes/{key}.steps must not be empty ({mode}).")
        cursor = route.get("source_pose") or {}
        total_weight = 0
        move_count = 0
        for index, step in enumerate(steps, start=1):
            if step.get("seq") != index:
                raise ValueError(f"/routes/{key}.steps[{index}].seq must be {index} ({mode}).")
            start = step.get("from_pose") or {}
            end = step.get("to_pose") or {}
            if (start.get("x"), start.get("y")) != (cursor.get("x"), cursor.get("y")):
                raise ValueError(
                    f"/routes/{key}.steps[{index}].from_pose must continue from "
                    f"({cursor.get('x')},{cursor.get('y')}) ({mode})."
                )
            kind = step.get("kind")
            if kind == "move":
                dx = (end.get("x") or 0) - (start.get("x") or 0)
                dy = (end.get("y") or 0) - (start.get("y") or 0)
                if abs(dx) + abs(dy) != 1:
                    raise ValueError(
                        f"/routes/{key}.steps[{index}] must move to a cardinal neighbour, "
                        f"not ({dx},{dy}) ({mode})."
                    )
                label = occupancy.get((end.get("x"), end.get("y")))
                if label not in _TRAVERSABLE:
                    raise ValueError(
                        f"/routes/{key}.steps[{index}] enters "
                        f"({end.get('x')},{end.get('y')}) which is {label!r} under map revision "
                        f"{revision} ({mode})."
                    )
                weight = dock_weight if label == "dock" else aisle_weight
                total_weight += weight
                move_count += 1
                if step.get("edge_weight_units") != weight:
                    raise ValueError(
                        f"/routes/{key}.steps[{index}].edge_weight_units must be {weight} for a "
                        f"{label} cell ({mode})."
                    )
                if step.get("estimated_energy_pp") != weight * energy_per_unit:
                    raise ValueError(
                        f"/routes/{key}.steps[{index}].estimated_energy_pp must be "
                        f"{weight * energy_per_unit} ({mode})."
                    )
            elif kind in ("pickup", "drop"):
                if (start.get("x"), start.get("y")) != (end.get("x"), end.get("y")):
                    raise ValueError(
                        f"/routes/{key}.steps[{index}] is a {kind} and must stay at one pose ({mode})."
                    )
                if step.get("edge_weight_units") != 0:
                    raise ValueError(
                        f"/routes/{key}.steps[{index}].edge_weight_units must be 0 for a {kind} ({mode})."
                    )
            else:
                raise ValueError(
                    f"/routes/{key}.steps[{index}].kind {kind!r} is not pickup, move or drop ({mode})."
                )
            cursor = end
        expected_energy = total_weight * energy_per_unit + extra_energy
        if route.get("move_count") != move_count:
            raise ValueError(f"/routes/{key}.move_count must be {move_count} ({mode}).")
        if route.get("action_count") != len(steps):
            raise ValueError(f"/routes/{key}.action_count must be {len(steps)} ({mode}).")
        if route.get("total_weight_units") != total_weight:
            raise ValueError(f"/routes/{key}.total_weight_units must be {total_weight} ({mode}).")
        if route.get("estimated_energy_pp") != expected_energy:
            raise ValueError(
                f"/routes/{key}.estimated_energy_pp must be {expected_energy} for its entered "
                f"cells ({mode})."
            )
        if steps[0].get("kind") == "pickup" and route.get("load_state_at_plan") != "empty":
            raise ValueError(
                f"/routes/{key} starts with a pickup but load_state_at_plan is "
                f"{route.get('load_state_at_plan')!r} ({mode})."
            )
        if route.get("load_state_at_plan") == "empty" and steps[0].get("kind") != "pickup":
            raise ValueError(
                f"/routes/{key} must start with a pickup when load_state_at_plan is 'empty' ({mode})."
            )
        if steps[-1].get("kind") != "drop":
            raise ValueError(f"/routes/{key} must end with a drop step ({mode}).")
        if steps[-1].get("dock") != route.get("destination_dock"):
            raise ValueError(
                f"/routes/{key}.steps[{len(steps)}].dock must be the destination dock "
                f"{route.get('destination_dock')!r} ({mode})."
            )
        attempt = attempts.get(str(route.get("plan_attempt_seq")))
        if attempt is None:
            raise ValueError(
                f"/routes/{key}.plan_attempt_seq {route.get('plan_attempt_seq')} does not exist "
                f"in /attempts ({mode})."
            )
        if (
            attempt.get("event_kind") != "route_issued"
            or attempt.get("route_version") != route.get("route_version")
        ):
            raise ValueError(
                f"/routes/{key} must be issued by attempts/{route.get('plan_attempt_seq')} with "
                f"event_kind route_issued and route_version {route.get('route_version')} ({mode})."
            )

    last_version = 0
    for key in _ordered_keys(attempts):
        attempt = attempts[key]
        kind = attempt.get("event_kind")
        if kind == "route_issued":
            version = attempt.get("route_version")
            if not isinstance(version, int) or isinstance(version, bool) or version <= last_version:
                raise ValueError(
                    f"/attempts/{key}.route_version must be an integer above the previous issued "
                    f"version {last_version} ({mode})."
                )
            last_version = version
            if attempt.get("reason") is not None or attempt.get("shortfall_pp") is not None:
                raise ValueError(
                    f"/attempts/{key} is a route_issued event and must not carry a no-route "
                    f"reason ({mode})."
                )
        elif kind == "no_route":
            if attempt.get("route_version") is not None:
                raise ValueError(
                    f"/attempts/{key} is a no_route event and must not carry a route_version ({mode})."
                )
            if attempt.get("steps_digest") is not None:
                raise ValueError(
                    f"/attempts/{key} is a no_route event and must not carry a steps_digest ({mode})."
                )
        else:
            raise ValueError(
                f"/attempts/{key}.event_kind {kind!r} must be route_issued or no_route ({mode})."
            )


DATABASE_SCHEMA = [
    Pose,
    Dock,
    KnownMap,
    MapRevision,
    Case,
    PlannerConfig,
    RouteStep,
    RouteCaseRef,
    SearchDiagnostics,
    RouteBinding,
    RoutePlan,
    RequestEcho,
    PlanAttempt,
    RouteRegistry,
    OpeningObservation,
    WarehouseRoutePlannerState,
]

TOOL_CLASS = WarehouseRoutePlanner

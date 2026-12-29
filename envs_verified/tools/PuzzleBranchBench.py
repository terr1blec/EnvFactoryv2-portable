"""PuzzleBranchBench: read-only Kite-2 branch-preview station for the PuzzleArena table.

The Bench Analyst registers the versioned snapshot published by PuzzleTurnEngine and
dry-runs two to four analyst-supplied candidate action sequences through the exact
Kite-2 transition rules.  Nothing here commits, mutates a live board or ranks/solves.
"""

from datetime import datetime, timedelta
import hashlib
import json
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


CLIENT_NAME = "Mira Sol"
TEAM_NAME = "Cobalt Finch"
BOARD_NAME = "Copper Kite"
RULESET_NAME = "Kite-2"
ENERGY_LIMIT = 6
ENERGY_UNIT = "action_point"
QUADRANT_KEYS = ("NW", "NE", "SW", "SE")
QUADRANT_CELLS: Dict[str, List[str]] = {
    "NW": ["A1", "B1", "B2", "A2"],
    "NE": ["C1", "D1", "D2", "C2"],
    "SW": ["A3", "B3", "B4", "A4"],
    "SE": ["C3", "D3", "D4", "C4"],
}
GATE_MAP: Dict[str, List[str]] = {"S1": ["NW", "SW"], "S2": ["NE", "SE"]}
DIRECTION_MAP: Dict[str, str] = {"ON": "CW", "OFF": "CCW"}
ACTION_KINDS: List[str] = ["TOGGLE_SWITCH", "ROTATE_QUADRANT"]
GOAL_CHECKS: List[str] = ["TOKEN_PLACEMENT", "SWITCH_PATTERN", "ENERGY_BUDGET"]
BOARD_CELLS: List[str] = [cell for quadrant in QUADRANT_KEYS for cell in QUADRANT_CELLS[quadrant]]
SOCKETS: Dict[str, str] = {"Sun": "B2", "Moon": "C3"}
SWITCH_LABELS = ("S1", "S2", "S3")

JsonValue = Union[
    str,
    int,
    float,
    bool,
    None,
    List[str],
    List[Dict[str, str]],
    Dict[str, str],
    Dict[str, int],
    Dict[str, List[str]],
    Dict[str, Union[str, int]],
]
EchoValue = Union[str, int, List[str], Dict[str, str], Dict[str, List[str]]]
SnapshotValue = Union[
    str,
    int,
    bool,
    List[str],
    Dict[str, str],
    Dict[str, int],
    Dict[str, Union[str, int]],
    Dict[str, EchoValue],
]
CandidateValue = Union[str, List[Dict[str, str]]]


class BenchRefusal(Exception):
    """Internal refusal carrying the public error code, message and offending field."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


# ---------------------------------------------------------------------------
# State models (Pydantic v2)
# ---------------------------------------------------------------------------


class SessionWindow(BaseModel):
    """Case context window carried with a published snapshot; never gates previews."""

    start: str
    end: str


class QuadrantCells(BaseModel):
    """Cells of each quadrant in clockwise cyclic order."""

    NW: List[str]
    NE: List[str]
    SW: List[str]
    SE: List[str]


class TokenCells(BaseModel):
    """Current board cell of each puzzle token."""

    Sun: str
    Moon: str


class SocketCells(BaseModel):
    """Fixed target cell of each puzzle token."""

    Sun: str
    Moon: str


class SwitchStates(BaseModel):
    """Kite-2 switch states: S1/S2 gate quadrants, S3 sets rotation direction."""

    S1: Literal["ON", "OFF"]
    S2: Literal["ON", "OFF"]
    S3: Literal["ON", "OFF"]


class EnergyState(BaseModel):
    """Energy measured in action points."""

    used: int = Field(ge=0)
    limit: int = Field(ge=0)
    unit: Literal["action_point"]


class RulesetEcho(BaseModel):
    """Static Kite-2 constants echoed by the engine snapshot."""

    rotation_degrees: int
    gate_map: Dict[str, List[str]]
    direction_map: Dict[str, str]
    action_kinds: List[str]
    goal_checks: List[str]


class BenchBasis(BaseModel):
    """Immutable bench-local copy of one published engine snapshot."""

    basis_id: str
    client: str
    team: str
    board: str
    ruleset: str
    revision: int = Field(ge=0)
    session_window: SessionWindow
    board_size: int = Field(ge=1)
    quadrants: QuadrantCells
    tokens: TokenCells
    sockets: SocketCells
    switches: SwitchStates
    energy: EnergyState
    ruleset_echo: RulesetEcho
    fingerprint: str
    status: Literal["ACTIVE", "RETRACTED"]
    registered_at: str
    retraction_reason: Optional[str] = None
    retracted_at: Optional[str] = None


class TokenMove(BaseModel):
    """One token relocation produced by a quadrant rotation."""

    token: Literal["Sun", "Moon"]
    from_cell: str
    to: str


class ToggleSwitchAction(BaseModel):
    """Toggle one Kite-2 switch; costs one action point."""

    kind: Literal["TOGGLE_SWITCH"]
    switch: Literal["S1", "S2", "S3"]


class RotateQuadrantAction(BaseModel):
    """Rotate one quadrant by 90 degrees; direction comes from S3, never the caller."""

    kind: Literal["ROTATE_QUADRANT"]
    quadrant: Literal["NW", "NE", "SW", "SE"]


ActionStep = Annotated[
    Union[ToggleSwitchAction, RotateQuadrantAction],
    Field(discriminator="kind"),
]


class StepAttempt(BaseModel):
    """Per-submitted-step trace of one simulated candidate branch."""

    index: int = Field(ge=1)
    action: ActionStep
    status: Literal["APPLIED", "REFUSED", "NOT_ATTEMPTED"]
    energy_before: int
    energy_after: int
    revision_before: int
    revision_after: int
    direction_applied: Optional[Literal["CW", "CCW"]] = None
    moves: List[TokenMove] = Field(default_factory=list)
    content_changed: bool
    refusal_code: Optional[Literal["ENERGY_EXHAUSTED", "QUADRANT_DISABLED"]] = None
    refusal_detail: Optional[str] = None


class CheckObservation(BaseModel):
    """Observed values a goal check was decided on."""

    tokens: Optional[TokenCells] = None
    sockets: Optional[SocketCells] = None
    switches: Optional[SwitchStates] = None
    opposite_pair: Optional[bool] = None
    s3_on: Optional[bool] = None
    energy_used: Optional[int] = None
    energy_limit: Optional[int] = None


class GoalCheck(BaseModel):
    """One Kite-2 goal check with its observed values."""

    name: Literal["TOKEN_PLACEMENT", "SWITCH_PATTERN", "ENERGY_BUDGET"]
    status: Literal["PASS", "FAIL"]
    observed: CheckObservation


class Refusal(BaseModel):
    """Why a candidate branch halted."""

    code: Literal["ENERGY_EXHAUSTED", "QUADRANT_DISABLED"]
    step_index: int
    detail: str


class FinalState(BaseModel):
    """Board state reached after the last applied step of a candidate."""

    tokens: TokenCells
    sockets: SocketCells
    switches: SwitchStates


class PreviewRecord(BaseModel):
    """Immutable outcome of dry-running one candidate sequence from one basis."""

    preview_id: str
    basis_id: str
    basis_revision: int
    label: str
    steps: List[ActionStep]
    step_attempts: List[StepAttempt]
    energy_used: int
    remaining_energy: int
    simulated_revision: int
    final_state: FinalState
    checks: List[GoalCheck]
    failed_checks: List[str]
    outcome: Literal["REFUSED", "SOLVED", "UNSOLVED"]
    refusal: Optional[Refusal] = None
    trace_fingerprint: str
    created_at: str


class SimulationOutcome(BaseModel):
    """Pure-function result of running one candidate against one basis."""

    step_attempts: List[StepAttempt]
    final_state: FinalState
    energy_used: int
    remaining_energy: int
    simulated_revision: int
    checks: List[GoalCheck]
    failed_checks: List[str]
    outcome: Literal["REFUSED", "SOLVED", "UNSOLVED"]
    refusal: Optional[Refusal] = None


class PuzzleBranchBenchState(BaseModel):
    """Complete PuzzleBranchBench state; yields a valid opening world from {}."""

    current_time: str = "2026-07-20T14:00:00+00:00"
    basis_seq: int = 0
    preview_seq: int = 0
    bases: Dict[str, BenchBasis] = Field(default_factory=dict)
    previews: Dict[str, PreviewRecord] = Field(default_factory=dict)


AUTHORING_POLICY = {
    "seed": ["/bases", "/previews"],
    "advance": [],
    "protected": [
        "/bases/*/basis_id",
        "/bases/*/client",
        "/bases/*/team",
        "/bases/*/board",
        "/bases/*/ruleset",
        "/bases/*/revision",
        "/bases/*/session_window",
        "/bases/*/board_size",
        "/bases/*/quadrants",
        "/bases/*/tokens",
        "/bases/*/sockets",
        "/bases/*/switches",
        "/bases/*/energy",
        "/bases/*/ruleset_echo",
        "/bases/*/fingerprint",
        "/bases/*/registered_at",
        "/previews/*/preview_id",
        "/previews/*/basis_id",
        "/previews/*/basis_revision",
        "/previews/*/steps",
        "/previews/*/step_attempts",
        "/previews/*/energy_used",
        "/previews/*/remaining_energy",
        "/previews/*/simulated_revision",
        "/previews/*/final_state",
        "/previews/*/checks",
        "/previews/*/failed_checks",
        "/previews/*/outcome",
        "/previews/*/refusal",
        "/previews/*/trace_fingerprint",
        "/previews/*/created_at",
    ],
    "collections": {
        "/bases": {"key": "basis_id", "counter": "/basis_seq", "counter_prefix": "basis_"},
        "/previews": {"key": "preview_id", "counter": "/preview_seq", "counter_prefix": "preview_"},
    },
}

DATABASE_SCHEMA = [
    SessionWindow,
    QuadrantCells,
    TokenCells,
    SocketCells,
    SwitchStates,
    EnergyState,
    RulesetEcho,
    TokenMove,
    ToggleSwitchAction,
    RotateQuadrantAction,
    StepAttempt,
    CheckObservation,
    GoalCheck,
    Refusal,
    FinalState,
    BenchBasis,
    PreviewRecord,
    SimulationOutcome,
    PuzzleBranchBenchState,
]


IMMUTABLE_BASIS_FIELDS = [
    "basis_id",
    "client",
    "team",
    "board",
    "ruleset",
    "revision",
    "session_window",
    "board_size",
    "quadrants",
    "tokens",
    "sockets",
    "switches",
    "energy",
    "ruleset_echo",
    "fingerprint",
    "registered_at",
]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Guard bench-owned invariants when Seed/Advance authors state.

    A BenchBasis is immutable evidence and a PreviewRecord is an immutable trace;
    retraction is the only permitted change to a stored basis.
    """
    before_bases = before.get("bases") or {}
    after_bases = after.get("bases") or {}
    before_previews = before.get("previews") or {}
    after_previews = after.get("previews") or {}

    for basis_id, old in before_bases.items():
        new = after_bases.get(basis_id)
        if new is None:
            raise ValueError(
                f"basis {basis_id}: a registered basis cannot be deleted; keep it and use "
                f"retract_basis with a reason to retire it"
            )
        for field in IMMUTABLE_BASIS_FIELDS:
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"basis {basis_id}.{field}: a BenchBasis is immutable evidence; was "
                    f"{old.get(field)!r}, would become {new.get(field)!r}"
                )
        if old.get("status") == "RETRACTED" and new.get("status") != "RETRACTED":
            raise ValueError(
                f"basis {basis_id}.status: a RETRACTED basis cannot return to "
                f"{new.get('status')!r}; register the corrected snapshot as a new basis"
            )
        if new.get("status") not in ("ACTIVE", "RETRACTED"):
            raise ValueError(f"basis {basis_id}.status: must be ACTIVE or RETRACTED")
        if new.get("status") == "RETRACTED":
            if not isinstance(new.get("retraction_reason"), str) or not new.get("retraction_reason"):
                raise ValueError(
                    f"basis {basis_id}.retraction_reason: a RETRACTED basis needs a non-empty reason"
                )
            if not isinstance(new.get("retracted_at"), str) or not new.get("retracted_at"):
                raise ValueError(
                    f"basis {basis_id}.retracted_at: a RETRACTED basis needs an ISO-8601 timestamp"
                )

    for preview_id, old in before_previews.items():
        if after_previews.get(preview_id) != old:
            raise ValueError(
                f"preview {preview_id}: PreviewRecords are immutable traces; Seed/Advance may "
                f"not rewrite a stored preview"
            )

    for basis_id, new in after_bases.items():
        if new.get("basis_id") != basis_id:
            raise ValueError(
                f"basis {basis_id}.basis_id: row is stored under key {basis_id!r} but carries "
                f"basis_id {new.get('basis_id')!r}"
            )
        if new.get("board") != BOARD_NAME:
            raise ValueError(
                f"basis {basis_id}.board: only {BOARD_NAME!r} is a known board; got {new.get('board')!r}"
            )
        if new.get("ruleset") != RULESET_NAME:
            raise ValueError(
                f"basis {basis_id}.ruleset: only {RULESET_NAME!r} is a known ruleset; got {new.get('ruleset')!r}"
            )
        if new.get("board_size") != 4:
            raise ValueError(f"basis {basis_id}.board_size: Kite-2 is 4x4; got {new.get('board_size')!r}")
        energy = new.get("energy") or {}
        used = energy.get("used")
        if isinstance(used, bool) or not isinstance(used, int) or used < 0 or used > ENERGY_LIMIT:
            raise ValueError(f"basis {basis_id}.energy.used: must be an integer 0..{ENERGY_LIMIT}; got {used!r}")
        if energy.get("limit") != ENERGY_LIMIT:
            raise ValueError(
                f"basis {basis_id}.energy.limit: the Kite-2 budget is {ENERGY_LIMIT} action points; "
                f"got {energy.get('limit')!r}"
            )
        tokens = new.get("tokens") or {}
        sun_cell = tokens.get("Sun")
        moon_cell = tokens.get("Moon")
        if sun_cell not in BOARD_CELLS:
            raise ValueError(
                f"basis {basis_id}.tokens.Sun: must be a board cell from {BOARD_CELLS}; got {sun_cell!r}"
            )
        if moon_cell not in BOARD_CELLS:
            raise ValueError(
                f"basis {basis_id}.tokens.Moon: must be a board cell from {BOARD_CELLS}; got {moon_cell!r}"
            )
        if sun_cell == moon_cell:
            raise ValueError(
                f"basis {basis_id}.tokens: Sun and Moon must occupy distinct cells; both are {sun_cell!r}"
            )
        if new.get("sockets") != SOCKETS:
            raise ValueError(
                f"basis {basis_id}.sockets: Kite-2 sockets are {SOCKETS}; got {new.get('sockets')!r}"
            )
        switches = new.get("switches") or {}
        if set(switches.keys()) != set(SWITCH_LABELS) or any(
            value not in ("ON", "OFF") for value in switches.values()
        ):
            raise ValueError(
                f"basis {basis_id}.switches: must map S1/S2/S3 to ON or OFF; got {switches!r}"
            )
        if new.get("status") not in ("ACTIVE", "RETRACTED"):
            raise ValueError(f"basis {basis_id}.status: must be ACTIVE or RETRACTED")
        window = new.get("session_window")
        if not isinstance(window, dict):
            raise ValueError(
                f"basis {basis_id}.session_window: must be an object with start and end ISO-8601 UTC "
                f"timestamps; got {window!r}"
            )
        for key in ("start", "end"):
            problem = _utc_timestamp_problem(window.get(key))
            if problem is not None:
                raise ValueError(
                    f"basis {basis_id}.session_window.{key}: {problem}; the Copper Kite session runs "
                    f"2026-07-20T14:00:00+00:00 to 2026-07-20T14:30:00+00:00 UTC"
                )

    for preview_id, preview in after_previews.items():
        if preview.get("preview_id") != preview_id:
            raise ValueError(
                f"preview {preview_id}.preview_id: row is stored under key {preview_id!r} but carries "
                f"preview_id {preview.get('preview_id')!r}"
            )
        basis = after_bases.get(preview.get("basis_id"))
        if basis is None:
            raise ValueError(
                f"preview {preview_id}.basis_id: references unknown basis {preview.get('basis_id')!r}"
            )
        steps = preview.get("steps") or []
        attempts = preview.get("step_attempts") or []
        if len(steps) != len(attempts):
            raise ValueError(
                f"preview {preview_id}.step_attempts: {len(attempts)} attempt rows for {len(steps)} "
                f"submitted steps; every submitted step needs exactly one row"
            )
        applied = sum(1 for attempt in attempts if attempt.get("status") == "APPLIED")
        expected_energy = (basis.get("energy") or {}).get("used", 0) + applied
        if preview.get("energy_used") != expected_energy:
            raise ValueError(
                f"preview {preview_id}.energy_used: expected {expected_energy} (basis energy used + "
                f"{applied} applied steps); got {preview.get('energy_used')!r}"
            )
        if preview.get("basis_revision") != basis.get("revision"):
            raise ValueError(
                f"preview {preview_id}.basis_revision: must equal basis revision {basis.get('revision')!r}; "
                f"got {preview.get('basis_revision')!r}"
            )
        expected_revision = basis.get("revision", 0) + applied
        if preview.get("simulated_revision") != expected_revision:
            raise ValueError(
                f"preview {preview_id}.simulated_revision: expected {expected_revision}; got "
                f"{preview.get('simulated_revision')!r}"
            )
        outcome = preview.get("outcome")
        if outcome not in ("REFUSED", "SOLVED", "UNSOLVED"):
            raise ValueError(f"preview {preview_id}.outcome: must be REFUSED, SOLVED or UNSOLVED")
        refused = any(attempt.get("status") == "REFUSED" for attempt in attempts)
        if outcome == "REFUSED" and not refused:
            raise ValueError(
                f"preview {preview_id}.outcome: REFUSED requires at least one REFUSED step attempt"
            )
        if outcome != "REFUSED" and refused:
            raise ValueError(
                f"preview {preview_id}.outcome: a REFUSED step attempt forces outcome REFUSED, not {outcome}"
            )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    """Build the shared refusal envelope."""
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _fingerprint(payload: Dict[str, JsonValue]) -> str:
    """Canonical hex digest over sorted-key JSON."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _require_mapping(value, field: str) -> dict:
    if not isinstance(value, dict):
        raise BenchRefusal("VALIDATION_ERROR", f"{field} must be a JSON object", field)
    return value


def _require_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise BenchRefusal("VALIDATION_ERROR", f"{field} must be a string", field)
    return value


def _require_non_empty_str(value, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise BenchRefusal("VALIDATION_ERROR", f"{field} must be a non-empty string", field)
    return value


def _utc_timestamp_problem(value) -> Optional[str]:
    """Explain why value is not an ISO-8601 UTC timestamp; None when it is valid."""
    if not isinstance(value, str) or value == "":
        return f"must be a non-empty ISO-8601 UTC timestamp string; got {value!r}"
    text = value[:-1] + "+00:00" if value[-1] in ("Z", "z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return f"must be an ISO-8601 timestamp such as 2026-07-20T14:00:00+00:00; got {value!r}"
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        return f"must be a UTC timestamp carrying offset +00:00 or Z; got {value!r}"
    return None


def _require_utc_timestamp(value, field: str) -> str:
    problem = _utc_timestamp_problem(value)
    if problem is not None:
        raise BenchRefusal("VALIDATION_ERROR", f"{field} {problem}", field)
    return value


def _require_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise BenchRefusal("VALIDATION_ERROR", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise BenchRefusal("VALIDATION_ERROR", f"{field} must be >= {minimum}; got {value}", field)
    return value


def _normalise_quadrants(raw) -> Dict[str, List[str]]:
    quadrants = _require_mapping(raw, "snapshot.quadrants")
    if set(quadrants.keys()) != set(QUADRANT_KEYS):
        raise BenchRefusal(
            "VALIDATION_ERROR",
            f"snapshot.quadrants must have exactly the keys {list(QUADRANT_KEYS)}; got {sorted(quadrants.keys())}",
            "snapshot.quadrants",
        )
    normalised: Dict[str, List[str]] = {}
    for quadrant in QUADRANT_KEYS:
        field = f"snapshot.quadrants.{quadrant}"
        cells = quadrants[quadrant]
        if not isinstance(cells, list) or len(cells) != 4 or not all(isinstance(cell, str) for cell in cells):
            raise BenchRefusal(
                "VALIDATION_ERROR",
                f"{field} must be an array of 4 cell IDs in clockwise cyclic order",
                field,
            )
        if list(cells) != QUADRANT_CELLS[quadrant]:
            raise BenchRefusal(
                "VALIDATION_ERROR",
                f"{field} must be {QUADRANT_CELLS[quadrant]} in clockwise order for Kite-2; got {list(cells)}",
                field,
            )
        normalised[quadrant] = list(cells)
    return normalised


def _normalise_token_cells(raw, field_prefix: str) -> Dict[str, str]:
    cells = _require_mapping(raw, field_prefix)
    if set(cells.keys()) != {"Sun", "Moon"}:
        raise BenchRefusal(
            "VALIDATION_ERROR",
            f"{field_prefix} must have exactly the keys Sun and Moon; got {sorted(cells.keys())}",
            field_prefix,
        )
    normalised: Dict[str, str] = {}
    for token in ("Sun", "Moon"):
        field = f"{field_prefix}.{token}"
        cell = cells[token]
        if not isinstance(cell, str) or cell not in BOARD_CELLS:
            raise BenchRefusal(
                "VALIDATION_ERROR",
                f"{field} must be one of the board cells {BOARD_CELLS}; got {cell!r}",
                field,
            )
        normalised[token] = cell
    if normalised["Sun"] == normalised["Moon"]:
        raise BenchRefusal(
            "VALIDATION_ERROR",
            f"{field_prefix}: Sun and Moon must occupy distinct cells; both are {normalised['Sun']!r}",
            field_prefix,
        )
    return normalised


def _normalise_switches(raw) -> Dict[str, str]:
    switches = _require_mapping(raw, "snapshot.switches")
    if set(switches.keys()) != set(SWITCH_LABELS):
        raise BenchRefusal(
            "VALIDATION_ERROR",
            f"snapshot.switches must have exactly the keys {list(SWITCH_LABELS)}; got {sorted(switches.keys())}",
            "snapshot.switches",
        )
    normalised: Dict[str, str] = {}
    for label in SWITCH_LABELS:
        field = f"snapshot.switches.{label}"
        value = switches[label]
        if value not in ("ON", "OFF"):
            raise BenchRefusal("VALIDATION_ERROR", f"{field} must be ON or OFF; got {value!r}", field)
        normalised[label] = value
    return normalised


def _normalise_energy(raw) -> Dict[str, Union[str, int]]:
    energy = _require_mapping(raw, "snapshot.energy")
    for key in ("used", "limit", "unit"):
        if key not in energy:
            raise BenchRefusal("VALIDATION_ERROR", f"snapshot.energy.{key} is required", f"snapshot.energy.{key}")
    used = _require_int(energy["used"], "snapshot.energy.used", minimum=0)
    if used > ENERGY_LIMIT:
        raise BenchRefusal(
            "VALIDATION_ERROR",
            f"snapshot.energy.used must be 0..{ENERGY_LIMIT}; got {used}",
            "snapshot.energy.used",
        )
    limit = _require_int(energy["limit"], "snapshot.energy.limit", minimum=0)
    if limit != ENERGY_LIMIT:
        raise BenchRefusal(
            "VALIDATION_ERROR",
            f"snapshot.energy.limit must be {ENERGY_LIMIT} for Kite-2; got {limit}",
            "snapshot.energy.limit",
        )
    unit = _require_str(energy["unit"], "snapshot.energy.unit")
    if unit != ENERGY_UNIT:
        raise BenchRefusal(
            "VALIDATION_ERROR",
            f"snapshot.energy.unit must be {ENERGY_UNIT!r}; got {unit!r}",
            "snapshot.energy.unit",
        )
    return {"used": used, "limit": limit, "unit": unit}


def _normalise_ruleset_echo(raw) -> Dict[str, EchoValue]:
    echo = _require_mapping(raw, "snapshot.ruleset_echo")
    for key in ("rotation_degrees", "gate_map", "direction_map", "action_kinds", "goal_checks"):
        if key not in echo:
            raise BenchRefusal(
                "VALIDATION_ERROR",
                f"snapshot.ruleset_echo.{key} is required",
                f"snapshot.ruleset_echo.{key}",
            )
    rotation = _require_int(echo["rotation_degrees"], "snapshot.ruleset_echo.rotation_degrees")
    if rotation != 90:
        raise BenchRefusal(
            "VALIDATION_ERROR",
            f"snapshot.ruleset_echo.rotation_degrees must be 90 for Kite-2; got {rotation}",
            "snapshot.ruleset_echo.rotation_degrees",
        )
    gate_map = _require_mapping(echo["gate_map"], "snapshot.ruleset_echo.gate_map")
    if set(gate_map.keys()) != set(GATE_MAP.keys()):
        raise BenchRefusal(
            "VALIDATION_ERROR",
            f"snapshot.ruleset_echo.gate_map must have exactly the keys {sorted(GATE_MAP.keys())}; "
            f"got {sorted(gate_map.keys())}",
            "snapshot.ruleset_echo.gate_map",
        )
    normalised_gate: Dict[str, List[str]] = {}
    for switch in ("S1", "S2"):
        field = f"snapshot.ruleset_echo.gate_map.{switch}"
        quadrants = gate_map[switch]
        if not isinstance(quadrants, list) or not all(isinstance(q, str) for q in quadrants):
            raise BenchRefusal("VALIDATION_ERROR", f"{field} must be an array of quadrant labels", field)
        if sorted(quadrants) != sorted(GATE_MAP[switch]):
            raise BenchRefusal(
                "VALIDATION_ERROR",
                f"{field} must be {GATE_MAP[switch]} for Kite-2; got {list(quadrants)}",
                field,
            )
        normalised_gate[switch] = list(quadrants)
    direction_map = _require_mapping(echo["direction_map"], "snapshot.ruleset_echo.direction_map")
    if set(direction_map.keys()) != set(DIRECTION_MAP.keys()):
        raise BenchRefusal(
            "VALIDATION_ERROR",
            f"snapshot.ruleset_echo.direction_map must have exactly the keys ON and OFF; "
            f"got {sorted(direction_map.keys())}",
            "snapshot.ruleset_echo.direction_map",
        )
    normalised_direction: Dict[str, str] = {}
    for state in ("ON", "OFF"):
        field = f"snapshot.ruleset_echo.direction_map.{state}"
        direction = direction_map[state]
        if direction != DIRECTION_MAP[state]:
            raise BenchRefusal(
                "VALIDATION_ERROR",
                f"{field} must be {DIRECTION_MAP[state]!r}; got {direction!r}",
                field,
            )
        normalised_direction[state] = direction
    action_kinds = echo["action_kinds"]
    if not isinstance(action_kinds, list) or not all(isinstance(kind, str) for kind in action_kinds):
        raise BenchRefusal(
            "VALIDATION_ERROR",
            "snapshot.ruleset_echo.action_kinds must be an array of action-kind strings",
            "snapshot.ruleset_echo.action_kinds",
        )
    if sorted(action_kinds) != sorted(ACTION_KINDS):
        raise BenchRefusal(
            "VALIDATION_ERROR",
            f"snapshot.ruleset_echo.action_kinds must be {ACTION_KINDS}; got {list(action_kinds)}",
            "snapshot.ruleset_echo.action_kinds",
        )
    goal_checks = echo["goal_checks"]
    if not isinstance(goal_checks, list) or not all(isinstance(check, str) for check in goal_checks):
        raise BenchRefusal(
            "VALIDATION_ERROR",
            "snapshot.ruleset_echo.goal_checks must be an array of goal-check names",
            "snapshot.ruleset_echo.goal_checks",
        )
    if sorted(goal_checks) != sorted(GOAL_CHECKS):
        raise BenchRefusal(
            "VALIDATION_ERROR",
            f"snapshot.ruleset_echo.goal_checks must be {GOAL_CHECKS}; got {list(goal_checks)}",
            "snapshot.ruleset_echo.goal_checks",
        )
    return {
        "rotation_degrees": rotation,
        "gate_map": normalised_gate,
        "direction_map": normalised_direction,
        "action_kinds": list(action_kinds),
        "goal_checks": list(goal_checks),
    }


def _normalise_snapshot(snapshot: Dict[str, SnapshotValue]) -> Dict[str, SnapshotValue]:
    """Validate one published engine snapshot and return the stored payload shape."""
    raw = _require_mapping(snapshot, "snapshot")
    required = [
        "client",
        "team",
        "board",
        "ruleset",
        "revision",
        "session_window",
        "board_size",
        "quadrants",
        "tokens",
        "sockets",
        "switches",
        "energy",
        "ruleset_echo",
    ]
    for key in required:
        if key not in raw:
            raise BenchRefusal(
                "VALIDATION_ERROR",
                f"snapshot.{key} is required to reproduce Kite-2 transitions",
                f"snapshot.{key}",
            )

    client = _require_non_empty_str(raw["client"], "snapshot.client")
    if client != CLIENT_NAME:
        raise BenchRefusal(
            "VALIDATION_ERROR",
            f"snapshot.client must be {CLIENT_NAME!r} for the Copper Kite case; got {client!r}",
            "snapshot.client",
        )
    team = _require_non_empty_str(raw["team"], "snapshot.team")
    if team != TEAM_NAME:
        raise BenchRefusal(
            "VALIDATION_ERROR",
            f"snapshot.team must be {TEAM_NAME!r} for the Copper Kite case; got {team!r}",
            "snapshot.team",
        )
    board = _require_non_empty_str(raw["board"], "snapshot.board")
    if board != BOARD_NAME:
        raise BenchRefusal(
            "VALIDATION_ERROR",
            f"snapshot.board must be {BOARD_NAME!r}; got {board!r}",
            "snapshot.board",
        )
    ruleset = _require_non_empty_str(raw["ruleset"], "snapshot.ruleset")
    if ruleset != RULESET_NAME:
        raise BenchRefusal(
            "VALIDATION_ERROR",
            f"snapshot.ruleset must be {RULESET_NAME!r}; got {ruleset!r}",
            "snapshot.ruleset",
        )
    revision = _require_int(raw["revision"], "snapshot.revision", minimum=0)
    board_size = _require_int(raw["board_size"], "snapshot.board_size", minimum=1)
    if board_size != 4:
        raise BenchRefusal(
            "VALIDATION_ERROR",
            f"snapshot.board_size must be 4 for Kite-2; got {board_size}",
            "snapshot.board_size",
        )

    window = _require_mapping(raw["session_window"], "snapshot.session_window")
    for key in ("start", "end"):
        if key not in window:
            raise BenchRefusal(
                "VALIDATION_ERROR",
                f"snapshot.session_window.{key} is required",
                f"snapshot.session_window.{key}",
            )
        _require_utc_timestamp(window[key], f"snapshot.session_window.{key}")

    quadrants = _normalise_quadrants(raw["quadrants"])
    tokens = _normalise_token_cells(raw["tokens"], "snapshot.tokens")

    sockets = _require_mapping(raw["sockets"], "snapshot.sockets")
    if set(sockets.keys()) != {"Sun", "Moon"}:
        raise BenchRefusal(
            "VALIDATION_ERROR",
            f"snapshot.sockets must have exactly the keys Sun and Moon; got {sorted(sockets.keys())}",
            "snapshot.sockets",
        )
    normalised_sockets: Dict[str, str] = {}
    for token in ("Sun", "Moon"):
        field = f"snapshot.sockets.{token}"
        cell = sockets[token]
        if not isinstance(cell, str) or cell not in BOARD_CELLS:
            raise BenchRefusal(
                "VALIDATION_ERROR",
                f"{field} must be one of the board cells {BOARD_CELLS}; got {cell!r}",
                field,
            )
        normalised_sockets[token] = cell
    if normalised_sockets != SOCKETS:
        raise BenchRefusal(
            "VALIDATION_ERROR",
            f"snapshot.sockets must be {SOCKETS} for Kite-2; got {normalised_sockets}",
            "snapshot.sockets",
        )

    switches = _normalise_switches(raw["switches"])
    energy = _normalise_energy(raw["energy"])
    echo = _normalise_ruleset_echo(raw["ruleset_echo"])

    return {
        "client": client,
        "team": team,
        "board": board,
        "ruleset": ruleset,
        "revision": revision,
        "session_window": {"start": window["start"], "end": window["end"]},
        "board_size": board_size,
        "quadrants": quadrants,
        "tokens": tokens,
        "sockets": normalised_sockets,
        "switches": switches,
        "energy": energy,
        "ruleset_echo": echo,
    }


def _parse_step(raw, field: str) -> ActionStep:
    """Validate one submitted candidate step and return its typed action."""
    if not isinstance(raw, dict):
        raise BenchRefusal("VALIDATION_ERROR", f"{field} must be an action object", field)
    kind = raw.get("kind")
    if kind == "TOGGLE_SWITCH":
        extra = [key for key in raw.keys() if key not in ("kind", "switch")]
        if extra:
            raise BenchRefusal(
                "VALIDATION_ERROR",
                f"{field} for TOGGLE_SWITCH accepts exactly the keys kind and switch; unexpected keys {sorted(extra)}",
                field,
            )
        if "switch" not in raw:
            raise BenchRefusal("VALIDATION_ERROR", f"{field}.switch is required for TOGGLE_SWITCH", f"{field}.switch")
        switch = raw["switch"]
        if switch not in SWITCH_LABELS:
            raise BenchRefusal(
                "VALIDATION_ERROR",
                f"{field}.switch must be one of S1, S2, S3; got {switch!r}",
                f"{field}.switch",
            )
        return ToggleSwitchAction(kind="TOGGLE_SWITCH", switch=switch)
    if kind == "ROTATE_QUADRANT":
        extra = [key for key in raw.keys() if key not in ("kind", "quadrant")]
        if extra:
            raise BenchRefusal(
                "VALIDATION_ERROR",
                f"{field} for ROTATE_QUADRANT accepts exactly the keys kind and quadrant; unexpected keys "
                f"{sorted(extra)} (rotation direction is derived from S3 and cannot be supplied)",
                field,
            )
        if "quadrant" not in raw:
            raise BenchRefusal(
                "VALIDATION_ERROR",
                f"{field}.quadrant is required for ROTATE_QUADRANT",
                f"{field}.quadrant",
            )
        quadrant = raw["quadrant"]
        if quadrant not in QUADRANT_KEYS:
            raise BenchRefusal(
                "VALIDATION_ERROR",
                f"{field}.quadrant must be one of NW, NE, SW, SE; got {quadrant!r}",
                f"{field}.quadrant",
            )
        return RotateQuadrantAction(kind="ROTATE_QUADRANT", quadrant=quadrant)
    raise BenchRefusal(
        "VALIDATION_ERROR",
        f"{field}.kind must be TOGGLE_SWITCH or ROTATE_QUADRANT; got {kind!r}",
        f"{field}.kind",
    )


def _step_attempt_wire(attempt: StepAttempt) -> dict:
    """Public shape of one StepAttempt (moves use the wire key 'from')."""
    return {
        "index": attempt.index,
        "action": attempt.action.model_dump(),
        "status": attempt.status,
        "energy_before": attempt.energy_before,
        "energy_after": attempt.energy_after,
        "revision_before": attempt.revision_before,
        "revision_after": attempt.revision_after,
        "direction_applied": attempt.direction_applied,
        "moves": [{"token": move.token, "from": move.from_cell, "to": move.to} for move in attempt.moves],
        "content_changed": attempt.content_changed,
        "refusal_code": attempt.refusal_code,
        "refusal_detail": attempt.refusal_detail,
    }


def _check_wire(check: GoalCheck) -> dict:
    return {
        "name": check.name,
        "status": check.status,
        "observed": check.observed.model_dump(exclude_none=True),
    }


def _basis_wire(basis: BenchBasis) -> dict:
    """Public shape of a BenchBasis."""
    return basis.model_dump()


def _preview_wire(preview: PreviewRecord, basis_retracted: bool) -> dict:
    """Public shape of a PreviewRecord including every StepAttempt."""
    return {
        "preview_id": preview.preview_id,
        "basis_id": preview.basis_id,
        "basis_revision": preview.basis_revision,
        "label": preview.label,
        "steps": [step.model_dump() for step in preview.steps],
        "step_attempts": [_step_attempt_wire(attempt) for attempt in preview.step_attempts],
        "energy_used": preview.energy_used,
        "remaining_energy": preview.remaining_energy,
        "simulated_revision": preview.simulated_revision,
        "final_state": preview.final_state.model_dump(),
        "checks": [_check_wire(check) for check in preview.checks],
        "failed_checks": list(preview.failed_checks),
        "outcome": preview.outcome,
        "refusal": preview.refusal.model_dump() if preview.refusal is not None else None,
        "trace_fingerprint": preview.trace_fingerprint,
        "created_at": preview.created_at,
        "basis_retracted": basis_retracted,
    }


def _trace_fingerprint(basis: BenchBasis, steps: List[ActionStep], outcome: SimulationOutcome) -> str:
    payload = {
        "basis_fingerprint": basis.fingerprint,
        "steps": [step.model_dump() for step in steps],
        "step_attempts": [_step_attempt_wire(attempt) for attempt in outcome.step_attempts],
        "final_state": outcome.final_state.model_dump(),
        "checks": [_check_wire(check) for check in outcome.checks],
        "outcome": outcome.outcome,
    }
    return _fingerprint(payload)


def _simulate(basis: BenchBasis, steps: List[ActionStep]) -> SimulationOutcome:
    """Run one candidate from the basis start under the fixed Kite-2 transition order."""
    tokens = {"Sun": basis.tokens.Sun, "Moon": basis.tokens.Moon}
    switches = {"S1": basis.switches.S1, "S2": basis.switches.S2, "S3": basis.switches.S3}
    energy_used = basis.energy.used
    limit = basis.energy.limit
    revision = basis.revision
    attempts: List[StepAttempt] = []
    refusal: Optional[Refusal] = None
    halted = False

    for position, step in enumerate(steps, start=1):
        energy_before = energy_used
        revision_before = revision
        if halted:
            attempts.append(
                StepAttempt(
                    index=position,
                    action=step,
                    status="NOT_ATTEMPTED",
                    energy_before=energy_before,
                    energy_after=energy_before,
                    revision_before=revision_before,
                    revision_after=revision_before,
                    direction_applied=None,
                    moves=[],
                    content_changed=False,
                    refusal_code=None,
                    refusal_detail=None,
                )
            )
            continue
        if energy_used >= limit:
            detail = (
                f"energy budget exhausted: {energy_used} of {limit} action points already spent, "
                f"so no action can be applied"
            )
            attempts.append(
                StepAttempt(
                    index=position,
                    action=step,
                    status="REFUSED",
                    energy_before=energy_before,
                    energy_after=energy_before,
                    revision_before=revision_before,
                    revision_after=revision_before,
                    direction_applied=None,
                    moves=[],
                    content_changed=False,
                    refusal_code="ENERGY_EXHAUSTED",
                    refusal_detail=detail,
                )
            )
            refusal = Refusal(code="ENERGY_EXHAUSTED", step_index=position, detail=detail)
            halted = True
            continue

        if step.kind == "ROTATE_QUADRANT":
            quadrant = step.quadrant
            gate_switch = "S1" if quadrant in ("NW", "SW") else "S2"
            if switches[gate_switch] != "ON":
                detail = (
                    f"quadrant {quadrant} is disabled: switch {gate_switch} must be ON to rotate "
                    f"{quadrant}, but {gate_switch} is {switches[gate_switch]}"
                )
                attempts.append(
                    StepAttempt(
                        index=position,
                        action=step,
                        status="REFUSED",
                        energy_before=energy_before,
                        energy_after=energy_before,
                        revision_before=revision_before,
                        revision_after=revision_before,
                        direction_applied=None,
                        moves=[],
                        content_changed=False,
                        refusal_code="QUADRANT_DISABLED",
                        refusal_detail=detail,
                    )
                )
                refusal = Refusal(code="QUADRANT_DISABLED", step_index=position, detail=detail)
                halted = True
                continue
            direction = DIRECTION_MAP[switches["S3"]]
            cycle = list(getattr(basis.quadrants, quadrant))
            moves: List[TokenMove] = []
            for token_name in ("Sun", "Moon"):
                cell = tokens[token_name]
                if cell not in cycle:
                    continue
                index = cycle.index(cell)
                if direction == "CW":
                    next_cell = cycle[(index + 1) % len(cycle)]
                else:
                    next_cell = cycle[(index - 1) % len(cycle)]
                moves.append(TokenMove(token=token_name, from_cell=cell, to=next_cell))
                tokens[token_name] = next_cell
            energy_used += 1
            revision += 1
            attempts.append(
                StepAttempt(
                    index=position,
                    action=step,
                    status="APPLIED",
                    energy_before=energy_before,
                    energy_after=energy_used,
                    revision_before=revision_before,
                    revision_after=revision,
                    direction_applied=direction,
                    moves=moves,
                    content_changed=len(moves) > 0,
                    refusal_code=None,
                    refusal_detail=None,
                )
            )
        else:
            switch_label = step.switch
            switches[switch_label] = "OFF" if switches[switch_label] == "ON" else "ON"
            energy_used += 1
            revision += 1
            attempts.append(
                StepAttempt(
                    index=position,
                    action=step,
                    status="APPLIED",
                    energy_before=energy_before,
                    energy_after=energy_used,
                    revision_before=revision_before,
                    revision_after=revision,
                    direction_applied=None,
                    moves=[],
                    content_changed=True,
                    refusal_code=None,
                    refusal_detail=None,
                )
            )

    final_state = FinalState(
        tokens=TokenCells(Sun=tokens["Sun"], Moon=tokens["Moon"]),
        sockets=SocketCells(Sun=basis.sockets.Sun, Moon=basis.sockets.Moon),
        switches=SwitchStates(S1=switches["S1"], S2=switches["S2"], S3=switches["S3"]),
    )
    token_pass = tokens["Sun"] == basis.sockets.Sun and tokens["Moon"] == basis.sockets.Moon
    checks: List[GoalCheck] = [
        GoalCheck(
            name="TOKEN_PLACEMENT",
            status="PASS" if token_pass else "FAIL",
            observed=CheckObservation(
                tokens=TokenCells(Sun=tokens["Sun"], Moon=tokens["Moon"]),
                sockets=SocketCells(Sun=basis.sockets.Sun, Moon=basis.sockets.Moon),
            ),
        )
    ]
    opposite_pair = switches["S1"] != switches["S2"]
    s3_on = switches["S3"] == "ON"
    switch_pass = opposite_pair and s3_on
    checks.append(
        GoalCheck(
            name="SWITCH_PATTERN",
            status="PASS" if switch_pass else "FAIL",
            observed=CheckObservation(
                switches=SwitchStates(S1=switches["S1"], S2=switches["S2"], S3=switches["S3"]),
                opposite_pair=opposite_pair,
                s3_on=s3_on,
            ),
        )
    )
    budget_pass = energy_used <= limit
    checks.append(
        GoalCheck(
            name="ENERGY_BUDGET",
            status="PASS" if budget_pass else "FAIL",
            observed=CheckObservation(energy_used=energy_used, energy_limit=limit),
        )
    )
    failed_checks = [check.name for check in checks if check.status == "FAIL"]
    if refusal is not None:
        outcome = "REFUSED"
    elif not failed_checks:
        outcome = "SOLVED"
    else:
        outcome = "UNSOLVED"

    return SimulationOutcome(
        step_attempts=attempts,
        final_state=final_state,
        energy_used=energy_used,
        remaining_energy=limit - energy_used,
        simulated_revision=revision,
        checks=checks,
        failed_checks=failed_checks,
        outcome=outcome,
        refusal=refusal,
    )


def _first_divergence(left: PreviewRecord, right: PreviewRecord) -> Optional[int]:
    """First 1-based step index where two stored traces differ."""
    total = max(len(left.step_attempts), len(right.step_attempts))
    for position in range(total):
        if position >= len(left.step_attempts) or position >= len(right.step_attempts):
            return position + 1
        left_wire = _step_attempt_wire(left.step_attempts[position])
        right_wire = _step_attempt_wire(right.step_attempts[position])
        for key in ("action", "status", "direction_applied", "moves", "energy_after", "revision_after"):
            if left_wire[key] != right_wire[key]:
                return position + 1
    return None


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class PuzzleBranchBench:
    """Read-only Kite-2 branch-preview station operated by the Bench Analyst."""

    def __init__(self, config: dict):
        self.config = PuzzleBranchBenchState(**config)

    # -- internal helpers ---------------------------------------------------

    def _active_basis(self, basis_id: str) -> BenchBasis:
        if not isinstance(basis_id, str) or basis_id == "":
            raise BenchRefusal(
                "VALIDATION_ERROR",
                "basis_id must be a non-empty string returned by register_basis",
                "basis_id",
            )
        basis = self.config.bases.get(basis_id)
        if basis is None:
            raise BenchRefusal(
                "BASIS_NOT_FOUND",
                f"no bench basis {basis_id!r} is registered; call register_basis with the snapshot "
                f"published by PuzzleTurnEngine first",
                "basis_id",
            )
        if basis.status != "ACTIVE":
            raise BenchRefusal(
                "BASIS_RETRACTED",
                f"basis {basis_id!r} is RETRACTED and accepts no new previews; register the corrected "
                f"snapshot at revision {basis.revision} as a new basis",
                "basis_id",
            )
        return basis

    def _register_basis(self, snapshot: Dict[str, SnapshotValue]) -> dict:
        payload = _normalise_snapshot(snapshot)
        fingerprint = _fingerprint(payload)
        for existing_id in sorted(self.config.bases):
            existing = self.config.bases[existing_id]
            if (
                existing.board == payload["board"]
                and existing.ruleset == payload["ruleset"]
                and existing.revision == payload["revision"]
                and existing.status == "ACTIVE"
            ):
                if existing.fingerprint == fingerprint:
                    return _basis_wire(existing)
                raise BenchRefusal(
                    "BASIS_CONFLICT",
                    f"an ACTIVE basis {existing.basis_id} already exists for {existing.board} / "
                    f"{existing.ruleset} revision {existing.revision} with fingerprint "
                    f"{existing.fingerprint}, but this snapshot has fingerprint {fingerprint}; retract "
                    f"{existing.basis_id} with retract_basis before registering a corrected snapshot at "
                    f"the same revision",
                    "snapshot.revision",
                )
        sequence = self.config.basis_seq
        while True:
            sequence += 1
            basis_id = f"basis_{sequence:04d}"
            if basis_id not in self.config.bases:
                break
        record = dict(payload)
        record["basis_id"] = basis_id
        record["fingerprint"] = fingerprint
        record["status"] = "ACTIVE"
        record["registered_at"] = self.config.current_time
        record["retraction_reason"] = None
        record["retracted_at"] = None
        basis = BenchBasis(**record)
        wire = _basis_wire(basis)
        json.dumps(wire, sort_keys=True)
        self.config.bases[basis_id] = basis
        self.config.basis_seq = sequence
        return wire

    def _preview_candidates(self, basis_id: str, candidates: List[Dict[str, CandidateValue]]) -> dict:
        basis = self._active_basis(basis_id)
        if not isinstance(candidates, list):
            raise BenchRefusal(
                "VALIDATION_ERROR",
                "candidates must be an array of 2 to 4 candidate objects",
                "candidates",
            )
        if len(candidates) < 2 or len(candidates) > 4:
            raise BenchRefusal(
                "VALIDATION_ERROR",
                f"candidates must contain 2 to 4 candidate objects; got {len(candidates)}",
                "candidates",
            )

        parsed = []
        labels: List[str] = []
        for index, raw_candidate in enumerate(candidates):
            field = f"candidates[{index}]"
            if not isinstance(raw_candidate, dict):
                raise BenchRefusal(
                    "VALIDATION_ERROR",
                    f"{field} must be an object with label and steps",
                    field,
                )
            if "label" not in raw_candidate:
                raise BenchRefusal("VALIDATION_ERROR", f"{field}.label is required", f"{field}.label")
            if "steps" not in raw_candidate:
                raise BenchRefusal("VALIDATION_ERROR", f"{field}.steps is required", f"{field}.steps")
            extra = [key for key in raw_candidate.keys() if key not in ("label", "steps")]
            if extra:
                raise BenchRefusal(
                    "VALIDATION_ERROR",
                    f"{field} accepts exactly the keys label and steps; unexpected keys {sorted(extra)}",
                    field,
                )
            label = raw_candidate["label"]
            if not isinstance(label, str) or label == "":
                raise BenchRefusal(
                    "VALIDATION_ERROR",
                    f"{field}.label must be a non-empty string used as the operator's candidate handle",
                    f"{field}.label",
                )
            if label in labels:
                raise BenchRefusal(
                    "VALIDATION_ERROR",
                    f"{field}.label repeats {label!r}; candidate labels must be unique within one call",
                    f"{field}.label",
                )
            labels.append(label)
            raw_steps = raw_candidate["steps"]
            if not isinstance(raw_steps, list) or len(raw_steps) == 0:
                raise BenchRefusal(
                    "VALIDATION_ERROR",
                    f"{field}.steps must be a non-empty array of actions",
                    f"{field}.steps",
                )
            steps = [_parse_step(step, f"{field}.steps[{position}]") for position, step in enumerate(raw_steps)]
            parsed.append((label, steps))

        sequence = self.config.preview_seq
        created_at = self.config.current_time
        records: List[PreviewRecord] = []
        for label, steps in parsed:
            outcome = _simulate(basis, steps)
            while True:
                sequence += 1
                preview_id = f"preview_{sequence:04d}"
                if preview_id not in self.config.previews and all(
                    record.preview_id != preview_id for record in records
                ):
                    break
            record = PreviewRecord(
                preview_id=preview_id,
                basis_id=basis.basis_id,
                basis_revision=basis.revision,
                label=label,
                steps=steps,
                step_attempts=outcome.step_attempts,
                energy_used=outcome.energy_used,
                remaining_energy=outcome.remaining_energy,
                simulated_revision=outcome.simulated_revision,
                final_state=outcome.final_state,
                checks=outcome.checks,
                failed_checks=outcome.failed_checks,
                outcome=outcome.outcome,
                refusal=outcome.refusal,
                trace_fingerprint=_trace_fingerprint(basis, steps, outcome),
                created_at=created_at,
            )
            json.dumps(_preview_wire(record, basis.status == "RETRACTED"), sort_keys=True)
            records.append(record)

        for record in records:
            self.config.previews[record.preview_id] = record
        self.config.preview_seq = sequence
        return {"previews": [_preview_wire(record, basis.status == "RETRACTED") for record in records]}

    def _retract_basis(self, basis_id: str, reason: str) -> dict:
        if not isinstance(basis_id, str) or basis_id == "":
            raise BenchRefusal(
                "VALIDATION_ERROR",
                "basis_id must be a non-empty string returned by register_basis",
                "basis_id",
            )
        basis = self.config.bases.get(basis_id)
        if basis is None:
            raise BenchRefusal(
                "BASIS_NOT_FOUND",
                f"no bench basis {basis_id!r} is registered; call register_basis first",
                "basis_id",
            )
        if not isinstance(reason, str) or reason == "":
            raise BenchRefusal(
                "VALIDATION_ERROR",
                "reason must be a non-empty operator explanation stored as retraction_reason",
                "reason",
            )
        if basis.status == "ACTIVE":
            updated = basis.model_copy(
                update={
                    "status": "RETRACTED",
                    "retraction_reason": reason,
                    "retracted_at": self.config.current_time,
                }
            )
            wire = _basis_wire(updated)
            json.dumps(wire, sort_keys=True)
            self.config.bases[basis_id] = updated
            return wire
        return _basis_wire(basis)

    def _get_basis(self, basis_id: str) -> dict:
        if not isinstance(basis_id, str) or basis_id == "":
            raise BenchRefusal(
                "VALIDATION_ERROR",
                "basis_id must be a non-empty string returned by register_basis",
                "basis_id",
            )
        basis = self.config.bases.get(basis_id)
        if basis is None:
            raise BenchRefusal(
                "BASIS_NOT_FOUND",
                f"no bench basis {basis_id!r} is registered; call register_basis first",
                "basis_id",
            )
        return _basis_wire(basis)

    def _get_preview(self, preview_id: str) -> dict:
        if not isinstance(preview_id, str) or preview_id == "":
            raise BenchRefusal(
                "VALIDATION_ERROR",
                "preview_id must be a non-empty string returned by preview_candidates",
                "preview_id",
            )
        preview = self.config.previews.get(preview_id)
        if preview is None:
            raise BenchRefusal(
                "PREVIEW_NOT_FOUND",
                f"no bench preview {preview_id!r} is stored; previews are created by preview_candidates",
                "preview_id",
            )
        basis = self.config.bases.get(preview.basis_id)
        basis_retracted = basis is not None and basis.status == "RETRACTED"
        return _preview_wire(preview, basis_retracted)

    def _compare_previews(self, preview_ids: List[str]) -> dict:
        if not isinstance(preview_ids, list):
            raise BenchRefusal(
                "VALIDATION_ERROR",
                "preview_ids must be an array of 2 to 4 PreviewRecord IDs",
                "preview_ids",
            )
        if len(preview_ids) < 2 or len(preview_ids) > 4:
            raise BenchRefusal(
                "VALIDATION_ERROR",
                f"preview_ids must contain 2 to 4 IDs; got {len(preview_ids)}",
                "preview_ids",
            )
        records: List[PreviewRecord] = []
        seen: List[str] = []
        for index, preview_id in enumerate(preview_ids):
            field = f"preview_ids[{index}]"
            if not isinstance(preview_id, str) or preview_id == "":
                raise BenchRefusal(
                    "VALIDATION_ERROR",
                    f"{field} must be a non-empty string returned by preview_candidates",
                    field,
                )
            if preview_id in seen:
                raise BenchRefusal(
                    "VALIDATION_ERROR",
                    f"{field} repeats {preview_id!r}; each preview may appear once",
                    field,
                )
            seen.append(preview_id)
            record = self.config.previews.get(preview_id)
            if record is None:
                raise BenchRefusal(
                    "PREVIEW_NOT_FOUND",
                    f"no bench preview {preview_id!r} is stored; previews are created by preview_candidates",
                    field,
                )
            records.append(record)
        basis_id = records[0].basis_id
        for record in records[1:]:
            if record.basis_id != basis_id:
                raise BenchRefusal(
                    "BASIS_MISMATCH",
                    f"previews {records[0].preview_id!r} and {record.preview_id!r} were run on different "
                    f"bases ({basis_id!r} vs {record.basis_id!r}); previews on different revisions cannot "
                    f"be compared",
                    "preview_ids",
                )
        basis = self.config.bases.get(basis_id)
        basis_retracted = basis is not None and basis.status == "RETRACTED"

        candidates_out = [
            {
                "preview_id": record.preview_id,
                "label": record.label,
                "outcome": record.outcome,
                "energy_used": record.energy_used,
                "failed_checks": list(record.failed_checks),
            }
            for record in records
        ]
        pairs = []
        for left_index in range(len(records)):
            for right_index in range(left_index + 1, len(records)):
                left = records[left_index]
                right = records[right_index]
                pairs.append(
                    {
                        "left_label": left.label,
                        "right_label": right.label,
                        "first_divergence_index": _first_divergence(left, right),
                        "identical": left.trace_fingerprint == right.trace_fingerprint,
                    }
                )
        solved_labels = sorted({record.label for record in records if record.outcome == "SOLVED"})
        check_failures: Dict[str, List[str]] = {}
        for name in GOAL_CHECKS:
            labels = []
            for record in records:
                if name in record.failed_checks and record.label not in labels:
                    labels.append(record.label)
            check_failures[name] = sorted(labels)
        return {
            "basis_id": basis_id,
            "basis_revision": records[0].basis_revision,
            "basis_retracted": basis_retracted,
            "candidates": candidates_out,
            "pairs": pairs,
            "solved_labels": solved_labels,
            "check_failures": check_failures,
        }

    # -- public tools -------------------------------------------------------

    @tool
    def register_basis(self, snapshot: Dict[str, SnapshotValue]) -> dict:
        """Register the PuzzleTurnEngine snapshot published at one revision as a bench basis.

        Validates the whole payload against Kite-2 constants (Copper Kite, 4x4, Sun/Moon
        sockets B2/C3, gate map S1/S2, S3 direction map, 6 action points) and requires
        session_window.start and session_window.end to be ISO-8601 timestamps in UTC, before
        storing anything; any invalid value is refused with no basis created. An identical
        snapshot for the same board, ruleset and revision returns the existing basis; a
        differing one is refused as a basis conflict until retracted.

        Args:
            snapshot: Published snapshot object with client, team, board, ruleset, revision,
                session_window {start, end} as ISO-8601 UTC timestamps such as
                "2026-07-20T14:00:00+00:00", board_size, quadrants {NW, NE, SW, SE} in
                clockwise cell order, tokens {Sun, Moon}, sockets {Sun, Moon}, switches
                {S1, S2, S3}, energy {used, limit, unit} and ruleset_echo {rotation_degrees,
                gate_map, direction_map, action_kinds, goal_checks}.

        Returns:
            The stored BenchBasis: basis_id, case identity, payload, ruleset_echo, fingerprint,
            status, registered_at and retraction fields. Refusals use {"success": false,
            "error": {code, message, field}}.
        """
        try:
            return self._register_basis(snapshot)
        except BenchRefusal as refusal:
            return _error(refusal.code, refusal.message, refusal.field)
        except Exception as exc:  # noqa: BLE001 - never leave state half-written
            return _error("VALIDATION_ERROR", f"snapshot could not be registered: {exc}")

    @tool
    def retract_basis(self, basis_id: str, reason: str) -> dict:
        """Retire a registered basis without rewriting its evidence.

        Sets status RETRACTED and records the reason and retracted_at from current_time;
        the snapshot payload and fingerprint are left untouched. Existing previews stay
        readable and flagged, new previews on the basis are refused, and the same board,
        ruleset and revision may then be registered again as a new basis_id.

        Args:
            basis_id: Bench-local basis ID returned by register_basis.
            reason: Non-empty operator explanation stored as retraction_reason.

        Returns:
            The BenchBasis with status, fingerprint, retraction_reason and retracted_at;
            an already RETRACTED basis is returned unchanged.
        """
        try:
            return self._retract_basis(basis_id, reason)
        except BenchRefusal as refusal:
            return _error(refusal.code, refusal.message, refusal.field)
        except Exception as exc:  # noqa: BLE001
            return _error("VALIDATION_ERROR", f"basis could not be retracted: {exc}")

    @tool
    def preview_candidates(self, basis_id: str, candidates: List[Dict[str, CandidateValue]]) -> dict:
        """Dry-run two to four labelled candidate action sequences from one ACTIVE basis.

        Each candidate is simulated independently from the same basis state in the fixed
        Kite-2 order: energy availability, quadrant gate (S1 for NW/SW, S2 for NE/SE),
        S3-derived direction, 90-degree cyclic move, +1 action point, +1 simulated revision.
        A refused step spends nothing and halts that candidate (later steps NOT_ATTEMPTED);
        a token-free rotation is an applied no-op costing one action point. Nothing is
        committed, the basis is never modified and no branch is ranked or generated.

        Args:
            basis_id: Bench-local ID of an ACTIVE basis from register_basis.
            candidates: 2-4 objects, each {"label": unique non-empty handle, "steps": non-empty
                ordered array}. Each step is exactly {"kind": "TOGGLE_SWITCH", "switch":
                "S1"|"S2"|"S3"} or {"kind": "ROTATE_QUADRANT", "quadrant": "NW"|"NE"|"SW"|"SE"};
                rotations carry no direction, revision, score or state assertions.

        Returns:
            {"previews": [...]} in caller order; each preview carries preview_id, steps, every
            step_attempt (with revision_before as the host's expected commit revision), checks,
            failed_checks, outcome, refusal and trace_fingerprint.
        """
        try:
            return self._preview_candidates(basis_id, candidates)
        except BenchRefusal as refusal:
            return _error(refusal.code, refusal.message, refusal.field)
        except Exception as exc:  # noqa: BLE001 - malformed nested input yields a refusal
            return _error("VALIDATION_ERROR", f"candidates could not be previewed: {exc}")

    @tool
    def get_basis(self, basis_id: str) -> dict:
        """Read a registered basis to verify the exact snapshot and fingerprint used for previews.

        Pure read: previews never change the payload, fingerprint, status or timestamps.

        Args:
            basis_id: Bench-local ID returned by register_basis or retract_basis.

        Returns:
            The full BenchBasis including payload, ruleset_echo, fingerprint, status,
            registered_at and retraction fields; unknown IDs return a BASIS_NOT_FOUND refusal.
        """
        try:
            return self._get_basis(basis_id)
        except BenchRefusal as refusal:
            return _error(refusal.code, refusal.message, refusal.field)
        except Exception as exc:  # noqa: BLE001
            return _error("VALIDATION_ERROR", f"basis could not be read: {exc}")

    @tool
    def get_preview(self, preview_id: str) -> dict:
        """Read one stored PreviewRecord, including every step attempt and the reached state.

        Pure read that works after basis retraction; basis_retracted reports whether the
        basis that produced the trace has since been retired.

        Args:
            preview_id: Bench-local ID returned by preview_candidates.

        Returns:
            The full PreviewRecord with steps, step_attempts, final_state, checks,
            failed_checks, outcome, refusal, trace_fingerprint and basis_retracted; unknown
            IDs return a PREVIEW_NOT_FOUND refusal.
        """
        try:
            return self._get_preview(preview_id)
        except BenchRefusal as refusal:
            return _error(refusal.code, refusal.message, refusal.field)
        except Exception as exc:  # noqa: BLE001
            return _error("VALIDATION_ERROR", f"preview could not be read: {exc}")

    @tool
    def compare_previews(self, preview_ids: List[str]) -> dict:
        """Compare two to four stored previews from the same basis without ranking them.

        Reads stored records only: no re-evaluation, no commit, no new PreviewRecord and no
        preference among solving candidates. Previews on different bases are refused as a
        basis mismatch because different revisions are not comparable.

        Args:
            preview_ids: 2-4 unique PreviewRecord IDs from preview_candidates; all must share
                one basis_id.

        Returns:
            ComparisonView with basis_id, basis_revision, basis_retracted, caller-ordered
            candidates, per-pair first_divergence_index and identical, sorted solved_labels
            and check_failures per goal check.
        """
        try:
            return self._compare_previews(preview_ids)
        except BenchRefusal as refusal:
            return _error(refusal.code, refusal.message, refusal.field)
        except Exception as exc:  # noqa: BLE001
            return _error("VALIDATION_ERROR", f"previews could not be compared: {exc}")


TOOL_CLASS = PuzzleBranchBench

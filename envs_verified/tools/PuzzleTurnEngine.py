"""PuzzleTurnEngine: the Arena Host console for the Copper Kite Kite-2 episode.

Owns one canonical board, publishes immutable revision snapshots, commits one legal
action at a time under an expected revision, and publishes the committed run record.
"""

import hashlib
import json
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

Cell = Literal[
    "A1", "B1", "C1", "D1",
    "A2", "B2", "C2", "D2",
    "A3", "B3", "C3", "D3",
    "A4", "B4", "C4", "D4",
]
SwitchLabel = Literal["S1", "S2", "S3"]
QuadrantLabel = Literal["NW", "NE", "SW", "SE"]
SwitchValue = Literal["ON", "OFF"]
DirectionLabel = Literal["CW", "CCW"]
ActionKind = Literal["TOGGLE_SWITCH", "ROTATE_QUADRANT"]
BoardStatus = Literal["OPEN", "SOLVED", "BUDGET_EXHAUSTED"]
CheckName = Literal["TOKEN_PLACEMENT", "SWITCH_PATTERN", "ENERGY_BUDGET"]
CheckStatus = Literal["PASS", "FAIL"]

BOARD_ID = "copper-kite"
CLIENT_NAME = "Mira Sol"
TEAM_NAME = "Cobalt Finch"
RULESET_ID = "Kite-2"
RULESET_VERSION = 1
RULE_CARD_VERSION = "Kite-2/v1"
ENERGY_BUDGET = 6
OPENING_REVISION = 7
OPENING_TIME = "2026-07-20T14:00:00+00:00"
RUN_ID = "copper-kite-run-7"

# Quadrant membership, row-major within the 2x2 block.
QUADRANT_CELLS: Dict[str, List[str]] = {
    "NW": ["A1", "B1", "A2", "B2"],
    "NE": ["C1", "D1", "C2", "D2"],
    "SW": ["A3", "B3", "A4", "B4"],
    "SE": ["C3", "D3", "C4", "D4"],
}
# Clockwise rotation order: top-left -> top-right -> bottom-right -> bottom-left.
CW_CYCLES: Dict[str, List[str]] = {
    "NW": ["A1", "B1", "B2", "A2"],
    "NE": ["C1", "D1", "D2", "C2"],
    "SW": ["A3", "B3", "B4", "A4"],
    "SE": ["C3", "D3", "D4", "C4"],
}
GATING_MAP: Dict[str, str] = {"NW": "S1", "SW": "S1", "NE": "S2", "SE": "S2"}
CELL_TO_QUADRANT: Dict[str, str] = {
    cell: quadrant for quadrant, cells in QUADRANT_CELLS.items() for cell in cells
}
SOCKET_MAP: Dict[str, str] = {"B2": "SUN", "C3": "MOON"}


class Session(BaseModel):
    """Displayed session window for the Copper Kite table."""

    client: str = Field(default="Mira Sol / Cobalt Finch team", description="Client and team.")
    opens_at: str = Field(default="2026-07-20T14:00:00Z", description="Session open instant.")
    closes_at: str = Field(default="2026-07-20T14:30:00Z", description="Session close instant.")


class SwitchState(BaseModel):
    """The three linked switches; S1/S2 gate quadrants and S3 sets rotation direction."""

    S1: SwitchValue = Field(default="ON", description="Enables NW and SW rotations.")
    S2: SwitchValue = Field(default="OFF", description="Enables NE and SE rotations.")
    S3: SwitchValue = Field(default="ON", description="Direction at the moment of rotation: ON=CW, OFF=CCW.")


class TokenPlacement(BaseModel):
    """One token and the cell it currently occupies."""

    token: Literal["SUN", "MOON"] = Field(description="Token identity.")
    cell: Cell = Field(description="Board cell, A1..D4.")


class BoardState(BaseModel):
    """JSON-roundtrippable Kite-2 board state; rotation direction is never stored."""

    tokens: List[TokenPlacement] = Field(
        default_factory=lambda: [
            TokenPlacement(token="SUN", cell="A1"),
            TokenPlacement(token="MOON", cell="D4"),
        ],
        min_length=2,
        max_length=2,
        description="Ordered tokens: exactly one SUN and one MOON.",
    )
    switches: SwitchState = Field(default_factory=SwitchState, description="Switch states S1, S2, S3.")
    energy_used: int = Field(default=0, ge=0, le=ENERGY_BUDGET, description="Energy action points spent, 0..6.")

    @model_validator(mode="after")
    def _check_tokens(self) -> "BoardState":
        names = sorted(token.token for token in self.tokens)
        if names != ["MOON", "SUN"]:
            raise ValueError("tokens must contain exactly one SUN and one MOON")
        cells = [token.cell for token in self.tokens]
        if len(set(cells)) != len(cells):
            raise ValueError("tokens must occupy distinct cells")
        return self


class MoveAction(BaseModel):
    """Exactly one Kite-2 action: a switch toggle or a bounded quadrant rotation."""

    kind: ActionKind = Field(description="TOGGLE_SWITCH or ROTATE_QUADRANT.")
    switch: Optional[SwitchLabel] = Field(default=None, description="Switch to flip; set only for TOGGLE_SWITCH.")
    quadrant: Optional[QuadrantLabel] = Field(default=None, description="Quadrant to rotate; set only for ROTATE_QUADRANT.")

    @model_validator(mode="after")
    def _check_shape(self) -> "MoveAction":
        if self.kind == "TOGGLE_SWITCH":
            if self.switch is None or self.quadrant is not None:
                raise ValueError("TOGGLE_SWITCH requires exactly switch and no quadrant")
        else:
            if self.quadrant is None or self.switch is not None:
                raise ValueError("ROTATE_QUADRANT requires exactly quadrant and no switch")
        return self

    def public(self) -> Dict[str, str]:
        """Return only the members that belong to this action kind."""
        if self.kind == "TOGGLE_SWITCH":
            return {"kind": "TOGGLE_SWITCH", "switch": str(self.switch)}
        return {"kind": "ROTATE_QUADRANT", "quadrant": str(self.quadrant)}


class CommittedMove(BaseModel):
    """Immutable record of one successful action."""

    move_index: int = Field(ge=1, description="1-based order within the run.")
    revision_before: int = Field(description="Live revision before the action.")
    revision_after: int = Field(description="revision_before + 1.")
    action: MoveAction = Field(description="The single committed action.")
    direction_applied: Optional[DirectionLabel] = Field(
        default=None, description="CW or CCW for a rotation sampled from pre-action S3; null for a toggle."
    )
    energy_used_after: int = Field(ge=1, le=ENERGY_BUDGET, description="Energy used after this move.")
    state_fingerprint_after: str = Field(description="SHA-256 of canonical JSON of the post-move state.")
    committed_at: str = Field(description="Engine current_time when the move was committed.")

    @model_validator(mode="after")
    def _check_direction(self) -> "CommittedMove":
        if self.action.kind == "TOGGLE_SWITCH":
            if self.direction_applied is not None:
                raise ValueError("direction_applied must be null for TOGGLE_SWITCH")
        elif self.direction_applied not in ("CW", "CCW"):
            raise ValueError("direction_applied must be CW or CCW for ROTATE_QUADRANT")
        return self


class DirectionRule(BaseModel):
    """Direction rule reference: S3 selects the rotation direction."""

    switch: Literal["S3"] = Field(default="S3", description="Switch that sets direction.")
    on: Literal["CW"] = Field(default="CW", description="Direction when the switch is ON.")
    off: Literal["CCW"] = Field(default="CCW", description="Direction when the switch is OFF.")


class Gating(BaseModel):
    """Quadrant to enabling-switch map, evaluated on the pre-action switch state."""

    NW: Literal["S1"] = Field(default="S1", description="NW requires S1 ON.")
    SW: Literal["S1"] = Field(default="S1", description="SW requires S1 ON.")
    NE: Literal["S2"] = Field(default="S2", description="NE requires S2 ON.")
    SE: Literal["S2"] = Field(default="S2", description="SE requires S2 ON.")


class Snapshot(BaseModel):
    """Immutable versioned board copy used as a transition basis."""

    snapshot_id: str = Field(description="copper-kite:Kite-2:r<revision>.")
    board_id: str = Field(description="Owner board identifier.")
    ruleset_id: str = Field(description="Ruleset identifier Kite-2.")
    ruleset_version: int = Field(description="Ruleset version 1.")
    revision: int = Field(description="Captured revision.")
    state: BoardState = Field(description="Deep copy of the board state at that revision.")
    state_fingerprint: str = Field(description="SHA-256 of canonical JSON of state.")
    energy_budget: int = Field(description="Copied energy budget.")
    direction_rule: DirectionRule = Field(description="S3 ON=CW, OFF=CCW.")
    gating: Gating = Field(description="Quadrant to enabling-switch map.")
    rule_card_version: str = Field(description="Rule reference version Kite-2/v1.")
    published_at: str = Field(description="Engine current_time when first retained.")


class GoalCheck(BaseModel):
    """Derived pass/fail evaluation for one ordered goal constraint."""

    check: CheckName = Field(description="Constraint name.")
    status: CheckStatus = Field(description="PASS or FAIL.")
    expected: Dict[str, Union[str, int]] = Field(description="Minimal expected values.")
    actual: Dict[str, Union[str, int]] = Field(description="Minimal observed values.")


def _state_payload(state: BoardState) -> Dict[str, Union[List[Dict[str, str]], Dict[str, str], int]]:
    order = {"SUN": 0, "MOON": 1}
    tokens = sorted(
        ({"token": token.token, "cell": token.cell} for token in state.tokens),
        key=lambda item: order[item["token"]],
    )
    return {
        "tokens": tokens,
        "switches": {
            "S1": state.switches.S1,
            "S2": state.switches.S2,
            "S3": state.switches.S3,
        },
        "energy_used": state.energy_used,
    }


def _state_fingerprint(state: BoardState) -> str:
    payload = _state_payload(state)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _rotate_cell(cell: str, quadrant: str, direction: str) -> str:
    cycle = CW_CYCLES[quadrant]
    index = cycle.index(cell)
    step = 1 if direction == "CW" else -1
    return cycle[(index + step) % 4]


def _apply_move(state: BoardState, action: MoveAction) -> BoardState:
    """Return a new state with exactly one Kite-2 effect applied and one energy point spent."""
    new_state = state.model_copy(deep=True)
    if action.kind == "TOGGLE_SWITCH":
        label = str(action.switch)
        current = getattr(new_state.switches, label)
        setattr(new_state.switches, label, "OFF" if current == "ON" else "ON")
    else:
        quadrant = str(action.quadrant)
        direction = "CW" if new_state.switches.S3 == "ON" else "CCW"
        for token in new_state.tokens:
            if CELL_TO_QUADRANT[token.cell] == quadrant:
                token.cell = _rotate_cell(token.cell, quadrant, direction)
    new_state.energy_used = new_state.energy_used + 1
    return new_state


def _opening_state() -> BoardState:
    return BoardState()


def _goal_checks(state: BoardState, energy_budget: int) -> List[GoalCheck]:
    """Evaluate the three ordered goal constraints for a state."""
    cells = {token.token: token.cell for token in state.tokens}
    sun = cells.get("SUN", "")
    moon = cells.get("MOON", "")
    placement_pass = sun == "B2" and moon == "C3"
    s1 = state.switches.S1
    s2 = state.switches.S2
    s3 = state.switches.S3
    pattern_pass = (s1 != s2) and s3 == "ON"
    budget_pass = state.energy_used <= energy_budget
    return [
        GoalCheck(
            check="TOKEN_PLACEMENT",
            status="PASS" if placement_pass else "FAIL",
            expected={"sun": "B2", "moon": "C3"},
            actual={"sun": sun, "moon": moon},
        ),
        GoalCheck(
            check="SWITCH_PATTERN",
            status="PASS" if pattern_pass else "FAIL",
            expected={"s1_s2": "opposite", "s3": "ON"},
            actual={"S1": s1, "S2": s2, "S3": s3},
        ),
        GoalCheck(
            check="ENERGY_BUDGET",
            status="PASS" if budget_pass else "FAIL",
            expected={"max_energy": energy_budget},
            actual={"energy_used": state.energy_used},
        ),
    ]


def _derive_status(state: BoardState, energy_budget: int) -> str:
    checks = _goal_checks(state, energy_budget)
    if all(check.status == "PASS" for check in checks):
        return "SOLVED"
    if state.energy_used >= energy_budget:
        return "BUDGET_EXHAUSTED"
    return "OPEN"


def _build_snapshot(revision: int, state: BoardState, published_at: str) -> Snapshot:
    return Snapshot(
        snapshot_id=f"{BOARD_ID}:{RULESET_ID}:r{revision}",
        board_id=BOARD_ID,
        ruleset_id=RULESET_ID,
        ruleset_version=RULESET_VERSION,
        revision=revision,
        state=state.model_copy(deep=True),
        state_fingerprint=_state_fingerprint(state),
        energy_budget=ENERGY_BUDGET,
        direction_rule=DirectionRule(),
        gating=Gating(),
        rule_card_version=RULE_CARD_VERSION,
        published_at=published_at,
    )


def _opening_snapshots() -> Dict[str, Snapshot]:
    snapshot = _build_snapshot(OPENING_REVISION, _opening_state(), OPENING_TIME)
    return {snapshot.snapshot_id: snapshot}


class Board(BaseModel):
    """Canonical live Copper Kite episode."""

    board_id: str = Field(default=BOARD_ID, description="Fixed identifier copper-kite.")
    display_name: str = Field(default="Copper Kite", description="Display name.")
    ruleset_id: str = Field(default=RULESET_ID, description="Authored ruleset Kite-2.")
    ruleset_version: int = Field(default=RULESET_VERSION, description="Ruleset version 1.")
    place: str = Field(default="PuzzleArena's Copper Kite table", description="Table name.")
    session: Session = Field(default_factory=Session, description="Displayed session window.")
    energy_budget: int = Field(default=ENERGY_BUDGET, description="Maximum energy action points.")
    revision: int = Field(default=OPENING_REVISION, description="Starts at 7; +1 per committed move only.")
    state: BoardState = Field(default_factory=BoardState, description="Live Kite-2 board state.")
    status: BoardStatus = Field(default="OPEN", description="OPEN, SOLVED or BUDGET_EXHAUSTED.")
    moves: List[CommittedMove] = Field(default_factory=list, description="Append-only committed history.")


class RuleCard(BaseModel):
    """Static authored Kite-2 reference."""

    ruleset_id: Literal["Kite-2"] = Field(default="Kite-2", description="Kite-2.")
    ruleset_version: int = Field(default=RULESET_VERSION, description="1.")
    board_size: Dict[str, int] = Field(default_factory=lambda: {"rows": 4, "columns": 4})
    quadrant_cells: Dict[str, List[str]] = Field(default_factory=lambda: {k: list(v) for k, v in QUADRANT_CELLS.items()})
    rotation_cycles_cw: Dict[str, List[str]] = Field(default_factory=lambda: {k: list(v) for k, v in CW_CYCLES.items()})
    action_costs: Dict[str, int] = Field(default_factory=lambda: {"TOGGLE_SWITCH": 1, "ROTATE_QUADRANT": 1})
    gating: Dict[str, str] = Field(default_factory=lambda: dict(GATING_MAP))
    direction_rule: DirectionRule = Field(default_factory=DirectionRule)
    socket_map: Dict[str, str] = Field(default_factory=lambda: dict(SOCKET_MAP))
    goal_checks: List[str] = Field(default_factory=lambda: ["TOKEN_PLACEMENT", "SWITCH_PATTERN", "ENERGY_BUDGET"])
    goal_predicate: Dict[str, Dict[str, Union[str, int]]] = Field(
        default_factory=lambda: {
            "TOKEN_PLACEMENT": {"sun": "B2", "moon": "C3"},
            "SWITCH_PATTERN": {"s1_s2": "opposite", "s3": "ON"},
            "ENERGY_BUDGET": {"max_energy": ENERGY_BUDGET},
        }
    )
    refusal_precedence: List[str] = Field(
        default_factory=lambda: [
            "UNKNOWN_BOARD",
            "RULESET_MISMATCH",
            "INVALID_REQUEST",
            "INVALID_ACTION",
            "STALE_REVISION",
            "BOARD_SOLVED",
            "ENERGY_BUDGET_EXHAUSTED",
            "ROTATION_DISABLED",
            "NO_EFFECT",
        ]
    )
    terminal_rules: str = Field(
        default=(
            "SOLVED is sticky when all goal checks pass; BUDGET_EXHAUSTED is sticky when energy_used "
            "reaches 6 without all checks passing; terminal boards refuse commits but remain readable."
        )
    )
    score_formula: str = Field(default="100 * count(PASS goal_checks) - energy_used")
    state_fingerprint_rule: str = Field(
        default=(
            "Lowercase SHA-256 hex of canonical JSON for {tokens, switches, energy_used}, sorted object "
            "keys, no insignificant whitespace, tokens ordered SUN then MOON."
        )
    )


KITE2_RULE_CARD = RuleCard()


class PuzzleState(BaseModel):
    """Complete engine state: clock, canonical board and retained snapshots."""

    current_time: str = Field(default=OPENING_TIME, description="Engine clock, ISO-8601 UTC.")
    board: Board = Field(default_factory=Board, description="Canonical live Copper Kite board.")
    snapshots: Dict[str, Snapshot] = Field(default_factory=_opening_snapshots, description="Retained immutable snapshots keyed by snapshot_id.")


AUTHORING_POLICY = {
    "seed": ["/board/state", "/board/status"],
    "advance": [],
    "protected": [
        "/board/board_id",
        "/board/display_name",
        "/board/ruleset_id",
        "/board/ruleset_version",
        "/board/place",
        "/board/session",
        "/board/energy_budget",
        "/board/revision",
        "/board/moves",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate Seed/Advance edits against the Kite-2 domain invariants."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance'")
    before_board = before.get("board") or {}
    after_board = after.get("board") or {}
    for field in (
        "board_id",
        "display_name",
        "ruleset_id",
        "ruleset_version",
        "place",
        "session",
        "energy_budget",
        "revision",
    ):
        if before_board.get(field) != after_board.get(field):
            raise ValueError(
                f"/board/{field} is fixed for the Copper Kite session "
                f"(was {before_board.get(field)!r}, would become {after_board.get(field)!r})"
            )
    before_moves = before_board.get("moves") or []
    after_moves = after_board.get("moves") or []
    if after_moves != before_moves:
        raise ValueError(
            f"/board/moves is append-only committed history ({len(before_moves)} committed move(s) present); "
            "author moves only through commit_action"
        )
    revision = after_board.get("revision")
    if not isinstance(revision, int) or revision != OPENING_REVISION + len(after_moves):
        raise ValueError(
            f"/board/revision must equal {OPENING_REVISION} + {len(after_moves)} committed move(s), got {revision!r}"
        )
    state = after_board.get("state") or {}
    tokens = state.get("tokens") or []
    if not isinstance(tokens, list) or len(tokens) != 2:
        raise ValueError(f"/board/state/tokens must hold exactly the SUN and MOON tokens, got {len(tokens)}")
    names = sorted(str(token.get("token")) for token in tokens if isinstance(token, dict))
    if names != ["MOON", "SUN"]:
        raise ValueError(f"/board/state/tokens must be exactly one SUN and one MOON, got {names}")
    cells = [token.get("cell") for token in tokens if isinstance(token, dict)]
    if len(set(cells)) != len(cells):
        raise ValueError(f"/board/state/tokens must occupy distinct cells, got {cells}")
    for cell in cells:
        if cell not in CELL_TO_QUADRANT:
            raise ValueError(f"/board/state/tokens cell {cell!r} must be one of A1..D4")
    energy = state.get("energy_used")
    if energy != len(after_moves):
        raise ValueError(
            f"/board/state/energy_used must equal the {len(after_moves)} committed move(s), got {energy!r}; "
            "energy is charged only by commit_action"
        )
    try:
        board_state = BoardState(**state)
    except Exception as exc:  # noqa: BLE001 - surfaced as an authoring error
        raise ValueError(f"/board/state is not a valid Kite-2 board state: {exc}")
    budget = after_board.get("energy_budget", ENERGY_BUDGET)
    expected_status = _derive_status(board_state, budget)
    if after_board.get("status") != expected_status:
        raise ValueError(
            f"/board/status must be {expected_status} for this state, got {after_board.get('status')!r}"
        )
    before_snapshots = before.get("snapshots") or {}
    after_snapshots = after.get("snapshots") or {}
    for snapshot_id, snapshot in before_snapshots.items():
        if after_snapshots.get(snapshot_id) != snapshot:
            raise ValueError(f"/snapshots/{snapshot_id} is retained immutable evidence and cannot be changed or removed")
    for snapshot_id, snapshot in after_snapshots.items():
        if not isinstance(snapshot, dict):
            raise ValueError(f"/snapshots/{snapshot_id} must be a snapshot object")
        snap_revision = snapshot.get("revision")
        if snapshot.get("snapshot_id") != f"{BOARD_ID}:{RULESET_ID}:r{snap_revision}":
            raise ValueError(
                f"/snapshots/{snapshot_id}/snapshot_id must be '{BOARD_ID}:{RULESET_ID}:r{snap_revision}', "
                f"got {snapshot.get('snapshot_id')!r}"
            )
        if not isinstance(snap_revision, int) or not (OPENING_REVISION <= snap_revision <= revision):
            raise ValueError(
                f"/snapshots/{snapshot_id}/revision must be between {OPENING_REVISION} and {revision}, "
                f"got {snap_revision!r}"
            )
        try:
            snap_state = BoardState(**(snapshot.get("state") or {}))
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"/snapshots/{snapshot_id}/state is not a valid board state: {exc}")
        if snapshot.get("state_fingerprint") != _state_fingerprint(snap_state):
            raise ValueError(
                f"/snapshots/{snapshot_id}/state_fingerprint does not match its state; fingerprints are derived, not authored"
            )


class PuzzleTurnEngine:
    """Arena Host console for the Copper Kite Kite-2 board."""

    def __init__(self, config: dict):
        self.config = PuzzleState(**config)

    # ------------------------------------------------------------------ helpers

    def _error(self, code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    def _serialize_move(self, move: CommittedMove) -> dict:
        return {
            "move_index": move.move_index,
            "revision_before": move.revision_before,
            "revision_after": move.revision_after,
            "action": move.action.public(),
            "direction_applied": move.direction_applied,
            "energy_used_after": move.energy_used_after,
            "state_fingerprint_after": move.state_fingerprint_after,
            "committed_at": move.committed_at,
        }

    def _board_view(self) -> dict:
        board = self.config.board
        checks = _goal_checks(board.state, board.energy_budget)
        last = board.moves[-1] if board.moves else None
        return {
            "board_id": board.board_id,
            "display_name": board.display_name,
            "ruleset_id": board.ruleset_id,
            "ruleset_version": board.ruleset_version,
            "place": board.place,
            "session": board.session.model_dump(),
            "energy_budget": board.energy_budget,
            "revision": board.revision,
            "expected_revision": board.revision,
            "status": board.status,
            "state": board.state.model_dump(),
            "goal_checks": [check.model_dump() for check in checks],
            "last_move": None
            if last is None
            else {
                "move_index": last.move_index,
                "action": last.action.public(),
                "direction_applied": last.direction_applied,
                "revision_after": last.revision_after,
                "energy_used_after": last.energy_used_after,
            },
        }

    def _snapshot_view(self, snapshot: Snapshot) -> dict:
        return {
            "snapshot_id": snapshot.snapshot_id,
            "board_id": snapshot.board_id,
            "ruleset_id": snapshot.ruleset_id,
            "ruleset_version": snapshot.ruleset_version,
            "revision": snapshot.revision,
            "state": snapshot.state.model_dump(),
            "state_fingerprint": snapshot.state_fingerprint,
            "energy_budget": snapshot.energy_budget,
            "direction_rule": snapshot.direction_rule.model_dump(),
            "gating": snapshot.gating.model_dump(),
            "rule_card_version": snapshot.rule_card_version,
            "published_at": snapshot.published_at,
            "is_current": snapshot.revision == self.config.board.revision,
        }

    def _opening_basis(self) -> BoardState:
        retained = self.config.snapshots.get(f"{BOARD_ID}:{RULESET_ID}:r{OPENING_REVISION}")
        if retained is not None:
            return retained.state.model_copy(deep=True)
        return _opening_state()

    def _reconstruct_state(self, target_revision: int) -> BoardState:
        state = self._opening_basis()
        for move in self.config.board.moves[: max(0, target_revision - OPENING_REVISION)]:
            state = _apply_move(state, move.action)
        return state

    def _parse_action(self, action: Dict[str, str]):
        if not isinstance(action, dict):
            return None, self._error(
                "INVALID_REQUEST", "action must be a single object of string members", "action"
            )
        allowed = {"kind", "switch", "quadrant"}
        extra = sorted(key for key in action.keys() if key not in allowed)
        if extra:
            return None, self._error(
                "INVALID_REQUEST",
                f"action accepts only kind, switch and quadrant; batch, preview, score and final-state "
                f"fields are not accepted (got {extra})",
                "action",
            )
        if not all(isinstance(value, str) for value in action.values()):
            return None, self._error("INVALID_REQUEST", "action member values must be strings", "action")
        if "kind" not in action:
            return None, self._error("INVALID_REQUEST", "action.kind is required", "action")
        kind = action["kind"]
        if kind not in ("TOGGLE_SWITCH", "ROTATE_QUADRANT"):
            return None, self._error(
                "INVALID_ACTION", "action.kind must be TOGGLE_SWITCH or ROTATE_QUADRANT", "action"
            )
        if kind == "TOGGLE_SWITCH":
            if "switch" not in action or "quadrant" in action:
                return None, self._error(
                    "INVALID_ACTION", "TOGGLE_SWITCH requires exactly switch and no quadrant", "action"
                )
            if action["switch"] not in ("S1", "S2", "S3"):
                return None, self._error("INVALID_ACTION", "action.switch must be S1, S2 or S3", "action")
            return MoveAction(kind="TOGGLE_SWITCH", switch=action["switch"]), None
        if "quadrant" not in action or "switch" in action:
            return None, self._error(
                "INVALID_ACTION", "ROTATE_QUADRANT requires exactly quadrant and no switch", "action"
            )
        if action["quadrant"] not in ("NW", "NE", "SW", "SE"):
            return None, self._error("INVALID_ACTION", "action.quadrant must be NW, NE, SW or SE", "action")
        return MoveAction(kind="ROTATE_QUADRANT", quadrant=action["quadrant"]), None

    # -------------------------------------------------------------------- tools

    @tool
    def read_board(self, board_id: str = "copper-kite") -> dict:
        """Read the canonical live Copper Kite board view.

        Args:
            board_id: Board identifier; only "copper-kite" is supported. Omit to read the single board.

        Returns:
            Dict with board and ruleset identity, session window, energy_budget, revision, the
            expected_revision a next commit must carry, status, state (tokens, switches, energy_used),
            the three ordered goal_checks and last_move (null before any commit). An unknown board_id
            returns an error envelope and changes nothing.
        """
        if board_id is None:
            board_id = BOARD_ID
        if not isinstance(board_id, str) or board_id != BOARD_ID:
            return self._error("UNKNOWN_BOARD", "board_id must be copper-kite", "board_id")
        return self._board_view()

    @tool
    def publish_snapshot(self, revision: Optional[int] = None) -> dict:
        """Publish or retrieve an immutable Kite-2 snapshot for one revision.

        Retains the snapshot on first request and returns the identical snapshot_id and
        state_fingerprint on later requests. Publishing never mutates the board, revision, energy,
        status or committed history and never reserves future commits.

        Args:
            revision: Revision to publish, from 7 through the live revision. Omit for the live revision.

        Returns:
            Dict with snapshot_id, board and ruleset identity, revision, state, state_fingerprint,
            energy_budget, direction_rule, gating, rule_card_version, published_at and a derived
            is_current flag. A revision outside 7..live revision returns an error envelope.
        """
        board = self.config.board
        if revision is None:
            revision = board.revision
        if isinstance(revision, bool) or not isinstance(revision, int):
            return self._error(
                "UNKNOWN_REVISION", "revision must be an integer revision number", "revision"
            )
        if revision < OPENING_REVISION or revision > board.revision:
            return self._error(
                "UNKNOWN_REVISION",
                f"revision must be between {OPENING_REVISION} and the live revision {board.revision}",
                "revision",
            )
        snapshot_id = f"{BOARD_ID}:{RULESET_ID}:r{revision}"
        retained = self.config.snapshots.get(snapshot_id)
        if retained is None:
            retained = _build_snapshot(revision, self._reconstruct_state(revision), self.config.current_time)
            self.config.snapshots[snapshot_id] = retained
        return self._snapshot_view(retained)

    @tool
    def commit_action(
        self,
        expected_revision: int,
        action: Dict[str, str],
        board_id: str = "copper-kite",
        ruleset_id: str = "Kite-2",
    ) -> dict:
        """Commit exactly one legal Kite-2 action under an expected revision.

        Rotations require the pre-action gating switch ON (NW and SW need S1, NE and SE need S2),
        a token in the quadrant, and take their direction from the pre-action S3 (ON=CW, OFF=CCW).
        Each committed action costs one energy point and advances the revision by exactly one.

        Args:
            expected_revision: Live revision the caller believes is current, 7 at open. A mismatch
                returns STALE_REVISION and commits nothing.
            action: Exactly one action object: {"kind": "TOGGLE_SWITCH", "switch": "S1"|"S2"|"S3"}
                flips that switch, or {"kind": "ROTATE_QUADRANT", "quadrant": "NW"|"NE"|"SW"|"SE"}
                rotates it 90 degrees. No batch, preview, score, target-state or final-state fields.
            board_id: Optional board identifier; only "copper-kite".
            ruleset_id: Optional ruleset identifier; only "Kite-2".

        Returns:
            {"move", "board"}: the committed move plus the updated board view (revision,
            expected_revision, status, state, goal_checks). A refusal returns {"error": {code, message}}
            naming the first failing check and leaves revision, energy, state and history unchanged.
        """
        board = self.config.board
        if board_id is None:
            board_id = BOARD_ID
        if ruleset_id is None:
            ruleset_id = RULESET_ID
        if not isinstance(board_id, str) or board_id != BOARD_ID:
            return self._error("UNKNOWN_BOARD", "board_id must be copper-kite", "board_id")
        if not isinstance(ruleset_id, str) or ruleset_id != RULESET_ID:
            return self._error("RULESET_MISMATCH", "ruleset_id must be Kite-2", "ruleset_id")
        parsed, refusal = self._parse_action(action)
        if refusal is not None:
            return refusal
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int):
            return self._error(
                "INVALID_REQUEST", "expected_revision must be an integer revision number", "expected_revision"
            )
        if expected_revision != board.revision:
            return self._error(
                "STALE_REVISION",
                f"expected_revision {expected_revision} does not match live revision {board.revision}; "
                "re-read the board and request a fresh snapshot before committing",
                "expected_revision",
            )
        if board.status == "SOLVED":
            return self._error(
                "BOARD_SOLVED", f"board is SOLVED at revision {board.revision}; no further commits", "status"
            )
        if board.status == "BUDGET_EXHAUSTED":
            return self._error(
                "ENERGY_BUDGET_EXHAUSTED",
                f"board exhausted its {board.energy_budget}-point budget at revision {board.revision}",
                "status",
            )
        if parsed.kind == "ROTATE_QUADRANT":
            quadrant = str(parsed.quadrant)
            required = GATING_MAP[quadrant]
            if getattr(board.state.switches, required) != "ON":
                return self._error(
                    "ROTATION_DISABLED",
                    f"quadrant {quadrant} requires {required} ON, but {required} is "
                    f"{getattr(board.state.switches, required)}",
                    "action",
                )
            if not any(CELL_TO_QUADRANT[token.cell] == quadrant for token in board.state.tokens):
                return self._error(
                    "NO_EFFECT",
                    f"quadrant {quadrant} contains no token, so the rotation would change nothing",
                    "action",
                )
        new_state = _apply_move(board.state, parsed)
        direction = None
        if parsed.kind == "ROTATE_QUADRANT":
            direction = "CW" if board.state.switches.S3 == "ON" else "CCW"
        move = CommittedMove(
            move_index=len(board.moves) + 1,
            revision_before=board.revision,
            revision_after=board.revision + 1,
            action=parsed,
            direction_applied=direction,
            energy_used_after=new_state.energy_used,
            state_fingerprint_after=_state_fingerprint(new_state),
            committed_at=self.config.current_time,
        )
        candidate = board.model_copy(deep=True)
        candidate.state = new_state
        candidate.revision = board.revision + 1
        candidate.status = _derive_status(new_state, board.energy_budget)
        candidate.moves = list(board.moves) + [move]
        candidate = Board(**candidate.model_dump())
        self.config.board = candidate
        return {"move": self._serialize_move(move), "board": self._board_view()}

    @tool
    def read_committed_record(self) -> dict:
        """Read the public committed run record used as the only replay evidence.

        Readable as a committed prefix during play and after terminal status. Every summary field is
        derived from the retained revision-7 snapshot plus the ordered committed moves; no bench
        preview, candidate label, claimed score or claimed final state is accepted or echoed.

        Returns:
            Dict with run_id, board and ruleset identity, initial_snapshot, ordered moves, final_state,
            final_revision, energy_used, ordered goal_checks, solved, status, score and
            record_fingerprint for the Replay Auditor to match and independently replay.
        """
        board = self.config.board
        basis = self.config.snapshots.get(f"{BOARD_ID}:{RULESET_ID}:r{OPENING_REVISION}")
        if basis is None:
            basis = _build_snapshot(OPENING_REVISION, _opening_state(), OPENING_TIME)
        state = basis.state.model_copy(deep=True)
        for move in board.moves:
            state = _apply_move(state, move.action)
        checks = _goal_checks(state, board.energy_budget)
        pass_count = sum(1 for check in checks if check.status == "PASS")
        solved = pass_count == len(checks)
        if solved:
            status = "SOLVED"
        elif state.energy_used >= board.energy_budget:
            status = "BUDGET_EXHAUSTED"
        else:
            status = "OPEN"
        record = {
            "run_id": RUN_ID,
            "client": CLIENT_NAME,
            "team": TEAM_NAME,
            "board_id": board.board_id,
            "board_display_name": board.display_name,
            "ruleset_id": board.ruleset_id,
            "ruleset_version": board.ruleset_version,
            "initial_snapshot": {
                "snapshot_id": basis.snapshot_id,
                "revision": basis.revision,
                "state": basis.state.model_dump(),
                "state_fingerprint": basis.state_fingerprint,
                "energy_budget": basis.energy_budget,
                "direction_rule": basis.direction_rule.model_dump(),
                "gating": basis.gating.model_dump(),
                "rule_card_version": basis.rule_card_version,
            },
            "moves": [self._serialize_move(move) for move in board.moves],
            "final_state": state.model_dump(),
            "final_revision": OPENING_REVISION + len(board.moves),
            "energy_used": state.energy_used,
            "goal_checks": [check.model_dump() for check in checks],
            "solved": solved,
            "status": status,
            "score": 100 * pass_count - state.energy_used,
        }
        canonical = json.dumps(record, sort_keys=True, separators=(",", ":"))
        record["record_fingerprint"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return record

    @tool
    def read_ruleset(self) -> dict:
        """Read the static Kite-2 rule card.

        Returns:
            Dict with ruleset_id, ruleset_version, board_size, quadrant_cells, rotation_cycles_cw,
            action_costs, gating, direction_rule, socket_map, goal_checks, goal_predicate,
            refusal_precedence, terminal_rules, score_formula and state_fingerprint_rule so the bench
            and replay members can apply identical transitions, refusals and scoring.
        """
        return KITE2_RULE_CARD.model_dump()


DATABASE_SCHEMA = [
    Session,
    SwitchState,
    TokenPlacement,
    BoardState,
    MoveAction,
    CommittedMove,
    DirectionRule,
    Gating,
    GoalCheck,
    Snapshot,
    Board,
    RuleCard,
    PuzzleState,
]

TOOL_CLASS = PuzzleTurnEngine

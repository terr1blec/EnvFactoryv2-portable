"""PuzzleArena - PuzzleReplayJudge.

The independent replay auditor for the Copper Kite Kite-2 episode. The judge
registers the Arena Host's committed run record verbatim, replays only the
opening snapshot plus the ordered committed moves under the published Kite-2
rule card, and issues a verified or rejected verdict. It never selects moves,
never previews branches and never writes to the live board.
"""

import hashlib
import json
from datetime import datetime
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    model_validator,
)

from src.utils.decorator import tool


KITE2 = "Kite-2"
COPPER_KITE = "Copper Kite"
COPPER_KITE_ID = "copper-kite"
CLIENT = "Mira Sol"
TEAM = "Cobalt Finch"
OPENING_FINGERPRINT = "b47462c82baa252bb9ba5ab2a355df94acca595cd6be134df4802de6665dc958"
PRECEDENCE = [
    "UNSUPPORTED_RULESET",
    "WRONG_CASE_IDENTITY",
    "WRONG_INITIAL_BASIS",
    "ALTERED_TRACE",
    "ILLEGAL_MOVE",
    "TOKEN_PLACEMENT",
    "SWITCH_PATTERN",
    "ENERGY_BUDGET",
]
QUADRANT_CELLS = {
    "NW": ["A1", "B1", "A2", "B2"],
    "NE": ["C1", "D1", "C2", "D2"],
    "SW": ["A3", "B3", "A4", "B4"],
    "SE": ["C3", "D3", "C4", "D4"],
}
ROTATION_CYCLES_CW = {
    "NW": ["A1", "B1", "B2", "A2"],
    "NE": ["C1", "D1", "D2", "C2"],
    "SW": ["A3", "B3", "B4", "A4"],
    "SE": ["C3", "D3", "D4", "C4"],
}

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

MovePayload = Dict[str, Union[str, int, bool, None, Dict[str, str]]]
SnapshotPayload = Dict[str, Union[str, int, Dict[str, str], Dict[str, List[str]]]]
StatePayload = Dict[str, Union[str, int, Dict[str, str]]]
CommittedRecordPayload = Dict[
    str,
    Union[
        str,
        int,
        float,
        bool,
        None,
        SnapshotPayload,
        StatePayload,
        List[MovePayload],
        List[Dict[str, str]],
        List[StatePayload],
    ],
]
EngineViewPayload = Dict[str, Union[str, int, Dict[str, str]]]


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class TokenCells(BaseModel):
    """Cell of each rotatable token; sockets are fixed board markings."""

    model_config = ConfigDict(extra="forbid")

    SUN: str = Field(description="Cell holding the Sun token, e.g. A1.")
    MOON: str = Field(description="Cell holding the Moon token, e.g. D4.")


class SwitchStates(BaseModel):
    """State of the three Kite-2 switches."""

    model_config = ConfigDict(extra="forbid")

    S1: Literal["ON", "OFF"] = Field(description="Gates NW and SW rotations.")
    S2: Literal["ON", "OFF"] = Field(description="Gates NE and SE rotations.")
    S3: Literal["ON", "OFF"] = Field(description="Sets rotation direction: ON=CW, OFF=CCW.")


class OpeningBasis(BaseModel):
    """The fixed revision-7 opening basis published with the Kite-2 card."""

    revision: StrictInt = 7
    board_size: str = "4x4"
    tokens: TokenCells = Field(default_factory=lambda: TokenCells(SUN="A1", MOON="D4"))
    switches: SwitchStates = Field(
        default_factory=lambda: SwitchStates(S1="ON", S2="OFF", S3="ON")
    )
    energy_used: StrictInt = 0
    energy_budget: StrictInt = 6
    state_fingerprint: str = OPENING_FINGERPRINT


class TokenPlacementGoal(BaseModel):
    """Sun and Moon sockets."""

    SUN: str = "B2"
    MOON: str = "C3"


class SwitchPatternGoal(BaseModel):
    """S1 and S2 must end opposite, and S3 must end ON."""

    S1_XOR_S2: bool = True
    S3: Literal["ON", "OFF"] = "ON"


class EnergyBudgetGoal(BaseModel):
    """Maximum energy points for one episode."""

    max_energy: StrictInt = 6


class GoalPredicate(BaseModel):
    """The three ordered Kite-2 goal checks."""

    TOKEN_PLACEMENT: TokenPlacementGoal = Field(default_factory=TokenPlacementGoal)
    SWITCH_PATTERN: SwitchPatternGoal = Field(default_factory=SwitchPatternGoal)
    ENERGY_BUDGET: EnergyBudgetGoal = Field(default_factory=EnergyBudgetGoal)


class RuleCardView(BaseModel):
    """Read-only projection of the engine-published Kite-2 rule card."""

    ruleset_id: str = KITE2
    ruleset_version: str = KITE2
    board_size: str = "4x4"
    quadrant_cells: Dict[str, List[str]] = Field(
        default_factory=lambda: {k: list(v) for k, v in QUADRANT_CELLS.items()}
    )
    rotation_cycles_cw: Dict[str, List[str]] = Field(
        default_factory=lambda: {k: list(v) for k, v in ROTATION_CYCLES_CW.items()}
    )
    rotation_degrees: StrictInt = 90
    action_costs: Dict[str, StrictInt] = Field(
        default_factory=lambda: {"TOGGLE_SWITCH": 1, "ROTATE_QUADRANT": 1}
    )
    gating: Dict[str, str] = Field(
        default_factory=lambda: {"NW": "S1", "SW": "S1", "NE": "S2", "SE": "S2"}
    )
    direction_rule: Dict[str, str] = Field(
        default_factory=lambda: {
            "source": "S3",
            "ON": "CW",
            "OFF": "CCW",
            "read_at": "moment_of_rotation",
        }
    )
    socket_map: Dict[str, str] = Field(
        default_factory=lambda: {"B2": "SUN", "C3": "MOON"}
    )
    goal_predicate: GoalPredicate = Field(default_factory=GoalPredicate)
    refusal_precedence: List[str] = Field(default_factory=lambda: list(PRECEDENCE))
    terminal_rules: Dict[str, str] = Field(
        default_factory=lambda: {
            "VERIFIED": "no reason 1-5 and all three goal checks PASS",
            "REJECTED": "any reason present",
            "primary_reason": "first applicable code in refusal_precedence, or SOLVED_WITHIN_BUDGET",
        }
    )
    score_formula: str = "100 * count(PASS goal_checks) - energy_used"
    state_fingerprint_rule: str = (
        "Lowercase SHA-256 hex of canonical JSON for {tokens, switches, energy_used}, "
        "sorted object keys, no insignificant whitespace, tokens ordered SUN then MOON."
    )
    no_effect_action_rule: str = (
        "A ROTATE_QUADRANT that would leave all token cells unchanged is "
        "ILLEGAL_MOVE with NO_EFFECT_ACTION."
    )
    opening_basis: OpeningBasis = Field(default_factory=OpeningBasis)


class InitialSnapshot(BaseModel):
    """The replay basis embedded in a registered case."""

    model_config = ConfigDict(extra="forbid")

    revision: StrictInt = Field(description="Board revision; the opening basis is 7.")
    board_size: str = Field(description="Board dimensions; the opening basis is 4x4.")
    quadrant_cells: Dict[str, List[str]] = Field(
        description="Quadrant-to-cell mapping as published in the rule card."
    )
    tokens: TokenCells
    switches: SwitchStates
    energy_used: StrictInt = Field(ge=0)
    energy_budget: StrictInt = Field(ge=0)
    state_fingerprint: str


class ReplayAction(BaseModel):
    """One action; a direction key is never part of an action."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["TOGGLE_SWITCH", "ROTATE_QUADRANT"]
    switch: Optional[Literal["S1", "S2", "S3"]] = None
    quadrant: Optional[Literal["NW", "NE", "SW", "SE"]] = None

    @model_validator(mode="after")
    def _exactly_one_target(self) -> "ReplayAction":
        if self.kind == "TOGGLE_SWITCH":
            if self.switch is None or self.quadrant is not None:
                raise ValueError(
                    "TOGGLE_SWITCH requires exactly one 'switch' and no 'quadrant'"
                )
        else:
            if self.quadrant is None or self.switch is not None:
                raise ValueError(
                    "ROTATE_QUADRANT requires exactly one 'quadrant' and no 'switch'"
                )
        return self


class ReplayMove(BaseModel):
    """One ordered committed move as submitted."""

    model_config = ConfigDict(extra="forbid")

    move_index: StrictInt = Field(ge=1, description="Contiguous 1..n order.")
    revision_before: StrictInt
    revision_after: StrictInt
    action: ReplayAction
    direction_applied: Optional[Literal["CW", "CCW"]] = Field(
        description="Engine observation: null for a toggle, CW or CCW for a rotation."
    )
    energy_used_after: StrictInt = Field(ge=0)
    state_fingerprint_after: str
    committed_at: str = Field(description="ISO-8601 time the engine committed the move.")


class ClaimedFinalState(BaseModel):
    """Engine-claimed final tokens, switches and energy (never evidence)."""

    model_config = ConfigDict(extra="forbid")

    tokens: TokenCells
    switches: SwitchStates
    energy_used: StrictInt = Field(ge=0)


class GoalCheckClaim(BaseModel):
    """One engine-claimed goal check status."""

    model_config = ConfigDict(extra="forbid")

    check: Literal["TOKEN_PLACEMENT", "SWITCH_PATTERN", "ENERGY_BUDGET"]
    status: Literal["PASS", "FAIL"]


class ReplayCase(BaseModel):
    """The immutable registered submission a verdict is about."""

    model_config = ConfigDict(extra="forbid")

    case_id: str
    run_id: str
    client: str
    team: str
    board_id: str
    board_display_name: str
    ruleset_id: str
    ruleset_version: str
    initial_snapshot: InitialSnapshot
    moves: List[ReplayMove]
    claimed_final_state: ClaimedFinalState
    claimed_final_revision: StrictInt
    claimed_energy_used: StrictInt
    claimed_goal_checks: List[GoalCheckClaim]
    claimed_solved: StrictBool
    claimed_score: Union[StrictInt, StrictFloat]
    record_fingerprint: str
    submitted_at: str
    registered_at: str
    supersedes_case_id: Optional[str] = None


class FinalState(BaseModel):
    """Judge-recomputed final board state."""

    tokens: TokenCells
    switches: SwitchStates
    energy_used: StrictInt
    energy_budget: StrictInt
    final_revision: StrictInt


class GoalCheckResult(BaseModel):
    """One recomputed goal check with expected and actual values."""

    check: Literal["TOKEN_PLACEMENT", "SWITCH_PATTERN", "ENERGY_BUDGET"]
    status: Literal["PASS", "FAIL"]
    expected: Dict[str, Union[bool, int, str]]
    actual: Dict[str, Union[bool, int, str]]


class ReplayVerdict(BaseModel):
    """The judge's own recomputed result for one case."""

    verdict_id: str
    case_id: str
    run_id: str
    outcome: Literal["VERIFIED", "REJECTED"]
    primary_reason: str
    reasons: List[str]
    replayed_move_count: StrictInt
    recomputed_final_state: FinalState
    recomputed_energy_used: StrictInt
    recomputed_score: StrictInt
    checks: List[GoalCheckResult]
    claim_comparison: Dict[str, Literal["MATCH", "MISMATCH"]]
    judged_at: str
    verdict_status: Literal["ACTIVE", "SUPERSEDED"]
    rule_card_version: str


class MainModel(BaseModel):
    """Complete judge state: the published rule card plus cases and verdicts."""

    current_time: str = "2026-07-20T14:00:00+00:00"
    rule_card: RuleCardView = Field(default_factory=RuleCardView)
    replay_cases: Dict[str, ReplayCase] = Field(default_factory=dict)
    verdicts: Dict[str, ReplayVerdict] = Field(default_factory=dict)
    case_seq: StrictInt = 0
    verdict_seq: StrictInt = 0


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/current_time",
        "/rule_card",
        "/replay_cases",
        "/verdicts",
        "/case_seq",
        "/verdict_seq",
    ],
    "collections": {
        "/replay_cases": {
            "key": "case_id",
            "counter": "/case_seq",
            "counter_prefix": "RC-",
        },
        "/verdicts": {
            "key": "verdict_id",
            "counter": "/verdict_seq",
            "counter_prefix": "RV-",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits: the card is read-only, cases
    are immutable, supersession is linear and same-run, verdicts point at cases."""
    if before.get("rule_card") != after.get("rule_card"):
        raise ValueError(
            "rule_card: the published Kite-2 rule card is read-only reference data "
            "and cannot be edited by Seed or Advance."
        )
    before_cases = before.get("replay_cases") or {}
    after_cases = after.get("replay_cases") or {}
    after_verdicts = after.get("verdicts") or {}
    successors: Dict[str, str] = {}
    for case_id in sorted(after_cases):
        case = after_cases[case_id]
        previous = before_cases.get(case_id)
        if previous is not None and previous != case:
            raise ValueError(
                f"replay_cases.{case_id}: a registered replay case is immutable; "
                f"register a new case naming supersedes_case_id={case_id!r} instead of editing it."
            )
        parent = case.get("supersedes_case_id")
        if parent is None:
            continue
        if parent not in after_cases:
            raise ValueError(
                f"replay_cases.{case_id}.supersedes_case_id: case {parent!r} does not exist; "
                "it must name a registered case with the same run_id."
            )
        parent_run = after_cases[parent].get("run_id")
        if parent_run != case.get("run_id"):
            raise ValueError(
                f"replay_cases.{case_id}.supersedes_case_id: case {parent!r} has run_id "
                f"{parent_run!r}; a correction must name a case with run_id {case.get('run_id')!r}."
            )
        if parent in successors:
            raise ValueError(
                f"replay_cases.{parent}.supersedes_case_id: case {parent!r} is already "
                f"superseded by {successors[parent]!r}; at most one successor may correct a case."
            )
        successors[parent] = case_id
    for verdict_id in sorted(after_verdicts):
        verdict = after_verdicts[verdict_id]
        case_id = verdict.get("case_id")
        if case_id not in after_cases:
            raise ValueError(
                f"verdicts.{verdict_id}.case_id: case {case_id!r} does not exist; a verdict "
                "must reference a registered replay case."
            )
        if after_cases[case_id].get("run_id") != verdict.get("run_id"):
            raise ValueError(
                f"verdicts.{verdict_id}.run_id: {verdict.get('run_id')!r} does not match "
                f"run_id {after_cases[case_id].get('run_id')!r} of case {case_id!r}."
            )
    for case_id in sorted(before_cases):
        if case_id not in after_cases:
            raise ValueError(
                f"replay_cases.{case_id}: registered replay cases cannot be deleted by Seed or Advance."
            )


# ---------------------------------------------------------------------------
# Pure Kite-2 replay helpers
# ---------------------------------------------------------------------------


def _refusal(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _describe(exc: Exception) -> str:
    try:
        errors = exc.errors()  # type: ignore[attr-defined]
    except Exception:
        return str(exc)
    if not errors:
        return str(exc)
    first = errors[0]
    location = ".".join(str(part) for part in first.get("loc", ()))
    message = str(first.get("msg", "invalid value"))
    return f"{location}: {message}" if location else message


def _parse_iso_datetime(value: str) -> Optional[datetime]:
    """Strictly parse an ISO-8601 date-time; impossible calendar dates return None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _fingerprint(
    tokens: Dict[str, str], switches: Dict[str, str], energy_used: int, revision: int
) -> str:
    payload = {
        "tokens": [
            {"token": "SUN", "cell": tokens["SUN"]},
            {"token": "MOON", "cell": tokens["MOON"]},
        ],
        "switches": {
            "S1": switches["S1"],
            "S2": switches["S2"],
            "S3": switches["S3"],
        },
        "energy_used": energy_used,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _tokens_to_dict(value: object) -> Optional[Dict[str, str]]:
    if isinstance(value, dict):
        if set(value.keys()) == {"SUN", "MOON"} and all(
            isinstance(value[key], str) for key in ("SUN", "MOON")
        ):
            return {"SUN": value["SUN"], "MOON": value["MOON"]}
        return None
    if isinstance(value, list):
        tokens: Dict[str, str] = {}
        for item in value:
            if (
                isinstance(item, dict)
                and item.get("token") in ("SUN", "MOON")
                and isinstance(item.get("cell"), str)
            ):
                tokens[item["token"]] = item["cell"]
        if set(tokens.keys()) == {"SUN", "MOON"}:
            return tokens
    return None


def _normalize_committed_record(
    record: Dict[str, object], card: RuleCardView
) -> Dict[str, object]:
    """Accept the engine's public committed record or the judge envelope."""
    normalized = dict(record)
    if normalized.get("board_id") == COPPER_KITE:
        normalized["board_id"] = COPPER_KITE_ID
    if normalized.get("ruleset_version") in (1, "1", "Kite-2/v1"):
        normalized["ruleset_version"] = card.ruleset_version

    final_state = normalized.get("final_state")
    if "claimed_final_state" not in normalized and isinstance(final_state, dict):
        tokens = _tokens_to_dict(final_state.get("tokens"))
        if tokens is not None:
            normalized["claimed_final_state"] = {
                "tokens": tokens,
                "switches": final_state.get("switches"),
                "energy_used": final_state.get("energy_used"),
            }
    if "claimed_final_revision" not in normalized and "final_revision" in normalized:
        normalized["claimed_final_revision"] = normalized["final_revision"]
    if "claimed_energy_used" not in normalized and "energy_used" in normalized:
        normalized["claimed_energy_used"] = normalized["energy_used"]
    goal_checks = normalized.get("goal_checks")
    if "claimed_goal_checks" not in normalized and isinstance(goal_checks, list):
        normalized["claimed_goal_checks"] = [
            {"check": check.get("check"), "status": check.get("status")}
            for check in goal_checks
            if isinstance(check, dict)
        ]
    if "claimed_solved" not in normalized and "solved" in normalized:
        normalized["claimed_solved"] = normalized["solved"]
    if "claimed_score" not in normalized and "score" in normalized:
        normalized["claimed_score"] = normalized["score"]

    snapshot = normalized.get("initial_snapshot")
    if isinstance(snapshot, dict) and isinstance(snapshot.get("state"), dict):
        state = snapshot["state"]
        tokens = _tokens_to_dict(state.get("tokens"))
        normalized["initial_snapshot"] = {
            "revision": snapshot.get("revision"),
            "board_size": card.board_size,
            "quadrant_cells": {
                name: list(cells) for name, cells in card.quadrant_cells.items()
            },
            "tokens": tokens,
            "switches": state.get("switches"),
            "energy_used": state.get("energy_used"),
            "energy_budget": snapshot.get("energy_budget"),
            "state_fingerprint": snapshot.get("state_fingerprint"),
        }
    return normalized


def _same_quadrant_cells(supplied: Dict[str, List[str]], published: Dict[str, List[str]]) -> bool:
    if set(supplied.keys()) != set(published.keys()):
        return False
    for name in sorted(published):
        if sorted(supplied[name]) != sorted(published[name]):
            return False
    return True


def _resolve_rotation(
    cell: str, quadrant: str, direction: str, cycles: Dict[str, List[str]]
) -> Optional[str]:
    cycle = cycles.get(quadrant, [])
    if cell not in cycle:
        return None
    position = cycle.index(cell)
    if direction == "CW":
        return cycle[(position + 1) % len(cycle)]
    return cycle[(position - 1) % len(cycle)]


def _claims_match_checks(claimed: List[GoalCheckClaim], checks: List[dict]) -> bool:
    if len(claimed) != len(checks):
        return False
    for claim, actual in zip(claimed, checks):
        if claim.check != actual["check"] or claim.status != actual["status"]:
            return False
    return True


def _compute_verdict_payload(case: ReplayCase, card: RuleCardView) -> dict:
    """Replay only initial_snapshot + moves under the Kite-2 card."""
    snap = case.initial_snapshot
    tokens = {"SUN": snap.tokens.SUN, "MOON": snap.tokens.MOON}
    switches = {"S1": snap.switches.S1, "S2": snap.switches.S2, "S3": snap.switches.S3}
    energy_used = snap.energy_used
    revision = snap.revision
    cycles = {name: list(cells) for name, cells in card.rotation_cycles_cw.items()}
    gating = dict(card.gating)
    budget = card.goal_predicate.ENERGY_BUDGET.max_energy

    integrity: List[str] = []

    ruleset_supported = case.ruleset_version == card.ruleset_version
    if not ruleset_supported:
        integrity.append("UNSUPPORTED_RULESET")

    if (
        case.client != CLIENT
        or case.team != TEAM
        or case.board_id != COPPER_KITE_ID
        or case.board_display_name != COPPER_KITE
        or case.ruleset_id != card.ruleset_id
    ):
        integrity.append("WRONG_CASE_IDENTITY")

    basis = card.opening_basis
    basis_ok = (
        snap.revision == basis.revision
        and snap.board_size == basis.board_size
        and _same_quadrant_cells(snap.quadrant_cells, card.quadrant_cells)
        and snap.tokens.SUN == basis.tokens.SUN
        and snap.tokens.MOON == basis.tokens.MOON
        and snap.switches.S1 == basis.switches.S1
        and snap.switches.S2 == basis.switches.S2
        and snap.switches.S3 == basis.switches.S3
        and snap.energy_used == basis.energy_used
        and snap.energy_budget == basis.energy_budget
        and snap.state_fingerprint == basis.state_fingerprint
    )
    if not basis_ok:
        integrity.append("WRONG_INITIAL_BASIS")

    applied = 0
    stopped = False
    direction_observation = "MATCH"
    energy_observation = "MATCH"
    fingerprint_observation = "MATCH"

    if ruleset_supported:
        for move in case.moves:
            action = move.action
            if action.kind not in ("TOGGLE_SWITCH", "ROTATE_QUADRANT"):
                integrity.append("ILLEGAL_MOVE")
                stopped = True
                break
            if move.revision_before != revision or move.revision_after != revision + 1:
                integrity.append("ALTERED_TRACE")
                stopped = True
                break
            if energy_used + 1 > budget:
                integrity.append("ILLEGAL_MOVE")
                stopped = True
                break
            derived_direction: Optional[str] = None
            if action.kind == "ROTATE_QUADRANT":
                quadrant = action.quadrant or ""
                gate = gating.get(quadrant, "")
                if switches.get(gate) != "ON":
                    integrity.append("ILLEGAL_MOVE")
                    stopped = True
                    break
                direction = "CW" if switches["S3"] == "ON" else "CCW"
                rotated: Dict[str, str] = {}
                changed = False
                for name in ("SUN", "MOON"):
                    destination = _resolve_rotation(tokens[name], quadrant, direction, cycles)
                    if destination is None:
                        rotated[name] = tokens[name]
                    else:
                        rotated[name] = destination
                        if destination != tokens[name]:
                            changed = True
                if not changed:
                    integrity.append("ILLEGAL_MOVE")
                    stopped = True
                    break
                tokens = rotated
                derived_direction = direction
            else:
                label = action.switch or ""
                switches[label] = "OFF" if switches[label] == "ON" else "ON"
            energy_used += 1
            revision += 1
            applied += 1
            if move.direction_applied != derived_direction:
                integrity.append("ALTERED_TRACE")
                direction_observation = "MISMATCH"
            if move.energy_used_after != energy_used:
                integrity.append("ALTERED_TRACE")
                energy_observation = "MISMATCH"
            if move.state_fingerprint_after != _fingerprint(
                tokens, switches, energy_used, revision
            ):
                integrity.append("ALTERED_TRACE")
                fingerprint_observation = "MISMATCH"

    sun_socket = card.goal_predicate.TOKEN_PLACEMENT.SUN
    moon_socket = card.goal_predicate.TOKEN_PLACEMENT.MOON
    placement_ok = tokens["SUN"] == sun_socket and tokens["MOON"] == moon_socket
    xor_ok = switches["S1"] != switches["S2"]
    s3_ok = switches["S3"] == card.goal_predicate.SWITCH_PATTERN.S3
    pattern_ok = xor_ok and s3_ok
    budget_ok = energy_used <= budget

    checks = [
        {
            "check": "TOKEN_PLACEMENT",
            "status": "PASS" if placement_ok else "FAIL",
            "expected": {"SUN": sun_socket, "MOON": moon_socket},
            "actual": {"SUN": tokens["SUN"], "MOON": tokens["MOON"]},
        },
        {
            "check": "SWITCH_PATTERN",
            "status": "PASS" if pattern_ok else "FAIL",
            "expected": {"S1_XOR_S2": True, "S3": card.goal_predicate.SWITCH_PATTERN.S3},
            "actual": {
                "S1": switches["S1"],
                "S2": switches["S2"],
                "S3": switches["S3"],
                "S1_XOR_S2": xor_ok,
            },
        },
        {
            "check": "ENERGY_BUDGET",
            "status": "PASS" if budget_ok else "FAIL",
            "expected": {"max_energy": budget},
            "actual": {"energy_used": energy_used},
        },
    ]
    failing_checks = [check["check"] for check in checks if check["status"] == "FAIL"]
    score = 100 * (len(checks) - len(failing_checks)) - energy_used
    solved_from_replay = (not integrity) and not failing_checks

    claimed = case.claimed_final_state
    claim_comparison = {
        "claimed_final_state": "MATCH"
        if (
            claimed.tokens.SUN == tokens["SUN"]
            and claimed.tokens.MOON == tokens["MOON"]
            and claimed.switches.S1 == switches["S1"]
            and claimed.switches.S2 == switches["S2"]
            and claimed.switches.S3 == switches["S3"]
            and claimed.energy_used == energy_used
        )
        else "MISMATCH",
        "claimed_final_revision": "MATCH"
        if case.claimed_final_revision == revision
        else "MISMATCH",
        "claimed_energy_used": "MATCH"
        if case.claimed_energy_used == energy_used
        else "MISMATCH",
        "claimed_goal_checks": "MATCH"
        if _claims_match_checks(case.claimed_goal_checks, checks)
        else "MISMATCH",
        "claimed_solved": "MATCH"
        if bool(case.claimed_solved) == solved_from_replay
        else "MISMATCH",
        "claimed_score": "MATCH" if case.claimed_score == score else "MISMATCH",
        "moves.direction_applied": direction_observation,
        "moves.energy_used_after": energy_observation,
        "moves.state_fingerprint_after": fingerprint_observation,
    }

    if not stopped:
        for status in claim_comparison.values():
            if status == "MISMATCH":
                integrity.append("ALTERED_TRACE")
                break

    integrity_codes = set(integrity)
    if integrity_codes:
        reasons = [code for code in PRECEDENCE if code in integrity_codes]
    else:
        reasons = list(failing_checks)
    outcome = "VERIFIED" if not reasons else "REJECTED"
    primary_reason = reasons[0] if reasons else "SOLVED_WITHIN_BUDGET"

    return {
        "outcome": outcome,
        "primary_reason": primary_reason,
        "reasons": reasons,
        "replayed_move_count": applied,
        "recomputed_final_state": {
            "tokens": {"SUN": tokens["SUN"], "MOON": tokens["MOON"]},
            "switches": {
                "S1": switches["S1"],
                "S2": switches["S2"],
                "S3": switches["S3"],
            },
            "energy_used": energy_used,
            "energy_budget": budget,
            "final_revision": revision,
        },
        "recomputed_energy_used": energy_used,
        "recomputed_score": score,
        "checks": checks,
        "claim_comparison": claim_comparison,
    }


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class PuzzleReplayJudge:
    """Independent replay auditor for the Copper Kite Kite-2 episode."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _verdict_for_case(self, case_id: str) -> Optional[ReplayVerdict]:
        for verdict_id in sorted(self.config.verdicts):
            verdict = self.config.verdicts[verdict_id]
            if verdict.case_id == case_id:
                return verdict
        return None

    def _has_successor(self, case_id: str) -> bool:
        for other_id in sorted(self.config.replay_cases):
            if self.config.replay_cases[other_id].supersedes_case_id == case_id:
                return True
        return False

    def _case_status(self, case: ReplayCase) -> str:
        if self._has_successor(case.case_id):
            return "SUPERSEDED"
        if self._verdict_for_case(case.case_id) is not None:
            return "JUDGED"
        return "REGISTERED"

    def _next_case_id(self) -> str:
        while True:
            self.config.case_seq += 1
            candidate = f"RC-{self.config.case_seq:04d}"
            if candidate not in self.config.replay_cases:
                return candidate

    def _next_verdict_id(self) -> str:
        while True:
            self.config.verdict_seq += 1
            candidate = f"RV-{self.config.verdict_seq:04d}"
            if candidate not in self.config.verdicts:
                return candidate

    def _case_payload(self, case: ReplayCase) -> dict:
        payload = case.model_dump()
        payload["status"] = self._case_status(case)
        payload["move_count"] = len(case.moves)
        for raw_move, move in zip(payload["moves"], case.moves):
            raw_move["action"] = move.action.model_dump(exclude_none=True)
        return payload

    # -- tools --------------------------------------------------------------

    @tool
    def get_rule_card(self, ruleset_version: Optional[str] = None) -> dict:
        """Read the immutable Kite-2 rule card and its revision-7 opening basis.

        Args:
            ruleset_version: Ruleset version to read; only "Kite-2" is published.
                Omit it to read the shipped card.

        Returns:
            The rule card: quadrant cells, clockwise cycles, gating, S3 direction rule,
            socket map, goal predicate, refusal precedence, terminal rules, score formula,
            fingerprint rule and opening basis. Refused with UNSUPPORTED_RULESET otherwise.
        """
        if ruleset_version is not None:
            if not isinstance(ruleset_version, str):
                return _refusal(
                    "MALFORMED",
                    "ruleset_version must be a string such as 'Kite-2'.",
                    "ruleset_version",
                )
            if ruleset_version != self.config.rule_card.ruleset_version:
                return _refusal(
                    "UNSUPPORTED_RULESET",
                    f"Ruleset version {ruleset_version!r} is not published; only "
                    f"{self.config.rule_card.ruleset_version!r} can be replayed.",
                    "ruleset_version",
                )
        return self.config.rule_card.model_dump()

    @tool
    def register_replay_case(
        self,
        committed_record: CommittedRecordPayload,
        supersedes_case_id: Optional[str] = None,
        submitted_at: Optional[DateTimeStr] = None,
    ) -> dict:
        """Register the engine's committed run record verbatim as an immutable replay case.

        Args:
            committed_record: Engine committed record with run_id, client, team, board_id,
                board_display_name, ruleset_id, ruleset_version, initial_snapshot, non-empty
                ordered moves (move_index contiguous from 1; each with revision_before,
                revision_after, action {kind plus exactly one of switch or quadrant, no
                direction key}, required direction_applied (null for a toggle, CW or CCW for
                a rotation), energy_used_after, state_fingerprint_after and required ISO-8601
                committed_at), claimed_final_state, claimed_final_revision, claimed_energy_used,
                claimed_goal_checks, claimed_solved, claimed_score and record_fingerprint.
                Claims and a wrong basis are stored, not checked, here.
            supersedes_case_id: Case id of the same run_id that this registration corrects;
                omit for a first registration.
            submitted_at: ISO-8601 date-time stored verbatim after strict calendar validation;
                defaults to the judge's current_time.

        Returns:
            case_id, run_id, status "REGISTERED", registered_at, submitted_at, move_count,
            claimed_move_count and supersedes_case_id. Refusals: MALFORMED (including an
            impossible calendar date in submitted_at or a move's committed_at), EMPTY_MOVES,
            DUPLICATE_RUN, SUPERSEDES_MISMATCH; no verdict is created and no id is consumed.
        """
        if not isinstance(committed_record, dict):
            return _refusal(
                "MALFORMED", "committed_record must be a JSON object.", "committed_record"
            )
        record = dict(committed_record)
        record = _normalize_committed_record(record, self.config.rule_card)
        for key in (
            "run_id",
            "client",
            "team",
            "board_id",
            "board_display_name",
            "ruleset_id",
            "ruleset_version",
            "record_fingerprint",
        ):
            if key not in record:
                return _refusal(
                    "MALFORMED",
                    f"committed_record.{key} is required.",
                    f"committed_record.{key}",
                )
            if not isinstance(record[key], str):
                return _refusal(
                    "MALFORMED",
                    f"committed_record.{key} must be a string.",
                    f"committed_record.{key}",
                )
        if not isinstance(record.get("initial_snapshot"), dict):
            return _refusal(
                "MALFORMED",
                "committed_record.initial_snapshot is required and must be an object with "
                "revision, board_size, quadrant_cells, tokens, switches, energy_used, "
                "energy_budget and state_fingerprint.",
                "committed_record.initial_snapshot",
            )
        for key in (
            "claimed_final_state",
            "claimed_final_revision",
            "claimed_energy_used",
            "claimed_goal_checks",
            "claimed_solved",
            "claimed_score",
        ):
            if key not in record:
                return _refusal(
                    "MALFORMED",
                    f"committed_record.{key} is required.",
                    f"committed_record.{key}",
                )
        raw_moves = record.get("moves")
        if raw_moves is None:
            return _refusal(
                "MALFORMED", "committed_record.moves is required.", "committed_record.moves"
            )
        if not isinstance(raw_moves, list):
            return _refusal(
                "MALFORMED",
                "committed_record.moves must be an array of committed moves.",
                "committed_record.moves",
            )
        if len(raw_moves) == 0:
            return _refusal(
                "EMPTY_MOVES",
                "A committed run needs at least one move; a zero-move record is not a "
                "completed run.",
                "committed_record.moves",
            )
        prepared_moves: List[dict] = []
        for position, raw_move in enumerate(raw_moves):
            field_path = f"committed_record.moves[{position}]"
            if not isinstance(raw_move, dict):
                return _refusal(
                    "MALFORMED", f"{field_path} must be an object.", field_path
                )
            for key in (
                "move_index",
                "revision_before",
                "revision_after",
                "action",
                "direction_applied",
                "energy_used_after",
                "state_fingerprint_after",
                "committed_at",
            ):
                if key not in raw_move:
                    return _refusal(
                        "MALFORMED", f"{field_path}.{key} is required.", f"{field_path}.{key}"
                    )
            action = raw_move["action"]
            if not isinstance(action, dict):
                return _refusal(
                    "MALFORMED",
                    f"{field_path}.action must be an object with kind and exactly one of "
                    "switch or quadrant.",
                    f"{field_path}.action",
                )
            if "kind" not in action:
                return _refusal(
                    "MALFORMED",
                    f"{field_path}.action.kind is required (TOGGLE_SWITCH or ROTATE_QUADRANT).",
                    f"{field_path}.action.kind",
                )
            prepared = dict(raw_move)
            if not isinstance(prepared["committed_at"], str):
                return _refusal(
                    "MALFORMED",
                    f"{field_path}.committed_at must be an ISO-8601 date-time string.",
                    f"{field_path}.committed_at",
                )
            if _parse_iso_datetime(prepared["committed_at"]) is None:
                return _refusal(
                    "MALFORMED",
                    f"{field_path}.committed_at is not a valid ISO-8601 date-time: "
                    f"{prepared['committed_at']!r}.",
                    f"{field_path}.committed_at",
                )
            prepared_moves.append(prepared)

        if supersedes_case_id is not None and not isinstance(supersedes_case_id, str):
            return _refusal(
                "MALFORMED",
                "supersedes_case_id must be a case_id string.",
                "supersedes_case_id",
            )
        if submitted_at is not None and not isinstance(submitted_at, str):
            return _refusal(
                "MALFORMED",
                "submitted_at must be an ISO-8601 date-time string.",
                "submitted_at",
            )
        if submitted_at is not None and _parse_iso_datetime(submitted_at) is None:
            return _refusal(
                "MALFORMED",
                f"submitted_at is not a valid ISO-8601 date-time: {submitted_at!r}.",
                "submitted_at",
            )
        submitted_value = submitted_at if submitted_at is not None else self.config.current_time

        draft = {
            "case_id": "RC-PENDING",
            "run_id": record["run_id"],
            "client": record["client"],
            "team": record["team"],
            "board_id": record["board_id"],
            "board_display_name": record["board_display_name"],
            "ruleset_id": record["ruleset_id"],
            "ruleset_version": record["ruleset_version"],
            "initial_snapshot": record["initial_snapshot"],
            "moves": prepared_moves,
            "claimed_final_state": record["claimed_final_state"],
            "claimed_final_revision": record["claimed_final_revision"],
            "claimed_energy_used": record["claimed_energy_used"],
            "claimed_goal_checks": record["claimed_goal_checks"],
            "claimed_solved": record["claimed_solved"],
            "claimed_score": record["claimed_score"],
            "record_fingerprint": record["record_fingerprint"],
            "submitted_at": submitted_value,
            "registered_at": self.config.current_time,
            "supersedes_case_id": supersedes_case_id,
        }
        try:
            candidate = ReplayCase(**draft)
        except Exception as exc:  # pydantic ValidationError
            return _refusal(
                "MALFORMED",
                "committed_record is not structurally valid: " + _describe(exc),
                "committed_record",
            )

        for position, move in enumerate(candidate.moves, start=1):
            if move.move_index != position:
                return _refusal(
                    "MALFORMED",
                    f"committed_record.moves[{position - 1}].move_index is {move.move_index}; "
                    f"move_index must be contiguous 1..{len(candidate.moves)} in supplied order.",
                    f"committed_record.moves[{position - 1}].move_index",
                )

        if supersedes_case_id is not None:
            previous = self.config.replay_cases.get(supersedes_case_id)
            if previous is None:
                return _refusal(
                    "SUPERSEDES_MISMATCH",
                    f"Case {supersedes_case_id!r} does not exist; omit supersedes_case_id for "
                    "a first registration.",
                    "supersedes_case_id",
                )
            if previous.run_id != candidate.run_id:
                return _refusal(
                    "SUPERSEDES_MISMATCH",
                    f"Case {supersedes_case_id!r} covers run_id {previous.run_id!r}; a "
                    f"correction must name a case with run_id {candidate.run_id!r}.",
                    "supersedes_case_id",
                )
            if self._has_successor(supersedes_case_id):
                return _refusal(
                    "SUPERSEDES_MISMATCH",
                    f"Case {supersedes_case_id!r} already has a successor; at most one "
                    "successor may correct a case.",
                    "supersedes_case_id",
                )
        else:
            for existing_id in sorted(self.config.replay_cases):
                existing = self.config.replay_cases[existing_id]
                if existing.run_id == candidate.run_id:
                    return _refusal(
                        "DUPLICATE_RUN",
                        f"run_id {candidate.run_id!r} is already registered as {existing_id!r}; "
                        f"supply supersedes_case_id={existing_id!r} to register a correction.",
                        "committed_record.run_id",
                    )

        case = candidate.model_copy(update={"case_id": self._next_case_id()})
        self.config.replay_cases[case.case_id] = case
        return {
            "case_id": case.case_id,
            "run_id": case.run_id,
            "status": "REGISTERED",
            "registered_at": case.registered_at,
            "submitted_at": case.submitted_at,
            "move_count": len(case.moves),
            "claimed_move_count": len(case.moves),
            "supersedes_case_id": case.supersedes_case_id,
        }

    @tool
    def get_replay_case(self, case_id: str) -> dict:
        """Read a stored replay case verbatim, with its claims shown as claims.

        Args:
            case_id: Judge-local case_id returned by register_replay_case.

        Returns:
            The case with initial_snapshot and its state_fingerprint, every ordered move,
            each claimed_* value, record_fingerprint, supersedes_case_id, submitted_at,
            registered_at, move_count and computed status (REGISTERED, JUDGED or
            SUPERSEDED). Unknown case_id is refused with CASE_NOT_FOUND.
        """
        if not isinstance(case_id, str):
            return _refusal("MALFORMED", "case_id must be a string.", "case_id")
        case = self.config.replay_cases.get(case_id)
        if case is None:
            return _refusal(
                "CASE_NOT_FOUND",
                f"No replay case {case_id!r} is registered at this judge.",
                "case_id",
            )
        return self._case_payload(case)

    @tool
    def replay_case(self, case_id: str) -> dict:
        """Replay one registered case from its snapshot and ordered moves and issue its verdict.

        Args:
            case_id: Judge-local case_id returned by register_replay_case.

        Returns:
            The ReplayVerdict: verdict_id, outcome, primary_reason, ordered reasons,
            replayed_move_count, recomputed_final_state (tokens, switches, energy, revision),
            recomputed_score, the three ordered checks, and the claim_comparison. Re-invoking
            on a judged case returns the identical verdict.
        """
        if not isinstance(case_id, str):
            return _refusal("MALFORMED", "case_id must be a string.", "case_id")
        case = self.config.replay_cases.get(case_id)
        if case is None:
            return _refusal(
                "CASE_NOT_FOUND",
                f"No replay case {case_id!r} is registered at this judge.",
                "case_id",
            )
        existing = self._verdict_for_case(case.case_id)
        if existing is not None:
            return existing.model_dump()

        payload = _compute_verdict_payload(case, self.config.rule_card)
        verdict = ReplayVerdict(
            verdict_id=self._next_verdict_id(),
            case_id=case.case_id,
            run_id=case.run_id,
            judged_at=self.config.current_time,
            verdict_status="SUPERSEDED" if self._has_successor(case.case_id) else "ACTIVE",
            rule_card_version=self.config.rule_card.ruleset_version,
            **payload,
        )
        if case.supersedes_case_id is not None:
            predecessor = self._verdict_for_case(case.supersedes_case_id)
            if predecessor is not None:
                self.config.verdicts[predecessor.verdict_id] = predecessor.model_copy(
                    update={"verdict_status": "SUPERSEDED"}
                )
        self.config.verdicts[verdict.verdict_id] = verdict
        return verdict.model_dump()

    @tool
    def get_verdict(
        self, verdict_id: Optional[str] = None, run_id: Optional[str] = None
    ) -> dict:
        """Read a replay verdict by verdict_id, or the active verdict for an engine run_id.

        Args:
            verdict_id: Judge-local verdict_id from replay_case; takes precedence when given.
            run_id: Engine run_id; returns its ACTIVE verdict, or the latest SUPERSEDED
                verdict flagged as such when the run has no active verdict left.

        Returns:
            The ReplayVerdict with outcome, primary_reason, ordered reasons, recomputed final
            state and score, the three ordered checks, claim_comparison and verdict_status.
            Refused with VERDICT_NOT_FOUND for unknown identifiers, MALFORMED if neither
            identifier is supplied.
        """
        if verdict_id is not None:
            if not isinstance(verdict_id, str):
                return _refusal("MALFORMED", "verdict_id must be a string.", "verdict_id")
            verdict = self.config.verdicts.get(verdict_id)
            if verdict is None:
                return _refusal(
                    "VERDICT_NOT_FOUND",
                    f"No verdict {verdict_id!r} exists; use replay_case on a registered case.",
                    "verdict_id",
                )
            return verdict.model_dump()
        if run_id is not None:
            if not isinstance(run_id, str):
                return _refusal("MALFORMED", "run_id must be a string.", "run_id")
            matching = [
                self.config.verdicts[identifier]
                for identifier in sorted(self.config.verdicts)
                if self.config.verdicts[identifier].run_id == run_id
            ]
            if not matching:
                return _refusal(
                    "VERDICT_NOT_FOUND",
                    f"No verdict exists for run_id {run_id!r}; register and replay its case first.",
                    "run_id",
                )
            active = [item for item in matching if item.verdict_status == "ACTIVE"]
            pool = active if active else matching
            latest = sorted(pool, key=lambda item: (item.judged_at, item.verdict_id))[-1]
            return latest.model_dump()
        return _refusal(
            "MALFORMED",
            "Supply verdict_id or run_id to read a verdict.",
            None,
        )

    @tool
    def compare_board_view(self, verdict_id: str, engine_view: EngineViewPayload) -> dict:
        """Compare the engine's published final board view with a verdict's recomputed state.

        Args:
            verdict_id: Verdict whose recomputed final state is the reference.
            engine_view: Engine's published view with board_id, run_id, tokens {SUN, MOON},
                switches {S1, S2, S3}, energy_used and revision.

        Returns:
            comparison_id, case_id, verdict_id, run_id, per-field MATCH/MISMATCH for
            tokens.SUN, tokens.MOON, switches.S1..S3, energy_used and revision, plus
            engine_view_agrees and compared_at. Display only: it never changes a verdict.
        """
        if not isinstance(verdict_id, str):
            return _refusal("MALFORMED", "verdict_id must be a string.", "verdict_id")
        verdict = self.config.verdicts.get(verdict_id)
        if verdict is None:
            return _refusal(
                "NO_VERDICT",
                f"No verdict {verdict_id!r} exists; replay a case before comparing a board view.",
                "verdict_id",
            )
        if not isinstance(engine_view, dict):
            return _refusal(
                "MALFORMED", "engine_view must be a JSON object.", "engine_view"
            )
        for key in ("board_id", "run_id", "tokens", "switches", "energy_used", "revision"):
            if key not in engine_view:
                return _refusal(
                    "MALFORMED",
                    f"engine_view.{key} is required.",
                    f"engine_view.{key}",
                )
        tokens = engine_view["tokens"]
        switches = engine_view["switches"]
        if not isinstance(tokens, dict) or not isinstance(switches, dict):
            return _refusal(
                "MALFORMED",
                "engine_view.tokens and engine_view.switches must be objects.",
                "engine_view",
            )
        for key in ("SUN", "MOON"):
            if key not in tokens:
                return _refusal(
                    "MALFORMED",
                    f"engine_view.tokens.{key} is required.",
                    f"engine_view.tokens.{key}",
                )
        for key in ("S1", "S2", "S3"):
            if key not in switches:
                return _refusal(
                    "MALFORMED",
                    f"engine_view.switches.{key} is required.",
                    f"engine_view.switches.{key}",
                )
        view_board = engine_view["board_id"]
        view_run = engine_view["run_id"]
        if not isinstance(view_board, str) or not isinstance(view_run, str):
            return _refusal(
                "MALFORMED",
                "engine_view.board_id and engine_view.run_id must be strings.",
                "engine_view",
            )
        case = self.config.replay_cases.get(verdict.case_id)
        expected_board = case.board_id if case is not None else ""
        if view_run != verdict.run_id or view_board != expected_board:
            return _refusal(
                "VIEW_IDENTITY_MISMATCH",
                f"engine_view identifies board {view_board!r} / run {view_run!r}; this verdict "
                f"covers board {expected_board!r} / run {verdict.run_id!r}.",
                "engine_view",
            )

        final = verdict.recomputed_final_state

        def compare_text(expected: str, supplied: object) -> str:
            return "MATCH" if isinstance(supplied, str) and supplied == expected else "MISMATCH"

        def compare_int(expected: int, supplied: object) -> str:
            if isinstance(supplied, bool) or not isinstance(supplied, int):
                return "MISMATCH"
            return "MATCH" if supplied == expected else "MISMATCH"

        fields = {
            "tokens.SUN": compare_text(final.tokens.SUN, tokens["SUN"]),
            "tokens.MOON": compare_text(final.tokens.MOON, tokens["MOON"]),
            "switches.S1": compare_text(final.switches.S1, switches["S1"]),
            "switches.S2": compare_text(final.switches.S2, switches["S2"]),
            "switches.S3": compare_text(final.switches.S3, switches["S3"]),
            "energy_used": compare_int(final.energy_used, engine_view["energy_used"]),
            "revision": compare_int(final.final_revision, engine_view["revision"]),
        }
        agrees = all(status == "MATCH" for status in fields.values())
        canonical = "|".join(
            [
                verdict.verdict_id,
                verdict.case_id,
                verdict.run_id,
                self.config.current_time,
                json.dumps(fields, sort_keys=True, separators=(",", ":")),
            ]
        )
        comparison_id = "BC-" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
        return {
            "comparison_id": comparison_id,
            "case_id": verdict.case_id,
            "verdict_id": verdict.verdict_id,
            "run_id": verdict.run_id,
            "fields": fields,
            "engine_view_agrees": agrees,
            "compared_at": self.config.current_time,
        }


DATABASE_SCHEMA = [
    TokenCells,
    SwitchStates,
    OpeningBasis,
    TokenPlacementGoal,
    SwitchPatternGoal,
    EnergyBudgetGoal,
    GoalPredicate,
    RuleCardView,
    InitialSnapshot,
    ReplayAction,
    ReplayMove,
    ClaimedFinalState,
    GoalCheckClaim,
    ReplayCase,
    FinalState,
    GoalCheckResult,
    ReplayVerdict,
    MainModel,
]

TOOL_CLASS = PuzzleReplayJudge

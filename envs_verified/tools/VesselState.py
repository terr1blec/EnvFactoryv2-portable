"""VesselState: the abstract dimensionless model desk for vessel RX-2.

Sable Point Process Works control-room training bench, Buffalo, New York, USA.
Offline, synthetic, dimensionless only. Bench session CRB-2026-0720-RX2.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

SESSION = "CRB-2026-0720-RX2"
VESSEL = "RX-2"
MODEL_VERSION = "RX2-FSM-1"
OPENING_TIME = "2026-07-20T14:00:00Z"
CURSOR_SALT = "VesselState/RX2-FSM-1/CRB-2026-0720-RX2/history-page"

TemperatureBand = Literal["COOL", "TEMPERATE", "WARM"]
PressureBand = Literal["NOMINAL", "ELEVATED", "HIGH"]
PressureFlag = Literal["LOW", "HIGH"]
ReliefPath = Literal["CLOSED", "OPEN"]
InletPosition = Literal["SHUT", "OPEN"]
CoolingState = Literal["OFF", "ENGAGED"]
FlowHealth = Literal["FLOW_OK", "FLOW_DEGRADED"]
HistoryKind = Literal[
    "SEED",
    "STEP",
    "PRESSURE_FLAG_RAISED",
    "PRESSURE_FLAG_CLEARED",
    "RELIEF_OPENED",
    "RELIEF_RESET",
    "RELIEF_RESET_NOOP",
]
CausingKind = Literal["SEED", "STEP", "RELIEF_RESET"]

TEMPERATURE_LADDER = ["COOL", "TEMPERATE", "WARM"]
PRESSURE_LADDER = ["NOMINAL", "ELEVATED", "HIGH"]
HISTORY_KINDS = [
    "SEED",
    "STEP",
    "PRESSURE_FLAG_RAISED",
    "PRESSURE_FLAG_CLEARED",
    "RELIEF_OPENED",
    "RELIEF_RESET",
    "RELIEF_RESET_NOOP",
]


# --------------------------------------------------------------------------
# Record models
# --------------------------------------------------------------------------


class RecordedInletEvent(BaseModel):
    """Internal registry entry for one presented VesselFeed inlet position event."""

    ref: str = Field(description="Inlet event reference as presented, for example FEED-EVT-RX2-0001.")
    sequence: int = Field(ge=1, description="VesselFeed sequence number carried by that event.")
    position: InletPosition = Field(description="SHUT or OPEN, fixed at first record for this reference.")


class RecordedCoolingRevision(BaseModel):
    """Internal registry entry for one presented VesselCooling revision."""

    ref: str = Field(description="Cooling revision reference as presented, for example COOL-RX2-0001.")
    sequence: int = Field(ge=1, description="VesselCooling sequence number carried by that revision.")
    state: CoolingState = Field(description="OFF or ENGAGED, fixed at first record for this reference.")
    flow_health: Optional[FlowHealth] = Field(
        default=None, description="FLOW_OK or FLOW_DEGRADED when ENGAGED, otherwise null."
    )


class LastStepPins(BaseModel):
    """Pins from the most recent accepted step."""

    step_number: int = Field(ge=1, description="One-based step number.")
    inlet_event_ref: str = Field(description="Accepted inlet event reference the step was driven by.")
    inlet_event_sequence: int = Field(ge=1, description="VesselFeed sequence of that event.")
    inlet_position: InletPosition = Field(description="Presented inlet position.")
    cooling_revision_ref: str = Field(description="Presented cooling revision reference.")
    cooling_sequence: int = Field(ge=1, description="VesselCooling sequence of that revision.")
    cooling_state: CoolingState = Field(description="Presented cooling state.")
    flow_health: Optional[FlowHealth] = Field(
        default=None, description="Presented flow health when ENGAGED, otherwise null."
    )


class VesselStateRecord(BaseModel):
    """The single per-scope model record for vessel RX-2."""

    model_config = ConfigDict(protected_namespaces=())

    session: str = Field(default=SESSION, description="Bench session scope key: CRB-2026-0720-RX2.")
    vessel: str = Field(default=VESSEL, description="Vessel scope key: RX-2.")
    model_version: str = Field(default=MODEL_VERSION, description="Transition-table identifier RX2-FSM-1.")
    temperature_band: TemperatureBand = Field(default="TEMPERATE", description="COOL, TEMPERATE or WARM ladder position.")
    pressure_band: PressureBand = Field(default="NOMINAL", description="NOMINAL, ELEVATED or HIGH ladder position.")
    pressure_flag: PressureFlag = Field(default="LOW", description="HIGH if and only if pressure_band is HIGH.")
    relief_path: ReliefPath = Field(default="CLOSED", description="CLOSED or OPEN; only reset_relief closes it.")
    state_revision: str = Field(default="RX2-ST-0000", description="Opaque current snapshot identifier.")
    history_sequence: int = Field(default=1, ge=1, description="Monotonic counter of appended history entries.")
    step_count: int = Field(default=0, ge=0, description="Number of accepted steps in this session.")
    revision_counter: int = Field(default=0, ge=0, description="Internal counter of minted state revisions.")
    latest_inlet_sequence: Optional[int] = Field(default=None, description="Highest inlet event sequence recorded.")
    latest_cooling_sequence: Optional[int] = Field(default=None, description="Highest cooling revision sequence recorded.")
    last_step: Optional[LastStepPins] = Field(default=None, description="Pins from the most recent accepted step.")
    last_recorded_at: str = Field(default=OPENING_TIME, description="UTC instant of the most recent accepted action.")
    recorded_inlet_events: List[RecordedInletEvent] = Field(
        default_factory=list, description="Internal registry of presented inlet events."
    )
    recorded_cooling_revisions: List[RecordedCoolingRevision] = Field(
        default_factory=list, description="Internal registry of presented cooling revisions."
    )
    last_inlet_event_ref: Optional[str] = Field(default=None, description="Most recently recorded inlet event reference.")


class StepRecord(BaseModel):
    """Immutable evidence of one accepted model step."""

    step_number: int = Field(ge=1, description="One-based position among the session's accepted steps.")
    prior_revision: str = Field(description="Revision in force before this step.")
    resulting_revision: str = Field(description="Revision minted by this step.")
    inlet_event_ref: str = Field(description="Accepted inlet event reference this step was driven by.")
    inlet_event_sequence: int = Field(ge=1, description="VesselFeed sequence of that event.")
    inlet_position: InletPosition = Field(description="Presented inlet position.")
    cooling_revision_ref: str = Field(description="Presented cooling revision reference.")
    cooling_sequence: int = Field(ge=1, description="VesselCooling sequence of that revision.")
    cooling_state: CoolingState = Field(description="Presented cooling state.")
    flow_health: Optional[FlowHealth] = Field(default=None, description="Presented flow health when ENGAGED.")
    temperature_band_before: TemperatureBand = Field(description="Temperature band before the step.")
    temperature_band_after: TemperatureBand = Field(description="Temperature band after the step.")
    pressure_band_before: PressureBand = Field(description="Pressure band before the step.")
    pressure_band_after: PressureBand = Field(description="Pressure band after the step.")
    pressure_flag_before: PressureFlag = Field(description="Pressure flag before the step.")
    pressure_flag_after: PressureFlag = Field(description="Pressure flag after the step.")
    relief_path_before: ReliefPath = Field(description="Relief path before the step.")
    relief_path_after: ReliefPath = Field(description="Relief path after the step.")
    changed: bool = Field(description="True when at least one coupled value differs from before the step.")
    history_sequence: int = Field(ge=1, description="History sequence in force after this step's entries.")
    recorded_at: str = Field(description="ISO 8601 UTC instant at which the step was recorded.")


class RevisionSnapshot(BaseModel):
    """The immutable value set minted under one state_revision."""

    state_revision: str = Field(description="Revision identifier this snapshot is addressed by.")
    session: str = Field(description="Session scope recorded with the snapshot.")
    vessel: str = Field(description="Vessel scope recorded with the snapshot.")
    temperature_band: TemperatureBand = Field(description="Temperature band as of this revision.")
    pressure_band: PressureBand = Field(description="Pressure band as of this revision.")
    pressure_flag: PressureFlag = Field(description="Pressure flag as of this revision.")
    relief_path: ReliefPath = Field(description="Relief path as of this revision.")
    history_sequence: int = Field(ge=1, description="History sequence in force when this revision was minted.")
    recorded_at: str = Field(description="ISO 8601 UTC instant at which this revision was minted.")
    causing_kind: CausingKind = Field(description="SEED, STEP or RELIEF_RESET.")
    causing_step_number: Optional[int] = Field(
        default=None, description="Step number that produced this revision when causing_kind is STEP."
    )


class HistoryEntry(BaseModel):
    """One row of the append-only mutation history."""

    history_sequence: int = Field(ge=1, description="Position in the history, strictly increasing by one.")
    kind: HistoryKind = Field(description="Kind of appended action.")
    state_revision: str = Field(description="Revision in force when the entry was appended.")
    recorded_at: str = Field(description="ISO 8601 UTC instant of the action.")
    step_number: Optional[int] = Field(default=None, description="Step number for a STEP entry.")
    inlet_event_ref: Optional[str] = Field(default=None, description="Inlet event reference presented to a step.")
    inlet_event_sequence: Optional[int] = Field(default=None, description="Sequence of that inlet event.")
    inlet_position: Optional[InletPosition] = Field(default=None, description="Presented inlet position.")
    cooling_revision_ref: Optional[str] = Field(default=None, description="Cooling revision reference presented to a step.")
    cooling_sequence: Optional[int] = Field(default=None, description="Sequence of that cooling revision.")
    cooling_state: Optional[CoolingState] = Field(default=None, description="Presented cooling state.")
    flow_health: Optional[FlowHealth] = Field(default=None, description="Presented flow health when ENGAGED.")
    pressure_flag_before: Optional[PressureFlag] = Field(default=None, description="Pressure flag before the action.")
    pressure_flag_after: Optional[PressureFlag] = Field(default=None, description="Pressure flag after the action.")
    relief_path_before: Optional[ReliefPath] = Field(default=None, description="Relief path before the action.")
    relief_path_after: Optional[ReliefPath] = Field(default=None, description="Relief path after the action.")
    detail: Optional[str] = Field(default=None, description="Plain-language note about what the action changed.")


class TransitionRow(BaseModel):
    """One published row of the RX2-FSM-1 transition table."""

    inlet_position: InletPosition = Field(description="Presented inlet position this row applies to.")
    cooling_state: Literal["any", "OFF", "ENGAGED"] = Field(description="Presented cooling state this row applies to.")
    flow_health: Optional[FlowHealth] = Field(default=None, description="Required flow health, or null when not applicable.")
    pressure_band_next: str = Field(description="Effect on the pressure band.")
    temperature_band_next: str = Field(description="Effect on the temperature band.")
    pressure_flag_next: str = Field(description="How the pressure flag is derived.")
    relief_path_next: str = Field(description="Effect on the relief path.")


class ModelSpecification(BaseModel):
    """Published reference description of the RX2-FSM-1 finite-state model."""

    model_config = ConfigDict(protected_namespaces=())

    model_version: str = Field(default=MODEL_VERSION, description="RX2-FSM-1.")
    temperature_ladder: List[TemperatureBand] = Field(description="Ordered low to high.")
    pressure_ladder: List[PressureBand] = Field(description="Ordered low to high.")
    pressure_flag_values: List[PressureFlag] = Field(description="LOW, HIGH.")
    relief_path_values: List[ReliefPath] = Field(description="CLOSED, OPEN.")
    inlet_positions: List[InletPosition] = Field(description="SHUT, OPEN.")
    cooling_states: List[CoolingState] = Field(description="OFF, ENGAGED.")
    flow_health_values: List[FlowHealth] = Field(description="FLOW_OK, FLOW_DEGRADED.")
    transition_table: List[TransitionRow] = Field(description="Deterministic step rows.")
    flag_rule: str = Field(description="How the pressure flag is derived.")
    relief_rule: str = Field(description="How the relief path opens.")
    reset_rule: str = Field(description="How the relief path may be closed.")


class MainModel(BaseModel):
    """Complete VesselState desk state."""

    current_time: str = Field(default=OPENING_TIME, description="Desk clock; tools stamp new records with it.")
    vessel_state: Dict[str, VesselStateRecord] = Field(
        default_factory=lambda: _seed_config()["vessel_state"],
        description="Model records keyed by session/vessel scope key.",
    )
    step_records: Dict[str, StepRecord] = Field(
        default_factory=dict, description="Immutable step records keyed by resulting revision."
    )
    revision_snapshots: Dict[str, RevisionSnapshot] = Field(
        default_factory=lambda: _seed_config()["revision_snapshots"],
        description="Immutable revision snapshots keyed by state_revision.",
    )
    history: List[HistoryEntry] = Field(
        default_factory=lambda: _seed_config()["history"],
        description="Append-only mutation history.",
    )


DATABASE_SCHEMA = [
    RecordedInletEvent,
    RecordedCoolingRevision,
    LastStepPins,
    VesselStateRecord,
    StepRecord,
    RevisionSnapshot,
    HistoryEntry,
    TransitionRow,
    ModelSpecification,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/vessel_state",
        "/step_records",
        "/revision_snapshots",
        "/history",
    ],
    "advance": [],
    "protected": [
        "/vessel_state/*/session",
        "/vessel_state/*/vessel",
    ],
    "collections": {},
}


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _scope_key(session: str, vessel: str) -> str:
    return f"{session}/{vessel}"


def _revision_name(counter: int) -> str:
    return f"RX2-ST-{counter:04d}"


def _cursor_signature(since_sequence: int) -> str:
    payload = f"{CURSOR_SALT}:{since_sequence}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


def _make_cursor(since_sequence: int) -> str:
    return f"RX2H-{since_sequence}-{_cursor_signature(since_sequence)}"


def _cursor_sequence(cursor: object) -> Optional[int]:
    if not isinstance(cursor, str):
        return None
    match = re.fullmatch(r"RX2H-(\d+)-([0-9a-f]{16})", cursor)
    if match is None:
        return None
    since_sequence = int(match.group(1))
    if not hmac.compare_digest(match.group(2), _cursor_signature(since_sequence)):
        return None
    return since_sequence


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _utc_text(value: str) -> str:
    return _parse_instant(value).strftime("%Y-%m-%dT%H:%M:%SZ")


def _refusal(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _permissions(record: VesselStateRecord) -> dict:
    return {
        "pressure_clearance": record.pressure_flag == "LOW",
        "relief_reset_available": record.relief_path == "OPEN" and record.pressure_flag == "LOW",
    }


def _raise_band(ladder: List[str], value: str) -> str:
    index = ladder.index(value)
    return ladder[min(index + 1, len(ladder) - 1)]


def _lower_band(ladder: List[str], value: str) -> str:
    index = ladder.index(value)
    return ladder[max(index - 1, 0)]


def _model_spec() -> ModelSpecification:
    return ModelSpecification(
        temperature_ladder=list(TEMPERATURE_LADDER),
        pressure_ladder=list(PRESSURE_LADDER),
        pressure_flag_values=["LOW", "HIGH"],
        relief_path_values=["CLOSED", "OPEN"],
        inlet_positions=["SHUT", "OPEN"],
        cooling_states=["OFF", "ENGAGED"],
        flow_health_values=["FLOW_OK", "FLOW_DEGRADED"],
        transition_table=[
            TransitionRow(
                inlet_position="SHUT",
                cooling_state="any",
                flow_health=None,
                pressure_band_next="hold",
                temperature_band_next="hold",
                pressure_flag_next="derived",
                relief_path_next="unchanged",
            ),
            TransitionRow(
                inlet_position="OPEN",
                cooling_state="OFF",
                flow_health=None,
                pressure_band_next="+1 band capped at HIGH",
                temperature_band_next="+1 band capped at WARM",
                pressure_flag_next="derived",
                relief_path_next="OPEN if resulting band is HIGH",
            ),
            TransitionRow(
                inlet_position="OPEN",
                cooling_state="ENGAGED",
                flow_health="FLOW_OK",
                pressure_band_next="clamp down to NOMINAL",
                temperature_band_next="-1 band floored at COOL",
                pressure_flag_next="derived",
                relief_path_next="OPEN if resulting band is HIGH",
            ),
            TransitionRow(
                inlet_position="OPEN",
                cooling_state="ENGAGED",
                flow_health="FLOW_DEGRADED",
                pressure_band_next="hold",
                temperature_band_next="hold",
                pressure_flag_next="derived",
                relief_path_next="OPEN if resulting band is HIGH",
            ),
        ],
        flag_rule="pressure_flag is HIGH if and only if pressure_band is HIGH; it is never caller-set.",
        relief_rule="Relief becomes OPEN in any step whose resulting pressure band is HIGH and never closes as a step effect.",
        reset_rule=(
            "reset_relief closes relief only while the current pressure flag is LOW and the presented flag agrees; "
            "a reset with relief already CLOSED is an accepted no-op that advances history_sequence only."
        ),
    )


def _seed_record() -> VesselStateRecord:
    return VesselStateRecord(
        session=SESSION,
        vessel=VESSEL,
        model_version=MODEL_VERSION,
        temperature_band="TEMPERATE",
        pressure_band="NOMINAL",
        pressure_flag="LOW",
        relief_path="CLOSED",
        state_revision=_revision_name(0),
        history_sequence=1,
        step_count=0,
        revision_counter=0,
        latest_inlet_sequence=None,
        latest_cooling_sequence=None,
        last_step=None,
        last_recorded_at=OPENING_TIME,
        recorded_inlet_events=[],
        recorded_cooling_revisions=[],
        last_inlet_event_ref=None,
    )


def _seed_snapshot() -> RevisionSnapshot:
    return RevisionSnapshot(
        state_revision=_revision_name(0),
        session=SESSION,
        vessel=VESSEL,
        temperature_band="TEMPERATE",
        pressure_band="NOMINAL",
        pressure_flag="LOW",
        relief_path="CLOSED",
        history_sequence=1,
        recorded_at=OPENING_TIME,
        causing_kind="SEED",
        causing_step_number=None,
    )


def _seed_history() -> HistoryEntry:
    return HistoryEntry(
        history_sequence=1,
        kind="SEED",
        state_revision=_revision_name(0),
        recorded_at=OPENING_TIME,
        detail=(
            "Model record seeded for session CRB-2026-0720-RX2 on vessel RX-2: temperature TEMPERATE, "
            "pressure NOMINAL, pressure flag LOW, relief path CLOSED."
        ),
    )


def _seed_config() -> dict:
    key = _scope_key(SESSION, VESSEL)
    return {
        "current_time": OPENING_TIME,
        "vessel_state": {key: _seed_record()},
        "step_records": {},
        "revision_snapshots": {_revision_name(0): _seed_snapshot()},
        "history": [_seed_history()],
    }


def _serialize_step(step: StepRecord) -> dict:
    return step.model_dump()


def _serialize_snapshot(snapshot: RevisionSnapshot) -> dict:
    return snapshot.model_dump()


def _serialize_history(entry: HistoryEntry) -> dict:
    return entry.model_dump()


def _next_history_sequence(config: MainModel) -> int:
    highest = 0
    for entry in config.history:
        if entry.history_sequence > highest:
            highest = entry.history_sequence
    return highest + 1


def _check_scope(session: str, vessel: str) -> Optional[dict]:
    if session != SESSION or vessel != VESSEL:
        return _refusal(
            "SESSION_OR_VESSEL_MISMATCH",
            f"This desk only serves session {SESSION} on vessel {VESSEL}.",
            "session",
        )
    return None


def _record_for(config: MainModel, session: str, vessel: str) -> Optional[VesselStateRecord]:
    return config.vessel_state.get(_scope_key(session, vessel))




# --------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------


class VesselState:
    """Abstract dimensionless model console for vessel RX-2 on the Sable Point bench."""

    def __init__(self, config: dict):
        cfg: dict = dict(config or {})
        if not cfg:
            self.config = MainModel()
            return
        cfg.setdefault("current_time", OPENING_TIME)
        if not cfg.get("vessel_state"):
            cfg["vessel_state"] = _seed_config()["vessel_state"]
        if not cfg.get("revision_snapshots"):
            cfg["revision_snapshots"] = _seed_config()["revision_snapshots"]
        if not cfg.get("history"):
            cfg["history"] = _seed_config()["history"]
        cfg.setdefault("step_records", {})
        self.config = MainModel(**cfg)

    # -- read tools ----------------------------------------------------

    @tool
    def read_vessel_state(self, session: str, vessel: str) -> dict:
        """Read the current RX-2 model snapshot without changing any state.

        Safe at any time, before or after a target freeze: no band, flag, relief path,
        state_revision or history_sequence moves. Use the returned pressure_flag with
        state_revision when requesting an inlet open at VesselFeed, and hand
        state_revision to VesselTelemetry and VesselTrip.

        Args:
            session: Bench session identifier; must be CRB-2026-0720-RX2.
            vessel: Vessel identifier; must be RX-2.

        Returns:
            Dict with temperature_band, pressure_band, pressure_flag, relief_path, state_revision,
            history_sequence, step_count, model_version, last_recorded_at, last_step pins (null before any
            step) and permissions: pressure_clearance and relief_reset_available.
        """
        refusal = _check_scope(session, vessel)
        if refusal is not None:
            return refusal
        record = _record_for(self.config, session, vessel)
        if record is None:
            return _refusal(
                "SESSION_OR_VESSEL_MISMATCH",
                f"This desk only serves session {SESSION} on vessel {VESSEL}.",
                "session",
            )
        return {
            "session": record.session,
            "vessel": record.vessel,
            "model_version": record.model_version,
            "temperature_band": record.temperature_band,
            "pressure_band": record.pressure_band,
            "pressure_flag": record.pressure_flag,
            "relief_path": record.relief_path,
            "state_revision": record.state_revision,
            "history_sequence": record.history_sequence,
            "step_count": record.step_count,
            "last_step": record.last_step.model_dump() if record.last_step is not None else None,
            "last_recorded_at": record.last_recorded_at,
            "permissions": _permissions(record),
        }

    @tool
    def read_revision_snapshot(self, session: str, vessel: str, state_revision: str) -> dict:
        """Read the immutable values minted under one state_revision, without changing state.

        Use this to check that a sealed telemetry sample or a target verdict echoes the values
        of the revision it cited, and to confirm that unaffected fields did not move.

        Args:
            session: Bench session identifier; must be CRB-2026-0720-RX2.
            vessel: Vessel identifier; must be RX-2.
            state_revision: Revision identifier to read back, e.g. RX2-ST-0001, as returned by
                read_vessel_state, step_model or reset_relief, or as pinned in a sealed sample.

        Returns:
            Dict with the snapshot's temperature_band, pressure_band, pressure_flag, relief_path,
            history_sequence, recorded_at, causing_kind and, when the revision came from a step,
            the full causing_step record with the inlet and cooling references it pinned.
        """
        refusal = _check_scope(session, vessel)
        if refusal is not None:
            return refusal
        record = _record_for(self.config, session, vessel)
        if record is None:
            return _refusal(
                "SESSION_OR_VESSEL_MISMATCH",
                f"This desk only serves session {SESSION} on vessel {VESSEL}.",
                "session",
            )
        if not isinstance(state_revision, str):
            return _refusal(
                "REVISION_UNKNOWN",
                f"Unknown revision {state_revision!r}; pass a revision identifier such as {record.state_revision}.",
                "state_revision",
            )
        snapshot = self.config.revision_snapshots.get(state_revision)
        if snapshot is None or snapshot.session != session or snapshot.vessel != vessel:
            return _refusal(
                "REVISION_UNKNOWN",
                f"Revision {state_revision} was not minted in session {session} on vessel {vessel}. "
                f"The current revision is {record.state_revision}.",
                "state_revision",
            )
        response = _serialize_snapshot(snapshot)
        step = self.config.step_records.get(state_revision)
        response["causing_step"] = _serialize_step(step) if step is not None else None
        return response

    @tool
    def read_history(
        self,
        session: str,
        vessel: str,
        since_sequence: int = 0,
        kinds: Optional[List[str]] = None,
        page_size: int = 50,
        cursor: Optional[str] = None,
    ) -> dict:
        """Page the append-only mutation history in ascending history_sequence order, read-only.

        Includes the seed entry, every accepted step, every pressure-flag raise and clear, every
        relief open, every relief close and every accepted relief no-op, so a later or reversed
        action stays visible. Never appends and never advances a counter.

        Args:
            session: Bench session identifier; must be CRB-2026-0720-RX2.
            vessel: Vessel identifier; must be RX-2.
            since_sequence: Return entries with history_sequence greater than this value; 0 starts
                at the seed entry.
            kinds: Optional list drawn from SEED, STEP, PRESSURE_FLAG_RAISED, PRESSURE_FLAG_CLEARED,
                RELIEF_OPENED, RELIEF_RESET, RELIEF_RESET_NOOP; omitted means all kinds.
            page_size: Maximum entries to return; default 50, capped at 200.
            cursor: Opaque signed continuation cursor from a previous page's next_cursor; when
                supplied it overrides since_sequence. A token this desk never issued, or one that no
                longer continues any stored entry, is refused CURSOR_INVALID.

        Returns:
            Dict with the requested page_size, the entries for this page in ascending order and
            next_cursor, which is null on the last page.
        """
        refusal = _check_scope(session, vessel)
        if refusal is not None:
            return refusal
        record = _record_for(self.config, session, vessel)
        if record is None:
            return _refusal(
                "SESSION_OR_VESSEL_MISMATCH",
                f"This desk only serves session {SESSION} on vessel {VESSEL}.",
                "session",
            )
        if isinstance(page_size, bool) or not isinstance(page_size, int):
            return _refusal(
                "INVALID_PAGE_SIZE",
                f"page_size must be an integer between 1 and 200; got {page_size!r}.",
                "page_size",
            )
        page_size = min(max(page_size, 1), 200)
        if isinstance(since_sequence, bool) or not isinstance(since_sequence, int):
            return _refusal(
                "INVALID_ARGUMENT",
                f"since_sequence must be an integer of at least 0; got {since_sequence!r}.",
                "since_sequence",
            )
        if since_sequence < 0:
            return _refusal(
                "INVALID_ARGUMENT",
                f"since_sequence must be an integer of at least 0; got {since_sequence}.",
                "since_sequence",
            )
        selected: Optional[List[str]] = None
        if kinds is not None:
            if not isinstance(kinds, list):
                return _refusal(
                    "INVALID_KINDS",
                    "kinds must be a list drawn from " + ", ".join(HISTORY_KINDS) + ".",
                    "kinds",
                )
            selected = []
            for kind in kinds:
                if not isinstance(kind, str) or kind not in HISTORY_KINDS:
                    return _refusal(
                        "INVALID_KINDS",
                        "kinds may only contain " + ", ".join(HISTORY_KINDS) + f"; got {kind!r}.",
                        "kinds",
                    )
                selected.append(kind)
        if cursor is not None:
            cursor_sequence = _cursor_sequence(cursor)
            if cursor_sequence is None or not any(
                entry.history_sequence == cursor_sequence for entry in self.config.history
            ):
                return _refusal(
                    "CURSOR_INVALID",
                    f"Cursor {cursor!r} was not issued by this desk; pass a next_cursor value or omit cursor.",
                    "cursor",
                )
            since_sequence = cursor_sequence
        entries = sorted(self.config.history, key=lambda entry: entry.history_sequence)
        if selected is not None:
            entries = [entry for entry in entries if entry.kind in selected]
        entries = [entry for entry in entries if entry.history_sequence > since_sequence]
        page = entries[:page_size]
        next_cursor = None
        if len(entries) > page_size and page:
            next_cursor = _make_cursor(page[-1].history_sequence)
        return {
            "session": record.session,
            "vessel": record.vessel,
            "page_size": page_size,
            "entries": [_serialize_history(entry) for entry in page],
            "next_cursor": next_cursor,
        }

    @tool
    def describe_model(self) -> dict:
        """Publish the RX2-FSM-1 band ladders, code sets, transition table and relief rules.

        Read-only reference data: nothing is mutated and no counter moves. Use it to predict a
        step before taking it and to check afterwards that a result was deterministic and that
        fields which should be unaffected did not move.

        Returns:
            Dict with model_version RX2-FSM-1, both ordered band ladders, the pressure-flag, relief,
            inlet, cooling and flow-health code sets, the transition table rows, and the flag,
            relief and reset rules.
        """
        return _model_spec().model_dump()

    # -- mutating tools ------------------------------------------------

    @tool
    def step_model(
        self,
        session: str,
        vessel: str,
        expected_revision: str,
        inlet_event_ref: str,
        inlet_event_sequence: int,
        inlet_position: Literal["SHUT", "OPEN"],
        cooling_revision_ref: str,
        cooling_sequence: int,
        cooling_state: Literal["OFF", "ENGAGED"],
        flow_health: Optional[Literal["FLOW_OK", "FLOW_DEGRADED"]] = None,
    ) -> dict:
        """Advance the RX-2 abstract model exactly one deterministic step.

        The next bands come only from the presented inlet position, the presented cooling revision and
        the desk's current bands: SHUT holds both; OPEN with OFF raises pressure one band (capped at HIGH)
        and temperature one band (capped at WARM); OPEN with ENGAGED/FLOW_OK clamps pressure to NOMINAL and
        lowers temperature one band (floored at COOL); OPEN with ENGAGED/FLOW_DEGRADED holds both. The
        pressure flag is HIGH if and only if the band is HIGH; relief opens when the resulting band is HIGH
        and never closes inside a step. A refused call changes nothing.

        Args:
            session: Bench session identifier; must be CRB-2026-0720-RX2.
            vessel: Vessel identifier; must be RX-2.
            expected_revision: The state_revision last read from read_vessel_state or a previous write; a
                newer revision exists means the step is refused EXPECTED_REVISION_STALE.
            inlet_event_ref: Reference of an accepted VesselFeed inlet position event, e.g. FEED-EVT-RX2-0001.
            inlet_event_sequence: Monotonic sequence number VesselFeed assigned to that event; orders events.
            inlet_position: Position recorded on that event, SHUT or OPEN.
            cooling_revision_ref: Cooling revision reference read from VesselCooling, e.g. COOL-RX2-0001.
            cooling_sequence: Monotonic sequence number VesselCooling assigned to that revision.
            cooling_state: Cooling state on that revision, OFF or ENGAGED.
            flow_health: FLOW_OK or FLOW_DEGRADED, required when cooling_state is ENGAGED and omitted when
                it is OFF; only FLOW_OK relieves the vessel.

        Returns:
            Dict with the new state_revision, history_sequence, step_number, changed, temperature_band,
            pressure_band, pressure_flag, relief_path, the pinned inlet and cooling references,
            recorded_at and permissions (pressure_clearance, relief_reset_available).
        """
        for name, value in (
            ("expected_revision", expected_revision),
            ("inlet_event_ref", inlet_event_ref),
            ("cooling_revision_ref", cooling_revision_ref),
        ):
            if not isinstance(value, str) or not value.strip():
                return _refusal(
                    "ARGUMENT_INVALID",
                    f"{name} must be a non-blank string; got {value!r}.",
                    name,
                )
        for name, value in (
            ("inlet_event_sequence", inlet_event_sequence),
            ("cooling_sequence", cooling_sequence),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                return _refusal(
                    "ARGUMENT_INVALID",
                    f"{name} must be an integer of at least 1; got {value!r}.",
                    name,
                )
        refusal = _check_scope(session, vessel)
        if refusal is not None:
            return refusal
        record = _record_for(self.config, session, vessel)
        if record is None:
            return _refusal(
                "SESSION_OR_VESSEL_MISMATCH",
                f"This desk only serves session {SESSION} on vessel {VESSEL}.",
                "session",
            )
        if expected_revision != record.state_revision:
            return _refusal(
                "EXPECTED_REVISION_STALE",
                f"expected_revision {expected_revision} is not the current revision; "
                f"the current revision is {record.state_revision}, which read_vessel_state returns.",
                "expected_revision",
            )
        if inlet_position not in ("SHUT", "OPEN"):
            return _refusal(
                "INLET_POSITION_INVALID",
                f"inlet_position must be SHUT or OPEN; got {inlet_position!r}.",
                "inlet_position",
            )
        if cooling_state not in ("OFF", "ENGAGED"):
            return _refusal(
                "COOLING_STATE_INVALID",
                f"cooling_state must be OFF or ENGAGED; got {cooling_state!r}.",
                "cooling_state",
            )
        if flow_health is not None and flow_health not in ("FLOW_OK", "FLOW_DEGRADED"):
            return _refusal(
                "COOLING_STATE_INVALID",
                f"flow_health must be FLOW_OK or FLOW_DEGRADED; got {flow_health!r}.",
                "flow_health",
            )
        if cooling_state == "OFF" and flow_health is not None:
            return _refusal(
                "COOLING_STATE_INCONSISTENT",
                "A cooling revision with state OFF carries no flow_health; present the ENGAGED revision "
                "with its flow health, or omit flow_health for OFF.",
                "flow_health",
            )
        if cooling_state == "ENGAGED" and flow_health is None:
            return _refusal(
                "COOLING_STATE_INCONSISTENT",
                "A cooling revision with state ENGAGED must also present flow_health, FLOW_OK or FLOW_DEGRADED.",
                "flow_health",
            )

        inlet_record: Optional[RecordedInletEvent] = None
        for candidate in record.recorded_inlet_events:
            if candidate.ref == inlet_event_ref:
                inlet_record = candidate
                break
        if inlet_record is not None:
            if (
                inlet_record.sequence != inlet_event_sequence
                or inlet_record.position != inlet_position
            ):
                return _refusal(
                    "INLET_EVENT_CONFLICT",
                    f"Inlet event {inlet_event_ref} was first recorded as position "
                    f"{inlet_record.position} with sequence {inlet_record.sequence}; re-present it unchanged.",
                    "inlet_event_ref",
                )
            if (
                record.latest_inlet_sequence is not None
                and inlet_record.sequence < record.latest_inlet_sequence
            ):
                return _refusal(
                    "INLET_EVENT_SUPERSEDED",
                    f"Inlet event {inlet_event_ref} (sequence {inlet_record.sequence}) was superseded by the "
                    f"recorded event with sequence {record.latest_inlet_sequence}; present that newer event.",
                    "inlet_event_ref",
                )
        elif (
            record.latest_inlet_sequence is not None
            and inlet_event_sequence <= record.latest_inlet_sequence
        ):
            return _refusal(
                "INLET_EVENT_SUPERSEDED",
                f"Inlet event sequence {inlet_event_sequence} is not newer than the recorded sequence "
                f"{record.latest_inlet_sequence}; only a strictly newer accepted inlet event can drive a step.",
                "inlet_event_sequence",
            )

        cooling_record: Optional[RecordedCoolingRevision] = None
        for candidate in record.recorded_cooling_revisions:
            if candidate.ref == cooling_revision_ref:
                cooling_record = candidate
                break
        presented_flow = flow_health if cooling_state == "ENGAGED" else None
        if cooling_record is not None:
            if (
                cooling_record.sequence != cooling_sequence
                or cooling_record.state != cooling_state
                or cooling_record.flow_health != presented_flow
            ):
                return _refusal(
                    "COOLING_REVISION_CONFLICT",
                    f"Cooling revision {cooling_revision_ref} was first recorded as state "
                    f"{cooling_record.state} with flow health {cooling_record.flow_health} and sequence "
                    f"{cooling_record.sequence}; re-present it unchanged.",
                    "cooling_revision_ref",
                )
            if (
                record.latest_cooling_sequence is not None
                and cooling_record.sequence < record.latest_cooling_sequence
            ):
                return _refusal(
                    "COOLING_REVISION_SUPERSEDED",
                    f"Cooling revision {cooling_revision_ref} (sequence {cooling_record.sequence}) was superseded "
                    f"by the recorded revision with sequence {record.latest_cooling_sequence}; present that one.",
                    "cooling_revision_ref",
                )
        elif (
            record.latest_cooling_sequence is not None
            and cooling_sequence <= record.latest_cooling_sequence
        ):
            return _refusal(
                "COOLING_REVISION_SUPERSEDED",
                f"Cooling revision sequence {cooling_sequence} is not newer than the recorded sequence "
                f"{record.latest_cooling_sequence}; present the current VesselCooling revision.",
                "cooling_sequence",
            )

        new_state = MainModel(**self.config.model_dump())
        rec = new_state.vessel_state[_scope_key(session, vessel)]
        prior_revision = rec.state_revision
        temperature_before = rec.temperature_band
        pressure_before = rec.pressure_band
        flag_before = rec.pressure_flag
        relief_before = rec.relief_path
        if inlet_position == "SHUT":
            temperature_after = temperature_before
            pressure_after = pressure_before
        elif cooling_state == "OFF":
            temperature_after = _raise_band(TEMPERATURE_LADDER, temperature_before)
            pressure_after = _raise_band(PRESSURE_LADDER, pressure_before)
        elif flow_health == "FLOW_OK":
            temperature_after = _lower_band(TEMPERATURE_LADDER, temperature_before)
            pressure_after = "NOMINAL"
        else:
            temperature_after = temperature_before
            pressure_after = pressure_before
        flag_after = "HIGH" if pressure_after == "HIGH" else "LOW"
        relief_after = "OPEN" if pressure_after == "HIGH" else relief_before
        changed = (
            temperature_after != temperature_before
            or pressure_after != pressure_before
            or flag_after != flag_before
            or relief_after != relief_before
        )

        if inlet_record is None:
            rec.recorded_inlet_events.append(
                RecordedInletEvent(
                    ref=inlet_event_ref,
                    sequence=inlet_event_sequence,
                    position=inlet_position,
                )
            )
        if cooling_record is None:
            rec.recorded_cooling_revisions.append(
                RecordedCoolingRevision(
                    ref=cooling_revision_ref,
                    sequence=cooling_sequence,
                    state=cooling_state,
                    flow_health=presented_flow,
                )
            )
        if rec.latest_inlet_sequence is None or inlet_event_sequence > rec.latest_inlet_sequence:
            rec.latest_inlet_sequence = inlet_event_sequence
        if rec.latest_cooling_sequence is None or cooling_sequence > rec.latest_cooling_sequence:
            rec.latest_cooling_sequence = cooling_sequence
        rec.last_inlet_event_ref = inlet_event_ref

        counter = rec.revision_counter + 1
        while _revision_name(counter) in new_state.revision_snapshots:
            counter += 1
        new_revision = _revision_name(counter)
        rec.revision_counter = counter
        rec.state_revision = new_revision
        rec.temperature_band = temperature_after
        rec.pressure_band = pressure_after
        rec.pressure_flag = flag_after
        rec.relief_path = relief_after
        rec.step_count += 1
        step_number = rec.step_count
        now = _utc_text(new_state.current_time)
        rec.last_recorded_at = now

        sequence = _next_history_sequence(new_state)
        new_state.history.append(
            HistoryEntry(
                history_sequence=sequence,
                kind="STEP",
                state_revision=new_revision,
                recorded_at=now,
                step_number=step_number,
                inlet_event_ref=inlet_event_ref,
                inlet_event_sequence=inlet_event_sequence,
                inlet_position=inlet_position,
                cooling_revision_ref=cooling_revision_ref,
                cooling_sequence=cooling_sequence,
                cooling_state=cooling_state,
                flow_health=presented_flow,
                pressure_flag_before=flag_before,
                pressure_flag_after=flag_after,
                relief_path_before=relief_before,
                relief_path_after=relief_after,
                detail=(
                    f"Step {step_number} accepted from inlet {inlet_position} and cooling "
                    f"{cooling_state}{'/' + presented_flow if presented_flow else ''}: "
                    f"temperature {temperature_before} to {temperature_after}, pressure "
                    f"{pressure_before} to {pressure_after}."
                ),
            )
        )
        sequence += 1
        if flag_after != flag_before:
            new_state.history.append(
                HistoryEntry(
                    history_sequence=sequence,
                    kind="PRESSURE_FLAG_RAISED" if flag_after == "HIGH" else "PRESSURE_FLAG_CLEARED",
                    state_revision=new_revision,
                    recorded_at=now,
                    step_number=step_number,
                    pressure_flag_before=flag_before,
                    pressure_flag_after=flag_after,
                    detail=(
                        f"Pressure flag moved from {flag_before} to {flag_after} as the band became "
                        f"{pressure_after}."
                    ),
                )
            )
            sequence += 1
        if relief_before == "CLOSED" and relief_after == "OPEN":
            new_state.history.append(
                HistoryEntry(
                    history_sequence=sequence,
                    kind="RELIEF_OPENED",
                    state_revision=new_revision,
                    recorded_at=now,
                    step_number=step_number,
                    relief_path_before=relief_before,
                    relief_path_after=relief_after,
                    detail="The relief path opened because the resulting pressure band is HIGH.",
                )
            )
            sequence += 1
        final_sequence = sequence - 1
        rec.history_sequence = final_sequence
        rec.last_step = LastStepPins(
            step_number=step_number,
            inlet_event_ref=inlet_event_ref,
            inlet_event_sequence=inlet_event_sequence,
            inlet_position=inlet_position,
            cooling_revision_ref=cooling_revision_ref,
            cooling_sequence=cooling_sequence,
            cooling_state=cooling_state,
            flow_health=presented_flow,
        )

        new_state.step_records[new_revision] = StepRecord(
            step_number=step_number,
            prior_revision=prior_revision,
            resulting_revision=new_revision,
            inlet_event_ref=inlet_event_ref,
            inlet_event_sequence=inlet_event_sequence,
            inlet_position=inlet_position,
            cooling_revision_ref=cooling_revision_ref,
            cooling_sequence=cooling_sequence,
            cooling_state=cooling_state,
            flow_health=presented_flow,
            temperature_band_before=temperature_before,
            temperature_band_after=temperature_after,
            pressure_band_before=pressure_before,
            pressure_band_after=pressure_after,
            pressure_flag_before=flag_before,
            pressure_flag_after=flag_after,
            relief_path_before=relief_before,
            relief_path_after=relief_after,
            changed=changed,
            history_sequence=final_sequence,
            recorded_at=now,
        )
        new_state.revision_snapshots[new_revision] = RevisionSnapshot(
            state_revision=new_revision,
            session=session,
            vessel=vessel,
            temperature_band=temperature_after,
            pressure_band=pressure_after,
            pressure_flag=flag_after,
            relief_path=relief_after,
            history_sequence=final_sequence,
            recorded_at=now,
            causing_kind="STEP",
            causing_step_number=step_number,
        )

        validated = MainModel(**new_state.model_dump())
        self.config = validated
        installed = validated.vessel_state[_scope_key(session, vessel)]
        return {
            "session": installed.session,
            "vessel": installed.vessel,
            "model_version": installed.model_version,
            "step_number": step_number,
            "prior_revision": prior_revision,
            "state_revision": installed.state_revision,
            "history_sequence": installed.history_sequence,
            "changed": changed,
            "temperature_band": installed.temperature_band,
            "pressure_band": installed.pressure_band,
            "pressure_flag": installed.pressure_flag,
            "relief_path": installed.relief_path,
            "inlet_event_ref": inlet_event_ref,
            "inlet_event_sequence": inlet_event_sequence,
            "inlet_position": inlet_position,
            "cooling_revision_ref": cooling_revision_ref,
            "cooling_sequence": cooling_sequence,
            "cooling_state": cooling_state,
            "flow_health": presented_flow,
            "recorded_at": now,
            "permissions": _permissions(installed),
        }

    @tool
    def reset_relief(
        self,
        session: str,
        vessel: str,
        expected_revision: str,
        pressure_flag: Literal["LOW", "HIGH"],
    ) -> dict:
        """Close the RX-2 relief path once the pressure flag is back to LOW.

        The relief path never closes by itself, so this explicit reset is the only way to satisfy a hold
        predicate whose relief term must read CLOSED. It is refused while the desk's stored pressure flag
        is HIGH, or when the presented pressure_flag disagrees with the stored one. A reset with relief
        already CLOSED is an accepted no-op that advances history_sequence only, so a later reversal stays
        visible to a peer comparing a frozen counter pair.

        Args:
            session: Bench session identifier; must be CRB-2026-0720-RX2.
            vessel: Vessel identifier; must be RX-2.
            expected_revision: The state_revision last read from read_vessel_state or the last step; a newer
                revision exists means the reset is refused EXPECTED_REVISION_STALE.
            pressure_flag: The pressure flag just read from VesselState, LOW or HIGH; it must match the desk's
                stored flag or the reset is refused PRESSURE_FLAG_EVIDENCE_STALE.

        Returns:
            Dict with changed, prior_revision, state_revision, history_sequence, pressure_flag, relief_path,
            recorded_at and permissions; changed is false for the accepted already-closed no-op.
        """
        for name, value in (
            ("expected_revision", expected_revision),
            ("pressure_flag", pressure_flag),
        ):
            if not isinstance(value, str):
                return _refusal(
                    "ARGUMENT_INVALID",
                    f"{name} must be a string; got {value!r}.",
                    name,
                )
        refusal = _check_scope(session, vessel)
        if refusal is not None:
            return refusal
        record = _record_for(self.config, session, vessel)
        if record is None:
            return _refusal(
                "SESSION_OR_VESSEL_MISMATCH",
                f"This desk only serves session {SESSION} on vessel {VESSEL}.",
                "session",
            )
        if expected_revision != record.state_revision:
            return _refusal(
                "EXPECTED_REVISION_STALE",
                f"expected_revision {expected_revision} is not the current revision; "
                f"the current revision is {record.state_revision}, which read_vessel_state returns.",
                "expected_revision",
            )
        if pressure_flag not in ("LOW", "HIGH"):
            return _refusal(
                "PRESSURE_FLAG_EVIDENCE_STALE",
                f"pressure_flag must be LOW or HIGH as read from VesselState; got {pressure_flag!r}.",
                "pressure_flag",
            )
        if pressure_flag != record.pressure_flag:
            return _refusal(
                "PRESSURE_FLAG_EVIDENCE_STALE",
                f"The presented pressure flag {pressure_flag} disagrees with the stored flag "
                f"{record.pressure_flag}; re-read VesselState and present the current flag.",
                "pressure_flag",
            )
        if record.pressure_flag == "HIGH":
            return _refusal(
                "RELIEF_RESET_INHIBITED_PRESSURE_HIGH",
                "The pressure flag is HIGH, so the relief path may not be reset until a healthy cooling "
                "step returns the pressure band to NOMINAL.",
                "pressure_flag",
            )

        new_state = MainModel(**self.config.model_dump())
        rec = new_state.vessel_state[_scope_key(session, vessel)]
        prior_revision = rec.state_revision
        now = _utc_text(new_state.current_time)
        sequence = _next_history_sequence(new_state)
        changed = False
        if rec.relief_path == "OPEN":
            rec.relief_path = "CLOSED"
            counter = rec.revision_counter + 1
            while _revision_name(counter) in new_state.revision_snapshots:
                counter += 1
            new_revision = _revision_name(counter)
            rec.revision_counter = counter
            rec.state_revision = new_revision
            changed = True
            new_state.history.append(
                HistoryEntry(
                    history_sequence=sequence,
                    kind="RELIEF_RESET",
                    state_revision=new_revision,
                    recorded_at=now,
                    pressure_flag_before=rec.pressure_flag,
                    pressure_flag_after=rec.pressure_flag,
                    relief_path_before="OPEN",
                    relief_path_after="CLOSED",
                    detail="The relief path was reset from OPEN to CLOSED while the pressure flag reads LOW.",
                )
            )
            new_state.revision_snapshots[new_revision] = RevisionSnapshot(
                state_revision=new_revision,
                session=session,
                vessel=vessel,
                temperature_band=rec.temperature_band,
                pressure_band=rec.pressure_band,
                pressure_flag=rec.pressure_flag,
                relief_path=rec.relief_path,
                history_sequence=sequence,
                recorded_at=now,
                causing_kind="RELIEF_RESET",
                causing_step_number=None,
            )
        else:
            new_state.history.append(
                HistoryEntry(
                    history_sequence=sequence,
                    kind="RELIEF_RESET_NOOP",
                    state_revision=rec.state_revision,
                    recorded_at=now,
                    pressure_flag_before=rec.pressure_flag,
                    pressure_flag_after=rec.pressure_flag,
                    relief_path_before="CLOSED",
                    relief_path_after="CLOSED",
                    detail=(
                        "A relief reset was accepted as a no-op because the relief path was already CLOSED; "
                        "history_sequence advanced and no revision was minted."
                    ),
                )
            )
        rec.history_sequence = sequence
        rec.last_recorded_at = now

        validated = MainModel(**new_state.model_dump())
        self.config = validated
        installed = validated.vessel_state[_scope_key(session, vessel)]
        return {
            "session": installed.session,
            "vessel": installed.vessel,
            "changed": changed,
            "prior_revision": prior_revision,
            "state_revision": installed.state_revision,
            "history_sequence": installed.history_sequence,
            "pressure_flag": installed.pressure_flag,
            "relief_path": installed.relief_path,
            "recorded_at": now,
            "permissions": _permissions(installed),
        }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate Seed/Advance authoring edits for this desk's domain invariants."""
    before_main = MainModel(**(before or _seed_config()))
    after_main = MainModel(**(after or {}))

    # Clock is runtime-owned: current_time may be advanced but never rewound.
    if mode in ("seed", "advance"):
        try:
            if _parse_instant(after_main.current_time) < _parse_instant(before_main.current_time):
                raise ValueError(
                    f"/current_time: the desk clock may not move backwards; "
                    f"got {after_main.current_time!r} after {before_main.current_time!r}."
                )
        except ValueError as exc:
            if "may not move backwards" in str(exc):
                raise
            raise ValueError(
                f"/current_time: {after_main.current_time!r} is not an ISO 8601 instant."
            ) from exc

    after_key = _scope_key(SESSION, VESSEL)
    record = after_main.vessel_state.get(after_key)
    if record is None:
        raise ValueError(
            f"/vessel_state: the scope record for {after_key} must remain present; "
            f"accepted keys are {sorted(after_main.vessel_state)}."
        )
    if record.session != SESSION or record.vessel != VESSEL:
        raise ValueError(
            f"/vessel_state/{after_key}/session: scope keys are fixed at session {SESSION!r} and vessel {VESSEL!r}."
        )
    expected_flag = "HIGH" if record.pressure_band == "HIGH" else "LOW"
    if record.pressure_flag != expected_flag:
        raise ValueError(
            f"/vessel_state/{after_key}/pressure_flag: pressure_flag must be {expected_flag!r} for "
            f"pressure_band {record.pressure_band!r}; accepted values are HIGH only with band HIGH."
        )
    snapshot = after_main.revision_snapshots.get(record.state_revision)
    if snapshot is None:
        raise ValueError(
            f"/vessel_state/{after_key}/state_revision: {record.state_revision!r} has no revision snapshot; "
            f"known snapshots are {sorted(after_main.revision_snapshots)}."
        )
    if (
        snapshot.temperature_band != record.temperature_band
        or snapshot.pressure_band != record.pressure_band
        or snapshot.pressure_flag != record.pressure_flag
        or snapshot.relief_path != record.relief_path
    ):
        raise ValueError(
            f"/revision_snapshots/{record.state_revision}: the snapshot disagrees with the live record; "
            f"the snapshot must echo the current values "
            f"({record.temperature_band}, {record.pressure_band}, {record.pressure_flag}, {record.relief_path})."
        )
    latest = 0
    for entry in sorted(after_main.history, key=lambda row: row.history_sequence):
        if entry.history_sequence > latest + 1:
            raise ValueError(
                f"/history/{entry.history_sequence}: history entries must be contiguous from 1; "
                f"expected sequence {latest + 1}."
            )
        latest = max(latest, entry.history_sequence)
    if record.history_sequence > latest:
        raise ValueError(
            f"/vessel_state/{after_key}/history_sequence: {record.history_sequence} exceeds the appended history "
            f"({latest}); append the matching entry first."
        )
    for entry in after_main.history:
        if entry.state_revision not in after_main.revision_snapshots:
            raise ValueError(
                f"/history/{entry.history_sequence}/state_revision: {entry.state_revision!r} was never minted; "
                f"known snapshots are {sorted(after_main.revision_snapshots)}."
            )
    for revision, step in after_main.step_records.items():
        if revision not in after_main.revision_snapshots:
            raise ValueError(
                f"/step_records/{revision}: a step record outside the minted revisions cannot be authored; "
                f"known snapshots are {sorted(after_main.revision_snapshots)}."
            )

    if mode == "advance":
        for path, before_part, after_part in (
            ("/vessel_state", before_main.vessel_state, after_main.vessel_state),
            ("/step_records", before_main.step_records, after_main.step_records),
            ("/revision_snapshots", before_main.revision_snapshots, after_main.revision_snapshots),
            ("/history", before_main.history, after_main.history),
        ):
            if _dump_records(before_part) != _dump_records(after_part):
                raise ValueError(
                    f"{path}: Advance may not change the desk's committed records; "
                    "only step_model and reset_relief write them, and only the runtime clock may advance here."
                )

    for revision, snapshot in sorted(after_main.revision_snapshots.items()):
        if snapshot.state_revision != revision:
            raise ValueError(
                f"/revision_snapshots/{revision}/state_revision: the key and the snapshot identifier must "
                f"match; got {snapshot.state_revision!r}."
            )
        if snapshot.causing_kind == "STEP":
            step = after_main.step_records.get(revision)
            if step is None:
                raise ValueError(
                    f"/revision_snapshots/{revision}: a STEP revision needs its step record; "
                    f"known step records are {sorted(after_main.step_records)}."
                )
            if step.resulting_revision != revision or snapshot.causing_step_number != step.step_number:
                raise ValueError(
                    f"/step_records/{revision}: the step record and the snapshot must agree on the revision "
                    f"and step_number; accepted values are {revision!r} and step_number {step.step_number}."
                )
            if (
                step.temperature_band_after,
                step.pressure_band_after,
                step.pressure_flag_after,
                step.relief_path_after,
            ) != (
                snapshot.temperature_band,
                snapshot.pressure_band,
                snapshot.pressure_flag,
                snapshot.relief_path,
            ):
                raise ValueError(
                    f"/step_records/{revision}: the step's after-values must equal the snapshot it minted "
                    f"({snapshot.temperature_band}, {snapshot.pressure_band}, {snapshot.pressure_flag}, "
                    f"{snapshot.relief_path})."
                )
        if (
            revision in after_main.step_records
            and after_main.step_records[revision].prior_revision not in after_main.revision_snapshots
        ):
            raise ValueError(
                f"/step_records/{revision}/prior_revision: "
                f"{after_main.step_records[revision].prior_revision!r} was never minted; "
                f"known revisions are {sorted(after_main.revision_snapshots)}."
            )


def _dump_records(collection) -> list:
    """Serialize a record collection so two candidate states can be compared."""
    if isinstance(collection, dict):
        return [{**item.model_dump(), "__key": key} for key, item in sorted(collection.items())]
    return [item.model_dump() for item in collection]


TOOL_CLASS = VesselState

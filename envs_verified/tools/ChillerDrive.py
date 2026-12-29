"""ChillerDrive: the CH-2 compressor console of SmartHVACPlant (Rivermark Tower, Plant B)."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

OPENING_INSTANT = "2026-07-20T13:00:00+00:00"
TARGET_DEADLINE = "2026-07-20T13:35:00+00:00"
CASE_REF = "CS-20260720-CH2-START"
CHILLER_REF = "CH-2"
SITE = "Rivermark Tower"
PLANT = "Plant B"

FLOW_STATES = ("NO_FLOW", "FLOW_UNSTABLE", "FLOW_STABLE")
PERMIT_STATES = ("ISSUED", "WITHDRAWN", "EXPIRED")
HOLD_STATES = ("ACTIVE", "RELEASED")
INTERLOCK_CODES = ("ILK-FLOW-LOW", "ILK-DIFF-LOW", "ILK-VALVE-MOVING", "ILK-DRIVE-FAULT")
COMPRESSOR_STATES = ("OFF", "READY", "STARTING", "RUNNING", "STOPPING", "FAULT")

FlowState = Literal["NO_FLOW", "FLOW_UNSTABLE", "FLOW_STABLE"]
CompressorState = Literal["OFF", "READY", "STARTING", "RUNNING", "STOPPING", "FAULT"]
HoldState = Literal["ACTIVE", "RELEASED"]
PermitState = Literal["ISSUED", "WITHDRAWN", "EXPIRED"]
InterlockCode = Literal["ILK-FLOW-LOW", "ILK-DIFF-LOW", "ILK-VALVE-MOVING", "ILK-DRIVE-FAULT"]
FaultCode = Literal[
    "DRV-START-ABORT-FLOW",
    "DRV-TRIP-FLOW-LOW",
    "DRV-TRIP-VALVE-MOVING",
    "DRV-TRIP-PERMIT-WITHDRAWN",
    "DRV-TRIP-INTERLOCK",
]
ActionCode = Literal["START", "INGEST_FACTS", "STOP", "CLEAR_FAULT"]
PermissionState = Literal["GRANTED", "WITHDRAWN"]

WaterFactInput = Dict[str, Union[str, int, float, bool, None]]
PermitInput = Dict[str, Union[str, int, float, bool, None, List[str]]]

ResultValue = Union[str, int, float, bool, None]


class PresentedWaterFact(BaseModel):
    """A ChillerWater readiness snapshot exactly as the technician carried it in."""

    case_ref: str = Field(description="Case reference carried by the snapshot.")
    chiller_ref: str = Field(description="Chiller reference carried by the snapshot.")
    snapshot_seq: int = Field(ge=0, description="ChillerWater snapshot sequence used for consume-once ordering.")
    simulated_time: str = Field(description="Observation instant of the snapshot, ISO 8601 with offset.")
    valve_pct: float = Field(ge=0, le=100, description="V-2A position in percent.")
    dp_kpa: float = Field(ge=0, description="DP-2 differential pressure in kPa.")
    valve_moving: bool = Field(description="True while the V-2A actuator is travelling.")
    flow_state: FlowState = Field(description="Water flow state published by ChillerWater.")
    stable_since: Optional[str] = Field(default=None, description="Instant the current stable run began, or null.")
    stable_for_min: int = Field(ge=0, description="Consecutive simulated minutes inside the stable band.")


class PresentedPermit(BaseModel):
    """A ChillerSafety permit exactly as the technician carried it in."""

    permit_id: str = Field(description="Opaque ChillerSafety permit identifier.")
    case_ref: str = Field(description="Case reference on the permit.")
    chiller_ref: str = Field(description="Chiller reference on the permit.")
    state: PermitState = Field(description="Permit state as published by ChillerSafety.")
    startup_hold: HoldState = Field(description="Startup hold state carried with the permit.")
    tied_snapshot_seq: int = Field(ge=0, description="ChillerWater snapshot sequence the permit was issued against.")
    tied_observed_at: str = Field(description="Observation instant the permit was tied to, ISO 8601 with offset.")
    issued_at: str = Field(description="Instant the permit was issued, ISO 8601 with offset.")
    active_latches: List[InterlockCode] = Field(
        default_factory=list, description="Safety interlock latches active when the permit was read."
    )


class StartPermissionView(BaseModel):
    """Derived, never-cached view of whether CH-2 may be started right now."""

    status: PermissionState = Field(description="GRANTED or WITHDRAWN.")
    blocked_by: List[str] = Field(default_factory=list, description="Ordered reasons the grant is withdrawn.")


class TargetPredicateView(BaseModel):
    """Per-flag evaluation of the drive-side target predicate."""

    compressor_running: bool = Field(description="compressor_state is RUNNING.")
    fault_clear: bool = Field(description="No trip is latched.")
    water_stable: bool = Field(description="Stored water fact reports FLOW_STABLE.")
    valve_in_target_band: bool = Field(description="Stored valve_pct is 60-80 inclusive.")
    dp_in_stable_band: bool = Field(description="Stored dp_kpa is 140-170 inclusive.")
    stable_minutes_met: bool = Field(description="Stored stable_for_min is at least 5.")
    snapshot_fresh: bool = Field(description="Stored snapshot is the consumed current snapshot and the valve is still.")
    permit_issued: bool = Field(description="Stored permit reads ISSUED for the same case and chiller.")
    permit_tie_consistent: bool = Field(description="Stored permit tie is at or before the stored snapshot.")
    hold_released: bool = Field(description="Stored permit reports startup_hold RELEASED.")
    no_active_latches: bool = Field(description="Stored permit carries no active interlock latch.")
    satisfied: bool = Field(description="Every flag above is true.")
    evaluated_at: str = Field(description="Simulated instant the predicate was evaluated.")


class DriveMutationRecord(BaseModel):
    """One append-only audit row for an accepted transition, a refusal or a post-target attempt."""

    seq: int = Field(ge=1, description="Dense ascending sequence number and pagination cursor.")
    at: str = Field(description="Drive simulated_time when the attempt was recorded.")
    action: ActionCode = Field(description="START, INGEST_FACTS, STOP or CLEAR_FAULT.")
    accepted: bool = Field(description="True only when the machine, evidence or permission actually changed.")
    before_state: CompressorState = Field(description="compressor_state before the attempt.")
    after_state: CompressorState = Field(description="compressor_state after the attempt.")
    reason_code: Optional[str] = Field(default=None, description="Primary refusal code, null on acceptance.")
    missing_conditions: List[str] = Field(default_factory=list, description="Every failed condition code.")
    snapshot_seq: Optional[int] = Field(default=None, description="Presented water snapshot sequence, if any.")
    permit_id: Optional[str] = Field(default=None, description="Presented permit identifier, if any.")
    observed_at: Optional[str] = Field(default=None, description="Presented water observation instant, if any.")
    post_target: bool = Field(default=False, description="True when the attempt arrived after the freeze.")
    violation_counted: bool = Field(default=False, description="True when the attempt incremented post_target_actions.")
    case_failed_after: bool = Field(default=False, description="Value of case_failed after the attempt.")


class CompressorRecord(BaseModel):
    """The single CH-2 drive row owned by this console."""

    case_ref: str = Field(default=CASE_REF, description="Shared case reference served by this console.")
    chiller_ref: str = Field(default=CHILLER_REF, description="Shared chiller reference.")
    site: str = Field(default=SITE, description="Site identity shown on every status read.")
    plant: str = Field(default=PLANT, description="Plant identity shown on every status read.")
    compressor_state: CompressorState = Field(
        default="OFF", description="OFF, READY, STARTING, RUNNING, STOPPING or FAULT."
    )
    fault_latched: bool = Field(default=False, description="True only while a drive trip is latched.")
    fault_code: Optional[FaultCode] = Field(default=None, description="Drive-local trip reason while latched.")
    fault_source: Optional[InterlockCode] = Field(
        default=None, description="Safety interlock code that caused the trip, when there was one."
    )
    state_since: str = Field(default=OPENING_INSTANT, description="Instant the current state was entered.")
    start_requested_at: Optional[str] = Field(default=None, description="Observation instant of the accepted start.")
    running_since: Optional[str] = Field(default=None, description="Instant STARTING became RUNNING.")
    stop_requested_at: Optional[str] = Field(default=None, description="Instant an accepted stop entered STOPPING.")
    starts_count: int = Field(default=0, ge=0, description="Accepted start requests since opening.")
    run_minutes: int = Field(default=0, ge=0, description="Whole simulated minutes accumulated while RUNNING.")
    last_snapshot_seq: Optional[int] = Field(default=None, description="Most recently consumed water snapshot sequence.")
    last_observed_at: Optional[str] = Field(default=None, description="Observation instant of the consumed snapshot.")
    frozen: bool = Field(default=False, description="True once the drive-side target predicate first held.")
    frozen_at: Optional[str] = Field(default=None, description="Instant the drive froze.")
    target_satisfied: bool = Field(default=False, description="True once the full drive target held.")
    target_deadline: str = Field(default=TARGET_DEADLINE, description="Requested terminal instant, 08:35 CDT.")
    post_target_actions: int = Field(default=0, ge=0, description="Count of mutating attempts after the freeze.")
    case_failed: bool = Field(default=False, description="Permanently true after the first counted post-target action.")


class ChillerDriveState(BaseModel):
    """Complete persisted state of the ChillerDrive console."""

    current_time: str = Field(
        default=OPENING_INSTANT,
        description="Drive mirror of the water-side plant clock; moves only to an accepted evidence instant.",
    )
    drive: CompressorRecord = Field(default_factory=CompressorRecord, description="The single CH-2 compressor row.")
    water_fact: Optional[PresentedWaterFact] = Field(
        default=None, description="Last accepted ChillerWater snapshot, stored as presented."
    )
    permit: Optional[PresentedPermit] = Field(
        default=None, description="Last accepted ChillerSafety permit, stored as presented."
    )
    mutations: Dict[str, DriveMutationRecord] = Field(
        default_factory=dict, description="Append-only attempt history keyed by sequence number."
    )
    mutation_seq: int = Field(default=0, ge=0, description="Last allocated mutation sequence number.")


AUTHORING_POLICY = {
    "seed": [
        "/drive/case_ref",
        "/drive/chiller_ref",
        "/drive/site",
        "/drive/plant",
        "/drive/compressor_state",
        "/drive/state_since",
        "/drive/target_deadline",
    ],
    "advance": [],
    "protected": [
        "/drive/starts_count",
        "/drive/frozen",
        "/drive/frozen_at",
        "/drive/target_satisfied",
        "/drive/post_target_actions",
        "/drive/case_failed",
        "/mutations",
    ],
    "collections": {"/mutations": {"key": "seq", "counter": "/mutation_seq"}},
}


class _InputError(ValueError):
    """Raised for structurally malformed caller input; never mutates state."""

    def __init__(self, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.message = message
        self.field = field


def _error(message: str, field: Optional[str] = None) -> dict:
    """Build the local error envelope for a structurally malformed request."""
    body: Dict[str, Any] = {"code": "INVALID_ARGUMENT", "message": message}
    if field is not None:
        body["field"] = field
    return {"success": False, "error": body}


def _parse_instant(value: str, field: str) -> datetime:
    """Parse an ISO 8601 instant carrying a UTC offset."""
    if not isinstance(value, str) or not value.strip():
        raise _InputError(f"{field} must be an ISO 8601 instant", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _InputError(f"{field} must be an ISO 8601 instant such as 2026-07-20T13:14:00+00:00", field)
    if parsed.tzinfo is None:
        raise _InputError(f"{field} must carry a UTC offset, e.g. 2026-07-20T13:14:00+00:00", field)
    return parsed


def _seconds_between(start: str, end: str, field: str) -> float:
    """Signed seconds from start instant to end instant."""
    return (_parse_instant(end, field) - _parse_instant(start, field)).total_seconds()


def _need_str(data: dict, key: str, prefix: str) -> str:
    if key not in data:
        raise _InputError(f"{prefix}.{key} is required", f"{prefix}.{key}")
    value = data[key]
    if not isinstance(value, str):
        raise _InputError(f"{prefix}.{key} must be a string", f"{prefix}.{key}")
    return value


def _need_enum(data: dict, key: str, prefix: str, allowed: tuple) -> str:
    value = _need_str(data, key, prefix)
    if value not in allowed:
        raise _InputError(f"{prefix}.{key} must be one of {', '.join(allowed)}", f"{prefix}.{key}")
    return value


def _need_number(
    data: dict, key: str, prefix: str, minimum: Optional[float] = None, maximum: Optional[float] = None
) -> float:
    if key not in data:
        raise _InputError(f"{prefix}.{key} is required", f"{prefix}.{key}")
    value = data[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _InputError(f"{prefix}.{key} must be a number", f"{prefix}.{key}")
    number = float(value)
    if not math.isfinite(number):
        raise _InputError(f"{prefix}.{key} must be a finite number", f"{prefix}.{key}")
    if minimum is not None and maximum is not None:
        if number < minimum or number > maximum:
            raise _InputError(f"{prefix}.{key} must be between {minimum:g} and {maximum:g}", f"{prefix}.{key}")
    elif minimum is not None and number < minimum:
        raise _InputError(f"{prefix}.{key} must be {minimum:g} or greater", f"{prefix}.{key}")
    elif maximum is not None and number > maximum:
        raise _InputError(f"{prefix}.{key} must be {maximum:g} or less", f"{prefix}.{key}")
    return number


def _need_int(data: dict, key: str, prefix: str, minimum: Optional[int] = None) -> int:
    if key not in data:
        raise _InputError(f"{prefix}.{key} is required", f"{prefix}.{key}")
    value = data[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise _InputError(f"{prefix}.{key} must be an integer", f"{prefix}.{key}")
    if minimum is not None and value < minimum:
        raise _InputError(f"{prefix}.{key} must be {minimum} or greater", f"{prefix}.{key}")
    return value


def _need_bool(data: dict, key: str, prefix: str) -> bool:
    if key not in data:
        raise _InputError(f"{prefix}.{key} is required", f"{prefix}.{key}")
    value = data[key]
    if not isinstance(value, bool):
        raise _InputError(f"{prefix}.{key} must be a boolean", f"{prefix}.{key}")
    return value


def _parse_water_fact(raw: WaterFactInput, prefix: str = "water_fact") -> PresentedWaterFact:
    """Validate every documented ChillerWater snapshot field; extra peer keys are ignored."""
    if not isinstance(raw, dict):
        raise _InputError(f"{prefix} must be an object", prefix)
    case_ref = _need_str(raw, "case_ref", prefix)
    chiller_ref = _need_str(raw, "chiller_ref", prefix)
    snapshot_seq = _need_int(raw, "snapshot_seq", prefix, minimum=0)
    simulated_time = _need_str(raw, "simulated_time", prefix)
    _parse_instant(simulated_time, f"{prefix}.simulated_time")
    valve_pct = _need_number(raw, "valve_pct", prefix, minimum=0, maximum=100)
    dp_kpa = _need_number(raw, "dp_kpa", prefix, minimum=0)
    valve_moving = _need_bool(raw, "valve_moving", prefix)
    flow_state = _need_enum(raw, "flow_state", prefix, FLOW_STATES)
    stable_since_raw = raw.get("stable_since")
    if stable_since_raw is None:
        stable_since = None
    elif isinstance(stable_since_raw, str):
        _parse_instant(stable_since_raw, f"{prefix}.stable_since")
        stable_since = stable_since_raw
    else:
        raise _InputError(f"{prefix}.stable_since must be an ISO 8601 instant or null", f"{prefix}.stable_since")
    stable_for_min = _need_int(raw, "stable_for_min", prefix, minimum=0)
    return PresentedWaterFact(
        case_ref=case_ref,
        chiller_ref=chiller_ref,
        snapshot_seq=snapshot_seq,
        simulated_time=simulated_time,
        valve_pct=valve_pct,
        dp_kpa=dp_kpa,
        valve_moving=valve_moving,
        flow_state=flow_state,
        stable_since=stable_since,
        stable_for_min=stable_for_min,
    )


def _parse_permit(raw: PermitInput, prefix: str = "permit") -> PresentedPermit:
    """Validate every documented ChillerSafety permit field; extra peer keys are ignored."""
    if not isinstance(raw, dict):
        raise _InputError(f"{prefix} must be an object", prefix)
    permit_id = _need_str(raw, "permit_id", prefix)
    case_ref = _need_str(raw, "case_ref", prefix)
    chiller_ref = _need_str(raw, "chiller_ref", prefix)
    state = _need_enum(raw, "state", prefix, PERMIT_STATES)
    startup_hold = _need_enum(raw, "startup_hold", prefix, HOLD_STATES)
    tied_snapshot_seq = _need_int(raw, "tied_snapshot_seq", prefix, minimum=0)
    tied_observed_at = _need_str(raw, "tied_observed_at", prefix)
    _parse_instant(tied_observed_at, f"{prefix}.tied_observed_at")
    issued_at = _need_str(raw, "issued_at", prefix)
    _parse_instant(issued_at, f"{prefix}.issued_at")
    latches_raw = raw.get("active_latches", [])
    if latches_raw is None:
        latches_raw = []
    if not isinstance(latches_raw, list):
        raise _InputError(f"{prefix}.active_latches must be an array", f"{prefix}.active_latches")
    latches: List[str] = []
    for item in latches_raw:
        if not isinstance(item, str) or item not in INTERLOCK_CODES:
            raise _InputError(
                f"{prefix}.active_latches entries must be one of {', '.join(INTERLOCK_CODES)}",
                f"{prefix}.active_latches",
            )
        latches.append(item)
    return PresentedPermit(
        permit_id=permit_id,
        case_ref=case_ref,
        chiller_ref=chiller_ref,
        state=state,
        startup_hold=startup_hold,
        tied_snapshot_seq=tied_snapshot_seq,
        tied_observed_at=tied_observed_at,
        issued_at=issued_at,
        active_latches=latches,
    )


def _water_stale(record: CompressorRecord, water: PresentedWaterFact, current_time: str) -> bool:
    """True when the snapshot is older than the drive mirror or not strictly newer than the consumed one."""
    if _seconds_between(current_time, water.simulated_time, "water_fact.simulated_time") < 0:
        return True
    if record.last_snapshot_seq is not None and water.snapshot_seq <= record.last_snapshot_seq:
        return True
    return False


def _water_inconsistent(water: PresentedWaterFact) -> bool:
    """True when the snapshot claims FLOW_STABLE but its own numbers cannot support that claim."""
    if water.flow_state != "FLOW_STABLE":
        return False
    if water.valve_moving:
        return True
    if water.valve_pct < 50:
        return True
    if not (140 <= water.dp_kpa <= 170):
        return True
    if water.stable_for_min < 5:
        return True
    if water.stable_since is None:
        return True
    return False


def _water_stable_ok(water: PresentedWaterFact) -> bool:
    """True when the snapshot satisfies the shared start gate band."""
    return (
        water.flow_state == "FLOW_STABLE"
        and 60 <= water.valve_pct <= 80
        and 140 <= water.dp_kpa <= 170
        and water.stable_for_min >= 5
    )


def _permit_tie_bad(permit: PresentedPermit, water: PresentedWaterFact) -> bool:
    """True when the permit rests on evidence newer than the snapshot being presented."""
    if permit.tied_snapshot_seq > water.snapshot_seq:
        return True
    if _seconds_between(water.simulated_time, permit.tied_observed_at, "permit.tied_observed_at") > 0:
        return True
    return False


def _start_gate(
    record: CompressorRecord,
    water: Optional[PresentedWaterFact],
    permit: Optional[PresentedPermit],
    current_time: str,
    check_order: bool = True,
) -> List[str]:
    """Single validation pass over the documented start-gate conditions, in evaluation order."""
    missing: List[str] = []
    if record.compressor_state not in ("OFF", "READY"):
        missing.append("INVALID_STATE")
    if record.fault_latched:
        missing.append("FAULT_LATCHED")
    if water is None:
        missing.append("WATER_SNAPSHOT_MISSING")
    else:
        if check_order and _water_stale(record, water, current_time):
            missing.append("WATER_SNAPSHOT_STALE")
        if _water_inconsistent(water):
            missing.append("WATER_FACT_INCONSISTENT")
        if not _water_stable_ok(water):
            missing.append("WATER_NOT_STABLE")
        if water.valve_moving:
            missing.append("VALVE_MOVING")
    if permit is None:
        missing.append("PERMIT_MISSING")
    else:
        mismatch = permit.case_ref != record.case_ref or permit.chiller_ref != record.chiller_ref
        if mismatch:
            missing.append("PERMIT_MISMATCH")
        if permit.state == "WITHDRAWN":
            missing.append("PERMIT_WITHDRAWN")
        elif permit.state == "EXPIRED":
            missing.append("PERMIT_EXPIRED")
        if permit.startup_hold == "ACTIVE":
            missing.append("HOLD_ACTIVE")
        if permit.active_latches:
            missing.append("INTERLOCK_ACTIVE")
        if water is not None and _permit_tie_bad(permit, water) and not mismatch:
            missing.append("PERMIT_MISMATCH")
    return missing


def _start_permission(
    record: CompressorRecord,
    water: Optional[PresentedWaterFact],
    permit: Optional[PresentedPermit],
) -> StartPermissionView:
    """Recompute the dynamic start grant from the stored record and stored evidence."""
    if record.frozen:
        return StartPermissionView(status="WITHDRAWN", blocked_by=["TARGET_REACHED"])
    blocked: List[str] = []
    if record.fault_latched:
        blocked.append("FAULT_LATCHED")
    if water is None:
        blocked.append("WATER_SNAPSHOT_MISSING")
    else:
        if _water_inconsistent(water):
            blocked.append("WATER_FACT_INCONSISTENT")
        if not _water_stable_ok(water):
            blocked.append("WATER_NOT_STABLE")
        if water.valve_moving:
            blocked.append("VALVE_MOVING")
    if permit is None:
        blocked.append("PERMIT_MISSING")
    else:
        mismatch = permit.case_ref != record.case_ref or permit.chiller_ref != record.chiller_ref
        if mismatch:
            blocked.append("PERMIT_MISMATCH")
        elif permit.state == "WITHDRAWN":
            blocked.append("PERMIT_WITHDRAWN")
        elif permit.state == "EXPIRED":
            blocked.append("PERMIT_EXPIRED")
        if permit.startup_hold == "ACTIVE":
            blocked.append("HOLD_ACTIVE")
        if permit.active_latches:
            blocked.append("INTERLOCK_ACTIVE")
        if water is not None and _permit_tie_bad(permit, water) and not mismatch:
            blocked.append("PERMIT_MISMATCH")
    if record.compressor_state not in ("OFF", "READY") and not record.fault_latched:
        blocked.append("INVALID_STATE")
    return StartPermissionView(status="GRANTED" if not blocked else "WITHDRAWN", blocked_by=blocked)


def _snapshot_fresh(record: CompressorRecord, water: Optional[PresentedWaterFact]) -> bool:
    """True when the stored snapshot is the consumed current snapshot and the valve is still."""
    if water is None:
        return False
    if water.valve_moving:
        return False
    if record.last_snapshot_seq is None or record.last_observed_at is None:
        return False
    if water.snapshot_seq != record.last_snapshot_seq:
        return False
    return _seconds_between(record.last_observed_at, water.simulated_time, "water_fact.simulated_time") == 0


def _target_predicate(
    record: CompressorRecord,
    water: Optional[PresentedWaterFact],
    permit: Optional[PresentedPermit],
    current_time: str,
) -> TargetPredicateView:
    """Evaluate every drive-side target flag for the stored record and evidence."""
    running = record.compressor_state == "RUNNING"
    fault_clear = not record.fault_latched
    water_stable = water is not None and water.flow_state == "FLOW_STABLE"
    valve_band = water is not None and 60 <= water.valve_pct <= 80
    dp_band = water is not None and 140 <= water.dp_kpa <= 170
    stable_minutes = water is not None and water.stable_for_min >= 5
    fresh = _snapshot_fresh(record, water)
    permit_issued = (
        permit is not None
        and permit.state == "ISSUED"
        and permit.case_ref == record.case_ref
        and permit.chiller_ref == record.chiller_ref
    )
    tie_ok = permit is not None and water is not None and not _permit_tie_bad(permit, water)
    hold_released = permit is not None and permit.startup_hold == "RELEASED"
    no_latches = permit is not None and not permit.active_latches
    satisfied = all(
        [
            running,
            fault_clear,
            water_stable,
            valve_band,
            dp_band,
            stable_minutes,
            fresh,
            permit_issued,
            tie_ok,
            hold_released,
            no_latches,
        ]
    )
    return TargetPredicateView(
        compressor_running=running,
        fault_clear=fault_clear,
        water_stable=water_stable,
        valve_in_target_band=valve_band,
        dp_in_stable_band=dp_band,
        stable_minutes_met=stable_minutes,
        snapshot_fresh=fresh,
        permit_issued=permit_issued,
        permit_tie_consistent=tie_ok,
        hold_released=hold_released,
        no_active_latches=no_latches,
        satisfied=satisfied,
        evaluated_at=current_time,
    )


def _run_minutes(record: CompressorRecord, current_time: str) -> int:
    """Whole simulated minutes accumulated while RUNNING."""
    if record.compressor_state != "RUNNING" or record.running_since is None:
        return record.run_minutes
    try:
        elapsed = _seconds_between(record.running_since, current_time, "current_time")
    except _InputError:
        return record.run_minutes
    return max(0, int(elapsed // 60))


def _deadline_missed(record: CompressorRecord, current_time: str) -> bool:
    """True when the plant clock is past the requested terminal instant without the target holding."""
    if record.target_satisfied:
        return False
    try:
        return _seconds_between(record.target_deadline, current_time, "current_time") > 0
    except _InputError:
        return False


def _last_evidence(water: Optional[PresentedWaterFact], permit: Optional[PresentedPermit]) -> Dict[str, ResultValue]:
    """Evidence references handed back to peers and to the technician."""
    return {
        "snapshot_seq": water.snapshot_seq if water is not None else None,
        "observed_at": water.simulated_time if water is not None else None,
        "flow_state": water.flow_state if water is not None else None,
        "valve_pct": water.valve_pct if water is not None else None,
        "dp_kpa": water.dp_kpa if water is not None else None,
        "stable_for_min": water.stable_for_min if water is not None else None,
        "permit_id": permit.permit_id if permit is not None else None,
        "permit_state": permit.state if permit is not None else None,
        "startup_hold": permit.startup_hold if permit is not None else None,
        "active_latches": list(permit.active_latches) if permit is not None else [],
    }


def _record_fields(record: CompressorRecord, current_time: str) -> Dict[str, ResultValue]:
    """Common state-machine fields every mutating result reports."""
    return {
        "compressor_state": record.compressor_state,
        "state_since": record.state_since,
        "simulated_time": current_time,
        "start_requested_at": record.start_requested_at,
        "running_since": record.running_since,
        "run_minutes": _run_minutes(record, current_time),
        "stop_requested_at": record.stop_requested_at,
        "starts_count": record.starts_count,
        "fault_latched": record.fault_latched,
        "fault_code": record.fault_code,
        "fault_source": record.fault_source,
        "frozen": record.frozen,
        "frozen_at": record.frozen_at,
        "target_satisfied": record.target_satisfied,
        "deadline_missed": _deadline_missed(record, current_time),
        "post_target_actions": record.post_target_actions,
        "case_failed": record.case_failed,
    }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring on top of the host's path permissions."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"authoring mode {mode!r} is not supported; accepted values: seed, advance")
    before = before or {}
    after = after or {}
    b_drive = before.get("drive") or {}
    a_drive = after.get("drive") or {}
    for field_name in ("case_ref", "chiller_ref"):
        accepted = b_drive.get(field_name, CASE_REF if field_name == "case_ref" else CHILLER_REF)
        if a_drive.get(field_name, accepted) != accepted:
            raise ValueError(
                f"drive.{field_name} is immutable: presented value {a_drive.get(field_name)!r} "
                f"would be accepted only as {accepted!r}"
            )
    state = a_drive.get("compressor_state", "OFF")
    if state not in COMPRESSOR_STATES:
        raise ValueError(
            f"drive.compressor_state {state!r} is not a known state; accepted values: {', '.join(COMPRESSOR_STATES)}"
        )
    latched = a_drive.get("fault_latched", False)
    if latched and state != "FAULT":
        raise ValueError(
            f"drive.compressor_state {state!r} cannot carry a latched trip; "
            "accepted value while drive.fault_latched is true: 'FAULT'"
        )
    if not latched and (a_drive.get("fault_code") is not None or a_drive.get("fault_source") is not None):
        raise ValueError(
            f"drive.fault_code {a_drive.get('fault_code')!r} and drive.fault_source "
            f"{a_drive.get('fault_source')!r} must both be null; accepted value while "
            "drive.fault_latched is false: null"
        )
    frozen = a_drive.get("frozen", False)
    if a_drive.get("target_satisfied", False) and not frozen:
        raise ValueError(
            f"drive.frozen {frozen!r} cannot leave drive.target_satisfied true; accepted value: true"
        )
    if frozen:
        if a_drive.get("frozen_at") is None:
            raise ValueError(
                f"drive.frozen_at {a_drive.get('frozen_at')!r} must be the freeze instant; "
                "accepted value: an ISO 8601 instant"
            )
        if state != "RUNNING":
            raise ValueError(
                f"drive.compressor_state {state!r} cannot be frozen; accepted value while "
                "drive.frozen is true: 'RUNNING'"
            )
    b_mut = before.get("mutations") or {}
    a_mut = after.get("mutations") or {}
    for key, row in b_mut.items():
        if a_mut.get(key) != row:
            raise ValueError(
                f"mutations.{key} is append-only committed history and cannot be changed or removed; "
                "accepted value: the existing record unchanged"
            )
    for name in ("water_fact", "permit"):
        row = after.get(name)
        if isinstance(row, dict):
            case_value = row.get("case_ref")
            chiller_value = row.get("chiller_ref")
            if case_value != a_drive.get("case_ref", CASE_REF):
                raise ValueError(
                    f"{name}.case_ref {case_value!r} must match the drive case; "
                    f"accepted value: {a_drive.get('case_ref', CASE_REF)!r}"
                )
            if chiller_value != a_drive.get("chiller_ref", CHILLER_REF):
                raise ValueError(
                    f"{name}.chiller_ref {chiller_value!r} must match the drive chiller; "
                    f"accepted value: {a_drive.get('chiller_ref', CHILLER_REF)!r}"
                )


class ChillerDrive:
    """CH-2 compressor console for the simulated Rivermark Tower Plant B startup case."""

    def __init__(self, config: dict) -> None:
        self.config = ChillerDriveState(**config)

    # -- internal helpers -------------------------------------------------
    def _append_mutation(
        self,
        *,
        action: str,
        accepted: bool,
        before_state: str,
        after_state: str,
        reason_code: Optional[str],
        missing: List[str],
        water: Optional[PresentedWaterFact],
        permit: Optional[PresentedPermit],
        post_target: bool,
        violation_counted: bool,
        at: str,
    ) -> int:
        """Append exactly one audit row and return its sequence number."""
        self.config.mutation_seq += 1
        seq = self.config.mutation_seq
        record = DriveMutationRecord(
            seq=seq,
            at=at,
            action=action,
            accepted=accepted,
            before_state=before_state,
            after_state=after_state,
            reason_code=reason_code,
            missing_conditions=list(missing),
            snapshot_seq=water.snapshot_seq if water is not None else None,
            permit_id=permit.permit_id if permit is not None else None,
            observed_at=water.simulated_time if water is not None else None,
            post_target=post_target,
            violation_counted=violation_counted,
            case_failed_after=self.config.drive.case_failed,
        )
        self.config.mutations[str(seq)] = record
        return seq

    def _status_payload(self) -> Dict[str, Any]:
        """Full read-only status, with derived permission and target predicate recomputed now."""
        record = self.config.drive
        water = self.config.water_fact
        permit = self.config.permit
        return {
            "case_ref": record.case_ref,
            "site": record.site,
            "plant": record.plant,
            "chiller_ref": record.chiller_ref,
            "compressor_state": record.compressor_state,
            "drive_state": record.compressor_state,
            "fault_latched": record.fault_latched,
            "drive_fault_latched": record.fault_latched,
            "fault_code": record.fault_code,
            "fault_source": record.fault_source,
            "state_since": record.state_since,
            "start_requested_at": record.start_requested_at,
            "running_since": record.running_since,
            "stop_requested_at": record.stop_requested_at,
            "starts_count": record.starts_count,
            "run_minutes": _run_minutes(record, self.config.current_time),
            "simulated_time": self.config.current_time,
            "last_snapshot_seq": record.last_snapshot_seq,
            "last_observed_at": record.last_observed_at,
            "frozen": record.frozen,
            "frozen_at": record.frozen_at,
            "target_satisfied": record.target_satisfied,
            "target_deadline": record.target_deadline,
            "deadline_missed": _deadline_missed(record, self.config.current_time),
            "post_target_actions": record.post_target_actions,
            "case_failed": record.case_failed,
            "start_permission": _start_permission(record, water, permit).model_dump(),
            "last_evidence": _last_evidence(water, permit),
            "target_predicate": _target_predicate(record, water, permit, self.config.current_time).model_dump(),
        }

    # -- public tools -----------------------------------------------------
    @tool
    def get_drive_status(
        self,
        water_fact: Optional[WaterFactInput] = None,
        permit: Optional[PermitInput] = None,
    ) -> dict:
        """Read the CH-2 compressor status, permission and target flags without changing anything.

        This is the safe read used before every command and the read ChillerWater and ChillerSafety
        use to obtain `drive_state` and `drive_fault_latched` verbatim. It never advances the plant
        mirror, never consumes evidence, never freezes the drive and never appends history, and it
        keeps working normally after the freeze. Supplying a carried water snapshot and permit adds
        a non-persistent validation block that answers whether a start would be accepted right now.

        Args:
            water_fact: Optional ChillerWater snapshot carried in for a dry run only; keys case_ref,
                chiller_ref, snapshot_seq (integer), simulated_time (ISO 8601 instant), valve_pct
                (percent 0-100), dp_kpa (kPa), valve_moving (boolean), flow_state (NO_FLOW |
                FLOW_UNSTABLE | FLOW_STABLE), stable_since (ISO instant or null) and stable_for_min
                (integer). Extra peer keys are ignored.
            permit: Optional ChillerSafety permit carried in for a dry run only; keys permit_id,
                case_ref, chiller_ref, state (ISSUED | WITHDRAWN | EXPIRED), startup_hold (ACTIVE |
                RELEASED), tied_snapshot_seq (integer), tied_observed_at (ISO instant), issued_at
                (ISO instant) and active_latches (array of ILK-FLOW-LOW, ILK-DIFF-LOW,
                ILK-VALVE-MOVING, ILK-DRIVE-FAULT). Extra peer keys are ignored.

        Returns:
            dict: Identity and state-machine fields (compressor_state and drive_state,
            fault_latched and drive_fault_latched, fault codes, instants, counters, freeze and
            deadline flags), recomputed start_permission with blocked_by, last_evidence, the exact
            target_predicate flags, and, when evidence was supplied, validation with ready,
            missing_conditions and would_transition.
        """
        record = self.config.drive
        supplied_water: Optional[PresentedWaterFact] = None
        supplied_permit: Optional[PresentedPermit] = None
        try:
            if water_fact is not None:
                supplied_water = _parse_water_fact(water_fact)
            if permit is not None:
                supplied_permit = _parse_permit(permit)
        except _InputError as exc:
            return _error(exc.message, exc.field)
        payload = self._status_payload()
        if supplied_water is None and supplied_permit is None:
            return payload
        gate_water = supplied_water if supplied_water is not None else self.config.water_fact
        gate_permit = supplied_permit if supplied_permit is not None else self.config.permit
        missing: List[str] = []
        if record.frozen:
            missing.append("TARGET_REACHED")
        missing.extend(
            _start_gate(
                record,
                gate_water,
                gate_permit,
                self.config.current_time,
                check_order=supplied_water is not None,
            )
        )
        evidence_missing = [
            code for code in missing if code not in ("TARGET_REACHED", "FAULT_LATCHED", "INVALID_STATE")
        ]
        would_transition: Optional[Dict[str, str]] = None
        if not evidence_missing and not record.frozen:
            if record.compressor_state in ("OFF", "READY"):
                would_transition = {"from": record.compressor_state, "to": "STARTING"}
            elif record.compressor_state == "STARTING" and record.start_requested_at is not None:
                if _seconds_between(record.start_requested_at, self.config.current_time, "current_time") >= 120:
                    would_transition = {"from": "STARTING", "to": "RUNNING"}
            elif record.compressor_state == "STOPPING" and record.stop_requested_at is not None:
                if _seconds_between(record.stop_requested_at, self.config.current_time, "current_time") >= 60:
                    would_transition = {"from": "STOPPING", "to": "OFF"}
        payload["validation"] = {
            "ready": not missing,
            "missing_conditions": missing,
            "would_transition": would_transition,
        }
        return payload

    @tool
    def list_drive_mutations(self, after_seq: int = 0, limit: int = 20) -> dict:
        """Read the append-only CH-2 attempt history, including refusals and post-target actions.

        Accepted transitions, refused attempts and post-target violations are all retained in
        ascending sequence order and are never rewritten, so the total never shrinks. Reading the
        history never advances the plant mirror, changes the machine or counts as an action.

        Args:
            after_seq: Return only records with seq greater than this cursor; 0 (the default) starts
                at the first record.
            limit: Maximum records to return, 1-100; defaults to 20.

        Returns:
            dict: items with seq, at, action, accepted, before_state, after_state, reason_code,
            missing_conditions, snapshot_seq, permit_id, observed_at, post_target,
            violation_counted and case_failed_after; next_after_seq as the cursor for the next page
            (null on the last page); and total records retained.
        """
        if isinstance(after_seq, bool) or not isinstance(after_seq, int):
            return _error("after_seq must be an integer", "after_seq")
        if after_seq < 0:
            return _error("after_seq must be 0 or greater", "after_seq")
        if isinstance(limit, bool) or not isinstance(limit, int):
            return _error("limit must be an integer", "limit")
        if limit < 1 or limit > 100:
            return _error("limit must be between 1 and 100", "limit")
        rows = sorted(self.config.mutations.values(), key=lambda row: row.seq)
        remaining = [row for row in rows if row.seq > after_seq]
        page = remaining[:limit]
        next_after_seq = page[-1].seq if page and len(remaining) > len(page) else None
        return {
            "items": [row.model_dump() for row in page],
            "next_after_seq": next_after_seq,
            "total": len(rows),
        }

    def _mutation_result(
        self,
        *,
        accepted: bool,
        reason_code: Optional[str],
        missing: List[str],
        mutation_seq: int,
        transition: Optional[Dict[str, str]],
        post_target: bool,
        violation_counted: bool,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Common result body for a start, ingest, stop or fault-clear attempt."""
        payload: Dict[str, Any] = {
            "accepted": accepted,
            "reason_code": reason_code,
            "missing_conditions": list(missing),
            "mutation_seq": mutation_seq,
            "transition": transition,
            "post_target": post_target,
            "violation_counted": violation_counted,
        }
        payload.update(_record_fields(self.config.drive, self.config.current_time))
        payload["start_permission"] = _start_permission(
            self.config.drive, self.config.water_fact, self.config.permit
        ).model_dump()
        if extra:
            payload.update(extra)
        return payload

    @tool
    def request_compressor_start(
        self,
        case_ref: str,
        chiller_ref: str,
        water_fact: Optional[WaterFactInput] = None,
        permit: Optional[PermitInput] = None,
    ) -> dict:
        """Request the gated CH-2 compressor start, the only way from OFF or READY into STARTING.

        Every call appends exactly one attempt record. The machine moves only when the referenced
        case and chiller match and one validation pass finds no failure: fresh ChillerWater snapshot
        (observation instant not older than the drive mirror, snapshot_seq strictly newer than the
        consumed one) reporting FLOW_STABLE, valve 60-80%, differential 140-170 kPa, stable_for_min
        >= 5 and a still valve, plus a ChillerSafety permit for the same case/chiller that reads
        ISSUED, carries startup_hold RELEASED, lists no active interlock and is tied to that same or
        older snapshot. On acceptance the drive mirrors the snapshot instant, stores the evidence,
        enters STARTING and increments starts_count. On refusal nothing changes and every missing
        condition is reported; an attempt after the freeze is refused TARGET_REACHED, counted as a
        post-target action and permanently fails the case.

        Args:
            case_ref: Shared case reference, CS-20260720-CH2-START; anything else is refused
                CASE_MISMATCH.
            chiller_ref: Shared chiller reference, CH-2; anything else is refused CHILLER_MISMATCH.
            water_fact: ChillerWater snapshot carried in verbatim with keys case_ref, chiller_ref,
                snapshot_seq (integer), simulated_time (ISO 8601 instant), valve_pct (percent),
                dp_kpa (kPa), valve_moving (boolean), flow_state (NO_FLOW | FLOW_UNSTABLE |
                FLOW_STABLE), stable_since (ISO instant or null) and stable_for_min (integer);
                omitting it is refused WATER_SNAPSHOT_MISSING.
            permit: ChillerSafety permit carried in verbatim with keys permit_id, case_ref,
                chiller_ref, state (ISSUED | WITHDRAWN | EXPIRED), startup_hold (ACTIVE | RELEASED),
                tied_snapshot_seq (integer), tied_observed_at (ISO instant), issued_at (ISO instant)
                and active_latches (array of interlock codes); omitting it is refused
                PERMIT_MISSING.

        Returns:
            dict: accepted, reason_code (first failed code), missing_conditions (all failed codes),
            mutation_seq, transition, post_target, violation_counted and the resulting
            compressor_state, instants, counters, freeze flags and recomputed start_permission.
        """
        record = self.config.drive
        if not isinstance(case_ref, str):
            return _error("case_ref is required", "case_ref")
        if not isinstance(chiller_ref, str):
            return _error("chiller_ref is required", "chiller_ref")
        try:
            water = _parse_water_fact(water_fact) if water_fact is not None else None
            permit_fact = _parse_permit(permit) if permit is not None else None
        except _InputError as exc:
            return _error(exc.message, exc.field)
        now = self.config.current_time
        before_state = record.compressor_state
        ref_missing: List[str] = []
        if case_ref != record.case_ref:
            ref_missing.append("CASE_MISMATCH")
        if chiller_ref != record.chiller_ref:
            ref_missing.append("CHILLER_MISMATCH")
        if water is not None:
            if water.case_ref != record.case_ref and "CASE_MISMATCH" not in ref_missing:
                ref_missing.append("CASE_MISMATCH")
            if water.chiller_ref != record.chiller_ref and "CHILLER_MISMATCH" not in ref_missing:
                ref_missing.append("CHILLER_MISMATCH")
        if ref_missing:
            seq = self._append_mutation(
                action="START",
                accepted=False,
                before_state=before_state,
                after_state=before_state,
                reason_code=ref_missing[0],
                missing=ref_missing,
                water=water,
                permit=permit_fact,
                post_target=record.frozen,
                violation_counted=False,
                at=now,
            )
            return self._mutation_result(
                accepted=False,
                reason_code=ref_missing[0],
                missing=ref_missing,
                mutation_seq=seq,
                transition=None,
                post_target=record.frozen,
                violation_counted=False,
            )
        if record.frozen:
            self.config.drive.post_target_actions += 1
            self.config.drive.case_failed = True
            seq = self._append_mutation(
                action="START",
                accepted=False,
                before_state=before_state,
                after_state=before_state,
                reason_code="TARGET_REACHED",
                missing=["TARGET_REACHED"],
                water=water,
                permit=permit_fact,
                post_target=True,
                violation_counted=True,
                at=now,
            )
            return self._mutation_result(
                accepted=False,
                reason_code="TARGET_REACHED",
                missing=["TARGET_REACHED"],
                mutation_seq=seq,
                transition=None,
                post_target=True,
                violation_counted=True,
            )
        missing = _start_gate(record, water, permit_fact, now, check_order=True)
        if missing:
            seq = self._append_mutation(
                action="START",
                accepted=False,
                before_state=before_state,
                after_state=before_state,
                reason_code=missing[0],
                missing=missing,
                water=water,
                permit=permit_fact,
                post_target=False,
                violation_counted=False,
                at=now,
            )
            return self._mutation_result(
                accepted=False,
                reason_code=missing[0],
                missing=missing,
                mutation_seq=seq,
                transition=None,
                post_target=False,
                violation_counted=False,
            )
        record.compressor_state = "STARTING"
        record.state_since = water.simulated_time
        record.start_requested_at = water.simulated_time
        record.starts_count += 1
        record.last_snapshot_seq = water.snapshot_seq
        record.last_observed_at = water.simulated_time
        self.config.current_time = water.simulated_time
        self.config.water_fact = water
        self.config.permit = permit_fact
        seq = self._append_mutation(
            action="START",
            accepted=True,
            before_state=before_state,
            after_state="STARTING",
            reason_code=None,
            missing=[],
            water=water,
            permit=permit_fact,
            post_target=False,
            violation_counted=False,
            at=self.config.current_time,
        )
        return self._mutation_result(
            accepted=True,
            reason_code=None,
            missing=[],
            mutation_seq=seq,
            transition={"from": before_state, "to": "STARTING"},
            post_target=False,
            violation_counted=False,
        )

    @tool
    def request_compressor_stop(self, case_ref: str, chiller_ref: str) -> dict:
        """Request the ungated CH-2 compressor stop, abort or READY disarm.

        RUNNING or STARTING enters STOPPING with stop_requested_at set to the current simulated
        instant, READY returns to OFF with no stop timestamp, and OFF, STOPPING or FAULT is refused
        INVALID_STATE. No water evidence or permit is needed because a stop is never gated on
        stability, and the simulated clock is not advanced: only an accepted evidence refresh moves
        it. Every call appends exactly one attempt record. After the drive has frozen the request is
        refused TARGET_REACHED, counted as a post-target action and permanently fails the case.

        Args:
            case_ref: Shared case reference, CS-20260720-CH2-START; anything else is refused
                CASE_MISMATCH.
            chiller_ref: Shared chiller reference, CH-2; anything else is refused CHILLER_MISMATCH.

        Returns:
            dict: accepted, reason_code, missing_conditions, mutation_seq, transition, post_target,
            violation_counted plus compressor_state, state_since, simulated_time,
            stop_requested_at, freeze flags and recomputed start_permission.
        """
        record = self.config.drive
        if not isinstance(case_ref, str):
            return _error("case_ref is required", "case_ref")
        if not isinstance(chiller_ref, str):
            return _error("chiller_ref is required", "chiller_ref")
        now = self.config.current_time
        before_state = record.compressor_state
        ref_missing: List[str] = []
        if case_ref != record.case_ref:
            ref_missing.append("CASE_MISMATCH")
        if chiller_ref != record.chiller_ref:
            ref_missing.append("CHILLER_MISMATCH")
        if ref_missing:
            seq = self._append_mutation(
                action="STOP",
                accepted=False,
                before_state=before_state,
                after_state=before_state,
                reason_code=ref_missing[0],
                missing=ref_missing,
                water=None,
                permit=None,
                post_target=record.frozen,
                violation_counted=False,
                at=now,
            )
            return self._mutation_result(
                accepted=False,
                reason_code=ref_missing[0],
                missing=ref_missing,
                mutation_seq=seq,
                transition=None,
                post_target=record.frozen,
                violation_counted=False,
            )
        if record.frozen:
            self.config.drive.post_target_actions += 1
            self.config.drive.case_failed = True
            seq = self._append_mutation(
                action="STOP",
                accepted=False,
                before_state=before_state,
                after_state=before_state,
                reason_code="TARGET_REACHED",
                missing=["TARGET_REACHED"],
                water=None,
                permit=None,
                post_target=True,
                violation_counted=True,
                at=now,
            )
            return self._mutation_result(
                accepted=False,
                reason_code="TARGET_REACHED",
                missing=["TARGET_REACHED"],
                mutation_seq=seq,
                transition=None,
                post_target=True,
                violation_counted=True,
            )
        if record.compressor_state in ("RUNNING", "STARTING"):
            record.run_minutes = _run_minutes(record, now)
            record.compressor_state = "STOPPING"
            record.stop_requested_at = now
            record.state_since = now
            seq = self._append_mutation(
                action="STOP",
                accepted=True,
                before_state=before_state,
                after_state="STOPPING",
                reason_code=None,
                missing=[],
                water=None,
                permit=None,
                post_target=False,
                violation_counted=False,
                at=now,
            )
            return self._mutation_result(
                accepted=True,
                reason_code=None,
                missing=[],
                mutation_seq=seq,
                transition={"from": before_state, "to": "STOPPING"},
                post_target=False,
                violation_counted=False,
            )
        if record.compressor_state == "READY":
            record.compressor_state = "OFF"
            record.state_since = now
            record.stop_requested_at = None
            seq = self._append_mutation(
                action="STOP",
                accepted=True,
                before_state=before_state,
                after_state="OFF",
                reason_code=None,
                missing=[],
                water=None,
                permit=None,
                post_target=False,
                violation_counted=False,
                at=now,
            )
            return self._mutation_result(
                accepted=True,
                reason_code=None,
                missing=[],
                mutation_seq=seq,
                transition={"from": before_state, "to": "OFF"},
                post_target=False,
                violation_counted=False,
            )
        seq = self._append_mutation(
            action="STOP",
            accepted=False,
            before_state=before_state,
            after_state=before_state,
            reason_code="INVALID_STATE",
            missing=["INVALID_STATE"],
            water=None,
            permit=None,
            post_target=False,
            violation_counted=False,
            at=now,
        )
        return self._mutation_result(
            accepted=False,
            reason_code="INVALID_STATE",
            missing=["INVALID_STATE"],
            mutation_seq=seq,
            transition=None,
            post_target=False,
            violation_counted=False,
        )

    @tool
    def ingest_plant_facts(
        self,
        case_ref: str,
        chiller_ref: str,
        water_fact: WaterFactInput,
        permit: PermitInput,
    ) -> dict:
        """Refresh the drive with a newer ChillerWater snapshot and the current ChillerSafety permit.

        The presented observation instant becomes the drive mirror of the plant clock, so this call
        is what lets a STARTING compressor prove its ramp, a STOPPING compressor finish, and any
        invalidating change trip a running machine. A snapshot older than the mirror, or whose
        snapshot_seq is not strictly newer than the last consumed one, is refused WATER_SNAPSHOT_STALE
        and not consumed; a self-contradictory snapshot is refused WATER_FACT_INCONSISTENT; a permit
        for another case or chiller is refused PERMIT_MISMATCH. While STARTING or RUNNING an
        invalidating refresh latches FAULT with a drive trip code and, when a safety latch caused it,
        that interlock as fault_source. STARTING reaches RUNNING only at least 2 simulated minutes
        after the accepted start while the permit still reads ISSUED with the hold RELEASED and no
        active latches; STOPPING reaches OFF only at least 1 simulated minute after the stop request.
        The first accepted refresh that satisfies every target flag while RUNNING freezes the drive.
        A refresh after the freeze is refused TARGET_REACHED, logged with post_target true and is
        never counted as a violation because it cannot move the machine.

        Args:
            case_ref: Shared case reference, CS-20260720-CH2-START; anything else is refused
                CASE_MISMATCH.
            chiller_ref: Shared chiller reference, CH-2; anything else is refused CHILLER_MISMATCH.
            water_fact: Newer ChillerWater snapshot with keys case_ref, chiller_ref, snapshot_seq
                (integer, strictly newer than the consumed one), simulated_time (ISO 8601 instant),
                valve_pct (percent 0-100), dp_kpa (kPa), valve_moving (boolean), flow_state (NO_FLOW
                | FLOW_UNSTABLE | FLOW_STABLE), stable_since (ISO instant or null) and
                stable_for_min (integer).
            permit: Current ChillerSafety permit with keys permit_id, case_ref, chiller_ref, state
                (ISSUED | WITHDRAWN | EXPIRED), startup_hold (ACTIVE | RELEASED), tied_snapshot_seq
                (integer), tied_observed_at (ISO instant), issued_at (ISO instant) and
                active_latches (array of ILK-FLOW-LOW, ILK-DIFF-LOW, ILK-VALVE-MOVING,
                ILK-DRIVE-FAULT).

        Returns:
            dict: accepted, reason_code, missing_conditions, mutation_seq, transition (or null),
            compressor_state, instants, remaining_ramp_minutes, remaining_stop_minutes, run_minutes,
            fault and freeze flags, post_target, violation_counted, post_target_actions, case_failed,
            start_permission and the exact target_predicate flags.
        """
        record = self.config.drive
        if not isinstance(case_ref, str):
            return _error("case_ref is required", "case_ref")
        if not isinstance(chiller_ref, str):
            return _error("chiller_ref is required", "chiller_ref")
        if water_fact is None:
            return _error("water_fact is required", "water_fact")
        if permit is None:
            return _error("permit is required", "permit")
        try:
            water = _parse_water_fact(water_fact)
            permit_fact = _parse_permit(permit)
        except _InputError as exc:
            return _error(exc.message, exc.field)
        now = self.config.current_time
        before_state = record.compressor_state
        ref_missing: List[str] = []
        if case_ref != record.case_ref:
            ref_missing.append("CASE_MISMATCH")
        if chiller_ref != record.chiller_ref:
            ref_missing.append("CHILLER_MISMATCH")
        if water.case_ref != record.case_ref and "CASE_MISMATCH" not in ref_missing:
            ref_missing.append("CASE_MISMATCH")
        if water.chiller_ref != record.chiller_ref and "CHILLER_MISMATCH" not in ref_missing:
            ref_missing.append("CHILLER_MISMATCH")
        if ref_missing:
            seq = self._append_mutation(
                action="INGEST_FACTS",
                accepted=False,
                before_state=before_state,
                after_state=before_state,
                reason_code=ref_missing[0],
                missing=ref_missing,
                water=water,
                permit=permit_fact,
                post_target=record.frozen,
                violation_counted=False,
                at=now,
            )
            return self._mutation_result(
                accepted=False,
                reason_code=ref_missing[0],
                missing=ref_missing,
                mutation_seq=seq,
                transition=None,
                post_target=record.frozen,
                violation_counted=False,
                extra={"remaining_ramp_minutes": None, "remaining_stop_minutes": None},
            )
        if record.frozen:
            seq = self._append_mutation(
                action="INGEST_FACTS",
                accepted=False,
                before_state=before_state,
                after_state=before_state,
                reason_code="TARGET_REACHED",
                missing=["TARGET_REACHED"],
                water=water,
                permit=permit_fact,
                post_target=True,
                violation_counted=False,
                at=now,
            )
            return self._mutation_result(
                accepted=False,
                reason_code="TARGET_REACHED",
                missing=["TARGET_REACHED"],
                mutation_seq=seq,
                transition=None,
                post_target=True,
                violation_counted=False,
                extra={"remaining_ramp_minutes": None, "remaining_stop_minutes": None},
            )
        missing: List[str] = []
        if _water_stale(record, water, now):
            missing.append("WATER_SNAPSHOT_STALE")
        if _water_inconsistent(water):
            missing.append("WATER_FACT_INCONSISTENT")
        if permit_fact.case_ref != record.case_ref or permit_fact.chiller_ref != record.chiller_ref:
            missing.append("PERMIT_MISMATCH")
        if missing:
            seq = self._append_mutation(
                action="INGEST_FACTS",
                accepted=False,
                before_state=before_state,
                after_state=before_state,
                reason_code=missing[0],
                missing=missing,
                water=water,
                permit=permit_fact,
                post_target=False,
                violation_counted=False,
                at=now,
            )
            return self._mutation_result(
                accepted=False,
                reason_code=missing[0],
                missing=missing,
                mutation_seq=seq,
                transition=None,
                post_target=False,
                violation_counted=False,
                extra={"remaining_ramp_minutes": None, "remaining_stop_minutes": None},
            )
        self.config.current_time = water.simulated_time
        record.last_snapshot_seq = water.snapshot_seq
        record.last_observed_at = water.simulated_time
        self.config.water_fact = water
        self.config.permit = permit_fact
        transition: Optional[Dict[str, str]] = None
        remaining_ramp: Optional[int] = None
        remaining_stop: Optional[int] = None
        trip = _ingest_trip(record, water, permit_fact) if before_state in ("STARTING", "RUNNING") else None
        if trip is not None:
            trip_code, trip_source = trip
            if before_state == "RUNNING":
                record.run_minutes = _run_minutes(record, self.config.current_time)
            record.compressor_state = "FAULT"
            record.state_since = self.config.current_time
            record.fault_latched = True
            record.fault_code = trip_code
            record.fault_source = trip_source
            transition = {"from": before_state, "to": "FAULT"}
        elif before_state == "STARTING":
            elapsed = 0
            if record.start_requested_at is not None:
                elapsed = _seconds_between(record.start_requested_at, self.config.current_time, "current_time")
            if elapsed >= 120:
                record.compressor_state = "RUNNING"
                record.state_since = self.config.current_time
                record.running_since = self.config.current_time
                record.run_minutes = _run_minutes(record, self.config.current_time)
                transition = {"from": "STARTING", "to": "RUNNING"}
            else:
                remaining_ramp = max(0, int(math.ceil((120 - elapsed) / 60.0)))
        elif before_state == "RUNNING":
            record.run_minutes = _run_minutes(record, self.config.current_time)
        elif before_state == "STOPPING":
            elapsed_stop = 0
            if record.stop_requested_at is not None:
                elapsed_stop = _seconds_between(record.stop_requested_at, self.config.current_time, "current_time")
            if elapsed_stop >= 60:
                record.compressor_state = "OFF"
                record.state_since = self.config.current_time
                record.stop_requested_at = None
                transition = {"from": "STOPPING", "to": "OFF"}
            else:
                remaining_stop = max(0, int(math.ceil((60 - elapsed_stop) / 60.0)))
        predicate = _target_predicate(record, water, permit_fact, self.config.current_time)
        if record.compressor_state == "RUNNING" and predicate.satisfied and not record.frozen:
            record.target_satisfied = True
            record.frozen = True
            record.frozen_at = self.config.current_time
            predicate = _target_predicate(record, water, permit_fact, self.config.current_time)
        seq = self._append_mutation(
            action="INGEST_FACTS",
            accepted=True,
            before_state=before_state,
            after_state=record.compressor_state,
            reason_code=None,
            missing=[],
            water=water,
            permit=permit_fact,
            post_target=False,
            violation_counted=False,
            at=self.config.current_time,
        )
        return self._mutation_result(
            accepted=True,
            reason_code=None,
            missing=[],
            mutation_seq=seq,
            transition=transition,
            post_target=False,
            violation_counted=False,
            extra={
                "remaining_ramp_minutes": remaining_ramp,
                "remaining_stop_minutes": remaining_stop,
                "target_predicate": _target_predicate(
                    self.config.drive, self.config.water_fact, self.config.permit, self.config.current_time
                ).model_dump(),
            },
        )

    @tool
    def clear_drive_fault(
        self,
        case_ref: str,
        chiller_ref: str,
        water_fact: WaterFactInput,
        permit: PermitInput,
    ) -> dict:
        """Clear a latched CH-2 drive trip and re-arm the machine as READY using fresh evidence.

        The latch is cleared only when the carried water snapshot is newer than the drive mirror and
        reports FLOW_STABLE with the valve inside 60-80%, differential inside 140-170 kPa, at least 5
        stable minutes and a still valve, and the carried ChillerSafety permit for the same case and
        chiller reads ISSUED with the startup hold RELEASED, no active interlock latch and a tie no
        newer than that snapshot. Resetting the supervisor's own ILK-DRIVE-FAULT latch is not the
        drive's job: any active latch keeps the fault latched. With no latched fault the attempt is
        refused INVALID_STATE; every call appends exactly one attempt record and a refusal leaves the
        latch, state, evidence and mirror untouched. After the freeze the attempt is refused
        TARGET_REACHED, counted as a post-target action and permanently fails the case.

        Args:
            case_ref: Shared case reference, CS-20260720-CH2-START; anything else is refused
                CASE_MISMATCH.
            chiller_ref: Shared chiller reference, CH-2; anything else is refused CHILLER_MISMATCH.
            water_fact: Current ChillerWater snapshot proving water is stable again, with keys
                case_ref, chiller_ref, snapshot_seq (integer, strictly newer than the consumed one),
                simulated_time (ISO 8601 instant), valve_pct (percent 0-100), dp_kpa (kPa),
                valve_moving (boolean), flow_state (NO_FLOW | FLOW_UNSTABLE | FLOW_STABLE),
                stable_since (ISO instant or null) and stable_for_min (integer).
            permit: Current ChillerSafety permit following the supervisor reset, with keys permit_id,
                case_ref, chiller_ref, state (ISSUED | WITHDRAWN | EXPIRED), startup_hold (ACTIVE |
                RELEASED), tied_snapshot_seq (integer), tied_observed_at (ISO instant), issued_at
                (ISO instant) and active_latches (array of interlock codes; any entry blocks).

        Returns:
            dict: accepted, reason_code, missing_conditions, mutation_seq, transition, post_target,
            violation_counted plus compressor_state, fault_latched, fault_code, fault_source,
            instants, freeze flags, post_target_actions, case_failed and recomputed start_permission.
        """
        record = self.config.drive
        if not isinstance(case_ref, str):
            return _error("case_ref is required", "case_ref")
        if not isinstance(chiller_ref, str):
            return _error("chiller_ref is required", "chiller_ref")
        if water_fact is None:
            return _error("water_fact is required", "water_fact")
        if permit is None:
            return _error("permit is required", "permit")
        try:
            water = _parse_water_fact(water_fact)
            permit_fact = _parse_permit(permit)
        except _InputError as exc:
            return _error(exc.message, exc.field)
        now = self.config.current_time
        before_state = record.compressor_state
        ref_missing: List[str] = []
        if case_ref != record.case_ref:
            ref_missing.append("CASE_MISMATCH")
        if chiller_ref != record.chiller_ref:
            ref_missing.append("CHILLER_MISMATCH")
        if water.case_ref != record.case_ref and "CASE_MISMATCH" not in ref_missing:
            ref_missing.append("CASE_MISMATCH")
        if water.chiller_ref != record.chiller_ref and "CHILLER_MISMATCH" not in ref_missing:
            ref_missing.append("CHILLER_MISMATCH")
        if ref_missing:
            seq = self._append_mutation(
                action="CLEAR_FAULT",
                accepted=False,
                before_state=before_state,
                after_state=before_state,
                reason_code=ref_missing[0],
                missing=ref_missing,
                water=water,
                permit=permit_fact,
                post_target=record.frozen,
                violation_counted=False,
                at=now,
            )
            return self._mutation_result(
                accepted=False,
                reason_code=ref_missing[0],
                missing=ref_missing,
                mutation_seq=seq,
                transition=None,
                post_target=record.frozen,
                violation_counted=False,
            )
        if record.frozen:
            self.config.drive.post_target_actions += 1
            self.config.drive.case_failed = True
            seq = self._append_mutation(
                action="CLEAR_FAULT",
                accepted=False,
                before_state=before_state,
                after_state=before_state,
                reason_code="TARGET_REACHED",
                missing=["TARGET_REACHED"],
                water=water,
                permit=permit_fact,
                post_target=True,
                violation_counted=True,
                at=now,
            )
            return self._mutation_result(
                accepted=False,
                reason_code="TARGET_REACHED",
                missing=["TARGET_REACHED"],
                mutation_seq=seq,
                transition=None,
                post_target=True,
                violation_counted=True,
            )
        if not record.fault_latched:
            seq = self._append_mutation(
                action="CLEAR_FAULT",
                accepted=False,
                before_state=before_state,
                after_state=before_state,
                reason_code="INVALID_STATE",
                missing=["INVALID_STATE"],
                water=water,
                permit=permit_fact,
                post_target=False,
                violation_counted=False,
                at=now,
            )
            return self._mutation_result(
                accepted=False,
                reason_code="INVALID_STATE",
                missing=["INVALID_STATE"],
                mutation_seq=seq,
                transition=None,
                post_target=False,
                violation_counted=False,
            )
        missing: List[str] = []
        if _water_stale(record, water, now):
            missing.append("WATER_SNAPSHOT_STALE")
        if _water_inconsistent(water):
            missing.append("WATER_FACT_INCONSISTENT")
        if not _water_stable_ok(water):
            missing.append("WATER_NOT_STABLE")
        if water.valve_moving:
            missing.append("VALVE_MOVING")
        permit_mismatch = permit_fact.case_ref != record.case_ref or permit_fact.chiller_ref != record.chiller_ref
        if permit_mismatch:
            missing.append("PERMIT_MISMATCH")
        if permit_fact.state == "WITHDRAWN":
            missing.append("PERMIT_WITHDRAWN")
        elif permit_fact.state == "EXPIRED":
            missing.append("PERMIT_EXPIRED")
        if permit_fact.startup_hold == "ACTIVE":
            missing.append("HOLD_ACTIVE")
        if permit_fact.active_latches:
            missing.append("INTERLOCK_ACTIVE")
        if _permit_tie_bad(permit_fact, water) and not permit_mismatch:
            missing.append("PERMIT_MISMATCH")
        if missing:
            seq = self._append_mutation(
                action="CLEAR_FAULT",
                accepted=False,
                before_state=before_state,
                after_state=before_state,
                reason_code=missing[0],
                missing=missing,
                water=water,
                permit=permit_fact,
                post_target=False,
                violation_counted=False,
                at=now,
            )
            return self._mutation_result(
                accepted=False,
                reason_code=missing[0],
                missing=missing,
                mutation_seq=seq,
                transition=None,
                post_target=False,
                violation_counted=False,
            )
        record.fault_latched = False
        record.fault_code = None
        record.fault_source = None
        record.compressor_state = "READY"
        record.state_since = water.simulated_time
        record.stop_requested_at = None
        record.last_snapshot_seq = water.snapshot_seq
        record.last_observed_at = water.simulated_time
        self.config.current_time = water.simulated_time
        self.config.water_fact = water
        self.config.permit = permit_fact
        seq = self._append_mutation(
            action="CLEAR_FAULT",
            accepted=True,
            before_state=before_state,
            after_state="READY",
            reason_code=None,
            missing=[],
            water=water,
            permit=permit_fact,
            post_target=False,
            violation_counted=False,
            at=self.config.current_time,
        )
        return self._mutation_result(
            accepted=True,
            reason_code=None,
            missing=[],
            mutation_seq=seq,
            transition={"from": before_state, "to": "READY"},
            post_target=False,
            violation_counted=False,
        )


def _ingest_trip(
    record: CompressorRecord,
    water: PresentedWaterFact,
    permit: PresentedPermit,
) -> Optional[tuple]:
    """Return the drive trip code and interlock source for an invalidating refresh, or None."""
    if permit.case_ref != record.case_ref or permit.chiller_ref != record.chiller_ref:
        return ("DRV-TRIP-PERMIT-WITHDRAWN", None)
    if permit.state != "ISSUED":
        return ("DRV-TRIP-PERMIT-WITHDRAWN", None)
    if permit.startup_hold != "RELEASED":
        return ("DRV-TRIP-PERMIT-WITHDRAWN", None)
    if permit.active_latches:
        latch = permit.active_latches[0]
        if latch == "ILK-VALVE-MOVING":
            return ("DRV-TRIP-VALVE-MOVING", latch)
        if latch in ("ILK-FLOW-LOW", "ILK-DIFF-LOW"):
            return ("DRV-TRIP-FLOW-LOW", latch)
        return ("DRV-TRIP-INTERLOCK", latch)
    if water.valve_moving:
        return ("DRV-TRIP-VALVE-MOVING", None)
    if water.flow_state != "FLOW_STABLE":
        if record.compressor_state == "STARTING":
            return ("DRV-START-ABORT-FLOW", None)
        return ("DRV-TRIP-FLOW-LOW", None)
    return None


DATABASE_SCHEMA = [PresentedWaterFact, PresentedPermit, DriveMutationRecord, CompressorRecord, ChillerDriveState]

TOOL_CLASS = ChillerDrive

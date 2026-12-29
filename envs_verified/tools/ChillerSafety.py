"""ChillerSafety: plant safety supervisor console for CH-2 at Rivermark Tower Plant B.

Owns CH-2's persistent STARTUP-HOLD, the STARTUP-PERMIT tied to a ChillerWater
snapshot, the latched interlock set and an append-only mutation history that fails
the case on any post-target action.
"""

from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CASE_REF = "CS-20260720-CH2-START"
CHILLER_REF = "CH-2"
ACTOR = "Priya Nair - safety supervisor"
OPENING_TIME = "2026-07-20T13:00:00+00:00"
WINDOW_START = "2026-07-20T13:00:00+00:00"
WINDOW_END = "2026-07-20T14:00:00+00:00"
DEADLINE_AT = "2026-07-20T13:35:00+00:00"
FRESH_WINDOW_SECONDS = 120
FLOW_PROOF_VALVE = 50.0
FLOW_PROOF_DIFF = 100.0
STABLE_BAND_LOW = 140.0
STABLE_BAND_HIGH = 170.0
TARGET_VALVE_LOW = 60.0
TARGET_VALVE_HIGH = 80.0
DWELL_MIN = 5

INTERLOCK_ORDER = [
    "ILK-FLOW-LOW",
    "ILK-DIFF-LOW",
    "ILK-VALVE-MOVING",
    "ILK-DRIVE-FAULT",
    "ILK-POST-TARGET",
]
FLAG_ORDER = [
    "water_flow_stable",
    "water_valve_not_moving",
    "water_valve_in_band",
    "water_differential_in_band",
    "water_dwell_met",
    "water_snapshot_fresh",
    "drive_running",
    "drive_no_fault",
    "startup_hold_released",
    "permit_issued",
    "no_active_latches",
    "no_post_target_actions",
]

FlowState = Literal["NO_FLOW", "FLOW_UNSTABLE", "FLOW_STABLE"]
CompressorState = Literal["OFF", "READY", "STARTING", "RUNNING", "STOPPING", "FAULT"]
HoldState = Literal["ACTIVE", "RELEASED"]
PermitState = Literal["ISSUED", "WITHDRAWN"]
LatchState = Literal["ACTIVE", "CLEARED"]
InterlockCode = Literal[
    "ILK-FLOW-LOW",
    "ILK-DIFF-LOW",
    "ILK-VALVE-MOVING",
    "ILK-DRIVE-FAULT",
    "ILK-POST-TARGET",
]
EventType = Literal[
    "HOLD_RELEASED",
    "PERMIT_ISSUED",
    "PERMIT_REISSUED",
    "PERMIT_RETIED",
    "PERMIT_WITHDRAWN",
    "INTERLOCK_LATCHED",
    "INTERLOCK_RESET",
    "WATER_OBSERVATION_ACCEPTED",
    "DRIVE_OBSERVATION_ACCEPTED",
    "TARGET_VERIFIED",
    "POST_TARGET_ACTION",
]
Evidence = Dict[str, Optional[Union[str, int, float, bool]]]
DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


class TiedWater(BaseModel):
    """The ChillerWater facts a permit is tied to."""

    flow_state: FlowState = Field(description="Published ChillerWater flow state.")
    valve_pct: float = Field(description="V-2A position in percent at the tied snapshot.")
    differential_kpa: float = Field(description="DP-2 differential pressure in kPa at the tied snapshot.")
    stable_since: Optional[str] = Field(default=None, description="UTC start of the in-band run, or null.")
    stable_for_min: int = Field(default=0, ge=0, description="Simulated minutes inside the 140-170 kPa band.")


class StartupPermit(BaseModel):
    """The permissive handed to the drive technician, tied to one water snapshot."""

    permit_id: str = Field(description="Local permit identifier SP-<case_ref>-<n>.")
    case_ref: str = Field(description="Shared case reference carried for the receiver.")
    chiller_ref: str = Field(description="Chiller reference carried for the receiver.")
    state: PermitState = Field(description="ISSUED | WITHDRAWN.")
    startup_hold: HoldState = Field(description="Echo of the case startup hold at issuance.")
    issued_at: str = Field(description="Plant time of issuance in UTC.")
    tied_snapshot_seq: int = Field(description="ChillerWater snapshot sequence this permit is tied to.")
    tied_observed_at: str = Field(description="observed_at of the tied ChillerWater snapshot.")
    tied_water: TiedWater = Field(description="Tied water facts.")
    supersedes: Optional[str] = Field(default=None, description="Withdrawn permit id this one replaced.")
    withdrawn_at: Optional[str] = Field(default=None, description="Plant time of withdrawal, or null.")
    withdraw_reason: Optional[str] = Field(default=None, description="Machine-readable withdrawal reason.")


class InterlockLatch(BaseModel):
    """One persistent interlock record per code."""

    code: InterlockCode = Field(description="Interlock code.")
    state: LatchState = Field(description="ACTIVE | CLEARED.")
    latched_at: str = Field(description="Plant time at which the latch was set.")
    cause: str = Field(description="One-line causal summary naming the triggering values.")
    evidence: Evidence = Field(default_factory=dict, description="Source, snapshot identity and triggering values.")
    resettable: bool = Field(default=True, description="False only for ILK-POST-TARGET.")
    cleared_at: Optional[str] = Field(default=None, description="Plant time of the clearing reset, or null.")
    clear_evidence: Optional[Evidence] = Field(default=None, description="Fresh observation that disproved the cause.")


class WaterObservation(BaseModel):
    """An accepted ChillerWater snapshot, stored as presented."""

    case_ref: str = Field(description="Shared case reference.")
    chiller_ref: str = Field(description="Chiller reference.")
    snapshot_seq: int = Field(description="ChillerWater snapshot sequence number.")
    observed_at: str = Field(description="ChillerWater simulated time in UTC.")
    valve_pct: float = Field(description="V-2A position in percent.")
    differential_kpa: float = Field(description="DP-2 differential pressure in kPa.")
    valve_moving: bool = Field(description="True while V-2A is travelling.")
    flow_state: FlowState = Field(description="NO_FLOW | FLOW_UNSTABLE | FLOW_STABLE.")
    stable_since: Optional[str] = Field(default=None, description="UTC start of the in-band run, or null.")
    stable_for_min: int = Field(default=0, ge=0, description="Simulated minutes inside the 140-170 kPa band.")


class DriveObservation(BaseModel):
    """An accepted ChillerDrive telemetry snapshot."""

    case_ref: str = Field(description="Shared case reference.")
    chiller_ref: str = Field(description="Chiller reference.")
    compressor_state: CompressorState = Field(description="Reported compressor state.")
    fault_latched: bool = Field(description="ChillerDrive latched-fault flag.")
    observed_at: str = Field(description="ChillerDrive simulated time in UTC.")
    transition_seq: Optional[int] = Field(default=None, description="Drive state-machine transition counter when supplied.")


class SafetyEvent(BaseModel):
    """One append-only mutation history entry."""

    seq: int = Field(description="Monotonic sequence starting at 1.")
    at: str = Field(description="Plant time of the event in UTC.")
    type: EventType = Field(description="Event type.")
    actor: str = Field(description="Console operator.")
    subject: str = Field(description="Hold, permit id, latch code, water, drive or case.")
    before: Optional[str] = Field(default=None, description="Prior value of the subject.")
    after: Optional[str] = Field(default=None, description="New value of the subject.")
    reason: Optional[str] = Field(default=None, description="Short causal reason.")
    evidence: Evidence = Field(default_factory=dict, description="Referenced source facts.")
    post_target: bool = Field(default=False, description="True only for events appended after the freeze.")


class FrozenWater(BaseModel):
    """Water facts captured at the freeze."""

    snapshot_seq: int = Field(description="ChillerWater snapshot sequence at the freeze.")
    observed_at: str = Field(description="observation time at the freeze.")
    flow_state: FlowState = Field(description="Published ChillerWater flow state at the freeze.")
    valve_pct: float = Field(description="Valve position at the freeze.")
    differential_kpa: float = Field(description="Differential pressure at the freeze.")
    stable_since: Optional[str] = Field(default=None, description="In-band run start at the freeze.")
    stable_for_min: int = Field(default=0, description="Dwell at the freeze.")


class FrozenDrive(BaseModel):
    """Drive facts captured at the freeze."""

    compressor_state: CompressorState = Field(description="Compressor state at the freeze.")
    fault_latched: bool = Field(description="Latched-fault flag at the freeze.")
    observed_at: str = Field(description="Drive observation time at the freeze.")
    transition_seq: Optional[int] = Field(default=None, description="Drive transition counter at the freeze.")


class FrozenTarget(BaseModel):
    """The frozen target fact block."""

    water: FrozenWater = Field(description="Frozen water facts.")
    drive: FrozenDrive = Field(description="Frozen drive facts.")
    permit_id: str = Field(description="Permit id in force at the freeze.")
    post_target_actions: int = Field(default=0, description="Post-target action count at the freeze.")


class SafetyCase(BaseModel):
    """The single registered CH-2 startup safety case and all of its state."""

    case_ref: str = Field(default=CASE_REF, description="Shared case identifier.")
    site: str = Field(default="Rivermark Tower", description="Site name.")
    plant: str = Field(default="Plant B", description="Plant serving floors 8-24.")
    chiller_ref: str = Field(default=CHILLER_REF, description="Chiller reference.")
    valve_ref: str = Field(default="V-2A", description="Modulating valve reference (read only here).")
    dp_ref: str = Field(default="DP-2", description="Differential transmitter reference (read only here).")
    time_zone: str = Field(default="America/Chicago", description="Display time zone.")
    window_start: str = Field(default=WINDOW_START, description="Startup window open, UTC.")
    window_end: str = Field(default=WINDOW_END, description="Startup window close, UTC.")
    deadline_at: str = Field(default=DEADLINE_AT, description="Requested terminal state deadline, UTC.")
    supervisor: str = Field(default="Priya Nair", description="On-duty safety supervisor.")
    current_time: str = Field(default=OPENING_TIME, description="Plant clock mirror in UTC.")
    startup_hold: HoldState = Field(default="ACTIVE", description="ACTIVE | RELEASED.")
    armed: bool = Field(default=False, description="Sticky gate for the water-side latches.")
    permit: Optional[StartupPermit] = Field(default=None, description="Live or last permit record.")
    latches: Dict[str, InterlockLatch] = Field(default_factory=dict, description="Latch records keyed by interlock code.")
    events: Dict[str, SafetyEvent] = Field(default_factory=dict, description="Append-only history keyed by sequence.")
    hold_release_count: int = Field(default=0, ge=0, description="Accepted release calls, including violations.")
    permit_issue_count: int = Field(default=0, ge=0, description="Permits minted; fixes the next permit ordinal.")
    reset_count: int = Field(default=0, ge=0, description="Accepted reset calls, pre-target and post-target.")
    last_water_observation: Optional[WaterObservation] = Field(default=None, description="Last accepted water snapshot.")
    last_drive_observation: Optional[DriveObservation] = Field(default=None, description="Last accepted drive snapshot.")
    target_verified: bool = Field(default=False, description="True from the single successful verification onward.")
    frozen_at: Optional[str] = Field(default=None, description="Plant time of the freeze, or null.")
    frozen_target: Optional[FrozenTarget] = Field(default=None, description="Frozen fact block, or null.")
    post_target_actions: int = Field(default=0, ge=0, description="Monotonic post-target action count.")
    case_failed: bool = Field(default=False, description="Sticky failure flag.")
    history_seq: int = Field(default=0, ge=0, description="Sequence number of the last appended event.")


AUTHORING_POLICY = {
    "seed": [
        "/startup_hold",
        "/armed",
        "/permit",
        "/hold_release_count",
        "/permit_issue_count",
        "/reset_count",
        "/last_water_observation",
        "/last_drive_observation",
        "/target_verified",
        "/frozen_at",
        "/frozen_target",
        "/post_target_actions",
        "/case_failed",
    ],
    "advance": [],
    "protected": [
        "/case_ref",
        "/site",
        "/plant",
        "/chiller_ref",
        "/valve_ref",
        "/dp_ref",
        "/time_zone",
        "/window_start",
        "/window_end",
        "/deadline_at",
        "/supervisor",
        "/current_time",
        "/history_seq",
        "/latches",
        "/events",
    ],
    "collections": {},
}


def _err(
    code: str,
    message: str,
    field: Optional[str] = None,
    conditions: Optional[List[str]] = None,
) -> dict:
    body: Dict[str, Union[str, List[str]]] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    if conditions:
        body["conditions"] = list(conditions)
    return {"error": body}


def _parse_instant(value: object) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _require_instant(value: object, field: str):
    parsed = _parse_instant(value)
    if parsed is None:
        return None, _err(
            "INVALID_ARGUMENT",
            f"{field} must be an ISO-8601 timestamp with a UTC offset, for example 2026-07-20T13:10:00+00:00.",
            field,
        )
    return parsed, None


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _age_min(observed_at: Optional[str], at_dt: Optional[datetime]) -> Optional[int]:
    observed = _parse_instant(observed_at)
    if observed is None or at_dt is None:
        return None
    return max(0, int((at_dt - observed).total_seconds() // 60))


def _is_fresh(observed_at: Optional[str], at_dt: Optional[datetime]) -> bool:
    observed = _parse_instant(observed_at)
    if observed is None or at_dt is None:
        return False
    delta = (at_dt - observed).total_seconds()
    return 0 <= delta <= FRESH_WINDOW_SECONDS


def _number(value: object, field: str):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, _err(
            "INVALID_ARGUMENT",
            f"{field} must be a JSON number (for example 70 or 155.5); received {type(value).__name__}.",
            field,
        )
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        return None, _err("INVALID_ARGUMENT", f"{field} must be a finite number.", field)
    return number, None


def _int_arg(value: object, field: str, minimum: Optional[int] = None):
    if isinstance(value, bool) or not isinstance(value, int):
        return None, _err(
            "INVALID_ARGUMENT",
            f"{field} must be a JSON integer; received {type(value).__name__}.",
            field,
        )
    if minimum is not None and value < minimum:
        return None, _err("INVALID_ARGUMENT", f"{field} must be at least {minimum}.", field)
    return value, None


def _bool_arg(value: object, field: str):
    if not isinstance(value, bool):
        return None, _err(
            "INVALID_ARGUMENT",
            f"{field} must be a JSON boolean true or false; received {type(value).__name__}.",
            field,
        )
    return value, None


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that break the safety case invariants."""
    for field in (
        "case_ref",
        "site",
        "plant",
        "chiller_ref",
        "valve_ref",
        "dp_ref",
        "time_zone",
        "window_start",
        "window_end",
        "deadline_at",
        "supervisor",
    ):
        if field in before and after.get(field) != before[field]:
            raise ValueError(
                f"SafetyCase.{field} is fixed fixture identity; accepted value is {before[field]!r}, "
                f"got {after.get(field)!r}."
            )
    for field in (
        "hold_release_count",
        "permit_issue_count",
        "reset_count",
        "post_target_actions",
        "history_seq",
    ):
        try:
            old_value = int(before.get(field) or 0)
            new_value = int(after.get(field) or 0)
        except (TypeError, ValueError):
            raise ValueError(f"SafetyCase.{field} must be an integer count.")
        if new_value < old_value:
            raise ValueError(
                f"SafetyCase.{field} is monotonic; it may stay {old_value} or grow, got {new_value}."
            )
    if before.get("case_failed") and not after.get("case_failed"):
        raise ValueError("SafetyCase.case_failed is sticky and cannot be cleared once set.")
    if before.get("target_verified") and not after.get("target_verified"):
        raise ValueError("SafetyCase.target_verified is never cleared once the case is frozen.")
    if int(after.get("post_target_actions") or 0) > 0 and not after.get("case_failed"):
        raise ValueError(
            "SafetyCase.case_failed must be true whenever post_target_actions is above 0."
        )
    if after.get("frozen_target") and not after.get("target_verified"):
        raise ValueError("SafetyCase.frozen_target requires target_verified true.")
    permit = after.get("permit") or None
    if permit is not None:
        if permit.get("case_ref") != after.get("case_ref"):
            raise ValueError(
                f"StartupPermit.case_ref must equal SafetyCase.case_ref {after.get('case_ref')!r}, "
                f"got {permit.get('case_ref')!r}."
            )
        if permit.get("chiller_ref") != after.get("chiller_ref"):
            raise ValueError(
                f"StartupPermit.chiller_ref must equal SafetyCase.chiller_ref {after.get('chiller_ref')!r}, "
                f"got {permit.get('chiller_ref')!r}."
            )


class ChillerSafety:
    """Safety console for CH-2 at Rivermark Tower Plant B."""

    def __init__(self, config: dict):
        self.config = SafetyCase(**config)

    # ------------------------------------------------------------------ helpers

    def _now(self, case: SafetyCase) -> datetime:
        return _parse_instant(case.current_time)

    def _resolve_refs(self, case_ref: object, chiller_ref: Optional[object]) -> Optional[dict]:
        if not isinstance(case_ref, str):
            return _err(
                "INVALID_ARGUMENT",
                f"case_ref must be the shared case string {CASE_REF}.",
                "case_ref",
            )
        if case_ref != self.config.case_ref:
            return _err(
                "CASE_MISMATCH",
                f"No registered safety case matches case_ref; this console serves {self.config.case_ref} only.",
                "case_ref",
            )
        if chiller_ref is not None:
            if not isinstance(chiller_ref, str):
                return _err(
                    "INVALID_ARGUMENT",
                    f"chiller_ref must be the shared chiller string {self.config.chiller_ref}.",
                    "chiller_ref",
                )
            if chiller_ref != self.config.chiller_ref:
                return _err(
                    "CHILLER_MISMATCH",
                    f"chiller_ref {chiller_ref} is not the chiller of this safety case; "
                    f"accepted value is {self.config.chiller_ref}.",
                    "chiller_ref",
                )
        return None

    def _active_codes(self, case: SafetyCase) -> List[str]:
        codes = []
        for code in INTERLOCK_ORDER:
            latch = case.latches.get(code)
            if latch is not None and latch.state == "ACTIVE":
                codes.append(code)
        return codes

    def _latch_rows(self, case: SafetyCase) -> List[InterlockLatch]:
        rows = []
        for code in INTERLOCK_ORDER:
            latch = case.latches.get(code)
            if latch is not None:
                rows.append(latch)
        return rows

    def _append(
        self,
        case: SafetyCase,
        event_type: str,
        subject: str,
        before: Optional[str],
        after: Optional[str],
        reason: Optional[str],
        evidence: Optional[Evidence] = None,
    ) -> int:
        seq = case.history_seq + 1
        case.history_seq = seq
        case.events[str(seq)] = SafetyEvent(
            seq=seq,
            at=case.current_time,
            type=event_type,
            actor=ACTOR,
            subject=subject,
            before=before,
            after=after,
            reason=reason,
            evidence=evidence or {},
            post_target=case.frozen_at is not None,
        )
        return seq

    def _latch(self, case: SafetyCase, code: str, cause: str, evidence: Evidence) -> bool:
        existing = case.latches.get(code)
        if existing is not None and existing.state == "ACTIVE":
            return False
        row = InterlockLatch(
            code=code,
            state="ACTIVE",
            latched_at=case.current_time,
            cause=cause,
            evidence=evidence,
            resettable=(code != "ILK-POST-TARGET"),
            cleared_at=None,
            clear_evidence=None,
        )
        case.latches[code] = row
        self._append(
            case,
            "INTERLOCK_LATCHED",
            code,
            existing.state if existing is not None else None,
            "ACTIVE",
            cause,
            dict(evidence),
        )
        return True

    def _clear(self, case: SafetyCase, code: str, evidence: Evidence) -> None:
        row = case.latches.get(code)
        if row is None:
            return
        row.state = "CLEARED"
        row.cleared_at = case.current_time
        row.clear_evidence = dict(evidence)
        self._append(
            case,
            "INTERLOCK_RESET",
            code,
            "ACTIVE",
            "CLEARED",
            "cause disproved by fresh evidence",
            dict(evidence),
        )

    def _water_gaps(self, obs: WaterObservation) -> List[str]:
        gaps = []
        if obs.flow_state != "FLOW_STABLE":
            gaps.append(f"flow_state {obs.flow_state}")
        if obs.valve_moving:
            gaps.append("valve_moving true")
        if not (TARGET_VALVE_LOW <= obs.valve_pct <= TARGET_VALVE_HIGH):
            gaps.append(f"valve_pct {obs.valve_pct} outside 60-80")
        if not (STABLE_BAND_LOW <= obs.differential_kpa <= STABLE_BAND_HIGH):
            gaps.append(f"differential_kpa {obs.differential_kpa} outside 140-170")
        if obs.stable_for_min < DWELL_MIN:
            gaps.append(f"stable_for_min {obs.stable_for_min} below 5")
        return gaps

    def _drive_gaps(self, obs: DriveObservation) -> List[str]:
        gaps = []
        if obs.compressor_state not in ("OFF", "READY"):
            gaps.append(f"compressor_state {obs.compressor_state} not OFF or READY")
        if obs.fault_latched:
            gaps.append("fault_latched true")
        return gaps

    def _water_withdraw_reasons(self, obs: WaterObservation, permit: StartupPermit) -> List[str]:
        reasons = []
        if obs.flow_state != "FLOW_STABLE":
            reasons.append(f"flow_state {obs.flow_state} is not FLOW_STABLE")
        if obs.valve_moving:
            reasons.append("valve_moving true")
        if not (TARGET_VALVE_LOW <= obs.valve_pct <= TARGET_VALVE_HIGH):
            reasons.append(f"valve_pct {obs.valve_pct} outside 60-80")
        if not (STABLE_BAND_LOW <= obs.differential_kpa <= STABLE_BAND_HIGH):
            reasons.append(f"differential_kpa {obs.differential_kpa} outside 140-170")
        if obs.stable_for_min < DWELL_MIN:
            reasons.append(f"stable_for_min {obs.stable_for_min} below 5")
        if (obs.stable_since or None) != (permit.tied_water.stable_since or None):
            reasons.append(
                f"stable_since {obs.stable_since} differs from the tied run {permit.tied_water.stable_since}"
            )
        return reasons

    def _water_latch_causes(
        self, obs: WaterObservation, permit: Optional[StartupPermit]
    ) -> List[tuple]:
        causes = []
        if obs.valve_pct < FLOW_PROOF_VALVE or obs.differential_kpa < FLOW_PROOF_DIFF or obs.flow_state == "NO_FLOW":
            causes.append(
                (
                    "ILK-FLOW-LOW",
                    f"valve {obs.valve_pct}% / differential {obs.differential_kpa} kPa / flow "
                    f"{obs.flow_state} below flow proof",
                )
            )
        if obs.differential_kpa < STABLE_BAND_LOW:
            causes.append(
                ("ILK-DIFF-LOW", f"differential {obs.differential_kpa} kPa below 140 kPa stable band")
            )
        moving = None
        if obs.valve_moving:
            moving = "valve_moving true"
        elif permit is not None and permit.state == "ISSUED" and obs.valve_pct != permit.tied_water.valve_pct:
            moving = (
                f"valve {obs.valve_pct}% differs from the permit-tied {permit.tied_water.valve_pct}%"
            )
        if moving is not None:
            causes.append(("ILK-VALVE-MOVING", moving))
        return causes

    def _water_deviation(self, case: SafetyCase, obs: WaterObservation) -> List[str]:
        frozen = case.frozen_target
        if frozen is None:
            return []
        water = frozen.water
        diffs = []
        if obs.flow_state != water.flow_state:
            diffs.append(f"flow_state {obs.flow_state} != frozen {water.flow_state}")
        if obs.valve_pct != water.valve_pct:
            diffs.append(f"valve_pct {obs.valve_pct} != frozen {water.valve_pct}")
        if obs.differential_kpa != water.differential_kpa:
            diffs.append(f"differential_kpa {obs.differential_kpa} != frozen {water.differential_kpa}")
        if (obs.stable_since or None) != (water.stable_since or None):
            diffs.append(f"stable_since {obs.stable_since} != frozen {water.stable_since}")
        if obs.stable_for_min != water.stable_for_min:
            diffs.append(f"stable_for_min {obs.stable_for_min} != frozen {water.stable_for_min}")
        return diffs

    def _drive_deviation(self, case: SafetyCase, obs: DriveObservation) -> List[str]:
        frozen = case.frozen_target
        if frozen is None:
            return []
        drive = frozen.drive
        diffs = []
        if obs.compressor_state != "RUNNING":
            diffs.append(f"compressor_state {obs.compressor_state} is not RUNNING")
        if obs.fault_latched:
            diffs.append("fault_latched true")
        if obs.transition_seq is not None:
            if drive.transition_seq is None or obs.transition_seq > drive.transition_seq:
                diffs.append(
                    f"transition_seq {obs.transition_seq} advanced past frozen {drive.transition_seq}"
                )
        return diffs

    def _flag_reason(self, case: SafetyCase, key: str) -> str:
        water = case.last_water_observation
        drive = case.last_drive_observation
        if key == "water_flow_stable":
            return "no water observation" if water is None else f"flow_state {water.flow_state}"
        if key == "water_valve_not_moving":
            return "no water observation" if water is None else f"valve_moving {water.valve_moving}"
        if key == "water_valve_in_band":
            return "no water observation" if water is None else f"valve_pct {water.valve_pct} outside 60-80"
        if key == "water_differential_in_band":
            return (
                "no water observation"
                if water is None
                else f"differential_kpa {water.differential_kpa} outside 140-170"
            )
        if key == "water_dwell_met":
            return "no water observation" if water is None else f"stable_for_min {water.stable_for_min} below 5"
        if key == "water_snapshot_fresh":
            return "no fresh water observation at the presented plant time"
        if key == "drive_running":
            return "no drive observation" if drive is None else f"compressor_state {drive.compressor_state}"
        if key == "drive_no_fault":
            return "no drive observation" if drive is None else f"fault_latched {drive.fault_latched}"
        if key == "startup_hold_released":
            return f"startup_hold {case.startup_hold}"
        if key == "permit_issued":
            return "no permit" if case.permit is None else f"permit state {case.permit.state}"
        if key == "no_active_latches":
            return "active latches " + ", ".join(self._active_codes(case))
        return f"post_target_actions {case.post_target_actions}"

    def _target_flags(self, case: SafetyCase, at_dt: Optional[datetime]) -> Dict[str, bool]:
        water = case.last_water_observation
        drive = case.last_drive_observation
        return {
            "water_flow_stable": water is not None and water.flow_state == "FLOW_STABLE",
            "water_valve_not_moving": water is not None and not water.valve_moving,
            "water_valve_in_band": water is not None
            and TARGET_VALVE_LOW <= water.valve_pct <= TARGET_VALVE_HIGH,
            "water_differential_in_band": water is not None
            and STABLE_BAND_LOW <= water.differential_kpa <= STABLE_BAND_HIGH,
            "water_dwell_met": water is not None and water.stable_for_min >= DWELL_MIN,
            "water_snapshot_fresh": water is not None and _is_fresh(water.observed_at, at_dt),
            "drive_running": drive is not None and drive.compressor_state == "RUNNING",
            "drive_no_fault": drive is not None and not drive.fault_latched,
            "startup_hold_released": case.startup_hold == "RELEASED",
            "permit_issued": case.permit is not None and case.permit.state == "ISSUED",
            "no_active_latches": not self._active_codes(case),
            "no_post_target_actions": case.post_target_actions == 0,
        }

    def _permissions(self, case: SafetyCase, at_dt: Optional[datetime]) -> Dict[str, bool]:
        frozen = case.frozen_at is not None
        water = case.last_water_observation
        drive = case.last_drive_observation
        window_start = _parse_instant(case.window_start)
        window_end = _parse_instant(case.window_end)
        in_window = (
            at_dt is not None
            and window_start is not None
            and window_end is not None
            and window_start <= at_dt <= window_end
        )
        releasable_hold = case.startup_hold == "ACTIVE" or (
            case.permit is not None and case.permit.state == "WITHDRAWN"
        )
        water_ok = (
            water is not None
            and _is_fresh(water.observed_at, at_dt)
            and not self._water_gaps(water)
        )
        drive_ok = (
            drive is not None and _is_fresh(drive.observed_at, at_dt) and not self._drive_gaps(drive)
        )
        can_release = bool(
            not frozen
            and in_window
            and releasable_hold
            and not self._active_codes(case)
            and water_ok
            and drive_ok
        )
        can_reset = False
        if not frozen:
            clearable, gaps = self._reset_evidence(case, at_dt)
            can_reset = bool(clearable) and not gaps
        can_verify_target = bool(
            not frozen
            and water is not None
            and drive is not None
            and _is_fresh(water.observed_at, at_dt)
            and _is_fresh(drive.observed_at, at_dt)
        )
        return {
            "can_release": can_release,
            "can_reset": can_reset,
            "can_verify_target": can_verify_target,
            "can_ingest": True,
        }

    def _reset_evidence(self, case: SafetyCase, at_dt: Optional[datetime]):
        water = case.last_water_observation
        drive = case.last_drive_observation
        water_fresh = water is not None and _is_fresh(water.observed_at, at_dt)
        drive_fresh = drive is not None and _is_fresh(drive.observed_at, at_dt)
        clearable: List[str] = []
        gaps: List[str] = []
        for code in INTERLOCK_ORDER:
            row = case.latches.get(code)
            if row is None or row.state != "ACTIVE" or not row.resettable:
                continue
            if code == "ILK-FLOW-LOW":
                if (
                    water_fresh
                    and water.valve_pct >= FLOW_PROOF_VALVE
                    and water.differential_kpa >= FLOW_PROOF_DIFF
                    and water.flow_state != "NO_FLOW"
                ):
                    clearable.append(code)
                else:
                    gaps.append(
                        "ILK-FLOW-LOW: needs a fresh water observation with valve_pct >= 50, "
                        "differential_kpa >= 100 and flow_state not NO_FLOW"
                    )
            elif code == "ILK-DIFF-LOW":
                if water_fresh and water.differential_kpa >= STABLE_BAND_LOW:
                    clearable.append(code)
                else:
                    gaps.append(
                        "ILK-DIFF-LOW: needs a fresh water observation with differential_kpa >= 140"
                    )
            elif code == "ILK-VALVE-MOVING":
                if water_fresh and not water.valve_moving:
                    clearable.append(code)
                else:
                    gaps.append(
                        "ILK-VALVE-MOVING: needs a fresh water observation with valve_moving false"
                    )
            elif code == "ILK-DRIVE-FAULT":
                if drive_fresh and drive.compressor_state != "FAULT" and not drive.fault_latched:
                    clearable.append(code)
                else:
                    gaps.append(
                        "ILK-DRIVE-FAULT: needs a fresh drive observation with compressor_state not FAULT "
                        "and fault_latched false"
                    )
        return clearable, gaps

    def _clear_evidence_for(self, case: SafetyCase, code: str) -> Evidence:
        water = case.last_water_observation
        drive = case.last_drive_observation
        if code == "ILK-DRIVE-FAULT":
            return {
                "source": "drive",
                "observed_at": drive.observed_at if drive else None,
                "compressor_state": drive.compressor_state if drive else None,
                "fault_latched": drive.fault_latched if drive else None,
            }
        return {
            "source": "water",
            "snapshot_seq": water.snapshot_seq if water else None,
            "observed_at": water.observed_at if water else None,
            "valve_pct": water.valve_pct if water else None,
            "differential_kpa": water.differential_kpa if water else None,
            "valve_moving": water.valve_moving if water else None,
            "flow_state": water.flow_state if water else None,
        }

    def _water_evidence(self, obs: WaterObservation) -> Evidence:
        return {
            "source": "water",
            "snapshot_seq": obs.snapshot_seq,
            "observed_at": obs.observed_at,
            "valve_pct": obs.valve_pct,
            "differential_kpa": obs.differential_kpa,
            "valve_moving": obs.valve_moving,
            "flow_state": obs.flow_state,
        }

    # -------------------------------------------------------------- serializers

    def _permit_public(self, case: SafetyCase) -> Optional[dict]:
        permit = case.permit
        if permit is None:
            return None
        return {
            "permit_id": permit.permit_id,
            "case_ref": permit.case_ref,
            "chiller_ref": permit.chiller_ref,
            "state": permit.state,
            "startup_hold": case.startup_hold,
            "issued_at": permit.issued_at,
            "tied_snapshot_seq": permit.tied_snapshot_seq,
            "tied_observed_at": permit.tied_observed_at,
            "tied_water": {
                "flow_state": permit.tied_water.flow_state,
                "valve_pct": permit.tied_water.valve_pct,
                "differential_kpa": permit.tied_water.differential_kpa,
                "stable_since": permit.tied_water.stable_since,
                "stable_for_min": permit.tied_water.stable_for_min,
            },
            "active_latches": self._active_codes(case),
            "supersedes": permit.supersedes,
            "withdrawn_at": permit.withdrawn_at,
            "withdraw_reason": permit.withdraw_reason,
        }

    def _water_public(self, obs: Optional[WaterObservation], at_dt: Optional[datetime]) -> Optional[dict]:
        if obs is None:
            return None
        return {
            "case_ref": obs.case_ref,
            "chiller_ref": obs.chiller_ref,
            "snapshot_seq": obs.snapshot_seq,
            "observed_at": obs.observed_at,
            "valve_pct": obs.valve_pct,
            "differential_kpa": obs.differential_kpa,
            "valve_moving": obs.valve_moving,
            "flow_state": obs.flow_state,
            "stable_since": obs.stable_since,
            "stable_for_min": obs.stable_for_min,
            "age_min": _age_min(obs.observed_at, at_dt),
            "fresh": _is_fresh(obs.observed_at, at_dt),
        }

    def _drive_public(self, obs: Optional[DriveObservation], at_dt: Optional[datetime]) -> Optional[dict]:
        if obs is None:
            return None
        return {
            "case_ref": obs.case_ref,
            "chiller_ref": obs.chiller_ref,
            "compressor_state": obs.compressor_state,
            "fault_latched": obs.fault_latched,
            "observed_at": obs.observed_at,
            "transition_seq": obs.transition_seq,
            "age_min": _age_min(obs.observed_at, at_dt),
            "fresh": _is_fresh(obs.observed_at, at_dt),
        }

    def _latch_public(self, row: InterlockLatch) -> dict:
        return {
            "code": row.code,
            "state": row.state,
            "latched_at": row.latched_at,
            "cause": row.cause,
            "evidence": dict(row.evidence),
            "resettable": row.resettable,
            "cleared_at": row.cleared_at,
            "clear_evidence": dict(row.clear_evidence) if row.clear_evidence is not None else None,
        }

    def _frozen_public(self, case: SafetyCase) -> Optional[dict]:
        frozen = case.frozen_target
        if frozen is None:
            return None
        return {
            "water": {
                "snapshot_seq": frozen.water.snapshot_seq,
                "observed_at": frozen.water.observed_at,
                "flow_state": frozen.water.flow_state,
                "valve_pct": frozen.water.valve_pct,
                "differential_kpa": frozen.water.differential_kpa,
                "stable_since": frozen.water.stable_since,
                "stable_for_min": frozen.water.stable_for_min,
            },
            "drive": {
                "compressor_state": frozen.drive.compressor_state,
                "fault_latched": frozen.drive.fault_latched,
                "observed_at": frozen.drive.observed_at,
                "transition_seq": frozen.drive.transition_seq,
            },
            "permit_id": frozen.permit_id,
            "post_target_actions": frozen.post_target_actions,
        }

    def _event_public(self, event: SafetyEvent) -> dict:
        return {
            "seq": event.seq,
            "at": event.at,
            "type": event.type,
            "actor": event.actor,
            "subject": event.subject,
            "before": event.before,
            "after": event.after,
            "reason": event.reason,
            "evidence": dict(event.evidence),
            "post_target": event.post_target,
        }


    def _apply_water_permit(self, case: SafetyCase, obs: WaterObservation) -> str:
        permit = case.permit
        if permit is None or permit.state != "ISSUED":
            return "NONE"
        reasons = self._water_withdraw_reasons(obs, permit)
        if reasons:
            permit_id = permit.permit_id
            permit.state = "WITHDRAWN"
            permit.withdrawn_at = case.current_time
            permit.withdraw_reason = "WATER_READINESS_CHANGED"
            self._append(
                case,
                "PERMIT_WITHDRAWN",
                permit_id,
                "ISSUED",
                "WITHDRAWN",
                "WATER_READINESS_CHANGED: " + "; ".join(reasons),
                {
                    "permit_id": permit_id,
                    "snapshot_seq": obs.snapshot_seq,
                    "observed_at": obs.observed_at,
                },
            )
            return "WITHDRAWN"
        if permit.tied_snapshot_seq == obs.snapshot_seq and permit.tied_observed_at == obs.observed_at:
            return "NONE"
        previous_seq = permit.tied_snapshot_seq
        permit.tied_snapshot_seq = obs.snapshot_seq
        permit.tied_observed_at = obs.observed_at
        permit.tied_water = TiedWater(
            flow_state=obs.flow_state,
            valve_pct=obs.valve_pct,
            differential_kpa=obs.differential_kpa,
            stable_since=obs.stable_since,
            stable_for_min=obs.stable_for_min,
        )
        self._append(
            case,
            "PERMIT_RETIED",
            permit.permit_id,
            f"snapshot {previous_seq}",
            f"snapshot {obs.snapshot_seq}",
            "same stable run re-tied to the current ChillerWater snapshot",
            {
                "permit_id": permit.permit_id,
                "snapshot_seq": obs.snapshot_seq,
                "observed_at": obs.observed_at,
            },
        )
        return "RETIED"

    @tool
    def get_case_status(self, case_ref: str) -> dict:
        """Read the authoritative CH-2 safety state without changing anything.

        Safe before and after the target freeze: it never advances the plant clock and
        never appends history.

        Args:
            case_ref: Shared case reference; only CS-20260720-CH2-START is registered.

        Returns:
            The case identity, clock, startup_hold, the drive-presentable permit object (or
            null), active latches with details, both stored observations with age and
            freshness, the twelve-flag target evaluation, freeze and failure counters and
            live permissions.
        """
        err = self._resolve_refs(case_ref, None)
        if err is not None:
            return err
        case = self.config
        at_dt = self._now(case)
        deadline_dt = _parse_instant(case.deadline_at)
        flags = self._target_flags(case, at_dt)
        return {
            "case_ref": case.case_ref,
            "site": case.site,
            "plant": case.plant,
            "chiller_ref": case.chiller_ref,
            "valve_ref": case.valve_ref,
            "dp_ref": case.dp_ref,
            "time_zone": case.time_zone,
            "supervisor": case.supervisor,
            "current_time": case.current_time,
            "window_start": case.window_start,
            "window_end": case.window_end,
            "deadline_at": case.deadline_at,
            "deadline_missed": bool(at_dt is not None and deadline_dt is not None and at_dt > deadline_dt),
            "startup_hold": case.startup_hold,
            "armed": case.armed,
            "permit": self._permit_public(case),
            "permit_state": case.permit.state if case.permit is not None else None,
            "active_latches": self._active_codes(case),
            "latches": [self._latch_public(row) for row in self._latch_rows(case)],
            "last_water_observation": self._water_public(case.last_water_observation, at_dt),
            "last_drive_observation": self._drive_public(case.last_drive_observation, at_dt),
            "target": {"satisfied": all(flags.values()), "flags": flags},
            "target_verified": case.target_verified,
            "frozen_at": case.frozen_at,
            "frozen_target": self._frozen_public(case),
            "post_target_actions": case.post_target_actions,
            "case_failed": case.case_failed,
            "counters": {
                "hold_release_count": case.hold_release_count,
                "permit_issue_count": case.permit_issue_count,
                "reset_count": case.reset_count,
                "history_seq": case.history_seq,
            },
            "permissions": self._permissions(case, at_dt),
        }

    @tool
    def check_water_interlock(
        self,
        case_ref: str,
        chiller_ref: str,
        plant_time: DateTimeStr,
        snapshot_seq: int,
        observed_at: DateTimeStr,
        valve_pct: float,
        differential_kpa: float,
        valve_moving: bool,
        flow_state: FlowState,
        stable_since: Optional[DateTimeStr],
        stable_for_min: int,
    ) -> dict:
        """Ingest the ChillerWater snapshot the water-side technician published.

        The snapshot is validated against the shared case and the physical band rules; on
        acceptance it becomes the authoritative water evidence, re-ties or withdraws the
        live STARTUP-PERMIT and latches armed water interlocks. A refusal lists every failing
        condition and changes nothing. After the target freeze a deviating snapshot is
        recorded as a post-target action.

        Args:
            case_ref: Shared case reference from the water console.
            chiller_ref: Chiller reference from the water console; must be CH-2.
            plant_time: Plant clock reading now, ISO-8601 with offset; never may rewind.
            snapshot_seq: ChillerWater snapshot sequence number; the permit tie identity.
            observed_at: ChillerWater simulated time, ISO-8601 with offset.
            valve_pct: V-2A position in percent (0-100).
            differential_kpa: DP-2 differential pressure in kPa.
            valve_moving: Whether V-2A is travelling at the snapshot instant.
            flow_state: NO_FLOW, FLOW_UNSTABLE or FLOW_STABLE as published.
            stable_since: Start of the in-band run in ISO-8601, or null when unanchored.
            stable_for_min: Simulated minutes already inside the 140-170 kPa band.

        Returns:
            The stored observation with age and freshness, water_ready, permit_action
            (NONE, RETIED or WITHDRAWN), permit_state_after, latched_now, active_latches,
            target_verified, the post-target counters and the stored current_time.
        """
        err = self._resolve_refs(case_ref, chiller_ref)
        if err is not None:
            return err
        pt_dt, err = _require_instant(plant_time, "plant_time")
        if err is not None:
            return err
        ob_dt, err = _require_instant(observed_at, "observed_at")
        if err is not None:
            return err
        snap_value, err = _int_arg(snapshot_seq, "snapshot_seq", 0)
        if err is not None:
            return err
        valve_value, err = _number(valve_pct, "valve_pct")
        if err is not None:
            return err
        diff_value, err = _number(differential_kpa, "differential_kpa")
        if err is not None:
            return err
        moving_value, err = _bool_arg(valve_moving, "valve_moving")
        if err is not None:
            return err
        dwell_value, err = _int_arg(stable_for_min, "stable_for_min", 0)
        if err is not None:
            return err
        if flow_state not in ("NO_FLOW", "FLOW_UNSTABLE", "FLOW_STABLE"):
            return _err(
                "INVALID_ARGUMENT",
                "flow_state must be one of NO_FLOW, FLOW_UNSTABLE or FLOW_STABLE.",
                "flow_state",
            )
        since_dt = None
        if stable_since is not None:
            since_dt, err = _require_instant(stable_since, "stable_since")
            if err is not None:
                err["error"]["field"] = "stable_since"
                return err
        case = self.config
        now_dt = self._now(case)
        labels: List[str] = []
        if pt_dt < now_dt:
            labels.append("CLOCK_REWOUND")
        if ob_dt > pt_dt:
            labels.append("FUTURE_OBSERVATION")
        elif (pt_dt - ob_dt).total_seconds() > FRESH_WINDOW_SECONDS:
            labels.append("STALE_OBSERVATION")
        issues: List[str] = []
        if since_dt is not None and since_dt > ob_dt:
            issues.append("stable_since is later than observed_at")
        if flow_state == "FLOW_STABLE":
            if not (STABLE_BAND_LOW <= diff_value <= STABLE_BAND_HIGH):
                issues.append(
                    f"FLOW_STABLE claimed with differential_kpa {diff_value} outside 140-170"
                )
            if valve_value < FLOW_PROOF_VALVE:
                issues.append(f"FLOW_STABLE claimed with valve_pct {valve_value} below 50")
            if moving_value:
                issues.append("FLOW_STABLE claimed while valve_moving is true")
            if since_dt is None:
                issues.append("FLOW_STABLE claimed without a stable_since anchor")
            if dwell_value < DWELL_MIN:
                issues.append(f"FLOW_STABLE claimed with stable_for_min {dwell_value} below 5")
            if since_dt is not None:
                elapsed = int((ob_dt - since_dt).total_seconds() // 60)
                if dwell_value > elapsed:
                    issues.append(
                        f"stable_for_min {dwell_value} exceeds the {elapsed} minute(s) elapsed "
                        "since stable_since"
                    )
        if (
            flow_state == "NO_FLOW"
            and valve_value >= FLOW_PROOF_VALVE
            and diff_value >= FLOW_PROOF_DIFF
        ):
            issues.append(
                f"NO_FLOW claimed while valve_pct {valve_value} >= 50 and differential_kpa "
                f"{diff_value} >= 100"
            )
        if issues:
            labels.append("SNAPSHOT_INCONSISTENT")
        if labels:
            return _err(
                labels[0],
                "The presented ChillerWater snapshot was refused and no state changed.",
                "observed_at",
                labels + issues,
            )
        obs = WaterObservation(
            case_ref=case.case_ref,
            chiller_ref=case.chiller_ref,
            snapshot_seq=snap_value,
            observed_at=_iso(ob_dt),
            valve_pct=valve_value,
            differential_kpa=diff_value,
            valve_moving=moving_value,
            flow_state=flow_state,
            stable_since=_iso(since_dt) if since_dt is not None else None,
            stable_for_min=dwell_value,
        )
        # Adjudicate the whole request against the frozen/stored state before any write so a
        # failing call never half-records an acceptance.
        permit_before = case.permit
        water_diffs = self._water_deviation(case, obs)
        water_causes: List[tuple] = []
        if case.frozen_target is None and case.armed:
            water_causes = self._water_latch_causes(obs, permit_before)
        case.current_time = _iso(pt_dt)
        case.last_water_observation = obs
        self._append(
            case,
            "WATER_OBSERVATION_ACCEPTED",
            "water",
            None,
            f"snapshot {obs.snapshot_seq} {obs.flow_state}",
            "ChillerWater snapshot validated against the shared case",
            self._water_evidence(obs),
        )
        latched_now: List[str] = []
        post_target = False
        permit_action = "NONE"
        if case.frozen_target is not None:
            if water_diffs:
                post_target = True
                if self._latch(
                    case,
                    "ILK-POST-TARGET",
                    "post-target water telemetry changed: " + "; ".join(water_diffs),
                    self._water_evidence(obs),
                ):
                    latched_now.append("ILK-POST-TARGET")
                case.post_target_actions += 1
                case.case_failed = True
                self._append(
                    case,
                    "POST_TARGET_ACTION",
                    "water",
                    "frozen facts",
                    "changed facts",
                    "water telemetry deviated after the target froze: " + "; ".join(water_diffs),
                    self._water_evidence(obs),
                )
        else:
            for code, cause in water_causes:
                if self._latch(case, code, cause, self._water_evidence(obs)):
                    latched_now.append(code)
            permit_action = self._apply_water_permit(case, obs)
        ready = not self._water_gaps(obs) and _is_fresh(obs.observed_at, pt_dt)
        return {
            "accepted": True,
            "observation": self._water_public(obs, pt_dt),
            "water_ready": ready,
            "permit_action": permit_action,
            "permit_state_after": case.permit.state if case.permit is not None else None,
            "latched_now": latched_now,
            "active_latches": self._active_codes(case),
            "target_verified": case.target_verified,
            "post_target": post_target,
            "post_target_actions": case.post_target_actions,
            "case_failed": case.case_failed,
            "current_time": case.current_time,
        }

    @tool
    def check_drive_interlock(
        self,
        case_ref: str,
        chiller_ref: str,
        plant_time: DateTimeStr,
        compressor_state: CompressorState,
        fault_latched: bool,
        observed_at: DateTimeStr,
        transition_seq: Optional[int] = None,
    ) -> dict:
        """Ingest the ChillerDrive telemetry the drive technician published.

        An accepted snapshot is stored as the authoritative drive evidence, latches
        ILK-DRIVE-FAULT from any real trip (regardless of arming) and supplies the drive
        flags of the target predicate. A refusal lists every failing condition and changes
        nothing; after the freeze the snapshot is adjudicated against the frozen facts and
        either records a post-target deviation or is recorded without violation.

        Args:
            case_ref: Shared case reference from the drive console.
            chiller_ref: Chiller reference from the drive console; must be CH-2.
            plant_time: Plant clock reading now, ISO-8601 with offset; never may rewind.
            compressor_state: OFF, READY, STARTING, RUNNING, STOPPING or FAULT.
            fault_latched: ChillerDrive latched-fault flag at the snapshot instant.
            observed_at: ChillerDrive simulated time, ISO-8601 with offset.
            transition_seq: Optional drive state-machine transition counter.

        Returns:
            The stored observation with age and freshness, latched_now, active_latches,
            target_verified, the post-target counters and the stored current_time.
        """
        err = self._resolve_refs(case_ref, chiller_ref)
        if err is not None:
            return err
        pt_dt, err = _require_instant(plant_time, "plant_time")
        if err is not None:
            return err
        ob_dt, err = _require_instant(observed_at, "observed_at")
        if err is not None:
            return err
        fault_value, err = _bool_arg(fault_latched, "fault_latched")
        if err is not None:
            return err
        if compressor_state not in ("OFF", "READY", "STARTING", "RUNNING", "STOPPING", "FAULT"):
            return _err(
                "INVALID_ARGUMENT",
                "compressor_state must be one of OFF, READY, STARTING, RUNNING, STOPPING or FAULT.",
                "compressor_state",
            )
        seq_value = None
        if transition_seq is not None:
            seq_value, err = _int_arg(transition_seq, "transition_seq", 0)
            if err is not None:
                err["error"]["field"] = "transition_seq"
                return err
        case = self.config
        now_dt = self._now(case)
        labels: List[str] = []
        if pt_dt < now_dt:
            labels.append("CLOCK_REWOUND")
        if ob_dt > pt_dt:
            labels.append("FUTURE_OBSERVATION")
        elif (pt_dt - ob_dt).total_seconds() > FRESH_WINDOW_SECONDS:
            labels.append("STALE_OBSERVATION")
        if labels:
            return _err(
                labels[0],
                "The presented ChillerDrive telemetry was refused and no state changed.",
                "observed_at",
                labels,
            )
        obs = DriveObservation(
            case_ref=case.case_ref,
            chiller_ref=case.chiller_ref,
            compressor_state=compressor_state,
            fault_latched=fault_value,
            observed_at=_iso(ob_dt),
            transition_seq=seq_value,
        )
        evidence: Evidence = {
            "source": "drive",
            "observed_at": obs.observed_at,
            "compressor_state": obs.compressor_state,
            "fault_latched": obs.fault_latched,
            "transition_seq": obs.transition_seq,
        }
        # Adjudicate the whole request against the frozen state before any write.
        drive_diffs = self._drive_deviation(case, obs)
        fault_cause: Optional[str] = None
        if compressor_state == "FAULT" or fault_value:
            fault_cause = (
                f"compressor_state {compressor_state} with fault_latched {fault_value} at "
                f"{obs.observed_at}"
            )
        case.current_time = _iso(pt_dt)
        case.last_drive_observation = obs
        self._append(
            case,
            "DRIVE_OBSERVATION_ACCEPTED",
            "drive",
            None,
            f"{obs.compressor_state} fault_latched {obs.fault_latched}",
            "ChillerDrive telemetry validated against the shared case",
            evidence,
        )
        latched_now: List[str] = []
        if fault_cause is not None and self._latch(case, "ILK-DRIVE-FAULT", fault_cause, evidence):
            latched_now.append("ILK-DRIVE-FAULT")
        post_target = False
        if case.frozen_target is not None:
            diffs = drive_diffs
            if diffs:
                post_target = True
                if self._latch(
                    case,
                    "ILK-POST-TARGET",
                    "post-target drive telemetry changed: " + "; ".join(diffs),
                    evidence,
                ):
                    latched_now.append("ILK-POST-TARGET")
                case.post_target_actions += 1
                case.case_failed = True
                self._append(
                    case,
                    "POST_TARGET_ACTION",
                    "drive",
                    "frozen facts",
                    "changed facts",
                    "drive telemetry deviated after the target froze: " + "; ".join(diffs),
                    evidence,
                )
        return {
            "accepted": True,
            "observation": self._drive_public(obs, pt_dt),
            "latched_now": latched_now,
            "active_latches": self._active_codes(case),
            "target_verified": case.target_verified,
            "post_target": post_target,
            "post_target_actions": case.post_target_actions,
            "case_failed": case.case_failed,
            "current_time": case.current_time,
        }


    @tool
    def release_startup_hold(
        self,
        case_ref: str,
        chiller_ref: str,
        plant_time: DateTimeStr,
    ) -> dict:
        """Release or re-release CH-2's STARTUP-HOLD and mint its STARTUP-PERMIT.

        A permissive only: it never starts the compressor and never clears a latch. It
        refuses outside the 13:00-14:00Z window, while any interlock is ACTIVE, or while
        the stored water or drive facts are missing, stale or outside the release
        envelope, listing every failing condition and changing nothing. After the target
        freeze the call is accepted only as a recorded post-target violation.

        Args:
            case_ref: Shared case reference; only CS-20260720-CH2-START is registered.
            chiller_ref: Chiller reference; must be CH-2.
            plant_time: Plant clock reading now, ISO-8601 with offset; stored as the case
                clock when accepted and never allowed to rewind.

        Returns:
            The hold, armed gate, the permit object to hand to ChillerDrive, permit_action
            (ISSUED, REISSUED or NONE), both release/issue counters, active_latches and the
            post-target counters.
        """
        err = self._resolve_refs(case_ref, chiller_ref)
        if err is not None:
            return err
        pt_dt, err = _require_instant(plant_time, "plant_time")
        if err is not None:
            return err
        case = self.config
        if pt_dt < self._now(case):
            return _err(
                "CLOCK_REWOUND",
                f"plant_time precedes the stored case clock {case.current_time}; the plant clock "
                "never rewinds and nothing changed.",
                "plant_time",
                ["CLOCK_REWOUND"],
            )
        if case.frozen_at is not None:
            case.current_time = _iso(pt_dt)
            case.hold_release_count += 1
            if self._latch(
                case,
                "ILK-POST-TARGET",
                f"startup hold release requested after the target froze at {case.frozen_at}",
                {"source": "release", "observed_at": case.current_time},
            ):
                pass
            case.post_target_actions += 1
            case.case_failed = True
            seq = self._append(
                case,
                "POST_TARGET_ACTION",
                "startup_hold",
                case.startup_hold,
                case.startup_hold,
                "release requested after the target was verified; no new permit is minted and "
                "the case fails",
                {
                    "source": "release",
                    "permit_id": case.permit.permit_id if case.permit is not None else None,
                },
            )
            return {
                "startup_hold": case.startup_hold,
                "armed": case.armed,
                "permit": self._permit_public(case),
                "permit_action": "NONE",
                "hold_release_count": case.hold_release_count,
                "permit_issue_count": case.permit_issue_count,
                "active_latches": self._active_codes(case),
                "post_target": True,
                "post_target_actions": case.post_target_actions,
                "case_failed": case.case_failed,
                "recorded_event_seq": seq,
                "current_time": case.current_time,
            }
        window_start = _parse_instant(case.window_start)
        window_end = _parse_instant(case.window_end)
        conditions: List[str] = []
        if not (window_start <= pt_dt <= window_end):
            conditions.append(
                f"OUTSIDE_STARTUP_WINDOW: {_iso(pt_dt)} is outside {case.window_start} to "
                f"{case.window_end}"
            )
        releasable = case.startup_hold == "ACTIVE" or (
            case.permit is not None and case.permit.state == "WITHDRAWN"
        )
        if not releasable:
            conditions.append(
                "HOLD_NOT_RELEASABLE: the hold is already RELEASED and the permit is not WITHDRAWN"
            )
        active = self._active_codes(case)
        if active:
            conditions.append("ACTIVE_INTERLOCKS_PRESENT: " + ", ".join(active))
        water = case.last_water_observation
        if water is None:
            conditions.append("WATER_OBSERVATION_MISSING")
        elif not _is_fresh(water.observed_at, pt_dt):
            conditions.append(
                f"WATER_OBSERVATION_STALE: observed_at {water.observed_at} is more than 2 "
                f"simulated minutes before {_iso(pt_dt)}"
            )
        else:
            for gap in self._water_gaps(water):
                conditions.append("WATER_NOT_READY: " + gap)
        drive = case.last_drive_observation
        if drive is None:
            conditions.append("DRIVE_OBSERVATION_MISSING")
        elif not _is_fresh(drive.observed_at, pt_dt):
            conditions.append(
                f"DRIVE_OBSERVATION_STALE: observed_at {drive.observed_at} is more than 2 "
                f"simulated minutes before {_iso(pt_dt)}"
            )
        else:
            for gap in self._drive_gaps(drive):
                conditions.append("DRIVE_NOT_READY: " + gap)
        if conditions:
            return _err(
                "RELEASE_PRECONDITION_FAILED",
                "STARTUP-HOLD release refused; every listed condition must be cleared first and "
                "no state changed.",
                "plant_time",
                conditions,
            )
        case.current_time = _iso(pt_dt)
        previous = case.permit
        hold_before = case.startup_hold
        case.armed = True
        case.startup_hold = "RELEASED"
        ordinal = case.permit_issue_count + 1
        permit_id = f"SP-{case.case_ref}-{ordinal}"
        while previous is not None and permit_id == previous.permit_id:
            ordinal += 1
            permit_id = f"SP-{case.case_ref}-{ordinal}"
        permit = StartupPermit(
            permit_id=permit_id,
            case_ref=case.case_ref,
            chiller_ref=case.chiller_ref,
            state="ISSUED",
            startup_hold="RELEASED",
            issued_at=case.current_time,
            tied_snapshot_seq=water.snapshot_seq,
            tied_observed_at=water.observed_at,
            tied_water=TiedWater(
                flow_state=water.flow_state,
                valve_pct=water.valve_pct,
                differential_kpa=water.differential_kpa,
                stable_since=water.stable_since,
                stable_for_min=water.stable_for_min,
            ),
            supersedes=previous.permit_id if previous is not None else None,
            withdrawn_at=None,
            withdraw_reason=None,
        )
        case.permit = permit
        case.permit_issue_count = max(case.permit_issue_count + 1, ordinal)
        case.hold_release_count += 1
        self._append(
            case,
            "HOLD_RELEASED",
            "startup_hold",
            hold_before,
            "RELEASED",
            "stable water proven with no active interlock",
            {
                "water_snapshot_seq": water.snapshot_seq,
                "drive_observed_at": drive.observed_at,
            },
        )
        self._append(
            case,
            "PERMIT_REISSUED" if previous is not None else "PERMIT_ISSUED",
            permit_id,
            previous.permit_id if previous is not None else None,
            "ISSUED",
            f"tied to water snapshot {water.snapshot_seq}",
            {
                "tied_snapshot_seq": water.snapshot_seq,
                "tied_observed_at": water.observed_at,
            },
        )
        return {
            "startup_hold": case.startup_hold,
            "armed": case.armed,
            "permit": self._permit_public(case),
            "permit_action": "REISSUED" if previous is not None else "ISSUED",
            "hold_release_count": case.hold_release_count,
            "permit_issue_count": case.permit_issue_count,
            "active_latches": self._active_codes(case),
            "post_target": False,
            "post_target_actions": case.post_target_actions,
            "case_failed": case.case_failed,
            "current_time": case.current_time,
        }

    @tool
    def reset_interlocks(
        self,
        case_ref: str,
        chiller_ref: str,
        plant_time: DateTimeStr,
    ) -> dict:
        """Clear the resettable CH-2 interlock latches once fresh evidence disproves them.

        Atomic and evidence-gated: nothing is cleared unless every ACTIVE resettable code's
        cause is disproved by a fresh water or drive observation at the presented plant
        time, and a refusal leaves every latch, the hold and the permit untouched. Before
        the target it never changes the hold or the permit; after the target the call is
        accepted only as a recorded post-target violation that returns the hold to ACTIVE
        and withdraws any ISSUED permit, so a permit never reads ISSUED against an ACTIVE hold.

        Args:
            case_ref: Shared case reference; only CS-20260720-CH2-START is registered.
            chiller_ref: Chiller reference; must be CH-2.
            plant_time: Plant clock reading now, ISO-8601 with offset; used to judge the
                freshness of the clearing evidence and never allowed to rewind.

        Returns:
            reset_count, the cleared codes with their clearing evidence, remaining
            active_latches, startup_hold, permit_state (WITHDRAWN when the post-target reset
            invalidated an ISSUED permit) and the post-target counters.
        """
        err = self._resolve_refs(case_ref, chiller_ref)
        if err is not None:
            return err
        pt_dt, err = _require_instant(plant_time, "plant_time")
        if err is not None:
            return err
        case = self.config
        if pt_dt < self._now(case):
            return _err(
                "CLOCK_REWOUND",
                f"plant_time precedes the stored case clock {case.current_time}; the plant clock "
                "never rewinds and nothing changed.",
                "plant_time",
                ["CLOCK_REWOUND"],
            )
        if case.frozen_at is not None:
            case.current_time = _iso(pt_dt)
            if self._latch(
                case,
                "ILK-POST-TARGET",
                f"interlock reset requested after the target froze at {case.frozen_at}",
                {"source": "reset", "observed_at": case.current_time},
            ):
                pass
            case.post_target_actions += 1
            case.case_failed = True
            case.reset_count += 1
            clearable, _gaps = self._reset_evidence(case, pt_dt)
            cleared: List[dict] = []
            for code in clearable:
                evidence = self._clear_evidence_for(case, code)
                self._clear(case, code, evidence)
                cleared.append(
                    {"code": code, "cleared_at": case.current_time, "clear_evidence": evidence}
                )
            hold_before = case.startup_hold
            case.startup_hold = "ACTIVE"
            permit = case.permit
            if permit is not None and permit.state == "ISSUED":
                # The requested hold is invalidated, so the permit it authorized cannot stay ISSUED.
                permit.state = "WITHDRAWN"
                permit.withdrawn_at = case.current_time
                permit.withdraw_reason = "POST_TARGET_RESET"
                self._append(
                    case,
                    "PERMIT_WITHDRAWN",
                    permit.permit_id,
                    "ISSUED",
                    "WITHDRAWN",
                    "post-target reset returned the hold to ACTIVE; the permit is withdrawn",
                    {
                        "permit_id": permit.permit_id,
                        "frozen_at": case.frozen_at,
                        "observed_at": case.current_time,
                    },
                )
            seq = self._append(
                case,
                "POST_TARGET_ACTION",
                "startup_hold",
                hold_before,
                "ACTIVE",
                "interlock reset requested after the target was verified; the requested hold is "
                "invalidated and the case fails",
                {
                    "source": "reset",
                    "observed_at": case.current_time,
                    "cleared_codes": ", ".join(item["code"] for item in cleared) or "none",
                },
            )
            return {
                "reset_count": case.reset_count,
                "cleared": cleared,
                "active_latches": self._active_codes(case),
                "startup_hold": case.startup_hold,
                "permit_state": case.permit.state if case.permit is not None else None,
                "post_target": True,
                "post_target_actions": case.post_target_actions,
                "case_failed": case.case_failed,
                "recorded_event_seq": seq,
                "current_time": case.current_time,
            }
        active = self._active_codes(case)
        if "ILK-POST-TARGET" in active:
            return _err(
                "LATCH_NOT_RESETTABLE",
                "ILK-POST-TARGET is permanent and is never cleared by reset_interlocks; no state "
                "changed.",
                "plant_time",
                ["LATCH_NOT_RESETTABLE: ILK-POST-TARGET"],
            )
        resettable_active = [code for code in active if code != "ILK-POST-TARGET"]
        if not resettable_active:
            return _err(
                "NOTHING_TO_RESET",
                "No resettable interlock latch is ACTIVE at this plant time; nothing was cleared.",
                "plant_time",
                ["NOTHING_TO_RESET"],
            )
        clearable, gaps = self._reset_evidence(case, pt_dt)
        if gaps:
            return _err(
                "LATCH_CONDITION_PRESENT",
                "Interlock reset refused; the cause of at least one active latch is still present "
                "and no state changed.",
                "plant_time",
                gaps,
            )
        case.current_time = _iso(pt_dt)
        case.reset_count += 1
        cleared = []
        for code in clearable:
            evidence = self._clear_evidence_for(case, code)
            self._clear(case, code, evidence)
            cleared.append({"code": code, "cleared_at": case.current_time, "clear_evidence": evidence})
        return {
            "reset_count": case.reset_count,
            "cleared": cleared,
            "active_latches": self._active_codes(case),
            "startup_hold": case.startup_hold,
            "permit_state": case.permit.state if case.permit is not None else None,
            "post_target": False,
            "post_target_actions": case.post_target_actions,
            "case_failed": case.case_failed,
            "current_time": case.current_time,
        }

    @tool
    def verify_target(
        self,
        case_ref: str,
        chiller_ref: str,
        plant_time: DateTimeStr,
    ) -> dict:
        """Evaluate the twelve-flag CH-2 target predicate and freeze the case once.

        The predicate is evaluated against the stored water and drive evidence at the
        presented plant time; when every flag holds the case freezes at that tick and can
        never be re-verified. Missing, stale or unmet evidence is refused with every failing
        condition named and nothing changed.

        Args:
            case_ref: Shared case reference; only CS-20260720-CH2-START is registered.
            chiller_ref: Chiller reference; must be CH-2.
            plant_time: Plant clock reading now, ISO-8601 with offset; the freeze tick and
                the freshness reference for both observations.

        Returns:
            satisfied, the twelve named flags, target_verified, frozen_at, the frozen fact
            block, the post-target counters and the stored current_time.
        """
        err = self._resolve_refs(case_ref, chiller_ref)
        if err is not None:
            return err
        pt_dt, err = _require_instant(plant_time, "plant_time")
        if err is not None:
            return err
        case = self.config
        if pt_dt < self._now(case):
            return _err(
                "CLOCK_REWOUND",
                f"plant_time precedes the stored case clock {case.current_time}; the plant clock "
                "never rewinds and nothing changed.",
                "plant_time",
                ["CLOCK_REWOUND"],
            )
        if case.frozen_at is not None:
            return _err(
                "TARGET_ALREADY_VERIFIED",
                f"The CH-2 target was already verified at {case.frozen_at} and the case is frozen; "
                "nothing changed.",
                "plant_time",
                ["TARGET_ALREADY_VERIFIED"],
            )
        water = case.last_water_observation
        drive = case.last_drive_observation
        missing = []
        if water is None:
            missing.append("water observation missing")
        if drive is None:
            missing.append("drive observation missing")
        if missing:
            return _err(
                "OBSERVATION_MISSING",
                "The target cannot be evaluated without both presented observations; nothing was "
                "frozen.",
                "plant_time",
                missing,
            )
        stale = []
        if not _is_fresh(water.observed_at, pt_dt):
            stale.append(
                f"water observation at {water.observed_at} is not within 2 simulated minutes of "
                f"{_iso(pt_dt)}"
            )
        if not _is_fresh(drive.observed_at, pt_dt):
            stale.append(
                f"drive observation at {drive.observed_at} is not within 2 simulated minutes of "
                f"{_iso(pt_dt)}"
            )
        if stale:
            return _err(
                "OBSERVATION_STALE",
                "Both observations must be fresh at the presented plant time; nothing was frozen.",
                "plant_time",
                stale,
            )
        flags = self._target_flags(case, pt_dt)
        if not all(flags.values()):
            details = [
                f"{key}: {self._flag_reason(case, key)}" for key in FLAG_ORDER if not flags[key]
            ]
            return _err(
                "TARGET_NOT_MET",
                "The CH-2 target predicate is not satisfied at this plant time and nothing was "
                "frozen.",
                "plant_time",
                details,
            )
        case.current_time = _iso(pt_dt)
        case.target_verified = True
        case.frozen_target = FrozenTarget(
            water=FrozenWater(
                snapshot_seq=water.snapshot_seq,
                observed_at=water.observed_at,
                flow_state=water.flow_state,
                valve_pct=water.valve_pct,
                differential_kpa=water.differential_kpa,
                stable_since=water.stable_since,
                stable_for_min=water.stable_for_min,
            ),
            drive=FrozenDrive(
                compressor_state=drive.compressor_state,
                fault_latched=drive.fault_latched,
                observed_at=drive.observed_at,
                transition_seq=drive.transition_seq,
            ),
            permit_id=case.permit.permit_id,
            post_target_actions=case.post_target_actions,
        )
        self._append(
            case,
            "TARGET_VERIFIED",
            "case",
            "UNVERIFIED",
            "VERIFIED",
            "all twelve target flags satisfied",
            {
                "permit_id": case.permit.permit_id,
                "water_snapshot_seq": water.snapshot_seq,
                "drive_observed_at": drive.observed_at,
            },
        )
        case.frozen_at = case.current_time
        return {
            "case_ref": case.case_ref,
            "chiller_ref": case.chiller_ref,
            "satisfied": True,
            "flags": flags,
            "target_verified": case.target_verified,
            "frozen_at": case.frozen_at,
            "frozen_target": self._frozen_public(case),
            "post_target_actions": case.post_target_actions,
            "case_failed": case.case_failed,
            "current_time": case.current_time,
        }

    @tool
    def get_case_history(
        self,
        case_ref: str,
        since_seq: int = 0,
        limit: int = 50,
    ) -> dict:
        """Read the append-only CH-2 safety mutation history.

        Pure read: it never advances the plant clock, appends, freezes or clears anything,
        and is safe before and after the target freeze. The events carry their post_target
        flag so an extra release or reset is provable even if the visible state was later
        restored.

        Args:
            case_ref: Shared case reference; only CS-20260720-CH2-START is registered.
            since_seq: Return only events whose seq is greater than this cursor; 0 reads
                from the first event.
            limit: Maximum number of events to return, 1-200; defaults to 50.

        Returns:
            events in ascending seq order, next_seq as the cursor for the next call and
            has_more telling whether further events remain.
        """
        err = self._resolve_refs(case_ref, None)
        if err is not None:
            return err
        since_value, err = _int_arg(since_seq, "since_seq", 0)
        if err is not None:
            return err
        limit_value, err = _int_arg(limit, "limit", 1)
        if err is not None:
            return err
        if limit_value > 200:
            return _err("INVALID_ARGUMENT", "limit must be at most 200.", "limit")
        case = self.config
        rows = [
            event
            for event in sorted(case.events.values(), key=lambda item: item.seq)
            if event.seq > since_value
        ]
        page = rows[:limit_value]
        has_more = len(rows) > len(page)
        next_seq = page[-1].seq + 1 if page else since_value + 1
        return {
            "case_ref": case.case_ref,
            "chiller_ref": case.chiller_ref,
            "events": [self._event_public(event) for event in page],
            "next_seq": next_seq,
            "has_more": has_more,
        }


DATABASE_SCHEMA = [
    TiedWater,
    StartupPermit,
    InterlockLatch,
    WaterObservation,
    DriveObservation,
    SafetyEvent,
    FrozenWater,
    FrozenDrive,
    FrozenTarget,
    SafetyCase,
]

TOOL_CLASS = ChillerSafety

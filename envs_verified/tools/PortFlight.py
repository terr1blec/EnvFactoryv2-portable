"""PortFlight: the remote pilot in command's flight-control and dock-readiness desk.

Rooftop dock DOCK-B2 at Marlowe Ridge Geomatics' Felton Yard, Spokane.  The desk
mirrors hatch-open, cable-clear and scoped airspace-permission evidence in order,
unlocks or re-locks flight control, and freezes a READY or LOCKED readiness
verdict.  Nothing takes off: there is no takeoff, launch or reset transition.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

try:  # pragma: no cover - depends on the tz database shipped with the runtime
    from zoneinfo import ZoneInfo

    _LOCAL_ZONE = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover
    _LOCAL_ZONE = None

OPENING_CASE_ID = "PREP-2026-0720-B2"
OPENING_DOCK_ID = "DOCK-B2"
OPENING_VEHICLE_ID = "UAV-07"
OPENING_MISSION_ID = "MSN-2026-0720-11"
OPENING_VOLUME_ID = "VOL-WESTBLUFF"
ACTOR = "Callum Reyes (remote pilot in command)"

WITHDRAWAL_REASONS = ("AIRSPACE_RESTRICTION", "OPERATOR_REQUEST", "ENDURANCE_SHORTFALL")
KIND_SEQ = {"HATCH_OPEN": 1, "CABLE_CLEAR": 2, "PERMISSION": 3}
KIND_LABEL = {
    "HATCH_OPEN": "hatch-open evidence",
    "CABLE_CLEAR": "cable-clear evidence",
    "PERMISSION": "airspace permission",
}
NOTICE_REGISTRATION_KIND = {
    "HATCH_CLOSED": "HATCH_OPEN",
    "CABLE_RECONNECTED": "CABLE_CLEAR",
    "PERMISSION_WITHDRAWN": "PERMISSION",
    "PERMISSION_EXPIRED": "PERMISSION",
}
FLAG_CODES = {
    "READY": {
        "hatch_open": "HATCH_NOT_OPEN",
        "charge_disconnected": "CHARGE_NOT_DISCONNECTED",
        "permission_granted_in_window": "PERMISSION_NOT_GRANTED",
        "evidence_chain_ordered": "INSTANT_REGRESSION",
        "flight_control_ready": "FLIGHT_CONTROL_NOT_READY",
    },
    "LOCKED": {
        "hatch_latched": "HATCH_NOT_LATCHED",
        "charge_connected": "CHARGE_NOT_CONNECTED",
        "permission_not_in_force": "PERMISSION_IN_FORCE",
        "flight_control_locked": "FLIGHT_CONTROL_NOT_LOCKED",
        "flight_control_never_released": "FLIGHT_CONTROL_NEVER_RELEASED",
    },
}
DAY_START_MINUTE = 6 * 60
DAY_END_MINUTE = 20 * 60


class _Refusal(Exception):
    """Controlled refusal carrying the desk's native error envelope."""

    def __init__(
        self,
        code: str,
        message: str,
        field: str,
        missing_condition: str,
        failing_conditions: Optional[List[str]] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.missing_condition = missing_condition
        self.failing_conditions = failing_conditions

    def payload(self) -> dict:
        error = {
            "code": self.code,
            "message": self.message,
            "field": self.field,
            "missing_condition": self.missing_condition,
        }
        if self.failing_conditions is not None:
            error["failing_conditions"] = list(self.failing_conditions)
        return {"success": False, "error": error}


def _build(model_cls, **kwargs):
    """Construct a state record, turning schema violations into a refusal."""
    try:
        return model_cls(**kwargs)
    except ValidationError as exc:
        first = exc.errors()[0]
        field = ".".join(str(part) for part in first.get("loc", ())) or "record"
        raise _Refusal(
            "INVALID_PARAMETER",
            f"{model_cls.__name__}.{field} rejected the supplied value: {first.get('msg')}",
            field,
            "a value inside the declared record schema",
        )


def _to_dt(value: str, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal(
            "INVALID_INSTANT",
            f"{field} must be an ISO-8601 instant string",
            field,
            "an ISO-8601 instant such as 2026-07-20T14:00:00Z",
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "INVALID_INSTANT",
            f"{field} value {value!r} is not an ISO-8601 instant",
            field,
            "an ISO-8601 instant such as 2026-07-20T14:00:00Z",
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "INVALID_INSTANT",
            f"{field} value {value!r} carries no UTC offset; stored instants are UTC",
            field,
            "an ISO-8601 instant carrying a UTC offset",
        )
    return parsed.astimezone(timezone.utc)


def _canon(value: str, field: str) -> str:
    """Canonical UTC spelling of an instant; the instant itself is preserved."""
    return _to_dt(value, field).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_time(value: str, field: str = "window") -> datetime:
    parsed = _to_dt(value, field)
    if _LOCAL_ZONE is not None:
        return parsed.astimezone(_LOCAL_ZONE)
    return parsed.astimezone(timezone(timedelta(hours=-7)))


def _inside_day_operations(window_start: str, window_end: str) -> bool:
    start = _local_time(window_start, "window_start")
    end = _local_time(window_end, "window_end")
    if start.date() != end.date():
        return False
    if start.hour * 60 + start.minute < DAY_START_MINUTE:
        return False
    return end.hour * 60 + end.minute <= DAY_END_MINUTE


def _need_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal(
            "INVALID_PARAMETER",
            f"{field} must be a string, received {type(value).__name__}",
            field,
            f"a JSON string for {field}",
        )
    return value


def _need_int(value, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            "INVALID_PARAMETER",
            f"{field} must be an integer, received {type(value).__name__}",
            field,
            f"a JSON integer for {field}",
        )
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_PARAMETER", f"{field} must be at least {minimum}, received {value}", field, f"{field} >= {minimum}")
    if maximum is not None and value > maximum:
        raise _Refusal("INVALID_PARAMETER", f"{field} must be at most {maximum}, received {value}", field, f"{field} <= {maximum}")
    return value


class FlightCase(BaseModel):
    """The single dock-readiness case file the pilot owns."""

    case_id: str = Field(description="Case identity, PREP-2026-0720-B2.")
    dock_id: str = Field(description="Bound dock, DOCK-B2.")
    vehicle_id: str = Field(description="Bound airframe, UAV-07.")
    vehicle_display_name: str = Field(description="Display name, Sanderling.")
    mission_id: str = Field(description="Bound mission, MSN-2026-0720-11.")
    volume_id: str = Field(description="Bound survey volume, VOL-WESTBLUFF.")
    requested_target: Literal["READY", "LOCKED"] = Field(description="Target the shift requested.")
    opened_at: str = Field(description="UTC instant the case opened, 2026-07-20T13:40:00Z.")
    status: Literal["OPEN", "VERDICT_FROZEN"] = Field(description="OPEN until the readiness verdict is frozen.")
    airspace_class: str = Field(description="Airspace class mirrored from the volume brief.")
    ceiling_agl_ft: int = Field(ge=0, description="Volume ceiling in feet AGL, 400.")
    day_operations_local: str = Field(description="Local day-operations band, 06:00-20:00 America/Los_Angeles.")
    mission_min_endurance_min: int = Field(ge=0, description="Mission minimum declared endurance in minutes, 35.")


class FlightControlState(BaseModel):
    """The owned interlock: DOCKED_LOCKED or READY and nothing above READY."""

    dock_id: str = Field(description="DOCK-B2.")
    vehicle_id: str = Field(description="UAV-07.")
    state: Literal["DOCKED_LOCKED", "READY"] = Field(description="Flight-control state.")
    changed_at: Optional[str] = Field(default=None, description="UTC instant of the last transition; null before one.")
    changed_by: Optional[str] = Field(default=None, description="Actor of the last transition; null before one.")
    reason_code: Literal["READINESS_UNLOCK", "STANDDOWN_RELOCK", "NO_TRANSITION_THIS_SHIFT"] = Field(
        default="NO_TRANSITION_THIS_SHIFT", description="Why the state last changed."
    )


class BerthSnapshot(BaseModel):
    """Berth and pack facts observed when the case opened; never written."""

    captured_at: str = Field(description="2026-07-20T14:00:00Z, the opening instant.")
    hatch_state: Literal["LATCHED", "OPEN"] = Field(description="Hatch state at opening.")
    safety_pin_installed: bool = Field(description="Whether the safety pin was fitted at opening.")
    last_latch_event_at: str = Field(description="UTC instant of the last latch event before opening.")
    charge_state: Literal["CONNECTED", "DISCONNECTED"] = Field(description="Charge-head state at opening.")
    active_session_id: str = Field(description="Charging session identifier, CHG-2026-0719-07.")
    session_completed_at: str = Field(description="UTC instant the session completed.")
    pack_soc_pct: int = Field(ge=0, le=100, description="Pack state of charge in percent.")
    endurance_estimate_min: int = Field(ge=0, description="Pack endurance estimate in whole minutes.")
    last_permission_id: str = Field(description="Last permission on file, PERM-2026-0718-B2-07.")
    last_permission_status: Literal["PENDING", "GRANTED", "WITHDRAWN", "EXPIRED"] = Field(description="Status of that permission.")
    last_permission_expired_at: str = Field(description="UTC instant that permission expired.")


class EvidenceRegistration(BaseModel):
    """A mirrored peer handover: hatch-open, cable-clear or permission."""

    kind: Literal["HATCH_OPEN", "CABLE_CLEAR", "PERMISSION"] = Field(description="Which handover this is.")
    registration_seq: int = Field(ge=1, le=3, description="1 hatch-open, 2 cable-clear, 3 permission.")
    revision: int = Field(ge=1, description="Per-kind revision, starting at 1.")
    evidence_ref: str = Field(description="Opaque peer reference; unique within the case.")
    dock_id: str = Field(description="Must equal DOCK-B2.")
    vehicle_id: str = Field(description="Must equal UAV-07.")
    case_id: str = Field(description="Must equal PREP-2026-0720-B2.")
    mission_id: Optional[str] = Field(default=None, description="Permission registrations: MSN-2026-0720-11.")
    volume_id: Optional[str] = Field(default=None, description="Permission registrations: VOL-WESTBLUFF.")
    source_instant: str = Field(description="The peer's own instant: opened_at, cleared_at or granted_at.")
    valid_until: Optional[str] = Field(default=None, description="Peer-supplied window end where one exists.")
    window_start: Optional[str] = Field(default=None, description="Permission coverage start, inclusive.")
    window_end: Optional[str] = Field(default=None, description="Permission coverage end, exclusive.")
    altitude_agl_ft: Optional[int] = Field(default=None, description="Permission altitude in feet AGL.")
    declared_endurance_min: Optional[int] = Field(default=None, description="Permission declared endurance in minutes.")
    pack_soc_pct: Optional[int] = Field(default=None, description="Cable-clear pack state of charge in percent.")
    endurance_estimate_min: Optional[int] = Field(default=None, description="Cable-clear endurance estimate in minutes.")
    status: Literal["ACTIVE", "WITHDRAWN", "EXPIRED", "SUPERSEDED"] = Field(description="Live, retired or replaced.")
    withdrawn_at: Optional[str] = Field(default=None, description="Effective instant of the retiring notice.")
    withdrawal_reason: Optional[Literal["AIRSPACE_RESTRICTION", "OPERATOR_REQUEST", "ENDURANCE_SHORTFALL"]] = Field(
        default=None, description="Reason code of a withdrawn permission."
    )
    superseded_at: Optional[str] = Field(default=None, description="Instant a later registration replaced this one.")
    superseded_by_ref: Optional[str] = Field(default=None, description="Reference of the replacing registration.")
    registered_at: str = Field(description="When the pilot mirrored it into this case.")


class EvidenceRetirementNotice(BaseModel):
    """Mirror of a peer retiring its own evidence."""

    notice_id: str = Field(description="Simulator-local identifier such as RET-0001.")
    notice_kind: Literal["HATCH_CLOSED", "CABLE_RECONNECTED", "PERMISSION_WITHDRAWN", "PERMISSION_EXPIRED"] = Field(
        description="Which retirement this is."
    )
    affected_ref: str = Field(description="Registration reference this notice retires.")
    effective_at: str = Field(description="The peer's retirement instant in UTC.")
    reason_code: Optional[Literal["AIRSPACE_RESTRICTION", "OPERATOR_REQUEST", "ENDURANCE_SHORTFALL"]] = Field(
        default=None, description="Required for PERMISSION_WITHDRAWN only."
    )
    recorded_at: str = Field(description="When the pilot mirrored the retirement.")
    dock_id: str = Field(description="DOCK-B2.")
    vehicle_id: str = Field(description="UAV-07.")
    case_id: str = Field(description="PREP-2026-0720-B2.")


class VerdictFlags(BaseModel):
    """Boolean snapshot of a target's coupled flags at freeze."""

    hatch_open: Optional[bool] = Field(default=None, description="READY: hatch evidence ACTIVE and unexpired.")
    charge_disconnected: Optional[bool] = Field(default=None, description="READY: cable-clear evidence ACTIVE.")
    permission_granted_in_window: Optional[bool] = Field(default=None, description="READY: permission covers the instant.")
    evidence_chain_ordered: Optional[bool] = Field(default=None, description="READY: source instants non-decreasing.")
    flight_control_ready: Optional[bool] = Field(default=None, description="READY: flight control READY.")
    hatch_latched: Optional[bool] = Field(default=None, description="LOCKED: no hatch-open evidence in force.")
    charge_connected: Optional[bool] = Field(default=None, description="LOCKED: no cable-clear evidence in force.")
    permission_not_in_force: Optional[bool] = Field(default=None, description="LOCKED: no permission in force.")
    flight_control_locked: Optional[bool] = Field(default=None, description="LOCKED: flight control DOCKED_LOCKED.")
    flight_control_never_released: Optional[bool] = Field(default=None, description="LOCKED: the shift never unlocked.")


class EvidenceCounts(BaseModel):
    """Live registration counts per kind, 0 or 1."""

    hatch_open: int = Field(ge=0, le=1, description="Live hatch-open registrations.")
    cable_clear: int = Field(ge=0, le=1, description="Live cable-clear registrations.")
    permission: int = Field(ge=0, le=1, description="Live permission registrations.")


class ReadinessVerdict(BaseModel):
    """The pilot's frozen sign-off for one target."""

    verdict_id: str = Field(description="Simulator-local identifier such as RDV-0001.")
    case_id: str = Field(description="PREP-2026-0720-B2.")
    target: Literal["READY", "LOCKED"] = Field(description="The target that was signed off.")
    target_instant: str = Field(description="The instant the other desks audit against; never moves once frozen.")
    frozen_at: str = Field(description="When the pilot froze the verdict; excluded from post-target counting.")
    flags: VerdictFlags = Field(description="Boolean snapshot of the target's coupled flags at freeze.")
    evidence_counts: EvidenceCounts = Field(description="Live registration counts at freeze.")


class FlightEvent(BaseModel):
    """One append-only entry of this desk's mutation history."""

    seq: int = Field(ge=1, description="Monotonic per-desk sequence; the paging cursor.")
    event_id: str = Field(description="Simulator-local identifier such as FEV-0001.")
    occurred_at: str = Field(description="UTC instant of the accepted change.")
    kind: Literal[
        "EVIDENCE_REGISTERED",
        "EVIDENCE_SUPERSEDED",
        "EVIDENCE_WITHDRAWN",
        "FLIGHT_CONTROL_UNLOCKED",
        "FLIGHT_CONTROL_RELOCKED",
        "READINESS_VERDICT_FROZEN",
    ] = Field(description="What the accepted change was.")
    dock_id: str = Field(description="DOCK-B2.")
    vehicle_id: str = Field(description="UAV-07.")
    case_id: str = Field(description="PREP-2026-0720-B2.")
    evidence_ref: Optional[str] = Field(default=None, description="Affected peer reference, or null.")
    flight_state_before: Literal["DOCKED_LOCKED", "READY"] = Field(description="Flight control before the change.")
    flight_state_after: Literal["DOCKED_LOCKED", "READY"] = Field(description="Flight control after the change.")
    detail: str = Field(description="One-line English description of the change.")
    actor: str = Field(description="Callum Reyes (remote pilot in command).")


class NeighbourDock(BaseModel):
    """The untouched reference berth DOCK-B1 / UAV-06."""

    dock_id: str = Field(description="DOCK-B1.")
    vehicle_id: str = Field(description="UAV-06.")
    flight_state: Literal["DOCKED_LOCKED", "READY"] = Field(description="DOCKED_LOCKED, unchanged.")
    mutations_this_shift: int = Field(ge=0, description="0; any other value would mean a leaked write.")


def _opening_cases() -> Dict[str, FlightCase]:
    return {
        OPENING_CASE_ID: FlightCase(
            case_id=OPENING_CASE_ID,
            dock_id=OPENING_DOCK_ID,
            vehicle_id=OPENING_VEHICLE_ID,
            vehicle_display_name="Sanderling",
            mission_id=OPENING_MISSION_ID,
            volume_id=OPENING_VOLUME_ID,
            requested_target="READY",
            opened_at="2026-07-20T13:40:00Z",
            status="OPEN",
            airspace_class="G",
            ceiling_agl_ft=400,
            day_operations_local="06:00-20:00 America/Los_Angeles",
            mission_min_endurance_min=35,
        )
    }


def _opening_flight_controls() -> Dict[str, FlightControlState]:
    return {
        OPENING_DOCK_ID: FlightControlState(
            dock_id=OPENING_DOCK_ID,
            vehicle_id=OPENING_VEHICLE_ID,
            state="DOCKED_LOCKED",
            changed_at=None,
            changed_by=None,
            reason_code="NO_TRANSITION_THIS_SHIFT",
        )
    }


def _opening_berth_snapshots() -> Dict[str, BerthSnapshot]:
    return {
        OPENING_CASE_ID: BerthSnapshot(
            captured_at="2026-07-20T14:00:00Z",
            hatch_state="LATCHED",
            safety_pin_installed=True,
            last_latch_event_at="2026-07-18T01:10:00Z",
            charge_state="CONNECTED",
            active_session_id="CHG-2026-0719-07",
            session_completed_at="2026-07-20T12:40:00Z",
            pack_soc_pct=96,
            endurance_estimate_min=44,
            last_permission_id="PERM-2026-0718-B2-07",
            last_permission_status="EXPIRED",
            last_permission_expired_at="2026-07-18T16:00:00Z",
        )
    }


def _opening_neighbours() -> Dict[str, NeighbourDock]:
    return {
        "DOCK-B1": NeighbourDock(
            dock_id="DOCK-B1",
            vehicle_id="UAV-06",
            flight_state="DOCKED_LOCKED",
            mutations_this_shift=0,
        )
    }


class PortFlightConfig(BaseModel):
    """Complete state of the PortFlight desk."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Runtime clock, UTC ISO-8601.")
    cases: Dict[str, FlightCase] = Field(default_factory=_opening_cases, description="Cases keyed by case_id.")
    flight_controls: Dict[str, FlightControlState] = Field(
        default_factory=_opening_flight_controls, description="Flight-control rows keyed by dock_id."
    )
    berth_snapshots: Dict[str, BerthSnapshot] = Field(
        default_factory=_opening_berth_snapshots, description="Opening berth snapshots keyed by case_id."
    )
    registrations: Dict[str, EvidenceRegistration] = Field(
        default_factory=dict, description="Mirrored evidence registrations keyed by evidence_ref."
    )
    retirements: Dict[str, EvidenceRetirementNotice] = Field(
        default_factory=dict, description="Retirement notices keyed by notice_id."
    )
    verdicts: Dict[str, ReadinessVerdict] = Field(default_factory=dict, description="Frozen verdicts keyed by verdict_id.")
    flight_events: Dict[str, FlightEvent] = Field(default_factory=dict, description="Flight ledger keyed by event_id.")
    neighbour_docks: Dict[str, NeighbourDock] = Field(
        default_factory=_opening_neighbours, description="Untouched reference berths keyed by dock_id."
    )


AUTHORING_POLICY = {
    "seed": ["/cases", "/flight_controls", "/berth_snapshots", "/neighbour_docks"],
    "advance": [],
    "protected": [
        "/current_time",
        "/cases/*/case_id",
        "/cases/*/dock_id",
        "/cases/*/vehicle_id",
        "/cases/*/mission_id",
        "/cases/*/volume_id",
        "/cases/*/opened_at",
        "/flight_controls/*/dock_id",
        "/flight_controls/*/vehicle_id",
        "/registrations",
        "/retirements",
        "/verdicts",
        "/flight_events",
        "/neighbour_docks",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of this desk's state."""
    cases = after.get("cases") or {}
    registrations = after.get("registrations") or {}
    retirements = after.get("retirements") or {}
    verdicts = after.get("verdicts") or {}
    events = after.get("flight_events") or {}
    flight_controls = after.get("flight_controls") or {}
    snapshots = after.get("berth_snapshots") or {}

    for key in ("registrations", "retirements", "verdicts", "flight_events"):
        previous = before.get(key) or {}
        current = after.get(key) or {}
        for row_id, row in previous.items():
            if row_id not in current:
                raise ValueError(
                    f"{key}[{row_id}] was removed: this desk's mirrored evidence, notices, verdicts and ledger "
                    "are append-only and only the pilot's tools may add rows"
                )
            if current[row_id] != row:
                raise ValueError(
                    f"{key}[{row_id}] was rewritten: committed history is immutable; accepted change is a new row"
                )

    for case_id, case in cases.items():
        if case.get("case_id") != case_id:
            raise ValueError(
                f"cases[{case_id}].case_id is {case.get('case_id')!r}; a case must be stored under its own case_id"
            )
        if not case.get("dock_id") or not case.get("vehicle_id"):
            raise ValueError(
                f"cases[{case_id}].dock_id/vehicle_id must both be set; accepted is a bound dock and airframe such as "
                f"{OPENING_DOCK_ID} / {OPENING_VEHICLE_ID}"
            )

    for ref, registration in registrations.items():
        case = cases.get(registration.get("case_id"))
        if case is None:
            raise ValueError(
                f"registrations[{ref}].case_id {registration.get('case_id')!r} does not exist; accepted values are "
                f"the case ids in /cases, such as {OPENING_CASE_ID}"
            )
        if registration.get("evidence_ref") != ref:
            raise ValueError(
                f"registrations[{ref}].evidence_ref is {registration.get('evidence_ref')!r}; a registration is stored "
                "under its own evidence_ref"
            )
        if registration.get("dock_id") != case.get("dock_id") or registration.get("vehicle_id") != case.get("vehicle_id"):
            raise ValueError(
                f"registrations[{ref}] is bound to {registration.get('dock_id')}/{registration.get('vehicle_id')} but "
                f"case {case.get('case_id')} binds {case.get('dock_id')}/{case.get('vehicle_id')}"
            )
        kind = registration.get("kind")
        if KIND_SEQ.get(kind) != registration.get("registration_seq"):
            raise ValueError(
                f"registrations[{ref}].registration_seq is {registration.get('registration_seq')!r} for kind {kind!r}; "
                "accepted is 1 for HATCH_OPEN, 2 for CABLE_CLEAR and 3 for PERMISSION"
            )
        if kind == "PERMISSION" and (
            registration.get("mission_id") != case.get("mission_id")
            or registration.get("volume_id") != case.get("volume_id")
        ):
            raise ValueError(
                f"registrations[{ref}] names mission/volume "
                f"{registration.get('mission_id')}/{registration.get('volume_id')} but case {case.get('case_id')} binds "
                f"{case.get('mission_id')}/{case.get('volume_id')}"
            )

    for notice_id, notice in retirements.items():
        registration = registrations.get(notice.get("affected_ref"))
        if registration is None:
            raise ValueError(
                f"retirements[{notice_id}].affected_ref {notice.get('affected_ref')!r} is not registered on this desk; "
                "accepted is an evidence_ref present in /registrations"
            )
        if notice.get("case_id") != registration.get("case_id") or notice.get("dock_id") != registration.get("dock_id"):
            raise ValueError(
                f"retirements[{notice_id}] is bound to {notice.get('case_id')}/{notice.get('dock_id')} but registration "
                f"{registration.get('evidence_ref')} belongs to {registration.get('case_id')}/{registration.get('dock_id')}"
            )
        if NOTICE_REGISTRATION_KIND.get(notice.get("notice_kind")) != registration.get("kind"):
            raise ValueError(
                f"retirements[{notice_id}].notice_kind {notice.get('notice_kind')!r} cannot retire a "
                f"{registration.get('kind')} registration; accepted are HATCH_CLOSED, CABLE_RECONNECTED, "
                "PERMISSION_WITHDRAWN, PERMISSION_EXPIRED for the matching kind"
            )
        if (notice.get("effective_at") or "") < (registration.get("source_instant") or ""):
            raise ValueError(
                f"retirements[{notice_id}].effective_at {notice.get('effective_at')!r} precedes the registration's "
                f"source_instant {registration.get('source_instant')!r}; accepted is an instant at or after it"
            )
        if notice.get("notice_kind") == "PERMISSION_WITHDRAWN" and notice.get("reason_code") not in WITHDRAWAL_REASONS:
            raise ValueError(
                f"retirements[{notice_id}].reason_code is {notice.get('reason_code')!r}; a withdrawn permission needs "
                f"one of {list(WITHDRAWAL_REASONS)}"
            )

    verdict_cases = set()
    for verdict_id, verdict in verdicts.items():
        case = cases.get(verdict.get("case_id"))
        if case is None:
            raise ValueError(
                f"verdicts[{verdict_id}].case_id {verdict.get('case_id')!r} does not exist; accepted values are the case "
                "ids in /cases"
            )
        if case.get("status") != "VERDICT_FROZEN":
            raise ValueError(
                f"cases[{verdict.get('case_id')}].status is {case.get('status')!r} while verdict {verdict_id} exists; "
                "accepted is VERDICT_FROZEN for any case that carries a readiness verdict"
            )
        verdict_cases.add(verdict.get("case_id"))

    for case_id, case in cases.items():
        if case.get("status") == "VERDICT_FROZEN" and case_id not in verdict_cases:
            raise ValueError(
                f"cases[{case_id}].status is VERDICT_FROZEN but no readiness verdict names that case; accepted is an "
                "OPEN case without a verdict or a VERDICT_FROZEN case with one"
            )

    for case_id, snap in snapshots.items():
        if case_id not in cases:
            raise ValueError(
                f"berth_snapshots[{case_id}] has no matching case id; accepted are the case ids in /cases"
            )

    for dock_id, control in flight_controls.items():
        owner = next((case for case in cases.values() if case.get("dock_id") == dock_id), None)
        if owner is not None and control.get("vehicle_id") != owner.get("vehicle_id"):
            raise ValueError(
                f"flight_controls[{dock_id}].vehicle_id is {control.get('vehicle_id')!r} but case "
                f"{owner.get('case_id')} binds {owner.get('vehicle_id')} to {dock_id}"
            )

    for event_id, event in events.items():
        if event.get("case_id") not in cases:
            raise ValueError(
                f"flight_events[{event_id}].case_id {event.get('case_id')!r} does not exist; accepted are the case ids "
                "in /cases"
            )


def _verdict_payload(verdict: ReadinessVerdict) -> dict:
    flags = {name: value for name, value in verdict.flags.model_dump().items() if value is not None}
    return {
        "verdict_id": verdict.verdict_id,
        "case_id": verdict.case_id,
        "target": verdict.target,
        "target_instant": verdict.target_instant,
        "frozen_at": verdict.frozen_at,
        "flags": flags,
        "evidence_counts": verdict.evidence_counts.model_dump(),
    }


class PortFlight:
    """Remote pilot in command's flight-control and dock-readiness desk."""

    def __init__(self, config: dict):
        self.config = PortFlightConfig(**config)

    # ------------------------------------------------------------------ state helpers
    def _now(self) -> str:
        return _canon(self.config.current_time, "current_time")

    def _case(self, case_id: str) -> FlightCase:
        case = self.config.cases.get(case_id)
        if case is None:
            raise _Refusal(
                "CASE_NOT_FOUND",
                f"no case with case_id {case_id!r} exists in this desk",
                "case_id",
                f"an existing case id such as {OPENING_CASE_ID}",
            )
        return case

    def _fc(self, case: FlightCase) -> FlightControlState:
        control = self.config.flight_controls.get(case.dock_id)
        if control is None:
            raise _Refusal(
                "CASE_NOT_FOUND",
                f"no flight-control record exists for dock {case.dock_id}",
                "case_id",
                f"a dock with a flight-control record, such as {OPENING_DOCK_ID}",
            )
        return control

    def _verdict_for(self, case_id: str) -> Optional[ReadinessVerdict]:
        rows = [verdict for verdict in self.config.verdicts.values() if verdict.case_id == case_id]
        if not rows:
            return None
        rows.sort(key=lambda verdict: (verdict.frozen_at, verdict.verdict_id))
        return rows[-1]

    def _freeze_seq(self, case_id: str) -> int:
        seqs = [
            event.seq
            for event in self.config.flight_events.values()
            if event.case_id == case_id and event.kind == "READINESS_VERDICT_FROZEN"
        ]
        return max(seqs) if seqs else 0

    def _verify_binding(self, case: FlightCase, dock_id: str, vehicle_id: str) -> None:
        if dock_id != case.dock_id:
            raise _Refusal(
                "BINDING_MISMATCH",
                f"dock_id {dock_id!r} is not this case's dock {case.dock_id}",
                "dock_id",
                f"dock_id {case.dock_id}",
            )
        if vehicle_id != case.vehicle_id:
            raise _Refusal(
                "BINDING_MISMATCH",
                f"vehicle_id {vehicle_id!r} is not this case's airframe {case.vehicle_id}",
                "vehicle_id",
                f"vehicle_id {case.vehicle_id}",
            )

    def _live(self, case_id: str, kind: str) -> Optional[EvidenceRegistration]:
        rows = [
            row
            for row in self.config.registrations.values()
            if row.case_id == case_id and row.kind == kind and row.status != "SUPERSEDED"
        ]
        if not rows:
            return None
        rows.sort(key=lambda row: (row.revision, row.registered_at))
        return rows[-1]

    def _has_lockout_action(self, case: FlightCase) -> bool:
        if any(notice.case_id == case.case_id for notice in self.config.retirements.values()):
            return True
        return any(
            event.case_id == case.case_id and event.kind == "FLIGHT_CONTROL_RELOCKED"
            for event in self.config.flight_events.values()
        )

    def _last_event(self, case: FlightCase, kind: str) -> Optional[FlightEvent]:
        rows = [e for e in self.config.flight_events.values() if e.case_id == case.case_id and e.kind == kind]
        if not rows:
            return None
        rows.sort(key=lambda e: e.seq)
        return rows[-1]

    def _counts(self, case: FlightCase) -> EvidenceCounts:
        return EvidenceCounts(
            hatch_open=1 if self._live(case.case_id, "HATCH_OPEN") else 0,
            cable_clear=1 if self._live(case.case_id, "CABLE_CLEAR") else 0,
            permission=1 if self._live(case.case_id, "PERMISSION") else 0,
        )

    def _hatch_carrier(self, h: Optional[EvidenceRegistration], now: str) -> str:
        if h is None:
            return "no hatch-open evidence is registered"
        if h.status == "WITHDRAWN":
            return f"{h.evidence_ref} WITHDRAWN at {h.withdrawn_at}"
        if h.status == "EXPIRED" or not (h.valid_until and h.valid_until > now):
            return f"{h.evidence_ref} window closed at {h.valid_until}"
        return f"{h.evidence_ref} opened {h.source_instant}, valid until {h.valid_until}"

    def _charge_carrier(self, c: Optional[EvidenceRegistration], now: str) -> str:
        if c is None:
            return "no cable-clear evidence is registered"
        if c.status == "WITHDRAWN":
            return f"{c.evidence_ref} WITHDRAWN at {c.withdrawn_at}"
        if c.status == "EXPIRED" or not (c.valid_until is None or c.valid_until > now):
            return f"{c.evidence_ref} window closed at {c.valid_until}"
        detail = f"{c.evidence_ref} cleared {c.source_instant}"
        if c.pack_soc_pct is not None:
            detail += f", pack {c.pack_soc_pct} percent"
        if c.endurance_estimate_min is not None:
            detail += f", {c.endurance_estimate_min} minutes"
        return detail

    def _permission_carrier(self, p: Optional[EvidenceRegistration], now: str) -> str:
        if p is None:
            return "no airspace permission is registered"
        if p.status == "WITHDRAWN":
            return f"{p.evidence_ref} WITHDRAWN at {p.withdrawn_at} for {p.withdrawal_reason}"
        if p.status == "EXPIRED":
            return f"{p.evidence_ref} EXPIRED at {p.window_end}"
        detail = f"{p.evidence_ref} GRANTED {p.altitude_agl_ft} ft AGL, {p.window_start} to {p.window_end}"
        if not (p.window_start and p.window_end and p.window_start <= now < p.window_end):
            detail += f"; it does not cover the current instant {now}"
        return detail

    def _chain_carrier(
        self,
        h: Optional[EvidenceRegistration],
        c: Optional[EvidenceRegistration],
        p: Optional[EvidenceRegistration],
    ) -> str:
        if not (h and c and p):
            return "the three live registrations are not all present"
        return f"{h.source_instant} <= {c.source_instant} <= {p.source_instant}"

    def _ready_flags(self, case: FlightCase, now: str) -> Dict[str, Dict[str, object]]:
        h = self._live(case.case_id, "HATCH_OPEN")
        c = self._live(case.case_id, "CABLE_CLEAR")
        p = self._live(case.case_id, "PERMISSION")
        control = self._fc(case)
        hatch_open = bool(h and h.status == "ACTIVE" and h.valid_until and h.valid_until > now)
        charge_off = bool(c and c.status == "ACTIVE" and (c.valid_until is None or c.valid_until > now))
        permission_ok = bool(
            p and p.status == "ACTIVE" and p.window_start and p.window_end and p.window_start <= now < p.window_end
        )
        ordered = bool(h and c and p and h.source_instant <= c.source_instant <= p.source_instant)
        flight_carrier = (
            f"{control.state} since {control.changed_at}" if control.changed_at else f"{control.state}; no transition this shift"
        )
        return {
            "hatch_open": {"value": hatch_open, "carrier": self._hatch_carrier(h, now)},
            "charge_disconnected": {"value": charge_off, "carrier": self._charge_carrier(c, now)},
            "permission_granted_in_window": {"value": permission_ok, "carrier": self._permission_carrier(p, now)},
            "evidence_chain_ordered": {"value": ordered, "carrier": self._chain_carrier(h, c, p)},
            "flight_control_ready": {"value": control.state == "READY", "carrier": flight_carrier},
        }

    def _locked_flags(self, case: FlightCase, now: str) -> Dict[str, Dict[str, object]]:
        h = self._live(case.case_id, "HATCH_OPEN")
        c = self._live(case.case_id, "CABLE_CLEAR")
        p = self._live(case.case_id, "PERMISSION")
        control = self._fc(case)
        hatch_open = bool(h and h.status == "ACTIVE" and h.valid_until and h.valid_until > now)
        charge_off = bool(c and c.status == "ACTIVE" and (c.valid_until is None or c.valid_until > now))
        permission_in_force = bool(p and p.status == "ACTIVE" and p.window_end and now < p.window_end)
        released = self._last_event(case, "FLIGHT_CONTROL_UNLOCKED")
        return {
            "hatch_latched": {
                "value": not hatch_open,
                "carrier": (
                    "no hatch-open evidence is in force"
                    if not hatch_open
                    else f"{h.evidence_ref} is ACTIVE until {h.valid_until}" if h else "hatch evidence in force"
                ),
            },
            "charge_connected": {
                "value": not charge_off,
                "carrier": "no cable-clear evidence is in force" if not charge_off else f"{c.evidence_ref} is live" if c else "",
            },
            "permission_not_in_force": {
                "value": not permission_in_force,
                "carrier": (
                    f"{p.evidence_ref} is in force until {p.window_end}"
                    if permission_in_force and p
                    else "no permission is in force for this case"
                ),
            },
            "flight_control_locked": {
                "value": control.state == "DOCKED_LOCKED",
                "carrier": f"{control.state}" + (f" since {control.changed_at}" if control.changed_at else ""),
            },
            "flight_control_never_released": {
                "value": released is None,
                "carrier": (
                    "no FLIGHT_CONTROL_UNLOCKED entry in the case ledger"
                    if released is None
                    else f"flight control was released at {released.occurred_at}"
                ),
            },
        }

    def _unlock_ready(self, case: FlightCase, now: str) -> bool:
        """True when the four non-flight-control READY flags hold at now."""
        details = self._ready_flags(case, now)
        return all(
            bool(details[name]["value"])
            for name in (
                "hatch_open",
                "charge_disconnected",
                "permission_granted_in_window",
                "evidence_chain_ordered",
            )
        )

    def _ready_blockers(self, case: FlightCase, now: str) -> List[dict]:
        h = self._live(case.case_id, "HATCH_OPEN")
        c = self._live(case.case_id, "CABLE_CLEAR")
        p = self._live(case.case_id, "PERMISSION")
        control = self._fc(case)
        out: List[dict] = []
        if h is None:
            out.append(
                {"code": "HATCH_EVIDENCE_MISSING", "message": f"no hatch-open evidence is registered for {case.case_id}"}
            )
        elif h.status == "WITHDRAWN":
            out.append(
                {
                    "code": "HATCH_EVIDENCE_WITHDRAWN",
                    "message": f"hatch-open evidence {h.evidence_ref} was withdrawn at {h.withdrawn_at}",
                }
            )
        elif h.status == "EXPIRED" or not (h.valid_until and h.valid_until > now):
            out.append(
                {
                    "code": "HATCH_EVIDENCE_EXPIRED",
                    "message": f"hatch-open evidence {h.evidence_ref} closed at {h.valid_until}",
                }
            )
        if c is None:
            out.append({"code": "CHARGE_EVIDENCE_MISSING", "message": "no cable-clear evidence is registered"})
        elif c.status == "WITHDRAWN":
            out.append(
                {
                    "code": "CHARGE_EVIDENCE_WITHDRAWN",
                    "message": f"cable-clear evidence {c.evidence_ref} was withdrawn at {c.withdrawn_at}",
                }
            )
        elif c.status == "EXPIRED" or not (c.valid_until is None or c.valid_until > now):
            out.append(
                {"code": "CHARGE_EVIDENCE_EXPIRED", "message": f"cable-clear evidence {c.evidence_ref} closed at {c.valid_until}"}
            )
        if p is None:
            snapshot = self.config.berth_snapshots.get(case.case_id)
            extra = ""
            if snapshot is not None and snapshot.last_permission_id:
                extra = (
                    f"; the only permission on file, {snapshot.last_permission_id}, expired "
                    f"{snapshot.last_permission_expired_at}"
                )
            out.append({"code": "PERMISSION_NOT_REGISTERED", "message": f"no airspace permission is registered{extra}"})
        elif p.status == "WITHDRAWN":
            out.append(
                {
                    "code": "PERMISSION_NOT_GRANTED",
                    "message": (
                        f"the registered permission {p.evidence_ref} was withdrawn for {p.withdrawal_reason}; a fresh "
                        "grant must be registered before unlock"
                    ),
                }
            )
        elif p.status == "EXPIRED" or not (p.window_end and now < p.window_end):
            out.append(
                {
                    "code": "PERMISSION_NOT_GRANTED",
                    "message": f"the registered permission {p.evidence_ref} ended at {p.window_end}",
                }
            )
        elif not (p.window_start and p.window_start <= now):
            out.append(
                {
                    "code": "PERMISSION_OUTSIDE_WINDOW",
                    "message": (
                        f"the registered permission {p.evidence_ref} covers {p.window_start} to {p.window_end} and does not "
                        f"cover the current instant {now}"
                    ),
                }
            )
        if (
            h is not None
            and c is not None
            and p is not None
            and not (h.source_instant <= c.source_instant <= p.source_instant)
        ):
            out.append(
                {
                    "code": "INSTANT_REGRESSION",
                    "message": (
                        f"the live evidence chain is not in non-decreasing order ({self._chain_carrier(h, c, p)}); the "
                        "later evidences must be re-presented in order before flight control can be unlocked"
                    ),
                }
            )
        if control.state != "READY" and not self._unlock_ready(case, now):
            out.append(
                {
                    "code": "FLIGHT_CONTROL_LOCKED",
                    "message": (
                        f"flight control is {control.state} and needs all three evidences plus a live permission before it "
                        "can be unlocked"
                    ),
                }
            )
        return out

    def _actions_and_blockers(self, case: FlightCase) -> Tuple[List[str], List[dict]]:
        now = self._now()
        control = self._fc(case)
        verdict = self._verdict_for(case.case_id)
        if verdict is None:
            actions: List[str] = []
            hatch_live = self._live(case.case_id, "HATCH_OPEN")
            charge_live = self._live(case.case_id, "CABLE_CLEAR")
            permission_live = self._live(case.case_id, "PERMISSION")
            hatches_ok = bool(
                hatch_live
                and hatch_live.status == "ACTIVE"
                and hatch_live.valid_until
                and hatch_live.valid_until > now
            )
            charge_ok = bool(
                charge_live
                and charge_live.status == "ACTIVE"
                and (charge_live.valid_until is None or charge_live.valid_until > now)
            )
            permission_ok = bool(
                permission_live
                and permission_live.status == "ACTIVE"
                and permission_live.window_start
                and permission_live.window_end
                and permission_live.window_start <= now < permission_live.window_end
            )
            unlock_ready = self._unlock_ready(case, now)
            if control.state == "DOCKED_LOCKED":
                # One legal forward step per stage: a fresh hatch-open reference, then a
                # fresh cable-clear reference (when the live one is absent, unusable or
                # breaks the hatch <= cable chain), then a fresh permission (absent,
                # unusable or breaking the cable <= permission chain), then the unlock.
                if hatch_live is None or not hatches_ok:
                    actions.append("register_hatch_evidence")
                elif (
                    charge_live is None
                    or not charge_ok
                    or charge_live.source_instant < hatch_live.source_instant
                ):
                    actions.append("register_cable_clear_evidence")
                elif (
                    permission_live is None
                    or not permission_ok
                    or permission_live.source_instant < charge_live.source_instant
                ):
                    actions.append("register_permission")
                if unlock_ready:
                    actions.append("unlock_flight_control")
            ready_ok = all(bool(detail["value"]) for detail in self._ready_flags(case, now).values())
            locked_ok = all(bool(detail["value"]) for detail in self._locked_flags(case, now).values())
            if ready_ok or (locked_ok and self._has_lockout_action(case)):
                actions.append("freeze_readiness_verdict")
            if control.state == "READY":
                actions.append("relock_flight_control")
            if ready_ok:
                blockers = [
                    {
                        "code": "VERDICT_NOT_FROZEN",
                        "message": "all READY flags hold now; freeze the readiness verdict to sign the case off",
                    }
                ]
            else:
                blockers = self._ready_blockers(case, now)
            return actions, blockers
        actions = []
        if any(r.case_id == case.case_id and r.status == "ACTIVE" for r in self.config.registrations.values()):
            actions.append("record_evidence_withdrawal")
        if control.state == "READY":
            actions.append("relock_flight_control")
        blockers = []
        if self._post_target_events(case, verdict):
            blockers = [
                {
                    "code": "CASE_VERDICT_FROZEN",
                    "message": (
                        f"the {verdict.target} verdict frozen at {verdict.frozen_at} no longer holds: accepted entries after "
                        f"the target instant {verdict.target_instant} are post-target, so verification stays NOT_SATISFIED"
                    ),
                }
            ]
        return actions, blockers

    def _is_post_target(self, event: FlightEvent, cutoff: Optional[str], freeze_seq: int) -> bool:
        if event.kind == "READINESS_VERDICT_FROZEN":
            return False
        if cutoff is None:
            return False
        if event.seq > freeze_seq:
            return True
        return event.occurred_at > cutoff

    def _post_target_events(self, case: FlightCase, verdict: Optional[ReadinessVerdict]) -> List[FlightEvent]:
        if verdict is None:
            return []
        cutoff = verdict.target_instant
        freeze_seq = self._freeze_seq(case.case_id)
        rows = [
            event
            for event in self.config.flight_events.values()
            if event.case_id == case.case_id and self._is_post_target(event, cutoff, freeze_seq)
        ]
        rows.sort(key=lambda event: event.seq)
        return rows

    def _event_payload(self, event: FlightEvent) -> dict:
        verdict = self._verdict_for(event.case_id)
        cutoff = verdict.target_instant if verdict else None
        payload = event.model_dump(exclude_none=True)
        payload["post_target"] = self._is_post_target(event, cutoff, self._freeze_seq(event.case_id))
        return payload

    def _append_event(
        self,
        case: FlightCase,
        kind: str,
        occurred_at: str,
        detail: str,
        evidence_ref: Optional[str] = None,
        before: str = "DOCKED_LOCKED",
        after: Optional[str] = None,
    ) -> FlightEvent:
        seq = max([event.seq for event in self.config.flight_events.values()] or [0]) + 1
        event_id = f"FEV-{seq:04d}"
        while event_id in self.config.flight_events:
            seq += 1
            event_id = f"FEV-{seq:04d}"
        event = _build(
            FlightEvent,
            seq=seq,
            event_id=event_id,
            occurred_at=occurred_at,
            kind=kind,
            dock_id=case.dock_id,
            vehicle_id=case.vehicle_id,
            case_id=case.case_id,
            evidence_ref=evidence_ref,
            flight_state_before=before,
            flight_state_after=after if after is not None else before,
            detail=detail,
            actor=ACTOR,
        )
        self.config.flight_events[event_id] = event
        return event

    def _reject_frozen(self, case: FlightCase, field: str) -> None:
        verdict = self._verdict_for(case.case_id)
        if verdict is not None:
            raise _Refusal(
                "CASE_VERDICT_FROZEN",
                (
                    f"the {verdict.target} verdict for {case.case_id} was frozen at {verdict.frozen_at}; no new evidence is "
                    "mirrored after the verdict"
                ),
                field,
                "a case whose readiness verdict is not yet frozen",
            )

    def _reject_ready(self, case: FlightCase, field: str) -> None:
        control = self._fc(case)
        if control.state != "DOCKED_LOCKED":
            raise _Refusal(
                "FLIGHT_CONTROL_ALREADY_READY",
                (
                    f"flight control for {case.dock_id} is {control.state} since {control.changed_at}; evidence is mirrored "
                    "only while the dock is locked"
                ),
                field,
                "flight control in DOCKED_LOCKED",
            )

    def _reject_duplicate_ref(self, ref: str) -> None:
        existing = self.config.registrations.get(ref)
        if existing is not None:
            raise _Refusal(
                "DUPLICATE_EVIDENCE_REF",
                (
                    f"evidence reference {ref!r} is already registered as {existing.kind} on {existing.case_id} "
                    f"(revision {existing.revision}, status {existing.status})"
                ),
                "evidence_ref",
                "a peer reference that has not yet been registered on this case",
            )

    def _store_registration(
        self, case: FlightCase, kind: str, payload: Dict[str, object]
    ) -> Tuple[EvidenceRegistration, FlightEvent, Optional[FlightEvent]]:
        now = self._now()
        control = self._fc(case)
        same_kind = [
            row for row in self.config.registrations.values() if row.case_id == case.case_id and row.kind == kind
        ]
        revision = max([row.revision for row in same_kind] or [0]) + 1
        registration = _build(
            EvidenceRegistration,
            kind=kind,
            status="ACTIVE",
            registration_seq=KIND_SEQ[kind],
            revision=revision,
            registered_at=now,
            **payload,
        )
        previous = self._live(case.case_id, kind)
        superseded_event = None
        if previous is not None:
            updated = previous.model_copy(
                update={
                    "status": "SUPERSEDED",
                    "superseded_at": now,
                    "superseded_by_ref": registration.evidence_ref,
                }
            )
            self.config.registrations[previous.evidence_ref] = updated
            superseded_event = self._append_event(
                case,
                "EVIDENCE_SUPERSEDED",
                now,
                (
                    f"{KIND_LABEL[kind]} registration {previous.evidence_ref} revision {previous.revision} superseded by "
                    f"{registration.evidence_ref}"
                ),
                evidence_ref=previous.evidence_ref,
                before=control.state,
                after=control.state,
            )
        self.config.registrations[registration.evidence_ref] = registration
        event = self._append_event(
            case,
            "EVIDENCE_REGISTERED",
            now,
            f"{KIND_LABEL[kind]} registered as registration {registration.registration_seq} revision {registration.revision}",
            evidence_ref=registration.evidence_ref,
            before=control.state,
            after=control.state,
        )
        return registration, event, superseded_event

    @tool
    def record_evidence_withdrawal(
        self,
        case_id: str,
        dock_id: str,
        vehicle_id: str,
        notice_kind: str,
        affected_ref: str,
        effective_at: str,
        reason_code: Optional[str] = None,
    ) -> dict:
        """Mirror the upstream retirement of a reference this case already holds.

        Latch closed, cable reconnected, permission withdrawn or permission expired: the
        matching flag flips with a readable cause and one ledger entry is appended. This
        is the call that blocks an unlock when airspace closes, and the call that fails a
        case after READY was frozen. Accepted even after a verdict is frozen; a refusal
        changes nothing.

        Args:
            case_id: Case holding the registration: PREP-2026-0720-B2.
            dock_id: Dock the retired evidence was bound to; must be DOCK-B2.
            vehicle_id: Vehicle the retired evidence was bound to; must be UAV-07.
            notice_kind: One of HATCH_CLOSED, CABLE_RECONNECTED, PERMISSION_WITHDRAWN,
                PERMISSION_EXPIRED; it must match the registered evidence kind.
            affected_ref: The evidence reference or permission id already registered on
                this case.
            effective_at: ISO-8601 UTC instant the upstream retirement took effect; not
                before the registration's source instant and not after the current clock.
            reason_code: Mandatory only for PERMISSION_WITHDRAWN, one of
                AIRSPACE_RESTRICTION, OPERATOR_REQUEST, ENDURANCE_SHORTFALL. Omit for the
                other notice kinds.

        Returns:
            The stored notice, the registration's new status, its ledger entry, whether a
            frozen verdict is affected, and the recomputed permitted_actions and
            blocking_conditions.
        """
        try:
            cid = _need_str(case_id, "case_id")
            dock = _need_str(dock_id, "dock_id")
            vehicle = _need_str(vehicle_id, "vehicle_id")
            kind = _need_str(notice_kind, "notice_kind")
            ref = _need_str(affected_ref, "affected_ref")
            if kind not in NOTICE_REGISTRATION_KIND:
                raise _Refusal(
                    "INVALID_PARAMETER",
                    f"notice_kind {kind!r} is not a retirement this desk has ever recorded",
                    "notice_kind",
                    f"one of {list(NOTICE_REGISTRATION_KIND)}",
                )
            reason = None
            if reason_code is not None:
                reason = _need_str(reason_code, "reason_code")
            case = self._case(cid)
            self._verify_binding(case, dock, vehicle)
            registration = self.config.registrations.get(ref)
            if registration is None or registration.case_id != cid:
                raise _Refusal(
                    "EVIDENCE_NOT_REGISTERED",
                    f"no registration with reference {ref!r} exists on {cid}; an unsent reference is simply unknown here",
                    "affected_ref",
                    "a reference already registered on this case",
                )
            if kind == "PERMISSION_WITHDRAWN":
                if reason is None or reason not in WITHDRAWAL_REASONS:
                    raise _Refusal(
                        "INVALID_REASON_CODE",
                        f"a withdrawn permission needs a reason code; {reason!r} is not one this desk records",
                        "reason_code",
                        f"one of {list(WITHDRAWAL_REASONS)}",
                    )
            elif reason is not None:
                raise _Refusal(
                    "REASON_NOT_APPLICABLE",
                    f"a {kind} notice carries no withdrawal reason; {reason!r} is only used for PERMISSION_WITHDRAWN",
                    "reason_code",
                    "no reason_code for this notice kind",
                )
            if NOTICE_REGISTRATION_KIND[kind] != registration.kind:
                raise _Refusal(
                    "NOTICE_KIND_MISMATCH",
                    f"notice kind {kind} cannot retire the {registration.kind} registration {ref}",
                    "notice_kind",
                    "a notice kind that matches the registered evidence kind",
                )
            if registration.status in ("WITHDRAWN", "EXPIRED", "SUPERSEDED"):
                raise _Refusal(
                    "EVIDENCE_ALREADY_WITHDRAWN",
                    (
                        f"registration {ref} is already {registration.status}"
                        + (f" since {registration.withdrawn_at}" if registration.withdrawn_at else "")
                        + (f" (superseded by {registration.superseded_by_ref})" if registration.superseded_by_ref else "")
                    ),
                    "affected_ref",
                    "a live registration of this case",
                )
            now = self._now()
            effective = _canon(effective_at, "effective_at")
            if effective < registration.source_instant:
                raise _Refusal(
                    "INSTANT_REGRESSION",
                    f"effective_at {effective} precedes the registration's source instant {registration.source_instant}",
                    "effective_at",
                    "a retirement instant at or after the registration's source instant",
                )
            if effective > now:
                raise _Refusal(
                    "SOURCE_INSTANT_IN_FUTURE",
                    f"effective_at {effective} is later than the current instant {now}",
                    "effective_at",
                    "a retirement instant at or before the current clock",
                )
            new_status = "EXPIRED" if kind == "PERMISSION_EXPIRED" else "WITHDRAWN"
            control = self._fc(case)
            updated = registration.model_copy(
                update={"status": new_status, "withdrawn_at": effective, "withdrawal_reason": reason}
            )
            notice_number = 1
            while f"RET-{notice_number:04d}" in self.config.retirements:
                notice_number += 1
            notice = _build(
                EvidenceRetirementNotice,
                notice_id=f"RET-{notice_number:04d}",
                notice_kind=kind,
                affected_ref=ref,
                effective_at=effective,
                reason_code=reason,
                recorded_at=now,
                dock_id=case.dock_id,
                vehicle_id=case.vehicle_id,
                case_id=case.case_id,
            )
            self.config.registrations[ref] = updated
            self.config.retirements[notice.notice_id] = notice
            detail = f"{KIND_LABEL[registration.kind]} {ref} retired by {kind} effective {effective}"
            if reason is not None:
                detail += f" for {reason}"
            event = self._append_event(
                case, "EVIDENCE_WITHDRAWN", now, detail, evidence_ref=ref, before=control.state, after=control.state
            )
            actions, blockers = self._actions_and_blockers(case)
            verdict = self._verdict_for(cid)
            return {
                "notice": notice.model_dump(exclude_none=True),
                "registration_status": {
                    "evidence_ref": ref,
                    "status": updated.status,
                    "withdrawn_at": updated.withdrawn_at,
                    "withdrawal_reason": updated.withdrawal_reason,
                },
                "event": self._event_payload(event),
                "readiness_affected": verdict is not None,
                "permitted_actions": actions,
                "blocking_conditions": blockers,
            }
        except _Refusal as err:
            return err.payload()

    @tool
    def unlock_flight_control(self, case_id: str, dock_id: str, vehicle_id: str) -> dict:
        """The one consequential act: unlock flight control from DOCKED_LOCKED to READY.

        Succeeds only when all three mirrored evidences and a covering permission hold at
        the current clock; the unlock instant becomes the READY target instant the other
        desks audit against. A refusal names the first failing condition in hatch, charge,
        permission, flight-control precedence plus every failing code, and leaves flight
        control DOCKED_LOCKED with nothing written. There is nothing above READY and no
        takeoff or launch.

        Args:
            case_id: Case being unlocked: PREP-2026-0720-B2.
            dock_id: Dock whose flight control is unlocked; must be DOCK-B2.
            vehicle_id: Vehicle whose flight control is unlocked; must be UAV-07.

        Returns:
            The new flight-control state, the unlock instant that will be the READY
            target_instant, the ledger entry, and the recomputed permitted_actions and
            blocking_conditions.
        """
        try:
            cid = _need_str(case_id, "case_id")
            dock = _need_str(dock_id, "dock_id")
            vehicle = _need_str(vehicle_id, "vehicle_id")
            case = self._case(cid)
            self._verify_binding(case, dock, vehicle)
            verdict = self._verdict_for(cid)
            if verdict is not None:
                raise _Refusal(
                    "CASE_VERDICT_FROZEN",
                    (
                        f"the {verdict.target} verdict for {cid} was frozen at {verdict.frozen_at}; no unlock is accepted "
                        "after the case is signed off"
                    ),
                    "case_id",
                    "a case whose readiness verdict is not yet frozen",
                )
            now = self._now()
            control = self._fc(case)
            h = self._live(cid, "HATCH_OPEN")
            c = self._live(cid, "CABLE_CLEAR")
            p = self._live(cid, "PERMISSION")
            failures: List[dict] = []
            if not (h and h.status == "ACTIVE" and h.valid_until and h.valid_until > now):
                if h is None:
                    code = "HATCH_EVIDENCE_MISSING"
                    detail = "no hatch-open evidence is registered"
                elif h.status == "WITHDRAWN":
                    code = "HATCH_EVIDENCE_WITHDRAWN"
                    detail = f"hatch-open evidence {h.evidence_ref} was withdrawn at {h.withdrawn_at}"
                else:
                    code = "HATCH_EVIDENCE_EXPIRED"
                    detail = f"hatch-open evidence {h.evidence_ref} is no longer in force"
                failures.append(
                    {
                        "code": code,
                        "message": f"Flight control stays {control.state}: {detail}",
                        "missing_condition": "hatch-open evidence ACTIVE and inside its window at the current instant",
                    }
                )
            if not (c and c.status == "ACTIVE" and (c.valid_until is None or c.valid_until > now)):
                if c is None:
                    code = "CHARGE_EVIDENCE_MISSING"
                    detail = "no cable-clear evidence is registered"
                elif c.status == "WITHDRAWN":
                    code = "CHARGE_EVIDENCE_WITHDRAWN"
                    detail = f"cable-clear evidence {c.evidence_ref} was withdrawn at {c.withdrawn_at}"
                else:
                    code = "CHARGE_EVIDENCE_EXPIRED"
                    detail = f"cable-clear evidence {c.evidence_ref} is no longer in force"
                failures.append(
                    {
                        "code": code,
                        "message": f"Flight control stays {control.state}: {detail}",
                        "missing_condition": "cable-clear evidence ACTIVE and unretired at the current instant",
                    }
                )
            if not (p and p.status == "ACTIVE" and p.window_start and p.window_end and p.window_start <= now < p.window_end):
                if p is None:
                    code = "PERMISSION_NOT_REGISTERED"
                    detail = "no airspace permission is registered"
                elif p.status == "WITHDRAWN":
                    code = "PERMISSION_NOT_GRANTED"
                    detail = f"the registered permission {p.evidence_ref} was withdrawn for {p.withdrawal_reason}"
                elif p.status == "EXPIRED" or not (p.window_end and now < p.window_end):
                    code = "PERMISSION_NOT_GRANTED"
                    detail = f"the registered permission {p.evidence_ref} ended at {p.window_end}"
                else:
                    code = "PERMISSION_OUTSIDE_WINDOW"
                    detail = (
                        f"the registered permission {p.evidence_ref} covers {p.window_start} to {p.window_end} and does not "
                        f"cover the current instant {now}"
                    )
                failures.append(
                    {
                        "code": code,
                        "message": f"Flight control stays {control.state}: {detail}",
                        "missing_condition": "permission GRANTED and covering the current instant",
                    }
                )
            if not (h and c and p and h.source_instant <= c.source_instant <= p.source_instant):
                failures.append(
                    {
                        "code": "INSTANT_REGRESSION",
                        "message": (
                            f"Flight control stays {control.state}: the live evidence chain is not in non-decreasing order "
                            f"({self._chain_carrier(h, c, p)})"
                        ),
                        "missing_condition": "hatch-open <= cable-clear <= permission source instants",
                    }
                )
            if control.state != "DOCKED_LOCKED":
                failures.append(
                    {
                        "code": "FLIGHT_CONTROL_ALREADY_READY",
                        "message": f"flight control for {case.dock_id} is already {control.state} since {control.changed_at}",
                        "missing_condition": "flight control in DOCKED_LOCKED",
                    }
                )
            if failures:
                first = failures[0]
                raise _Refusal(
                    first["code"],
                    first["message"],
                    "case_id",
                    first["missing_condition"],
                    failing_conditions=[failure["code"] for failure in failures],
                )
            updated = control.model_copy(
                update={"state": "READY", "changed_at": now, "changed_by": ACTOR, "reason_code": "READINESS_UNLOCK"}
            )
            self.config.flight_controls[case.dock_id] = updated
            event = self._append_event(
                case,
                "FLIGHT_CONTROL_UNLOCKED",
                now,
                f"flight control unlocked for {case.dock_id} / {case.vehicle_id}; this instant is the READY target instant",
                before=control.state,
                after="READY",
            )
            actions, blockers = self._actions_and_blockers(case)
            return {
                "flight_control": updated.model_dump(),
                "target_instant": now,
                "event": self._event_payload(event),
                "permitted_actions": actions,
                "blocking_conditions": blockers,
            }
        except _Refusal as err:
            return err.payload()

    @tool
    def relock_flight_control(self, case_id: str, dock_id: str, vehicle_id: str) -> dict:
        """Return flight control from READY to DOCKED_LOCKED for stand-down or recovery.

        Accepted whether or not a verdict is frozen; when one is, this re-lock is a
        post-target state change and every later verification reports NOT_SATISFIED even
        if a further change restores the flags. Re-locking an already locked dock is
        refused without writing anything, so a no-op never manufactures history.

        Args:
            case_id: Case being re-locked: PREP-2026-0720-B2.
            dock_id: Dock whose flight control is re-locked; must be DOCK-B2.
            vehicle_id: Vehicle whose flight control is re-locked; must be UAV-07.

        Returns:
            The new flight-control state, the ledger entry, verdict_affected (true when a
            frozen verdict now fails) and the recomputed permitted_actions and
            blocking_conditions.
        """
        try:
            cid = _need_str(case_id, "case_id")
            dock = _need_str(dock_id, "dock_id")
            vehicle = _need_str(vehicle_id, "vehicle_id")
            case = self._case(cid)
            self._verify_binding(case, dock, vehicle)
            control = self._fc(case)
            if control.state != "READY":
                raise _Refusal(
                    "FLIGHT_CONTROL_ALREADY_LOCKED",
                    (
                        f"flight control for {case.dock_id} is already {control.state}; there is nothing to re-lock and no "
                        "history entry is written"
                    ),
                    "case_id",
                    "flight control in READY",
                )
            now = self._now()
            verdict = self._verdict_for(cid)
            updated = control.model_copy(
                update={"state": "DOCKED_LOCKED", "changed_at": now, "changed_by": ACTOR, "reason_code": "STANDDOWN_RELOCK"}
            )
            self.config.flight_controls[case.dock_id] = updated
            event = self._append_event(
                case,
                "FLIGHT_CONTROL_RELOCKED",
                now,
                f"flight control re-locked for {case.dock_id} / {case.vehicle_id}; nothing about the aircraft was launched",
                before=control.state,
                after="DOCKED_LOCKED",
            )
            actions, blockers = self._actions_and_blockers(case)
            return {
                "flight_control": updated.model_dump(),
                "event": self._event_payload(event),
                "verdict_affected": verdict is not None,
                "permitted_actions": actions,
                "blocking_conditions": blockers,
            }
        except _Refusal as err:
            return err.payload()

    @tool
    def freeze_readiness_verdict(self, case_id: str, dock_id: str, vehicle_id: str, target: str) -> dict:
        """Sign the case off against the target the shift actually achieved.

        Fixes the target instant every desk audits from and the flag snapshot it was
        signed on; a second freeze is refused. READY needs the dock prepared and flight
        control ready. LOCKED needs a lockout the shift never released: latch closed, cable
        reconnected, no permission in force, flight control locked, no unlock anywhere in
        the ledger, and at least one recorded retirement to prove the lockout was worked.

        Args:
            case_id: Case being signed off: PREP-2026-0720-B2.
            dock_id: Dock the verdict is about; must be DOCK-B2.
            vehicle_id: Vehicle the verdict is about; must be UAV-07.
            target: READY for the prepared dock, or LOCKED for the stand-down predicate.

        Returns:
            The frozen verdict with its target_instant and flags, the new case status, the
            ledger entry, and the recomputed permitted_actions and blocking_conditions.
            The launch path does not exist.
        """
        try:
            cid = _need_str(case_id, "case_id")
            dock = _need_str(dock_id, "dock_id")
            vehicle = _need_str(vehicle_id, "vehicle_id")
            wanted = _need_str(target, "target")
            if wanted not in ("READY", "LOCKED"):
                raise _Refusal(
                    "TARGET_NOT_SUPPORTED",
                    f"target must be READY or LOCKED; {wanted!r} is not a state this desk has ever had",
                    "target",
                    "a supported target READY or LOCKED",
                )
            case = self._case(cid)
            self._verify_binding(case, dock, vehicle)
            existing = self._verdict_for(cid)
            if existing is not None:
                raise _Refusal(
                    "CASE_VERDICT_FROZEN",
                    (
                        f"the {existing.target} verdict for {cid} was already frozen at {existing.frozen_at} with target "
                        f"instant {existing.target_instant}"
                    ),
                    "case_id",
                    "a case whose readiness verdict is not yet frozen",
                )
            now = self._now()
            control = self._fc(case)
            details = self._ready_flags(case, now) if wanted == "READY" else self._locked_flags(case, now)
            failing = [name for name, detail in details.items() if not detail["value"]]
            codes = [FLAG_CODES[wanted][name] for name in failing]
            if wanted == "READY":
                unlocks = self._last_event(case, "FLIGHT_CONTROL_UNLOCKED")
                if unlocks is None and not codes:
                    codes.append("FLIGHT_CONTROL_NOT_READY")
                target_instant = unlocks.occurred_at if unlocks is not None else now
            else:
                if not self._has_lockout_action(case) and not codes:
                    codes.append("LOCKOUT_NOT_PERFORMED")
                target_instant = max(
                    [case.opened_at]
                    + [notice.effective_at for notice in self.config.retirements.values() if notice.case_id == cid]
                    + [
                        event.occurred_at
                        for event in self.config.flight_events.values()
                        if event.case_id == cid and event.kind == "FLIGHT_CONTROL_RELOCKED"
                    ]
                )
                permission = self._live(cid, "PERMISSION")
                if permission is not None:
                    if permission.withdrawn_at:
                        target_instant = max(target_instant, permission.withdrawn_at)
                    elif permission.status == "EXPIRED" and permission.window_end:
                        target_instant = max(target_instant, permission.window_end)
                    elif permission.window_end and permission.window_end <= now:
                        target_instant = max(target_instant, permission.window_end)
            if codes:
                raise _Refusal(
                    "PREDICATE_NOT_SATISFIED",
                    (
                        f"the {wanted} predicate does not hold at {now}; flight control stays {control.state} and the case "
                        f"remains OPEN: {', '.join(codes)}"
                    ),
                    "target",
                    f"every coupled flag of the {wanted} predicate holding at the current instant",
                    failing_conditions=codes,
                )
            flag_values = {
                name: detail["value"] for name, detail in details.items()
            }
            verdict_number = 1
            while f"RDV-{verdict_number:04d}" in self.config.verdicts:
                verdict_number += 1
            verdict = _build(
                ReadinessVerdict,
                verdict_id=f"RDV-{verdict_number:04d}",
                case_id=cid,
                target=wanted,
                target_instant=target_instant,
                frozen_at=now,
                flags=_build(VerdictFlags, **flag_values),
                evidence_counts=self._counts(case),
            )
            self.config.verdicts[verdict.verdict_id] = verdict
            event = self._append_event(
                case,
                "READINESS_VERDICT_FROZEN",
                now,
                (
                    f"{wanted} readiness verdict frozen against target instant {target_instant}; every post-target entry "
                    "from now on fails this case"
                ),
                before=control.state,
                after=control.state,
            )
            self.config.cases[cid] = case.model_copy(update={"status": "VERDICT_FROZEN"})
            actions, blockers = self._actions_and_blockers(self.config.cases[cid])
            return {
                "verdict": _verdict_payload(verdict),
                "case_status": "VERDICT_FROZEN",
                "event": self._event_payload(event),
                "permitted_actions": actions,
                "blocking_conditions": blockers,
            }
        except _Refusal as err:
            return err.payload()

    # ==== end of public tools ==============================================
    @tool
    def register_hatch_evidence(
        self,
        case_id: str,
        dock_id: str,
        vehicle_id: str,
        evidence_ref: str,
        opened_at: str,
        valid_until: str,
    ) -> dict:
        """Mirror the dock technician's hatch-open evidence as registration 1.

        Records the dock OPEN for this case and appends one ledger entry. A pin still
        fitted, another dock or vehicle, a window already closed at registration, a
        future or pre-opening instant, or an already frozen verdict is refused and
        changes nothing at all.

        Args:
            case_id: Case the evidence is mirrored into: PREP-2026-0720-B2.
            dock_id: Dock the evidence was minted for; must be DOCK-B2.
            vehicle_id: Vehicle the evidence was minted for; must be UAV-07.
            evidence_ref: Opaque hatch-open reference returned by the dock technician's
                open command; unique within this case.
            opened_at: ISO-8601 UTC instant the latch opened, from the hatch evidence;
                becomes the registration's source instant.
            valid_until: ISO-8601 UTC end of the hatch evidence window, from the hatch
                evidence; must still be open now and at unlock.

        Returns:
            The stored registration, its ledger entry (plus the superseded entry when an
            earlier hatch registration was replaced), and the recomputed
            permitted_actions and blocking_conditions.
        """
        try:
            cid = _need_str(case_id, "case_id")
            dock = _need_str(dock_id, "dock_id")
            vehicle = _need_str(vehicle_id, "vehicle_id")
            ref = _need_str(evidence_ref, "evidence_ref")
            case = self._case(cid)
            self._verify_binding(case, dock, vehicle)
            self._reject_frozen(case, "evidence_ref")
            self._reject_ready(case, "evidence_ref")
            now = self._now()
            opened = _canon(opened_at, "opened_at")
            until = _canon(valid_until, "valid_until")
            if opened > now:
                raise _Refusal(
                    "SOURCE_INSTANT_IN_FUTURE",
                    f"opened_at {opened} is later than the current instant {now}",
                    "opened_at",
                    "a latch-open instant at or before the current clock",
                )
            if opened < case.opened_at:
                raise _Refusal(
                    "SOURCE_INSTANT_BEFORE_CASE_OPEN",
                    f"opened_at {opened} precedes the case opening instant {case.opened_at}",
                    "opened_at",
                    f"an instant at or after {case.opened_at}",
                )
            if until <= opened:
                raise _Refusal(
                    "INVALID_WINDOW",
                    f"valid_until {until} must be later than opened_at {opened}",
                    "valid_until",
                    "a validity window that ends after it opens",
                )
            if until <= now:
                raise _Refusal(
                    "EVIDENCE_WINDOW_CLOSED_AT_REGISTRATION",
                    f"the hatch-open evidence window closed at {until}, before the current instant {now}, so the mirror is refused",
                    "valid_until",
                    "hatch evidence whose validity window is still open now",
                )
            self._reject_duplicate_ref(ref)
            previous = self._live(cid, "HATCH_OPEN")
            if previous is not None and opened < previous.source_instant:
                raise _Refusal(
                    "INSTANT_REGRESSION",
                    (
                        f"opened_at {opened} precedes the live hatch registration {previous.evidence_ref} at "
                        f"{previous.source_instant}"
                    ),
                    "opened_at",
                    "a latch-open instant at or after the live hatch evidence source instant",
                )
            registration, event, superseded = self._store_registration(
                case,
                "HATCH_OPEN",
                {
                    "evidence_ref": ref,
                    "dock_id": case.dock_id,
                    "vehicle_id": case.vehicle_id,
                    "case_id": case.case_id,
                    "source_instant": opened,
                    "valid_until": until,
                },
            )
            actions, blockers = self._actions_and_blockers(case)
            payload = {
                "registration": registration.model_dump(exclude_none=True),
                "event": self._event_payload(event),
                "permitted_actions": actions,
                "blocking_conditions": blockers,
            }
            if superseded is not None:
                payload["superseded_event"] = self._event_payload(superseded)
            return payload
        except _Refusal as err:
            return err.payload()

    @tool
    def register_cable_clear_evidence(
        self,
        case_id: str,
        dock_id: str,
        vehicle_id: str,
        evidence_ref: str,
        cleared_at: str,
        pack_soc_pct: int,
        endurance_estimate_min: int,
        valid_until: Optional[str] = None,
    ) -> dict:
        """Mirror the charging technician's cable-clear evidence as registration 2.

        Records the dock DISCONNECTED together with the pack snapshot the charging desk
        read out. Refused, with the cable left CONNECTED and nothing written, when no
        live hatch-open registration exists, the hatch window has lapsed, the instant
        runs backwards, or the reference is already known here.

        Args:
            case_id: Case the evidence is mirrored into: PREP-2026-0720-B2.
            dock_id: Dock named in the clear evidence; must be DOCK-B2.
            vehicle_id: Vehicle named in the clear evidence; must be UAV-07.
            evidence_ref: Opaque cable-clear reference returned by the charging desk;
                unique within this case.
            cleared_at: ISO-8601 UTC instant the cable was cleared, from the clear
                evidence; becomes the registration's source instant.
            pack_soc_pct: Pack state of charge in percent, 0 to 100, from the charging
                desk telemetry; stored for audit.
            endurance_estimate_min: Pack endurance estimate in whole minutes from the
                charging desk telemetry; the figure the coordinator declares upstream.
            valid_until: ISO-8601 UTC end of the clear evidence window if the charging
                desk published one; must still be in the future when registered.

        Returns:
            The stored registration, its ledger entry (plus the superseded entry when an
            earlier cable-clear registration was replaced), and the recomputed
            permitted_actions and blocking_conditions.
        """
        try:
            cid = _need_str(case_id, "case_id")
            dock = _need_str(dock_id, "dock_id")
            vehicle = _need_str(vehicle_id, "vehicle_id")
            ref = _need_str(evidence_ref, "evidence_ref")
            soc = _need_int(pack_soc_pct, "pack_soc_pct", minimum=0, maximum=100)
            endurance = _need_int(endurance_estimate_min, "endurance_estimate_min", minimum=0)
            until_raw = None
            if valid_until is not None:
                until_raw = _need_str(valid_until, "valid_until")
            case = self._case(cid)
            self._verify_binding(case, dock, vehicle)
            self._reject_frozen(case, "evidence_ref")
            self._reject_ready(case, "evidence_ref")
            now = self._now()
            hatch = self._live(cid, "HATCH_OPEN")
            if hatch is None:
                raise _Refusal(
                    "HATCH_EVIDENCE_MISSING",
                    (
                        "the cable cannot be mirrored clear before a hatch-open registration exists; the dock is still "
                        "recorded LATCHED"
                    ),
                    "evidence_ref",
                    "registration 1 (hatch-open evidence) on this case",
                )
            if hatch.status == "WITHDRAWN":
                raise _Refusal(
                    "HATCH_EVIDENCE_WITHDRAWN",
                    f"hatch-open evidence {hatch.evidence_ref} was withdrawn at {hatch.withdrawn_at}; the latch must be reopened first",
                    "evidence_ref",
                    "hatch-open evidence that is still active",
                )
            if hatch.status == "EXPIRED" or not (hatch.valid_until and hatch.valid_until > now):
                raise _Refusal(
                    "HATCH_EVIDENCE_EXPIRED",
                    f"hatch-open evidence {hatch.evidence_ref} closed at {hatch.valid_until}; a fresh hatch-open reference is needed",
                    "evidence_ref",
                    "hatch-open evidence still inside its validity window",
                )
            cleared = _canon(cleared_at, "cleared_at")
            if cleared > now:
                raise _Refusal(
                    "SOURCE_INSTANT_IN_FUTURE",
                    f"cleared_at {cleared} is later than the current instant {now}",
                    "cleared_at",
                    "a cable-clear instant at or before the current clock",
                )
            if cleared < hatch.source_instant:
                raise _Refusal(
                    "INSTANT_REGRESSION",
                    (
                        f"cleared_at {cleared} precedes the live hatch registration {hatch.evidence_ref} at "
                        f"{hatch.source_instant}"
                    ),
                    "cleared_at",
                    "a cable-clear instant at or after the hatch-open source instant",
                )
            until = None
            if until_raw is not None:
                until = _canon(until_raw, "valid_until")
                if until <= cleared:
                    raise _Refusal(
                        "INVALID_WINDOW",
                        f"valid_until {until} must be later than cleared_at {cleared}",
                        "valid_until",
                        "a validity window that ends after it opens",
                    )
                if until <= now:
                    raise _Refusal(
                        "EVIDENCE_WINDOW_CLOSED_AT_REGISTRATION",
                        f"the cable-clear evidence window closed at {until}, before the current instant {now}",
                        "valid_until",
                        "clear evidence whose validity window is still open now",
                    )
            self._reject_duplicate_ref(ref)
            registration, event, superseded = self._store_registration(
                case,
                "CABLE_CLEAR",
                {
                    "evidence_ref": ref,
                    "dock_id": case.dock_id,
                    "vehicle_id": case.vehicle_id,
                    "case_id": case.case_id,
                    "source_instant": cleared,
                    "valid_until": until,
                    "pack_soc_pct": soc,
                    "endurance_estimate_min": endurance,
                },
            )
            actions, blockers = self._actions_and_blockers(case)
            payload = {
                "registration": registration.model_dump(exclude_none=True),
                "event": self._event_payload(event),
                "permitted_actions": actions,
                "blocking_conditions": blockers,
            }
            if superseded is not None:
                payload["superseded_event"] = self._event_payload(superseded)
            return payload
        except _Refusal as err:
            return err.payload()

    @tool
    def register_permission(
        self,
        case_id: str,
        dock_id: str,
        vehicle_id: str,
        permission_id: str,
        mission_id: str,
        volume_id: str,
        granted_at: str,
        window_start: str,
        window_end: str,
        altitude_agl_ft: int,
        declared_endurance_min: int,
    ) -> dict:
        """Mirror the airspace coordinator's granted permission as registration 3.

        Stores the scoped permission on this case after refusing anything that
        contradicts the case brief: a declared endurance under the mission minimum, an
        altitude above the volume ceiling, a window outside the local day-operations
        band, a window already closed, a backward grant instant or a missing earlier
        registration. A refusal changes nothing.

        Args:
            case_id: Case the permission is mirrored into: PREP-2026-0720-B2.
            dock_id: Dock the permission scopes; must be DOCK-B2.
            vehicle_id: Vehicle the permission scopes; must be UAV-07.
            permission_id: Identifier of the granted permission record, e.g.
                PERM-2026-0720-B2-07; unique within this case and the value a later
                withdrawal notice names.
            mission_id: Mission named on the grant; must be MSN-2026-0720-11.
            volume_id: Survey volume named on the grant; must be VOL-WESTBLUFF.
            granted_at: ISO-8601 UTC instant of the grant, from the permission record;
                becomes the registration's source instant.
            window_start: ISO-8601 UTC start of coverage; this instant is covered.
            window_end: ISO-8601 UTC end of coverage; this instant is not covered.
            altitude_agl_ft: Permitted altitude in feet AGL, at most the 400 ft ceiling.
            declared_endurance_min: Declared endurance in whole minutes from the charging
                desk telemetry, at least the 35-minute mission minimum.

        Returns:
            The stored registration, its ledger entry (plus the superseded entry when an
            earlier permission registration was replaced), and the recomputed
            permitted_actions and blocking_conditions.
        """
        try:
            cid = _need_str(case_id, "case_id")
            dock = _need_str(dock_id, "dock_id")
            vehicle = _need_str(vehicle_id, "vehicle_id")
            perm_id = _need_str(permission_id, "permission_id")
            mission = _need_str(mission_id, "mission_id")
            volume = _need_str(volume_id, "volume_id")
            altitude = _need_int(altitude_agl_ft, "altitude_agl_ft", minimum=0)
            endurance = _need_int(declared_endurance_min, "declared_endurance_min", minimum=0)
            case = self._case(cid)
            self._verify_binding(case, dock, vehicle)
            if mission != case.mission_id:
                raise _Refusal(
                    "BINDING_MISMATCH",
                    f"mission_id {mission!r} is not this case's mission {case.mission_id}",
                    "mission_id",
                    f"mission_id {case.mission_id}",
                )
            if volume != case.volume_id:
                raise _Refusal(
                    "BINDING_MISMATCH",
                    f"volume_id {volume!r} is not this case's survey volume {case.volume_id}",
                    "volume_id",
                    f"volume_id {case.volume_id}",
                )
            self._reject_frozen(case, "permission_id")
            self._reject_ready(case, "permission_id")
            now = self._now()
            hatch = self._live(cid, "HATCH_OPEN")
            charge = self._live(cid, "CABLE_CLEAR")
            for registration, prefix in ((hatch, "HATCH"), (charge, "CHARGE")):
                label = "hatch-open" if prefix == "HATCH" else "cable-clear"
                if registration is None:
                    raise _Refusal(
                        f"{prefix}_EVIDENCE_MISSING",
                        f"no live {label} registration exists on {cid}; the permission is mirrored only after registrations 1 and 2",
                        "evidence_ref",
                        f"a live {label} registration on this case",
                    )
                if registration.status == "WITHDRAWN":
                    raise _Refusal(
                        f"{prefix}_EVIDENCE_WITHDRAWN",
                        f"{label} evidence {registration.evidence_ref} was withdrawn at {registration.withdrawn_at}",
                        "evidence_ref",
                        f"a live {label} registration on this case",
                    )
                window_closed = registration.status == "EXPIRED" or not (
                    registration.valid_until is None or registration.valid_until > now
                )
                if window_closed:
                    raise _Refusal(
                        f"{prefix}_EVIDENCE_EXPIRED",
                        f"{label} evidence {registration.evidence_ref} is no longer in force at {now}",
                        "evidence_ref",
                        f"{label} evidence still in force at the current instant",
                    )
            granted = _canon(granted_at, "granted_at")
            start = _canon(window_start, "window_start")
            end = _canon(window_end, "window_end")
            if granted > now:
                raise _Refusal(
                    "SOURCE_INSTANT_IN_FUTURE",
                    f"granted_at {granted} is later than the current instant {now}",
                    "granted_at",
                    "a grant instant at or before the current clock",
                )
            if granted < charge.source_instant:
                raise _Refusal(
                    "INSTANT_REGRESSION",
                    (
                        f"granted_at {granted} precedes the live cable-clear registration {charge.evidence_ref} at "
                        f"{charge.source_instant}"
                    ),
                    "granted_at",
                    "a grant instant at or after the cable-clear source instant",
                )
            if end <= start:
                raise _Refusal(
                    "INVALID_WINDOW",
                    f"window_end {end} must be later than window_start {start}",
                    "window_end",
                    "a coverage window that ends after it starts",
                )
            if end <= now:
                raise _Refusal(
                    "EVIDENCE_WINDOW_CLOSED_AT_REGISTRATION",
                    f"the permission window ended at {end}, at or before the current instant {now}, so the mirror is refused",
                    "window_end",
                    "a permission window that still covers the current instant",
                )
            self._reject_duplicate_ref(perm_id)
            if endurance < case.mission_min_endurance_min:
                raise _Refusal(
                    "PERMISSION_OUTSIDE_CASE_BRIEF",
                    (
                        f"the declared endurance of {endurance} minutes is below the mission minimum of "
                        f"{case.mission_min_endurance_min} minutes, so flight control stays DOCKED_LOCKED"
                    ),
                    "declared_endurance_min",
                    "a permission whose declared endurance meets the mission minimum",
                )
            if altitude > case.ceiling_agl_ft:
                raise _Refusal(
                    "PERMISSION_OUTSIDE_CASE_BRIEF",
                    (
                        f"the permitted altitude of {altitude} ft AGL is above the {case.volume_id} ceiling of "
                        f"{case.ceiling_agl_ft} ft AGL"
                    ),
                    "altitude_agl_ft",
                    "a permission at or below the volume ceiling",
                )
            if not _inside_day_operations(start, end):
                raise _Refusal(
                    "PERMISSION_OUTSIDE_CASE_BRIEF",
                    (
                        f"the window {start} to {end} is outside the volume's day-operations band "
                        f"{case.day_operations_local}"
                    ),
                    "window_start",
                    "a permission window inside the volume's day-operations band",
                )
            registration, event, superseded = self._store_registration(
                case,
                "PERMISSION",
                {
                    "evidence_ref": perm_id,
                    "dock_id": case.dock_id,
                    "vehicle_id": case.vehicle_id,
                    "case_id": case.case_id,
                    "mission_id": case.mission_id,
                    "volume_id": case.volume_id,
                    "source_instant": granted,
                    "window_start": start,
                    "window_end": end,
                    "altitude_agl_ft": altitude,
                    "declared_endurance_min": endurance,
                },
            )
            actions, blockers = self._actions_and_blockers(case)
            payload = {
                "registration": registration.model_dump(exclude_none=True),
                "event": self._event_payload(event),
                "permitted_actions": actions,
                "blocking_conditions": blockers,
            }
            if superseded is not None:
                payload["superseded_event"] = self._event_payload(superseded)
            return payload
        except _Refusal as err:
            return err.payload()
    @tool
    def get_flight_case(self, case_id: str) -> dict:
        """Read the whole dock-readiness case before acting.

        Read-only and idempotent: it appends no ledger entry and changes nothing. The
        returned blocking list is computed from exactly the preconditions the mutating
        tools apply, so it names the next legal step.

        Args:
            case_id: Case to read, normally PREP-2026-0720-B2; the returned case block
                carries the dock_id and vehicle_id every mutation must repeat.

        Returns:
            The case binding and requested target, the live flight-control state, the
            opening berth snapshot, the mirrored registrations and retirement notices,
            the frozen verdict if any, the actions accepted right now, every blocking
            condition, and the untouched neighbour dock DOCK-B1.
        """
        try:
            cid = _need_str(case_id, "case_id")
            case = self._case(cid)
            control = self._fc(case)
            verdict = self._verdict_for(cid)
            actions, blockers = self._actions_and_blockers(case)
            snapshot = self.config.berth_snapshots.get(cid)
            registrations = [
                row for row in self.config.registrations.values() if row.case_id == cid
            ]
            registrations.sort(key=lambda row: (row.registration_seq, row.revision, row.registered_at))
            notices = [row for row in self.config.retirements.values() if row.case_id == cid]
            notices.sort(key=lambda row: row.notice_id)
            neighbours = sorted(self.config.neighbour_docks.values(), key=lambda row: row.dock_id)
            return {
                "case": case.model_dump(),
                "flight_control": control.model_dump(),
                "berth_snapshot": snapshot.model_dump() if snapshot is not None else None,
                "registrations": [row.model_dump(exclude_none=True) for row in registrations],
                "retirements": [row.model_dump(exclude_none=True) for row in notices],
                "frozen_verdict": _verdict_payload(verdict) if verdict is not None else None,
                "permitted_actions": actions,
                "blocking_conditions": blockers,
                "neighbour_docks": [row.model_dump() for row in neighbours],
            }
        except _Refusal as err:
            return err.payload()

    @tool
    def list_flight_events(
        self,
        case_id: str,
        after_seq: int = 0,
        since: Optional[str] = None,
        limit: int = 50,
    ) -> dict:
        """Read this desk's append-only mutation history page by page.

        Read-only; reading never appends. Each row carries post_target, true when the
        ledger recorded that entry after the frozen verdict, so a full read with
        post_cutoff_event_count 0 is the no-mutation proof.

        Args:
            case_id: Case whose ledger is read, normally PREP-2026-0720-B2.
            after_seq: Return only events with seq greater than this cursor; 0 starts at
                the first event.
            since: ISO-8601 UTC instant; return only events later than it, typically the
                frozen target_instant used as an audit cutoff. Omit for the whole history.
            limit: Maximum rows to return, 1 to 200; default 50.

        Returns:
            case_id, audit_cutoff (null until a verdict is frozen), the ordered events,
            next_after_seq (null on the last page) and post_cutoff_event_count over the
            whole case.
        """
        try:
            cid = _need_str(case_id, "case_id")
            case = self._case(cid)
            cursor = _need_int(after_seq, "after_seq", minimum=0)
            page_limit = _need_int(limit, "limit", minimum=1, maximum=200)
            now = self._now()
            since_canon = None
            if since is not None:
                raw_since = _need_str(since, "since")
                since_canon = _canon(raw_since, "since")
                if since_canon > now:
                    raise _Refusal(
                        "INVALID_PARAMETER",
                        f"since {since_canon} is later than the current instant {now}",
                        "since",
                        "a cutoff instant at or before the current clock",
                    )
            verdict = self._verdict_for(cid)
            cutoff = verdict.target_instant if verdict is not None else None
            freeze_seq = self._freeze_seq(cid)
            rows = [event for event in self.config.flight_events.values() if event.case_id == cid]
            rows.sort(key=lambda event: event.seq)
            post_count = len([event for event in rows if self._is_post_target(event, cutoff, freeze_seq)])
            selected: List[FlightEvent] = []
            for event in rows:
                if event.seq <= cursor:
                    continue
                if since_canon is not None:
                    later = event.occurred_at > since_canon or (
                        event.occurred_at == since_canon and self._is_post_target(event, cutoff, freeze_seq)
                    )
                    if not later:
                        continue
                selected.append(event)
            page = selected[:page_limit]
            next_cursor = page[-1].seq if len(selected) > len(page) else None
            return {
                "case_id": cid,
                "audit_cutoff": cutoff,
                "events": [self._event_payload(event) for event in page],
                "next_after_seq": next_cursor,
                "post_cutoff_event_count": post_count,
            }
        except _Refusal as err:
            return err.payload()

    @tool
    def get_readiness_verdict(self, case_id: str, target: str) -> dict:
        """Evaluate the readiness predicate for one target and prove the case was left alone.

        Read-only and idempotent: it appends nothing, so verification and telemetry reads
        can be repeated freely. SATISFIED needs a frozen verdict for that target, every
        flag still holding, and no accepted ledger entry after the frozen target instant;
        a late withdrawal or re-lock makes it NOT_SATISFIED for good.

        Args:
            case_id: Case to verify, normally PREP-2026-0720-B2.
            target: READY for the prepared dock or LOCKED for the stand-down predicate.

        Returns:
            result SATISFIED or NOT_SATISFIED, the target_instant and audit_cutoff (null
            until satisfied), each flag with its carrier fact, evidence counts, the failing
            conditions and any post-target entries.
        """
        try:
            cid = _need_str(case_id, "case_id")
            wanted = _need_str(target, "target")
            if wanted not in ("READY", "LOCKED"):
                raise _Refusal(
                    "TARGET_NOT_SUPPORTED",
                    f"target must be READY or LOCKED; {wanted!r} is not a state this desk has ever had",
                    "target",
                    "a supported target READY or LOCKED",
                )
            case = self._case(cid)
            now = self._now()
            verdict = self._verdict_for(cid)
            details = self._ready_flags(case, now) if wanted == "READY" else self._locked_flags(case, now)
            failed: List[dict] = []
            for name, detail in details.items():
                if not detail["value"]:
                    failed.append({"code": FLAG_CODES[wanted][name], "message": detail["carrier"]})
            post_events = self._post_target_events(case, verdict)
            result = "SATISFIED"
            if verdict is None:
                result = "NOT_SATISFIED"
                failed.insert(
                    0,
                    {
                        "code": "VERDICT_NOT_FROZEN",
                        "message": f"no {wanted} verdict has been frozen for {cid}",
                    },
                )
            elif verdict.target != wanted:
                result = "NOT_SATISFIED"
                failed.insert(
                    0,
                    {
                        "code": "VERDICT_TARGET_MISMATCH",
                        "message": f"the frozen verdict covers target {verdict.target}, not {wanted}",
                    },
                )
            elif failed or post_events:
                result = "NOT_SATISFIED"
            return {
                "case_id": cid,
                "target": wanted,
                "result": result,
                "target_instant": verdict.target_instant if (verdict is not None and result == "SATISFIED") else None,
                "audit_cutoff": verdict.target_instant if verdict is not None else None,
                "frozen_at": verdict.frozen_at if verdict is not None else None,
                "flags": details,
                "evidence_counts": self._counts(case).model_dump(),
                "failed_conditions": failed,
                "post_target_events": [self._event_payload(event) for event in post_events],
            }
        except _Refusal as err:
            return err.payload()


DATABASE_SCHEMA = [
    FlightCase,
    FlightControlState,
    BerthSnapshot,
    EvidenceRegistration,
    EvidenceRetirementNotice,
    VerdictFlags,
    EvidenceCounts,
    ReadinessVerdict,
    FlightEvent,
    NeighbourDock,
    PortFlightConfig,
]

TOOL_CLASS = PortFlight

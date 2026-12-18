"""PortHatch — dock technician Teo Ramírez's latch console for DOCK-B2.

Marlowe Ridge Geomatics, Felton Yard, Spokane, Washington. Offline dock-readiness
simulator: the hatch interlock is the first link of the DronePortControl chain.
"""

from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

ACTOR = "Teo Ramírez, dock technician"
SCOPE_DOCK = "DOCK-B2"
REF_DOCK = "DOCK-B1"
SITE = "Felton Yard, Spokane, Washington, USA"
EVIDENCE_WINDOW_MINUTES = 240
TELEMETRY_STALE_AFTER_SECONDS = 90
OPENING_INSTANT = "2026-07-20T14:00:00Z"

RefusalCode = Literal[
    "PIN_INSTALLED",
    "VEHICLE_MISMATCH",
    "DOCK_OUT_OF_SCOPE",
    "WIND_ABOVE_LIMIT",
    "TELEMETRY_STALE",
    "ALREADY_OPEN",
    "ALREADY_LATCHED",
    "TARGET_LOCKED",
    "UNKNOWN_CASE",
    "PIN_UNCHANGED",
]


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant (Z or offset form) into an aware UTC datetime."""
    if not isinstance(value, str):
        raise ValueError("instant must be a string")
    text = value.strip()
    if not text:
        raise ValueError("instant must not be blank")
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def fmt_instant(moment: datetime) -> str:
    """Render an aware datetime as a UTC instant string ending in Z."""
    utc = moment.astimezone(timezone.utc)
    if utc.microsecond:
        return utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def is_instant_text(value: str) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parse_instant(value)
    except Exception:
        return False
    return True


def err(code: str, message: str, field: str) -> dict:
    """Native error envelope: only error fields, with an error-like code."""
    return {"success": False, "error": {"code": code, "message": message, "field": field}}


# deterministic mast feed: fixed repeating ten-slot wind cycle
_CYCLE_GUST = [5.9, 6.7, 7.4, 8.2, 6.2, 9.1, 10.4, 6.7, 13.6, 7.1]
_CYCLE_AVG = [3.6, 4.4, 5.1, 5.6, 3.9, 6.3, 6.8, 4.1, 8.9, 4.6]
_CYCLE_DIR = [238, 241, 243, 247, 245, 249, 252, 245, 258, 246]
_CYCLE_TEMP = [23.6, 23.8, 23.9, 24.0, 24.2, 24.4, 24.6, 24.2, 23.1, 24.0]
_TELEMETRY_ANCHOR = "2026-07-20T13:45:00Z"


def cycle_slot(moment: datetime) -> int:
    anchor = parse_instant(_TELEMETRY_ANCHOR)
    minutes = int((moment - anchor).total_seconds() // 60)
    return minutes % 10


# --------------------------------------------------------------------------
# state models
# --------------------------------------------------------------------------
class Dock(BaseModel):
    dock_id: str = Field(description="DOCK-B2 (writable) or DOCK-B1 (read-only reference).")
    site: str = Field(description="Site name for the dock.")
    position: str = Field(description="Physical position, rooftop for both docks.")
    berth_vehicle_id: str = Field(description="Vehicle physically on the berth.")
    rated_gust_limit_mps: float = Field(description="Gust ceiling in m/s applied by the open interlock.")
    writable: bool = Field(description="True only for the console's own dock DOCK-B2.")


class Vehicle(BaseModel):
    vehicle_id: str = Field(description="Airframe identifier.")
    display_name: str = Field(description="Display name, Sanderling for UAV-07.")
    current_dock_id: str = Field(description="Dock currently holding the airframe.")


class PreparationCase(BaseModel):
    case_id: str = Field(description="Preparation case identifier owned by PortFlight.")
    dock_id: str = Field(description="Dock bound to the case.")
    vehicle_id: str = Field(description="Vehicle bound to the case.")
    mission_id: str = Field(description="Mission identifier.")
    volume_id: str = Field(description="Survey volume identifier, VOL-WESTBLUFF.")
    target: Literal["READY", "LOCKED"] = Field(description="Requested dock target.")
    opened_at: str = Field(description="UTC instant the case was opened.")
    status: str = Field(description="Case status from the owning desk.")


class HatchState(BaseModel):
    dock_id: str = Field(description="One record per dock.")
    latch_state: Literal["LATCHED", "OPEN"] = Field(description="Physical latch position.")
    safety_pin_installed: bool = Field(description="True while the safety pin is fitted.")
    last_latch_event_at: str = Field(description="UTC instant of the last applied open or close.")
    changed_at: str = Field(description="UTC instant any field of this record last changed.")
    active_evidence_ref: Optional[str] = Field(default=None, description="Active evidence reference, null when none.")


class HatchOpenEvidence(BaseModel):
    evidence_ref: str = Field(description="Opaque bearer-style reference minted by a successful open.")
    dock_id: str = Field(description="Dock that was opened.")
    vehicle_id: str = Field(description="Airframe the open was bound to.")
    case_id: str = Field(description="Case the open was bound to.")
    opened_at: str = Field(description="UTC instant the open was applied.")
    valid_until: str = Field(description="UTC instant the validity window closes (opened_at + 240 minutes).")
    status: Literal["ACTIVE", "WITHDRAWN"] = Field(description="Stored evidence status; withdrawal is final.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC instant of the withdrawing close.")
    withdrawal_reason: Optional[Literal["HATCH_CLOSED"]] = Field(default=None, description="Withdrawal reason code.")
    created_by: str = Field(description="Operator that minted the reference.")


class LatchEvent(BaseModel):
    seq: int = Field(description="Monotonic per-dock sequence starting at 1.")
    event_id: str = Field(description="Readable identifier derived from day and seq.")
    occurred_at: str = Field(description="UTC instant of the attempt.")
    kind: Literal[
        "HATCH_OPENED",
        "HATCH_CLOSED",
        "SAFETY_PIN_INSTALLED",
        "SAFETY_PIN_REMOVED",
        "EVIDENCE_WITHDRAWN",
        "OPEN_REFUSED",
        "CLOSE_REFUSED",
        "PIN_CHANGE_REFUSED",
    ] = Field(description="Event kind.")
    outcome: Literal["APPLIED", "REFUSED"] = Field(description="APPLIED is state-changing, REFUSED is not.")
    dock_id: str = Field(description="Dock the entry belongs to.")
    vehicle_id: str = Field(description="Vehicle the attempt named or the berth vehicle.")
    case_id: str = Field(description="Case echoed verbatim from the attempt.")
    evidence_ref: Optional[str] = Field(default=None, description="Reference minted or retired by this entry.")
    latch_state_before: Literal["LATCHED", "OPEN"] = Field(description="Latch state before the attempt.")
    latch_state_after: Literal["LATCHED", "OPEN"] = Field(description="Latch state after the attempt.")
    safety_pin_before: bool = Field(description="Pin flag before the attempt.")
    safety_pin_after: bool = Field(description="Pin flag after the attempt.")
    refusal_code: Optional[RefusalCode] = Field(default=None, description="Code of the unmet condition on refusals.")
    missing_condition: Optional[str] = Field(default=None, description="Plain-English unmet condition on refusals.")
    wind_gust_mps: Optional[float] = Field(default=None, description="Gust of the newest sample used, when evaluated.")
    actor: str = Field(description="Signed-in technician.")


class TelemetrySample(BaseModel):
    dock_id: str = Field(description="Dock the sample belongs to.")
    sampled_at: str = Field(description="UTC instant of the sample.")
    wind_avg_mps: float = Field(description="Mast average wind in m/s, displayed only.")
    wind_gust_mps: float = Field(description="Mast gust in m/s, gates the open interlock.")
    wind_direction_deg: float = Field(description="Mast wind direction in degrees, displayed only.")
    ambient_temp_c: float = Field(description="Ambient temperature in Celsius, displayed only.")
    hinge_travel_pct: float = Field(description="Hinge travel, 0 fully latched to 100 fully open.")


def default_config() -> dict:
    return {
        "current_time": OPENING_INSTANT,
        "docks": {
            SCOPE_DOCK: Dock(
                dock_id=SCOPE_DOCK,
                site=SITE,
                position="rooftop",
                berth_vehicle_id="UAV-07",
                rated_gust_limit_mps=12.0,
                writable=True,
            ),
            REF_DOCK: Dock(
                dock_id=REF_DOCK,
                site=SITE,
                position="rooftop",
                berth_vehicle_id="UAV-06",
                rated_gust_limit_mps=12.0,
                writable=False,
            ),
        },
        "vehicles": {
            "UAV-07": Vehicle(vehicle_id="UAV-07", display_name="Sanderling", current_dock_id=SCOPE_DOCK),
            "UAV-06": Vehicle(vehicle_id="UAV-06", display_name="UAV-06", current_dock_id=REF_DOCK),
        },
        "cases": {
            "PREP-2026-0720-B2": PreparationCase(
                case_id="PREP-2026-0720-B2",
                dock_id=SCOPE_DOCK,
                vehicle_id="UAV-07",
                mission_id="MSN-2026-0720-11",
                volume_id="VOL-WESTBLUFF",
                target="READY",
                opened_at="2026-07-20T13:40:00Z",
                status="OPEN",
            )
        },
        "open_case_id": "PREP-2026-0720-B2",
        "hatch_states": {
            SCOPE_DOCK: HatchState(
                dock_id=SCOPE_DOCK,
                latch_state="LATCHED",
                safety_pin_installed=True,
                last_latch_event_at="2026-07-18T01:10:00Z",
                changed_at="2026-07-18T01:10:00Z",
                active_evidence_ref=None,
            ),
            REF_DOCK: HatchState(
                dock_id=REF_DOCK,
                latch_state="LATCHED",
                safety_pin_installed=True,
                last_latch_event_at="2026-07-18T01:10:00Z",
                changed_at="2026-07-18T01:10:00Z",
                active_evidence_ref=None,
            ),
        },
        "evidence": {},
        "events": {SCOPE_DOCK: [], REF_DOCK: []},
        "telemetry": {SCOPE_DOCK: [], REF_DOCK: []},
        "evidence_seq": 0,
    }


def seeded_config() -> dict:
    """Opening world with the seeded mast feed and no ledger entries."""
    config = default_config()
    anchor = parse_instant(_TELEMETRY_ANCHOR)
    for offset in range(16):
        moment = anchor + timedelta(minutes=offset)
        slot = cycle_slot(moment)
        for dock_id in (SCOPE_DOCK, REF_DOCK):
            config["telemetry"][dock_id].append(
                TelemetrySample(
                    dock_id=dock_id,
                    sampled_at=fmt_instant(moment),
                    wind_avg_mps=float(_CYCLE_AVG[slot]),
                    wind_gust_mps=float(_CYCLE_GUST[slot]),
                    wind_direction_deg=float(_CYCLE_DIR[slot]),
                    ambient_temp_c=float(_CYCLE_TEMP[slot]),
                    hinge_travel_pct=0.0,
                )
            )
    return config


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_INSTANT, description="Console clock, UTC ISO-8601 instant.")
    docks: Dict[str, Dock] = Field(default_factory=dict, description="Dock records by dock_id.")
    vehicles: Dict[str, Vehicle] = Field(default_factory=dict, description="Vehicle records by vehicle_id.")
    cases: Dict[str, PreparationCase] = Field(default_factory=dict, description="Case projections by case_id.")
    open_case_id: str = Field(default="PREP-2026-0720-B2", description="Case id currently open for the writable dock.")
    hatch_states: Dict[str, HatchState] = Field(default_factory=dict, description="Hatch records by dock_id.")
    evidence: Dict[str, HatchOpenEvidence] = Field(default_factory=dict, description="Minted evidence by reference.")
    events: Dict[str, List[LatchEvent]] = Field(default_factory=dict, description="Append-only ledger by dock_id.")
    telemetry: Dict[str, List[TelemetrySample]] = Field(default_factory=dict, description="Mast feed by dock_id.")
    evidence_seq: int = Field(default=0, description="Monotonic evidence reference counter.")


AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/docks",
        "/vehicles",
        "/cases",
        "/open_case_id",
        "/hatch_states",
        "/evidence",
        "/telemetry",
    ],
    "advance": ["/current_time", "/telemetry"],
    "protected": [
        "/evidence/*/evidence_ref",
        "/events/*/*/seq",
        "/events/*/*/occurred_at",
        "/events/*/*/kind",
        "/events/*/*/outcome",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advanced authored state (links only)."""
    after_model = MainModel(**after)
    for evidence in after_model.evidence.values():
        dock = after_model.docks.get(evidence.dock_id)
        if dock is None:
            raise ValueError(
                f"evidence {evidence.evidence_ref}: dock_id {evidence.dock_id!r} has no dock record; "
                f"accepted values are {sorted(after_model.docks)}"
            )
        case = after_model.cases.get(evidence.case_id)
        if case is None:
            raise ValueError(
                f"evidence {evidence.evidence_ref}: case_id {evidence.case_id!r} has no case record; "
                f"accepted values are {sorted(after_model.cases)}"
            )
        if case.vehicle_id != evidence.vehicle_id:
            raise ValueError(
                f"evidence {evidence.evidence_ref}: vehicle_id {evidence.vehicle_id!r} differs from case "
                f"{case.case_id} vehicle {case.vehicle_id!r}"
            )
        if evidence.withdrawn_at is None and evidence.status == "WITHDRAWN":
            raise ValueError(
                f"evidence {evidence.evidence_ref}: status WITHDRAWN requires withdrawn_at and withdrawal_reason HATCH_CLOSED"
            )
    for dock_id, hatch in after_model.hatch_states.items():
        if dock_id not in after_model.docks:
            raise ValueError(f"hatch_states {dock_id!r} has no dock record; accepted values are {sorted(after_model.docks)}")
        if hatch.active_evidence_ref is not None:
            evidence = after_model.evidence.get(hatch.active_evidence_ref)
            if evidence is None:
                raise ValueError(
                    f"hatch_states {dock_id}: active_evidence_ref {hatch.active_evidence_ref!r} has no evidence record"
                )
            if evidence.dock_id != dock_id:
                raise ValueError(
                    f"hatch_states {dock_id}: active_evidence_ref points at evidence for dock {evidence.dock_id!r}"
                )


class PortHatch:
    """Latch console for DOCK-B2 at Marlowe Ridge Geomatics' Felton Yard."""

    def __init__(self, config: dict):
        if not config:
            self.config = MainModel(**seeded_config())
        else:
            self.config = MainModel(**config)

    # -- internal helpers ------------------------------------------------
    def _now(self) -> datetime:
        return parse_instant(self.config.current_time)

    def _dock_scope(self, dock_id: str) -> Optional[dict]:
        if not isinstance(dock_id, str):
            return err("DOCK_OUT_OF_SCOPE", "dock_id must be a string naming DOCK-B2.", "dock_id")
        if dock_id not in self.config.docks:
            return err("UNKNOWN_DOCK", f"No dock {dock_id} is configured on this console.", "dock_id")
        return None

    def _newest_sample(self, dock_id: str) -> Optional[TelemetrySample]:
        samples = self.config.telemetry.get(dock_id) or []
        if not samples:
            return None
        return samples[-1]

    def _next_seq(self, dock_id: str) -> int:
        return len(self.config.events.get(dock_id) or []) + 1

    def _event_id(self, occurred_at: str, seq: int) -> str:
        day = parse_instant(occurred_at).strftime("%Y-%m-%d")
        return f"LE-{day}-{seq:04d}"

    def _append_event(self, dock_id: str, **kwargs) -> LatchEvent:
        seq = self._next_seq(dock_id)
        occurred_at = str(kwargs.get("occurred_at"))
        event = LatchEvent(
            seq=seq,
            event_id=self._event_id(occurred_at, seq),
            dock_id=dock_id,
            actor=ACTOR,
            **{k: v for k, v in kwargs.items() if k not in ("dock_id",)},
        )
        self.config.events.setdefault(dock_id, []).append(event)
        return event

    def _append_sample(self, dock_id: str, at: datetime, hinge: float) -> TelemetrySample:
        newest = self._newest_sample(dock_id)
        slot = cycle_slot(at)
        if newest is not None and newest.sampled_at == fmt_instant(at):
            gust, avg, direction, temp = newest.wind_gust_mps, newest.wind_avg_mps, newest.wind_direction_deg, newest.ambient_temp_c
        else:
            gust, avg = float(_CYCLE_GUST[slot]), float(_CYCLE_AVG[slot])
            direction, temp = float(_CYCLE_DIR[slot]), float(_CYCLE_TEMP[slot])
        sample = TelemetrySample(
            dock_id=dock_id,
            sampled_at=fmt_instant(at),
            wind_avg_mps=avg,
            wind_gust_mps=gust,
            wind_direction_deg=direction,
            ambient_temp_c=temp,
            hinge_travel_pct=float(hinge),
        )
        self.config.telemetry.setdefault(dock_id, []).append(sample)
        return sample

    # -- serializers -----------------------------------------------------
    @staticmethod
    def _hatch_out(hatch: HatchState) -> dict:
        return {
            "dock_id": hatch.dock_id,
            "latch_state": hatch.latch_state,
            "safety_pin_installed": hatch.safety_pin_installed,
            "last_latch_event_at": hatch.last_latch_event_at,
            "changed_at": hatch.changed_at,
        }

    @staticmethod
    def _evidence_out(ev: HatchOpenEvidence) -> dict:
        return {
            "evidence_ref": ev.evidence_ref,
            "dock_id": ev.dock_id,
            "vehicle_id": ev.vehicle_id,
            "case_id": ev.case_id,
            "opened_at": ev.opened_at,
            "valid_until": ev.valid_until,
            "status": ev.status,
            "withdrawn_at": ev.withdrawn_at,
            "withdrawal_reason": ev.withdrawal_reason,
            "created_by": ev.created_by,
        }

    @staticmethod
    def _event_out(ev: LatchEvent, cutoff: Optional[datetime]) -> dict:
        post_target: Optional[bool] = None
        if cutoff is not None:
            post_target = parse_instant(ev.occurred_at) > cutoff
        return {
            "seq": ev.seq,
            "event_id": ev.event_id,
            "occurred_at": ev.occurred_at,
            "kind": ev.kind,
            "outcome": ev.outcome,
            "dock_id": ev.dock_id,
            "vehicle_id": ev.vehicle_id,
            "case_id": ev.case_id,
            "evidence_ref": ev.evidence_ref,
            "latch_state_before": ev.latch_state_before,
            "latch_state_after": ev.latch_state_after,
            "safety_pin_before": ev.safety_pin_before,
            "safety_pin_after": ev.safety_pin_after,
            "refusal_code": ev.refusal_code,
            "missing_condition": ev.missing_condition,
            "wind_gust_mps": ev.wind_gust_mps,
            "actor": ev.actor,
            "post_target": post_target,
        }

    def _dock_lookup(self, dock_id: str) -> Optional[dict]:
        if not isinstance(dock_id, str) or not dock_id:
            return err("UNKNOWN_DOCK", "dock_id must name DOCK-B2 or DOCK-B1.", "dock_id")
        if dock_id not in self.config.docks:
            return err("UNKNOWN_DOCK", f"No dock {dock_id} is configured on this console.", "dock_id")
        if dock_id not in self.config.hatch_states:
            return err(
                "HATCH_NOT_CONFIGURED",
                f"Dock {dock_id} has no hatch record on this console yet; nothing was read.",
                "dock_id",
            )
        return None

    def _scope_guard(self, dock_id: str, action: str) -> Optional[dict]:
        if not isinstance(dock_id, str) or not dock_id:
            return err("UNKNOWN_DOCK", "dock_id must name DOCK-B2.", "dock_id")
        if dock_id not in self.config.docks:
            return err("UNKNOWN_DOCK", f"No dock {dock_id} is configured on this console.", "dock_id")
        if dock_id != SCOPE_DOCK:
            return err(
                "DOCK_OUT_OF_SCOPE",
                f"This console may only {action} DOCK-B2; {dock_id} is a read-only reference berth "
                "and no entry was stored.",
                "dock_id",
            )
        if dock_id not in self.config.hatch_states:
            return err(
                "HATCH_NOT_CONFIGURED",
                f"Dock {dock_id} has no hatch record on this console; nothing was stored.",
                "dock_id",
            )
        return None

    def _active_case(self) -> Optional[PreparationCase]:
        case = self.config.cases.get(self.config.open_case_id)
        if case is None:
            return None
        return case

    def _evidence_status_at(self, ev: HatchOpenEvidence, at: datetime) -> str:
        if ev.status == "WITHDRAWN":
            return "WITHDRAWN"
        if at > parse_instant(ev.valid_until):
            return "WINDOW_CLOSED"
        return "ACTIVE"

    def _open_blockers(self, dock_id: str, vehicle_id: Optional[str], case_id: Optional[str]) -> List[str]:
        hatch = self.config.hatch_states[dock_id]
        dock = self.config.docks[dock_id]
        case = self.config.cases.get(case_id) if isinstance(case_id, str) else None
        blockers: List[str] = []
        if case is None or case.dock_id != dock_id:
            blockers.append("UNKNOWN_CASE")
        else:
            if case.target != "READY":
                blockers.append("TARGET_LOCKED")
            if vehicle_id != case.vehicle_id or vehicle_id != dock.berth_vehicle_id:
                blockers.append("VEHICLE_MISMATCH")
        if hatch.latch_state != "LATCHED":
            blockers.append("ALREADY_OPEN")
        if hatch.safety_pin_installed:
            blockers.append("PIN_INSTALLED")
        newest = self._newest_sample(dock_id)
        if newest is None:
            blockers.append("TELEMETRY_STALE")
        else:
            age = (self._now() - parse_instant(newest.sampled_at)).total_seconds()
            if newest.sampled_at and age > TELEMETRY_STALE_AFTER_SECONDS:
                blockers.append("TELEMETRY_STALE")
            elif newest.wind_gust_mps > dock.rated_gust_limit_mps:
                blockers.append("WIND_ABOVE_LIMIT")
        return blockers

    def _action_view(self, dock_id: str) -> dict:
        actions = ["install_safety_pin", "remove_safety_pin", "open_hatch", "close_hatch"]
        if dock_id != SCOPE_DOCK:
            return {"available_actions": [], "blocked_by": {a: ["DOCK_OUT_OF_SCOPE"] for a in actions}}
        hatch = self.config.hatch_states[dock_id]
        case = self._active_case()
        vehicle_id = case.vehicle_id if case is not None else None
        case_id = case.case_id if case is not None else None
        blocked: Dict[str, List[str]] = {}
        blocked["install_safety_pin"] = [] if not hatch.safety_pin_installed else ["PIN_UNCHANGED"]
        blocked["remove_safety_pin"] = [] if hatch.safety_pin_installed else ["PIN_UNCHANGED"]
        blocked["open_hatch"] = self._open_blockers(dock_id, vehicle_id, case_id)
        blocked["close_hatch"] = [] if hatch.latch_state == "OPEN" else ["ALREADY_LATCHED"]
        return {
            "available_actions": [a for a in actions if not blocked[a]],
            "blocked_by": blocked,
        }

    # -- tools -----------------------------------------------------------
    @tool
    def get_hatch_state(self, dock_id: str) -> dict:
        """Read one dock's latch, safety pin, newest mast and hinge sample and active hatch-open evidence.

        Read-only: appends nothing to the ledger, writes no telemetry and changes no record, so it is
        safe to repeat after the readiness verdict is frozen.

        Args:
            dock_id: DOCK-B2 (this console's writable dock) or DOCK-B1 (read-only reference berth).

        Returns:
            The dock, berth vehicle, case projection, hatch record, active evidence or null, newest
            telemetry sample with its age, and derived available_actions and blocked_by lists;
            B1 reports writable false with every action blocked by DOCK_OUT_OF_SCOPE.
        """
        guard = self._dock_lookup(dock_id)
        if guard is not None:
            return guard
        dock = self.config.docks[dock_id]
        hatch = self.config.hatch_states[dock_id]
        vehicle = self.config.vehicles.get(dock.berth_vehicle_id)
        case = self._active_case() if dock_id == SCOPE_DOCK else None
        if case is not None and (case.dock_id != dock_id or case.vehicle_id != dock.berth_vehicle_id):
            case = None
        newest = self._newest_sample(dock_id)
        telemetry: Optional[dict] = None
        if newest is not None:
            telemetry = {
                "sampled_at": newest.sampled_at,
                "age_seconds": int((self._now() - parse_instant(newest.sampled_at)).total_seconds()),
                "wind_avg_mps": newest.wind_avg_mps,
                "wind_gust_mps": newest.wind_gust_mps,
                "wind_direction_deg": newest.wind_direction_deg,
                "ambient_temp_c": newest.ambient_temp_c,
                "hinge_travel_pct": newest.hinge_travel_pct,
            }
        active = None
        if hatch.active_evidence_ref:
            ev = self.config.evidence.get(hatch.active_evidence_ref)
            if ev is not None:
                active = {
                    "evidence_ref": ev.evidence_ref,
                    "dock_id": ev.dock_id,
                    "vehicle_id": ev.vehicle_id,
                    "case_id": ev.case_id,
                    "opened_at": ev.opened_at,
                    "valid_until": ev.valid_until,
                    "status": ev.status,
                }
        view = self._action_view(dock_id)
        return {
            "dock": {
                "dock_id": dock.dock_id,
                "site": dock.site,
                "position": dock.position,
                "berth_vehicle_id": dock.berth_vehicle_id,
                "rated_gust_limit_mps": dock.rated_gust_limit_mps,
                "writable": dock.writable,
            },
            "vehicle": None
            if vehicle is None
            else {
                "vehicle_id": vehicle.vehicle_id,
                "display_name": vehicle.display_name,
                "current_dock_id": vehicle.current_dock_id,
            },
            "case": None
            if case is None
            else {
                "case_id": case.case_id,
                "dock_id": case.dock_id,
                "vehicle_id": case.vehicle_id,
                "mission_id": case.mission_id,
                "volume_id": case.volume_id,
                "target": case.target,
                "opened_at": case.opened_at,
            },
            "hatch": self._hatch_out(hatch),
            "active_evidence": active,
            "telemetry": telemetry,
            "available_actions": view["available_actions"],
            "blocked_by": view["blocked_by"],
            "evaluated_at": self.config.current_time,
        }

    @tool
    def list_telemetry(
        self,
        dock_id: str,
        limit: int = 20,
        before: Optional[str] = None,
    ) -> dict:
        """Read the mast and hinge sample series for one dock, newest first, without appending anything.

        Read-only: no sample and no ledger entry is created. The newest sample is the gust basis the
        hatch-open interlock evaluates.

        Args:
            dock_id: DOCK-B2 or DOCK-B1; both carry the seeded mast feed.
            limit: Page size, default 20, maximum 200.
            before: Exclusive sampled_at cursor in UTC (ISO-8601); omit for the newest samples.

        Returns:
            The dock's samples newest first plus has_more and next_before, the oldest sampled_at of
            the page to pass as the next cursor.
        """
        guard = self._dock_lookup(dock_id)
        if guard is not None:
            return guard
        if isinstance(limit, bool) or not isinstance(limit, int):
            return err("INVALID_LIMIT", "limit must be an integer between 1 and 200.", "limit")
        if limit < 1:
            return err("INVALID_LIMIT", "limit must be at least 1.", "limit")
        page_size = min(limit, 200)
        cursor: Optional[datetime] = None
        if before is not None:
            if not is_instant_text(before):
                return err("INVALID_INSTANT", "before must be an ISO-8601 UTC instant.", "before")
            cursor = parse_instant(before)
        samples = self.config.telemetry.get(dock_id) or []
        decorated = list(enumerate(samples))
        if cursor is not None:
            decorated = [(i, s) for i, s in decorated if parse_instant(s.sampled_at) < cursor]
        decorated.sort(key=lambda pair: (parse_instant(pair[1].sampled_at), pair[0]), reverse=False)
        decorated.reverse()
        page: List[TelemetrySample] = []
        index = 0
        while index < len(decorated):
            instant = parse_instant(decorated[index][1].sampled_at)
            group = [s for _, s in decorated[index:] if parse_instant(s.sampled_at) == instant]
            if page and len(page) + len(group) > page_size:
                break
            page.extend(group)
            index += len(group)
        remaining = len(decorated) - index
        return {
            "dock_id": dock_id,
            "samples": [
                {
                    "sampled_at": s.sampled_at,
                    "wind_avg_mps": s.wind_avg_mps,
                    "wind_gust_mps": s.wind_gust_mps,
                    "wind_direction_deg": s.wind_direction_deg,
                    "ambient_temp_c": s.ambient_temp_c,
                    "hinge_travel_pct": s.hinge_travel_pct,
                }
                for s in page
            ],
            "has_more": remaining > 0,
            "next_before": page[-1].sampled_at if page and remaining > 0 else None,
        }

    def _mint_evidence_ref(self, at: datetime) -> str:
        day = at.strftime("%Y%m%d")
        seq = self.config.evidence_seq
        while True:
            seq += 1
            token = f"HOE-{day}-{(seq * 0x9E3779B1) % 0x1000000:06X}"
            if token not in self.config.evidence:
                self.config.evidence_seq = seq
                return token

    def _recorded_refusal(
        self,
        dock_id: str,
        kind: str,
        code: str,
        message: str,
        vehicle_id: str,
        case_id: str,
        wind_gust: Optional[float] = None,
    ) -> dict:
        hatch = self.config.hatch_states[dock_id]
        event = self._append_event(
            dock_id,
            occurred_at=self.config.current_time,
            kind=kind,
            outcome="REFUSED",
            vehicle_id=vehicle_id,
            case_id=case_id,
            evidence_ref=None,
            latch_state_before=hatch.latch_state,
            latch_state_after=hatch.latch_state,
            safety_pin_before=hatch.safety_pin_installed,
            safety_pin_after=hatch.safety_pin_installed,
            refusal_code=code,
            missing_condition=message,
            wind_gust_mps=wind_gust,
        )
        active = None
        if hatch.active_evidence_ref:
            ev = self.config.evidence.get(hatch.active_evidence_ref)
            if ev is not None:
                active = self._evidence_out(ev)
        return {
            "outcome": "REFUSED",
            "state_changed": False,
            "refusal_code": code,
            "missing_condition": message,
            "hatch": self._hatch_out(hatch),
            "active_evidence": active,
            "event": self._event_out(event, None),
        }

    @tool
    def set_safety_pin(self, dock_id: str, installed: bool) -> dict:
        """Fit or pull the safety pin on DOCK-B2 and record the attempt in the append-only ledger.

        Pulling the pin is the mandatory step before the latch may open; fitting it is the lockout
        action of a LOCKED stand-down. Only DOCK-B2 may be changed; any other dock returns the error
        envelope and stores no entry. The latch never moves and no telemetry sample is written.

        Args:
            dock_id: DOCK-B2 only; DOCK-B1 is a read-only reference berth.
            installed: true fits the safety pin, false pulls it; it must differ from the stored flag.

        Returns:
            outcome APPLIED or REFUSED, state_changed, the resulting hatch record and the appended
            ledger entry with its seq; a PIN_UNCHANGED attempt is logged but changes nothing.
        """
        guard = self._scope_guard(dock_id, "change the safety pin on")
        if guard is not None:
            return guard
        if not isinstance(installed, bool):
            return err("INVALID_PIN_STATE", "installed must be a boolean: true fits the pin, false pulls it.", "installed")
        hatch = self.config.hatch_states[dock_id]
        dock = self.config.docks[dock_id]
        case = self._active_case()
        berth = dock.berth_vehicle_id
        if case is None or case.dock_id != dock_id or case.vehicle_id != berth:
            return self._recorded_refusal(
                dock_id,
                "PIN_CHANGE_REFUSED",
                "UNKNOWN_CASE",
                "The open preparation case cannot be confirmed for DOCK-B2 and its berth vehicle "
                f"{berth}; the safety pin was not changed.",
                berth,
                self.config.open_case_id,
            )
        if installed == hatch.safety_pin_installed:
            state_word = "installed" if installed else "pulled"
            message = (
                f"The safety pin on DOCK-B2 is already {state_word}; nothing was changed and the "
                "attempt was logged."
            )
            return self._recorded_refusal(
                dock_id, "PIN_CHANGE_REFUSED", "PIN_UNCHANGED", message, berth, case.case_id
            )
        before = hatch.safety_pin_installed
        hatch.safety_pin_installed = installed
        hatch.changed_at = self.config.current_time
        event = self._append_event(
            dock_id,
            occurred_at=self.config.current_time,
            kind="SAFETY_PIN_INSTALLED" if installed else "SAFETY_PIN_REMOVED",
            outcome="APPLIED",
            vehicle_id=berth,
            case_id=case.case_id,
            evidence_ref=None,
            latch_state_before=hatch.latch_state,
            latch_state_after=hatch.latch_state,
            safety_pin_before=before,
            safety_pin_after=installed,
            refusal_code=None,
            missing_condition=None,
            wind_gust_mps=None,
        )
        return {
            "outcome": "APPLIED",
            "state_changed": True,
            "hatch": self._hatch_out(hatch),
            "event": self._event_out(event, None),
        }

    @tool
    def open_hatch(self, dock_id: str, vehicle_id: str, case_id: str) -> dict:
        """Apply the hatch-open interlock on DOCK-B2 and mint the hatch-open evidence reference.

        The interlock is evaluated at the console clock in this order: dock scope, case binding,
        requested target, berth vehicle, latch position, safety pin, mast sample freshness and gust
        against the dock's rated limit. An unmet condition is a completed negative outcome: outcome
        REFUSED, the code and missing condition, unchanged latch, pin and evidence, and one REFUSED
        ledger entry with no reference minted. Only a non-DOCK-B2 dock returns the error envelope.

        Args:
            dock_id: DOCK-B2 only; any other dock is refused with the error envelope.
            vehicle_id: The airframe being opened for, normally UAV-07 from get_hatch_state; must
                equal both the case vehicle and the berth vehicle.
            case_id: The preparation case, normally PREP-2026-0720-B2 from get_hatch_state.

        Returns:
            outcome APPLIED with the minted evidence (evidence_ref, opened_at, valid_until), the
            resulting hatch record, the wind sample and gust limit used and the appended event seq.
        """
        guard = self._scope_guard(dock_id, "open")
        if guard is not None:
            return guard
        if not isinstance(case_id, str) or not case_id:
            return err("INVALID_CASE", "case_id must be a non-empty string naming the preparation case.", "case_id")
        if not isinstance(vehicle_id, str) or not vehicle_id:
            return err("INVALID_VEHICLE", "vehicle_id must be a non-empty string naming the airframe.", "vehicle_id")
        hatch = self.config.hatch_states[dock_id]
        dock = self.config.docks[dock_id]
        newest = self._newest_sample(dock_id)
        gust = newest.wind_gust_mps if newest is not None else None
        case = self.config.cases.get(case_id)
        if case is None or case.dock_id != dock_id:
            return self._recorded_refusal(
                dock_id,
                "OPEN_REFUSED",
                "UNKNOWN_CASE",
                f"Case {case_id} is not the open case bound to DOCK-B2; the latch was not moved and "
                "no reference was minted.",
                vehicle_id,
                case_id,
                gust,
            )
        if case.target != "READY":
            return self._recorded_refusal(
                dock_id,
                "OPEN_REFUSED",
                "TARGET_LOCKED",
                f"Case {case_id} requests target {case.target}, so the latch stays shut; the hatch "
                "does not open for a stand-down and no reference was minted.",
                vehicle_id,
                case_id,
                gust,
            )
        if vehicle_id != case.vehicle_id or vehicle_id != dock.berth_vehicle_id:
            return self._recorded_refusal(
                dock_id,
                "OPEN_REFUSED",
                "VEHICLE_MISMATCH",
                f"Vehicle {vehicle_id} is not the case vehicle and the berth vehicle "
                f"{dock.berth_vehicle_id} on DOCK-B2; check the airframe on the berth before opening "
                "the latch. No reference was minted.",
                vehicle_id,
                case_id,
                gust,
            )
        if hatch.latch_state != "LATCHED":
            active_ref = hatch.active_evidence_ref or "none"
            return self._recorded_refusal(
                dock_id,
                "OPEN_REFUSED",
                "ALREADY_OPEN",
                f"The DOCK-B2 latch is already OPEN with active hatch-open evidence {active_ref}; close "
                "the latch before opening it again. No new reference was minted.",
                vehicle_id,
                case_id,
                gust,
            )
        if hatch.safety_pin_installed:
            return self._recorded_refusal(
                dock_id,
                "OPEN_REFUSED",
                "PIN_INSTALLED",
                "The safety pin is installed on DOCK-B2; pull it with set_safety_pin installed=false "
                "before opening the latch. No reference was minted.",
                vehicle_id,
                case_id,
                gust,
            )
        now = self._now()
        if newest is None:
            return self._recorded_refusal(
                dock_id,
                "OPEN_REFUSED",
                "TELEMETRY_STALE",
                "No mast sample is on file for DOCK-B2, so the gust interlock cannot be evaluated; "
                "wait for a fresh sample. No reference was minted.",
                vehicle_id,
                case_id,
                None,
            )
        age = int((now - parse_instant(newest.sampled_at)).total_seconds())
        if age > TELEMETRY_STALE_AFTER_SECONDS:
            return self._recorded_refusal(
                dock_id,
                "OPEN_REFUSED",
                "TELEMETRY_STALE",
                f"The newest mast sample on DOCK-B2 is {age} seconds old, beyond the "
                f"{TELEMETRY_STALE_AFTER_SECONDS} second staleness limit; wait for a fresh reading "
                "before opening the latch. No reference was minted.",
                vehicle_id,
                case_id,
                gust,
            )
        if newest.wind_gust_mps > dock.rated_gust_limit_mps:
            return self._recorded_refusal(
                dock_id,
                "OPEN_REFUSED",
                "WIND_ABOVE_LIMIT",
                f"The newest mast gust on DOCK-B2 is {newest.wind_gust_mps} m/s, above the dock rated "
                f"gust limit of {dock.rated_gust_limit_mps} m/s; wait for a gust at or below the limit "
                "and re-attempt. No reference was minted.",
                vehicle_id,
                case_id,
                gust,
            )
        token = self._mint_evidence_ref(now)
        evidence = HatchOpenEvidence(
            evidence_ref=token,
            dock_id=dock_id,
            vehicle_id=vehicle_id,
            case_id=case_id,
            opened_at=fmt_instant(now),
            valid_until=fmt_instant(now + timedelta(minutes=EVIDENCE_WINDOW_MINUTES)),
            status="ACTIVE",
            withdrawn_at=None,
            withdrawal_reason=None,
            created_by=ACTOR,
        )
        self.config.evidence[token] = evidence
        hatch.latch_state = "OPEN"
        hatch.active_evidence_ref = token
        hatch.last_latch_event_at = fmt_instant(now)
        hatch.changed_at = fmt_instant(now)
        event = self._append_event(
            dock_id,
            occurred_at=fmt_instant(now),
            kind="HATCH_OPENED",
            outcome="APPLIED",
            vehicle_id=vehicle_id,
            case_id=case_id,
            evidence_ref=token,
            latch_state_before="LATCHED",
            latch_state_after="OPEN",
            safety_pin_before=False,
            safety_pin_after=False,
            refusal_code=None,
            missing_condition=None,
            wind_gust_mps=newest.wind_gust_mps,
        )
        sample = self._append_sample(dock_id, now, 100)
        return {
            "outcome": "APPLIED",
            "state_changed": True,
            "evidence": self._evidence_out(evidence),
            "hatch": self._hatch_out(hatch),
            "wind_sample": {
                "sampled_at": sample.sampled_at,
                "wind_avg_mps": sample.wind_avg_mps,
                "wind_gust_mps": sample.wind_gust_mps,
            },
            "rated_gust_limit_mps": dock.rated_gust_limit_mps,
            "event": self._event_out(event, None),
        }

    @tool
    def close_hatch(self, dock_id: str, case_id: str) -> dict:
        """Latch DOCK-B2 shut and withdraw the active hatch-open evidence in one recorded action.

        This is the hatch half of a LOCKED stand-down and the only way this console retires evidence a
        downstream desk may already have mirrored: the reference becomes WITHDRAWN with reason
        HATCH_CLOSED and both the withdrawn record and its original open entry stay readable. Only
        DOCK-B2 may be changed; any other dock returns the error envelope and stores nothing.

        Args:
            dock_id: DOCK-B2 only; DOCK-B1 is a read-only reference berth.
            case_id: The preparation case the close is recorded against, normally
                PREP-2026-0720-B2 from get_hatch_state.

        Returns:
            outcome APPLIED with the resulting hatch record, the withdrawn evidence and both ledger
            entries, or outcome REFUSED (ALREADY_LATCHED or UNKNOWN_CASE) with nothing changed.
        """
        guard = self._scope_guard(dock_id, "close")
        if guard is not None:
            return guard
        if not isinstance(case_id, str) or not case_id:
            return err("INVALID_CASE", "case_id must be a non-empty string naming the preparation case.", "case_id")
        hatch = self.config.hatch_states[dock_id]
        dock = self.config.docks[dock_id]
        case = self.config.cases.get(case_id)
        if case is None or case.dock_id != dock_id:
            return self._recorded_refusal(
                dock_id,
                "CLOSE_REFUSED",
                "UNKNOWN_CASE",
                f"Case {case_id} is not the open case bound to DOCK-B2; the latch was not moved and no "
                "evidence was withdrawn.",
                dock.berth_vehicle_id,
                case_id,
            )
        if hatch.latch_state != "OPEN":
            return self._recorded_refusal(
                dock_id,
                "CLOSE_REFUSED",
                "ALREADY_LATCHED",
                "The DOCK-B2 latch is already LATCHED; there is no open evidence to withdraw and "
                "nothing was changed.",
                dock.berth_vehicle_id,
                case_id,
            )
        now = self._now()
        stamp = fmt_instant(now)
        active_ref = hatch.active_evidence_ref
        withdrawn = None
        if active_ref and active_ref in self.config.evidence:
            ev = self.config.evidence[active_ref]
            ev.status = "WITHDRAWN"
            ev.withdrawn_at = stamp
            ev.withdrawal_reason = "HATCH_CLOSED"
            withdrawn = ev
        hatch.latch_state = "LATCHED"
        hatch.active_evidence_ref = None
        hatch.last_latch_event_at = stamp
        hatch.changed_at = stamp
        closed_event = self._append_event(
            dock_id,
            occurred_at=stamp,
            kind="HATCH_CLOSED",
            outcome="APPLIED",
            vehicle_id=dock.berth_vehicle_id,
            case_id=case_id,
            evidence_ref=None,
            latch_state_before="OPEN",
            latch_state_after="LATCHED",
            safety_pin_before=hatch.safety_pin_installed,
            safety_pin_after=hatch.safety_pin_installed,
            refusal_code=None,
            missing_condition=None,
            wind_gust_mps=None,
        )
        events = [closed_event]
        if withdrawn is not None:
            withdrawn_event = self._append_event(
                dock_id,
                occurred_at=stamp,
                kind="EVIDENCE_WITHDRAWN",
                outcome="APPLIED",
                vehicle_id=withdrawn.vehicle_id,
                case_id=withdrawn.case_id,
                evidence_ref=withdrawn.evidence_ref,
                latch_state_before="OPEN",
                latch_state_after="LATCHED",
                safety_pin_before=hatch.safety_pin_installed,
                safety_pin_after=hatch.safety_pin_installed,
                refusal_code=None,
                missing_condition=None,
                wind_gust_mps=None,
            )
            events.append(withdrawn_event)
        self._append_sample(dock_id, now, 0)
        return {
            "outcome": "APPLIED",
            "state_changed": True,
            "hatch": self._hatch_out(hatch),
            "withdrawn_evidence": None if withdrawn is None else self._evidence_out(withdrawn),
            "events": [self._event_out(e, None) for e in events],
        }

    @tool
    def get_hatch_evidence(self, evidence_ref: str, at: Optional[str] = None) -> dict:
        """Resolve an opaque hatch-open evidence reference and its validity at a chosen instant.

        Read-only: appends nothing to the ledger and writes no telemetry, so it is safe before and
        after the readiness verdict. Withdrawal is final and beats window logic, so a withdrawn
        reference reports WITHDRAWN at every instant; window expiry is derived, never stored.

        Args:
            evidence_ref: The opaque reference minted by open_hatch, as returned there or shown in
                get_hatch_state and list_latch_events.
            at: Instant to evaluate validity at, ISO-8601 UTC; defaults to the console clock. A
                boundary instant equal to valid_until is still inside the window.

        Returns:
            The full evidence record plus status_at_instant (ACTIVE, WITHDRAWN or WINDOW_CLOSED),
            evaluated_at and seconds_remaining (negative when overdue, null when withdrawn).
        """
        if not isinstance(evidence_ref, str) or not evidence_ref:
            return err("EVIDENCE_NOT_FOUND", "evidence_ref must be the opaque token from open_hatch.", "evidence_ref")
        ev = self.config.evidence.get(evidence_ref)
        if ev is None:
            return err(
                "EVIDENCE_NOT_FOUND",
                f"No hatch-open evidence {evidence_ref} exists on this console.",
                "evidence_ref",
            )
        at_dt = self._now()
        if at is not None:
            if not is_instant_text(at):
                return err("INVALID_INSTANT", "at must be an ISO-8601 UTC instant.", "at")
            at_dt = parse_instant(at)
        status_at = self._evidence_status_at(ev, at_dt)
        remaining: Optional[int] = None
        if ev.status != "WITHDRAWN":
            remaining = int((parse_instant(ev.valid_until) - at_dt).total_seconds())
        out = self._evidence_out(ev)
        out.update(
            {
                "status_at_instant": status_at,
                "evaluated_at": fmt_instant(at_dt),
                "seconds_remaining": remaining,
            }
        )
        return out

    @tool
    def check_hatch_predicate(
        self,
        dock_id: str,
        target: Literal["READY", "LOCKED"],
        at: Optional[str] = None,
    ) -> dict:
        """Evaluate this console's flag-by-flag contribution to a READY or LOCKED dock target.

        Read-only: appends nothing, writes no telemetry and is safe to repeat after the verdict is
        frozen. Every flag is derived at the supplied instant from stored records only, so a later
        close, pin change or window crossing flips satisfied without any caller-supplied flag.

        Args:
            dock_id: DOCK-B2 or DOCK-B1; B1 has no case, so its READY flags stay false.
            target: READY or LOCKED. Take the case target from get_hatch_state for a readiness
                verdict, or LOCKED for a stand-down.
            at: Instant the flags are evaluated at, ISO-8601 UTC; defaults to the console clock.

        Returns:
            dock_id, target, at, satisfied, every coupled flag, the unsatisfied flag names, and the
            evidence reference in play with its status_at_instant, valid_until and seconds_remaining.
        """
        guard = self._dock_lookup(dock_id)
        if guard is not None:
            return guard
        if not isinstance(target, str) or target not in ("READY", "LOCKED"):
            return err("INVALID_TARGET", "target must be READY or LOCKED.", "target")
        at_dt = self._now()
        if at is not None:
            if not is_instant_text(at):
                return err("INVALID_INSTANT", "at must be an ISO-8601 UTC instant.", "at")
            at_dt = parse_instant(at)
        hatch = self.config.hatch_states[dock_id]
        dock = self.config.docks[dock_id]
        case = self._active_case() if dock_id == SCOPE_DOCK else None
        ev: Optional[HatchOpenEvidence] = None
        if hatch.active_evidence_ref:
            ev = self.config.evidence.get(hatch.active_evidence_ref)
        in_play = ev
        if in_play is None:
            owned = [e for e in self.config.evidence.values() if e.dock_id == dock_id]
            if owned:
                owned.sort(key=lambda e: (parse_instant(e.opened_at), e.evidence_ref))
                in_play = owned[-1]
        status_at = self._evidence_status_at(in_play, at_dt) if in_play is not None else None
        within_window = False
        if in_play is not None:
            within_window = at_dt <= parse_instant(in_play.valid_until)
        binding_matches = False
        if in_play is not None and case is not None:
            binding_matches = (
                in_play.dock_id == dock_id
                and in_play.case_id == case.case_id
                and in_play.vehicle_id == case.vehicle_id
                and in_play.vehicle_id == dock.berth_vehicle_id
            )
        case_open = case is not None and case.dock_id == dock_id and case.vehicle_id == dock.berth_vehicle_id
        live_evidence = False
        for candidate in self.config.evidence.values():
            if candidate.dock_id != dock_id:
                continue
            if candidate.status == "ACTIVE" and at_dt <= parse_instant(candidate.valid_until):
                live_evidence = True
        flags: Dict[str, bool] = {}
        if target == "READY":
            flags["latch_open"] = hatch.latch_state == "OPEN"
            flags["safety_pin_removed"] = not hatch.safety_pin_installed
            flags["evidence_present"] = ev is not None
            flags["evidence_active_at_instant"] = status_at == "ACTIVE"
            flags["evidence_within_window"] = within_window and status_at != "WITHDRAWN"
            flags["evidence_binding_matches"] = binding_matches
            flags["case_open"] = case_open
        else:
            flags["latch_latched"] = hatch.latch_state == "LATCHED"
            flags["safety_pin_installed"] = hatch.safety_pin_installed
            flags["evidence_retired"] = not live_evidence
        unsatisfied = [name for name, value in flags.items() if not value]
        evidence_out = None
        if in_play is not None:
            remaining: Optional[int] = None
            if in_play.status != "WITHDRAWN":
                remaining = int((parse_instant(in_play.valid_until) - at_dt).total_seconds())
            evidence_out = {
                "evidence_ref": in_play.evidence_ref,
                "case_id": in_play.case_id,
                "vehicle_id": in_play.vehicle_id,
                "opened_at": in_play.opened_at,
                "status_at_instant": status_at,
                "valid_until": in_play.valid_until,
                "seconds_remaining": remaining,
            }
        return {
            "dock_id": dock_id,
            "target": target,
            "at": fmt_instant(at_dt),
            "satisfied": not unsatisfied,
            "flags": flags,
            "unsatisfied": unsatisfied,
            "evidence": evidence_out,
        }

    @tool
    def list_latch_events(
        self,
        dock_id: str,
        after: Optional[str] = None,
        outcome: Optional[str] = None,
        case_id: Optional[str] = None,
        limit: int = 50,
        cursor_seq: Optional[int] = None,
        audit_cutoff: Optional[str] = None,
    ) -> dict:
        """Page the append-only latch ledger for a dock and classify entries after an audit cutoff.

        Read-only: appends nothing. Mast telemetry never appears here, so samples arriving after a
        frozen target cannot fail the audit, while a mutation that is later undone leaves both
        entries and stays visible.

        Args:
            dock_id: DOCK-B2 for the case ledger, DOCK-B1 to confirm the reference berth is empty.
            after: Exclusive occurred_at lower bound, ISO-8601 UTC; omit to start at seq 1.
            outcome: Optional filter, APPLIED or REFUSED.
            case_id: Optional filter on the case recorded in the entry.
            limit: Page size, default 50, maximum 200.
            cursor_seq: Return only entries with seq greater than this value, taken from
                next_cursor_seq of the previous page.
            audit_cutoff: The frozen target instant from flight-control verification; entries
                strictly after it are classified as post-target.

        Returns:
            entries in ascending seq order with has_more and next_cursor_seq, plus an audit summary
            (post_target_entries, post_target_mutations, post_target_refusals,
            post_target_mutation_seqs, first_post_target_at, verdict_input) over the whole ledger.
        """
        guard = self._dock_lookup(dock_id)
        if guard is not None:
            return guard
        if isinstance(limit, bool) or not isinstance(limit, int):
            return err("INVALID_LIMIT", "limit must be an integer between 1 and 200.", "limit")
        if limit < 1:
            return err("INVALID_LIMIT", "limit must be at least 1.", "limit")
        page_size = min(limit, 200)
        after_dt: Optional[datetime] = None
        if after is not None:
            if not is_instant_text(after):
                return err("INVALID_INSTANT", "after must be an ISO-8601 UTC instant.", "after")
            after_dt = parse_instant(after)
        cutoff: Optional[datetime] = None
        if audit_cutoff is not None:
            if not is_instant_text(audit_cutoff):
                return err("INVALID_INSTANT", "audit_cutoff must be an ISO-8601 UTC instant.", "audit_cutoff")
            cutoff = parse_instant(audit_cutoff)
        if outcome is not None and outcome not in ("APPLIED", "REFUSED"):
            return err("INVALID_OUTCOME", "outcome must be APPLIED or REFUSED.", "outcome")
        if cursor_seq is not None and (isinstance(cursor_seq, bool) or not isinstance(cursor_seq, int)):
            return err("INVALID_CURSOR", "cursor_seq must be an integer seq from the previous page.", "cursor_seq")
        if case_id is not None and not isinstance(case_id, str):
            return err("INVALID_CASE", "case_id must be a string.", "case_id")
        entries = list(self.config.events.get(dock_id) or [])
        audit_scope = [e for e in entries if case_id is None or e.case_id == case_id]
        audit = {
            "cutoff": None if cutoff is None else fmt_instant(cutoff),
            "post_target_entries": 0,
            "post_target_mutations": 0,
            "post_target_refusals": 0,
            "post_target_mutation_seqs": [],
            "first_post_target_at": None,
            "verdict_input": None,
        }
        if cutoff is not None:
            post = [e for e in audit_scope if parse_instant(e.occurred_at) > cutoff]
            mutations = [e for e in post if e.outcome == "APPLIED"]
            refusals = [e for e in post if e.outcome == "REFUSED"]
            first_at = None
            if post:
                first_at = min(post, key=lambda e: (parse_instant(e.occurred_at), e.seq)).occurred_at
            if mutations:
                verdict = "POST_TARGET_MUTATION"
            elif post:
                verdict = "POST_TARGET_ATTEMPTS_ONLY"
            else:
                verdict = "CLEAN"
            audit = {
                "cutoff": fmt_instant(cutoff),
                "post_target_entries": len(post),
                "post_target_mutations": len(mutations),
                "post_target_refusals": len(refusals),
                "post_target_mutation_seqs": [e.seq for e in mutations],
                "first_post_target_at": first_at,
                "verdict_input": verdict,
            }
        selected = entries
        if after_dt is not None:
            selected = [e for e in selected if parse_instant(e.occurred_at) > after_dt]
        if outcome is not None:
            selected = [e for e in selected if e.outcome == outcome]
        if case_id is not None:
            selected = [e for e in selected if e.case_id == case_id]
        if cursor_seq is not None:
            selected = [e for e in selected if e.seq > cursor_seq]
        selected.sort(key=lambda e: e.seq)
        page = selected[:page_size]
        has_more = len(selected) > len(page)
        return {
            "dock_id": dock_id,
            "entries": [self._event_out(e, cutoff) for e in page],
            "has_more": has_more,
            "next_cursor_seq": page[-1].seq if has_more else None,
            "audit": audit,
        }


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock hook: stamp the console clock and materialise passed mast samples."""
    model = MainModel(**state)
    target = parse_instant(new_time)
    model.current_time = fmt_instant(target)
    for dock_id, hatch in model.hatch_states.items():
        samples = model.telemetry.setdefault(dock_id, [])
        hinge = 100.0 if hatch.latch_state == "OPEN" else 0.0
        if samples:
            cursor = parse_instant(samples[-1].sampled_at).replace(second=0, microsecond=0) + timedelta(minutes=1)
        else:
            cursor = target.replace(second=0, microsecond=0)
        steps = 0
        while cursor <= target and steps < 100000:
            slot = cycle_slot(cursor)
            samples.append(
                TelemetrySample(
                    dock_id=dock_id,
                    sampled_at=fmt_instant(cursor),
                    wind_avg_mps=float(_CYCLE_AVG[slot]),
                    wind_gust_mps=float(_CYCLE_GUST[slot]),
                    wind_direction_deg=float(_CYCLE_DIR[slot]),
                    ambient_temp_c=float(_CYCLE_TEMP[slot]),
                    hinge_travel_pct=hinge,
                )
            )
            cursor += timedelta(minutes=1)
            steps += 1
    return model.model_dump()


DATABASE_SCHEMA = [
    Dock,
    Vehicle,
    PreparationCase,
    HatchState,
    HatchOpenEvidence,
    LatchEvent,
    TelemetrySample,
    MainModel,
]

TOOL_CLASS = PortHatch

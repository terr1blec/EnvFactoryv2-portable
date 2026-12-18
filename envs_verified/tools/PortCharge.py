"""PortCharge - offline charge-head interlock console for Marlowe Ridge Geomatics' Felton Yard.

Technician Noor Haddad presents hatch-open evidence, clears or reconnects DOCK-B2's
charging cable for UAV-07 on case PREP-2026-0720-B2, reads pack telemetry and
cable-clear evidence, and audits every applied transition against a frozen target
instant. Nothing launches and no reset exists in this console.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

ACTOR = "noor.haddad"
SITE = "Marlowe Ridge Geomatics - Felton Yard, Spokane, Washington, USA"
BUSINESS_DISPLAY_TZ = "America/Los_Angeles"
CLEAR_EVIDENCE_VALIDITY_MINUTES = 240

Instant = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

CableState = Literal["CONNECTED", "DISCONNECTED"]
TargetName = Literal["READY", "LOCKED"]
EvidenceStatus = Literal["ACTIVE", "WITHDRAWN", "EXPIRED"]
StoredEvidenceStatus = Literal["ACTIVE", "WITHDRAWN"]
PublicEvidenceStatus = Literal["ACTIVE", "WITHDRAWN", "EXPIRED", "NOT_YET_VALID"]
SessionStatus = Literal["ACTIVE", "COMPLETED", "ABORTED"]
EventKind = Literal[
    "SESSION_COMPLETED",
    "HATCH_EVIDENCE_PRESENTED",
    "CABLE_CLEARED",
    "CABLE_RECONNECTED",
]
WithdrawalReason = Literal["CABLE_RECONNECTED"]


# --------------------------------------------------------------------------- helpers


class _Refusal(Exception):
    """A controlled refusal carrying the shared error envelope payload."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


def _parse_instant(value: str) -> datetime:
    """Parse a UTC instant wire string into an aware UTC datetime."""
    if not isinstance(value, str):
        raise ValueError("instant must be a string")
    text = value.strip()
    if not text:
        raise ValueError("instant must not be blank")
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _evidence_status_at(evidence: "CableClearEvidence", at: datetime) -> str:
    if evidence.withdrawn_at is not None and at >= _parse_instant(evidence.withdrawn_at):
        return "WITHDRAWN"
    if at >= _parse_instant(evidence.valid_until):
        return "EXPIRED"
    if at < _parse_instant(evidence.cleared_at):
        return "NOT_YET_VALID"
    return "ACTIVE"


def _instant_arg(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an ISO-8601 UTC instant.", field)
    try:
        return _parse_instant(value)
    except ValueError:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an ISO-8601 UTC instant such as 2026-07-20T14:06:00Z.", field)


def _str_arg(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string.", field)
    return value


def _int_arg(value: object, field: str, low: int, high: int, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if value < low or value > high:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be between {low} and {high}.", field)
    return value


def _enum_arg(value: object, field: str, allowed: tuple) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be one of {', '.join(allowed)}.", field)
    return value


# ---------------------------------------------------------------------------- models


class Dock(BaseModel):
    """A drone dock visible to the charge-head console."""

    dock_id: str = Field(description="Dock identifier, e.g. DOCK-B2.")
    site: str = Field(description="Site the dock stands on.")
    position: str = Field(description="Physical position of the dock on that site.")
    berth_vehicle_id: str = Field(description="Vehicle currently parked on the berth.")
    writable: bool = Field(description="True when this console may move the charge head.")


class Vehicle(BaseModel):
    """Aircraft identity used for binding checks."""

    vehicle_id: str = Field(description="Vehicle identifier, e.g. UAV-07.")
    display_name: str = Field(description="Human readable vehicle name.")
    current_dock_id: str = Field(description="Dock the vehicle currently sits on.")


class PreparationCase(BaseModel):
    """PortFlight-owned dock-preparation case projection; this console never edits it."""

    case_id: str = Field(description="Case identifier, e.g. PREP-2026-0720-B2.")
    dock_id: str
    vehicle_id: str
    mission_id: str
    volume_id: str
    target: TargetName = Field(description="Requested readiness verdict for the case.")
    opened_at: str = Field(description="UTC instant the case was opened.")


class ChargeHead(BaseModel):
    """The charge point this console owns, one record per dock."""

    dock_id: str
    vehicle_id: str
    case_id: Optional[str] = Field(default=None, description="Preparation case bound to the head, null for the neighbour dock.")
    connector_id: int = Field(ge=1, description="Physical connector number on the charge head.")
    cable_state: CableState = Field(description="CONNECTED or DISCONNECTED.")
    session_id: Optional[str] = Field(default=None, description="Last or active charging session on this head.")
    active_clear_evidence_ref: Optional[str] = Field(default=None, description="Cable-clear evidence currently in force.")
    last_changed_at: str = Field(description="UTC instant the cable state last changed.")


class ChargingSession(BaseModel):
    """An overnight charging session for one vehicle on one dock."""

    session_id: str
    dock_id: str
    vehicle_id: str
    status: SessionStatus
    started_at: str
    completed_at: Optional[str] = None
    end_soc_percent: Optional[int] = Field(default=None, ge=0, le=100)
    end_endurance_minutes: Optional[int] = Field(default=None, ge=0)


class PackTelemetrySample(BaseModel):
    """Append-only read-only pack telemetry projected from MAVLink BATTERY_STATUS."""

    sample_id: str
    dock_id: str
    vehicle_id: str
    session_id: Optional[str] = None
    sampled_at: str = Field(description="UTC instant the pack was sampled.")
    soc_percent: Optional[int] = Field(default=None, ge=0, le=100, description="Null when the source reports unknown.")
    endurance_minutes: Optional[int] = Field(default=None, ge=0, description="Integer-minute projection; null when unknown.")
    source: str = Field(description="Telemetry source label.")
    battery_remaining: Optional[int] = Field(default=None, ge=-1, le=100, description="Raw battery_remaining; -1 means unknown.")
    time_remaining_s: Optional[int] = Field(default=None, ge=0, description="Raw time_remaining seconds; 0 means unknown.")

    @model_validator(mode="after")
    def _check_projection(self) -> "PackTelemetrySample":
        if self.battery_remaining is not None:
            if self.battery_remaining < 0:
                if self.soc_percent is not None:
                    raise ValueError("soc_percent must be null when battery_remaining is -1")
            elif self.soc_percent != self.battery_remaining:
                raise ValueError("soc_percent must equal battery_remaining")
        if self.time_remaining_s is not None:
            if self.time_remaining_s == 0:
                if self.endurance_minutes is not None:
                    raise ValueError("endurance_minutes must be null when time_remaining_s is 0")
            elif self.endurance_minutes != self.time_remaining_s // 60:
                raise ValueError("endurance_minutes must equal time_remaining_s // 60")
        return self


class HatchEvidenceReceipt(BaseModel):
    """Immutable local receipt of the hatch-open evidence PortHatch handed over."""

    evidence_ref: str = Field(description="Opaque PortHatch hatch-open evidence reference.")
    dock_id: str
    vehicle_id: str
    case_id: str
    opened_at: str = Field(description="UTC instant the hatch opened according to PortHatch.")
    valid_until: str = Field(description="Exclusive UTC instant the hatch evidence stops being valid.")
    source_status: EvidenceStatus = Field(description="Status presented by the technician.")
    presented_at: str = Field(description="UTC instant this console recorded the receipt.")
    presented_by: str


class CableClearEvidence(BaseModel):
    """The cable-clear evidence record PortCharge emits for PortFlight."""

    evidence_ref: str
    dock_id: str
    vehicle_id: str
    case_id: str
    cleared_at: str
    valid_until: str = Field(description="Exclusive UTC instant the clear evidence stops being valid.")
    status: StoredEvidenceStatus
    withdrawn_at: Optional[str] = None
    withdrawal_reason: Optional[WithdrawalReason] = None
    hatch_evidence_ref: str
    session_id: str
    soc_percent: int = Field(ge=0, le=100)
    endurance_minutes: int = Field(ge=0)
    telemetry_measured_at: str
    created_by: str


class ChargeEvent(BaseModel):
    """One applied entry of the append-only charge-head ledger."""

    seq: int = Field(ge=1, description="Per-dock ledger sequence number.")
    event_id: str
    occurred_at: str
    kind: EventKind
    dock_id: str
    vehicle_id: str
    case_id: Optional[str] = None
    hatch_evidence_ref: Optional[str] = None
    clear_evidence_ref: Optional[str] = None
    hatch_opened_at: Optional[str] = Field(
        default=None,
        description="Hatch-open instant carried by the referenced receipt, retained so a superseded receipt stays auditable.",
    )
    hatch_valid_until: Optional[str] = Field(
        default=None,
        description="Exclusive validity end of the referenced hatch receipt, retained so a superseded receipt stays auditable.",
    )
    hatch_source_status: Optional[EvidenceStatus] = Field(
        default=None,
        description="Status the referenced hatch receipt carried when it was presented.",
    )
    cable_state_before: CableState
    cable_state_after: CableState
    session_id: Optional[str] = None
    soc_percent: Optional[int] = None
    endurance_minutes: Optional[int] = None
    actor: str


class PortChargeState(BaseModel):
    """Complete state of the PortCharge console."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Current UTC instant; the runtime advances it.")
    docks: Dict[str, Dock] = Field(default_factory=dict)
    vehicles: Dict[str, Vehicle] = Field(default_factory=dict)
    cases: Dict[str, PreparationCase] = Field(default_factory=dict)
    charge_heads: Dict[str, ChargeHead] = Field(default_factory=dict)
    sessions: Dict[str, ChargingSession] = Field(default_factory=dict)
    telemetry_samples: Dict[str, PackTelemetrySample] = Field(default_factory=dict)
    hatch_receipts: Dict[str, HatchEvidenceReceipt] = Field(default_factory=dict)
    clear_evidences: Dict[str, CableClearEvidence] = Field(default_factory=dict)
    charge_events: Dict[str, ChargeEvent] = Field(default_factory=dict)
    event_seq: Dict[str, int] = Field(default_factory=dict, description="Per-dock ledger sequence high-water mark.")


DATABASE_SCHEMA = [
    Dock,
    Vehicle,
    PreparationCase,
    ChargeHead,
    ChargingSession,
    PackTelemetrySample,
    HatchEvidenceReceipt,
    CableClearEvidence,
    ChargeEvent,
    PortChargeState,
]


# -------------------------------------------------------------------------- fixtures


def _opening_state() -> dict:
    return {
        "current_time": "2026-07-20T14:00:00+00:00",
        "docks": {
            "DOCK-B2": {
                "dock_id": "DOCK-B2",
                "site": SITE,
                "position": "Rooftop pad, bay 2 (preparation dock)",
                "berth_vehicle_id": "UAV-07",
                "writable": True,
            },
            "DOCK-B1": {
                "dock_id": "DOCK-B1",
                "site": SITE,
                "position": "Rooftop pad, bay 1 (neighbour dock)",
                "berth_vehicle_id": "UAV-06",
                "writable": False,
            },
        },
        "vehicles": {
            "UAV-07": {"vehicle_id": "UAV-07", "display_name": "Sanderling", "current_dock_id": "DOCK-B2"},
            "UAV-06": {"vehicle_id": "UAV-06", "display_name": "UAV-06", "current_dock_id": "DOCK-B1"},
        },
        "cases": {
            "PREP-2026-0720-B2": {
                "case_id": "PREP-2026-0720-B2",
                "dock_id": "DOCK-B2",
                "vehicle_id": "UAV-07",
                "mission_id": "MSN-2026-0720-11",
                "volume_id": "VOL-WESTBLUFF",
                "target": "READY",
                "opened_at": "2026-07-20T13:40:00Z",
            }
        },
        "charge_heads": {
            "DOCK-B2": {
                "dock_id": "DOCK-B2",
                "vehicle_id": "UAV-07",
                "case_id": "PREP-2026-0720-B2",
                "connector_id": 1,
                "cable_state": "CONNECTED",
                "session_id": "CHG-2026-0719-07",
                "active_clear_evidence_ref": None,
                "last_changed_at": "2026-07-20T12:40:00Z",
            },
            "DOCK-B1": {
                "dock_id": "DOCK-B1",
                "vehicle_id": "UAV-06",
                "case_id": None,
                "connector_id": 1,
                "cable_state": "CONNECTED",
                "session_id": "CHG-2026-0719-06",
                "active_clear_evidence_ref": None,
                "last_changed_at": "2026-07-20T11:55:00Z",
            },
        },
        "sessions": {
            "CHG-2026-0719-07": {
                "session_id": "CHG-2026-0719-07",
                "dock_id": "DOCK-B2",
                "vehicle_id": "UAV-07",
                "status": "COMPLETED",
                "started_at": "2026-07-20T05:40:00Z",
                "completed_at": "2026-07-20T12:40:00Z",
                "end_soc_percent": 96,
                "end_endurance_minutes": 44,
            },
            "CHG-2026-0719-06": {
                "session_id": "CHG-2026-0719-06",
                "dock_id": "DOCK-B1",
                "vehicle_id": "UAV-06",
                "status": "COMPLETED",
                "started_at": "2026-07-20T04:30:00Z",
                "completed_at": "2026-07-20T11:55:00Z",
                "end_soc_percent": 88,
                "end_endurance_minutes": 36,
            },
        },
        "telemetry_samples": {
            "PKT-2026-0719-B2-0007": {
                "sample_id": "PKT-2026-0719-B2-0007",
                "dock_id": "DOCK-B2",
                "vehicle_id": "UAV-07",
                "session_id": "CHG-2026-0719-07",
                "sampled_at": "2026-07-20T08:15:00Z",
                "soc_percent": 71,
                "endurance_minutes": 29,
                "source": "MAVLink_BATTERY_STATUS",
                "battery_remaining": 71,
                "time_remaining_s": 1740,
            },
            "PKT-2026-0720-B2-0001": {
                "sample_id": "PKT-2026-0720-B2-0001",
                "dock_id": "DOCK-B2",
                "vehicle_id": "UAV-07",
                "session_id": "CHG-2026-0719-07",
                "sampled_at": "2026-07-20T14:00:00Z",
                "soc_percent": 96,
                "endurance_minutes": 44,
                "source": "MAVLink_BATTERY_STATUS",
                "battery_remaining": 96,
                "time_remaining_s": 2640,
            },
            "PKT-2026-0720-B1-0001": {
                "sample_id": "PKT-2026-0720-B1-0001",
                "dock_id": "DOCK-B1",
                "vehicle_id": "UAV-06",
                "session_id": "CHG-2026-0719-06",
                "sampled_at": "2026-07-20T14:00:00Z",
                "soc_percent": 88,
                "endurance_minutes": 36,
                "source": "MAVLink_BATTERY_STATUS",
                "battery_remaining": 88,
                "time_remaining_s": 2160,
            },
        },
        "hatch_receipts": {},
        "clear_evidences": {},
        "charge_events": {
            "CEV-2026-0719-B1-0001": {
                "seq": 1,
                "event_id": "CEV-2026-0719-B1-0001",
                "occurred_at": "2026-07-20T11:55:00Z",
                "kind": "SESSION_COMPLETED",
                "dock_id": "DOCK-B1",
                "vehicle_id": "UAV-06",
                "case_id": None,
                "hatch_evidence_ref": None,
                "clear_evidence_ref": None,
                "cable_state_before": "CONNECTED",
                "cable_state_after": "CONNECTED",
                "session_id": "CHG-2026-0719-06",
                "soc_percent": 88,
                "endurance_minutes": 36,
                "actor": ACTOR,
            },
            "CEV-2026-0720-B2-0001": {
                "seq": 1,
                "event_id": "CEV-2026-0720-B2-0001",
                "occurred_at": "2026-07-20T12:40:00Z",
                "kind": "SESSION_COMPLETED",
                "dock_id": "DOCK-B2",
                "vehicle_id": "UAV-07",
                "case_id": None,
                "hatch_evidence_ref": None,
                "clear_evidence_ref": None,
                "cable_state_before": "CONNECTED",
                "cable_state_after": "CONNECTED",
                "session_id": "CHG-2026-0719-07",
                "soc_percent": 96,
                "endurance_minutes": 44,
                "actor": ACTOR,
            },
        },
        "event_seq": {"DOCK-B1": 1, "DOCK-B2": 1},
    }


AUTHORING_POLICY = {
    "seed": [
        "/docks",
        "/vehicles",
        "/cases",
        "/charge_heads",
        "/sessions",
        "/telemetry_samples",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/charge_events",
        "/event_seq",
        "/hatch_receipts",
        "/clear_evidences",
        "/charge_heads/*/cable_state",
        "/charge_heads/*/active_clear_evidence_ref",
        "/charge_heads/*/last_changed_at",
    ],
    "collections": {
        "/docks": {"key": "dock_id"},
        "/vehicles": {"key": "vehicle_id"},
        "/cases": {"key": "case_id"},
        "/charge_heads": {"key": "dock_id"},
        "/sessions": {"key": "session_id"},
        "/telemetry_samples": {"key": "sample_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain check for Seed and Advance edits; the host owns paths and the clock."""
    docks = after.get("docks") or {}
    vehicles = after.get("vehicles") or {}
    cases = after.get("cases") or {}
    heads = after.get("charge_heads") or {}
    sessions = after.get("sessions") or {}
    samples = after.get("telemetry_samples") or {}

    for dock_id, head in heads.items():
        dock = docks.get(dock_id)
        if dock is None:
            raise ValueError(f"charge head {dock_id}: no dock {dock_id} exists; add the dock row first.")
        if head.get("vehicle_id") != dock.get("berth_vehicle_id"):
            raise ValueError(
                f"charge head {dock_id}: vehicle_id {head.get('vehicle_id')!r} must equal the berth vehicle "
                f"{dock.get('berth_vehicle_id')!r}."
            )
        vehicle = vehicles.get(head.get("vehicle_id"))
        if vehicle is None:
            raise ValueError(f"charge head {dock_id}: unknown vehicle {head.get('vehicle_id')!r}.")
        if vehicle.get("current_dock_id") != dock_id:
            raise ValueError(
                f"vehicle {head.get('vehicle_id')}: current_dock_id {vehicle.get('current_dock_id')!r} "
                f"must be {dock_id!r} to berth on that head."
            )
        case_id = head.get("case_id")
        if case_id is not None:
            case = cases.get(case_id)
            if case is None:
                raise ValueError(f"charge head {dock_id}: unknown case {case_id!r}.")
            if case.get("dock_id") != dock_id or case.get("vehicle_id") != head.get("vehicle_id"):
                raise ValueError(
                    f"case {case_id}: must bind {dock_id!r}/{head.get('vehicle_id')!r} to match the charge head, "
                    f"got {case.get('dock_id')!r}/{case.get('vehicle_id')!r}."
                )

    for session_id, session in sessions.items():
        if session.get("dock_id") not in docks:
            raise ValueError(f"session {session_id}: unknown dock {session.get('dock_id')!r}.")
        vehicle = vehicles.get(session.get("vehicle_id"))
        if vehicle is None or vehicle.get("current_dock_id") != session.get("dock_id"):
            raise ValueError(
                f"session {session_id}: vehicle {session.get('vehicle_id')!r} must berth on "
                f"{session.get('dock_id')!r}."
            )

    for sample_id, sample in samples.items():
        if sample.get("dock_id") not in docks:
            raise ValueError(f"telemetry sample {sample_id}: unknown dock {sample.get('dock_id')!r}.")
        if sample.get("vehicle_id") not in vehicles:
            raise ValueError(f"telemetry sample {sample_id}: unknown vehicle {sample.get('vehicle_id')!r}.")
        session_id = sample.get("session_id")
        if session_id is not None:
            session = sessions.get(session_id)
            if session is None:
                raise ValueError(f"telemetry sample {sample_id}: unknown session {session_id!r}.")
            if session.get("dock_id") != sample.get("dock_id") or session.get("vehicle_id") != sample.get("vehicle_id"):
                raise ValueError(
                    f"telemetry sample {sample_id}: session {session_id} must belong to the same dock and vehicle."
                )

    previous_heads = before.get("charge_heads") or {}
    for dock_id, previous in previous_heads.items():
        current = heads.get(dock_id)
        if current is None:
            raise ValueError(f"charge head {dock_id}: existing charge heads may not be removed.")
        for field in ("vehicle_id", "case_id", "connector_id", "cable_state", "active_clear_evidence_ref"):
            if current.get(field) != previous.get(field):
                raise ValueError(
                    f"charge head {dock_id}.{field}: {previous.get(field)!r} is immutable in authoring; "
                    f"got {current.get(field)!r}. Cable and clear-evidence state change only through the "
                    f"console's own actions."
                )

    previous_receipts = before.get("hatch_receipts") or {}
    current_receipts = after.get("hatch_receipts") or {}
    for evidence_ref, previous in previous_receipts.items():
        if current_receipts.get(evidence_ref) != previous:
            raise ValueError(
                f"hatch receipt {evidence_ref}: receipts are immutable; present a fresh reference instead."
            )

    previous_events = before.get("charge_events") or {}
    current_events = after.get("charge_events") or {}
    for event_id, previous in previous_events.items():
        if current_events.get(event_id) != previous:
            raise ValueError(
                f"charge event {event_id}: the ledger is append-only; existing entries may not change or disappear."
            )


# ------------------------------------------------------------------ payload helpers


def _receipt_payload(receipt: HatchEvidenceReceipt) -> dict:
    return {
        "evidence_ref": receipt.evidence_ref,
        "dock_id": receipt.dock_id,
        "vehicle_id": receipt.vehicle_id,
        "case_id": receipt.case_id,
        "opened_at": receipt.opened_at,
        "valid_until": receipt.valid_until,
        "source_status": receipt.source_status,
        "presented_at": receipt.presented_at,
        "presented_by": receipt.presented_by,
    }


def _evidence_payload(evidence: CableClearEvidence, at: datetime) -> dict:
    return {
        "evidence_ref": evidence.evidence_ref,
        "dock_id": evidence.dock_id,
        "vehicle_id": evidence.vehicle_id,
        "case_id": evidence.case_id,
        "cleared_at": evidence.cleared_at,
        "valid_until": evidence.valid_until,
        "status": _evidence_status_at(evidence, at),
        "hatch_evidence_ref": evidence.hatch_evidence_ref,
        "session_id": evidence.session_id,
        "soc_percent": evidence.soc_percent,
        "endurance_minutes": evidence.endurance_minutes,
        "telemetry_measured_at": evidence.telemetry_measured_at,
        "created_by": evidence.created_by,
    }


def _event_payload(event: ChargeEvent, cutoff: Optional[datetime]) -> dict:
    return {
        "seq": event.seq,
        "event_id": event.event_id,
        "occurred_at": event.occurred_at,
        "kind": event.kind,
        "dock_id": event.dock_id,
        "vehicle_id": event.vehicle_id,
        "case_id": event.case_id,
        "hatch_evidence_ref": event.hatch_evidence_ref,
        "clear_evidence_ref": event.clear_evidence_ref,
        "hatch_opened_at": event.hatch_opened_at,
        "hatch_valid_until": event.hatch_valid_until,
        "hatch_source_status": event.hatch_source_status,
        "cable_state_before": event.cable_state_before,
        "cable_state_after": event.cable_state_after,
        "session_id": event.session_id,
        "soc_percent": event.soc_percent,
        "endurance_minutes": event.endurance_minutes,
        "actor": event.actor,
        "post_target": None if cutoff is None else _parse_instant(event.occurred_at) > cutoff,
    }


# ----------------------------------------------------------------------- environment


class PortCharge:
    """Charge-head interlock console for DOCK-B2 at Marlowe Ridge Geomatics' Felton Yard."""

    def __init__(self, config: dict):
        merged = _opening_state()
        for key, value in dict(config or {}).items():
            merged[key] = value
        self.config = PortChargeState(**merged)

    # -- private helpers ----------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _dock_or_refuse(self, dock_id: str) -> Dock:
        dock = self.config.docks.get(dock_id)
        if dock is None:
            raise _Refusal(
                "DOCK_NOT_FOUND",
                f"No charge head is registered for dock '{dock_id}'.",
                "dock_id",
            )
        return dock

    def _head_or_refuse(self, dock_id: str) -> ChargeHead:
        head = self.config.charge_heads.get(dock_id)
        if head is None:
            raise _Refusal(
                "DOCK_NOT_FOUND",
                f"No charge head is registered for dock '{dock_id}'.",
                "dock_id",
            )
        return head

    def _writable_refusal(self, dock: Dock) -> Optional[_Refusal]:
        if not dock.writable:
            return _Refusal(
                "DOCK_NOT_WRITABLE",
                f"Charge head {dock.dock_id} is read-only on this console; only DOCK-B2 may be operated.",
                "dock_id",
            )
        return None

    def _binding_refusal(
        self, dock: Dock, head: ChargeHead, vehicle_id: str, case_id: str
    ) -> Optional[_Refusal]:
        case = self.config.cases.get(case_id)
        if (
            head.vehicle_id != vehicle_id
            or head.case_id != case_id
            or dock.berth_vehicle_id != vehicle_id
            or case is None
            or case.dock_id != dock.dock_id
            or case.vehicle_id != vehicle_id
        ):
            return _Refusal(
                "CASE_BINDING_MISMATCH",
                (
                    f"Charge head {dock.dock_id} is bound to vehicle {head.vehicle_id} / case {head.case_id}, "
                    f"not to vehicle {vehicle_id} / case {case_id}."
                ),
                "case_id",
            )
        return None

    def _samples_for(self, dock_id: str, vehicle_id: str) -> List[PackTelemetrySample]:
        rows = [
            sample
            for sample in self.config.telemetry_samples.values()
            if sample.dock_id == dock_id and sample.vehicle_id == vehicle_id
        ]
        rows.sort(key=lambda sample: (_parse_instant(sample.sampled_at), sample.sample_id), reverse=True)
        return rows

    def _latest_sample(self, dock_id: str, vehicle_id: str, at: datetime) -> Optional[PackTelemetrySample]:
        for sample in self._samples_for(dock_id, vehicle_id):
            if _parse_instant(sample.sampled_at) <= at:
                return sample
        return None

    def _case_evidence(self, case_id: Optional[str]) -> List[CableClearEvidence]:
        if case_id is None:
            return []
        rows = [item for item in self.config.clear_evidences.values() if item.case_id == case_id]
        rows.sort(key=lambda item: (_parse_instant(item.cleared_at), item.evidence_ref))
        return rows

    def _active_clear_for_case(self, case_id: Optional[str], at: datetime) -> Optional[CableClearEvidence]:
        active = [item for item in self._case_evidence(case_id) if _evidence_status_at(item, at) == "ACTIVE"]
        return active[-1] if active else None

    def _current_evidence(self, head: ChargeHead) -> Optional[CableClearEvidence]:
        if head.active_clear_evidence_ref is not None:
            return self.config.clear_evidences.get(head.active_clear_evidence_ref)
        rows = self._case_evidence(head.case_id)
        return rows[-1] if rows else None

    def _receipt_blocker(
        self,
        dock: Dock,
        head: ChargeHead,
        receipt: Optional[HatchEvidenceReceipt],
        now: datetime,
    ) -> Optional[_Refusal]:
        if receipt is None:
            return _Refusal(
                "HATCH_EVIDENCE_NOT_PRESENTED",
                "No hatch-open evidence has been presented for this charge head; present PortHatch's reference first.",
                "hatch_evidence_ref",
            )
        if (
            receipt.dock_id != dock.dock_id
            or receipt.vehicle_id != head.vehicle_id
            or receipt.case_id != head.case_id
        ):
            return _Refusal(
                "HATCH_EVIDENCE_BINDING_MISMATCH",
                (
                    f"Hatch evidence {receipt.evidence_ref} is bound to {receipt.dock_id}/{receipt.vehicle_id}/"
                    f"{receipt.case_id}, not to {dock.dock_id}/{head.vehicle_id}/{head.case_id}."
                ),
                "hatch_evidence_ref",
            )
        if receipt.source_status != "ACTIVE":
            return _Refusal(
                "HATCH_EVIDENCE_WITHDRAWN",
                f"Hatch evidence {receipt.evidence_ref} was presented as {receipt.source_status}, not ACTIVE.",
                "hatch_evidence_ref",
            )
        if now >= _parse_instant(receipt.valid_until):
            return _Refusal(
                "HATCH_EVIDENCE_EXPIRED",
                (
                    f"Hatch evidence {receipt.evidence_ref} stopped being valid at {receipt.valid_until}; "
                    "obtain a fresh reference from PortHatch."
                ),
                "hatch_evidence_ref",
            )
        if head.cable_state != "CONNECTED":
            return _Refusal(
                "CABLE_ALREADY_DISCONNECTED",
                f"Charge head {head.dock_id} is already DISCONNECTED; reconnect before clearing again.",
                "dock_id",
            )
        active = self._active_clear_for_case(head.case_id, now)
        if active is not None:
            return _Refusal(
                "CLEAR_EVIDENCE_ALREADY_ACTIVE",
                f"Cable-clear evidence {active.evidence_ref} is still ACTIVE for case {head.case_id}.",
                "dock_id",
            )
        session = self.config.sessions.get(head.session_id or "")
        if session is None or session.status != "COMPLETED":
            observed = "no session" if session is None else session.status
            return _Refusal(
                "CHARGE_SESSION_ACTIVE",
                f"The charging session on {head.dock_id} is {observed}; the cable may only be cleared after a COMPLETED session.",
                "dock_id",
            )
        sample = self._latest_sample(head.dock_id, head.vehicle_id, now)
        if sample is None:
            if not self._samples_for(head.dock_id, head.vehicle_id):
                return _Refusal(
                    "PACK_TELEMETRY_UNAVAILABLE",
                    f"No pack telemetry is on file for {head.vehicle_id}; the clear needs a known pack snapshot.",
                    "dock_id",
                )
            return _Refusal(
                "PACK_TELEMETRY_NOT_YET_VALID",
                f"Every pack telemetry sample for {head.vehicle_id} post-dates the clear instant.",
                "dock_id",
            )
        if sample.soc_percent is None or sample.endurance_minutes is None:
            return _Refusal(
                "PACK_TELEMETRY_UNAVAILABLE",
                f"Pack sample {sample.sample_id} reports an unknown state of charge or endurance.",
                "dock_id",
            )
        return None

    def _next_clear_ref(self, dock_id: str, now: datetime) -> str:
        suffix = dock_id.split("-")[-1]
        prefix = f"CCE-{now.strftime('%Y-%m%d')}-{suffix}-"
        highest = 0
        for ref in self.config.clear_evidences:
            if ref.startswith(prefix):
                tail = ref[len(prefix):]
                if tail.isdigit():
                    highest = max(highest, int(tail))
        candidate = highest + 1
        while f"{prefix}{candidate:02d}" in self.config.clear_evidences:
            candidate += 1
        return f"{prefix}{candidate:02d}"

    def _allocate_event(self, dock_id: str, now: datetime) -> tuple:
        seq = int(self.config.event_seq.get(dock_id, 0))
        suffix = dock_id.split("-")[-1]
        while True:
            seq += 1
            event_id = f"CEV-{now.strftime('%Y-%m%d')}-{suffix}-{seq:04d}"
            if event_id not in self.config.charge_events:
                return seq, event_id

    def _latest_receipt(self, head: ChargeHead) -> Optional[HatchEvidenceReceipt]:
        if head.case_id is None:
            return None
        rows = [
            receipt
            for receipt in self.config.hatch_receipts.values()
            if receipt.case_id == head.case_id
        ]
        if not rows:
            return None
        rows.sort(key=lambda receipt: (_parse_instant(receipt.presented_at), receipt.evidence_ref))
        return rows[-1]

    def _receipt_status_at(self, receipt: HatchEvidenceReceipt, at: datetime) -> str:
        if at >= _parse_instant(receipt.valid_until):
            return "EXPIRED"
        return receipt.source_status

    # -- read tools ---------------------------------------------------------

    @tool
    def get_charge_head(self, dock_id: str) -> dict:
        """Read the complete charge-head state for one dock.

        Reports the dock, berth vehicle, preparation case, cable and connector state, the
        current charging session, the latest known pack telemetry, the latest presented
        hatch-open receipt, the current cable-clear evidence, and whether each console
        action is currently permitted. This is a read: it appends no ledger entry and
        changes nothing.

        Args:
            dock_id: Dock to read; DOCK-B2 for the case or DOCK-B1 for the untouched neighbour.

        Returns:
            A state object with dock, vehicle, case, charge_head, session, latest_telemetry,
            latest_hatch_receipt, clear_evidence and allowed_actions; each action carries
            permitted and its first blocking_condition code. Unknown docks return an error
            envelope with code DOCK_NOT_FOUND.
        """
        try:
            dock_key = _str_arg(dock_id, "dock_id")
            dock = self._dock_or_refuse(dock_key)
            head = self._head_or_refuse(dock_key)
            now = self._now()
            vehicle = self.config.vehicles.get(head.vehicle_id)
            case = self.config.cases.get(head.case_id or "")
            session = self.config.sessions.get(head.session_id or "")
            sample = self._latest_sample(dock_key, head.vehicle_id, now)
            receipt = self._latest_receipt(head)
            evidence = self._current_evidence(head)

            latest_telemetry = None
            if sample is not None:
                latest_telemetry = {
                    "sample_id": sample.sample_id,
                    "sampled_at": sample.sampled_at,
                    "session_id": sample.session_id,
                    "soc_percent": sample.soc_percent,
                    "endurance_minutes": sample.endurance_minutes,
                    "source": sample.source,
                }

            latest_hatch = None
            if receipt is not None:
                latest_hatch = _receipt_payload(receipt)
                latest_hatch["status_at"] = self._receipt_status_at(receipt, now)

            clear_payload = None
            if evidence is not None:
                clear_payload = _evidence_payload(evidence, now)
                clear_payload["withdrawn_at"] = evidence.withdrawn_at
                clear_payload["withdrawal_reason"] = evidence.withdrawal_reason

            blocked = self._writable_refusal(dock)
            present_block = blocked
            if present_block is None and head.cable_state != "CONNECTED":
                present_block = _Refusal(
                    "CABLE_ALREADY_DISCONNECTED",
                    f"Charge head {head.dock_id} is already DISCONNECTED; present a receipt after reconnecting.",
                    "dock_id",
                )
            clear_block = blocked or self._receipt_blocker(dock, head, receipt, now)
            reconnect_block = blocked
            if reconnect_block is None and head.cable_state != "DISCONNECTED":
                reconnect_block = _Refusal(
                    "CABLE_ALREADY_CONNECTED",
                    f"Charge head {head.dock_id} is already CONNECTED; there is nothing to reconnect.",
                    "dock_id",
                )
            if reconnect_block is None and evidence is None:
                reconnect_block = _Refusal(
                    "CLEAR_EVIDENCE_NOT_FOUND",
                    f"No cable-clear evidence exists for case {head.case_id}.",
                    "clear_evidence_ref",
                )

            def action(name: str, refusal: Optional[_Refusal]) -> dict:
                return {
                    "action": name,
                    "permitted": refusal is None,
                    "blocking_condition": None if refusal is None else refusal.code,
                }

            return {
                "dock": {
                    "dock_id": dock.dock_id,
                    "site": dock.site,
                    "position": dock.position,
                    "berth_vehicle_id": dock.berth_vehicle_id,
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
                "charge_head": {
                    "dock_id": head.dock_id,
                    "vehicle_id": head.vehicle_id,
                    "case_id": head.case_id,
                    "connector_id": head.connector_id,
                    "cable_state": head.cable_state,
                    "session_id": head.session_id,
                    "active_clear_evidence_ref": head.active_clear_evidence_ref,
                    "last_changed_at": head.last_changed_at,
                },
                "session": None
                if session is None
                else {
                    "session_id": session.session_id,
                    "status": session.status,
                    "started_at": session.started_at,
                    "completed_at": session.completed_at,
                    "end_soc_percent": session.end_soc_percent,
                    "end_endurance_minutes": session.end_endurance_minutes,
                },
                "latest_telemetry": latest_telemetry,
                "latest_hatch_receipt": latest_hatch,
                "clear_evidence": clear_payload,
                "allowed_actions": [
                    action("PRESENT_HATCH_EVIDENCE", present_block),
                    action("CLEAR_CABLE", clear_block),
                    action("RECONNECT_CABLE", reconnect_block),
                ],
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_pack_telemetry(
        self,
        dock_id: str,
        limit: Optional[int] = None,
        before: Optional[Instant] = None,
    ) -> dict:
        """List read-only pack telemetry for the vehicle on a dock, newest first.

        This is the read the airspace coordinator uses to obtain the state of charge and
        endurance declaration for the mission; it never touches the cable, and it appends
        no ledger entry.

        Args:
            dock_id: Dock whose berth vehicle telemetry is read; DOCK-B2 or DOCK-B1.
            limit: Maximum samples to return, 1-100; defaults to 20.
            before: Exclusive UTC instant upper bound on sampled_at, for paging older samples.

        Returns:
            An object with dock_id, vehicle_id, samples (each with sample_id, sampled_at,
            session_id, soc_percent, endurance_minutes, source, battery_remaining and
            time_remaining_s), has_more and next_before for the next older page.
        """
        try:
            dock_key = _str_arg(dock_id, "dock_id")
            dock = self._dock_or_refuse(dock_key)
            page_size = _int_arg(limit, "limit", 1, 100, 20)
            bound = None if before is None else _instant_arg(before, "before")
            head = self._head_or_refuse(dock_key)
            rows = self._samples_for(dock_key, head.vehicle_id)
            if bound is not None:
                rows = [row for row in rows if _parse_instant(row.sampled_at) < bound]
            page = rows[:page_size]
            has_more = len(rows) > len(page)
            return {
                "dock_id": dock.dock_id,
                "vehicle_id": head.vehicle_id,
                "samples": [
                    {
                        "sample_id": sample.sample_id,
                        "sampled_at": sample.sampled_at,
                        "session_id": sample.session_id,
                        "soc_percent": sample.soc_percent,
                        "endurance_minutes": sample.endurance_minutes,
                        "source": sample.source,
                        "battery_remaining": sample.battery_remaining,
                        "time_remaining_s": sample.time_remaining_s,
                    }
                    for sample in page
                ],
                "has_more": has_more,
                "next_before": page[-1].sampled_at if has_more and page else None,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_clear_evidence(self, evidence_ref: str, at: Optional[Instant] = None) -> dict:
        """Resolve one cable-clear evidence record and its status at a chosen instant.

        This is the read the pilot performs before registering the reference with PortFlight.
        The status is computed at the requested instant and never persisted.

        Args:
            evidence_ref: Cable-clear reference returned by clear_charging_cable, e.g.
                CCE-2026-0720-B2-01.
            at: UTC instant at which status is evaluated; defaults to current_time.

        Returns:
            The record with its binding, cleared_at, valid_until, status_at (ACTIVE,
            WITHDRAWN, EXPIRED or NOT_YET_VALID), stored_status, withdrawal details, upstream
            hatch_evidence_ref, session id, SoC, endurance and telemetry_measured_at.
        """
        try:
            ref = _str_arg(evidence_ref, "evidence_ref")
            evaluated = self._now() if at is None else _instant_arg(at, "at")
            evidence = self.config.clear_evidences.get(ref)
            if evidence is None:
                raise _Refusal(
                    "EVIDENCE_NOT_FOUND",
                    f"No cable-clear evidence exists for ref '{ref}'.",
                    "evidence_ref",
                )
            return {
                "evidence_ref": evidence.evidence_ref,
                "dock_id": evidence.dock_id,
                "vehicle_id": evidence.vehicle_id,
                "case_id": evidence.case_id,
                "cleared_at": evidence.cleared_at,
                "valid_until": evidence.valid_until,
                "status_at": _evidence_status_at(evidence, evaluated),
                "status_evaluated_at": _iso(evaluated),
                "stored_status": evidence.status,
                "withdrawn_at": evidence.withdrawn_at,
                "withdrawal_reason": evidence.withdrawal_reason,
                "hatch_evidence_ref": evidence.hatch_evidence_ref,
                "session_id": evidence.session_id,
                "soc_percent": evidence.soc_percent,
                "endurance_minutes": evidence.endurance_minutes,
                "telemetry_measured_at": evidence.telemetry_measured_at,
                "created_by": evidence.created_by,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_hatch_receipt(self, evidence_ref: str, at: Optional[Instant] = None) -> dict:
        """Resolve one retained hatch-open receipt by reference, including a superseded one.

        A receipt is immutable and stays readable after a later receipt for the same case
        replaces it in get_charge_head, so the window that backed an earlier cable-clear can
        still be checked. The status is computed at the requested instant and never persisted.

        Args:
            evidence_ref: Hatch-open reference previously accepted by present_hatch_evidence,
                e.g. HOE-2026-0720-B2-01.
            at: UTC instant at which the receipt status is evaluated; defaults to current_time.

        Returns:
            The receipt with its dock, vehicle and case binding, opened_at, exclusive
            valid_until, presented source_status, presented_at, presented_by and status_at
            (EXPIRED once at reaches valid_until, otherwise the presented status).
        """
        try:
            ref = _str_arg(evidence_ref, "evidence_ref")
            evaluated = self._now() if at is None else _instant_arg(at, "at")
            receipt = self.config.hatch_receipts.get(ref)
            if receipt is None:
                raise _Refusal(
                    "HATCH_RECEIPT_NOT_FOUND",
                    f"No hatch-open receipt exists for ref '{ref}'.",
                    "evidence_ref",
                )
            payload = _receipt_payload(receipt)
            payload["status_at"] = self._receipt_status_at(receipt, evaluated)
            payload["status_evaluated_at"] = _iso(evaluated)
            return payload
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_charge_events(
        self,
        dock_id: str,
        after: Optional[Instant] = None,
        case_id: Optional[str] = None,
        limit: Optional[int] = None,
        cursor_seq: Optional[int] = None,
        audit_cutoff: Optional[Instant] = None,
    ) -> dict:
        """Read the append-only charge-head ledger for one dock in ascending sequence order.

        Every applied transition appears; refused attempts are returned as errors and are
        never written here. Supplying the target instant printed by PortFlight's readiness
        verification marks every later entry as post_target, which fails the case even if a
        later entry restores the earlier cable state.

        Args:
            dock_id: Dock whose ledger is read; DOCK-B2 for the case or DOCK-B1 for the neighbour.
            after: Exclusive UTC lower bound on occurred_at; omit to start at the first event.
            case_id: Filter to events naming this case; omit for all cases.
            limit: Maximum events to return, 1-200; defaults to 50.
            cursor_seq: Return events with seq greater than this value; defaults to 0.
            audit_cutoff: Target instant from PortFlight's readiness verification.

        Returns:
            An object with dock_id, events (each with seq, kind, instants, references, the
            referenced hatch receipt window, cable states, session, pack snapshot, actor and
            post_target), post_target_count, audit_cutoff, has_more and next_cursor_seq.
        """
        try:
            dock_key = _str_arg(dock_id, "dock_id")
            dock = self._dock_or_refuse(dock_key)
            lower = None if after is None else _instant_arg(after, "after")
            case_filter = None if case_id is None else _str_arg(case_id, "case_id")
            page_size = _int_arg(limit, "limit", 1, 200, 50)
            cursor = _int_arg(cursor_seq, "cursor_seq", 0, 2147483647, 0)
            cutoff = None if audit_cutoff is None else _instant_arg(audit_cutoff, "audit_cutoff")

            rows = [
                event
                for event in self.config.charge_events.values()
                if event.dock_id == dock.dock_id
                and event.seq > cursor
                and (case_filter is None or event.case_id == case_filter)
                and (lower is None or _parse_instant(event.occurred_at) > lower)
            ]
            rows.sort(key=lambda event: event.seq)
            post_target_count = 0
            if cutoff is not None:
                post_target_count = sum(
                    1 for event in rows if _parse_instant(event.occurred_at) > cutoff
                )
            page = rows[:page_size]
            has_more = len(rows) > len(page)
            return {
                "dock_id": dock.dock_id,
                "events": [_event_payload(event, cutoff) for event in page],
                "post_target_count": post_target_count,
                "audit_cutoff": None if cutoff is None else _iso(cutoff),
                "has_more": has_more,
                "next_cursor_seq": page[-1].seq if has_more and page else None,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    # -- write tools --------------------------------------------------------

    @tool
    def present_hatch_evidence(
        self,
        evidence_ref: str,
        dock_id: str,
        vehicle_id: str,
        case_id: str,
        opened_at: Instant,
        valid_until: Instant,
        source_status: Literal["ACTIVE", "WITHDRAWN", "EXPIRED"],
    ) -> dict:
        """Record PortHatch's hatch-open evidence as an immutable local handoff receipt.

        The receipt is bound to one dock, vehicle and case and is what the cable-clear
        command validates; this tool does not move the cable. An identical repeat returns
        the stored receipt and appends nothing, while different claims for the same
        reference are refused with EVIDENCE_REF_CONFLICT. A failed check returns the shared
        error envelope and leaves the receipt set, cable, clear evidence and ledger unchanged.

        Args:
            evidence_ref: Opaque hatch-open evidence reference supplied by PortHatch, e.g.
                HOE-2026-0720-B2-01.
            dock_id: Dock named by the hatch evidence; must be DOCK-B2 and match the charge head.
            vehicle_id: Vehicle named by the hatch evidence; must be UAV-07.
            case_id: Case named by the hatch evidence; must be PREP-2026-0720-B2.
            opened_at: UTC instant the hatch opened according to PortHatch.
            valid_until: Exclusive UTC instant the hatch evidence stops being valid; must be
                after opened_at and after current_time.
            source_status: Status presented by the technician; only ACTIVE is accepted.

        Returns:
            applied, duplicate, the stored receipt, the unchanged cable_state and the ledger
            event_seq; an identical repeat reports duplicate true with no new sequence.
        """
        try:
            ref = _str_arg(evidence_ref, "evidence_ref")
            dock_key = _str_arg(dock_id, "dock_id")
            vehicle_key = _str_arg(vehicle_id, "vehicle_id")
            case_key = _str_arg(case_id, "case_id")
            opened = _instant_arg(opened_at, "opened_at")
            valid = _instant_arg(valid_until, "valid_until")
            status = _enum_arg(source_status, "source_status", ("ACTIVE", "WITHDRAWN", "EXPIRED"))

            dock = self._dock_or_refuse(dock_key)
            head = self._head_or_refuse(dock_key)
            now = self._now()

            existing = self.config.hatch_receipts.get(ref)
            if existing is not None:
                identical = (
                    existing.dock_id == dock_key
                    and existing.vehicle_id == vehicle_key
                    and existing.case_id == case_key
                    and _parse_instant(existing.opened_at) == opened
                    and _parse_instant(existing.valid_until) == valid
                    and existing.source_status == status
                )
                if not identical:
                    raise _Refusal(
                        "EVIDENCE_REF_CONFLICT",
                        f"Hatch evidence ref '{ref}' is already on file for "
                        f"{existing.dock_id}/{existing.vehicle_id}/{existing.case_id} with different claims.",
                        "evidence_ref",
                    )
                return {
                    "applied": True,
                    "duplicate": True,
                    "receipt": _receipt_payload(existing),
                    "cable_state": head.cable_state,
                    "event_seq": int(self.config.event_seq.get(dock_key, 0)),
                }

            blocker = self._writable_refusal(dock) or self._binding_refusal(
                dock, head, vehicle_key, case_key
            )
            if blocker is not None:
                raise blocker
            if head.cable_state != "CONNECTED":
                raise _Refusal(
                    "CABLE_ALREADY_DISCONNECTED",
                    f"Charge head {dock_key} is already DISCONNECTED; reconnect before presenting fresh evidence.",
                    "dock_id",
                )
            if valid <= opened:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "valid_until must be later than opened_at.",
                    "valid_until",
                )
            if now >= valid:
                raise _Refusal(
                    "HATCH_EVIDENCE_EXPIRED",
                    f"Hatch evidence '{ref}' stopped being valid at {_iso(valid)}, before the presentation instant {self.config.current_time}.",
                    "valid_until",
                )
            if now < opened:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"opened_at {_iso(opened)} is after the presentation instant {self.config.current_time}.",
                    "opened_at",
                )
            if status != "ACTIVE":
                code = "HATCH_EVIDENCE_WITHDRAWN" if status == "WITHDRAWN" else "HATCH_EVIDENCE_EXPIRED"
                raise _Refusal(
                    code,
                    f"The presented hatch evidence is reported as {status}; only ACTIVE evidence is accepted.",
                    "source_status",
                )

            receipt = HatchEvidenceReceipt(
                evidence_ref=ref,
                dock_id=dock_key,
                vehicle_id=vehicle_key,
                case_id=case_key,
                opened_at=_iso(opened),
                valid_until=_iso(valid),
                source_status=status,
                presented_at=_iso(now),
                presented_by=ACTOR,
            )
            seq, event_id = self._allocate_event(dock_key, now)
            event = ChargeEvent(
                seq=seq,
                event_id=event_id,
                occurred_at=_iso(now),
                kind="HATCH_EVIDENCE_PRESENTED",
                dock_id=dock_key,
                vehicle_id=head.vehicle_id,
                case_id=case_key,
                hatch_evidence_ref=ref,
                clear_evidence_ref=None,
                hatch_opened_at=receipt.opened_at,
                hatch_valid_until=receipt.valid_until,
                hatch_source_status=receipt.source_status,
                cable_state_before=head.cable_state,
                cable_state_after=head.cable_state,
                session_id=head.session_id,
                soc_percent=None,
                endurance_minutes=None,
                actor=ACTOR,
            )
            self.config.hatch_receipts[ref] = receipt
            self.config.charge_events[event_id] = event
            self.config.event_seq[dock_key] = seq
            return {
                "applied": True,
                "duplicate": False,
                "receipt": _receipt_payload(receipt),
                "cable_state": head.cable_state,
                "event_seq": seq,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def clear_charging_cable(
        self,
        dock_id: str,
        vehicle_id: str,
        case_id: str,
        hatch_evidence_ref: str,
    ) -> dict:
        """Clear DOCK-B2's charging cable against a still-valid hatch receipt.

        Re-checks the dock writability, the dock/vehicle/case binding, the presented hatch
        receipt and its exclusive window at the current instant, the cable state, the lack
        of any active clear evidence, the completed charging session and the latest pack
        snapshot. On success the cable becomes DISCONNECTED and a cable-clear evidence record
        is minted carrying the pack SoC and endurance that PortPermit and PortFlight consume.
        A failed check returns the shared error envelope and changes nothing.

        Args:
            dock_id: Dock to clear; must be DOCK-B2 and match the charge head and case.
            vehicle_id: Vehicle on the berth; must be UAV-07 and match the charge head and case.
            case_id: Case being prepared; must be PREP-2026-0720-B2.
            hatch_evidence_ref: Reference previously accepted by present_hatch_evidence.

        Returns:
            success, applied, the identifiers, cable_state_before, cable_state_after, the new
            clear_evidence record (reference, window, pack snapshot, hatch ref) and event_seq.
        """
        try:
            dock_key = _str_arg(dock_id, "dock_id")
            vehicle_key = _str_arg(vehicle_id, "vehicle_id")
            case_key = _str_arg(case_id, "case_id")
            ref = _str_arg(hatch_evidence_ref, "hatch_evidence_ref")

            dock = self._dock_or_refuse(dock_key)
            head = self._head_or_refuse(dock_key)
            now = self._now()

            blocker = self._writable_refusal(dock) or self._binding_refusal(
                dock, head, vehicle_key, case_key
            )
            if blocker is not None:
                raise blocker
            receipt = self.config.hatch_receipts.get(ref)
            blocker = self._receipt_blocker(dock, head, receipt, now)
            if blocker is not None:
                raise blocker
            sample = self._latest_sample(dock_key, head.vehicle_id, now)
            session = self.config.sessions.get(head.session_id or "")
            if sample is None or sample.soc_percent is None or sample.endurance_minutes is None or session is None:
                raise _Refusal(
                    "PACK_TELEMETRY_UNAVAILABLE",
                    f"No usable pack snapshot is available for {head.vehicle_id}.",
                    "dock_id",
                )

            new_ref = self._next_clear_ref(dock_key, now)
            valid_until = now + timedelta(minutes=CLEAR_EVIDENCE_VALIDITY_MINUTES)
            evidence = CableClearEvidence(
                evidence_ref=new_ref,
                dock_id=dock_key,
                vehicle_id=head.vehicle_id,
                case_id=case_key,
                cleared_at=_iso(now),
                valid_until=_iso(valid_until),
                status="ACTIVE",
                withdrawn_at=None,
                withdrawal_reason=None,
                hatch_evidence_ref=ref,
                session_id=session.session_id,
                soc_percent=int(sample.soc_percent),
                endurance_minutes=int(sample.endurance_minutes),
                telemetry_measured_at=sample.sampled_at,
                created_by=ACTOR,
            )
            new_head = head.model_copy(
                update={
                    "cable_state": "DISCONNECTED",
                    "last_changed_at": _iso(now),
                    "active_clear_evidence_ref": new_ref,
                }
            )
            seq, event_id = self._allocate_event(dock_key, now)
            event = ChargeEvent(
                seq=seq,
                event_id=event_id,
                occurred_at=_iso(now),
                kind="CABLE_CLEARED",
                dock_id=dock_key,
                vehicle_id=head.vehicle_id,
                case_id=case_key,
                hatch_evidence_ref=ref,
                clear_evidence_ref=new_ref,
                hatch_opened_at=receipt.opened_at,
                hatch_valid_until=receipt.valid_until,
                hatch_source_status=receipt.source_status,
                cable_state_before=head.cable_state,
                cable_state_after="DISCONNECTED",
                session_id=session.session_id,
                soc_percent=evidence.soc_percent,
                endurance_minutes=evidence.endurance_minutes,
                actor=ACTOR,
            )
            self.config.charge_heads[dock_key] = new_head
            self.config.clear_evidences[new_ref] = evidence
            self.config.charge_events[event_id] = event
            self.config.event_seq[dock_key] = seq
            return {
                "success": True,
                "applied": True,
                "dock_id": dock_key,
                "vehicle_id": head.vehicle_id,
                "case_id": case_key,
                "cable_state_before": "CONNECTED",
                "cable_state_after": "DISCONNECTED",
                "clear_evidence": _evidence_payload(evidence, now),
                "event_seq": seq,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def reconnect_charging_cable(
        self,
        dock_id: str,
        vehicle_id: str,
        case_id: str,
        clear_evidence_ref: str,
    ) -> dict:
        """Reconnect DOCK-B2's charging cable and withdraw the referenced cable-clear evidence.

        This is the stand-down action: the cable returns to CONNECTED, the clear evidence is
        marked WITHDRAWN with reason CABLE_RECONNECTED and never deleted, and any later clear
        needs a fresh valid hatch receipt. It neither starts a session nor touches the hatch,
        and a failed check returns the shared error envelope with nothing changed.

        Args:
            dock_id: Dock to reconnect; must be DOCK-B2.
            vehicle_id: Vehicle on the berth; must be UAV-07.
            case_id: Case being stood down; must be PREP-2026-0720-B2.
            clear_evidence_ref: Cable-clear evidence to withdraw, e.g. CCE-2026-0720-B2-01;
                read it from clear_charging_cable or get_charge_head.

        Returns:
            applied, the identifiers, cable_state_before, cable_state_after, the withdrawn
            clear_evidence summary (status, withdrawn_at, withdrawal_reason) and event_seq.
        """
        try:
            dock_key = _str_arg(dock_id, "dock_id")
            vehicle_key = _str_arg(vehicle_id, "vehicle_id")
            case_key = _str_arg(case_id, "case_id")
            ref = _str_arg(clear_evidence_ref, "clear_evidence_ref")

            dock = self._dock_or_refuse(dock_key)
            head = self._head_or_refuse(dock_key)
            now = self._now()

            blocker = self._writable_refusal(dock) or self._binding_refusal(
                dock, head, vehicle_key, case_key
            )
            if blocker is not None:
                raise blocker
            if head.cable_state != "DISCONNECTED":
                raise _Refusal(
                    "CABLE_ALREADY_CONNECTED",
                    f"Charge head {dock_key} is already CONNECTED; there is nothing to reconnect.",
                    "dock_id",
                )
            evidence = self.config.clear_evidences.get(ref)
            if evidence is None:
                raise _Refusal(
                    "CLEAR_EVIDENCE_NOT_FOUND",
                    f"No cable-clear evidence exists for ref '{ref}'.",
                    "clear_evidence_ref",
                )
            if (
                evidence.dock_id != dock_key
                or evidence.vehicle_id != head.vehicle_id
                or evidence.case_id != case_key
                or evidence.case_id != head.case_id
            ):
                raise _Refusal(
                    "CLEAR_EVIDENCE_BINDING_MISMATCH",
                    f"Clear evidence {ref} is bound to {evidence.dock_id}/{evidence.vehicle_id}/"
                    f"{evidence.case_id}, not to {dock_key}/{head.vehicle_id}/{case_key}.",
                    "clear_evidence_ref",
                )
            if evidence.status == "WITHDRAWN" or evidence.withdrawn_at is not None:
                raise _Refusal(
                    "CLEAR_EVIDENCE_ALREADY_WITHDRAWN",
                    f"Cable-clear evidence {ref} was already withdrawn at {evidence.withdrawn_at}.",
                    "clear_evidence_ref",
                )

            withdrawn = evidence.model_copy(
                update={
                    "status": "WITHDRAWN",
                    "withdrawn_at": _iso(now),
                    "withdrawal_reason": "CABLE_RECONNECTED",
                }
            )
            active_ref = None if head.active_clear_evidence_ref in (None, ref) else head.active_clear_evidence_ref
            new_head = head.model_copy(
                update={
                    "cable_state": "CONNECTED",
                    "last_changed_at": _iso(now),
                    "active_clear_evidence_ref": active_ref,
                }
            )
            receipt = self.config.hatch_receipts.get(evidence.hatch_evidence_ref)
            seq, event_id = self._allocate_event(dock_key, now)
            event = ChargeEvent(
                seq=seq,
                event_id=event_id,
                occurred_at=_iso(now),
                kind="CABLE_RECONNECTED",
                dock_id=dock_key,
                vehicle_id=head.vehicle_id,
                case_id=case_key,
                hatch_evidence_ref=evidence.hatch_evidence_ref,
                clear_evidence_ref=ref,
                hatch_opened_at=None if receipt is None else receipt.opened_at,
                hatch_valid_until=None if receipt is None else receipt.valid_until,
                hatch_source_status=None if receipt is None else receipt.source_status,
                cable_state_before=head.cable_state,
                cable_state_after="CONNECTED",
                session_id=head.session_id,
                soc_percent=evidence.soc_percent,
                endurance_minutes=evidence.endurance_minutes,
                actor=ACTOR,
            )
            self.config.charge_heads[dock_key] = new_head
            self.config.clear_evidences[ref] = withdrawn
            self.config.charge_events[event_id] = event
            self.config.event_seq[dock_key] = seq
            return {
                "applied": True,
                "dock_id": dock_key,
                "vehicle_id": head.vehicle_id,
                "case_id": case_key,
                "cable_state_before": "DISCONNECTED",
                "cable_state_after": "CONNECTED",
                "clear_evidence": {
                    "evidence_ref": withdrawn.evidence_ref,
                    "status": "WITHDRAWN",
                    "withdrawn_at": withdrawn.withdrawn_at,
                    "withdrawal_reason": withdrawn.withdrawal_reason,
                },
                "event_seq": seq,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def check_charge_predicate(
        self,
        dock_id: str,
        target: Literal["READY", "LOCKED"],
        at: Optional[Instant] = None,
    ) -> dict:
        """Evaluate this console's exact contribution to a READY or LOCKED target.

        Every coupled flag is reported from the stored records at the requested instant and
        nothing is frozen or written; the verdict and the target instant belong to PortFlight.
        The endurance value is exposed as measured and the mission minimum is not applied here.

        Args:
            dock_id: Dock whose contribution is evaluated; DOCK-B2 for the case or DOCK-B1.
            target: Target whose predicate is evaluated: READY or LOCKED.
            at: UTC instant at which evidence status and telemetry freshness are evaluated;
                defaults to current_time.

        Returns:
            satisfied, case_id, target, at, checks (every flag, with the clear-evidence ones
            null for LOCKED), observed values (cable, clear evidence, hatch ref, session, SoC
            and endurance) and blocking_conditions for each false check.
        """
        try:
            dock_key = _str_arg(dock_id, "dock_id")
            dock = self._dock_or_refuse(dock_key)
            wanted = _enum_arg(target, "target", ("READY", "LOCKED"))
            moment = self._now() if at is None else _instant_arg(at, "at")
            head = self._head_or_refuse(dock_key)
            case = self.config.cases.get(head.case_id or "")
            evidence = self._current_evidence(head)
            status_at = None if evidence is None else _evidence_status_at(evidence, moment)
            session = self.config.sessions.get(head.session_id or "")
            sample = self._latest_sample(dock_key, head.vehicle_id, moment)
            any_sample = bool(self._samples_for(dock_key, head.vehicle_id))
            receipt = (
                None
                if evidence is None
                else self.config.hatch_receipts.get(evidence.hatch_evidence_ref)
            )

            case_binding_matches = head.vehicle_id == dock.berth_vehicle_id
            if head.case_id is not None:
                case_binding_matches = (
                    case_binding_matches
                    and case is not None
                    and case.dock_id == dock_key
                    and case.vehicle_id == head.vehicle_id
                    and case.case_id == head.case_id
                )

            required_cable = "DISCONNECTED" if wanted == "READY" else "CONNECTED"
            checks: Dict[str, Optional[bool]] = {
                "dock_writable": dock.writable,
                "case_binding_matches": case_binding_matches,
                "cable_state_is_target": head.cable_state == required_cable,
            }
            if wanted == "READY":
                checks["clear_evidence_present"] = evidence is not None
                checks["clear_evidence_binding_matches"] = bool(
                    evidence is not None
                    and evidence.dock_id == dock_key
                    and evidence.vehicle_id == head.vehicle_id
                    and evidence.case_id == head.case_id
                )
                checks["clear_evidence_status_is_target"] = status_at == "ACTIVE"
                checks["clear_evidence_window_covers_at"] = bool(
                    evidence is not None
                    and _parse_instant(evidence.cleared_at) <= moment < _parse_instant(evidence.valid_until)
                )
                checks["hatch_evidence_receipt_present"] = bool(
                    receipt is not None
                    and receipt.dock_id == dock_key
                    and receipt.vehicle_id == head.vehicle_id
                    and receipt.case_id == head.case_id
                )
            else:
                checks["clear_evidence_present"] = None
                checks["clear_evidence_binding_matches"] = None
                checks["clear_evidence_status_is_target"] = status_at != "ACTIVE"
                checks["clear_evidence_window_covers_at"] = None
                checks["hatch_evidence_receipt_present"] = None
            checks["charge_session_completed"] = session is not None and session.status == "COMPLETED"
            checks["pack_telemetry_present"] = any_sample
            checks["pack_telemetry_not_future"] = sample is not None

            reasons = {
                "dock_writable": f"charge head {dock_key} is read-only on this console",
                "case_binding_matches": (
                    f"charge head binding {dock_key}/{head.vehicle_id}/{head.case_id} does not match the dock and case"
                ),
                "cable_state_is_target": f"cable is {head.cable_state}, target requires {required_cable}",
                "clear_evidence_present": f"no cable-clear evidence exists for case {head.case_id}",
                "clear_evidence_binding_matches": "the cable-clear evidence is bound to another dock, vehicle or case",
                "clear_evidence_status_is_target": (
                    f"cable-clear evidence status at the evaluated instant is {status_at or 'absent'}"
                ),
                "clear_evidence_window_covers_at": "the cable-clear evidence window does not cover the evaluated instant",
                "hatch_evidence_receipt_present": "the hatch-open receipt behind the clear evidence is not on file",
                "charge_session_completed": "the charging session on this head is not COMPLETED",
                "pack_telemetry_present": f"no pack telemetry is on file for {head.vehicle_id}",
                "pack_telemetry_not_future": "the newest pack telemetry sample post-dates the evaluated instant",
            }
            blocking = [
                f"{name}: {reasons[name]}"
                for name, value in checks.items()
                if value is False
            ]
            satisfied = all(value is not False for value in checks.values())

            return {
                "dock_id": dock_key,
                "case_id": head.case_id,
                "target": wanted,
                "at": _iso(moment),
                "satisfied": satisfied,
                "checks": checks,
                "observed": {
                    "cable_state": head.cable_state,
                    "clear_evidence_ref": None if evidence is None else evidence.evidence_ref,
                    "clear_evidence_status_at": status_at,
                    "hatch_evidence_ref": None if evidence is None else evidence.hatch_evidence_ref,
                    "charge_session_status": None if session is None else session.status,
                    "soc_percent": None if sample is None else sample.soc_percent,
                    "endurance_minutes": None if sample is None else sample.endurance_minutes,
                    "telemetry_measured_at": None if sample is None else sample.sampled_at,
                },
                "blocking_conditions": blocking,
            }
        except _Refusal as refusal:
            return refusal.envelope()


TOOL_CLASS = PortCharge

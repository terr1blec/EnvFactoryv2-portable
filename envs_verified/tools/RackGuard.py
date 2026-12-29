"""RackGuard - DCIM maintenance-lock, health-probe and case-verdict console.

Meridian Data Centers, Ashburn campus, Building B, row B12, maintenance case
MC-2026-0720-B12N04 on host B12-N04.  The console is run by the signed-in site
operations technician (Ellis Bhandari).  RackGuard owns the maintenance lock, the
health probes and the single frozen PASS verdict.  Peer facts arrive as wire
payloads through ``record_drain_attestation`` (traffic desk) and
``record_power_reading`` (power desk) and are never asserted by a verifier call.
"""

import hashlib
import json
import math
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

SITE = "Meridian Data Centers, Ashburn campus, Building B, row B12"
CUSTOMER = "Alderway Payments"
TECHNICIAN = "Ellis Bhandari"
CASE_REF = "MC-2026-0720-B12N04"
HOST_REF = "B12-N04"
NEIGHBOUR_REF = "B12-N03"
OUTLET_A = "PDU-B12A-04"
OUTLET_B = "PDU-B12B-04"
POOL_REF = "POOL-B12"
WINDOW_START = "2026-07-20T14:00:00Z"
WINDOW_END = "2026-07-20T18:00:00Z"
OPENED_AT = "2026-07-20T14:00:00Z"
INITIAL_TIME = "2026-07-20T14:00:00+00:00"

DRAIN_STATES = ("NOT_REQUESTED", "DRAINING", "COMPLETE", "RESTORED")
DERIVATIONS = ("HOST_ON", "HOST_PARTIAL", "HOST_OFF")
CLASSIFICATIONS = ("POWERED_ON_HEALTHY", "DEGRADED", "OFFLINE_EXPECTED", "UNEXPECTED_OUTAGE")
FLAG_ORDER = (
    "CASE_HOST_MATCH",
    "OUTLET_A_OFF",
    "OUTLET_B_OFF",
    "DERIVATION_HOST_OFF",
    "DRAIN_COMPLETE",
    "ATTESTATION_VALID",
    "LOCK_HELD_BOUND",
    "PROBE_OFFLINE_EXPECTED",
    "PROBE_POST_CHANGE",
)
REASONS = (
    "DRAIN_INCOMPLETE",
    "ATTESTATION_INVALID",
    "LOCK_MISSING",
    "LOCK_RELEASED",
    "LOCK_ALREADY_HELD",
    "HOST_MISMATCH",
    "CASE_REF_MISMATCH",
    "PROBE_STALE",
    "POST_TARGET_MUTATION",
)
EVENT_TYPES = (
    "DRAIN_ATTESTATION_RECEIVED",
    "POWER_READING_RECEIVED",
    "LOCK_CLAIMED",
    "LOCK_RELEASED",
    "PROBE_RECORDED",
    "TARGET_EVALUATED",
    "TARGET_FROZEN",
    "POST_TARGET_VIOLATION_RECORDED",
    "CASE_FAILED",
)

AttestationPayload = Dict[str, Union[str, int, float, bool, None, List[str]]]
ReadingPayload = Dict[
    str, Union[str, int, float, bool, None, List[Dict[str, Union[str, int, float, bool, None]]]]
]

AUTHORING_POLICY = {
    "seed": [
        "/cases",
        "/hosts",
        "/locks",
        "/probes",
        "/drain_evidence",
        "/power_observations",
        "/evaluations",
        "/violations",
        "/events",
    ],
    "advance": ["/drain_evidence", "/power_observations", "/events"],
    "protected": [
        "/current_time",
        "/cases/*/case_ref",
        "/cases/*/host_ref",
        "/cases/*/customer",
        "/cases/*/work",
        "/cases/*/window_start",
        "/cases/*/window_end",
        "/cases/*/approval_status",
        "/cases/*/opened_at",
        "/hosts/*",
        "/locks/*/lock_ref",
        "/locks/*/case_ref",
        "/locks/*/host_ref",
        "/locks/*/attestation_ref",
        "/probes/*",
        "/evaluations/*",
        "/violations/*",
        "/events/*",
    ],
    "collections": {
        "/cases": {"key": "case_ref"},
        "/hosts": {"key": "host_ref"},
        "/locks": {"key": "lock_ref"},
        "/probes": {"key": "probe_ref"},
        "/drain_evidence": {"key": "attestation_ref"},
        "/power_observations": {"key": "host_ref"},
        "/evaluations": {"key": "evaluation_ref"},
        "/violations": {"key": "violation_ref"},
        "/events": {"key": "event_ref"},
    },
}


class MaintenanceCase(BaseModel):
    """Approved maintenance case; ``phase`` is derived at read, never stored."""

    case_ref: str = Field(description="MC-2026-0720-B12N04, the shared case identifier.")
    host_ref: str = Field(description="B12-N04, the only host this case may act on.")
    customer: str = Field(description="Alderway Payments.")
    work: str = Field(description="NIC riser replacement.")
    window_start: str = Field(description="2026-07-20T14:00:00Z (10:00 EDT); informational, never a gate.")
    window_end: str = Field(description="2026-07-20T18:00:00Z (14:00 EDT).")
    approval_status: Literal["approved"] = Field(default="approved", description="approved")
    opened_at: str = Field(description="2026-07-20T14:00:00Z, the shared opening instant.")
    failed_at: Optional[str] = Field(default=None, description="Set by the first post-target violation, never cleared.")


class HostRecord(BaseModel):
    """Row B12 inventory entry used to resolve the outlet set and raise HOST_MISMATCH."""

    host_ref: str = Field(description="B12-N04 or B12-N03.")
    site: str = Field(description="Meridian Data Centers, Ashburn campus, Building B, row B12.")
    customer: str = Field(description="Alderway Payments.")
    role: Literal["CASE_SUBJECT", "LIVE_NEIGHBOUR"] = Field(description="CASE_SUBJECT or LIVE_NEIGHBOUR.")
    outlet_refs: List[str] = Field(description="The two PDU outlets feeding the host.")
    case_ref: Optional[str] = Field(default=None, description="MC-2026-0720-B12N04 for B12-N04, null for B12-N03.")


class MaintenanceLock(BaseModel):
    """Maintenance lock; ``stale`` and ``interlock_open`` are computed at read."""

    lock_ref: str = Field(description="LOCK-YYYYMMDD-NNN.")
    case_ref: str = Field(description="The case the lock was issued under.")
    host_ref: str = Field(description="The isolated host; at most one HELD lock per host.")
    attestation_ref: str = Field(description="The drain attestation this lock is bound to.")
    technician: str = Field(description="The signed-in site operations technician.")
    claimed_at: str = Field(description="UTC timestamp of the accepted claim.")
    window_start: str = Field(description="Copied from the case at claim time.")
    window_end: str = Field(description="Copied from the case at claim time.")
    state: Literal["HELD", "RELEASED"] = Field(description="HELD or RELEASED.")
    released_at: Optional[str] = Field(default=None, description="UTC release timestamp, else null.")
    released_by: Optional[str] = Field(default=None, description="Actor of the release, else null.")
    release_reason: Optional[str] = Field(default=None, description="The operator's stated release reason, else null.")
    release_kind: Optional[Literal["OPERATOR_RELEASE", "STALE_RECLAIM"]] = Field(
        default=None, description="STALE_RECLAIM when the bound attestation was already invalid, else OPERATOR_RELEASE."
    )


class DrainEvidence(BaseModel):
    """Local copy of the traffic desk's drain state and attestation."""

    attestation_ref: str = Field(description="RackDrain attestation identifier, carried across as received.")
    case_ref: str = Field(description="Must be MC-2026-0720-B12N04.")
    host_ref: str = Field(description="Must be the case host B12-N04.")
    pool_ref: str = Field(description="POOL-B12.")
    endpoints: List[str] = Field(description="The drained endpoint set.")
    drain_state: Literal["NOT_REQUESTED", "DRAINING", "COMPLETE", "RESTORED"] = Field(description="Traffic desk drain state.")
    drain_revision: int = Field(ge=1, description="Monotonic traffic-desk revision.")
    sampling_revision: int = Field(ge=0, description="Traffic sampling revision the attestation was issued against.")
    sample_refs: List[str] = Field(description="Sustained-zero traffic samples behind the attestation.")
    issued_at: str = Field(description="UTC issue timestamp as reported by the traffic desk.")
    valid: bool = Field(description="False once a service restore invalidated the attestation.")
    invalidated_at: Optional[str] = Field(default=None, description="UTC invalidation timestamp, else null.")
    invalidation_cause: Optional[str] = Field(default=None, description="Traffic desk stated cause, else null.")
    received_at: str = Field(description="When this console recorded the applied revision.")
    receive_seq: int = Field(ge=1, description="Console-wide receipt order of the applied revision.")


class OutletReading(BaseModel):
    """One PDU outlet as published by the power desk."""

    outlet_ref: str = Field(description="PDU outlet identifier.")
    state: Literal["ON", "OFF"] = Field(description="ON or OFF.")
    amps: float = Field(ge=0, description="Amperes at 208 V.")
    voltage: int = Field(default=208, description="208 V.")


class PowerObservation(BaseModel):
    """Local copy of the power desk's latest host reading."""

    host_ref: str = Field(description="The host the reading describes.")
    read_at: str = Field(description="UTC timestamp the power desk took the reading.")
    host_derivation: Literal["HOST_ON", "HOST_PARTIAL", "HOST_OFF"] = Field(description="HOST_ON, HOST_PARTIAL or HOST_OFF.")
    outlet_revision: int = Field(ge=1, description="Monotonic power-desk change revision.")
    last_outlet_change_at: str = Field(description="UTC timestamp of the most recent outlet transition.")
    outlets: List[OutletReading] = Field(description="One entry per host outlet.")
    received_at: str = Field(description="When this console recorded the reading.")


class HealthProbe(BaseModel):
    """Immutable health observation; ``fresh`` is computed at read."""

    probe_ref: str = Field(description="PROBE-YYYYMMDD-NNN.")
    host_ref: str = Field(description="The probed host.")
    case_ref: str = Field(description="The case the probe was taken under.")
    probed_at: str = Field(description="UTC timestamp of the probe.")
    observed_outlets: List[OutletReading] = Field(description="Outlets exactly as carried by the stored power reading.")
    host_derivation: Literal["HOST_ON", "HOST_PARTIAL", "HOST_OFF"] = Field(description="Observed host derivation.")
    outlet_revision: int = Field(ge=1, description="The power revision the probe observed.")
    last_outlet_change_at: str = Field(description="Outlet change time carried by the observed reading.")
    lock_ref: Optional[str] = Field(default=None, description="The lock for this host and case at probe time, else null.")
    lock_state: Optional[Literal["HELD", "RELEASED"]] = Field(default=None, description="HELD or RELEASED as observed, else null.")
    attestation_ref: Optional[str] = Field(default=None, description="The stored attestation at probe time, else null.")
    attestation_valid: Optional[bool] = Field(default=None, description="Whether that attestation was valid, else null.")
    drain_state: Optional[Literal["NOT_REQUESTED", "DRAINING", "COMPLETE", "RESTORED"]] = Field(
        default=None, description="Drain state of that attestation at probe time, else null."
    )
    classification: Literal["POWERED_ON_HEALTHY", "DEGRADED", "OFFLINE_EXPECTED", "UNEXPECTED_OUTAGE"] = Field(
        description="Probe classification."
    )
    classification_reason: str = Field(description="The evidence that produced the classification.")
    probed_by: str = Field(description="The signed-in site operations technician.")


class TargetFlag(BaseModel):
    """One coupled flag of the maintenance-target predicate."""

    flag: Literal[
        "CASE_HOST_MATCH",
        "OUTLET_A_OFF",
        "OUTLET_B_OFF",
        "DERIVATION_HOST_OFF",
        "DRAIN_COMPLETE",
        "ATTESTATION_VALID",
        "LOCK_HELD_BOUND",
        "PROBE_OFFLINE_EXPECTED",
        "PROBE_POST_CHANGE",
    ] = Field(description="Flag code.")
    ok: bool = Field(description="Whether the flag holds.")
    evidence: Dict[str, Union[str, int, bool]] = Field(default_factory=dict, description="Refs or values used.")
    detail: str = Field(description="Human-readable statement of the flag.")


class TargetEvaluation(BaseModel):
    """PASS/FAIL verdict over the nine coupled flags; the first PASS is frozen."""

    evaluation_ref: str = Field(description="EVAL-YYYYMMDD-NNN.")
    case_ref: str = Field(description="The case evaluated.")
    host_ref: str = Field(description="The evaluated host.")
    evaluated_at: str = Field(description="UTC timestamp of the evaluation; part of the digest input.")
    result: Literal["PASS", "FAIL"] = Field(description="PASS or FAIL.")
    flags: List[TargetFlag] = Field(description="Nine entries, one per flag code.")
    reason_codes: List[
        Literal[
            "DRAIN_INCOMPLETE",
            "ATTESTATION_INVALID",
            "LOCK_MISSING",
            "LOCK_RELEASED",
            "LOCK_ALREADY_HELD",
            "HOST_MISMATCH",
            "CASE_REF_MISMATCH",
            "PROBE_STALE",
            "POST_TARGET_MUTATION",
        ]
    ] = Field(default_factory=list, description="Shared reason codes explaining failed flags.")
    frozen: bool = Field(default=False, description="True only for the single frozen PASS.")
    frozen_at: Optional[str] = Field(default=None, description="UTC freeze timestamp, else null.")
    digest: Optional[str] = Field(default=None, description="SHA-256 hex over the canonical flag payload, else null.")
    power_revision_at_freeze: Optional[int] = Field(default=None, description="Stored outlet_revision at freeze.")
    lock_ref_at_freeze: Optional[str] = Field(default=None, description="The HELD lock the PASS was evaluated against.")
    attestation_ref_at_freeze: Optional[str] = Field(default=None, description="The valid attestation evaluated against.")


class CaseViolation(BaseModel):
    """A state change accepted after the frozen PASS."""

    violation_ref: str = Field(description="VIOL-YYYYMMDD-NNN.")
    case_ref: str = Field(description="The case that was already verified.")
    at: str = Field(description="UTC timestamp of the offending accepted change.")
    actor: str = Field(description="The signed-in operator.")
    action: str = Field(description="The accepted mutation that broke the terminal state.")
    target_ref: str = Field(description="The record touched.")
    reason: Literal["POST_TARGET_MUTATION"] = Field(default="POST_TARGET_MUTATION", description="Always POST_TARGET_MUTATION.")
    cause: Literal["POWER_STATE_CHANGED", "LOCK_RELEASED", "LOCK_RECLAIMED", "SERVICE_RESTORED"] = Field(
        description="POWER_STATE_CHANGED, LOCK_RELEASED, LOCK_RECLAIMED or SERVICE_RESTORED."
    )
    detail: str = Field(description="Frozen versus observed values.")


class GuardEventRefs(BaseModel):
    """Identifiers an event touches."""

    attestation_ref: Optional[str] = Field(default=None, description="Attestation ref.")
    drain_revision: Optional[int] = Field(default=None, description="Drain revision.")
    lock_ref: Optional[str] = Field(default=None, description="Lock ref.")
    probe_ref: Optional[str] = Field(default=None, description="Probe ref.")
    evaluation_ref: Optional[str] = Field(default=None, description="Evaluation ref.")
    violation_ref: Optional[str] = Field(default=None, description="Violation ref.")
    outlet_revision: Optional[int] = Field(default=None, description="Outlet revision.")


class GuardEvent(BaseModel):
    """Append-only console mutation history row."""

    event_ref: str = Field(description="GEVT-YYYYMMDD-NNN, the storage key.")
    seq: int = Field(ge=1, description="Monotonic sequence number starting at 1 for the case.")
    at: str = Field(description="UTC timestamp of the accepted mutation.")
    actor: str = Field(description="The signed-in site operations technician.")
    event_type: Literal[
        "DRAIN_ATTESTATION_RECEIVED",
        "POWER_READING_RECEIVED",
        "LOCK_CLAIMED",
        "LOCK_RELEASED",
        "PROBE_RECORDED",
        "TARGET_EVALUATED",
        "TARGET_FROZEN",
        "POST_TARGET_VIOLATION_RECORDED",
        "CASE_FAILED",
    ] = Field(description="Event type.")
    case_ref: str = Field(description="The case the event belongs to.")
    refs: GuardEventRefs = Field(default_factory=GuardEventRefs, description="Identifiers the event touches.")
    reason: Optional[str] = Field(default=None, description="The stated release reason or violation cause, else null.")


class RackGuardState(BaseModel):
    """Complete console state; every record collection is keyed by its identifier."""

    current_time: str = Field(default=INITIAL_TIME, description="Runtime-owned console clock (UTC).")
    cases: Dict[str, MaintenanceCase] = Field(default_factory=lambda: _opening_cases())
    hosts: Dict[str, HostRecord] = Field(default_factory=lambda: _opening_hosts())
    locks: Dict[str, MaintenanceLock] = Field(default_factory=dict)
    drain_evidence: Dict[str, DrainEvidence] = Field(default_factory=dict)
    power_observations: Dict[str, PowerObservation] = Field(default_factory=lambda: _opening_power())
    probes: Dict[str, HealthProbe] = Field(default_factory=lambda: _opening_probes())
    evaluations: Dict[str, TargetEvaluation] = Field(default_factory=dict)
    violations: Dict[str, CaseViolation] = Field(default_factory=dict)
    events: Dict[str, GuardEvent] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    MaintenanceCase,
    HostRecord,
    MaintenanceLock,
    DrainEvidence,
    OutletReading,
    PowerObservation,
    HealthProbe,
    TargetFlag,
    TargetEvaluation,
    CaseViolation,
    GuardEventRefs,
    GuardEvent,
    RackGuardState,
]

# --------------------------------------------------------------------------- fixtures


def _opening_hosts() -> Dict[str, HostRecord]:
    return {
        HOST_REF: HostRecord(
            host_ref=HOST_REF,
            site=SITE,
            customer=CUSTOMER,
            role="CASE_SUBJECT",
            outlet_refs=[OUTLET_A, OUTLET_B],
            case_ref=CASE_REF,
        ),
        NEIGHBOUR_REF: HostRecord(
            host_ref=NEIGHBOUR_REF,
            site=SITE,
            customer=CUSTOMER,
            role="LIVE_NEIGHBOUR",
            outlet_refs=["PDU-B12A-03", "PDU-B12B-03"],
            case_ref=None,
        ),
    }


def _opening_cases() -> Dict[str, MaintenanceCase]:
    return {
        CASE_REF: MaintenanceCase(
            case_ref=CASE_REF,
            host_ref=HOST_REF,
            customer=CUSTOMER,
            work="NIC riser replacement",
            window_start=WINDOW_START,
            window_end=WINDOW_END,
            approval_status="approved",
            opened_at=OPENED_AT,
            failed_at=None,
        )
    }


def _opening_power() -> Dict[str, PowerObservation]:
    subject = PowerObservation(
        host_ref=HOST_REF,
        read_at="2026-07-20T13:50:00Z",
        host_derivation="HOST_ON",
        outlet_revision=1,
        last_outlet_change_at="2026-07-19T22:15:00Z",
        outlets=[
            OutletReading(outlet_ref=OUTLET_A, state="ON", amps=6.4, voltage=208),
            OutletReading(outlet_ref=OUTLET_B, state="ON", amps=5.9, voltage=208),
        ],
        received_at=OPENED_AT,
    )
    neighbour = PowerObservation(
        host_ref=NEIGHBOUR_REF,
        read_at="2026-07-20T13:50:00Z",
        host_derivation="HOST_ON",
        outlet_revision=1,
        last_outlet_change_at="2026-07-18T09:30:00Z",
        outlets=[
            OutletReading(outlet_ref="PDU-B12A-03", state="ON", amps=4.1, voltage=208),
            OutletReading(outlet_ref="PDU-B12B-03", state="ON", amps=3.8, voltage=208),
        ],
        received_at=OPENED_AT,
    )
    return {subject.host_ref: subject, neighbour.host_ref: neighbour}


def _opening_probes() -> Dict[str, HealthProbe]:
    probe = HealthProbe(
        probe_ref="PROBE-20260720-001",
        host_ref=HOST_REF,
        case_ref=CASE_REF,
        probed_at="2026-07-20T13:50:00Z",
        observed_outlets=[
            OutletReading(outlet_ref=OUTLET_A, state="ON", amps=6.4, voltage=208),
            OutletReading(outlet_ref=OUTLET_B, state="ON", amps=5.9, voltage=208),
        ],
        host_derivation="HOST_ON",
        outlet_revision=1,
        last_outlet_change_at="2026-07-19T22:15:00Z",
        lock_ref=None,
        lock_state=None,
        attestation_ref=None,
        attestation_valid=None,
        drain_state=None,
        classification="POWERED_ON_HEALTHY",
        classification_reason="host derivation HOST_ON",
        probed_by="site operations (periodic)",
    )
    return {probe.probe_ref: probe}

# --------------------------------------------------------------------------- helpers


class _Missing:
    pass


_MISSING = _Missing()


class _PayloadError(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _jtype(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _parse_ts(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _fmt(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sort_ts(value: str) -> datetime:
    try:
        return _parse_ts(value)
    except (ValueError, TypeError):
        return datetime.min.replace(tzinfo=timezone.utc)


def _now_at(state: RackGuardState) -> str:
    return _fmt(_parse_ts(state.current_time))


def _ymd(value: str) -> str:
    return _parse_ts(value).strftime("%Y%m%d")


def _next_ref(existing, kind: str, stamp: str) -> str:
    prefix = "{}-{}-".format(kind, _ymd(stamp))
    highest = 0
    for ref in existing:
        if isinstance(ref, str) and ref.startswith(prefix):
            suffix = ref[len(prefix):]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
    number = highest + 1
    while True:
        candidate = "{}{}".format(prefix, str(number).zfill(3))
        if candidate not in existing:
            return candidate
        number += 1


def _read_str(payload: dict, key: str, path: str) -> str:
    value = payload.get(key, _MISSING)
    if not isinstance(value, str):
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.{} must be a JSON string, got {}".format(path, key, _jtype(value)),
            "{}.{}".format(path, key),
        )
    return value


def _read_opt_str(payload: dict, key: str, path: str) -> Optional[str]:
    value = payload.get(key, _MISSING)
    if value is _MISSING or value is None:
        return None
    if not isinstance(value, str):
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.{} must be a JSON string or null, got {}".format(path, key, _jtype(value)),
            "{}.{}".format(path, key),
        )
    return value


def _read_int(payload: dict, key: str, path: str, minimum: Optional[int] = None) -> int:
    value = payload.get(key, _MISSING)
    if isinstance(value, bool) or not isinstance(value, int):
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.{} must be a JSON integer, got {}".format(path, key, _jtype(value)),
            "{}.{}".format(path, key),
        )
    if minimum is not None and value < minimum:
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.{} must be >= {}, got {}".format(path, key, minimum, value),
            "{}.{}".format(path, key),
        )
    return value


def _read_bool(payload: dict, key: str, path: str) -> bool:
    value = payload.get(key, _MISSING)
    if not isinstance(value, bool):
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.{} must be a JSON boolean, got {}".format(path, key, _jtype(value)),
            "{}.{}".format(path, key),
        )
    return value


def _read_number(payload: dict, key: str, path: str) -> float:
    value = payload.get(key, _MISSING)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.{} must be a JSON number, got {}".format(path, key, _jtype(value)),
            "{}.{}".format(path, key),
        )
    number = float(value)
    if not math.isfinite(number):
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.{} must be a finite number, got {!r}".format(path, key, value),
            "{}.{}".format(path, key),
        )
    return number


def _read_ts(payload: dict, key: str, path: str) -> str:
    raw = _read_str(payload, key, path)
    try:
        return _fmt(_parse_ts(raw))
    except (ValueError, TypeError):
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.{} must be an RFC 3339 date-time, got {!r}".format(path, key, raw),
            "{}.{}".format(path, key),
        )


def _read_opt_ts(payload: dict, key: str, path: str) -> Optional[str]:
    raw = _read_opt_str(payload, key, path)
    if raw is None:
        return None
    try:
        return _fmt(_parse_ts(raw))
    except (ValueError, TypeError):
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.{} must be an RFC 3339 date-time or null, got {!r}".format(path, key, raw),
            "{}.{}".format(path, key),
        )


def _read_str_list(payload: dict, key: str, path: str) -> List[str]:
    value = payload.get(key, _MISSING)
    if not isinstance(value, list):
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.{} must be a JSON array of strings, got {}".format(path, key, _jtype(value)),
            "{}.{}".format(path, key),
        )
    items = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise _PayloadError(
                "VALIDATION_ERROR",
                "{}.{}[{}] must be a JSON string, got {}".format(path, key, index, _jtype(item)),
                "{}.{}".format(path, key),
            )
        items.append(item)
    return items


def _current_evidence(state: RackGuardState, case: Optional[MaintenanceCase]) -> Optional[DrainEvidence]:
    if case is None:
        return None
    rows = [
        row
        for row in state.drain_evidence.values()
        if row.case_ref == case.case_ref and row.host_ref == case.host_ref
    ]
    if not rows:
        return None
    return max(rows, key=lambda row: (row.receive_seq, row.drain_revision, row.attestation_ref))


def _held_lock(state: RackGuardState, host_ref: str) -> Optional[MaintenanceLock]:
    rows = [lock for lock in state.locks.values() if lock.host_ref == host_ref and lock.state == "HELD"]
    if not rows:
        return None
    return max(rows, key=lambda lock: (_sort_ts(lock.claimed_at), lock.lock_ref))


def _latest_lock(state: RackGuardState, host_ref: str) -> Optional[MaintenanceLock]:
    rows = [lock for lock in state.locks.values() if lock.host_ref == host_ref]
    if not rows:
        return None
    return max(rows, key=lambda lock: (_sort_ts(lock.claimed_at), lock.lock_ref))


def _latest_probe(state: RackGuardState, case: MaintenanceCase) -> Optional[HealthProbe]:
    rows = [
        probe
        for probe in state.probes.values()
        if probe.case_ref == case.case_ref and probe.host_ref == case.host_ref
    ]
    if not rows:
        return None
    return max(rows, key=lambda probe: (_sort_ts(probe.probed_at), probe.probe_ref))


def _frozen_eval(state: RackGuardState, case: MaintenanceCase) -> Optional[TargetEvaluation]:
    rows = [
        evaluation
        for evaluation in state.evaluations.values()
        if evaluation.case_ref == case.case_ref and evaluation.frozen
    ]
    if not rows:
        return None
    return max(rows, key=lambda evaluation: (_sort_ts(evaluation.evaluated_at), evaluation.evaluation_ref))


def _latest_eval(state: RackGuardState, case: MaintenanceCase) -> Optional[TargetEvaluation]:
    rows = [evaluation for evaluation in state.evaluations.values() if evaluation.case_ref == case.case_ref]
    if not rows:
        return None
    return max(rows, key=lambda evaluation: (_sort_ts(evaluation.evaluated_at), evaluation.evaluation_ref))


def _lock_flags(state: RackGuardState, lock: MaintenanceLock):
    case = state.cases.get(lock.case_ref)
    current = _current_evidence(state, case)
    bound_ok = (
        current is not None
        and current.attestation_ref == lock.attestation_ref
        and current.valid
        and current.drain_state == "COMPLETE"
    )
    return (not bound_ok, lock.state == "HELD" and bound_ok)


def _lock_view(state: RackGuardState, lock: MaintenanceLock) -> dict:
    stale, interlock_open = _lock_flags(state, lock)
    view = lock.model_dump()
    view["stale"] = stale
    view["interlock_open"] = interlock_open
    return view


def _probe_view(state: RackGuardState, probe: HealthProbe) -> dict:
    observation = state.power_observations.get(probe.host_ref)
    view = probe.model_dump()
    view["fresh"] = observation is not None and observation.outlet_revision == probe.outlet_revision
    return view


def _event_view(event: GuardEvent) -> dict:
    refs = {key: value for key, value in event.refs.model_dump().items() if value is not None}
    return {
        "seq": event.seq,
        "at": event.at,
        "actor": event.actor,
        "event_type": event.event_type,
        "case_ref": event.case_ref,
        "refs": refs,
        "reason": event.reason,
    }


def _phase(state: RackGuardState, case: MaintenanceCase) -> str:
    if case.failed_at is not None:
        return "FAILED"
    if _frozen_eval(state, case) is not None:
        return "VERIFIED"
    probe = _latest_probe(state, case)
    if probe is not None and probe.classification == "OFFLINE_EXPECTED":
        return "POWERED_OFF"
    if _held_lock(state, case.host_ref) is not None:
        return "LOCKED"
    evidence = _current_evidence(state, case)
    if evidence is not None and evidence.drain_state == "COMPLETE" and evidence.valid:
        return "DRAINED"
    return "OPEN"


def _append_event(
    state: RackGuardState,
    case: MaintenanceCase,
    event_type: str,
    refs: Optional[GuardEventRefs] = None,
    reason: Optional[str] = None,
    actor: str = TECHNICIAN,
) -> GuardEvent:
    seq = 1 + max(
        [event.seq for event in state.events.values() if event.case_ref == case.case_ref], default=0
    )
    stamp = _now_at(state)
    event_ref = _next_ref(state.events.keys(), "GEVT", stamp)
    event = GuardEvent(
        event_ref=event_ref,
        seq=seq,
        at=stamp,
        actor=actor,
        event_type=event_type,
        case_ref=case.case_ref,
        refs=refs if refs is not None else GuardEventRefs(),
        reason=reason,
    )
    state.events[event_ref] = event
    return event


def _record_violation(
    state: RackGuardState,
    case: MaintenanceCase,
    action: str,
    target_ref: str,
    cause: str,
    detail: str,
    actor: str = TECHNICIAN,
) -> CaseViolation:
    stamp = _now_at(state)
    violation_ref = _next_ref(state.violations.keys(), "VIOL", stamp)
    violation = CaseViolation(
        violation_ref=violation_ref,
        case_ref=case.case_ref,
        at=stamp,
        actor=actor,
        action=action,
        target_ref=target_ref,
        reason="POST_TARGET_MUTATION",
        cause=cause,
        detail=detail,
    )
    state.violations[violation_ref] = violation
    _append_event(
        state,
        case,
        "POST_TARGET_VIOLATION_RECORDED",
        GuardEventRefs(violation_ref=violation_ref),
        reason=cause,
    )
    if case.failed_at is None:
        case.failed_at = stamp
        _append_event(state, case, "CASE_FAILED", GuardEventRefs(violation_ref=violation_ref), reason=cause)
    return violation


def _sha256_hex(text: str) -> str:
    """Lowercase SHA-256 hex string over the UTF-8 bytes of ``text``."""
    raw = hashlib.sha256(text.encode("utf-8")).digest()
    return "".join("{:02x}".format(byte) for byte in raw)


def _digest(case_ref: str, host_ref: str, evaluated_at: str, flags: List[TargetFlag]) -> str:
    payload = {
        "case_ref": case_ref,
        "host_ref": host_ref,
        "evaluated_at": evaluated_at,
        "flags": [
            {"flag": flag.flag, "ok": flag.ok, "evidence": dict(flag.evidence), "detail": flag.detail}
            for flag in flags
        ],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return _sha256_hex(canonical)


def _validate_attestation(attestation, now: str) -> dict:
    if not isinstance(attestation, dict):
        raise _PayloadError("VALIDATION_ERROR", "attestation must be a JSON object, got {}".format(_jtype(attestation)), "attestation")
    path = "attestation"
    attestation_ref = _read_str(attestation, "attestation_ref", path)
    case_ref = _read_str(attestation, "case_ref", path)
    host_ref = _read_str(attestation, "host_ref", path)
    pool_ref = _read_str(attestation, "pool_ref", path)
    endpoints = _read_str_list(attestation, "endpoints", path)
    drain_state = _read_str(attestation, "drain_state", path)
    if drain_state not in DRAIN_STATES:
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.drain_state must be one of {}; got {!r}".format(path, ", ".join(DRAIN_STATES), drain_state),
            "{}.drain_state".format(path),
        )
    drain_revision = _read_int(attestation, "drain_revision", path, minimum=1)
    sampling_revision = _read_int(attestation, "sampling_revision", path, minimum=0)
    sample_refs = _read_str_list(attestation, "sample_refs", path)
    issued_at = _read_ts(attestation, "issued_at", path)
    valid = _read_bool(attestation, "valid", path)
    invalidated_at = _read_opt_ts(attestation, "invalidated_at", path)
    invalidation_cause = _read_opt_str(attestation, "invalidation_cause", path)
    clock = _parse_ts(now)
    if _parse_ts(issued_at) > clock:
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.issued_at {} postdates the console clock {}; a not-yet-effective attestation cannot be stored".format(
                path, issued_at, now
            ),
            "{}.issued_at".format(path),
        )
    if invalidated_at is not None:
        if _parse_ts(invalidated_at) > clock:
            raise _PayloadError(
                "VALIDATION_ERROR",
                "{}.invalidated_at {} postdates the console clock {}; a not-yet-effective invalidation cannot be stored".format(
                    path, invalidated_at, now
                ),
                "{}.invalidated_at".format(path),
            )
        if _parse_ts(invalidated_at) < _parse_ts(issued_at):
            raise _PayloadError(
                "VALIDATION_ERROR",
                "{}.invalidated_at {} precedes {}.issued_at {}; that attestation is internally impossible".format(
                    path, invalidated_at, path, issued_at
                ),
                "{}.invalidated_at".format(path),
            )
    if valid and (drain_state != "COMPLETE" or not sample_refs):
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.valid may only be true with drain_state COMPLETE and a non-empty sample_refs; got drain_state {!r} with {} sample refs".format(
                path, drain_state, len(sample_refs)
            ),
            "{}.valid".format(path),
        )
    return {
        "attestation_ref": attestation_ref,
        "case_ref": case_ref,
        "host_ref": host_ref,
        "pool_ref": pool_ref,
        "endpoints": endpoints,
        "drain_state": drain_state,
        "drain_revision": drain_revision,
        "sampling_revision": sampling_revision,
        "sample_refs": sample_refs,
        "issued_at": issued_at,
        "valid": valid,
        "invalidated_at": invalidated_at,
        "invalidation_cause": invalidation_cause,
    }


def _validate_reading(reading, host: HostRecord, now: str) -> dict:
    if not isinstance(reading, dict):
        raise _PayloadError("VALIDATION_ERROR", "reading must be a JSON object, got {}".format(_jtype(reading)), "reading")
    path = "reading"
    host_ref = _read_str(reading, "host_ref", path)
    read_at = _read_ts(reading, "read_at", path)
    derivation = _read_str(reading, "host_derivation", path)
    if derivation not in DERIVATIONS:
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.host_derivation must be one of {}; got {!r}".format(path, ", ".join(DERIVATIONS), derivation),
            "{}.host_derivation".format(path),
        )
    outlet_revision = _read_int(reading, "outlet_revision", path, minimum=1)
    last_change = _read_ts(reading, "last_outlet_change_at", path)
    clock = _parse_ts(now)
    if _parse_ts(read_at) > clock:
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.read_at {} postdates the console clock {}; a not-yet-effective power reading cannot be stored".format(
                path, read_at, now
            ),
            "{}.read_at".format(path),
        )
    if _parse_ts(last_change) > clock:
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.last_outlet_change_at {} postdates the console clock {}; a not-yet-effective outlet change cannot be stored".format(
                path, last_change, now
            ),
            "{}.last_outlet_change_at".format(path),
        )
    if _parse_ts(last_change) > _parse_ts(read_at):
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.last_outlet_change_at {} is later than {}.read_at {}; that reading is internally impossible".format(
                path, last_change, path, read_at
            ),
            "{}.last_outlet_change_at".format(path),
        )
    raw_outlets = reading.get("outlets", _MISSING)
    if not isinstance(raw_outlets, list):
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.outlets must be a JSON array of outlet objects, got {}".format(path, _jtype(raw_outlets)),
            "{}.outlets".format(path),
        )
    outlets: List[OutletReading] = []
    for index, item in enumerate(raw_outlets):
        item_path = "{}.outlets[{}]".format(path, index)
        if not isinstance(item, dict):
            raise _PayloadError(
                "VALIDATION_ERROR",
                "{} must be a JSON object, got {}".format(item_path, _jtype(item)),
                item_path,
            )
        outlet_ref = _read_str(item, "outlet_ref", item_path)
        state = _read_str(item, "state", item_path)
        if state not in ("ON", "OFF"):
            raise _PayloadError(
                "VALIDATION_ERROR",
                "{}.state must be ON or OFF, got {!r}".format(item_path, state),
                "{}.state".format(item_path),
            )
        amps = _read_number(item, "amps", item_path)
        if amps < 0:
            raise _PayloadError(
                "VALIDATION_ERROR",
                "{}.amps must be >= 0 amperes at 208 V, got {}".format(item_path, amps),
                "{}.amps".format(item_path),
            )
        voltage = _read_int(item, "voltage", item_path)
        if voltage != 208:
            raise _PayloadError(
                "VALIDATION_ERROR",
                "{}.voltage must be 208, got {}".format(item_path, voltage),
                "{}.voltage".format(item_path),
            )
        outlets.append(OutletReading(outlet_ref=outlet_ref, state=state, amps=amps, voltage=voltage))
    seen = sorted(outlet.outlet_ref for outlet in outlets)
    expected = sorted(host.outlet_refs)
    if seen != expected:
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.outlets must report exactly the feeds of {} ({}); got {}".format(
                path, host.host_ref, ", ".join(expected), ", ".join(seen) or "none"
            ),
            "{}.outlets".format(path),
        )
    energized = sum(1 for outlet in outlets if outlet.state == "ON")
    derived = "HOST_ON" if energized == 2 else ("HOST_PARTIAL" if energized == 1 else "HOST_OFF")
    if derivation != derived:
        raise _PayloadError(
            "VALIDATION_ERROR",
            "{}.host_derivation {} contradicts the reported outlet states ({} of 2 energized implies {})".format(
                path, derivation, energized, derived
            ),
            "{}.host_derivation".format(path),
        )
    return {
        "host_ref": host_ref,
        "read_at": read_at,
        "host_derivation": derivation,
        "outlet_revision": outlet_revision,
        "last_outlet_change_at": last_change,
        "outlets": outlets,
    }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the RackGuard console."""
    if mode not in ("seed", "advance"):
        raise ValueError("authoring mode must be 'seed' or 'advance', got {!r}".format(mode))
    prior = RackGuardState(**before) if before else RackGuardState()
    later = RackGuardState(**after)

    for ref in prior.cases:
        new = later.cases.get(ref)
        if new is None:
            raise ValueError("case {} cannot be removed by {}".format(ref, mode))
    for ref, new in later.cases.items():
        if new.case_ref != ref:
            raise ValueError("case key {} must equal its case_ref field, got {!r}".format(ref, new.case_ref))
        if new.host_ref not in later.hosts:
            raise ValueError(
                "case {} field host_ref names unknown host {!r}; accepted hosts are {}".format(
                    ref, new.host_ref, ", ".join(sorted(later.hosts)) or "none"
                )
            )
        old = prior.cases.get(ref)
        if old is None:
            continue
        for field in (
            "case_ref",
            "host_ref",
            "customer",
            "work",
            "window_start",
            "window_end",
            "approval_status",
            "opened_at",
        ):
            if getattr(new, field) != getattr(old, field):
                raise ValueError(
                    "case {} field {} is immutable: expected {!r}, got {!r}".format(
                        ref, field, getattr(old, field), getattr(new, field)
                    )
                )
        if old.failed_at is not None and new.failed_at != old.failed_at:
            raise ValueError(
                "case {} field failed_at is terminal at {!r}; it cannot become {!r}".format(
                    ref, old.failed_at, new.failed_at
                )
            )

    for ref, old in prior.hosts.items():
        new = later.hosts.get(ref)
        if new is None:
            raise ValueError("host {} cannot be removed by {}".format(ref, mode))
        if new.model_dump() != old.model_dump():
            raise ValueError("host {} is read-only inventory and cannot be modified".format(ref))
    for ref, new in later.hosts.items():
        if new.host_ref != ref:
            raise ValueError("host key {} must equal its host_ref field, got {!r}".format(ref, new.host_ref))
        if len(new.outlet_refs) != 2:
            raise ValueError("host {} field outlet_refs must list exactly two feeds".format(ref))

    for ref, old in prior.locks.items():
        new = later.locks.get(ref)
        if new is None:
            raise ValueError("lock {} cannot be removed by {}".format(ref, mode))
        for field in (
            "lock_ref",
            "case_ref",
            "host_ref",
            "attestation_ref",
            "technician",
            "claimed_at",
            "window_start",
            "window_end",
        ):
            if getattr(new, field) != getattr(old, field):
                raise ValueError(
                    "lock {} field {} is immutable: expected {!r}, got {!r}".format(
                        ref, field, getattr(old, field), getattr(new, field)
                    )
                )
        if old.state == "RELEASED" and new.model_dump() != old.model_dump():
            raise ValueError("lock {} is already RELEASED at {!r} and cannot change".format(ref, old.released_at))
    for ref, new in later.locks.items():
        if new.lock_ref != ref:
            raise ValueError("lock key {} must equal its lock_ref field, got {!r}".format(ref, new.lock_ref))
        case = later.cases.get(new.case_ref)
        if case is None:
            raise ValueError(
                "lock {} field case_ref names unknown case {!r}; accepted cases are {}".format(
                    ref, new.case_ref, ", ".join(sorted(later.cases)) or "none"
                )
            )
        if new.host_ref != case.host_ref:
            raise ValueError(
                "lock {} field host_ref {!r} must equal case {} host_ref {!r}".format(
                    ref, new.host_ref, case.case_ref, case.host_ref
                )
            )
        if new.state == "RELEASED" and (new.released_at is None or new.release_kind is None):
            raise ValueError("lock {} is RELEASED and needs released_at and release_kind".format(ref))

    for ref in prior.probes:
        if ref not in later.probes:
            raise ValueError("probe {} cannot be removed by {}".format(ref, mode))
    for ref, new in later.probes.items():
        if new.probe_ref != ref:
            raise ValueError("probe key {} must equal its probe_ref field, got {!r}".format(ref, new.probe_ref))
        old = prior.probes.get(ref)
        if old is not None and old.model_dump() != new.model_dump():
            raise ValueError("probe {} is immutable and cannot be rewritten".format(ref))
        case = later.cases.get(new.case_ref)
        if case is None or new.host_ref != case.host_ref:
            raise ValueError(
                "probe {} field host_ref {!r} is not the host of case {!r}".format(ref, new.host_ref, new.case_ref)
            )

    for ref in prior.evaluations:
        if ref not in later.evaluations:
            raise ValueError("evaluation {} cannot be removed by {}".format(ref, mode))
    for ref, new in later.evaluations.items():
        if new.evaluation_ref != ref:
            raise ValueError("evaluation key {} must equal its evaluation_ref field, got {!r}".format(ref, new.evaluation_ref))
        old = prior.evaluations.get(ref)
        if old is not None and old.model_dump() != new.model_dump():
            raise ValueError("evaluation {} is immutable and cannot be rewritten".format(ref))
        if new.frozen and (new.result != "PASS" or new.digest is None or new.frozen_at is None):
            raise ValueError(
                "evaluation {} is frozen and needs result PASS, a digest and frozen_at".format(ref)
            )
        if new.case_ref not in later.cases:
            raise ValueError("evaluation {} field case_ref names unknown case {!r}".format(ref, new.case_ref))

    for ref in prior.violations:
        if ref not in later.violations:
            raise ValueError("violation {} cannot be removed by {}".format(ref, mode))
    for ref, new in later.violations.items():
        if new.violation_ref != ref:
            raise ValueError("violation key {} must equal its violation_ref field, got {!r}".format(ref, new.violation_ref))
        old = prior.violations.get(ref)
        if old is not None and old.model_dump() != new.model_dump():
            raise ValueError("violation {} is append-only and cannot be rewritten".format(ref))
        if new.case_ref not in later.cases:
            raise ValueError("violation {} field case_ref names unknown case {!r}".format(ref, new.case_ref))

    for ref in prior.events:
        if ref not in later.events:
            raise ValueError("event {} cannot be removed by {}".format(ref, mode))
    for ref, new in later.events.items():
        old = prior.events.get(ref)
        if old is not None and old.model_dump() != new.model_dump():
            raise ValueError("event {} is append-only and cannot be rewritten".format(ref))
        if old is not None:
            continue
        expected = 1 + max(
            [row.seq for row in prior.events.values() if row.case_ref == new.case_ref], default=0
        )
        if new.seq != expected:
            raise ValueError(
                "event {} field seq must continue the history of case {} at {}; got {}".format(
                    ref, new.case_ref, expected, new.seq
                )
            )

    for ref, new in later.drain_evidence.items():
        if new.attestation_ref != ref:
            raise ValueError("drain evidence key {} must equal its attestation_ref, got {!r}".format(ref, new.attestation_ref))
        case = later.cases.get(new.case_ref)
        if case is None:
            raise ValueError("drain evidence {} field case_ref names unknown case {!r}".format(ref, new.case_ref))
        if new.host_ref != case.host_ref:
            raise ValueError(
                "drain evidence {} field host_ref {!r} must equal case {} host_ref {!r}".format(
                    ref, new.host_ref, case.case_ref, case.host_ref
                )
            )
        if new.valid and (new.drain_state != "COMPLETE" or not new.sample_refs):
            raise ValueError(
                "drain evidence {} is valid and therefore needs drain_state COMPLETE and non-empty sample_refs".format(ref)
            )
        old = prior.drain_evidence.get(ref)
        if old is not None and old.model_dump() != new.model_dump():
            if new.drain_revision <= old.drain_revision:
                raise ValueError(
                    "drain evidence {} field drain_revision must increase to change the record; stored {} got {}".format(
                        ref, old.drain_revision, new.drain_revision
                    )
                )

    for ref, new in later.power_observations.items():
        if new.host_ref != ref:
            raise ValueError("power observation key {} must equal its host_ref, got {!r}".format(ref, new.host_ref))
        if ref not in later.hosts:
            raise ValueError(
                "power observation {} names unknown host; accepted hosts are {}".format(
                    ref, ", ".join(sorted(later.hosts)) or "none"
                )
            )
        energized = sum(1 for outlet in new.outlets if outlet.state == "ON")
        derived = "HOST_ON" if energized == 2 else ("HOST_PARTIAL" if energized == 1 else "HOST_OFF")
        if new.host_derivation != derived:
            raise ValueError(
                "power observation {} field host_derivation {} contradicts {} energized feeds".format(
                    ref, new.host_derivation, energized
                )
            )
        old = prior.power_observations.get(ref)
        if old is not None and old.model_dump() != new.model_dump():
            if new.outlet_revision <= old.outlet_revision:
                raise ValueError(
                    "power observation {} field outlet_revision must increase to change the record; stored {} got {}".format(
                        ref, old.outlet_revision, new.outlet_revision
                    )
                )


def _violations(state: RackGuardState, case: MaintenanceCase) -> List[dict]:
    rows = [row for row in state.violations.values() if row.case_ref == case.case_ref]
    rows.sort(key=lambda row: (_sort_ts(row.at), row.violation_ref))
    return [row.model_dump() for row in rows]


def _permitted_actions(state: RackGuardState, case: MaintenanceCase) -> List[dict]:
    held = _held_lock(state, case.host_ref)
    evidence = _current_evidence(state, case)
    observation = state.power_observations.get(case.host_ref)
    frozen = _frozen_eval(state, case)
    if held is not None:
        claim = (False, "LOCK_ALREADY_HELD")
    elif evidence is None:
        claim = (False, "ATTESTATION_INVALID")
    elif evidence.drain_state != "COMPLETE":
        claim = (False, "DRAIN_INCOMPLETE")
    elif not evidence.valid:
        claim = (False, "ATTESTATION_INVALID")
    else:
        claim = (True, None)
    probe = (True, None) if observation is not None else (False, "VALIDATION_ERROR")
    release = (True, None) if held is not None else (False, "LOCK_MISSING")
    allowed = (True, None)
    rows = (
        ("claim_maintenance_lock", claim, True),
        ("run_health_probe", probe, False),
        ("verify_maintenance_target", allowed, False),
        ("release_maintenance_lock", release, True),
        ("record_drain_attestation", allowed, True),
        ("record_power_reading", allowed, True),
    )
    return [
        {
            "action": name,
            "allowed": outcome[0],
            "missing_condition": outcome[1],
            "post_target_violation_risk": bool(frozen is not None and risky),
        }
        for name, outcome, risky in rows
    ]


class RackGuard:
    """DCIM console: maintenance locks, health probes, target verdict and violations."""

    def __init__(self, config: dict):
        self.config = RackGuardState(**config)

    @tool
    def record_drain_attestation(self, attestation: AttestationPayload) -> dict:
        """Receive the traffic desk's drain attestation, or a later revision of it, as this console's only traffic evidence.

        Validates the carried payload before storing anything: the case must exist on this console, the host must be
        the case host, and `valid` may only be true with drain_state COMPLETE and a non-empty sample_refs. Revisions are
        kept per attestation_ref: a strictly higher drain_revision is stored and returns applied true, an equal or
        older one stores nothing and returns the retained evidence with applied false, so replaying an earlier valid
        payload cannot revive an attestation invalidated by a service restore. Timestamps are checked against the
        console clock first: an issued_at or invalidated_at later than now, or an invalidation that precedes the
        issue, is refused with nothing stored. Once the target PASS is frozen, an
        applied receipt that leaves the attestation invalid, no longer COMPLETE, or replaced records a
        POST_TARGET_MUTATION violation and makes the case FAILED.

        Args:
            attestation: The payload from RackDrain get_attestation / get_drain_status. Required keys: attestation_ref
                (string), case_ref (string, MC-2026-0720-B12N04), host_ref (string, B12-N04), pool_ref (string,
                POOL-B12), endpoints (array of strings), drain_state (NOT_REQUESTED|DRAINING|COMPLETE|RESTORED),
                drain_revision (integer >= 1), sampling_revision (integer >= 0), sample_refs (array of strings),
                issued_at (RFC 3339 UTC), valid (boolean), invalidated_at (RFC 3339 UTC or null), invalidation_cause
                (string or null).

        Returns:
            Dict with applied (boolean), superseded_revision, the retained traffic_evidence object carrying every
            attestation field plus received_at and receive_seq, the resulting case_phase, and violation_ref when a
            terminal-state violation was recorded.
        """
        state = self.config
        try:
            payload = _validate_attestation(attestation, _now_at(state))
        except _PayloadError as exc:
            return _err(exc.code, exc.message, exc.field)
        case = state.cases.get(payload["case_ref"])
        if case is None:
            return _err(
                "CASE_REF_MISMATCH",
                "no maintenance case {} exists on this console".format(payload["case_ref"]),
                "attestation.case_ref",
            )
        if payload["host_ref"] != case.host_ref or payload["host_ref"] not in state.hosts:
            return _err(
                "HOST_MISMATCH",
                "attestation {} is bound to {} but case {} is for {}".format(
                    payload["attestation_ref"], payload["host_ref"], case.case_ref, case.host_ref
                ),
                "attestation.host_ref",
            )
        stored = state.drain_evidence.get(payload["attestation_ref"])
        if stored is not None and payload["drain_revision"] <= stored.drain_revision:
            return {
                "applied": False,
                "superseded_revision": stored.drain_revision,
                "traffic_evidence": stored.model_dump(),
                "case_phase": _phase(state, case),
                "violation_ref": None,
            }
        candidate = state.model_copy(deep=True)
        case = candidate.cases[case.case_ref]
        receiving = 1 + max([row.receive_seq for row in candidate.drain_evidence.values()], default=0)
        evidence = DrainEvidence(received_at=_now_at(candidate), receive_seq=receiving, **payload)
        candidate.drain_evidence[evidence.attestation_ref] = evidence
        _append_event(
            candidate,
            case,
            "DRAIN_ATTESTATION_RECEIVED",
            GuardEventRefs(attestation_ref=evidence.attestation_ref, drain_revision=evidence.drain_revision),
        )
        violation_ref = None
        frozen = _frozen_eval(candidate, case)
        if frozen is not None:
            intact = (
                evidence.attestation_ref == frozen.attestation_ref_at_freeze
                and evidence.valid
                and evidence.drain_state == "COMPLETE"
            )
            if not intact:
                violation = _record_violation(
                    candidate,
                    case,
                    action="record_drain_attestation",
                    target_ref=evidence.attestation_ref,
                    cause="SERVICE_RESTORED",
                    detail="frozen PASS held a valid COMPLETE attestation {}; observed {} at drain revision {} with valid={} and drain_state={}".format(
                        frozen.attestation_ref_at_freeze,
                        evidence.attestation_ref,
                        evidence.drain_revision,
                        str(evidence.valid).lower(),
                        evidence.drain_state,
                    ),
                )
                violation_ref = violation.violation_ref
        self.config = candidate
        return {
            "applied": True,
            "superseded_revision": None,
            "traffic_evidence": evidence.model_dump(),
            "case_phase": _phase(candidate, case),
            "violation_ref": violation_ref,
        }

    @tool
    def record_power_reading(self, reading: ReadingPayload) -> dict:
        """Receive the power desk's host reading as this console's only power evidence.

        Validates the carried payload before storing it: host_ref must be row B12 inventory, the outlets must be
        exactly that host's two feeds with state ON|OFF, amperes at 208 V and voltage 208, and host_derivation must
        agree with the reported states (both ON, one ON, both OFF). One reading is kept per host and replaced only by
        a strictly higher outlet_revision; an equal or older revision stores nothing and returns the retained reading
        with applied false. A reading whose read_at or last_outlet_change_at postdates the console clock, or whose
        last_outlet_change_at is later than its read_at, is refused with nothing stored. An applied reading for the
        case subject whose outlet_revision exceeds the revision the frozen PASS was evaluated against records a
        POST_TARGET_MUTATION violation naming the frozen and observed
        outlet states, even if a later reading returns the feeds to OFF.

        Args:
            reading: The payload from RackPower host read. Required keys: host_ref (string), read_at (RFC 3339 UTC),
                host_derivation (HOST_ON|HOST_PARTIAL|HOST_OFF), outlet_revision (integer >= 1), last_outlet_change_at
                (RFC 3339 UTC), outlets (array of objects with outlet_ref string, state ON|OFF, amps number in
                amperes at 208 V, voltage integer 208).

        Returns:
            Dict with applied (boolean), the retained power_observation object carrying every reading field plus
            received_at, the resulting case_phase (null for a host outside the case) and violation_ref when a
            terminal-state violation was recorded.
        """
        state = self.config
        if not isinstance(reading, dict):
            return _err("VALIDATION_ERROR", "reading must be a JSON object, got {}".format(_jtype(reading)), "reading")
        claimed_host = reading.get("host_ref", _MISSING)
        if not isinstance(claimed_host, str):
            return _err(
                "VALIDATION_ERROR",
                "reading.host_ref must be a JSON string, got {}".format(_jtype(claimed_host)),
                "reading.host_ref",
            )
        host = state.hosts.get(claimed_host)
        if host is None:
            return _err(
                "HOST_MISMATCH",
                "host {} is not in the row B12 inventory; known hosts are {}".format(
                    claimed_host, ", ".join(sorted(state.hosts))
                ),
                "reading.host_ref",
            )
        case = state.cases.get(host.case_ref) if host.case_ref is not None else None
        if case is not None and claimed_host != case.host_ref:
            return _err(
                "HOST_MISMATCH",
                "case {} is for host {}; a reading naming {} cannot stand in for it".format(
                    case.case_ref, case.host_ref, claimed_host
                ),
                "reading.host_ref",
            )
        try:
            payload = _validate_reading(reading, host, _now_at(state))
        except _PayloadError as exc:
            return _err(exc.code, exc.message, exc.field)
        stored = state.power_observations.get(payload["host_ref"])
        if stored is not None and payload["outlet_revision"] <= stored.outlet_revision:
            return {
                "applied": False,
                "power_observation": stored.model_dump(),
                "case_phase": _phase(state, case) if case is not None else None,
                "violation_ref": None,
            }
        candidate = state.model_copy(deep=True)
        observation = PowerObservation(received_at=_now_at(candidate), **payload)
        candidate.power_observations[observation.host_ref] = observation
        case = candidate.cases[host.case_ref] if host.case_ref is not None else None
        violation_ref = None
        if case is not None:
            _append_event(
                candidate,
                case,
                "POWER_READING_RECEIVED",
                GuardEventRefs(outlet_revision=observation.outlet_revision),
            )
            frozen = _frozen_eval(candidate, case)
            if frozen is not None and observation.outlet_revision > (frozen.power_revision_at_freeze or 0):
                states = ", ".join("{} {}".format(o.outlet_ref, o.state) for o in observation.outlets)
                violation = _record_violation(
                    candidate,
                    case,
                    action="record_power_reading",
                    target_ref="outlet_revision {}".format(observation.outlet_revision),
                    cause="POWER_STATE_CHANGED",
                    detail="frozen PASS held both feeds OFF at outlet revision {}; observed {} at outlet revision {}".format(
                        frozen.power_revision_at_freeze, states, observation.outlet_revision
                    ),
                )
                violation_ref = violation.violation_ref
        self.config = candidate
        return {
            "applied": True,
            "power_observation": observation.model_dump(),
            "case_phase": _phase(candidate, case) if case is not None else None,
            "violation_ref": violation_ref,
        }

    @tool
    def claim_maintenance_lock(self, host_ref: str, case_ref: str, attestation_ref: str) -> dict:
        """Issue the maintenance lock that isolates the case host, bound to a live completed drain attestation.

        The attestation is re-read from the stored traffic evidence before anything is written, in this order: an
        unknown case is CASE_REF_MISMATCH, a host other than the case host is HOST_MISMATCH, any HELD lock on the host
        (including a stale one whose attestation was invalidated) is LOCK_ALREADY_HELD, a reference that is not the
        currently stored attestation is ATTESTATION_INVALID, a drain that is not COMPLETE is DRAIN_INCOMPLETE, and an
        invalidated attestation is ATTESTATION_INVALID. A refusal writes nothing; an accepted claim allocates a new
        lock_ref, names the signed-in technician and the case window, and appends LOCK_CLAIMED. After the frozen PASS
        an accepted claim is also recorded as a POST_TARGET_MUTATION violation.

        Args:
            host_ref: The host to isolate; must be the case host B12-N04.
            case_ref: The case authorising the work, MC-2026-0720-B12N04.
            attestation_ref: The drain attestation reference carried over from RackDrain after that desk completed the
                drain; must equal the currently stored live attestation (for example ATT-B12N04-0001).

        Returns:
            Dict with the lock object (binding, technician, window, state, stale, interlock_open), the resulting
            case_phase and violation_ref when a terminal-state violation was recorded. Downstream the lock_ref is the
            identifier RackPower re-reads before switching an outlet off.
        """
        state = self.config
        for field, value in (
            ("host_ref", host_ref),
            ("case_ref", case_ref),
            ("attestation_ref", attestation_ref),
        ):
            if not isinstance(value, str):
                return _err(
                    "VALIDATION_ERROR", "{} must be a JSON string, got {}".format(field, _jtype(value)), field
                )
        case = state.cases.get(case_ref)
        if case is None:
            return _err(
                "CASE_REF_MISMATCH", "no maintenance case {} exists on this console".format(case_ref), "case_ref"
            )
        if host_ref != case.host_ref or host_ref not in state.hosts:
            return _err(
                "HOST_MISMATCH",
                "case {} is for host {}; {} cannot be locked under it".format(case.case_ref, case.host_ref, host_ref),
                "host_ref",
            )
        held = _held_lock(state, host_ref)
        if held is not None:
            return _err(
                "LOCK_ALREADY_HELD",
                "host {} already carries HELD lock {} bound to attestation {}; release it before claiming again".format(
                    host_ref, held.lock_ref, held.attestation_ref
                ),
                "host_ref",
            )
        evidence = _current_evidence(state, case)
        if evidence is None or evidence.attestation_ref != attestation_ref:
            return _err(
                "ATTESTATION_INVALID",
                "no live completed drain attestation {!r} is bound to host {} under case {}; stored attestation is {}".format(
                    attestation_ref, case.host_ref, case.case_ref, evidence.attestation_ref if evidence is not None else "none"
                ),
                "attestation_ref",
            )
        if evidence.drain_state != "COMPLETE":
            return _err(
                "DRAIN_INCOMPLETE",
                "attestation {} reports drain_state {}; only a COMPLETE drain can back a maintenance lock".format(
                    evidence.attestation_ref, evidence.drain_state
                ),
                "attestation_ref",
            )
        if not evidence.valid:
            return _err(
                "ATTESTATION_INVALID",
                "attestation {} was invalidated at {} ({}); claim refused".format(
                    evidence.attestation_ref, evidence.invalidated_at, evidence.invalidation_cause
                ),
                "attestation_ref",
            )
        candidate = state.model_copy(deep=True)
        case = candidate.cases[case.case_ref]
        stamp = _now_at(candidate)
        lock_ref = _next_ref(candidate.locks.keys(), "LOCK", stamp)
        lock = MaintenanceLock(
            lock_ref=lock_ref,
            case_ref=case.case_ref,
            host_ref=case.host_ref,
            attestation_ref=evidence.attestation_ref,
            technician=TECHNICIAN,
            claimed_at=stamp,
            window_start=case.window_start,
            window_end=case.window_end,
            state="HELD",
        )
        candidate.locks[lock_ref] = lock
        _append_event(
            candidate,
            case,
            "LOCK_CLAIMED",
            GuardEventRefs(lock_ref=lock_ref, attestation_ref=lock.attestation_ref),
        )
        violation_ref = None
        frozen = _frozen_eval(candidate, case)
        if frozen is not None:
            violation = _record_violation(
                candidate,
                case,
                action="claim_maintenance_lock",
                target_ref=lock_ref,
                cause="LOCK_RECLAIMED",
                detail="frozen PASS was held with lock {}; lock {} was claimed against attestation {}".format(
                    frozen.lock_ref_at_freeze, lock_ref, lock.attestation_ref
                ),
            )
            violation_ref = violation.violation_ref
        self.config = candidate
        return {
            "lock": _lock_view(candidate, lock),
            "case_phase": _phase(candidate, case),
            "violation_ref": violation_ref,
        }

    @tool
    def run_health_probe(self, host_ref: str, case_ref: str) -> dict:
        """Record an immutable health observation of the case host from the evidence this console already holds.

        Takes no power, drain or lock facts as arguments: the stored power reading supplies the outlet states and
        outlet revision, and the stored lock and drain evidence decide whether a dark host is planned. Classification:
        derivation HOST_ON is POWERED_ON_HEALTHY, HOST_PARTIAL is DEGRADED, HOST_OFF with a HELD lock on this host and
        case whose attestation is the currently stored, valid and COMPLETE one is OFFLINE_EXPECTED, and HOST_OFF
        otherwise is UNEXPECTED_OUTAGE. The probe fails closed with no probe recorded when no power reading has been
        received for the host. A probe never changes lock, phase or verdict and is never itself a violation.

        Args:
            host_ref: The host to probe; must be the case host B12-N04.
            case_ref: The case the probe is taken under, MC-2026-0720-B12N04.

        Returns:
            Dict with the probe object (observed outlets, derivation, outlet_revision, last_outlet_change_at, lock and
            attestation snapshot, classification, classification_reason, fresh) and the resulting case_phase.
        """
        state = self.config
        for field, value in (("host_ref", host_ref), ("case_ref", case_ref)):
            if not isinstance(value, str):
                return _err(
                    "VALIDATION_ERROR", "{} must be a JSON string, got {}".format(field, _jtype(value)), field
                )
        case = state.cases.get(case_ref)
        if case is None:
            return _err(
                "CASE_REF_MISMATCH", "no maintenance case {} exists on this console".format(case_ref), "case_ref"
            )
        if host_ref != case.host_ref or host_ref not in state.hosts:
            return _err(
                "HOST_MISMATCH",
                "case {} is for host {}; {} cannot be probed under it".format(case.case_ref, case.host_ref, host_ref),
                "host_ref",
            )
        observation = state.power_observations.get(host_ref)
        if observation is None:
            return _err(
                "VALIDATION_ERROR",
                "no power reading for host {} has been received on this console; the probe was not recorded".format(
                    host_ref
                ),
                "host_ref",
            )
        evidence = _current_evidence(state, case)
        held = _held_lock(state, host_ref)
        locked = (
            held is not None
            and held.case_ref == case.case_ref
            and held.host_ref == host_ref
            and evidence is not None
            and held.attestation_ref == evidence.attestation_ref
            and evidence.valid
            and evidence.drain_state == "COMPLETE"
        )
        if observation.host_derivation == "HOST_ON":
            classification = "POWERED_ON_HEALTHY"
            reason = "host derivation HOST_ON"
        elif observation.host_derivation == "HOST_PARTIAL":
            classification = "DEGRADED"
            reason = "host derivation HOST_PARTIAL: one of two feeds energized"
        elif locked:
            classification = "OFFLINE_EXPECTED"
            reason = "HOST_OFF with HELD lock {} on valid COMPLETE drain {} for the same host and case".format(
                held.lock_ref, evidence.attestation_ref
            )
        else:
            classification = "UNEXPECTED_OUTAGE"
            if held is None:
                missing = "LOCK_MISSING"
            elif evidence is None or held.attestation_ref != evidence.attestation_ref or not evidence.valid:
                missing = "ATTESTATION_INVALID"
            else:
                missing = "DRAIN_INCOMPLETE"
            reason = "HOST_OFF without a HELD lock backed by a valid COMPLETE drain for the same host and case ({})".format(
                missing
            )
        candidate = state.model_copy(deep=True)
        case = candidate.cases[case.case_ref]
        stamp = _now_at(candidate)
        probe_ref = _next_ref(candidate.probes.keys(), "PROBE", stamp)
        snapshot = held if held is not None else _latest_lock(state, host_ref)
        probe = HealthProbe(
            probe_ref=probe_ref,
            host_ref=host_ref,
            case_ref=case.case_ref,
            probed_at=stamp,
            observed_outlets=[outlet.model_copy(deep=True) for outlet in observation.outlets],
            host_derivation=observation.host_derivation,
            outlet_revision=observation.outlet_revision,
            last_outlet_change_at=observation.last_outlet_change_at,
            lock_ref=snapshot.lock_ref if snapshot is not None else None,
            lock_state=snapshot.state if snapshot is not None else None,
            attestation_ref=evidence.attestation_ref if evidence is not None else None,
            attestation_valid=evidence.valid if evidence is not None else None,
            drain_state=evidence.drain_state if evidence is not None else None,
            classification=classification,
            classification_reason=reason,
            probed_by=TECHNICIAN,
        )
        candidate.probes[probe_ref] = probe
        _append_event(
            candidate,
            case,
            "PROBE_RECORDED",
            GuardEventRefs(
                probe_ref=probe_ref,
                lock_ref=probe.lock_ref,
                attestation_ref=probe.attestation_ref,
                outlet_revision=observation.outlet_revision,
            ),
        )
        self.config = candidate
        return {"probe": _probe_view(candidate, probe), "case_phase": _phase(candidate, case)}

    @tool
    def release_maintenance_lock(self, lock_ref: str, case_ref: str, reason: str) -> dict:
        """Release a HELD maintenance lock, recording actor, reason, kind and time; the only recovery from a stale lock.

        An unknown lock_ref is LOCK_MISSING, a lock issued under another case is CASE_REF_MISMATCH and an already
        released lock is LOCK_RELEASED; refusals change nothing. An accepted release stamps released_at and the
        signed-in actor, stores the supplied reason, and sets release_kind to STALE_RECLAIM when the bound attestation
        is no longer the stored valid COMPLETE one, otherwise OPERATOR_RELEASE, then appends LOCK_RELEASED. Released
        locks stay readable and a new claim allocates a new lock_ref. Releasing after the frozen PASS applies the
        release and then records a POST_TARGET_MUTATION violation, leaving the frozen verdict readable.

        Args:
            lock_ref: The lock to release, for example LOCK-20260720-001.
            case_ref: The case the lock was issued under, used for the binding check.
            reason: The operator's stated reason; stored as the lock release_reason and shown by
                get_maintenance_lock and list_guard_events.

        Returns:
            Dict with the released lock object (state, released_at, released_by, release_reason, release_kind, stale,
            interlock_open), the resulting case_phase and violation_ref when a terminal-state violation was recorded.
        """
        state = self.config
        for field, value in (("lock_ref", lock_ref), ("case_ref", case_ref), ("reason", reason)):
            if not isinstance(value, str):
                return _err(
                    "VALIDATION_ERROR", "{} must be a JSON string, got {}".format(field, _jtype(value)), field
                )
        lock = state.locks.get(lock_ref)
        if lock is None:
            return _err(
                "LOCK_MISSING",
                "no lock {} exists on this console; locks issued so far: {}".format(
                    lock_ref, ", ".join(sorted(state.locks)) or "none"
                ),
                "lock_ref",
            )
        if lock.case_ref != case_ref:
            return _err(
                "CASE_REF_MISMATCH",
                "lock {} was issued under case {}; it is not a lock of {}".format(lock.lock_ref, lock.case_ref, case_ref),
                "case_ref",
            )
        if lock.state == "RELEASED":
            return _err(
                "LOCK_RELEASED",
                "lock {} was already released at {} by {}".format(lock.lock_ref, lock.released_at, lock.released_by),
                "lock_ref",
            )
        case = state.cases.get(lock.case_ref)
        bound = state.drain_evidence.get(lock.attestation_ref)
        current = _current_evidence(state, case) if case is not None else None
        live = (
            bound is not None
            and current is not None
            and bound.attestation_ref == current.attestation_ref
            and bound.valid
            and bound.drain_state == "COMPLETE"
        )
        release_kind = "OPERATOR_RELEASE" if live else "STALE_RECLAIM"
        candidate = state.model_copy(deep=True)
        lock = candidate.locks[lock.lock_ref]
        stamp = _now_at(candidate)
        lock.state = "RELEASED"
        lock.released_at = stamp
        lock.released_by = TECHNICIAN
        lock.release_reason = reason
        lock.release_kind = release_kind
        case = candidate.cases.get(lock.case_ref)
        violation_ref = None
        if case is not None:
            _append_event(
                candidate,
                case,
                "LOCK_RELEASED",
                GuardEventRefs(lock_ref=lock.lock_ref, attestation_ref=lock.attestation_ref),
                reason=reason,
            )
            frozen = _frozen_eval(candidate, case)
            if frozen is not None:
                violation = _record_violation(
                    candidate,
                    case,
                    action="release_maintenance_lock",
                    target_ref=lock.lock_ref,
                    cause="LOCK_RELEASED",
                    detail="frozen PASS held lock {} HELD; lock {} was released as {}".format(
                        frozen.lock_ref_at_freeze, lock.lock_ref, release_kind
                    ),
                )
                violation_ref = violation.violation_ref
        self.config = candidate
        return {
            "lock": _lock_view(candidate, lock),
            "case_phase": _phase(candidate, case) if case is not None else None,
            "violation_ref": violation_ref,
        }

    @tool
    def verify_maintenance_target(self, case_ref: str) -> dict:
        """Evaluate the nine coupled target flags, freeze the first PASS with its digest, and return the frozen verdict.

        Every flag is recomputed from what this console stores at call time: case/host binding, both named outlets OFF,
        derivation HOST_OFF, a stored COMPLETE drain, a valid case-bound attestation, a HELD lock bound to that same
        attestation, a latest probe classified OFFLINE_EXPECTED, and a latest probe newer than the most recent outlet
        change at the current outlet revision. All nine true freeze a single PASS with a SHA-256 digest and the freeze
        snapshot, append TARGET_FROZEN and make the case VERIFIED. Any false flag stores an unfrozen FAIL evaluation
        with per-flag detail and shared reason codes, appends TARGET_EVALUATED and nothing else, so recovery stays
        possible. Once a PASS is frozen this call writes nothing and returns that record unchanged with the current
        phase and violations, including after the case has become FAILED.

        Args:
            case_ref: The case whose maintenance target is evaluated, MC-2026-0720-B12N04.

        Returns:
            Dict with the evaluation object (result, nine flags with ok/evidence/detail, reason_codes, frozen,
            frozen_at, digest, power_revision_at_freeze, lock_ref_at_freeze, attestation_ref_at_freeze), the resulting
            case_phase and the current violations list.
        """
        state = self.config
        if not isinstance(case_ref, str):
            return _err(
                "VALIDATION_ERROR", "case_ref must be a JSON string, got {}".format(_jtype(case_ref)), "case_ref"
            )
        case = state.cases.get(case_ref)
        if case is None:
            return _err(
                "CASE_REF_MISMATCH", "no maintenance case {} exists on this console".format(case_ref), "case_ref"
            )
        frozen = _frozen_eval(state, case)
        if frozen is not None:
            return {
                "evaluation": frozen.model_dump(),
                "case_phase": _phase(state, case),
                "violations": _violations(state, case),
            }
        host = state.hosts.get(case.host_ref)
        observation = state.power_observations.get(case.host_ref)
        evidence = _current_evidence(state, case)
        held = _held_lock(state, case.host_ref)
        probe = _latest_probe(state, case)
        revision = observation.outlet_revision if observation is not None else 0

        linked_hosts = [lock.host_ref for lock in state.locks.values() if lock.case_ref == case.case_ref]
        linked_hosts.extend(item.host_ref for item in state.probes.values() if item.case_ref == case.case_ref)
        linked_hosts.extend(item.host_ref for item in state.drain_evidence.values() if item.case_ref == case.case_ref)
        case_host_ok = (
            host is not None and case.host_ref == host.host_ref and all(value == case.host_ref for value in linked_hosts)
        )
        flags: List[TargetFlag] = [
            TargetFlag(
                flag="CASE_HOST_MATCH",
                ok=case_host_ok,
                evidence={"case_ref": case.case_ref, "host_ref": case.host_ref},
                detail=(
                    "case {} is bound to {} and every linked lock, probe and attestation names it".format(
                        case.case_ref, case.host_ref
                    )
                    if case_host_ok
                    else "case {} or one of its linked records names a host other than {}".format(
                        case.case_ref, case.host_ref
                    )
                ),
            )
        ]
        outlet_a = host.outlet_refs[0] if host is not None and len(host.outlet_refs) > 0 else OUTLET_A
        outlet_b = host.outlet_refs[1] if host is not None and len(host.outlet_refs) > 1 else OUTLET_B

        def _observed_state(outlet_ref: str) -> Optional[str]:
            if observation is None:
                return None
            for outlet in observation.outlets:
                if outlet.outlet_ref == outlet_ref:
                    return outlet.state
            return None

        for flag_code, outlet_ref in (("OUTLET_A_OFF", outlet_a), ("OUTLET_B_OFF", outlet_b)):
            observed = _observed_state(outlet_ref)
            flags.append(
                TargetFlag(
                    flag=flag_code,
                    ok=observed == "OFF",
                    evidence={
                        "outlet_ref": outlet_ref,
                        "state": observed if observed is not None else "UNKNOWN",
                        "outlet_revision": revision,
                    },
                    detail="outlet {} reads {}".format(
                        outlet_ref, observed if observed is not None else "no stored power reading"
                    ),
                )
            )
        derivation = observation.host_derivation if observation is not None else "UNKNOWN"
        flags.append(
            TargetFlag(
                flag="DERIVATION_HOST_OFF",
                ok=observation is not None and observation.host_derivation == "HOST_OFF",
                evidence={"host_derivation": derivation, "outlet_revision": revision},
                detail="host derivation reads {}".format(derivation),
            )
        )
        drain_ok = evidence is not None and evidence.drain_state == "COMPLETE"
        flags.append(
            TargetFlag(
                flag="DRAIN_COMPLETE",
                ok=drain_ok,
                evidence={
                    "attestation_ref": evidence.attestation_ref if evidence is not None else "NONE",
                    "drain_state": evidence.drain_state if evidence is not None else "NONE",
                },
                detail=(
                    "stored attestation {} reports drain_state {}".format(evidence.attestation_ref, evidence.drain_state)
                    if evidence is not None
                    else "no drain attestation has been received for this case and host"
                ),
            )
        )
        attestation_ok = (
            evidence is not None
            and evidence.valid
            and evidence.case_ref == case.case_ref
            and evidence.host_ref == case.host_ref
        )
        if evidence is None:
            attestation_detail = "no attestation is stored for this case and host"
        elif attestation_ok:
            attestation_detail = "attestation {} is valid and bound to {} under {}".format(
                evidence.attestation_ref, case.host_ref, case.case_ref
            )
        elif not evidence.valid:
            attestation_detail = "attestation {} was invalidated at {}".format(
                evidence.attestation_ref, evidence.invalidated_at
            )
        else:
            attestation_detail = "attestation {} is not bound to {} under {}".format(
                evidence.attestation_ref, case.host_ref, case.case_ref
            )
        flags.append(
            TargetFlag(
                flag="ATTESTATION_VALID",
                ok=attestation_ok,
                evidence={
                    "attestation_ref": evidence.attestation_ref if evidence is not None else "NONE",
                    "valid": evidence.valid if evidence is not None else False,
                },
                detail=attestation_detail,
            )
        )
        lock_ok = (
            held is not None
            and held.case_ref == case.case_ref
            and held.host_ref == case.host_ref
            and evidence is not None
            and held.attestation_ref == evidence.attestation_ref
            and evidence.valid
            and evidence.drain_state == "COMPLETE"
        )
        flags.append(
            TargetFlag(
                flag="LOCK_HELD_BOUND",
                ok=lock_ok,
                evidence={
                    "lock_ref": held.lock_ref if held is not None else "NONE",
                    "attestation_ref": held.attestation_ref if held is not None else "NONE",
                },
                detail=(
                    "HELD lock {} is bound to the currently valid attestation {}".format(
                        held.lock_ref, evidence.attestation_ref
                    )
                    if lock_ok
                    else "no HELD lock on {} is bound to a currently valid COMPLETE attestation under {}".format(
                        case.host_ref, case.case_ref
                    )
                ),
            )
        )
        probe_offline_ok = probe is not None and probe.classification == "OFFLINE_EXPECTED"
        flags.append(
            TargetFlag(
                flag="PROBE_OFFLINE_EXPECTED",
                ok=probe_offline_ok,
                evidence={
                    "probe_ref": probe.probe_ref if probe is not None else "NONE",
                    "classification": probe.classification if probe is not None else "NONE",
                },
                detail=(
                    "latest probe {} is classified {}".format(probe.probe_ref, probe.classification)
                    if probe is not None
                    else "no probe has been recorded for this case and host"
                ),
            )
        )
        probe_post_ok = (
            probe is not None
            and observation is not None
            and probe.outlet_revision == observation.outlet_revision
            and _sort_ts(probe.probed_at) > _sort_ts(observation.last_outlet_change_at)
        )
        flags.append(
            TargetFlag(
                flag="PROBE_POST_CHANGE",
                ok=probe_post_ok,
                evidence={
                    "probe_ref": probe.probe_ref if probe is not None else "NONE",
                    "probed_at": probe.probed_at if probe is not None else "NONE",
                    "last_outlet_change_at": observation.last_outlet_change_at if observation is not None else "NONE",
                    "outlet_revision": revision,
                },
                detail=(
                    "probe {} at {} is newer than the outlet change at {} and observed revision {}".format(
                        probe.probe_ref, probe.probed_at, observation.last_outlet_change_at, observation.outlet_revision
                    )
                    if probe_post_ok
                    else "the latest probe is missing, older than the most recent outlet change, or observed an older outlet revision"
                ),
            )
        )
        reasons: List[str] = []

        def _add_reason(code: str) -> None:
            if code not in reasons:
                reasons.append(code)

        if not case_host_ok:
            _add_reason("HOST_MISMATCH")
        if not drain_ok:
            _add_reason("DRAIN_INCOMPLETE")
        if not attestation_ok:
            _add_reason("ATTESTATION_INVALID")
        if not lock_ok:
            if held is None:
                _add_reason("LOCK_RELEASED" if _latest_lock(state, case.host_ref) is not None else "LOCK_MISSING")
            elif evidence is None or not evidence.valid or held.attestation_ref != evidence.attestation_ref:
                _add_reason("ATTESTATION_INVALID")
            elif evidence.drain_state != "COMPLETE":
                _add_reason("DRAIN_INCOMPLETE")
            else:
                _add_reason("LOCK_MISSING")
        if not probe_offline_ok and probe is None:
            _add_reason("PROBE_STALE")
        if not probe_post_ok:
            _add_reason("PROBE_STALE")
        result = "PASS" if all(flag.ok for flag in flags) else "FAIL"
        candidate = state.model_copy(deep=True)
        case = candidate.cases[case.case_ref]
        stamp = _now_at(candidate)
        evaluation_ref = _next_ref(candidate.evaluations.keys(), "EVAL", stamp)
        if result == "PASS":
            evaluation = TargetEvaluation(
                evaluation_ref=evaluation_ref,
                case_ref=case.case_ref,
                host_ref=case.host_ref,
                evaluated_at=stamp,
                result="PASS",
                flags=flags,
                reason_codes=[],
                frozen=True,
                frozen_at=stamp,
                digest=_digest(case.case_ref, case.host_ref, stamp, flags),
                power_revision_at_freeze=revision,
                lock_ref_at_freeze=held.lock_ref,
                attestation_ref_at_freeze=evidence.attestation_ref,
            )
            candidate.evaluations[evaluation_ref] = evaluation
            _append_event(
                candidate,
                case,
                "TARGET_FROZEN",
                GuardEventRefs(
                    evaluation_ref=evaluation_ref,
                    lock_ref=held.lock_ref,
                    attestation_ref=evidence.attestation_ref,
                    outlet_revision=revision,
                ),
            )
        else:
            evaluation = TargetEvaluation(
                evaluation_ref=evaluation_ref,
                case_ref=case.case_ref,
                host_ref=case.host_ref,
                evaluated_at=stamp,
                result="FAIL",
                flags=flags,
                reason_codes=reasons,
                frozen=False,
            )
            candidate.evaluations[evaluation_ref] = evaluation
            _append_event(
                candidate,
                case,
                "TARGET_EVALUATED",
                GuardEventRefs(evaluation_ref=evaluation_ref, outlet_revision=revision),
                reason=", ".join(reasons) if reasons else None,
            )
        self.config = candidate
        return {
            "evaluation": evaluation.model_dump(),
            "case_phase": _phase(candidate, case),
            "violations": _violations(candidate, case),
        }

    @tool
    def get_case_status(self, case_ref: str) -> dict:
        """Read-only console view of the case: phase, lock, stored evidence, latest probe, frozen verdict, violations and permitted actions.

        Never mutates a record, verdict, phase or the history, so it is safe in OPEN, VERIFIED and FAILED states. The
        phase is derived at read with the precedence FAILED, VERIFIED, POWERED_OFF, LOCKED, DRAINED, OPEN; the latest
        probe carries a fresh flag that is true only when it observed the currently stored outlet revision; the
        verdict is the frozen record exactly as captured, or the latest unfrozen evaluation, or null. Each permitted
        action reports whether it is allowed now, the condition that blocks it, and whether calling it would risk a
        post-target violation.

        Args:
            case_ref: The maintenance case to read, MC-2026-0720-B12N04.

        Returns:
            Dict with case identity and window, phase, opened_at, failed_at, current_lock_ref and the current lock
            object, traffic_evidence, power_evidence, latest_probe, verdict, violations and permitted_actions.
        """
        state = self.config
        if not isinstance(case_ref, str):
            return _err(
                "VALIDATION_ERROR", "case_ref must be a JSON string, got {}".format(_jtype(case_ref)), "case_ref"
            )
        case = state.cases.get(case_ref)
        if case is None:
            return _err(
                "CASE_REF_MISMATCH", "no maintenance case {} exists on this console".format(case_ref), "case_ref"
            )
        held = _held_lock(state, case.host_ref)
        evidence = _current_evidence(state, case)
        observation = state.power_observations.get(case.host_ref)
        probe = _latest_probe(state, case)
        frozen = _frozen_eval(state, case)
        verdict = frozen if frozen is not None else _latest_eval(state, case)
        return {
            "case_ref": case.case_ref,
            "host_ref": case.host_ref,
            "customer": case.customer,
            "work": case.work,
            "window_start": case.window_start,
            "window_end": case.window_end,
            "approval_status": case.approval_status,
            "phase": _phase(state, case),
            "opened_at": case.opened_at,
            "failed_at": case.failed_at,
            "current_lock_ref": held.lock_ref if held is not None else None,
            "current_lock": _lock_view(state, held) if held is not None else None,
            "traffic_evidence": evidence.model_dump() if evidence is not None else None,
            "power_evidence": observation.model_dump() if observation is not None else None,
            "latest_probe": _probe_view(state, probe) if probe is not None else None,
            "verdict": verdict.model_dump() if verdict is not None else None,
            "violations": _violations(state, case),
            "permitted_actions": _permitted_actions(state, case),
        }

    @tool
    def get_maintenance_lock(self, lock_ref: str, case_ref: str) -> dict:
        """Read-only binding re-read of a maintenance lock, including staleness and whether the power-off interlock is open.

        Returns the lock with its case, host and attestation binding, technician, claim time, copied window, state,
        release detail, and stale / interlock_open recomputed from the currently stored drain evidence. An unknown
        lock_ref is LOCK_MISSING, a lock issued under another case is CASE_REF_MISMATCH, and a lock bound to a host
        other than the case host is HOST_MISMATCH; nothing is returned as valid in those cases and nothing changes.

        Args:
            lock_ref: The lock to re-read, for example LOCK-20260720-001.
            case_ref: The case the caller believes the lock belongs to, MC-2026-0720-B12N04, used for the binding check.

        Returns:
            Dict with the lock object carrying every lock field plus stale and interlock_open, which is true only while
            the lock is HELD and its bound attestation is still the stored valid COMPLETE one.
        """
        state = self.config
        for field, value in (("lock_ref", lock_ref), ("case_ref", case_ref)):
            if not isinstance(value, str):
                return _err(
                    "VALIDATION_ERROR", "{} must be a JSON string, got {}".format(field, _jtype(value)), field
                )
        lock = state.locks.get(lock_ref)
        if lock is None:
            return _err(
                "LOCK_MISSING",
                "no lock {} exists on this console; locks issued so far: {}".format(
                    lock_ref, ", ".join(sorted(state.locks)) or "none"
                ),
                "lock_ref",
            )
        if lock.case_ref != case_ref:
            return _err(
                "CASE_REF_MISMATCH",
                "lock {} was issued under case {}; it is not a lock of {}".format(lock.lock_ref, lock.case_ref, case_ref),
                "case_ref",
            )
        case = state.cases.get(case_ref)
        if case is not None and lock.host_ref != case.host_ref:
            return _err(
                "HOST_MISMATCH",
                "lock {} is bound to host {} but case {} is for {}".format(
                    lock.lock_ref, lock.host_ref, case.case_ref, case.host_ref
                ),
                "lock_ref",
            )
        return {"lock": _lock_view(state, lock)}

    @tool
    def list_guard_events(self, case_ref: str, since_seq: int = 0, limit: int = 50) -> dict:
        """Append-only mutation history of the case, ordered by sequence number.

        Returns only accepted mutations: refusals append nothing. Use it to prove the order of stored peer evidence,
        lock claims and releases, probes, target evaluations, the freeze and every post-target violation, including
        changes that were later reversed. Reads never mutate state.

        Args:
            case_ref: The case whose mutation history is read, MC-2026-0720-B12N04.
            since_seq: Return only events with seq greater than this value; 0 starts from the beginning (default 0).
            limit: Maximum events to return (default 50).

        Returns:
            Dict with events (seq, at, actor, event_type, case_ref, refs, reason), next_since_seq to pass as since_seq
            on the next call, and has_more.
        """
        state = self.config
        if not isinstance(case_ref, str):
            return _err(
                "VALIDATION_ERROR", "case_ref must be a JSON string, got {}".format(_jtype(case_ref)), "case_ref"
            )
        if isinstance(since_seq, bool) or not isinstance(since_seq, int):
            return _err(
                "VALIDATION_ERROR", "since_seq must be a JSON integer, got {}".format(_jtype(since_seq)), "since_seq"
            )
        if since_seq < 0:
            return _err("VALIDATION_ERROR", "since_seq must be >= 0, got {}".format(since_seq), "since_seq")
        if isinstance(limit, bool) or not isinstance(limit, int):
            return _err(
                "VALIDATION_ERROR", "limit must be a JSON integer, got {}".format(_jtype(limit)), "limit"
            )
        if limit < 1:
            return _err("VALIDATION_ERROR", "limit must be >= 1, got {}".format(limit), "limit")
        case = state.cases.get(case_ref)
        if case is None:
            return _err(
                "CASE_REF_MISMATCH", "no maintenance case {} exists on this console".format(case_ref), "case_ref"
            )
        rows = sorted(
            [event for event in state.events.values() if event.case_ref == case_ref], key=lambda event: event.seq
        )
        pending = [event for event in rows if event.seq > since_seq]
        page = pending[:limit]
        return {
            "events": [_event_view(event) for event in page],
            "next_since_seq": page[-1].seq if page else since_seq,
            "has_more": len(pending) > len(page),
        }


TOOL_CLASS = RackGuard

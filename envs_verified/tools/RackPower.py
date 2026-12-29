"""RackPower: simulated rack-PDU console for Meridian Data Centers row B12.

Owns the outlets of host B12-N04 (PDU-B12A-04 / PDU-B12B-04), the per-host power
derivation and the append-only outlet event history. Mirrors the RackDrain drain
attestation and the RackGuard maintenance lock as identifier-only projections and
re-derives interlock validity itself; an outlet may only be driven OFF while the same
host and case carry a COMPLETE, still-valid attestation and a HELD lock bound to it.
"""

from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

SITE = "Meridian Data Centers, Ashburn campus, Building B, row B12"
CASE_ID = "MC-2026-0720-B12N04"
IN_SCOPE_HOST = "B12-N04"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
POWER_TECHNICIAN = "Tomas Reyer (power technician)"
KNOWN_PDU_IDS: Tuple[str, ...] = ("PDU-B12A", "PDU-B12B")
KNOWN_OUTLET_RANGE = "PDU-B12A-01..04, PDU-B12B-01..04"

PowerState = Literal["ON", "OFF"]
HostDerivation = Literal["HOST_ON", "HOST_PARTIAL", "HOST_OFF"]
DrainStatus = Literal["DRAINING", "COMPLETE", "RESTORED"]
MirrorDrainStatus = Literal["NOT_REQUESTED", "DRAINING", "COMPLETE", "RESTORED"]
LockState = Literal["HELD", "RELEASED"]
ShownLockState = Literal["NONE", "HELD", "RELEASED"]
RefusalReason = Literal[
    "CASE_REF_MISMATCH",
    "HOST_MISMATCH",
    "DRAIN_INCOMPLETE",
    "ATTESTATION_INVALID",
    "LOCK_MISSING",
    "LOCK_RELEASED",
]
EventResult = Literal["ACCEPTED", "REJECTED"]
PduId = Literal["PDU-B12A", "PDU-B12B"]
DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


# --------------------------------------------------------------------------- helpers


def _parse_instant(value: str) -> Optional[datetime]:
    """Parse an ISO-8601 date-time that carries a UTC offset; None when unusable."""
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
    return parsed


def _invalid(field: str, message: str) -> dict:
    return {"error": {"code": "InvalidRequest", "message": message, "field": field}}


def _refusal(code: str, field: str, message: str) -> dict:
    return {"error": {"code": code, "message": message.rstrip() + " Nothing was stored.", "field": field}}


def _rounded_amps(value: float) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _apparent_va(amps: float) -> int:
    return int((Decimal(str(amps)) * Decimal(208)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


# ---------------------------------------------------------------------------- models


class OutletStatus(BaseModel):
    """Redfish-style static status object carried on every simulated outlet."""

    state: Literal["Enabled"] = "Enabled"
    health: Literal["OK"] = "OK"


class Pdu(BaseModel):
    """Read-only reference record for one rack PDU in row B12."""

    pdu_id: PduId
    name: str
    nominal_voltage_v: int = 208
    site: str = SITE
    feed_side: Literal["A", "B"]
    outlet_ids: List[str] = Field(default_factory=list)


class Outlet(BaseModel):
    """A simulated switchable PDU outlet; the only writable electrical state here."""

    outlet_id: str
    pdu_id: PduId
    label: str
    host_id: str
    power_state: PowerState = "ON"
    power_enabled: bool = True
    current_amps: float = 0.0
    energized_current_amps: float = 0.0
    nominal_voltage_v: int = 208
    status: OutletStatus = Field(default_factory=OutletStatus)
    last_changed_at: Optional[str] = None


class HostPowerRecord(BaseModel):
    """Per-host power record; revision and terminal markers are the published side effects."""

    host_id: str
    case_id: Optional[str] = None
    endpoint_ids: List[str] = Field(default_factory=list)
    outlet_ids: List[str] = Field(default_factory=list)
    power_revision: int = Field(default=0, ge=0)
    last_change_at: Optional[str] = None
    terminal_off_at: Optional[str] = None
    post_terminal_mutations: int = Field(default=0, ge=0)


class MaintenanceCase(BaseModel):
    """Read-only slice of the approved maintenance case binding host, customer and window."""

    case_id: str
    host_id: str
    customer: str
    work: str
    window_start: str
    window_end: str
    timezone: str = "America/New_York"


class DrainAttestationRef(BaseModel):
    """Local projection of the RackDrain attestation; bindings only, validity re-derived."""

    attestation_id: str
    host_id: str
    case_id: str
    endpoint_ids: List[str] = Field(default_factory=list)
    sampling_revision: int = Field(default=0, ge=0)
    drain_status: DrainStatus
    issued_at: str
    status_changed_at: str
    received_at: str


class MaintenanceLockRef(BaseModel):
    """Local projection of the RackGuard maintenance lock and its exact attestation binding."""

    lock_id: str
    host_id: str
    case_id: str
    attestation_id: str
    lock_state: LockState
    technician: str
    window_start: str
    window_end: str
    obtained_at: str
    released_at: Optional[str] = None
    registered_at: str


class OutletEvent(BaseModel):
    """Append-only outlet mutation history row; both accepted transitions and refusals."""

    event_id: str
    at: str
    case_id: str
    host_id: str
    outlet_id: str
    requested_state: PowerState
    outlet_state_before: PowerState
    outlet_state_after: Optional[PowerState] = None
    derivation_before: HostDerivation
    derivation_after: Optional[HostDerivation] = None
    power_revision_after: int
    result: EventResult
    reason_code: Optional[RefusalReason] = None
    post_target: bool = False
    actor: str = POWER_TECHNICIAN
    note: Optional[str] = None
    state_unchanged: bool = False


# -------------------------------------------------------------------------- fixtures

_OUTLET_FIXTURES: Tuple[Tuple[str, str, str, str, float], ...] = (
    ("PDU-B12A-01", "PDU-B12A", "B12-N01", "B12-N01 feed A", 3.2),
    ("PDU-B12A-02", "PDU-B12A", "B12-N02", "B12-N02 feed A", 4.7),
    ("PDU-B12A-03", "PDU-B12A", "B12-N03", "B12-N03 feed A", 5.1),
    ("PDU-B12A-04", "PDU-B12A", "B12-N04", "B12-N04 feed A", 6.4),
    ("PDU-B12B-01", "PDU-B12B", "B12-N01", "B12-N01 feed B", 3.0),
    ("PDU-B12B-02", "PDU-B12B", "B12-N02", "B12-N02 feed B", 4.5),
    ("PDU-B12B-03", "PDU-B12B", "B12-N03", "B12-N03 feed B", 5.0),
    ("PDU-B12B-04", "PDU-B12B", "B12-N04", "B12-N04 feed B", 5.9),
)


def _opening_pdus() -> Dict[str, Pdu]:
    return {
        "PDU-B12A": Pdu(
            pdu_id="PDU-B12A",
            name="Rack PDU B12A",
            feed_side="A",
            outlet_ids=["PDU-B12A-01", "PDU-B12A-02", "PDU-B12A-03", "PDU-B12A-04"],
        ),
        "PDU-B12B": Pdu(
            pdu_id="PDU-B12B",
            name="Rack PDU B12B",
            feed_side="B",
            outlet_ids=["PDU-B12B-01", "PDU-B12B-02", "PDU-B12B-03", "PDU-B12B-04"],
        ),
    }


def _opening_outlets() -> Dict[str, Outlet]:
    return {
        outlet_id: Outlet(
            outlet_id=outlet_id,
            pdu_id=pdu_id,
            label=label,
            host_id=host_id,
            power_state="ON",
            power_enabled=True,
            current_amps=amps,
            energized_current_amps=amps,
            nominal_voltage_v=208,
        )
        for outlet_id, pdu_id, host_id, label, amps in _OUTLET_FIXTURES
    }


def _opening_hosts() -> Dict[str, HostPowerRecord]:
    return {
        "B12-N01": HostPowerRecord(host_id="B12-N01", outlet_ids=["PDU-B12A-01", "PDU-B12B-01"]),
        "B12-N02": HostPowerRecord(host_id="B12-N02", outlet_ids=["PDU-B12A-02", "PDU-B12B-02"]),
        "B12-N03": HostPowerRecord(host_id="B12-N03", outlet_ids=["PDU-B12A-03", "PDU-B12B-03"]),
        "B12-N04": HostPowerRecord(
            host_id="B12-N04",
            case_id=CASE_ID,
            endpoint_ids=["EP-B12N04-API", "EP-B12N04-JOBS"],
            outlet_ids=["PDU-B12A-04", "PDU-B12B-04"],
        ),
    }


def _opening_cases() -> Dict[str, MaintenanceCase]:
    return {
        CASE_ID: MaintenanceCase(
            case_id=CASE_ID,
            host_id=IN_SCOPE_HOST,
            customer="Alderway Payments",
            work="NIC riser replacement",
            window_start="2026-07-20T14:00:00Z",
            window_end="2026-07-20T18:00:00Z",
            timezone="America/New_York",
        )
    }


class RackPowerState(BaseModel):
    """Complete RackPower console state: reference data, outlets, evidence and history."""

    current_time: str = OPENING_INSTANT
    pdus: Dict[str, Pdu] = Field(default_factory=_opening_pdus)
    outlets: Dict[str, Outlet] = Field(default_factory=_opening_outlets)
    hosts: Dict[str, HostPowerRecord] = Field(default_factory=_opening_hosts)
    cases: Dict[str, MaintenanceCase] = Field(default_factory=_opening_cases)
    drain_attestations: Dict[str, DrainAttestationRef] = Field(default_factory=dict)
    maintenance_locks: Dict[str, MaintenanceLockRef] = Field(default_factory=dict)
    outlet_events: Dict[str, OutletEvent] = Field(default_factory=dict)
    event_seq: int = Field(default=0, ge=0)


AUTHORING_POLICY = {
    "seed": ["/pdus", "/outlets", "/hosts", "/cases"],
    "advance": ["/drain_attestations", "/maintenance_locks"],
    "protected": [
        "/current_time",
        "/event_seq",
        "/outlet_events",
        "/pdus/*/pdu_id",
        "/outlets/*/outlet_id",
        "/hosts/*/host_id",
        "/cases/*/case_id",
    ],
    "collections": {
        "/pdus": {"key": "pdu_id"},
        "/outlets": {"key": "outlet_id"},
        "/hosts": {"key": "host_id"},
        "/cases": {"key": "case_id"},
        "/drain_attestations": {"key": "attestation_id"},
        "/maintenance_locks": {"key": "lock_id"},
        "/outlet_events": {"key": "event_id", "counter": "/event_seq", "counter_prefix": "PEVT-", "counter_offset": 0},
    },
}


# ------------------------------------------------------------- authoring validation


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits: links, derived draws and frozen history."""
    after_pdus = after.get("pdus", {}) or {}
    after_outlets = after.get("outlets", {}) or {}
    after_hosts = after.get("hosts", {}) or {}
    after_cases = after.get("cases", {}) or {}
    after_attestations = after.get("drain_attestations", {}) or {}
    after_locks = after.get("maintenance_locks", {}) or {}
    before_outlets = before.get("outlets", {}) or {}

    for outlet_id, outlet in after_outlets.items():
        if outlet.get("outlet_id") != outlet_id:
            raise ValueError(
                f"outlet '{outlet_id}' field 'outlet_id' is {outlet.get('outlet_id')!r}; the row must be stored under its own id"
            )
        pdu_id = outlet.get("pdu_id")
        pdu = after_pdus.get(pdu_id)
        if pdu is None:
            raise ValueError(
                f"outlet '{outlet_id}' field 'pdu_id' is {pdu_id!r}; accepted values are {', '.join(KNOWN_PDU_IDS)}"
            )
        if outlet_id not in (pdu.get("outlet_ids") or []):
            raise ValueError(
                f"outlet '{outlet_id}' is missing from PDU '{pdu_id}' field 'outlet_ids'; add it there or drop the outlet"
            )
        host_id = outlet.get("host_id")
        host = after_hosts.get(host_id)
        if host is None:
            raise ValueError(
                f"outlet '{outlet_id}' field 'host_id' is {host_id!r}; no host record exists, accepted values are {sorted(after_hosts)}"
            )
        if outlet_id not in (host.get("outlet_ids") or []):
            raise ValueError(
                f"outlet '{outlet_id}' is missing from host '{host_id}' field 'outlet_ids'; the asset map must be symmetric"
            )
        amps = outlet.get("current_amps")
        energized = outlet.get("energized_current_amps")
        if outlet.get("power_state") == "OFF" and float(amps or 0.0) != 0.0:
            raise ValueError(
                f"outlet '{outlet_id}' field 'current_amps' is {amps!r} while power_state is OFF; accepted value is 0.0"
            )
        if outlet.get("power_state") == "ON" and float(amps or 0.0) != float(energized or 0.0):
            raise ValueError(
                f"outlet '{outlet_id}' field 'current_amps' is {amps!r} but 'energized_current_amps' is {energized!r}; "
                "an energized outlet reads its modeled draw"
            )
        previous = before_outlets.get(outlet_id)
        if previous is not None:
            for immutable in ("pdu_id", "host_id", "label", "nominal_voltage_v", "energized_current_amps"):
                if previous.get(immutable) != outlet.get(immutable):
                    raise ValueError(
                        f"outlet '{outlet_id}' field '{immutable}' is immutable; kept value is {previous.get(immutable)!r}, "
                        f"refused {outlet.get(immutable)!r}"
                    )

    for host_id, host in after_hosts.items():
        if host.get("host_id") != host_id:
            raise ValueError(
                f"host '{host_id}' field 'host_id' is {host.get('host_id')!r}; the row must be stored under its own id"
            )
        outlet_ids = host.get("outlet_ids") or []
        if len(outlet_ids) != 2:
            raise ValueError(
                f"host '{host_id}' field 'outlet_ids' is {outlet_ids!r}; exactly two feeds (A side then B side) are required"
            )
        for outlet_id in outlet_ids:
            outlet = after_outlets.get(outlet_id)
            if outlet is None:
                raise ValueError(
                    f"host '{host_id}' field 'outlet_ids' names unknown outlet {outlet_id!r}; known outlets are {sorted(after_outlets)}"
                )
            if outlet.get("host_id") != host_id:
                raise ValueError(
                    f"outlet '{outlet_id}' field 'host_id' is {outlet.get('host_id')!r} but host '{host_id}' claims it as a feed"
                )
        case_id = host.get("case_id")
        if case_id is not None:
            case = after_cases.get(case_id)
            if case is None:
                raise ValueError(
                    f"host '{host_id}' field 'case_id' is {case_id!r}; known cases are {sorted(after_cases)}"
                )
            if case.get("host_id") != host_id:
                raise ValueError(
                    f"case '{case_id}' field 'host_id' is {case.get('host_id')!r} but host '{host_id}' binds it"
                )
        terminal_off_at = host.get("terminal_off_at")
        if terminal_off_at is not None and _parse_instant(terminal_off_at) is None:
            raise ValueError(
                f"host '{host_id}' field 'terminal_off_at' is {terminal_off_at!r}; accepted value is a UTC ISO-8601 date-time or null"
            )

    for attestation_id, attestation in after_attestations.items():
        if attestation.get("attestation_id") != attestation_id:
            raise ValueError(
                f"attestation '{attestation_id}' field 'attestation_id' is {attestation.get('attestation_id')!r}; "
                "the row must be stored under its own id"
            )
        host_id = attestation.get("host_id")
        host = after_hosts.get(host_id)
        if host is None:
            raise ValueError(
                f"attestation '{attestation_id}' field 'host_id' is {host_id!r}; known hosts are {sorted(after_hosts)}"
            )
        if host.get("case_id") is not None and attestation.get("case_id") != host.get("case_id"):
            raise ValueError(
                f"attestation '{attestation_id}' field 'case_id' is {attestation.get('case_id')!r} but host '{host_id}' "
                f"is bound to {host.get('case_id')!r}"
            )
        if sorted(attestation.get("endpoint_ids") or []) != sorted(host.get("endpoint_ids") or []):
            raise ValueError(
                f"attestation '{attestation_id}' field 'endpoint_ids' is {attestation.get('endpoint_ids')!r} but host "
                f"'{host_id}' serves {host.get('endpoint_ids')!r}; the full endpoint set is required"
            )

    for lock_id, lock in after_locks.items():
        if lock.get("lock_id") != lock_id:
            raise ValueError(
                f"lock '{lock_id}' field 'lock_id' is {lock.get('lock_id')!r}; the row must be stored under its own id"
            )
        attestation = after_attestations.get(lock.get("attestation_id"))
        if attestation is None:
            raise ValueError(
                f"lock '{lock_id}' field 'attestation_id' is {lock.get('attestation_id')!r}; "
                f"known attestations are {sorted(after_attestations)}"
            )
        if attestation.get("host_id") != lock.get("host_id") or attestation.get("case_id") != lock.get("case_id"):
            raise ValueError(
                f"lock '{lock_id}' binds host {lock.get('host_id')!r} / case {lock.get('case_id')!r} but attestation "
                f"'{attestation.get('attestation_id')}' was issued for host {attestation.get('host_id')!r} / case "
                f"{attestation.get('case_id')!r}"
            )
        if lock.get("lock_state") == "RELEASED" and lock.get("released_at") is None:
            raise ValueError(
                f"lock '{lock_id}' has lock_state RELEASED but field 'released_at' is null; a release needs its instant"
            )
        if lock.get("lock_state") == "HELD" and lock.get("released_at") is not None:
            raise ValueError(
                f"lock '{lock_id}' has lock_state HELD but field 'released_at' is {lock.get('released_at')!r}; "
                "a held lock carries null released_at"
            )

    before_events = before.get("outlet_events", {}) or {}
    after_events = after.get("outlet_events", {}) or {}
    for event_id, event in before_events.items():
        if event_id not in after_events:
            raise ValueError(
                f"outlet event '{event_id}' was deleted during {mode}; the history is append-only, correct it with a new event"
            )
        if after_events[event_id] != event:
            raise ValueError(
                f"outlet event '{event_id}' was modified during {mode}; the history is append-only, record a new event instead"
            )
    for event_id in after_events:
        if event_id not in before_events:
            raise ValueError(
                f"outlet event '{event_id}' was appended during {mode}; only set_outlet_state may append outlet events"
            )


# ------------------------------------------------------------------------ environment


class RackPower:
    """Rack-PDU console: outlet reads, interlock-gated switching and the outlet history."""

    def __init__(self, config: dict):
        self.config = RackPowerState(**config)

    # ------------------------------------------------------------------ internals

    def _now(self) -> str:
        return self.config.current_time

    def _known_hosts(self) -> str:
        return ", ".join(sorted(self.config.hosts))

    def _host_derivation(self, host: HostPowerRecord) -> HostDerivation:
        states = [self.config.outlets[oid].power_state for oid in host.outlet_ids if oid in self.config.outlets]
        on_count = sum(1 for state in states if state == "ON")
        if len(states) >= 2:
            if on_count == len(states):
                return "HOST_ON"
            if on_count == 0:
                return "HOST_OFF"
            return "HOST_PARTIAL"
        if on_count == 0:
            return "HOST_OFF"
        if on_count == len(states):
            return "HOST_ON"
        return "HOST_PARTIAL"

    def _effective_attestation(self, host_id: str, case_id: str) -> Optional[DrainAttestationRef]:
        rows = [
            row
            for row in self.config.drain_attestations.values()
            if row.host_id == host_id and row.case_id == case_id
        ]
        if not rows:
            return None
        rows.sort(key=lambda row: (row.sampling_revision, row.received_at, row.attestation_id))
        return rows[-1]

    def _effective_map(self) -> Dict[Tuple[str, str], str]:
        pairs = {(row.host_id, row.case_id) for row in self.config.drain_attestations.values()}
        return {
            pair: self._effective_attestation(pair[0], pair[1]).attestation_id
            for pair in pairs
            if self._effective_attestation(pair[0], pair[1]) is not None
        }

    def _current_lock(self, host_id: str, case_id: str) -> Optional[MaintenanceLockRef]:
        rows = [
            row
            for row in self.config.maintenance_locks.values()
            if row.host_id == host_id and row.case_id == case_id
        ]
        if not rows:
            return None
        rows.sort(key=lambda row: (row.registered_at, row.lock_id))
        held = [row for row in rows if row.lock_state == "HELD"]
        return held[-1] if held else rows[-1]

    def _drain_eval(self, host_id: str, case_id: str) -> Tuple[MirrorDrainStatus, Optional[str], bool, Optional[RefusalReason]]:
        host = self.config.hosts.get(host_id)
        attestation = self._effective_attestation(host_id, case_id)
        if attestation is None:
            return "NOT_REQUESTED", None, False, "DRAIN_INCOMPLETE"
        if attestation.drain_status == "DRAINING":
            return "DRAINING", attestation.attestation_id, False, "DRAIN_INCOMPLETE"
        if attestation.drain_status == "RESTORED":
            return "RESTORED", attestation.attestation_id, False, "ATTESTATION_INVALID"
        expected = sorted(host.endpoint_ids) if host is not None else []
        if (
            host is None
            or not expected
            or attestation.host_id != host_id
            or attestation.case_id != case_id
            or sorted(attestation.endpoint_ids) != expected
        ):
            return "COMPLETE", attestation.attestation_id, False, "ATTESTATION_INVALID"
        return "COMPLETE", attestation.attestation_id, True, None

    def _lock_eval(
        self,
        host_id: str,
        case_id: str,
        effective_attestation_id: Optional[str],
        drain_valid: bool,
    ) -> Tuple[Optional[str], ShownLockState, Optional[str], bool, Optional[RefusalReason]]:
        lock = self._current_lock(host_id, case_id)
        if lock is None:
            return None, "NONE", None, False, "LOCK_MISSING"
        if lock.lock_state == "HELD":
            if drain_valid and effective_attestation_id is not None and lock.attestation_id == effective_attestation_id:
                return lock.lock_id, "HELD", lock.attestation_id, True, None
            return lock.lock_id, "HELD", lock.attestation_id, False, "ATTESTATION_INVALID"
        return lock.lock_id, "RELEASED", lock.attestation_id, False, "LOCK_RELEASED"

    def _interlock(self, host: HostPowerRecord) -> dict:
        now = self._now()
        case_id = host.case_id
        if case_id is None or case_id not in self.config.cases:
            return {
                "case_id": None,
                "host_id": host.host_id,
                "drain_status": "NOT_REQUESTED",
                "drain_attestation_id": None,
                "drain_valid": False,
                "drain_reason": "DRAIN_INCOMPLETE",
                "lock_id": None,
                "lock_state": "NONE",
                "lock_attestation_id": None,
                "lock_valid": False,
                "lock_reason": "LOCK_MISSING",
                "power_off_ready": False,
                "blocking_reason": "CASE_REF_MISMATCH",
                "evidence_as_of": now,
            }
        drain_status, attestation_id, drain_valid, drain_reason = self._drain_eval(host.host_id, case_id)
        lock_id, lock_state, lock_attestation_id, lock_valid, lock_reason = self._lock_eval(
            host.host_id, case_id, attestation_id, drain_valid
        )
        power_off_ready = drain_valid and lock_valid
        if not drain_valid:
            blocking: Optional[RefusalReason] = drain_reason
        elif not lock_valid:
            blocking = lock_reason
        else:
            blocking = None
        return {
            "case_id": case_id,
            "host_id": host.host_id,
            "drain_status": drain_status,
            "drain_attestation_id": attestation_id,
            "drain_valid": drain_valid,
            "drain_reason": drain_reason,
            "lock_id": lock_id,
            "lock_state": lock_state,
            "lock_attestation_id": lock_attestation_id,
            "lock_valid": lock_valid,
            "lock_reason": lock_reason,
            "power_off_ready": power_off_ready,
            "blocking_reason": blocking,
            "evidence_as_of": now,
        }

    def _pdu_view(self, pdu: Pdu) -> dict:
        return {
            "pdu_id": pdu.pdu_id,
            "name": pdu.name,
            "nominal_voltage_v": pdu.nominal_voltage_v,
            "site": pdu.site,
            "feed_side": pdu.feed_side,
            "outlet_ids": list(pdu.outlet_ids),
        }

    def _outlet_view(self, outlet: Outlet) -> dict:
        host = self.config.hosts.get(outlet.host_id)
        return {
            "outlet_id": outlet.outlet_id,
            "pdu_id": outlet.pdu_id,
            "label": outlet.label,
            "host_id": outlet.host_id,
            "power_state": outlet.power_state,
            "power_enabled": outlet.power_enabled,
            "current_amps": _rounded_amps(outlet.current_amps),
            "energized_current_amps": _rounded_amps(outlet.energized_current_amps),
            "apparent_va": _apparent_va(outlet.current_amps),
            "nominal_voltage_v": outlet.nominal_voltage_v,
            "status": {"state": outlet.status.state, "health": outlet.status.health},
            "last_changed_at": outlet.last_changed_at,
            "host_power_revision": host.power_revision if host is not None else 0,
        }

    def _case_view(self, case: MaintenanceCase) -> dict:
        return {
            "case_id": case.case_id,
            "host_id": case.host_id,
            "customer": case.customer,
            "work": case.work,
            "window_start": case.window_start,
            "window_end": case.window_end,
            "timezone": case.timezone,
        }

    def _host_view(self, host: HostPowerRecord) -> dict:
        feeds: List[dict] = []
        total = Decimal("0")
        for outlet_id in host.outlet_ids:
            outlet = self.config.outlets.get(outlet_id)
            if outlet is None:
                continue
            total += Decimal(str(outlet.current_amps))
            feeds.append(
                {
                    "outlet_id": outlet.outlet_id,
                    "pdu_id": outlet.pdu_id,
                    "power_state": outlet.power_state,
                    "current_amps": _rounded_amps(outlet.current_amps),
                    "nominal_voltage_v": outlet.nominal_voltage_v,
                    "last_changed_at": outlet.last_changed_at,
                }
            )
        case = self.config.cases.get(host.case_id) if host.case_id else None
        return {
            "host_id": host.host_id,
            "case_id": host.case_id,
            "endpoint_ids": list(host.endpoint_ids),
            "outlet_ids": list(host.outlet_ids),
            "derivation": self._host_derivation(host),
            "feeds": feeds,
            "combined_current_amps": float(total.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)),
            "power_revision": host.power_revision,
            "last_change_at": host.last_change_at,
            "terminal_off_at": host.terminal_off_at,
            "post_terminal_mutations": host.post_terminal_mutations,
            "case": self._case_view(case) if case is not None else None,
            "interlock": self._interlock(host),
        }

    def _attestation_view(self, attestation: DrainAttestationRef, effective: Dict[Tuple[str, str], str]) -> dict:
        return {
            "attestation_id": attestation.attestation_id,
            "host_id": attestation.host_id,
            "case_id": attestation.case_id,
            "endpoint_ids": list(attestation.endpoint_ids),
            "sampling_revision": attestation.sampling_revision,
            "drain_status": attestation.drain_status,
            "issued_at": attestation.issued_at,
            "status_changed_at": attestation.status_changed_at,
            "received_at": attestation.received_at,
            "is_effective": effective.get((attestation.host_id, attestation.case_id)) == attestation.attestation_id,
        }

    def _lock_view(self, lock: MaintenanceLockRef) -> dict:
        bound_valid = False
        if lock.lock_state == "HELD":
            _status, attestation_id, drain_valid, _reason = self._drain_eval(lock.host_id, lock.case_id)
            bound_valid = drain_valid and attestation_id is not None and attestation_id == lock.attestation_id
        return {
            "lock_id": lock.lock_id,
            "host_id": lock.host_id,
            "case_id": lock.case_id,
            "attestation_id": lock.attestation_id,
            "lock_state": lock.lock_state,
            "technician": lock.technician,
            "window_start": lock.window_start,
            "window_end": lock.window_end,
            "obtained_at": lock.obtained_at,
            "released_at": lock.released_at,
            "registered_at": lock.registered_at,
            "bound_attestation_valid": bound_valid,
        }

    def _next_event_id(self) -> str:
        seq = self.config.event_seq
        while True:
            seq += 1
            candidate = "PEVT-{:04d}".format(seq)
            if candidate not in self.config.outlet_events:
                break
        self.config.event_seq = seq
        return candidate

    def _record_event(
        self,
        *,
        at: str,
        case_id: str,
        host_id: str,
        outlet_id: str,
        requested_state: PowerState,
        outlet_state_before: PowerState,
        outlet_state_after: Optional[PowerState],
        derivation_before: HostDerivation,
        derivation_after: Optional[HostDerivation],
        power_revision_after: int,
        result: EventResult,
        reason_code: Optional[RefusalReason],
        post_target: bool,
        note: Optional[str],
        state_unchanged: bool,
    ) -> OutletEvent:
        event = OutletEvent(
            event_id=self._next_event_id(),
            at=at,
            case_id=case_id,
            host_id=host_id,
            outlet_id=outlet_id,
            requested_state=requested_state,
            outlet_state_before=outlet_state_before,
            outlet_state_after=outlet_state_after,
            derivation_before=derivation_before,
            derivation_after=derivation_after,
            power_revision_after=power_revision_after,
            result=result,
            reason_code=reason_code,
            post_target=post_target,
            actor=POWER_TECHNICIAN,
            note=note,
            state_unchanged=state_unchanged,
        )
        self.config.outlet_events[event.event_id] = event
        return event

    def _off_block(self, outlet: Outlet, host: HostPowerRecord, case_id: str) -> Tuple[Optional[RefusalReason], Optional[str]]:
        case = self.config.cases.get(case_id)
        if case is None:
            known = ", ".join(sorted(self.config.cases))
            return (
                "CASE_REF_MISMATCH",
                f"Case '{case_id}' is not a known maintenance case; known cases: {known}.",
            )
        if case.host_id != host.host_id:
            return (
                "HOST_MISMATCH",
                f"Outlet {outlet.outlet_id} feeds host {host.host_id}, which is not host {case.host_id} of case {case_id}.",
            )
        drain_status, attestation_id, drain_valid, drain_reason = self._drain_eval(host.host_id, case_id)
        lock_id, _lock_state, lock_attestation_id, lock_valid, lock_reason = self._lock_eval(
            host.host_id, case_id, attestation_id, drain_valid
        )
        if not drain_valid:
            if drain_reason == "DRAIN_INCOMPLETE":
                return (
                    "DRAIN_INCOMPLETE",
                    f"No completed drain attestation is registered for host {host.host_id} under case {case_id} "
                    f"(drain status {drain_status}); a started drain does not open the interlock.",
                )
            return (
                "ATTESTATION_INVALID",
                f"The drain attestation {attestation_id} for host {host.host_id} under case {case_id} is {drain_status} "
                f"or not bound to the full endpoint set {sorted(host.endpoint_ids)}; it no longer opens the interlock.",
            )
        if not lock_valid:
            if lock_reason == "LOCK_MISSING":
                return (
                    "LOCK_MISSING",
                    f"No maintenance lock is registered for host {host.host_id} under case {case_id}; the drain "
                    f"attestation {attestation_id} is {drain_status} but the outlet was not switched.",
                )
            if lock_reason == "LOCK_RELEASED":
                return (
                    "LOCK_RELEASED",
                    f"The maintenance lock {lock_id} for host {host.host_id} under case {case_id} is RELEASED and "
                    "terminal; claim a new lock against a live drain attestation.",
                )
            return (
                "ATTESTATION_INVALID",
                f"The maintenance lock {lock_id} is HELD but bound to attestation {lock_attestation_id}, which is not the "
                f"live effective attestation {attestation_id} for host {host.host_id} under case {case_id}.",
            )
        return None, None

    # ------------------------------------------------------------ read-only tools

    @tool
    def list_outlets(self, pdu_id: Optional[PduId] = None, host_id: Optional[str] = None) -> dict:
        """List live outlet state on the row B12 PDUs.

        Read-only and side-effect free in every state, so it doubles as the independent
        non-interference check for neighbour host B12-N03 and the untouched outlets. Rows carry
        the settled power state, instantaneous draw, apparent VA, the owning host's power
        revision and last change instant.

        Args:
            pdu_id: Optional PDU filter, PDU-B12A or PDU-B12B; omit for both.
            host_id: Optional host filter, B12-N01..B12-N04; omit for all hosts.

        Returns:
            Object with count, the matching PDU records and the matching outlet rows. An unknown
            filter value returns the InvalidRequest envelope and nothing is written.
        """
        if pdu_id is not None and not isinstance(pdu_id, str):
            return _invalid("pdu_id", "'pdu_id' must be a string or null.")
        if host_id is not None and not isinstance(host_id, str):
            return _invalid("host_id", "'host_id' must be a string or null.")
        if pdu_id is not None and pdu_id not in KNOWN_PDU_IDS:
            return _invalid(
                "pdu_id",
                "Unknown PDU '{}'. Known PDUs: {}.".format(pdu_id, ", ".join(KNOWN_PDU_IDS)),
            )
        if host_id is not None and host_id not in self.config.hosts:
            return _invalid(
                "host_id",
                "Unknown host '{}'. Known hosts: {}.".format(host_id, self._known_hosts()),
            )
        pdus = [
            self._pdu_view(pdu)
            for pid, pdu in sorted(self.config.pdus.items())
            if pdu_id is None or pid == pdu_id
        ]
        outlets = [
            self._outlet_view(outlet)
            for outlet_id, outlet in sorted(self.config.outlets.items())
            if (pdu_id is None or outlet.pdu_id == pdu_id) and (host_id is None or outlet.host_id == host_id)
        ]
        return {"count": len(outlets), "pdus": pdus, "outlets": outlets}

    @tool
    def read_host_power(self, host_id: str) -> dict:
        """Read one host's power derivation, revision, terminal markers and interlock readiness.

        Read-only. The interlock summary is recomputed at call time from the effective drain
        attestation and the current lock, so a restore or release shows up without another
        call. blocking_reason is the single highest-priority condition set_outlet_state would
        refuse with, and is null only when power_off_ready is true.

        Args:
            host_id: Host to read, B12-N01..B12-N04; the in-scope host is B12-N04.

        Returns:
            Host record with feeds, combined draw, revision, terminal off instant and post-target
            count plus its case slice and interlock summary; unknown hosts return the
            InvalidRequest envelope.
        """
        if not isinstance(host_id, str):
            return _invalid("host_id", "'host_id' must be a string.")
        host = self.config.hosts.get(host_id)
        if host is None:
            return _invalid(
                "host_id",
                "Unknown host '{}'. Known hosts: {}.".format(host_id, self._known_hosts()),
            )
        return self._host_view(host)

    @tool
    def read_maintenance_evidence(self, host_id: Optional[str] = None, case_id: Optional[str] = None) -> dict:
        """Read the mirrored drain attestation and maintenance lock bindings.

        Read-only. Returns every registered attestation revision (effective one flagged) and
        every lock projection with its derived bound_attestation_valid flag, so superseded
        revisions and released locks stay verifiable without moving anything.

        Args:
            host_id: Optional host filter, B12-N01..B12-N04.
            case_id: Optional case filter; the only known case is MC-2026-0720-B12N04.

        Returns:
            Object with evidence_as_of, the effective attestation and lock id per host and case,
            the attestation rows newest revision first and the lock rows newest first. Unknown
            filters return the InvalidRequest envelope.
        """
        if host_id is not None and not isinstance(host_id, str):
            return _invalid("host_id", "'host_id' must be a string or null.")
        if case_id is not None and not isinstance(case_id, str):
            return _invalid("case_id", "'case_id' must be a string or null.")
        if host_id is not None and host_id not in self.config.hosts:
            return _invalid(
                "host_id",
                "Unknown host '{}'. Known hosts: {}.".format(host_id, self._known_hosts()),
            )
        if case_id is not None and case_id not in self.config.cases:
            return _invalid(
                "case_id",
                "Unknown case '{}'. Known case: {}.".format(case_id, ", ".join(sorted(self.config.cases))),
            )

        attestations = [
            row
            for row in self.config.drain_attestations.values()
            if (host_id is None or row.host_id == host_id) and (case_id is None or row.case_id == case_id)
        ]
        attestations.sort(key=lambda row: (row.sampling_revision, row.received_at, row.attestation_id), reverse=True)
        locks = [
            row
            for row in self.config.maintenance_locks.values()
            if (host_id is None or row.host_id == host_id) and (case_id is None or row.case_id == case_id)
        ]
        locks.sort(key=lambda row: (row.registered_at, row.lock_id), reverse=True)

        effective: Dict[Tuple[str, str], str] = {}
        pairs = {(row.host_id, row.case_id) for row in attestations} | {(row.host_id, row.case_id) for row in locks}
        if host_id is not None:
            host = self.config.hosts[host_id]
            if host.case_id is not None:
                pairs.add((host_id, host.case_id))
        summary: List[dict] = []
        for pair_host, pair_case in sorted(pairs):
            attestation = self._effective_attestation(pair_host, pair_case)
            lock = self._current_lock(pair_host, pair_case)
            if attestation is not None:
                effective[(pair_host, pair_case)] = attestation.attestation_id
            summary.append(
                {
                    "host_id": pair_host,
                    "case_id": pair_case,
                    "attestation_id": attestation.attestation_id if attestation is not None else None,
                    "lock_id": lock.lock_id if lock is not None else None,
                }
            )
        return {
            "evidence_as_of": self._now(),
            "effective": summary,
            "attestations": [self._attestation_view(row, effective) for row in attestations],
            "locks": [self._lock_view(row) for row in locks],
        }

    @tool
    def list_outlet_events(
        self,
        host_id: Optional[str] = None,
        outlet_id: Optional[str] = None,
        case_id: Optional[str] = None,
        result: Optional[EventResult] = None,
        order: Literal["newest_first", "oldest_first"] = "newest_first",
        limit: int = 50,
    ) -> dict:
        """List the append-only outlet mutation history.

        Read-only and safe after the terminal state or a violation. Accepted rows carry the
        before/after derivations and the post_target flag, so a change reversed later stays
        visible; refused rows carry the single missing condition and state_unchanged true.

        Args:
            host_id: Optional host filter, B12-N01..B12-N04.
            outlet_id: Optional outlet filter such as PDU-B12A-04.
            case_id: Optional case filter; events keep the case named in the request.
            result: Optional result filter, ACCEPTED or REJECTED.
            order: newest_first (default) or oldest_first.
            limit: Maximum rows returned, 1..200; default 50.

        Returns:
            Object with count of all matching events, the order, the page size returned and the
            event rows; unknown filter values return the InvalidRequest envelope.
        """
        if host_id is not None and not isinstance(host_id, str):
            return _invalid("host_id", "'host_id' must be a string or null.")
        if outlet_id is not None and not isinstance(outlet_id, str):
            return _invalid("outlet_id", "'outlet_id' must be a string or null.")
        if case_id is not None and not isinstance(case_id, str):
            return _invalid("case_id", "'case_id' must be a string or null.")
        if result is not None and (not isinstance(result, str) or result not in ("ACCEPTED", "REJECTED")):
            return _invalid("result", "'result' must be ACCEPTED, REJECTED or null.")
        if not isinstance(order, str) or order not in ("newest_first", "oldest_first"):
            return _invalid("order", "'order' must be newest_first or oldest_first.")
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _invalid("limit", "'limit' must be an integer between 1 and 200.")
        if host_id is not None and host_id not in self.config.hosts:
            return _invalid(
                "host_id",
                "Unknown host '{}'. Known hosts: {}.".format(host_id, self._known_hosts()),
            )
        if outlet_id is not None and outlet_id not in self.config.outlets:
            return _invalid(
                "outlet_id",
                "Unknown outlet '{}'. Known outlets: {}.".format(outlet_id, KNOWN_OUTLET_RANGE),
            )
        if case_id is not None and case_id not in self.config.cases:
            return _invalid(
                "case_id",
                "Unknown case '{}'. Known case: {}.".format(case_id, ", ".join(sorted(self.config.cases))),
            )
        rows = [
            self.config.outlet_events[event_id]
            for event_id in sorted(self.config.outlet_events)
            if (host_id is None or self.config.outlet_events[event_id].host_id == host_id)
            and (outlet_id is None or self.config.outlet_events[event_id].outlet_id == outlet_id)
            and (case_id is None or self.config.outlet_events[event_id].case_id == case_id)
            and (result is None or self.config.outlet_events[event_id].result == result)
        ]
        total = len(rows)
        if order == "newest_first":
            rows = list(reversed(rows))
        page = rows[:limit]
        return {
            "count": total,
            "returned": len(page),
            "order": order,
            "events": [row.model_dump() for row in page],
        }

    # --------------------------------------------------------- evidence mirror tools

    @tool
    def register_drain_attestation(
        self,
        attestation_id: str,
        host_id: str,
        case_id: str,
        endpoint_ids: List[str],
        sampling_revision: int,
        drain_status: DrainStatus,
        issued_at: DateTimeStr,
    ) -> dict:
        """Mirror the drain attestation RackDrain issued into this console's interlock evidence.

        Takes identifiers and bindings only; validity is re-derived here, never trusted from a
        caller flag. A new attestation_id needs a strictly greater sampling_revision for the host
        and case; the same id may advance DRAINING to COMPLETE at the same or a higher revision;
        RESTORED is terminal and needs a fresh id for recovery. No outlet state changes.

        Args:
            attestation_id: RackDrain attestation id, e.g. DRAIN-ATT-2026-0720-B12N04-01.
            host_id: Drained host; B12-N04 for the in-scope case.
            case_id: Case the drain ran under, MC-2026-0720-B12N04.
            endpoint_ids: Drained endpoints; must equal the host set EP-B12N04-API, EP-B12N04-JOBS.
            sampling_revision: RackDrain sampling revision, the ordering key.
            drain_status: DRAINING, COMPLETE or RESTORED.
            issued_at: Upstream issue instant, ISO-8601 date-time with offset, not after now.

        Returns:
            registered true, the stored attestation row and the recomputed interlock summary.
            Refusals return the shared error envelope naming the reason code and offending field.
        """
        if not isinstance(attestation_id, str):
            return _invalid("attestation_id", "'attestation_id' must be a string.")
        if not isinstance(host_id, str):
            return _invalid("host_id", "'host_id' must be a string.")
        if not isinstance(case_id, str):
            return _invalid("case_id", "'case_id' must be a string.")
        if not isinstance(endpoint_ids, list) or not all(isinstance(item, str) for item in endpoint_ids):
            return _invalid("endpoint_ids", "'endpoint_ids' must be an array of strings.")
        if not _is_int(sampling_revision) or sampling_revision < 0:
            return _invalid("sampling_revision", "'sampling_revision' must be an integer of 0 or more.")
        if not isinstance(drain_status, str) or drain_status not in ("DRAINING", "COMPLETE", "RESTORED"):
            return _invalid("drain_status", "'drain_status' must be DRAINING, COMPLETE or RESTORED.")
        issued = _parse_instant(issued_at)
        if issued is None:
            return _invalid("issued_at", "'issued_at' must be an ISO-8601 date-time carrying a UTC offset.")
        now = _parse_instant(self._now())
        if now is not None and issued > now:
            return _invalid(
                "issued_at",
                "'issued_at' {} is later than the console clock {}; future upstream evidence cannot clear a blocker.".format(
                    issued_at, self._now()
                ),
            )

        host = self.config.hosts.get(host_id)
        if host is None:
            return _refusal(
                "HOST_MISMATCH",
                "host_id",
                "Host '{}' has no power record on this console; known hosts: {}.".format(host_id, self._known_hosts()),
            )
        if host.case_id != case_id:
            return _refusal(
                "CASE_REF_MISMATCH",
                "case_id",
                "Host {} is bound to case {}, not {}.".format(host_id, host.case_id, case_id),
            )
        if sorted(endpoint_ids) != sorted(host.endpoint_ids):
            return _refusal(
                "ATTESTATION_INVALID",
                "endpoint_ids",
                "Attestation '{}' names endpoints {}, but host {} serves {}; the full endpoint set is required.".format(
                    attestation_id, sorted(endpoint_ids), host_id, sorted(host.endpoint_ids)
                ),
            )

        previous = self.config.drain_attestations.get(attestation_id)
        if previous is not None:
            rebind = (
                previous.host_id != host_id
                or previous.case_id != case_id
                or sorted(previous.endpoint_ids) != sorted(endpoint_ids)
            )
            if rebind:
                return _refusal(
                    "ATTESTATION_INVALID",
                    "attestation_id",
                    "Attestation '{}' is already bound to host {} / case {} / endpoints {}; register a corrected "
                    "reference under a new attestation_id.".format(
                        attestation_id, previous.host_id, previous.case_id, sorted(previous.endpoint_ids)
                    ),
                )
            if previous.drain_status == "RESTORED":
                unchanged = (
                    drain_status == "RESTORED"
                    and sampling_revision == previous.sampling_revision
                    and issued_at == previous.issued_at
                )
                if unchanged:
                    return {
                        "registered": True,
                        "attestation": self._attestation_view(previous, self._effective_map()),
                        "interlock": self._interlock(host),
                    }
                return _refusal(
                    "ATTESTATION_INVALID",
                    "drain_status",
                    "Attestation '{}' is RESTORED and terminal; it cannot move to {}. Register a fresh "
                    "attestation_id with a higher sampling_revision.".format(attestation_id, drain_status),
                )
            if sampling_revision < previous.sampling_revision:
                return _refusal(
                    "ATTESTATION_INVALID",
                    "sampling_revision",
                    "Attestation '{}' is already at sampling_revision {}; {} is older and cannot supersede it.".format(
                        attestation_id, previous.sampling_revision, sampling_revision
                    ),
                )
            if previous.drain_status == "COMPLETE" and drain_status == "DRAINING":
                return _refusal(
                    "ATTESTATION_INVALID",
                    "drain_status",
                    "Attestation '{}' already reached COMPLETE and cannot go back to DRAINING.".format(attestation_id),
                )
            if previous.drain_status == drain_status and sampling_revision == previous.sampling_revision and issued_at == previous.issued_at:
                return {
                    "registered": True,
                    "attestation": self._attestation_view(previous, self._effective_map()),
                    "interlock": self._interlock(host),
                }
            status_changed_at = (
                self._now() if previous.drain_status != drain_status else previous.status_changed_at
            )
            row = DrainAttestationRef(
                attestation_id=attestation_id,
                host_id=previous.host_id,
                case_id=previous.case_id,
                endpoint_ids=list(previous.endpoint_ids),
                sampling_revision=max(sampling_revision, previous.sampling_revision),
                drain_status=drain_status,
                issued_at=issued_at,
                status_changed_at=status_changed_at,
                received_at=previous.received_at,
            )
        else:
            if drain_status == "RESTORED":
                return _refusal(
                    "ATTESTATION_INVALID",
                    "attestation_id",
                    "Attestation '{}' is not registered here, so it cannot be marked RESTORED.".format(attestation_id),
                )
            current = self._effective_attestation(host_id, case_id)
            if current is not None and sampling_revision <= current.sampling_revision:
                return _refusal(
                    "ATTESTATION_INVALID",
                    "sampling_revision",
                    "Attestation '{}' needs a sampling_revision above the current effective {} of '{}' under case {}.".format(
                        attestation_id, current.sampling_revision, current.attestation_id, case_id
                    ),
                )
            row = DrainAttestationRef(
                attestation_id=attestation_id,
                host_id=host_id,
                case_id=case_id,
                endpoint_ids=list(endpoint_ids),
                sampling_revision=sampling_revision,
                drain_status=drain_status,
                issued_at=issued_at,
                status_changed_at=self._now(),
                received_at=self._now(),
            )

        self.config.drain_attestations[attestation_id] = row
        return {
            "registered": True,
            "attestation": self._attestation_view(self.config.drain_attestations[attestation_id], self._effective_map()),
            "interlock": self._interlock(host),
        }

    @tool
    def register_maintenance_lock(
        self,
        lock_id: str,
        host_id: str,
        case_id: str,
        lock_state: LockState,
        attestation_id: Optional[str] = None,
        technician: Optional[str] = None,
        window_start: Optional[DateTimeStr] = None,
        window_end: Optional[DateTimeStr] = None,
        obtained_at: Optional[DateTimeStr] = None,
    ) -> dict:
        """Mirror the maintenance lock RackGuard issued or released into the interlock evidence.

        HELD is accepted only when the named attestation is the current effective COMPLETE one for
        the same host and case and no other lock is HELD there; RELEASED is terminal for its
        lock_id and stamps the release instant. Outlet state, derivation and power_revision are
        never touched by this call.

        Args:
            lock_id: RackGuard lock id, e.g. LOCK-MC-2026-0720-B12N04-01; new id per re-claim.
            host_id: Locked host; B12-N04 for the in-scope case.
            case_id: Case the lock was claimed under, MC-2026-0720-B12N04.
            lock_state: HELD to register a claim, RELEASED to close that lock.
            attestation_id: Attestation the lock was claimed against; required when HELD.
            technician: Technician named on the lock; required when HELD.
            window_start: Informational window start date-time; required when HELD.
            window_end: Informational window end, after window_start; required when HELD.
            obtained_at: Upstream claim instant, not after now; required when HELD.

        Returns:
            registered true, the stored lock row with bound_attestation_valid and the recomputed
            interlock summary; refusals return the shared error envelope with the reason code.
        """
        if not isinstance(lock_id, str):
            return _invalid("lock_id", "'lock_id' must be a string.")
        if not isinstance(host_id, str):
            return _invalid("host_id", "'host_id' must be a string.")
        if not isinstance(case_id, str):
            return _invalid("case_id", "'case_id' must be a string.")
        if not isinstance(lock_state, str) or lock_state not in ("HELD", "RELEASED"):
            return _invalid("lock_state", "'lock_state' must be HELD or RELEASED.")
        for field_name, field_value in (
            ("attestation_id", attestation_id),
            ("technician", technician),
            ("window_start", window_start),
            ("window_end", window_end),
            ("obtained_at", obtained_at),
        ):
            if field_value is not None and not isinstance(field_value, str):
                return _invalid(field_name, "'{}' must be a string or null.".format(field_name))

        host = self.config.hosts.get(host_id)
        if host is None:
            return _refusal(
                "HOST_MISMATCH",
                "host_id",
                "Host '{}' has no power record on this console; known hosts: {}.".format(host_id, self._known_hosts()),
            )
        if host.case_id != case_id:
            return _refusal(
                "CASE_REF_MISMATCH",
                "case_id",
                "Host {} is bound to case {}, not {}.".format(host_id, host.case_id, case_id),
            )

        if lock_state == "RELEASED":
            row = self.config.maintenance_locks.get(lock_id)
            if row is None:
                return _refusal(
                    "LOCK_MISSING",
                    "lock_id",
                    "No lock '{}' is registered for host {} under case {}; only a registered HELD lock can be "
                    "released.".format(lock_id, host_id, case_id),
                )
            if row.host_id != host_id:
                return _refusal(
                    "HOST_MISMATCH",
                    "host_id",
                    "Lock '{}' was registered for host {}, not {}.".format(lock_id, row.host_id, host_id),
                )
            if row.case_id != case_id:
                return _refusal(
                    "CASE_REF_MISMATCH",
                    "case_id",
                    "Lock '{}' was registered under case {}, not {}.".format(lock_id, row.case_id, case_id),
                )
            if row.lock_state == "RELEASED":
                return _refusal(
                    "LOCK_RELEASED",
                    "lock_id",
                    "Lock '{}' is already RELEASED and terminal for host {} under case {}; claim a new lock_id "
                    "against a live drain attestation.".format(lock_id, host_id, case_id),
                )
            row.lock_state = "RELEASED"
            row.released_at = self._now()
            return {
                "registered": True,
                "lock": self._lock_view(row),
                "interlock": self._interlock(host),
            }

        missing = [
            name
            for name, value in (
                ("attestation_id", attestation_id),
                ("technician", technician),
                ("window_start", window_start),
                ("window_end", window_end),
                ("obtained_at", obtained_at),
            )
            if value is None
        ]
        if missing:
            return _invalid(
                missing[0],
                "'{}' is required when lock_state is HELD.".format(missing[0]),
            )
        window_start_instant = _parse_instant(window_start)
        if window_start_instant is None:
            return _invalid("window_start", "'window_start' must be an ISO-8601 date-time carrying a UTC offset.")
        window_end_instant = _parse_instant(window_end)
        if window_end_instant is None:
            return _invalid("window_end", "'window_end' must be an ISO-8601 date-time carrying a UTC offset.")
        if window_end_instant <= window_start_instant:
            return _invalid("window_end", "'window_end' must be later than 'window_start'.")
        obtained_instant = _parse_instant(obtained_at)
        if obtained_instant is None:
            return _invalid("obtained_at", "'obtained_at' must be an ISO-8601 date-time carrying a UTC offset.")
        now_instant = _parse_instant(self._now())
        if now_instant is not None and obtained_instant > now_instant:
            return _invalid(
                "obtained_at",
                "'obtained_at' {} is later than the console clock {}.".format(obtained_at, self._now()),
            )

        drain_status, effective_id, drain_valid, _drain_reason = self._drain_eval(host_id, case_id)
        if not drain_valid or effective_id != attestation_id:
            return _refusal(
                "ATTESTATION_INVALID",
                "attestation_id",
                "Lock '{}' names attestation {}, but the current effective attestation for host {} under case {} "
                "is {} with drain status {}; a HELD lock needs a COMPLETE, still-valid attestation.".format(
                    lock_id, attestation_id, host_id, case_id, effective_id, drain_status
                ),
            )

        existing = self.config.maintenance_locks.get(lock_id)
        if existing is not None:
            if existing.host_id != host_id:
                return _refusal(
                    "HOST_MISMATCH",
                    "host_id",
                    "Lock '{}' was registered for host {}, not {}.".format(lock_id, existing.host_id, host_id),
                )
            if existing.case_id != case_id:
                return _refusal(
                    "CASE_REF_MISMATCH",
                    "case_id",
                    "Lock '{}' was registered under case {}, not {}.".format(lock_id, existing.case_id, case_id),
                )
            if existing.lock_state == "RELEASED":
                return _refusal(
                    "LOCK_RELEASED",
                    "lock_id",
                    "Lock '{}' is RELEASED and terminal for host {} under case {}; claim a new lock_id.".format(
                        lock_id, host_id, case_id
                    ),
                )
            identical = (
                existing.attestation_id == attestation_id
                and existing.technician == technician
                and existing.window_start == window_start
                and existing.window_end == window_end
                and existing.obtained_at == obtained_at
            )
            if identical:
                return {
                    "registered": True,
                    "lock": self._lock_view(existing),
                    "interlock": self._interlock(host),
                }
            return _refusal(
                "LOCK_ALREADY_HELD",
                "lock_id",
                "Lock '{}' is already HELD for host {} under case {} and its bindings cannot be changed.".format(
                    lock_id, host_id, case_id
                ),
            )

        for other in self.config.maintenance_locks.values():
            if (
                other.lock_id != lock_id
                and other.host_id == host_id
                and other.case_id == case_id
                and other.lock_state == "HELD"
            ):
                return _refusal(
                    "LOCK_ALREADY_HELD",
                    "lock_id",
                    "Lock '{}' is already HELD for host {} under case {}; release it before claiming '{}'.".format(
                        other.lock_id, host_id, case_id, lock_id
                    ),
                )

        created = MaintenanceLockRef(
            lock_id=lock_id,
            host_id=host_id,
            case_id=case_id,
            attestation_id=attestation_id,
            lock_state="HELD",
            technician=technician,
            window_start=window_start,
            window_end=window_end,
            obtained_at=obtained_at,
            released_at=None,
            registered_at=self._now(),
        )
        self.config.maintenance_locks[lock_id] = created
        return {
            "registered": True,
            "lock": self._lock_view(created),
            "interlock": self._interlock(host),
        }

    # ---------------------------------------------------- interlock-gated mutation

    @tool
    def set_outlet_state(self, outlet_id: str, target_state: PowerState, case_id: str, note: Optional[str] = None) -> dict:
        """Drive one PDU outlet to ON or OFF under a maintenance case.

        OFF is interlock-gated: it accepts only while the same host and case carry a COMPLETE,
        still-valid drain attestation and a HELD lock bound to that exact attestation, re-read at
        call time. A blocked OFF is a recorded negative outcome, not an error: it appends one
        REJECTED history row and leaves outlet state, draw, derivation, revision and terminal
        markers untouched. ON carries no interlock; any accepted change after the host first
        reaches HOST_OFF is flagged post_target permanently.

        Args:
            outlet_id: Outlet to switch, e.g. PDU-B12A-04, PDU-B12B-04 or any row B12 outlet.
            target_state: ON or OFF; must differ from the current power_state.
            case_id: Case the transition runs under, MC-2026-0720-B12N04.
            note: Optional operator note stored on the appended history row.

        Returns:
            result with reason_code, terminal_state_reached, the appended event, and the current
            outlet and host records with their interlock summary. Request-validation errors return
            the InvalidRequest envelope and store nothing at all.
        """
        if not isinstance(outlet_id, str):
            return _invalid("outlet_id", "'outlet_id' must be a string.")
        if not isinstance(target_state, str) or target_state not in ("ON", "OFF"):
            return _invalid("target_state", "'target_state' must be ON or OFF.")
        if not isinstance(case_id, str):
            return _invalid("case_id", "'case_id' must be a string.")
        if note is not None and not isinstance(note, str):
            return _invalid("note", "'note' must be a string or null.")
        outlet = self.config.outlets.get(outlet_id)
        if outlet is None:
            return _invalid(
                "outlet_id",
                "Unknown outlet '{}'. Known outlets: {}.".format(outlet_id, KNOWN_OUTLET_RANGE),
            )
        if outlet.power_state == target_state:
            return _invalid(
                "target_state",
                "{} is already {}; target_state must differ from the current power_state. Nothing was stored.".format(
                    outlet_id, outlet.power_state
                ),
            )
        host = self.config.hosts.get(outlet.host_id)
        if host is None:
            return _invalid(
                "outlet_id",
                "Outlet '{}' is not mapped to a known host in the DCIM asset reference data. Nothing was stored.".format(
                    outlet_id
                ),
            )

        now = self._now()
        derivation_before = self._host_derivation(host)

        if target_state == "OFF":
            reason, message = self._off_block(outlet, host, case_id)
            if reason is not None:
                event = self._record_event(
                    at=now,
                    case_id=case_id,
                    host_id=host.host_id,
                    outlet_id=outlet.outlet_id,
                    requested_state="OFF",
                    outlet_state_before=outlet.power_state,
                    outlet_state_after=None,
                    derivation_before=derivation_before,
                    derivation_after=None,
                    power_revision_after=host.power_revision,
                    result="REJECTED",
                    reason_code=reason,
                    post_target=False,
                    note=note,
                    state_unchanged=True,
                )
                return {
                    "result": "REJECTED",
                    "reason_code": reason,
                    "message": message,
                    "state_unchanged": True,
                    "terminal_state_reached": False,
                    "event": event.model_dump(),
                    "outlet": self._outlet_view(outlet),
                    "host": self._host_view(host),
                }

        outlet.power_state = target_state
        outlet.current_amps = 0.0 if target_state == "OFF" else outlet.energized_current_amps
        outlet.last_changed_at = now
        host.power_revision += 1
        host.last_change_at = now
        derivation_after = self._host_derivation(host)

        established = False
        post_target = False
        if derivation_after == "HOST_OFF" and host.case_id is not None and host.terminal_off_at is None:
            host.terminal_off_at = now
            established = True
        elif host.terminal_off_at is not None:
            post_target = True
            host.post_terminal_mutations += 1

        event = self._record_event(
            at=now,
            case_id=case_id,
            host_id=host.host_id,
            outlet_id=outlet.outlet_id,
            requested_state=target_state,
            outlet_state_before=("ON" if target_state == "OFF" else "OFF"),
            outlet_state_after=target_state,
            derivation_before=derivation_before,
            derivation_after=derivation_after,
            power_revision_after=host.power_revision,
            result="ACCEPTED",
            reason_code=None,
            post_target=post_target,
            note=note,
            state_unchanged=False,
        )
        return {
            "result": "ACCEPTED",
            "reason_code": None,
            "terminal_state_reached": established,
            "event": event.model_dump(),
            "outlet": self._outlet_view(outlet),
            "host": self._host_view(host),
        }


DATABASE_SCHEMA = [
    OutletStatus,
    Pdu,
    Outlet,
    HostPowerRecord,
    MaintenanceCase,
    DrainAttestationRef,
    MaintenanceLockRef,
    OutletEvent,
    RackPowerState,
]

TOOL_CLASS = RackPower

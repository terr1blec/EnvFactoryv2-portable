"""RackDrain - traffic-desk member of the ServerRackOps ecosystem.

Owns the load-balancer upstream zone POOL-B12 for host B12-N04: per-endpoint
traffic, the drain record for maintenance case MC-2026-0720-B12N04, the
invalidatable drain attestation consumed by downstream lock/power interlocks and
an append-only drain event history.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

POOL_REF = "POOL-B12"
TARGET_HOST = "B12-N04"
NEIGHBOUR_HOST = "B12-N03"
IN_FORCE_CASE = "MC-2026-0720-B12N04"
NEIGHBOUR_CASE = "MC-2026-0719-B12N03"
OPERATOR_NAME = "Rosa Lindqvist"
OPERATOR_DESK = "traffic desk"
SITE = "Meridian Data Centers, Ashburn campus, Building B, row B12"
TIME_ZONE = "America/New_York"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
WINDOW_SECONDS = 300
IN_FLIGHT_GRACE_SECONDS = 60
UTC = timezone.utc
BASELINE_AT = datetime(2026, 7, 20, 14, 0, 0, tzinfo=UTC)

DrainState = Literal["NOT_REQUESTED", "DRAINING", "COMPLETE", "RESTORED"]
EventType = Literal[
    "DRAIN_STARTED",
    "SAMPLE_RECORDED",
    "DRAIN_COMPLETED",
    "ATTESTATION_ISSUED",
    "ATTESTATION_INVALIDATED",
    "SERVICE_RESTORED",
]
InvalidationCause = Literal["SERVICE_RESTORED"]
QualifierCode = Literal["TRAFFIC_PRESENT", "IN_FLIGHT_PRESENT"]
PeerState = Literal["up", "draining", "down", "unhealthy", "unavailable", "checking"]

AUTHORING_POLICY = {
    "seed": ["/operator", "/pools", "/endpoints", "/cases"],
    "advance": ["/endpoints"],
    "protected": [
        "/current_time",
        "/event_seq",
        "/drains",
        "/samples",
        "/attestations",
        "/events",
        "/endpoints/*/drain",
    ],
    "collections": {
        "/pools": {"key": "pool_ref"},
        "/endpoints": {"key": "endpoint_ref"},
        "/cases": {"key": "case_ref"},
    },
}


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_instant(value: str) -> Optional[datetime]:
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
    return parsed.astimezone(UTC)


def _drain_key(host_ref: str, case_ref: str) -> str:
    return "{}|{}".format(host_ref, case_ref)


def _refusal_errors(code: str, message: str, errors: List[Dict[str, str]], status: int = 422) -> dict:
    return {"error": {"code": code, "message": message, "status": status, "errors": list(errors)}}


def _refusal(code: str, message: str, field: str, reason: str, status: int = 422) -> dict:
    return _refusal_errors(code, message, [{"field": field, "reason": reason}], status)


def _invalid_argument(field: str, reason: str) -> dict:
    return _refusal("INVALID_ARGUMENT", "{}: {}.".format(field, reason), field, reason, 400)


class OperatorContext(BaseModel):
    name: str = Field(description="Signed-in traffic-desk engineer, recorded as actor on every mutation.")
    desk: str = Field(default=OPERATOR_DESK, description="Operating desk, display only.")
    site: str = Field(default=SITE, description="Site, display only.")
    time_zone: str = Field(default=TIME_ZONE, description="Presentation time zone; stored instants stay UTC.")


class MaintenanceCaseRef(BaseModel):
    case_ref: str = Field(description="Business key, e.g. MC-2026-0720-B12N04.")
    host_ref: str = Field(description="The single host this case authorizes.")
    customer: str = Field(description="Colocation customer, display only.")
    work: str = Field(description="Approved work description, display only.")
    window_start: str = Field(description="UTC start of the approved maintenance window.")
    window_end: str = Field(description="UTC end of the approved maintenance window.")
    approval_status: Literal["APPROVED", "CLOSED"] = Field(
        description="Only APPROVED permits start_drain for this host and case."
    )


class Pool(BaseModel):
    pool_ref: str = Field(description="Pool key, POOL-B12.")
    zone: str = Field(description="NGINX Plus upstream zone name, POOL-B12.")
    keepalive: int = Field(default=32, ge=0, description="Configured keepalive connections, display only.")
    zombies: int = Field(default=0, ge=0, description="Zombie peers, display only.")
    state: PeerState = Field(default="up", description="Source-shaped upstream roll-up state, display only.")
    endpoint_refs: List[str] = Field(
        default_factory=list, description="Ordered stable endpoint keys of the peers in this pool."
    )


class Endpoint(BaseModel):
    endpoint_ref: str = Field(description="Stable simulator-local key used everywhere instead of the source id.")
    id: int = Field(ge=0, description="Upstream-local NGINX Plus server id; never a business key.")
    host_ref: str = Field(description="Host the peer serves, B12-N04 or B12-N03.")
    role: Literal["API", "JOBS"] = Field(description="Endpoint kind, display and ordering only.")
    server: str = Field(description="address:port of the peer.")
    backup: bool = Field(default=False, description="Source peer flag, display only.")
    weight: int = Field(default=1, ge=1, description="Source peer weight, display only.")
    max_conns: int = Field(default=0, ge=0, description="Source peer connection cap, 0 meaning unlimited.")
    drain: bool = Field(
        default=False,
        description="Settable source peer flag: true excludes the peer from new load balancing while "
        "in-flight requests finish. Only start_drain and restore_service move it.",
    )
    base_active: int = Field(ge=0, description="In-flight requests the peer carries while it is serving.")
    base_requests: int = Field(
        ge=0, description="Cumulative client requests already counted at the 2026-07-20T14:00:00Z baseline."
    )
    rate_per_second: float = Field(
        ge=0.0, description="Simulated steady-state serving rate in requests per second while not draining."
    )


class DrainRecord(BaseModel):
    host_ref: str = Field(description="Host this drain covers.")
    case_ref: str = Field(description="Maintenance case the drain is performed under.")
    state: DrainState = Field(description="Shared drain state; only COMPLETE with a valid attestation is consumable.")
    drain_revision: int = Field(ge=0, description="Incremented by 1 on every accepted start_drain.")
    sampling_revision: int = Field(ge=0, description="Incremented by 1 on every recorded sample of this revision.")
    endpoint_set: List[str] = Field(default_factory=list, description="Exact endpoint refs the start drained.")
    started_at: Optional[str] = Field(default=None, description="UTC instant of the current drain start.")
    started_by: Optional[str] = Field(default=None, description="Actor recorded on the start.")
    start_reason: Optional[str] = Field(default=None, description="Optional operator reason supplied to start_drain.")
    completed_at: Optional[str] = Field(default=None, description="UTC instant complete_drain accepted the evidence.")
    last_sampled_at: Optional[str] = Field(default=None, description="Monotonicity floor for the next sample.")
    qualifying_run: List[str] = Field(
        default_factory=list, description="Consecutive qualifying sample refs ending at the latest sample."
    )
    current_attestation_ref: Optional[str] = Field(
        default=None, description="Most recently issued attestation for this record, valid or not."
    )
    restored_at: Optional[str] = Field(default=None, description="UTC instant of the most recent accepted restore.")
    restored_by: Optional[str] = Field(default=None, description="Actor recorded on the most recent restore.")
    restore_reason: Optional[str] = Field(default=None, description="Required reason of the most recent restore.")


class QualifyingReason(BaseModel):
    endpoint_ref: str = Field(description="Endpoint the qualifier applies to.")
    code: QualifierCode = Field(description="TRAFFIC_PRESENT or IN_FLIGHT_PRESENT.")
    detail: str = Field(description="Observed value that blocked the sample.")


class EndpointObservation(BaseModel):
    endpoint_ref: str = Field(description="Endpoint measured.")
    requests_per_second: float = Field(ge=0.0, description="Derived five-minute average, one decimal.")
    in_flight_requests: int = Field(ge=0, description="In-flight request count at the sample instant.")
    requests_cumulative: int = Field(ge=0, description="Cumulative client requests at the sample instant.")


class ObservedEndpoint(BaseModel):
    endpoint_ref: str = Field(description="Endpoint the zero-traffic evidence applies to.")
    requests_per_second: float = Field(ge=0.0, description="Observed five-minute average requests per second.")
    in_flight_requests: int = Field(ge=0, description="Observed in-flight request count.")


class EventChange(BaseModel):
    endpoint_ref: str = Field(description="Endpoint whose peer flag moved.")
    drain_from: bool = Field(description="Peer drain flag before the accepted action.")
    drain_to: bool = Field(description="Peer drain flag after the accepted action.")
    state_from: PeerState = Field(description="Derived peer state before the accepted action.")
    state_to: PeerState = Field(description="Derived peer state after the accepted action.")


class EventDetail(BaseModel):
    endpoint_set: List[str] = Field(default_factory=list, description="Endpoints covered by the event.")
    changes: List[EventChange] = Field(default_factory=list, description="Per-endpoint peer flag changes.")
    note: Optional[str] = Field(default=None, description="Short structured note, e.g. an invalidation cause.")


class TrafficSample(BaseModel):
    sample_ref: str = Field(description="TS-case_ref-Rdrain_revision-Ssampling_revision.")
    host_ref: str = Field(description="Host sampled.")
    case_ref: str = Field(description="Case the sample was taken under.")
    drain_revision: int = Field(ge=1, description="Drain attempt the sample belongs to.")
    sampling_revision: int = Field(ge=1, description="Per-sample sequence number within the drain revision.")
    sampled_at: str = Field(description="UTC instant the sample was taken.")
    window_start: str = Field(description="sampled_at minus 300 s, start of the measurement window.")
    window_end: str = Field(description="Equal to sampled_at, end of the measurement window.")
    per_endpoint: List[EndpointObservation] = Field(default_factory=list, description="One row per drained endpoint.")
    qualifying: bool = Field(description="True only when every endpoint shows 0.0 requests/s and 0 in flight.")
    qualifying_reasons: List[QualifyingReason] = Field(
        default_factory=list, description="Empty when qualifying, otherwise the blocking qualifiers."
    )
    sampled_by: str = Field(description="Actor recorded on the sample.")


class DrainAttestation(BaseModel):
    attestation_ref: str = Field(description="DA-case_ref-Rdrain_revision-Ssampling_revision; the downstream identifier.")
    case_ref: str = Field(description="Case the attestation is bound to.")
    host_ref: str = Field(description="Host the attestation is bound to.")
    pool_ref: str = Field(description="Pool the drained endpoints belong to.")
    endpoint_set: List[str] = Field(default_factory=list, description="Exact drained and observed endpoint refs.")
    drain_revision: int = Field(ge=1, description="Drain attempt that produced the evidence.")
    sampling_revision: int = Field(ge=1, description="sampling_revision of the later evidence sample.")
    sample_refs: List[str] = Field(default_factory=list, description="The two qualifying sample refs, earlier first.")
    observed: List[ObservedEndpoint] = Field(default_factory=list, description="Zero-traffic evidence roll-up.")
    issued_at: str = Field(description="UTC instant complete_drain issued the attestation.")
    issued_by: str = Field(description="Actor recorded on issuance.")
    invalidated_at: Optional[str] = Field(default=None, description="UTC instant of invalidation; null while never invalidated.")
    invalidation_cause: Optional[InvalidationCause] = Field(
        default=None,
        description="SERVICE_RESTORED once invalidated, null otherwise; a ref never becomes valid again.",
    )
    invalidation_reason: Optional[str] = Field(
        default=None, description="Operator restore reason carried on the invalidation, null otherwise."
    )


class DrainEvent(BaseModel):
    seq: int = Field(ge=1, description="Monotonic sequence number across the whole member.")
    at: str = Field(description="UTC instant of the accepted action.")
    actor: str = Field(description="Operator who performed the action.")
    event_type: EventType = Field(description="Which accepted action the row records.")
    host_ref: str = Field(description="Host the event concerns.")
    case_ref: str = Field(description="Case the event concerns.")
    drain_revision: int = Field(ge=0, description="Drain attempt in force when the event was appended.")
    attestation_ref: Optional[str] = Field(default=None, description="Attestation issued or invalidated by the event.")
    reason: Optional[str] = Field(default=None, description="Operator reason or invalidation cause.")
    detail: EventDetail = Field(default_factory=EventDetail, description="Structured change detail.")


def _default_operator() -> OperatorContext:
    return OperatorContext(name=OPERATOR_NAME, desk=OPERATOR_DESK, site=SITE, time_zone=TIME_ZONE)


def _seed_pools() -> Dict[str, Pool]:
    return {
        POOL_REF: Pool(
            pool_ref=POOL_REF,
            zone=POOL_REF,
            keepalive=32,
            zombies=0,
            state="up",
            endpoint_refs=[
                "EP-B12N04-API",
                "EP-B12N04-JOBS",
                "EP-B12N03-API",
                "EP-B12N03-JOBS",
            ],
        )
    }


def _seed_endpoints() -> Dict[str, Endpoint]:
    rows = [
        Endpoint(
            endpoint_ref="EP-B12N04-API",
            id=2,
            host_ref=TARGET_HOST,
            role="API",
            server="10.42.12.23:8080",
            base_active=6,
            base_requests=43011,
            rate_per_second=142.6,
        ),
        Endpoint(
            endpoint_ref="EP-B12N04-JOBS",
            id=3,
            host_ref=TARGET_HOST,
            role="JOBS",
            server="10.42.12.24:8081",
            base_active=2,
            base_requests=2508,
            rate_per_second=8.4,
        ),
        Endpoint(
            endpoint_ref="EP-B12N03-API",
            id=0,
            host_ref=NEIGHBOUR_HOST,
            role="API",
            server="10.42.12.13:8080",
            base_active=5,
            base_requests=41882,
            rate_per_second=138.2,
        ),
        Endpoint(
            endpoint_ref="EP-B12N03-JOBS",
            id=1,
            host_ref=NEIGHBOUR_HOST,
            role="JOBS",
            server="10.42.12.14:8081",
            base_active=2,
            base_requests=2463,
            rate_per_second=8.1,
        ),
    ]
    return {row.endpoint_ref: row for row in rows}


def _seed_cases() -> Dict[str, MaintenanceCaseRef]:
    rows = [
        MaintenanceCaseRef(
            case_ref=IN_FORCE_CASE,
            host_ref=TARGET_HOST,
            customer="Alderway Payments",
            work="NIC riser replacement",
            window_start="2026-07-20T14:00:00Z",
            window_end="2026-07-20T18:00:00Z",
            approval_status="APPROVED",
        ),
        MaintenanceCaseRef(
            case_ref=NEIGHBOUR_CASE,
            host_ref=NEIGHBOUR_HOST,
            customer="Alderway Payments",
            work="NIC riser replacement",
            window_start="2026-07-19T14:00:00Z",
            window_end="2026-07-19T18:00:00Z",
            approval_status="CLOSED",
        ),
    ]
    return {row.case_ref: row for row in rows}


class RackDrainState(BaseModel):
    current_time: str = Field(
        default=OPENING_INSTANT,
        description="Shared clock, ISO-8601 UTC. Advanced only by the runtime, never by a tool.",
    )
    operator: OperatorContext = Field(default_factory=_default_operator, description="Signed-in traffic-desk operator.")
    pools: Dict[str, Pool] = Field(default_factory=_seed_pools, description="Upstream pools keyed by pool_ref.")
    endpoints: Dict[str, Endpoint] = Field(default_factory=_seed_endpoints, description="Upstream peers keyed by endpoint_ref.")
    cases: Dict[str, MaintenanceCaseRef] = Field(default_factory=_seed_cases, description="Case copies keyed by case_ref.")
    drains: Dict[str, DrainRecord] = Field(default_factory=dict, description="Drain records keyed by host|case.")
    samples: Dict[str, TrafficSample] = Field(default_factory=dict, description="Immutable samples keyed by sample_ref.")
    attestations: Dict[str, DrainAttestation] = Field(
        default_factory=dict, description="Attestations keyed by attestation_ref."
    )
    events: Dict[str, DrainEvent] = Field(default_factory=dict, description="Append-only events keyed by str(seq).")
    event_seq: int = Field(default=0, ge=0, description="Highest drain event sequence number issued.")


class RackDrain:
    """Traffic-desk environment: drain attestations for host B12-N04."""

    def __init__(self, config: dict):
        self.config = RackDrainState(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        return parsed if parsed is not None else BASELINE_AT

    def _commit(self, draft: RackDrainState) -> None:
        self.config = RackDrainState.model_validate(draft.model_dump())

    def _pool(self, state: RackDrainState) -> Optional[Pool]:
        return state.pools.get(POOL_REF)

    def _host_endpoints(self, state: RackDrainState, host_ref: str) -> List[str]:
        pool = self._pool(state)
        refs = list(pool.endpoint_refs) if pool is not None else []
        return sorted(
            ref for ref in refs if ref in state.endpoints and state.endpoints[ref].host_ref == host_ref
        )

    def _resolve_case(self, state: RackDrainState, case_ref: str, host_ref: str):
        case = state.cases.get(case_ref)
        if case is None:
            return None, _refusal(
                "CASE_REF_MISMATCH",
                "No maintenance case {} is known to RackDrain.".format(case_ref),
                "case_ref",
                "unknown case_ref",
            )
        if case.host_ref != host_ref:
            return None, _refusal(
                "HOST_MISMATCH",
                "The drain request names host {} but case {} authorizes host {}.".format(
                    host_ref, case_ref, case.host_ref
                ),
                "host_ref",
                "case_ref {} is bound to {}".format(case_ref, case.host_ref),
            )
        return case, None

    def _intervals(self, state: RackDrainState, endpoint_ref: str) -> List[List[Optional[datetime]]]:
        spans: List[List[Optional[datetime]]] = []
        for key in sorted(state.events, key=lambda k: state.events[k].seq):
            event = state.events[key]
            if endpoint_ref not in event.detail.endpoint_set:
                continue
            at = _parse_instant(event.at)
            if at is None:
                continue
            if event.event_type == "DRAIN_STARTED":
                spans.append([at, None])
            elif event.event_type == "SERVICE_RESTORED":
                for span in spans:
                    if span[1] is None:
                        span[1] = at
        return spans

    def _serving_seconds(
        self, state: RackDrainState, endpoint: Endpoint, start: datetime, end: datetime
    ) -> float:
        total = (end - start).total_seconds()
        if total <= 0:
            return 0.0
        drained = 0.0
        for span_start, span_end in self._intervals(state, endpoint.endpoint_ref):
            if span_start is None:
                continue
            close = span_end if span_end is not None else end
            low = max(span_start, start)
            high = min(close, end)
            if high > low:
                drained += (high - low).total_seconds()
        return max(0.0, total - drained)

    def _in_flight(self, state: RackDrainState, endpoint: Endpoint, at: datetime) -> int:
        for span_start, span_end in self._intervals(state, endpoint.endpoint_ref):
            if span_start is None:
                continue
            if span_start <= at and (span_end is None or at < span_end):
                elapsed = (at - span_start).total_seconds()
                return endpoint.base_active if elapsed < IN_FLIGHT_GRACE_SECONDS else 0
        return endpoint.base_active

    def _metrics(self, state: RackDrainState, endpoint: Endpoint, at: datetime):
        window_start = at - timedelta(seconds=WINDOW_SECONDS)
        serving = self._serving_seconds(state, endpoint, window_start, at)
        gain = endpoint.rate_per_second * serving
        rate = round(gain / WINDOW_SECONDS, 1) if gain > 0 else 0.0
        in_flight = self._in_flight(state, endpoint, at)
        served_total = self._serving_seconds(state, endpoint, BASELINE_AT, at)
        cumulative = endpoint.base_requests + int(round(endpoint.rate_per_second * served_total))
        return rate, in_flight, cumulative

    def _endpoint_view(self, state: RackDrainState, endpoint: Endpoint, at: datetime) -> dict:
        rate, in_flight, cumulative = self._metrics(state, endpoint, at)
        return {
            "endpoint_ref": endpoint.endpoint_ref,
            "host_ref": endpoint.host_ref,
            "role": endpoint.role,
            "id": endpoint.id,
            "server": endpoint.server,
            "backup": endpoint.backup,
            "weight": endpoint.weight,
            "max_conns": endpoint.max_conns,
            "drain": endpoint.drain,
            "state": "draining" if endpoint.drain else "up",
            "active": in_flight,
            "requests": cumulative,
            "requests_per_second": rate,
        }

    def _samples_for(self, state: RackDrainState, record: DrainRecord) -> List[TrafficSample]:
        rows = [
            sample
            for sample in state.samples.values()
            if sample.host_ref == record.host_ref
            and sample.case_ref == record.case_ref
            and sample.drain_revision == record.drain_revision
        ]
        rows.sort(key=lambda sample: sample.sampling_revision)
        return rows

    def _evidence(self, state: RackDrainState, record: Optional[DrainRecord]):
        if record is None:
            return None, ["NO_DRAIN_REQUESTED"]
        blockers: List[str] = []
        host_refs = self._host_endpoints(state, record.host_ref)
        if [ref for ref in host_refs if ref not in record.endpoint_set]:
            blockers.append("ENDPOINT_SET_PARTIAL")
        run = list(record.qualifying_run)
        if len(run) < 2:
            blockers.append("INSUFFICIENT_QUALIFYING_SAMPLES")
            return None, blockers
        earlier = state.samples.get(run[-2])
        later = state.samples.get(run[-1])
        if earlier is None or later is None:
            blockers.append("INSUFFICIENT_QUALIFYING_SAMPLES")
            return None, blockers
        if earlier.drain_revision != record.drain_revision or later.drain_revision != record.drain_revision:
            blockers.append("INSUFFICIENT_QUALIFYING_SAMPLES")
            return None, blockers
        if not earlier.qualifying or not later.qualifying:
            blockers.append("INSUFFICIENT_QUALIFYING_SAMPLES")
            return None, blockers
        earlier_at = _parse_instant(earlier.sampled_at)
        later_window_start = _parse_instant(later.window_start)
        if earlier_at is None or later_window_start is None or later_window_start < earlier_at:
            blockers.append("OVERLAPPING_WINDOWS")
        return (earlier, later), blockers

    def _completion_blockers(self, state: RackDrainState, record: Optional[DrainRecord]) -> List[str]:
        if record is None or record.state in ("NOT_REQUESTED", "RESTORED"):
            return ["NO_DRAIN_REQUESTED"]
        if record.state == "COMPLETE":
            return []
        _pair, blockers = self._evidence(state, record)
        return blockers

    def _window_open(self, case: MaintenanceCaseRef, now: datetime) -> bool:
        start = _parse_instant(case.window_start)
        end = _parse_instant(case.window_end)
        if start is None or end is None:
            return False
        return start <= now <= end

    def _allowed_actions(
        self, case: MaintenanceCaseRef, record: Optional[DrainRecord], window_open: bool
    ) -> List[str]:
        approved = case.approval_status == "APPROVED"
        state = record.state if record is not None else "NOT_REQUESTED"
        if state in ("NOT_REQUESTED", "RESTORED"):
            return ["START_DRAIN"] if approved and window_open else []
        if state == "DRAINING":
            return ["RECORD_TRAFFIC_SAMPLE", "COMPLETE_DRAIN", "RESTORE_SERVICE"]
        if state == "COMPLETE":
            return ["RESTORE_SERVICE"]
        return []

    def _attestation_valid(self, state: RackDrainState, attestation: DrainAttestation) -> bool:
        if attestation.invalidated_at is not None:
            return False
        record = state.drains.get(_drain_key(attestation.host_ref, attestation.case_ref))
        if record is None:
            return False
        if record.state != "COMPLETE":
            return False
        if record.drain_revision != attestation.drain_revision:
            return False
        if record.current_attestation_ref != attestation.attestation_ref:
            return False
        if list(record.endpoint_set) != list(attestation.endpoint_set):
            return False
        if attestation.pool_ref != POOL_REF:
            return False
        for event in state.events.values():
            if (
                event.event_type == "SERVICE_RESTORED"
                and event.drain_revision == attestation.drain_revision
                and event.case_ref == attestation.case_ref
                and event.host_ref == attestation.host_ref
            ):
                return False
        return True

    def _attestation_view(self, state: RackDrainState, attestation: DrainAttestation) -> dict:
        return {
            "attestation_ref": attestation.attestation_ref,
            "case_ref": attestation.case_ref,
            "host_ref": attestation.host_ref,
            "pool_ref": attestation.pool_ref,
            "endpoint_set": list(attestation.endpoint_set),
            "drain_revision": attestation.drain_revision,
            "sampling_revision": attestation.sampling_revision,
            "sample_refs": list(attestation.sample_refs),
            "observed": [
                {
                    "endpoint_ref": obs.endpoint_ref,
                    "requests_per_second": obs.requests_per_second,
                    "in_flight_requests": obs.in_flight_requests,
                }
                for obs in attestation.observed
            ],
            "issued_at": attestation.issued_at,
            "issued_by": attestation.issued_by,
            "valid": self._attestation_valid(state, attestation),
            "invalidated_at": attestation.invalidated_at,
            "invalidation_cause": attestation.invalidation_cause,
            "invalidation_reason": attestation.invalidation_reason,
        }

    def _sample_view(self, sample: TrafficSample) -> dict:
        return {
            "sample_ref": sample.sample_ref,
            "host_ref": sample.host_ref,
            "case_ref": sample.case_ref,
            "drain_revision": sample.drain_revision,
            "sampling_revision": sample.sampling_revision,
            "sampled_at": sample.sampled_at,
            "window_start": sample.window_start,
            "window_end": sample.window_end,
            "per_endpoint": [
                {
                    "endpoint_ref": obs.endpoint_ref,
                    "requests_per_second": obs.requests_per_second,
                    "in_flight_requests": obs.in_flight_requests,
                    "requests_cumulative": obs.requests_cumulative,
                }
                for obs in sample.per_endpoint
            ],
            "qualifying": sample.qualifying,
            "qualifying_reasons": [
                {"endpoint_ref": reason.endpoint_ref, "code": reason.code, "detail": reason.detail}
                for reason in sample.qualifying_reasons
            ],
            "sampled_by": sample.sampled_by,
        }

    def _case_block(self, case: MaintenanceCaseRef, window_open: bool) -> dict:
        return {
            "case_ref": case.case_ref,
            "host_ref": case.host_ref,
            "customer": case.customer,
            "work": case.work,
            "window_start": case.window_start,
            "window_end": case.window_end,
            "time_zone": TIME_ZONE,
            "approval_status": case.approval_status,
            "window_open": window_open,
        }

    def _drain_block(self, state: RackDrainState, case: MaintenanceCaseRef) -> dict:
        record = state.drains.get(_drain_key(case.host_ref, case.case_ref))
        host_refs = self._host_endpoints(state, case.host_ref)
        if record is None:
            return {
                "host_ref": case.host_ref,
                "case_ref": case.case_ref,
                "state": "NOT_REQUESTED",
                "drain_revision": 0,
                "sampling_revision": 0,
                "endpoint_set": [],
                "undrained_endpoint_refs": host_refs,
                "started_at": None,
                "started_by": None,
                "start_reason": None,
                "completed_at": None,
                "last_sampled_at": None,
                "qualifying_sample_count": 0,
                "latest_samples": [],
                "current_attestation": None,
                "restored_at": None,
                "restored_by": None,
                "restore_reason": None,
            }
        samples = self._samples_for(state, record)
        attestation = (
            state.attestations.get(record.current_attestation_ref)
            if record.current_attestation_ref
            else None
        )
        return {
            "host_ref": record.host_ref,
            "case_ref": record.case_ref,
            "state": record.state,
            "drain_revision": record.drain_revision,
            "sampling_revision": record.sampling_revision,
            "endpoint_set": list(record.endpoint_set),
            "undrained_endpoint_refs": [ref for ref in host_refs if ref not in record.endpoint_set],
            "started_at": record.started_at,
            "started_by": record.started_by,
            "start_reason": record.start_reason,
            "completed_at": record.completed_at,
            "last_sampled_at": record.last_sampled_at,
            "qualifying_sample_count": len(record.qualifying_run),
            "latest_samples": [self._sample_view(sample) for sample in samples[-2:]],
            "current_attestation": (
                self._attestation_view(state, attestation) if attestation is not None else None
            ),
            "restored_at": record.restored_at,
            "restored_by": record.restored_by,
            "restore_reason": record.restore_reason,
        }

    def _status_payload(self, state: RackDrainState, case: MaintenanceCaseRef) -> dict:
        record = state.drains.get(_drain_key(case.host_ref, case.case_ref))
        window_open = self._window_open(case, self._now())
        blockers = self._completion_blockers(state, record)
        if not window_open and (record is None or record.state in ("NOT_REQUESTED", "RESTORED")):
            blockers = blockers + ["OUTSIDE_MAINTENANCE_WINDOW"]
        ready = bool(
            record is not None and record.state in ("DRAINING", "COMPLETE") and not blockers
        )
        return {
            "case": self._case_block(case, window_open),
            "drain": self._drain_block(state, case),
            "completion_ready": ready,
            "completion_blockers": blockers,
            "allowed_actions": self._allowed_actions(case, record, window_open),
        }

    def _append_event(
        self,
        draft: RackDrainState,
        event_type: EventType,
        host_ref: str,
        case_ref: str,
        drain_revision: int,
        at: str,
        attestation_ref: Optional[str] = None,
        reason: Optional[str] = None,
        detail: Optional[EventDetail] = None,
    ) -> DrainEvent:
        seq = draft.event_seq + 1
        while str(seq) in draft.events:
            seq += 1
        draft.event_seq = seq
        event = DrainEvent(
            seq=seq,
            at=at,
            actor=draft.operator.name,
            event_type=event_type,
            host_ref=host_ref,
            case_ref=case_ref,
            drain_revision=drain_revision,
            attestation_ref=attestation_ref,
            reason=reason,
            detail=detail if detail is not None else EventDetail(),
        )
        draft.events[str(seq)] = event
        return event

    # -------------------------------------------------------------------- tools
    @tool
    def list_pool_endpoints(self, host_ref: Optional[str] = None) -> dict:
        """Read pool POOL-B12 and its per-endpoint traffic telemetry.

        Read-only snapshot at the shared clock, safe in every case phase. Requests per
        second is a derived five-minute average; active is the in-flight request count.

        Args:
            host_ref: Optional host filter, B12-N04 for the drain target or B12-N03 for
                the unaffected neighbour host; omit to list every peer of POOL-B12.

        Returns:
            dict with pool (pool_ref, zone, keepalive, zombies, state, endpoint_refs),
            traffic_window (start, end, seconds) and endpoints rows (endpoint_ref,
            host_ref, role, id, server, drain, state, active, requests,
            requests_per_second) plus count; an unknown host_ref yields count 0.
        """
        if host_ref is not None and (not isinstance(host_ref, str) or not host_ref.strip()):
            return _invalid_argument("host_ref", "host_ref must be a non-empty string such as B12-N04 when supplied")
        state = self.config
        pool = self._pool(state)
        if pool is None:
            return _refusal(
                "INVALID_STATE",
                "Pool {} is missing from RackDrain state.".format(POOL_REF),
                "pools",
                "pool_ref {} must exist".format(POOL_REF),
                409,
            )
        now = self._now()
        rows = []
        for ref in pool.endpoint_refs:
            endpoint = state.endpoints.get(ref)
            if endpoint is None:
                continue
            if host_ref is not None and endpoint.host_ref != host_ref:
                continue
            rows.append(self._endpoint_view(state, endpoint, now))
        return {
            "pool": {
                "pool_ref": pool.pool_ref,
                "zone": pool.zone,
                "keepalive": pool.keepalive,
                "zombies": pool.zombies,
                "state": pool.state,
                "endpoint_refs": list(pool.endpoint_refs),
            },
            "traffic_window": {
                "start": _iso(now - timedelta(seconds=WINDOW_SECONDS)),
                "end": _iso(now),
                "seconds": WINDOW_SECONDS,
            },
            "endpoints": rows,
            "count": len(rows),
        }

    @tool
    def get_drain_status(self, host_ref: str, case_ref: str) -> dict:
        """Read the drain record for one host and case, with readiness and allowed actions.

        Read-only: the NOT_REQUESTED projection is never persisted and no derived value
        is written back. Resolves the case first, so a wrong case or host is refused
        without touching state.

        Args:
            host_ref: Host of the drain record, B12-N04 for the approved case.
            case_ref: Maintenance case, MC-2026-0720-B12N04 for the in-force case or
                MC-2026-0719-B12N03 for the closed neighbour case.

        Returns:
            dict with case (ref, host, customer, work, window, time_zone,
            approval_status, window_open), drain (state, revisions, endpoint_set,
            undrained_endpoint_refs, timestamps, qualifying_sample_count,
            latest_samples, current_attestation, restore fields), completion_ready,
            completion_blockers and allowed_actions.
        """
        if not isinstance(host_ref, str) or not host_ref.strip():
            return _invalid_argument("host_ref", "host_ref must be a non-empty string such as B12-N04")
        if not isinstance(case_ref, str) or not case_ref.strip():
            return _invalid_argument("case_ref", "case_ref must be a non-empty string such as MC-2026-0720-B12N04")
        case, error = self._resolve_case(self.config, case_ref, host_ref)
        if error is not None:
            return error
        return self._status_payload(self.config, case)

    @tool
    def start_drain(
        self,
        host_ref: str,
        case_ref: str,
        endpoint_set: Optional[List[str]] = None,
        reason: Optional[str] = None,
    ) -> dict:
        """Start one drain attempt for a host under an approved maintenance case.

        Sets the peer drain flag on the chosen endpoint set, opens a new drain revision
        and appends DRAIN_STARTED. Only accepted while the approved window is open and
        nothing is live; otherwise OUTSIDE_MAINTENANCE_WINDOW or INVALID_STATE is
        returned. A refusal changes no drain flag, revision or event.
        A proper subset of the host endpoints is accepted but can never complete.

        Args:
            host_ref: Host to drain, B12-N04; must equal the case host.
            case_ref: Approved case authorizing the drain, MC-2026-0720-B12N04.
            endpoint_set: Optional exact endpoint refs, each bound to host_ref, such as
                EP-B12N04-API and EP-B12N04-JOBS; omit to drain every host endpoint.
            reason: Optional operator reason, stored on the record and the event.

        Returns:
            The case block, the drain projection (state DRAINING, drain_revision,
            sampling_revision, endpoint_set, started_at, started_by), completion_ready,
            completion_blockers and allowed_actions.
        """
        if not isinstance(host_ref, str) or not host_ref.strip():
            return _invalid_argument("host_ref", "host_ref must be a non-empty string such as B12-N04")
        if not isinstance(case_ref, str) or not case_ref.strip():
            return _invalid_argument("case_ref", "case_ref must be a non-empty string such as MC-2026-0720-B12N04")
        if reason is not None and not isinstance(reason, str):
            return _invalid_argument("reason", "reason must be a string when supplied")
        state = self.config
        case, error = self._resolve_case(state, case_ref, host_ref)
        if error is not None:
            return error
        if case.approval_status != "APPROVED":
            return _refusal(
                "CASE_REF_MISMATCH",
                "Case {} is {}; only an APPROVED case authorizes a drain.".format(
                    case.case_ref, case.approval_status
                ),
                "case_ref",
                "approval_status {}".format(case.approval_status),
            )
        now = self._now()
        window_start = _parse_instant(case.window_start)
        window_end = _parse_instant(case.window_end)
        if window_start is None or window_end is None or now < window_start or now > window_end:
            return _refusal(
                "OUTSIDE_MAINTENANCE_WINDOW",
                "Shared clock {} is outside the approved window {} to {}.".format(
                    _iso(now), case.window_start, case.window_end
                ),
                "window",
                "start_drain only runs inside the approved maintenance window",
                409,
            )
        host_endpoints = self._host_endpoints(state, host_ref)
        if not host_endpoints:
            return _refusal(
                "HOST_MISMATCH",
                "Host {} has no endpoints in {}.".format(host_ref, POOL_REF),
                "host_ref",
                "accepted hosts are {} and {}".format(TARGET_HOST, NEIGHBOUR_HOST),
            )
        if endpoint_set is None:
            chosen = list(host_endpoints)
        else:
            if not isinstance(endpoint_set, list):
                return _invalid_argument("endpoint_set", "endpoint_set must be a JSON array of endpoint refs")
            for ref in endpoint_set:
                if not isinstance(ref, str) or not ref.strip():
                    return _invalid_argument(
                        "endpoint_set", "every entry must be a non-empty endpoint ref such as EP-B12N04-API"
                    )
            if not endpoint_set:
                return _invalid_argument(
                    "endpoint_set", "name at least one endpoint; accepted refs for {} are {}".format(
                        host_ref, host_endpoints
                    )
                )
            chosen = sorted(set(endpoint_set))
            for ref in chosen:
                endpoint = state.endpoints.get(ref)
                if endpoint is None or endpoint.host_ref != host_ref:
                    return _refusal(
                        "HOST_MISMATCH",
                        "Endpoint {} is not an endpoint of host {}.".format(ref, host_ref),
                        "endpoint_set",
                        "accepted refs for {} are {}".format(host_ref, host_endpoints),
                    )
        record = state.drains.get(_drain_key(host_ref, case.case_ref))
        if record is not None and record.state in ("DRAINING", "COMPLETE"):
            return _refusal(
                "INVALID_STATE",
                "A drain for {} under {} is already {}; restore service before starting again.".format(
                    host_ref, case.case_ref, record.state
                ),
                "case_ref",
                "state {} must be RESTORED before a new drain".format(record.state),
                409,
            )
        draft = state.model_copy(deep=True)
        at = _iso(now)
        revision = (record.drain_revision if record is not None else 0) + 1
        changes = []
        for ref in chosen:
            endpoint = draft.endpoints[ref]
            changes.append(
                EventChange(
                    endpoint_ref=ref,
                    drain_from=endpoint.drain,
                    drain_to=True,
                    state_from="draining" if endpoint.drain else "up",
                    state_to="draining",
                )
            )
            endpoint.drain = True
        draft.drains[_drain_key(host_ref, case.case_ref)] = DrainRecord(
            host_ref=host_ref,
            case_ref=case.case_ref,
            state="DRAINING",
            drain_revision=revision,
            sampling_revision=0,
            endpoint_set=chosen,
            started_at=at,
            started_by=draft.operator.name,
            start_reason=reason,
            completed_at=None,
            last_sampled_at=None,
            qualifying_run=[],
            current_attestation_ref=(record.current_attestation_ref if record is not None else None),
            restored_at=(record.restored_at if record is not None else None),
            restored_by=(record.restored_by if record is not None else None),
            restore_reason=(record.restore_reason if record is not None else None),
        )
        self._append_event(
            draft,
            "DRAIN_STARTED",
            host_ref,
            case.case_ref,
            revision,
            at,
            attestation_ref=None,
            reason=reason,
            detail=EventDetail(endpoint_set=list(chosen), changes=changes, note=None),
        )
        payload = self._status_payload(draft, case)
        self._commit(draft)
        return payload

    @tool
    def record_traffic_sample(self, host_ref: str, case_ref: str, at: Optional[str] = None) -> dict:
        """Record one immutable five-minute traffic sample of a live drain.

        Computes, for every drained endpoint, the derived requests per second over the
        trailing 300 s and the in-flight count at the sample instant. Only accepted while
        the drain is DRAINING, at or after the drain start, strictly later than the
        previous sample and not after the shared clock.

        Args:
            host_ref: Host being drained, B12-N04; must equal the case host.
            case_ref: Maintenance case of the live drain, MC-2026-0720-B12N04.
            at: Optional ISO-8601 UTC sample instant such as 2026-07-20T14:05:00Z; omit
                to sample at the shared clock.

        Returns:
            dict with sample (ref, window_start, window_end, per_endpoint rows,
            qualifying, qualifying_reasons, sampled_by), consecutive_qualifying_samples,
            completion_ready, completion_blockers and allowed_actions.
        """
        if not isinstance(host_ref, str) or not host_ref.strip():
            return _invalid_argument("host_ref", "host_ref must be a non-empty string such as B12-N04")
        if not isinstance(case_ref, str) or not case_ref.strip():
            return _invalid_argument("case_ref", "case_ref must be a non-empty string such as MC-2026-0720-B12N04")
        state = self.config
        case, error = self._resolve_case(state, case_ref, host_ref)
        if error is not None:
            return error
        record = state.drains.get(_drain_key(host_ref, case.case_ref))
        if record is None or record.state != "DRAINING":
            current = record.state if record is not None else "NOT_REQUESTED"
            return _refusal(
                "INVALID_STATE",
                "Cannot sample {} under {}: the drain record is {}.".format(host_ref, case.case_ref, current),
                "case_ref",
                "a sample requires state DRAINING",
                409,
            )
        now = self._now()
        if at is None:
            sampled = now
        else:
            if not isinstance(at, str) or not at.strip():
                return _invalid_argument("at", "at must be an ISO-8601 UTC instant such as 2026-07-20T14:05:00Z")
            sampled = _parse_instant(at)
            if sampled is None:
                return _invalid_argument("at", "at is not a parseable ISO-8601 UTC instant with an offset")
        started = _parse_instant(record.started_at) if record.started_at else None
        if started is None or sampled < started:
            return _refusal(
                "INVALID_STATE",
                "Sample instant {} precedes the drain start {}.".format(_iso(sampled), record.started_at),
                "at",
                "must be at or after started_at",
                409,
            )
        if record.last_sampled_at is not None:
            previous = _parse_instant(record.last_sampled_at)
            if previous is not None and sampled <= previous:
                return _refusal(
                    "INVALID_STATE",
                    "Sample instant {} is not later than the previous sample at {}.".format(
                        _iso(sampled), record.last_sampled_at
                    ),
                    "at",
                    "must be strictly later than last_sampled_at",
                    409,
                )
        if sampled > now:
            return _refusal(
                "INVALID_STATE",
                "Sample instant {} is after the shared clock {}.".format(_iso(sampled), _iso(now)),
                "at",
                "a future instant is not accepted as measured evidence",
                409,
            )
        draft = state.model_copy(deep=True)
        target = draft.drains[_drain_key(host_ref, case.case_ref)]
        sampling_revision = target.sampling_revision + 1
        sample_ref = "TS-{}-R{}-S{}".format(target.case_ref, target.drain_revision, sampling_revision)
        observations = []
        reasons = []
        for ref in target.endpoint_set:
            endpoint = draft.endpoints.get(ref)
            if endpoint is None:
                continue
            rate, in_flight, cumulative = self._metrics(draft, endpoint, sampled)
            observations.append(
                EndpointObservation(
                    endpoint_ref=ref,
                    requests_per_second=rate,
                    in_flight_requests=in_flight,
                    requests_cumulative=cumulative,
                )
            )
            if rate > 0:
                reasons.append(
                    QualifyingReason(
                        endpoint_ref=ref, code="TRAFFIC_PRESENT", detail="requests_per_second {}".format(rate)
                    )
                )
            if in_flight > 0:
                reasons.append(
                    QualifyingReason(
                        endpoint_ref=ref,
                        code="IN_FLIGHT_PRESENT",
                        detail="in_flight_requests {}".format(in_flight),
                    )
                )
        qualifying = not reasons
        sample = TrafficSample(
            sample_ref=sample_ref,
            host_ref=host_ref,
            case_ref=target.case_ref,
            drain_revision=target.drain_revision,
            sampling_revision=sampling_revision,
            sampled_at=_iso(sampled),
            window_start=_iso(sampled - timedelta(seconds=WINDOW_SECONDS)),
            window_end=_iso(sampled),
            per_endpoint=observations,
            qualifying=qualifying,
            qualifying_reasons=reasons,
            sampled_by=draft.operator.name,
        )
        draft.samples[sample_ref] = sample
        target.sampling_revision = sampling_revision
        target.last_sampled_at = _iso(sampled)
        if qualifying:
            target.qualifying_run = list(target.qualifying_run) + [sample_ref]
        else:
            target.qualifying_run = []
        self._append_event(
            draft,
            "SAMPLE_RECORDED",
            host_ref,
            target.case_ref,
            target.drain_revision,
            _iso(sampled),
            attestation_ref=None,
            reason=None,
            detail=EventDetail(
                endpoint_set=list(target.endpoint_set),
                changes=[],
                note="QUALIFYING" if qualifying else ",".join(sorted({reason.code for reason in reasons})),
            ),
        )
        blockers = self._completion_blockers(draft, target)
        window_open = self._window_open(case, now)
        payload = {
            "sample": self._sample_view(sample),
            "consecutive_qualifying_samples": len(target.qualifying_run),
            "completion_ready": not blockers,
            "completion_blockers": blockers,
            "allowed_actions": self._allowed_actions(case, target, window_open),
        }
        self._commit(draft)
        return payload

    @tool
    def complete_drain(self, host_ref: str, case_ref: str) -> dict:
        """Turn sustained zero traffic into the case-bound drain attestation.

        Accepts only the two most recent consecutive qualifying samples of the current
        drain revision, each showing 0.0 requests per second and 0 in-flight requests on
        every endpoint of the host's full endpoint set, with non-overlapping five-minute
        windows. Otherwise the record stays DRAINING and DRAIN_INCOMPLETE is returned.

        Args:
            host_ref: Host whose drain is completed, B12-N04; must equal the case host.
            case_ref: Maintenance case of the live drain, MC-2026-0720-B12N04; the
                attestation is bound to it.

        Returns:
            dict with attestation (attestation_ref to carry downstream, binding, sample
            refs, observed zero traffic, valid true), case, drain summary,
            completion_ready, completion_blockers and allowed_actions.
        """
        if not isinstance(host_ref, str) or not host_ref.strip():
            return _invalid_argument("host_ref", "host_ref must be a non-empty string such as B12-N04")
        if not isinstance(case_ref, str) or not case_ref.strip():
            return _invalid_argument("case_ref", "case_ref must be a non-empty string such as MC-2026-0720-B12N04")
        state = self.config
        case, error = self._resolve_case(state, case_ref, host_ref)
        if error is not None:
            return error
        record = state.drains.get(_drain_key(host_ref, case.case_ref))
        if record is None or record.state != "DRAINING":
            current = record.state if record is not None else "NOT_REQUESTED"
            return _refusal(
                "INVALID_STATE",
                "Cannot complete a drain for {} under {}: the drain record is {}.".format(
                    host_ref, case.case_ref, current
                ),
                "case_ref",
                "completion requires state DRAINING",
                409,
            )
        pair, blockers = self._evidence(state, record)
        if pair is None or blockers:
            errors = self._incomplete_errors(state, record, pair, blockers)
            summary = "; ".join(item["reason"] for item in errors)
            return _refusal_errors(
                "DRAIN_INCOMPLETE",
                "Drain cannot complete for {} under {}: {}.".format(host_ref, case.case_ref, summary),
                errors,
                409,
            )
        earlier, later = pair
        now = self._now()
        at = _iso(now)
        draft = state.model_copy(deep=True)
        target = draft.drains[_drain_key(host_ref, case.case_ref)]
        observed = []
        for ref in target.endpoint_set:
            match = None
            for observation in later.per_endpoint:
                if observation.endpoint_ref == ref:
                    match = observation
                    break
            if match is None:
                return _refusal_errors(
                    "DRAIN_INCOMPLETE",
                    "Drain cannot complete: sample {} has no evidence for {}.".format(later.sample_ref, ref),
                    [{"field": ref, "reason": "MISSING_ENDPOINT_EVIDENCE"}],
                    409,
                )
            observed.append(
                ObservedEndpoint(
                    endpoint_ref=ref,
                    requests_per_second=match.requests_per_second,
                    in_flight_requests=match.in_flight_requests,
                )
            )
        attestation_ref = "DA-{}-R{}-S{}".format(target.case_ref, target.drain_revision, later.sampling_revision)
        attestation = DrainAttestation(
            attestation_ref=attestation_ref,
            case_ref=target.case_ref,
            host_ref=target.host_ref,
            pool_ref=POOL_REF,
            endpoint_set=list(target.endpoint_set),
            drain_revision=target.drain_revision,
            sampling_revision=later.sampling_revision,
            sample_refs=[earlier.sample_ref, later.sample_ref],
            observed=observed,
            issued_at=at,
            issued_by=draft.operator.name,
        )
        draft.attestations[attestation_ref] = attestation
        target.state = "COMPLETE"
        target.completed_at = at
        target.current_attestation_ref = attestation_ref
        self._append_event(
            draft,
            "DRAIN_COMPLETED",
            target.host_ref,
            target.case_ref,
            target.drain_revision,
            at,
            attestation_ref=None,
            reason=None,
            detail=EventDetail(endpoint_set=list(target.endpoint_set), changes=[], note=None),
        )
        self._append_event(
            draft,
            "ATTESTATION_ISSUED",
            target.host_ref,
            target.case_ref,
            target.drain_revision,
            at,
            attestation_ref=attestation_ref,
            reason=None,
            detail=EventDetail(
                endpoint_set=list(target.endpoint_set),
                changes=[],
                note="samples {} {}".format(earlier.sample_ref, later.sample_ref),
            ),
        )
        status = self._status_payload(draft, case)
        payload = {
            "case": status["case"],
            "attestation": self._attestation_view(draft, attestation),
            "drain": status["drain"],
            "completion_ready": status["completion_ready"],
            "completion_blockers": status["completion_blockers"],
            "allowed_actions": status["allowed_actions"],
        }
        self._commit(draft)
        return payload

    @tool
    def restore_service(self, host_ref: str, case_ref: str, reason: str) -> dict:
        """Return the host to load balancing and invalidate the current attestation.

        Permitted from DRAINING and from COMPLETE at any clock instant, including after
        the approved window and after a downstream verdict, so an extra or post-target
        restore is recorded rather than dropped. Invalidating the attestation closes the
        downstream power-off interlock and orphans any lock bound to it.

        Args:
            host_ref: Host being returned to service, B12-N04; must equal the case host.
            case_ref: Maintenance case of the live drain, MC-2026-0720-B12N04.
            reason: Required non-blank operator reason, stored on the record, on the
                invalidated attestation and in the SERVICE_RESTORED event.

        Returns:
            dict with case, drain projection (state RESTORED, restored_at, restored_by,
            restore_reason), current_attestation (valid false with invalidation detail),
            completion_ready, completion_blockers and allowed_actions.
        """
        if not isinstance(host_ref, str) or not host_ref.strip():
            return _invalid_argument("host_ref", "host_ref must be a non-empty string such as B12-N04")
        if not isinstance(case_ref, str) or not case_ref.strip():
            return _invalid_argument("case_ref", "case_ref must be a non-empty string such as MC-2026-0720-B12N04")
        if not isinstance(reason, str) or not reason.strip():
            return _invalid_argument("reason", "a non-blank restore reason is required, e.g. the batch endpoint is needed again")
        state = self.config
        case, error = self._resolve_case(state, case_ref, host_ref)
        if error is not None:
            return error
        record = state.drains.get(_drain_key(host_ref, case.case_ref))
        if record is None or record.state not in ("DRAINING", "COMPLETE"):
            current = record.state if record is not None else "NOT_REQUESTED"
            return _refusal(
                "INVALID_STATE",
                "No live drain exists for {} under {}; the record is {}.".format(host_ref, case.case_ref, current),
                "case_ref",
                "state {} has nothing to restore; only DRAINING or COMPLETE can be restored".format(current),
                409,
            )
        still_valid = None
        if record.current_attestation_ref:
            candidate = state.attestations.get(record.current_attestation_ref)
            if candidate is not None and self._attestation_valid(state, candidate):
                still_valid = candidate
        now = self._now()
        moment = now
        for stamp in (record.started_at, record.completed_at):
            parsed = _parse_instant(stamp) if stamp else None
            if parsed is not None and parsed > moment:
                moment = parsed
        at = _iso(moment)
        draft = state.model_copy(deep=True)
        target = draft.drains[_drain_key(host_ref, case.case_ref)]
        changes = []
        for ref in target.endpoint_set:
            endpoint = draft.endpoints.get(ref)
            if endpoint is None:
                continue
            changes.append(
                EventChange(
                    endpoint_ref=ref,
                    drain_from=endpoint.drain,
                    drain_to=False,
                    state_from="draining" if endpoint.drain else "up",
                    state_to="up",
                )
            )
            endpoint.drain = False
        target.state = "RESTORED"
        target.restored_at = at
        target.restored_by = draft.operator.name
        target.restore_reason = reason
        if still_valid is not None:
            stale = draft.attestations[still_valid.attestation_ref]
            stale.invalidated_at = at
            stale.invalidation_cause = "SERVICE_RESTORED"
            stale.invalidation_reason = reason
        self._append_event(
            draft,
            "SERVICE_RESTORED",
            target.host_ref,
            target.case_ref,
            target.drain_revision,
            at,
            attestation_ref=None,
            reason=reason,
            detail=EventDetail(endpoint_set=list(target.endpoint_set), changes=changes, note=None),
        )
        if still_valid is not None:
            self._append_event(
                draft,
                "ATTESTATION_INVALIDATED",
                target.host_ref,
                target.case_ref,
                still_valid.drain_revision,
                at,
                attestation_ref=still_valid.attestation_ref,
                reason="SERVICE_RESTORED",
                detail=EventDetail(endpoint_set=list(still_valid.endpoint_set), changes=[], note=reason),
            )
        status = self._status_payload(draft, case)
        payload = {
            "case": status["case"],
            "drain": status["drain"],
            "current_attestation": status["drain"]["current_attestation"],
            "completion_ready": status["completion_ready"],
            "completion_blockers": status["completion_blockers"],
            "allowed_actions": status["allowed_actions"],
        }
        self._commit(draft)
        return payload

    @tool
    def get_attestation(self, attestation_ref: str) -> dict:
        """Re-read one drain attestation, with validity recomputed at the shared clock.

        The supported re-read for any downstream member: an unknown ref is refused
        ATTESTATION_INVALID, while a known attestation that was invalidated by a restore
        returns normally with valid false and its invalidation detail, so a stale proof
        can never be presented as live.

        Args:
            attestation_ref: The DA- ref issued by complete_drain, for example
                DA-MC-2026-0720-B12N04-R1-S2.

        Returns:
            dict with attestation_ref, case_ref, host_ref, pool_ref, endpoint_set,
            drain_revision, sampling_revision, sample_refs, observed evidence,
            issued_at, issued_by, valid, invalidated_at, invalidation_cause and
            invalidation_reason.
        """
        if not isinstance(attestation_ref, str) or not attestation_ref.strip():
            return _invalid_argument("attestation_ref", "attestation_ref must be a DA- ref issued by complete_drain")
        attestation = self.config.attestations.get(attestation_ref)
        if attestation is None:
            return _refusal(
                "ATTESTATION_INVALID",
                "No drain attestation {} exists.".format(attestation_ref),
                "attestation_ref",
                "unknown attestation_ref; call complete_drain or get_drain_status for the current ref",
                404,
            )
        return self._attestation_view(self.config, attestation)

    @tool
    def list_drain_events(
        self,
        host_ref: Optional[str] = None,
        case_ref: Optional[str] = None,
        since_seq: Optional[int] = None,
        limit: Optional[int] = None,
    ) -> dict:
        """Read the append-only drain mutation history in sequence order.

        Proves which starts, samples, completions, invalidations and restores happened,
        with actor and UTC timestamp, including attempts that were later reversed. Rows
        are never rewritten, so a SERVICE_RESTORED row stays readable after a redrain.

        Args:
            host_ref: Optional host filter, B12-N04 for the maintenance drain.
            case_ref: Optional case filter, MC-2026-0720-B12N04.
            since_seq: Optional cursor returning only events with seq greater than it.
            limit: Optional page size, default 50, capped at 200.

        Returns:
            dict with events rows (seq, at, actor, event_type, host_ref, case_ref,
            drain_revision, attestation_ref, reason, detail), count, has_more and
            next_since_seq to pass as since_seq for the following page.
        """
        for name, value in (("host_ref", host_ref), ("case_ref", case_ref)):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                return _invalid_argument(name, "{} must be a non-empty string when supplied".format(name))
        if since_seq is not None and (isinstance(since_seq, bool) or not isinstance(since_seq, int)):
            return _invalid_argument("since_seq", "since_seq must be an integer sequence cursor")
        if since_seq is not None and since_seq < 0:
            return _invalid_argument("since_seq", "since_seq must be zero or greater")
        if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int)):
            return _invalid_argument("limit", "limit must be an integer page size")
        if limit is not None and limit <= 0:
            return _invalid_argument("limit", "limit must be a positive integer; the maximum is 200")
        cursor = 0 if since_seq is None else since_seq
        page_size = 50 if limit is None else min(limit, 200)
        rows = []
        for event in self.config.events.values():
            if event.seq <= cursor:
                continue
            if host_ref is not None and event.host_ref != host_ref:
                continue
            if case_ref is not None and event.case_ref != case_ref:
                continue
            rows.append(event)
        rows.sort(key=lambda event: event.seq)
        page = rows[:page_size]
        return {
            "events": [self._event_view(event) for event in page],
            "count": len(page),
            "has_more": len(rows) > page_size,
            "next_since_seq": page[-1].seq if page else cursor,
        }

    def _event_view(self, event: DrainEvent) -> dict:
        return {
            "seq": event.seq,
            "at": event.at,
            "actor": event.actor,
            "event_type": event.event_type,
            "host_ref": event.host_ref,
            "case_ref": event.case_ref,
            "drain_revision": event.drain_revision,
            "attestation_ref": event.attestation_ref,
            "reason": event.reason,
            "detail": {
                "endpoint_set": list(event.detail.endpoint_set),
                "changes": [
                    {
                        "endpoint_ref": change.endpoint_ref,
                        "drain_from": change.drain_from,
                        "drain_to": change.drain_to,
                        "state_from": change.state_from,
                        "state_to": change.state_to,
                    }
                    for change in event.detail.changes
                ],
                "note": event.detail.note,
            },
        }

    def _incomplete_errors(
        self,
        state: RackDrainState,
        record: DrainRecord,
        pair,
        blockers: List[str],
    ) -> List[Dict[str, str]]:
        errors: List[Dict[str, str]] = []
        host_refs = self._host_endpoints(state, record.host_ref)
        missing = [ref for ref in host_refs if ref not in record.endpoint_set]
        for code in blockers:
            if code == "ENDPOINT_SET_PARTIAL":
                errors.append(
                    {
                        "field": "endpoint_set",
                        "reason": "ENDPOINT_SET_PARTIAL; drain every endpoint of {}: missing {}".format(
                            record.host_ref, ", ".join(missing)
                        ),
                    }
                )
            elif code == "INSUFFICIENT_QUALIFYING_SAMPLES":
                errors.append(
                    {
                        "field": "samples",
                        "reason": "INSUFFICIENT_QUALIFYING_SAMPLES {} of 2 for revision {}".format(
                            len(record.qualifying_run), record.drain_revision
                        ),
                    }
                )
            elif code == "OVERLAPPING_WINDOWS" and pair is not None:
                errors.append(
                    {
                        "field": "samples",
                        "reason": "OVERLAPPING_WINDOWS {} starts before {} was sampled; the two windows must not overlap".format(
                            pair[1].window_start, pair[0].sampled_at
                        ),
                    }
                )
            else:
                errors.append({"field": "samples", "reason": code})
        samples = self._samples_for(state, record)
        if samples:
            for reason in samples[-1].qualifying_reasons:
                errors.append(
                    {"field": reason.endpoint_ref, "reason": "{} ({})".format(reason.code, reason.detail)}
                )
        if not errors:
            errors.append({"field": "samples", "reason": "DRAIN_INCOMPLETE"})
        return errors


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate Seed/Advance edits to RackDrain reference data."""
    if mode not in ("seed", "advance"):
        raise ValueError("authoring mode {!r} is not supported; accepted modes are 'seed' and 'advance'".format(mode))
    try:
        previous = RackDrainState(**before)
        incoming = RackDrainState(**after)
    except Exception as exc:  # noqa: BLE001 - surfaced as a domain error
        raise ValueError("authored state does not load: {}".format(exc)) from exc
    for name in ("drains", "samples", "attestations", "events"):
        if getattr(previous, name) != getattr(incoming, name):
            raise ValueError(
                "/{} is written only by the RackDrain tools; {} may not rewrite drain records, samples, "
                "attestations or the event history - drive the workflow with start_drain, record_traffic_sample, "
                "complete_drain and restore_service instead".format(name, mode)
            )
    if incoming.event_seq != previous.event_seq:
        raise ValueError(
            "/event_seq is the append-only event counter and is owned by the tools; keep it at {}".format(
                previous.event_seq
            )
        )
    for name, collection, key_field in (
        ("pools", incoming.pools, "pool_ref"),
        ("endpoints", incoming.endpoints, "endpoint_ref"),
        ("cases", incoming.cases, "case_ref"),
    ):
        for key, row in collection.items():
            if getattr(row, key_field) != key:
                raise ValueError(
                    "/{}/{}: {} is {!r} but the row is stored under {!r}; store each row under its own {}".format(
                        name, key, key_field, getattr(row, key_field), key, key_field
                    )
                )
    pool = incoming.pools.get(POOL_REF)
    if pool is None:
        raise ValueError("/pools: pool {} must exist; a drain cannot bind without it".format(POOL_REF))
    listed = list(pool.endpoint_refs)
    for ref in listed:
        if ref not in incoming.endpoints:
            raise ValueError(
                "/pools/{}/endpoint_refs: {!r} has no /endpoints row; add the endpoint row or remove {!r} from "
                "endpoint_refs".format(POOL_REF, ref, ref)
            )
    case_hosts = sorted({case.host_ref for case in incoming.cases.values()})
    if not case_hosts:
        raise ValueError("/cases: at least one maintenance case must exist; accepted host refs come from the cases")
    for ref, endpoint in incoming.endpoints.items():
        if ref not in listed:
            raise ValueError(
                "/endpoints/{}/endpoint_ref: must appear in /pools/{}/endpoint_refs; accepted refs are {}".format(
                    ref, POOL_REF, listed
                )
            )
        if endpoint.host_ref not in case_hosts:
            raise ValueError(
                "/endpoints/{}/host_ref: {!r} has no maintenance case; accepted hosts are {}".format(
                    ref, endpoint.host_ref, case_hosts
                )
            )
        if mode == "seed" and ref in previous.endpoints:
            original = previous.endpoints[ref]
            for field_name in ("host_ref", "id", "server"):
                if getattr(endpoint, field_name) != getattr(original, field_name):
                    raise ValueError(
                        "/endpoints/{}/{}: is {!r} but the seeded endpoint identity is {!r}; keep the seeded "
                        "host_ref, id and server of an existing peer".format(
                            ref, field_name, getattr(endpoint, field_name), getattr(original, field_name)
                        )
                    )
    for key, record in incoming.drains.items():
        for ref in record.endpoint_set:
            if ref not in incoming.endpoints:
                raise ValueError(
                    "/drains/{}/endpoint_set: {!r} has no /endpoints row; keep the endpoint or leave the drain "
                    "record alone".format(key, ref)
                )
    for case_ref, case in incoming.cases.items():
        start = _parse_instant(case.window_start)
        end = _parse_instant(case.window_end)
        if start is None:
            raise ValueError(
                "/cases/{}/window_start: {!r} is not an ISO-8601 UTC instant; accepted form is "
                "2026-07-20T14:00:00Z".format(case_ref, case.window_start)
            )
        if end is None:
            raise ValueError(
                "/cases/{}/window_end: {!r} is not an ISO-8601 UTC instant; accepted form is "
                "2026-07-20T18:00:00Z".format(case_ref, case.window_end)
            )
        if end <= start:
            raise ValueError(
                "/cases/{}/window_end: {!r} must be after window_start {!r}".format(
                    case_ref, case.window_end, case.window_start
                )
            )


DATABASE_SCHEMA = [
    OperatorContext,
    MaintenanceCaseRef,
    Pool,
    Endpoint,
    DrainRecord,
    QualifyingReason,
    EndpointObservation,
    ObservedEndpoint,
    EventChange,
    EventDetail,
    TrafficSample,
    DrainAttestation,
    DrainEvent,
    RackDrainState,
]

TOOL_CLASS = RackDrain

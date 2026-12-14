"""ClientDiagSync — ArenaOps network reliability console (gaming domain).

One signed-in network reliability engineer works coupled client-plane and
server-edge evidence for Aetherfall SEASON-07 and emits a versioned,
citable network verdict plus auditable relay changes. The console owns
network evidence and relay state only: it never calculates MMR, grants
AetherCrystals, mints items, quarantines accounts or publishes copy.
"""

import base64
import hashlib
import json
import random
from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference data and local policy constants
# ---------------------------------------------------------------------------

SOP_CATALOG: Dict[str, dict] = {
    "SOP-LIVEOPS-304": {
        "sop_id": "SOP-LIVEOPS-304",
        "metric": "server_edge_packet_loss_pct",
        "threshold_pct": 10.0,
        "comparison": ">=",
        "minimum_window_seconds": 420,
        "decision_owner": "FairPlayGate",
        "calculation_owner": "BalanceSim",
    },
}

SOP_ID = "SOP-LIVEOPS-304"
CLIENT_ISP_HOP_JITTER_NORMAL_MAX_MS = 30.0
CLIENT_PATH_LOSS_NORMAL_MAX_PCT = 1.0
MIN_PROBE_COVERAGE_PCT = 90.0
TARGET_MAX_UTILIZATION_PCT = 85.0
PROBE_SAMPLE_INTERVAL_MS = 1000
RELAY_STATUS_STALE_AFTER_SECONDS = 300
HEARTBEAT_STALE_AFTER_SECONDS = 300
RELAY_RECOVERY_MAX_LOSS_PCT = 1.0
MIN_RESTORE_PROBE_SECONDS = 60
RELAY_STATUSES = ("healthy", "degraded", "draining", "drained", "offline")
CASE_STATUSES = ("open", "reconciled", "network_change_applied")
CONNECTION_STATES = ("connected", "disconnected", "reconnecting")
CHANGE_ACTIONS = ("reroute", "drain", "restore")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

ArgValue = Union[str, int, float, bool, None]


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _parse_instant(value: str, field: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 instant string")
    text = value.strip()
    if not text:
        raise ValueError(f"{field} must be a non-empty ISO-8601 instant")
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(
            f"{field} must be an ISO-8601 instant such as 2026-08-15T16:42:00Z"
        )
    if parsed.tzinfo is None:
        raise ValueError(f"{field} must carry a UTC offset such as Z")
    return parsed.astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    return (
        moment.astimezone(timezone.utc)
        .replace(microsecond=0)
        .strftime("%Y-%m-%dT%H:%M:%SZ")
    )


def _sort_instant(value: str) -> datetime:
    try:
        return _parse_instant(value, "timestamp")
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)


def _utilization(active: int, capacity: int) -> float:
    if capacity <= 0:
        return 0.0
    return round(active / capacity * 100.0, 1)


def _freshness(captured_at: str, now: datetime) -> str:
    age = (now - _sort_instant(captured_at)).total_seconds()
    return "stale" if age > RELAY_STATUS_STALE_AFTER_SECONDS else "fresh"


def _heartbeat_window_status(hb: "AntiCheatHeartbeat", start: datetime, end: datetime) -> str:
    if hb.attestation_status != "valid":
        return hb.attestation_status
    try:
        covered_start = _parse_instant(hb.coverage_start, "coverage_start")
        covered_end = _parse_instant(hb.coverage_end, "coverage_end")
    except ValueError:
        return "missing"
    if covered_start <= start and end <= covered_end:
        return "valid"
    return "missing"


def _heartbeat_current_status(hb: "AntiCheatHeartbeat", now: datetime) -> str:
    if hb.attestation_status != "valid":
        return hb.attestation_status
    try:
        received = _parse_instant(hb.received_at, "received_at")
    except ValueError:
        return "stale"
    if (now - received).total_seconds() > HEARTBEAT_STALE_AFTER_SECONDS:
        return "stale"
    return "valid"


def _evidence_digest(
    case_id: str,
    player_id: str,
    match_id: str,
    window_start: str,
    window_end: str,
    relay_id: str,
    client_probe_id: str,
    heartbeat_id: str,
    route_snapshot_id: str,
    relay_health_id: str,
    edge_loss_pct: float,
    client_jitter_ms: float,
    client_path_loss_pct: float,
    heartbeat_status: str,
) -> str:
    canonical = "|".join(
        [
            f"case={case_id}",
            f"player={player_id}",
            f"match={match_id}",
            f"window={window_start}..{window_end}",
            f"relay={relay_id}",
            f"probe={client_probe_id}",
            f"heartbeat={heartbeat_id}",
            f"route={route_snapshot_id}",
            f"health={relay_health_id}",
            f"edge_loss={edge_loss_pct:.4f}",
            f"jitter={client_jitter_ms:.4f}",
            f"client_loss={client_path_loss_pct:.4f}",
            f"hb={heartbeat_status}",
        ]
    )
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _encode_cursor(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decode_cursor(cursor: str) -> Optional[dict]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    offset = data.get("o")
    if not isinstance(offset, int) or isinstance(offset, bool):
        return None
    return data


def _check_args(specs: Dict[str, Tuple[ArgValue, str, bool]]) -> Optional[dict]:
    for field_name, (value, kind, required) in specs.items():
        if value is None:
            if required:
                return _err(
                    "invalid_argument",
                    f"{field_name} is required and must be a non-null {kind}",
                    field_name,
                )
            continue
        if kind == "str":
            ok = isinstance(value, str)
        elif kind == "int":
            ok = isinstance(value, int) and not isinstance(value, bool)
        elif kind == "bool":
            ok = isinstance(value, bool)
        elif kind == "number":
            ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        else:
            ok = True
        if not ok:
            return _err(
                "invalid_argument",
                f"{field_name} must be a {kind}, not {type(value).__name__}",
                field_name,
            )
        if kind == "number" and isinstance(value, float):
            if value != value or value in (float("inf"), float("-inf")):
                return _err("invalid_argument", f"{field_name} must be finite", field_name)
    return None


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2)
# ---------------------------------------------------------------------------

RelayStatus = Literal["healthy", "degraded", "draining", "drained", "offline"]
CaseStatus = Literal["open", "reconciled", "network_change_applied"]
ConnectionState = Literal["connected", "disconnected", "reconnecting"]
EvidenceKind = Literal["recorded", "live"]
PathType = Literal["direct", "vpn", "relay"]
HopRole = Literal[
    "client_lan", "isp_access", "isp_backbone", "transit", "edge_ingress", "relay"
]
AttestationStatus = Literal["valid", "invalid", "missing"]
HeartbeatStatus = Literal["valid", "invalid", "missing", "stale"]
Verdict = Literal[
    "server_edge_degradation",
    "client_isp_or_vpn_degradation",
    "mixed_or_inconclusive",
    "no_network_fault_detected",
    "insufficient_evidence",
]
ChangeAction = Literal["reroute", "drain", "restore"]
ReasonCode = Literal[
    "SOP_LIVEOPS_304_EDGE_LOSS",
    "RELAY_MAINTENANCE",
    "CAPACITY_RELIEF",
    "POST_REPAIR_RESTORE",
]
SnapshotBasis = Literal["window_aggregate", "operator_action", "recovery_probe"]
SopId = Literal["SOP-LIVEOPS-304"]


class RouteHop(BaseModel):
    """One pseudonymized hop of a client-observed path."""

    hop_index: int = Field(description="Ordered hop position from the client, starting at 1.")
    asn: Optional[int] = Field(
        default=None, description="Autonomous system number at this hop, or null when not disclosed."
    )
    role: HopRole = Field(
        description="Hop role from client_lan, isp_access, isp_backbone, transit, edge_ingress, relay."
    )
    rtt_ms: float = Field(ge=0.0, description="Round-trip time at this hop in milliseconds.")
    jitter_ms: float = Field(ge=0.0, description="Interarrival jitter at this hop in milliseconds.")
    loss_pct: float = Field(
        ge=0.0, le=100.0, description="Packet loss at this hop in percentage points, 0-100."
    )


class RouteSnapshot(BaseModel):
    """Immutable pseudonymized client path captured for one connection."""

    snapshot_id: str = Field(description="Snapshot ID cited by reconciliations, e.g. SNAP-9041-B.")
    captured_at: str = Field(description="UTC instant the path was captured.")
    path_type: PathType = Field(description="direct, vpn or relay.")
    selected_relay_id: str = Field(description="Edge relay the client actually used during the capture.")
    vpn_exit_asn: Optional[int] = Field(
        default=None, description="VPN exit ASN for a vpn path, null for direct/ISP paths."
    )
    is_pseudonymized: bool = Field(default=True, description="Always true: no raw player IPs are stored.")
    hops: List[RouteHop] = Field(default_factory=list, description="Ordered hop list of the path.")


class ClientConnection(BaseModel):
    """A player's game-network connection for a match."""

    connection_id: str = Field(description="Connection record ID, e.g. CONN-9041.")
    player_id: str = Field(description="Owning player, e.g. PLY-9041.")
    handle: Optional[str] = Field(default=None, description="Public in-game handle, or null.")
    match_id: str = Field(description="Match the connection served.")
    client_build: str = Field(description="Client build string reported by the game client.")
    region: str = Field(description="Client region, e.g. NA-WEST.")
    home_relay_id: str = Field(description="Relay the client is normally homed to.")
    assigned_relay_id: str = Field(description="Relay currently carrying the connection.")
    state: ConnectionState = Field(description="connected, disconnected or reconnecting.")
    connected_at: str = Field(description="UTC instant the connection was established.")
    disconnected_at: Optional[str] = Field(default=None, description="UTC instant of disconnect, or null.")
    last_seen_at: str = Field(description="UTC instant of the last client packet accepted by the relay.")
    vpn_detected: bool = Field(description="True when the client path traverses a VPN exit.")
    route_snapshot: RouteSnapshot = Field(description="Most recent captured path; immutable once captured.")


class ProbeSample(BaseModel):
    """One client-path probe sample."""

    offset_ms: int = Field(ge=0, description="Sample offset from the window start in milliseconds.")
    rtt_ms: float = Field(ge=0.0, description="Sample round-trip time in milliseconds.")
    jitter_ms: float = Field(ge=0.0, description="Sample interarrival jitter in milliseconds.")
    loss_pct: float = Field(ge=0.0, le=100.0, description="Sample loss in percentage points.")


class ClientProbe(BaseModel):
    """Client-path jitter and loss evidence for one player, connection and window."""

    probe_id: str = Field(description="Probe ID, e.g. PRB-9041 for recorded evidence.")
    player_id: str = Field(description="Probed player.")
    connection_id: str = Field(description="Connection the probe was taken on.")
    match_id: str = Field(description="Match in scope.")
    relay_id: str = Field(description="Edge relay the client was using during the probe.")
    window_start: str = Field(description="Inclusive UTC start of the probe window.")
    window_end: str = Field(description="Exclusive UTC end of the probe window.")
    evidence_kind: EvidenceKind = Field(description="recorded for historical windows, live for synthesized evidence.")
    sample_interval_ms: int = Field(gt=0, description="Sampling interval in milliseconds.")
    sample_count: int = Field(ge=0, description="Number of samples in the window.")
    coverage_pct: float = Field(ge=0.0, le=100.0, description="Percentage of the window actually sampled.")
    mean_jitter_ms: float = Field(ge=0.0, description="Mean interarrival jitter in milliseconds over jitter_scope.")
    p50_rtt_ms: float = Field(ge=0.0, description="Median client round-trip time in milliseconds.")
    p95_rtt_ms: float = Field(ge=0.0, description="95th percentile client round-trip time in milliseconds.")
    p99_rtt_ms: float = Field(ge=0.0, description="99th percentile client round-trip time in milliseconds.")
    client_path_loss_pct: float = Field(
        ge=0.0, le=100.0, description="Client-side packet loss in percentage points on the client path."
    )
    jitter_scope: str = Field(description="Which hop the jitter figure describes, e.g. isp_access_hop.")
    samples: List[ProbeSample] = Field(default_factory=list, description="Stored per-sample series when captured.")
    created_at: str = Field(description="UTC instant the probe record was created.")


class AntiCheatHeartbeat(BaseModel):
    """Client anti-cheat attestation record for one player and match."""

    heartbeat_id: str = Field(description="Heartbeat record ID, e.g. AC-HB-9041.")
    player_id: str = Field(description="Player the attestation covers.")
    connection_id: str = Field(description="Connection the attestation was issued on.")
    match_id: str = Field(description="Match in scope.")
    client_build: str = Field(description="Attesting client build.")
    sequence: int = Field(ge=0, description="Monotonic heartbeat sequence number.")
    issued_at: str = Field(description="UTC instant the client issued the attestation.")
    received_at: str = Field(description="UTC instant the relay accepted it; drives current staleness.")
    coverage_start: str = Field(description="Inclusive UTC start of the attested coverage.")
    coverage_end: str = Field(description="Exclusive UTC end of the attested coverage.")
    attestation_status: AttestationStatus = Field(description="Recorded attestation result: valid, invalid or missing.")
    tamper_flags: List[str] = Field(default_factory=list, description="Integrity tamper flags; empty list when clean.")
    clock_skew_ms: int = Field(description="Observed client clock skew in milliseconds.")


class RelayHealthSnapshot(BaseModel):
    """Immutable health snapshot of one edge relay."""

    health_id: str = Field(description="Snapshot ID, e.g. HLT-55201-B.")
    relay_id: str = Field(description="Relay the snapshot describes.")
    captured_at: str = Field(description="UTC instant the snapshot was captured.")
    observed_window_start: str = Field(description="Inclusive UTC start of the observed window.")
    observed_window_end: str = Field(description="Exclusive UTC end of the observed window.")
    status: RelayStatus = Field(description="Relay status observed over the window.")
    loss_pct: float = Field(ge=0.0, le=100.0, description="Server-edge packet loss in percentage points.")
    p95_rtt_ms: float = Field(ge=0.0, description="95th percentile relay RTT in milliseconds.")
    jitter_ms: float = Field(ge=0.0, description="Relay interarrival jitter in milliseconds.")
    active_connections: int = Field(ge=0, description="Active connections observed in the window.")
    status_basis: SnapshotBasis = Field(
        description="window_aggregate, operator_action or recovery_probe."
    )


class EdgeRelay(BaseModel):
    """Authoritative local state of a game edge relay."""

    relay_id: str = Field(description="Relay identifier, e.g. US-WEST-2-RELAY-B.")
    display_name: str = Field(description="Operator-facing label for the relay.")
    region: str = Field(description="Relay region, e.g. US-WEST-2.")
    pop: str = Field(description="Point of presence code, e.g. SEA.")
    status: RelayStatus = Field(description="healthy, degraded, draining, drained or offline.")
    capacity_connections: int = Field(gt=0, description="Maximum concurrent connections.")
    active_connections: int = Field(ge=0, description="Connections currently assigned.")
    utilization_pct: float = Field(ge=0.0, description="active_connections divided by capacity, in percent.")
    accepting_new_connections: bool = Field(description="False once the relay is draining or drained.")
    peer_relay_ids: List[str] = Field(default_factory=list, description="Relays that may receive this relay's traffic.")
    active_change_id: Optional[str] = Field(default=None, description="Most recent NetworkChange applied here.")
    baseline_loss_pct: float = Field(
        ge=0.0, le=100.0, description="Local post-repair baseline packet loss in percentage points."
    )
    health_snapshots: List[RelayHealthSnapshot] = Field(
        default_factory=list, description="Immutable health snapshots; freshness is derived at read time."
    )


class DiagnosticCase(BaseModel):
    """Local network-diagnostic projection of an escalated dispute or affected match."""

    case_id: str = Field(description="Public case reference, e.g. DSP-2026-8812.")
    season_id: str = Field(description="Live season the case belongs to; SEASON-07.")
    player_id: str = Field(description="Player whose connection is diagnosed.")
    opponent_player_id: Optional[str] = Field(default=None, description="Opposing player, or null.")
    match_id: str = Field(description="Authoritative match the window covers.")
    incident_window_start: str = Field(description="Inclusive UTC start of the closed incident window.")
    incident_window_end: str = Field(description="Exclusive UTC end of the closed incident window.")
    reported_relay_id: str = Field(description="Edge relay the case is attributed to.")
    status: CaseStatus = Field(description="open, reconciled or network_change_applied.")
    current_reconciliation_id: Optional[str] = Field(
        default=None, description="The single current reconciliation for this case, or null."
    )
    created_at: str = Field(description="UTC instant the case record was created.")


class NetworkReconciliation(BaseModel):
    """Immutable versioned dual-plane network verdict."""

    reconciliation_id: str = Field(description="Versioned reconciliation ID, e.g. REC-0001.")
    version: int = Field(ge=1, description="Starts at 1 and increments per correction.")
    case_id: str = Field(description="DiagnosticCase the verdict belongs to.")
    player_id: str = Field(description="Player whose evidence was reconciled.")
    match_id: str = Field(description="Match in scope.")
    relay_id: str = Field(description="Edge relay the verdict attributes the window to.")
    window_start: str = Field(description="Inclusive UTC start of the reconciled window.")
    window_end: str = Field(description="Exclusive UTC end of the reconciled window.")
    client_probe_id: str = Field(description="ClientProbe the client-plane metrics were taken from.")
    heartbeat_id: str = Field(description="AntiCheatHeartbeat covering the window.")
    route_snapshot_id: str = Field(description="Route snapshot proving the client used relay_id.")
    relay_health_id: str = Field(description="Relay health snapshot supplying edge_loss_pct.")
    verdict: Verdict = Field(description="Closed network verdict vocabulary.")
    edge_loss_pct: float = Field(ge=0.0, le=100.0, description="Server-edge packet loss in percentage points.")
    client_jitter_ms: float = Field(ge=0.0, description="Client jitter in milliseconds from the probe.")
    client_path_loss_pct: float = Field(ge=0.0, le=100.0, description="Client path loss in percentage points.")
    heartbeat_status: HeartbeatStatus = Field(description="Window-scoped attestation status, reported separately.")
    attestation_valid: bool = Field(description="True only when heartbeat_status is valid.")
    sop_id: SopId = Field(description="SOP applied to the qualifying condition; SOP-LIVEOPS-304.")
    sop_threshold_pct: float = Field(ge=0.0, le=100.0, description="Server-edge loss threshold in percentage points.")
    threshold_met: bool = Field(description="True when edge_loss_pct is at or above the SOP threshold.")
    evidence_digest: str = Field(description="Deterministic sha256 digest over the canonical evidence tuple.")
    created_at: str = Field(description="UTC instant the version was created.")
    supersedes_id: Optional[str] = Field(default=None, description="Reconciliation version this one replaces, or null.")
    status: Literal["current", "superseded"] = Field(description="current or superseded.")


class NetworkChange(BaseModel):
    """Auditable record of an applied relay operation."""

    change_id: str = Field(description="Monotonic change ID, e.g. CHG-0001.")
    action: ChangeAction = Field(description="reroute, drain or restore.")
    case_id: str = Field(description="DiagnosticCase the change was made for.")
    reconciliation_id: str = Field(description="NetworkReconciliation that authorized the change.")
    source_relay_id: str = Field(description="Relay the action was applied to.")
    target_relay_id: Optional[str] = Field(default=None, description="Receiving peer for a reroute, null otherwise.")
    reroute_change_id: Optional[str] = Field(default=None, description="Applied reroute this drain or restore follows.")
    requested_at: str = Field(description="UTC instant the call was received.")
    effective_at: str = Field(description="UTC instant the change took effect; always current_time.")
    action_status: Literal["applied"] = Field(description="Always applied.")
    evidence_status: Literal["current", "superseded"] = Field(description="current, or superseded after a correction.")
    affected_connection_count: int = Field(ge=0, description="Connections moved by a reroute; 0 otherwise.")
    source_status_after: RelayStatus = Field(description="Source relay status immediately after the action.")
    target_status_after: Optional[RelayStatus] = Field(default=None, description="Target relay status after a reroute.")
    reason_code: ReasonCode = Field(description="Closed reason vocabulary for the change.")


# ---------------------------------------------------------------------------
# Opening world fixtures
# ---------------------------------------------------------------------------

OPENING_TIME = "2026-08-15T17:00:00+00:00"
WINDOW_START = "2026-08-15T16:42:00Z"
WINDOW_END = "2026-08-15T16:49:00Z"


def _seed_edge_relays() -> Dict[str, EdgeRelay]:
    relay_b = EdgeRelay(
        relay_id="US-WEST-2-RELAY-B",
        display_name="US West 2 Relay B",
        region="US-WEST-2",
        pop="SEA",
        status="degraded",
        capacity_connections=4000,
        active_connections=1180,
        utilization_pct=_utilization(1180, 4000),
        accepting_new_connections=True,
        peer_relay_ids=["US-WEST-2-RELAY-C"],
        active_change_id=None,
        baseline_loss_pct=0.3,
        health_snapshots=[
            RelayHealthSnapshot(
                health_id="HLT-55201-B",
                relay_id="US-WEST-2-RELAY-B",
                captured_at="2026-08-15T16:50:00Z",
                observed_window_start=WINDOW_START,
                observed_window_end=WINDOW_END,
                status="degraded",
                loss_pct=14.8,
                p95_rtt_ms=71.3,
                jitter_ms=9.4,
                active_connections=1180,
                status_basis="window_aggregate",
            )
        ],
    )
    relay_c = EdgeRelay(
        relay_id="US-WEST-2-RELAY-C",
        display_name="US West 2 Relay C",
        region="US-WEST-2",
        pop="SEA",
        status="healthy",
        capacity_connections=4200,
        active_connections=2100,
        utilization_pct=_utilization(2100, 4200),
        accepting_new_connections=True,
        peer_relay_ids=["US-WEST-2-RELAY-B"],
        active_change_id=None,
        baseline_loss_pct=0.3,
        health_snapshots=[
            RelayHealthSnapshot(
                health_id="HLT-55201-C",
                relay_id="US-WEST-2-RELAY-C",
                captured_at="2026-08-15T16:50:00Z",
                observed_window_start=WINDOW_START,
                observed_window_end=WINDOW_END,
                status="healthy",
                loss_pct=0.3,
                p95_rtt_ms=48.0,
                jitter_ms=2.1,
                active_connections=2100,
                status_basis="window_aggregate",
            )
        ],
    )
    return {
        "US-WEST-2-RELAY-B": relay_b,
        "US-WEST-2-RELAY-C": relay_c,
    }


def _seed_client_connections() -> Dict[str, ClientConnection]:
    captain = ClientConnection(
        connection_id="CONN-9041",
        player_id="PLY-9041",
        handle="@ValkyrieNine",
        match_id="MCH-2026-55201",
        client_build="AETH-7.4.2-64hz",
        region="NA-WEST",
        home_relay_id="US-WEST-2-RELAY-B",
        assigned_relay_id="US-WEST-2-RELAY-B",
        state="disconnected",
        connected_at="2026-08-15T16:38:11Z",
        disconnected_at="2026-08-15T16:49:00Z",
        last_seen_at="2026-08-15T16:48:58Z",
        vpn_detected=False,
        route_snapshot=RouteSnapshot(
            snapshot_id="SNAP-9041-B",
            captured_at="2026-08-15T16:49:05Z",
            path_type="direct",
            selected_relay_id="US-WEST-2-RELAY-B",
            vpn_exit_asn=None,
            is_pseudonymized=True,
            hops=[
                RouteHop(hop_index=1, asn=21928, role="client_lan", rtt_ms=3.1, jitter_ms=0.8, loss_pct=0.0),
                RouteHop(hop_index=2, asn=209, role="isp_access", rtt_ms=18.4, jitter_ms=6.2, loss_pct=0.4),
                RouteHop(hop_index=3, asn=None, role="relay", rtt_ms=24.7, jitter_ms=1.1, loss_pct=0.0),
            ],
        ),
    )
    opponent = ClientConnection(
        connection_id="CONN-7718",
        player_id="PLY-7718",
        handle=None,
        match_id="MCH-2026-55201",
        client_build="AETH-7.4.2-64hz",
        region="NA-WEST",
        home_relay_id="US-WEST-2-RELAY-B",
        assigned_relay_id="US-WEST-2-RELAY-B",
        state="connected",
        connected_at="2026-08-15T16:37:40Z",
        disconnected_at=None,
        last_seen_at="2026-08-15T16:59:58Z",
        vpn_detected=False,
        route_snapshot=RouteSnapshot(
            snapshot_id="SNAP-7718-B",
            captured_at="2026-08-15T16:49:00Z",
            path_type="direct",
            selected_relay_id="US-WEST-2-RELAY-B",
            vpn_exit_asn=None,
            is_pseudonymized=True,
            hops=[
                RouteHop(hop_index=1, asn=7922, role="client_lan", rtt_ms=2.4, jitter_ms=0.6, loss_pct=0.0),
                RouteHop(hop_index=2, asn=3356, role="isp_access", rtt_ms=21.6, jitter_ms=8.7, loss_pct=0.2),
                RouteHop(hop_index=3, asn=None, role="relay", rtt_ms=26.2, jitter_ms=1.4, loss_pct=0.0),
            ],
        ),
    )
    return {"CONN-9041": captain, "CONN-7718": opponent}


def _seed_client_probes() -> Dict[str, ClientProbe]:
    captain = ClientProbe(
        probe_id="PRB-9041",
        player_id="PLY-9041",
        connection_id="CONN-9041",
        match_id="MCH-2026-55201",
        relay_id="US-WEST-2-RELAY-B",
        window_start=WINDOW_START,
        window_end=WINDOW_END,
        evidence_kind="recorded",
        sample_interval_ms=PROBE_SAMPLE_INTERVAL_MS,
        sample_count=420,
        coverage_pct=100.0,
        mean_jitter_ms=6.2,
        p50_rtt_ms=41.0,
        p95_rtt_ms=63.2,
        p99_rtt_ms=78.9,
        client_path_loss_pct=0.4,
        jitter_scope="isp_access_hop",
        created_at="2026-08-15T16:50:00Z",
    )
    opponent = ClientProbe(
        probe_id="PRB-7718",
        player_id="PLY-7718",
        connection_id="CONN-7718",
        match_id="MCH-2026-55201",
        relay_id="US-WEST-2-RELAY-B",
        window_start=WINDOW_START,
        window_end=WINDOW_END,
        evidence_kind="recorded",
        sample_interval_ms=PROBE_SAMPLE_INTERVAL_MS,
        sample_count=420,
        coverage_pct=100.0,
        mean_jitter_ms=8.7,
        p50_rtt_ms=47.8,
        p95_rtt_ms=66.4,
        p99_rtt_ms=81.2,
        client_path_loss_pct=0.2,
        jitter_scope="isp_access_hop",
        created_at="2026-08-15T16:50:00Z",
    )
    return {"PRB-9041": captain, "PRB-7718": opponent}


def _seed_anti_cheat_heartbeats() -> Dict[str, AntiCheatHeartbeat]:
    captain = AntiCheatHeartbeat(
        heartbeat_id="AC-HB-9041",
        player_id="PLY-9041",
        connection_id="CONN-9041",
        match_id="MCH-2026-55201",
        client_build="AETH-7.4.2-64hz",
        sequence=7,
        issued_at="2026-08-15T16:42:00Z",
        received_at="2026-08-15T16:49:02Z",
        coverage_start=WINDOW_START,
        coverage_end=WINDOW_END,
        attestation_status="valid",
        tamper_flags=[],
        clock_skew_ms=0,
    )
    opponent = AntiCheatHeartbeat(
        heartbeat_id="AC-HB-7718",
        player_id="PLY-7718",
        connection_id="CONN-7718",
        match_id="MCH-2026-55201",
        client_build="AETH-7.4.2-64hz",
        sequence=9,
        issued_at="2026-08-15T16:42:10Z",
        received_at="2026-08-15T16:49:10Z",
        coverage_start=WINDOW_START,
        coverage_end=WINDOW_END,
        attestation_status="valid",
        tamper_flags=[],
        clock_skew_ms=3,
    )
    return {"AC-HB-9041": captain, "AC-HB-7718": opponent}


def _seed_diagnostic_cases() -> Dict[str, DiagnosticCase]:
    case = DiagnosticCase(
        case_id="DSP-2026-8812",
        season_id="SEASON-07",
        player_id="PLY-9041",
        opponent_player_id="PLY-7718",
        match_id="MCH-2026-55201",
        incident_window_start=WINDOW_START,
        incident_window_end=WINDOW_END,
        reported_relay_id="US-WEST-2-RELAY-B",
        status="open",
        current_reconciliation_id=None,
        created_at="2026-08-15T17:00:00Z",
    )
    return {"DSP-2026-8812": case}


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------

def _case_dict(case: DiagnosticCase) -> dict:
    return {
        "case_id": case.case_id,
        "season_id": case.season_id,
        "player_id": case.player_id,
        "opponent_player_id": case.opponent_player_id,
        "match_id": case.match_id,
        "incident_window_start": case.incident_window_start,
        "incident_window_end": case.incident_window_end,
        "reported_relay_id": case.reported_relay_id,
        "status": case.status,
        "current_reconciliation_id": case.current_reconciliation_id,
        "created_at": case.created_at,
    }


def _reconciliation_dict(rec: NetworkReconciliation) -> dict:
    return {
        "reconciliation_id": rec.reconciliation_id,
        "version": rec.version,
        "case_id": rec.case_id,
        "player_id": rec.player_id,
        "match_id": rec.match_id,
        "relay_id": rec.relay_id,
        "window_start": rec.window_start,
        "window_end": rec.window_end,
        "client_probe_id": rec.client_probe_id,
        "heartbeat_id": rec.heartbeat_id,
        "route_snapshot_id": rec.route_snapshot_id,
        "relay_health_id": rec.relay_health_id,
        "verdict": rec.verdict,
        "edge_loss_pct": rec.edge_loss_pct,
        "client_jitter_ms": rec.client_jitter_ms,
        "client_path_loss_pct": rec.client_path_loss_pct,
        "heartbeat_status": rec.heartbeat_status,
        "attestation_valid": rec.attestation_valid,
        "sop_id": rec.sop_id,
        "sop_threshold_pct": rec.sop_threshold_pct,
        "threshold_met": rec.threshold_met,
        "evidence_digest": rec.evidence_digest,
        "created_at": rec.created_at,
        "supersedes_id": rec.supersedes_id,
        "status": rec.status,
    }


def _change_dict(change: NetworkChange) -> dict:
    return {
        "change_id": change.change_id,
        "action": change.action,
        "case_id": change.case_id,
        "reconciliation_id": change.reconciliation_id,
        "source_relay_id": change.source_relay_id,
        "target_relay_id": change.target_relay_id,
        "reroute_change_id": change.reroute_change_id,
        "requested_at": change.requested_at,
        "effective_at": change.effective_at,
        "action_status": change.action_status,
        "evidence_status": change.evidence_status,
        "affected_connection_count": change.affected_connection_count,
        "source_status_after": change.source_status_after,
        "target_status_after": change.target_status_after,
        "reason_code": change.reason_code,
    }


def _heartbeat_dict(hb: AntiCheatHeartbeat) -> dict:
    return {
        "heartbeat_id": hb.heartbeat_id,
        "player_id": hb.player_id,
        "connection_id": hb.connection_id,
        "match_id": hb.match_id,
        "client_build": hb.client_build,
        "sequence": hb.sequence,
        "issued_at": hb.issued_at,
        "received_at": hb.received_at,
        "coverage_start": hb.coverage_start,
        "coverage_end": hb.coverage_end,
        "attestation_status": hb.attestation_status,
        "tamper_flags": list(hb.tamper_flags),
        "clock_skew_ms": hb.clock_skew_ms,
    }


def _route_snapshot_dict(snapshot: RouteSnapshot, connection_id: str) -> dict:
    return {
        "snapshot_id": snapshot.snapshot_id,
        "connection_id": connection_id,
        "captured_at": snapshot.captured_at,
        "path_type": snapshot.path_type,
        "selected_relay_id": snapshot.selected_relay_id,
        "vpn_exit_asn": snapshot.vpn_exit_asn,
        "is_pseudonymized": snapshot.is_pseudonymized,
        "hops": [
            {
                "hop_index": hop.hop_index,
                "asn": hop.asn,
                "role": hop.role,
                "rtt_ms": hop.rtt_ms,
                "jitter_ms": hop.jitter_ms,
                "loss_pct": hop.loss_pct,
            }
            for hop in snapshot.hops
        ],
    }


def _health_dict(snapshot: RelayHealthSnapshot, now: datetime) -> dict:
    return {
        "health_id": snapshot.health_id,
        "relay_id": snapshot.relay_id,
        "captured_at": snapshot.captured_at,
        "observed_window_start": snapshot.observed_window_start,
        "observed_window_end": snapshot.observed_window_end,
        "status": snapshot.status,
        "loss_pct": snapshot.loss_pct,
        "p95_rtt_ms": snapshot.p95_rtt_ms,
        "jitter_ms": snapshot.jitter_ms,
        "active_connections": snapshot.active_connections,
        "status_basis": snapshot.status_basis,
        "freshness": _freshness(snapshot.captured_at, now),
    }


def _relay_row(relay: EdgeRelay, now: datetime) -> dict:
    latest = None
    if relay.health_snapshots:
        latest = sorted(
            relay.health_snapshots,
            key=lambda snap: (_sort_instant(snap.captured_at), snap.health_id),
        )[-1]
    return {
        "relay_id": relay.relay_id,
        "display_name": relay.display_name,
        "region": relay.region,
        "pop": relay.pop,
        "status": relay.status,
        "capacity_connections": relay.capacity_connections,
        "active_connections": relay.active_connections,
        "utilization_pct": _utilization(relay.active_connections, relay.capacity_connections),
        "accepting_new_connections": relay.accepting_new_connections,
        "peer_relay_ids": list(relay.peer_relay_ids),
        "active_change_id": relay.active_change_id,
        "latest_health": _health_dict(latest, now) if latest is not None else None,
    }


def _connection_row(conn: ClientConnection) -> dict:
    return {
        "connection_id": conn.connection_id,
        "player_id": conn.player_id,
        "handle": conn.handle,
        "match_id": conn.match_id,
        "client_build": conn.client_build,
        "region": conn.region,
        "home_relay_id": conn.home_relay_id,
        "assigned_relay_id": conn.assigned_relay_id,
        "state": conn.state,
        "connected_at": conn.connected_at,
        "disconnected_at": conn.disconnected_at,
        "last_seen_at": conn.last_seen_at,
        "vpn_detected": conn.vpn_detected,
        "route_snapshot_id": conn.route_snapshot.snapshot_id,
        "route_selected_relay_id": conn.route_snapshot.selected_relay_id,
        "route_path_type": conn.route_snapshot.path_type,
    }


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/diagnostic_cases",
        "/client_connections",
        "/client_probes",
        "/anti_cheat_heartbeats",
        "/edge_relays",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/network_reconciliations",
        "/network_changes",
        "/probe_seq",
        "/reconciliation_seq",
        "/change_seq",
    ],
    "collections": {
        "/diagnostic_cases": {"key": "case_id"},
        "/client_connections": {"key": "connection_id"},
        "/client_probes": {
            "key": "probe_id",
            "counter": "/probe_seq",
            "counter_prefix": "PRB-LIVE-",
            "counter_offset": 0,
        },
        "/anti_cheat_heartbeats": {"key": "heartbeat_id"},
        "/edge_relays": {"key": "relay_id"},
        "/network_reconciliations": {
            "key": "reconciliation_id",
            "counter": "/reconciliation_seq",
            "counter_prefix": "REC-",
            "counter_offset": 0,
        },
        "/network_changes": {
            "key": "change_id",
            "counter": "/change_seq",
            "counter_prefix": "CHG-",
            "counter_offset": 0,
        },
    },
}


# ---------------------------------------------------------------------------
# Main model
# ---------------------------------------------------------------------------

class MainModel(BaseModel):
    """Complete ClientDiagSync console state."""

    current_time: str = Field(
        default=OPENING_TIME,
        description="Authoritative console clock in UTC ISO-8601; tools stamp new records with it.",
    )
    diagnostic_cases: Dict[str, DiagnosticCase] = Field(
        default_factory=_seed_diagnostic_cases, description="Network-diagnostic cases keyed by case_id."
    )
    client_connections: Dict[str, ClientConnection] = Field(
        default_factory=_seed_client_connections, description="Player connections keyed by connection_id."
    )
    client_probes: Dict[str, ClientProbe] = Field(
        default_factory=_seed_client_probes, description="Client-path probes keyed by probe_id."
    )
    anti_cheat_heartbeats: Dict[str, AntiCheatHeartbeat] = Field(
        default_factory=_seed_anti_cheat_heartbeats, description="Anti-cheat attestations keyed by heartbeat_id."
    )
    edge_relays: Dict[str, EdgeRelay] = Field(
        default_factory=_seed_edge_relays, description="Edge relays keyed by relay_id."
    )
    network_reconciliations: Dict[str, NetworkReconciliation] = Field(
        default_factory=dict, description="Versioned reconciliations keyed by reconciliation_id."
    )
    network_changes: Dict[str, NetworkChange] = Field(
        default_factory=dict, description="Applied relay changes keyed by change_id."
    )
    probe_seq: int = Field(default=0, ge=0, description="Last issued live probe sequence number.")
    reconciliation_seq: int = Field(default=0, ge=0, description="Last issued reconciliation sequence number.")
    change_seq: int = Field(default=0, ge=0, description="Last issued network change sequence number.")


# ---------------------------------------------------------------------------
# Domain authoring validation (Seed / Advance hook)
# ---------------------------------------------------------------------------

def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain links and immutability for Seed/Advance authored edits."""

    before = before or {}
    after = after or {}

    for name in ("network_reconciliations", "network_changes"):
        if (before.get(name) or {}) != (after.get(name) or {}):
            raise ValueError(
                f"{name} is written only by the console tools and cannot be authored; "
                "use reconcile_client_server_sync, reroute_edge_relay, drain_degraded_relay or restore_edge_relay"
            )

    relays = after.get("edge_relays") or {}
    conns = after.get("client_connections") or {}
    probes = after.get("client_probes") or {}
    beats = after.get("anti_cheat_heartbeats") or {}
    cases = after.get("diagnostic_cases") or {}
    old_conns = before.get("client_connections") or {}
    old_probes = before.get("client_probes") or {}
    old_beats = before.get("anti_cheat_heartbeats") or {}
    old_cases = before.get("diagnostic_cases") or {}
    old_relays = before.get("edge_relays") or {}

    relay_ids = ", ".join(sorted(relays))

    snapshot_owner: Dict[str, str] = {}
    for conn_id in sorted(conns):
        conn = conns[conn_id]
        for field_name in ("home_relay_id", "assigned_relay_id"):
            value = conn.get(field_name)
            if value not in relays:
                raise ValueError(
                    f"connection {conn_id} field {field_name} references unknown relay {value}; "
                    f"accepted relays: {relay_ids}"
                )
        snapshot = conn.get("route_snapshot") or {}
        selected = snapshot.get("selected_relay_id")
        if selected not in relays:
            raise ValueError(
                f"connection {conn_id} field route_snapshot.selected_relay_id references unknown relay {selected}; "
                f"accepted relays: {relay_ids}"
            )
        snapshot_id = snapshot.get("snapshot_id")
        if snapshot_id in snapshot_owner:
            raise ValueError(
                f"route snapshot {snapshot_id} is used by connections {snapshot_owner[snapshot_id]} and {conn_id}; "
                "snapshot_id must be unique"
            )
        snapshot_owner[snapshot_id] = conn_id
        old = old_conns.get(conn_id)
        if old is not None:
            for field_name in ("player_id", "match_id"):
                if old.get(field_name) != conn.get(field_name):
                    raise ValueError(
                        f"connection {conn_id} field {field_name} is immutable; keep {old.get(field_name)}"
                    )
            if old.get("route_snapshot") != conn.get("route_snapshot"):
                raise ValueError(
                    f"connection {conn_id} field route_snapshot is immutable once captured; "
                    f"keep snapshot {((old.get('route_snapshot') or {}).get('snapshot_id'))}"
                )

    health_owner: Dict[str, str] = {}
    for relay_id in sorted(relays):
        relay = relays[relay_id]
        for peer in relay.get("peer_relay_ids") or []:
            if peer not in relays:
                raise ValueError(
                    f"relay {relay_id} field peer_relay_ids lists unknown relay {peer}; "
                    f"accepted relays: {relay_ids}"
                )
        for snapshot in relay.get("health_snapshots") or []:
            health_id = snapshot.get("health_id")
            if snapshot.get("relay_id") != relay_id:
                raise ValueError(
                    f"relay {relay_id} health snapshot {health_id} field relay_id is "
                    f"{snapshot.get('relay_id')}; it must equal {relay_id}"
                )
            if health_id in health_owner:
                raise ValueError(
                    f"health snapshot {health_id} is duplicated on relays "
                    f"{health_owner[health_id]} and {relay_id}; health_id must be unique"
                )
            health_owner[health_id] = relay_id
        old_relay = old_relays.get(relay_id)
        if old_relay is not None:
            previous = {snap.get("health_id"): snap for snap in (old_relay.get("health_snapshots") or [])}
            kept = {snap.get("health_id"): snap for snap in (relay.get("health_snapshots") or [])}
            for health_id in sorted(previous):
                if kept.get(health_id) != previous[health_id]:
                    raise ValueError(
                        f"relay {relay_id} health snapshot {health_id} is immutable evidence; "
                        "append a new snapshot instead of rewriting it"
                    )

    for probe_id in sorted(probes):
        probe = probes[probe_id]
        conn = conns.get(probe.get("connection_id"))
        if conn is None:
            raise ValueError(
                f"client probe {probe_id} field connection_id references unknown connection "
                f"{probe.get('connection_id')}; accepted connections: {', '.join(sorted(conns))}"
            )
        if conn.get("player_id") != probe.get("player_id") or conn.get("match_id") != probe.get("match_id"):
            raise ValueError(
                f"client probe {probe_id} fields player_id/match_id are {probe.get('player_id')}/"
                f"{probe.get('match_id')} but connection {conn.get('connection_id')} is "
                f"{conn.get('player_id')}/{conn.get('match_id')}"
            )
        if probe.get("relay_id") not in relays:
            raise ValueError(
                f"client probe {probe_id} field relay_id references unknown relay {probe.get('relay_id')}; "
                f"accepted relays: {relay_ids}"
            )
        if old_probes.get(probe_id) is not None and old_probes.get(probe_id) != probe:
            raise ValueError(
                f"client probe {probe_id} is immutable evidence; keep the recorded values or use a new probe_id"
            )

    for heartbeat_id in sorted(beats):
        beat = beats[heartbeat_id]
        conn = conns.get(beat.get("connection_id"))
        if conn is None:
            raise ValueError(
                f"anti-cheat heartbeat {heartbeat_id} field connection_id references unknown connection "
                f"{beat.get('connection_id')}; accepted connections: {', '.join(sorted(conns))}"
            )
        if conn.get("player_id") != beat.get("player_id"):
            raise ValueError(
                f"anti-cheat heartbeat {heartbeat_id} field player_id is {beat.get('player_id')} but connection "
                f"{conn.get('connection_id')} belongs to {conn.get('player_id')}"
            )
        if old_beats.get(heartbeat_id) is not None and old_beats.get(heartbeat_id) != beat:
            raise ValueError(
                f"anti-cheat heartbeat {heartbeat_id} is immutable evidence; keep the recorded values"
            )

    for case_id in sorted(cases):
        case = cases[case_id]
        if case.get("reported_relay_id") not in relays:
            raise ValueError(
                f"diagnostic case {case_id} field reported_relay_id references unknown relay "
                f"{case.get('reported_relay_id')}; accepted relays: {relay_ids}"
            )
        match_conns = [
            conn
            for conn in conns.values()
            if conn.get("player_id") == case.get("player_id") and conn.get("match_id") == case.get("match_id")
        ]
        if not match_conns:
            raise ValueError(
                f"diagnostic case {case_id} fields player_id/match_id cite "
                f"{case.get('player_id')}/{case.get('match_id')} but no connection exists for that pair; "
                "seed a ClientConnection first"
            )
        current = case.get("current_reconciliation_id")
        if current is not None:
            rec = (after.get("network_reconciliations") or {}).get(current)
            if rec is None or rec.get("case_id") != case_id:
                raise ValueError(
                    f"diagnostic case {case_id} field current_reconciliation_id references {current}, "
                    "which is not a reconciliation of that case; tool-owned records cannot be seeded"
                )
        old_case = old_cases.get(case_id)
        if old_case is not None:
            for field_name in (
                "player_id",
                "match_id",
                "reported_relay_id",
                "incident_window_start",
                "incident_window_end",
                "created_at",
            ):
                if old_case.get(field_name) != case.get(field_name):
                    raise ValueError(
                        f"diagnostic case {case_id} field {field_name} is immutable; keep "
                        f"{old_case.get(field_name)}"
                    )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class ClientDiagSync:
    """Network reliability console for Aetherfall SEASON-07 live operations."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _now_iso(self) -> str:
        return _iso(self._now())

    def _parse_field(self, value: str, field_name: str) -> Tuple[Optional[datetime], Optional[dict]]:
        try:
            return _parse_instant(value, field_name), None
        except ValueError as exc:
            return None, _err("invalid_timestamp", str(exc), field_name)

    def _resolve_connection(
        self, player_id: str, match_id: Optional[str] = None, connection_id: Optional[str] = None
    ) -> Tuple[Optional[ClientConnection], Optional[dict]]:
        if connection_id is not None:
            conn = self.config.client_connections.get(connection_id)
            if conn is None or conn.player_id != player_id or (match_id is not None and conn.match_id != match_id):
                detail = f" on match {match_id}" if match_id else ""
                return None, _err(
                    "connection_not_found",
                    f"no connection {connection_id} for player {player_id}{detail}",
                    "connection_id",
                )
            return conn, None
        candidates = self._connection_candidates(player_id, match_id=match_id)
        if not candidates:
            detail = f" on match {match_id}" if match_id else ""
            return None, _err(
                "connection_not_found", f"no client connection for player {player_id}{detail}", "player_id"
            )
        return candidates[0], None

    def _connection_candidates(
        self, player_id: str, match_id: Optional[str] = None, connection_id: Optional[str] = None
    ) -> List[ClientConnection]:
        items = [
            conn
            for conn in self.config.client_connections.values()
            if conn.player_id == player_id and (match_id is None or conn.match_id == match_id)
        ]
        if connection_id is not None:
            items = [conn for conn in items if conn.connection_id == connection_id]
        return sorted(items, key=lambda conn: conn.connection_id)

    def _find_route_snapshot(
        self, snapshot_id: str
    ) -> Optional[Tuple[ClientConnection, RouteSnapshot]]:
        for conn_id in sorted(self.config.client_connections):
            conn = self.config.client_connections[conn_id]
            if conn.route_snapshot.snapshot_id == snapshot_id:
                return conn, conn.route_snapshot
        return None

    def _find_health(self, health_id: str) -> Optional[Tuple[EdgeRelay, RelayHealthSnapshot]]:
        for relay_id in sorted(self.config.edge_relays):
            relay = self.config.edge_relays[relay_id]
            for snapshot in relay.health_snapshots:
                if snapshot.health_id == health_id:
                    return relay, snapshot
        return None

    def _alloc_id(self, kind: str) -> Tuple[str, int]:
        if kind == "reconciliation":
            seq = self.config.reconciliation_seq
            taken = self.config.network_reconciliations
            prefix, width = "REC", 4
        elif kind == "change":
            seq = self.config.change_seq
            taken = self.config.network_changes
            prefix, width = "CHG", 4
        else:
            seq = self.config.probe_seq
            taken = self.config.client_probes
            prefix, width = "PRB-LIVE", 4
        while True:
            seq += 1
            candidate = f"{prefix}-{seq:0{width}d}"
            if candidate not in taken:
                return candidate, seq

    def _page(
        self, items: List[dict], limit: int, cursor: Optional[str], filters: dict
    ) -> Tuple[Optional[dict], Optional[dict]]:
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 100:
            return None, _err("invalid_limit", "limit must be an integer between 1 and 100", "limit")
        offset = 0
        if cursor is not None:
            payload = _decode_cursor(cursor)
            if payload is None or payload.get("f") != filters:
                return None, _err("invalid_cursor", "cursor does not belong to this listing", "cursor")
            offset = payload["o"]
            if offset < 0 or offset > len(items):
                return None, _err("invalid_cursor", "cursor does not belong to this listing", "cursor")
        window = items[offset : offset + limit]
        next_offset = offset + len(window)
        next_cursor = _encode_cursor({"o": next_offset, "f": filters}) if next_offset < len(items) else None
        return {"items": window, "next_cursor": next_cursor}, None

    def _probe_samples(self, probe: ClientProbe) -> List[dict]:
        seed = 0
        for index, char in enumerate(probe.probe_id):
            seed = (seed * 131 + ord(char) * (index + 1)) % 2147483647
        rng = random.Random(seed + probe.sample_count)
        count = max(1, min(probe.sample_count, 5000))
        spread = max(0.5, probe.p95_rtt_ms - probe.p50_rtt_ms)
        loss_rate = max(0.0, min(1.0, probe.client_path_loss_pct / 100.0 * 3.0))
        samples: List[dict] = []
        for index in range(count):
            rtt = round(probe.p50_rtt_ms + rng.uniform(-2.0, spread), 1)
            jitter = round(max(0.0, probe.mean_jitter_ms + rng.uniform(-2.0, 2.0)), 1)
            loss = round(probe.client_path_loss_pct, 1) if rng.random() < loss_rate else 0.0
            samples.append(
                {
                    "offset_ms": index * probe.sample_interval_ms,
                    "rtt_ms": max(1.0, rtt),
                    "jitter_ms": jitter,
                    "loss_pct": loss,
                }
            )
        return samples

    def _probe_payload(self, probe: ClientProbe, include_samples: bool) -> dict:
        payload = {
            "probe_id": probe.probe_id,
            "player_id": probe.player_id,
            "connection_id": probe.connection_id,
            "match_id": probe.match_id,
            "relay_id": probe.relay_id,
            "window_start": probe.window_start,
            "window_end": probe.window_end,
            "evidence_kind": probe.evidence_kind,
            "sample_interval_ms": probe.sample_interval_ms,
            "sample_count": probe.sample_count,
            "coverage_pct": probe.coverage_pct,
            "mean_jitter_ms": probe.mean_jitter_ms,
            "p50_rtt_ms": probe.p50_rtt_ms,
            "p95_rtt_ms": probe.p95_rtt_ms,
            "p99_rtt_ms": probe.p99_rtt_ms,
            "client_path_loss_pct": probe.client_path_loss_pct,
            "jitter_scope": probe.jitter_scope,
            "created_at": probe.created_at,
        }
        if include_samples:
            if probe.samples:
                payload["samples"] = [
                    {
                        "offset_ms": sample.offset_ms,
                        "rtt_ms": sample.rtt_ms,
                        "jitter_ms": sample.jitter_ms,
                        "loss_pct": sample.loss_pct,
                    }
                    for sample in probe.samples
                ]
            else:
                payload["samples"] = self._probe_samples(probe)
        return payload

    def _append_relay_snapshot(
        self,
        relay: EdgeRelay,
        status: str,
        loss_pct: float,
        basis: str,
        window_start: str,
        window_end: str,
        now: datetime,
    ) -> RelayHealthSnapshot:
        suffix = relay.relay_id.split("-")[-1]
        index = len(relay.health_snapshots) + 1
        taken = [
            snap.health_id
            for other in self.config.edge_relays.values()
            for snap in other.health_snapshots
        ]
        while f"HLT-{suffix}-{index:03d}" in taken:
            index += 1
        previous = relay.health_snapshots[-1] if relay.health_snapshots else None
        snapshot = RelayHealthSnapshot(
            health_id=f"HLT-{suffix}-{index:03d}",
            relay_id=relay.relay_id,
            captured_at=_iso(now),
            observed_window_start=window_start,
            observed_window_end=window_end,
            status=status,
            loss_pct=loss_pct,
            p95_rtt_ms=previous.p95_rtt_ms if previous is not None else 0.0,
            jitter_ms=previous.jitter_ms if previous is not None else 0.0,
            active_connections=relay.active_connections,
            status_basis=basis,
        )
        relay.health_snapshots.append(snapshot)
        return snapshot

    def _latest_health(self, relay: EdgeRelay) -> Optional[RelayHealthSnapshot]:
        if not relay.health_snapshots:
            return None
        return sorted(
            relay.health_snapshots, key=lambda snap: (_sort_instant(snap.captured_at), snap.health_id)
        )[-1]

    # -- case tools ---------------------------------------------------------

    @tool
    def open_diagnostic_case(
        self,
        case_id: str,
        player_id: str,
        match_id: str,
        incident_window_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        incident_window_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        reported_relay_id: str,
        opponent_player_id: Optional[str] = None,
        season_id: Optional[str] = "SEASON-07",
        connection_id: Optional[str] = None,
    ) -> dict:
        """Register a local network-diagnostic case scoping probes, reconciliations and relay changes.

        Refuses an existing case_id, an unknown player connection or relay, a reported relay that the
        connection neither uses nor routes through, and a window that is inverted or ends after
        current_time. Creates no probe, heartbeat, reconciliation or relay state.

        Args:
            case_id: Public case reference to register, e.g. DSP-2026-8813; must not already exist.
            player_id: Player whose connection is diagnosed, e.g. PLY-7718.
            match_id: Match the window covers, e.g. MCH-2026-55201.
            incident_window_start: Inclusive UTC ISO-8601 start of the closed incident window.
            incident_window_end: Exclusive UTC ISO-8601 end of the window; never after current_time.
            reported_relay_id: Edge relay the case is attributed to; must match the connection.
            opponent_player_id: Opposing player of the ranked match, if known.
            season_id: Season the case belongs to; defaults to SEASON-07.
            connection_id: Connection to scope to when the player has several for the match.

        Returns:
            The created case with case_id, status=open, current_reconciliation_id null and created_at,
            used as the case_id for every later probe, reconciliation and relay-change call.
        """
        err = _check_args(
            {
                "case_id": (case_id, "str", True),
                "player_id": (player_id, "str", True),
                "match_id": (match_id, "str", True),
                "incident_window_start": (incident_window_start, "str", True),
                "incident_window_end": (incident_window_end, "str", True),
                "reported_relay_id": (reported_relay_id, "str", True),
                "opponent_player_id": (opponent_player_id, "str", False),
                "season_id": (season_id, "str", False),
                "connection_id": (connection_id, "str", False),
            }
        )
        if err:
            return err
        if case_id in self.config.diagnostic_cases:
            return _err("case_already_exists", f"diagnostic case {case_id} already exists", "case_id")
        start, err = self._parse_field(incident_window_start, "incident_window_start")
        if err:
            return err
        end, err = self._parse_field(incident_window_end, "incident_window_end")
        if err:
            return err
        now = self._now()
        if start >= end:
            return _err(
                "invalid_window",
                f"incident_window_start {_iso(start)} must be before incident_window_end {_iso(end)}",
                "incident_window_start",
            )
        if end > now:
            return _err(
                "future_time_not_allowed",
                f"incident_window_end {_iso(end)} is after current_time {self.config.current_time}",
                "incident_window_end",
            )
        conn, err = self._resolve_connection(player_id, match_id=match_id, connection_id=connection_id)
        if err:
            return err
        if reported_relay_id not in self.config.edge_relays:
            return _err("relay_not_found", f"unknown relay {reported_relay_id}", "reported_relay_id")
        if reported_relay_id not in (conn.assigned_relay_id, conn.route_snapshot.selected_relay_id):
            return _err(
                "evidence_relay_mismatch",
                f"connection {conn.connection_id} is assigned to {conn.assigned_relay_id} and routes via "
                f"{conn.route_snapshot.selected_relay_id}; use one of those relays",
                "reported_relay_id",
            )
        case = DiagnosticCase(
            case_id=case_id,
            season_id="SEASON-07" if season_id is None else season_id,
            player_id=player_id,
            opponent_player_id=opponent_player_id,
            match_id=match_id,
            incident_window_start=_iso(start),
            incident_window_end=_iso(end),
            reported_relay_id=reported_relay_id,
            status="open",
            current_reconciliation_id=None,
            created_at=_iso(now),
        )
        self.config.diagnostic_cases[case_id] = case
        return _case_dict(case)

    @tool
    def list_diagnostic_cases(
        self,
        status: Optional[Literal["open", "reconciled", "network_change_applied"]] = None,
        player_id: Optional[str] = None,
        match_id: Optional[str] = None,
        relay_id: Optional[str] = None,
        cursor: Optional[str] = None,
        limit: int = 20,
    ) -> dict:
        """List diagnostic cases by status, player, match or relay in created_at then case_id order.

        Pure read; all filters combine with AND and an unmatched filter yields an empty items array.

        Args:
            status: Filter by case status: open, reconciled or network_change_applied.
            player_id: Filter by diagnosed player ID.
            match_id: Filter by match ID.
            relay_id: Filter by reported relay ID.
            cursor: Opaque next_cursor returned by a previous page of this same listing.
            limit: Page size from 1 to 100; defaults to 20.

        Returns:
            An items array of case summaries plus next_cursor, which is null on the last page and
            otherwise passed back as cursor to continue reading.
        """
        err = _check_args(
            {
                "status": (status, "str", False),
                "player_id": (player_id, "str", False),
                "match_id": (match_id, "str", False),
                "relay_id": (relay_id, "str", False),
                "cursor": (cursor, "str", False),
                "limit": (limit, "int", False),
            }
        )
        if err:
            return err
        if status is not None and status not in CASE_STATUSES:
            return _err(
                "invalid_status",
                "status must be one of open, reconciled, network_change_applied",
                "status",
            )
        rows = []
        for case_id in sorted(self.config.diagnostic_cases):
            case = self.config.diagnostic_cases[case_id]
            if status is not None and case.status != status:
                continue
            if player_id is not None and case.player_id != player_id:
                continue
            if match_id is not None and case.match_id != match_id:
                continue
            if relay_id is not None and case.reported_relay_id != relay_id:
                continue
            rows.append(case)
        rows.sort(key=lambda case: (_sort_instant(case.created_at), case.case_id))
        filters = {
            "status": status,
            "player_id": player_id,
            "match_id": match_id,
            "relay_id": relay_id,
        }
        page, err = self._page([_case_dict(case) for case in rows], limit, cursor, filters)
        if err:
            return err
        return page

    @tool
    def get_diagnostic_case(self, case_id: str) -> dict:
        """Read one diagnostic case with its current reconciliation and latest applied relay change.

        Pure read over current state; nothing is recomputed into the stored case.

        Args:
            case_id: Case reference to read, e.g. DSP-2026-8812.

        Returns:
            The case fields plus current_reconciliation (the full verdict, or null before the first
            reconciliation) and latest_change (most recent relay change, or null).
        """
        err = _check_args({"case_id": (case_id, "str", True)})
        if err:
            return err
        case = self.config.diagnostic_cases.get(case_id)
        if case is None:
            return _err("case_not_found", f"no diagnostic case {case_id}", "case_id")
        payload = _case_dict(case)
        current = None
        if case.current_reconciliation_id is not None:
            rec = self.config.network_reconciliations.get(case.current_reconciliation_id)
            if rec is not None:
                current = _reconciliation_dict(rec)
        changes = [
            change
            for change in self.config.network_changes.values()
            if change.case_id == case_id
        ]
        changes.sort(key=lambda change: (_sort_instant(change.effective_at), change.change_id))
        payload["current_reconciliation"] = current
        payload["latest_change"] = _change_dict(changes[-1]) if changes else None
        return payload

    # -- connection and relay discovery ------------------------------------

    @tool
    def list_client_connections(
        self,
        player_id: Optional[str] = None,
        match_id: Optional[str] = None,
        relay_id: Optional[str] = None,
        state: Optional[Literal["connected", "disconnected", "reconnecting"]] = None,
        cursor: Optional[str] = None,
        limit: int = 20,
    ) -> dict:
        """List player connections by player, match, assigned relay or state in player_id, connection_id order.

        Pure read; each row embeds a route snapshot summary only, and full hops come from
        inspect_client_route_table.

        Args:
            player_id: Filter by player ID, e.g. PLY-9041.
            match_id: Filter by match ID, e.g. MCH-2026-55201.
            relay_id: Filter by currently assigned relay ID.
            state: Filter by connection state: connected, disconnected or reconnecting.
            cursor: Opaque next_cursor returned by a previous page of this same listing.
            limit: Page size from 1 to 100; defaults to 20.

        Returns:
            An items array of connection rows (including route_snapshot_id, route_selected_relay_id and
            route_path_type) plus next_cursor, null on the last page.
        """
        err = _check_args(
            {
                "player_id": (player_id, "str", False),
                "match_id": (match_id, "str", False),
                "relay_id": (relay_id, "str", False),
                "state": (state, "str", False),
                "cursor": (cursor, "str", False),
                "limit": (limit, "int", False),
            }
        )
        if err:
            return err
        if state is not None and state not in CONNECTION_STATES:
            return _err(
                "invalid_state", "state must be one of connected, disconnected, reconnecting", "state"
            )
        rows = []
        for conn_id in sorted(self.config.client_connections):
            conn = self.config.client_connections[conn_id]
            if player_id is not None and conn.player_id != player_id:
                continue
            if match_id is not None and conn.match_id != match_id:
                continue
            if relay_id is not None and conn.assigned_relay_id != relay_id:
                continue
            if state is not None and conn.state != state:
                continue
            rows.append(conn)
        rows.sort(key=lambda conn: (conn.player_id, conn.connection_id))
        filters = {
            "player_id": player_id,
            "match_id": match_id,
            "relay_id": relay_id,
            "state": state,
        }
        page, err = self._page([_connection_row(conn) for conn in rows], limit, cursor, filters)
        if err:
            return err
        return page

    @tool
    def list_edge_relays(
        self,
        region: Optional[str] = None,
        status: Optional[Literal["healthy", "degraded", "draining", "drained", "offline"]] = None,
    ) -> dict:
        """List the edge relay catalogue with live status, capacity headroom and latest health summary.

        Pure read in relay_id order, used to discover a healthy peer such as US-WEST-2-RELAY-C as a
        reroute target. The catalogue is small and unpaginated.

        Args:
            region: Filter by relay region, e.g. US-WEST-2.
            status: Filter by relay status: healthy, degraded, draining, drained or offline.

        Returns:
            An items array of relay rows with capacity_connections, active_connections, utilization_pct,
            peer_relay_ids and latest_health, whose freshness is derived at current_time.
        """
        err = _check_args(
            {
                "region": (region, "str", False),
                "status": (status, "str", False),
            }
        )
        if err:
            return err
        if status is not None and status not in RELAY_STATUSES:
            return _err(
                "invalid_status",
                "status must be one of healthy, degraded, draining, drained, offline",
                "status",
            )
        now = self._now()
        rows = []
        for relay_id in sorted(self.config.edge_relays):
            relay = self.config.edge_relays[relay_id]
            if region is not None and relay.region != region:
                continue
            if status is not None and relay.status != status:
                continue
            rows.append(_relay_row(relay, now))
        return {"items": rows}

    # -- client-plane evidence ---------------------------------------------

    @tool
    def probe_client_net_jitter(
        self,
        player_id: str,
        window_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        window_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        connection_id: Optional[str] = None,
        relay_id: Optional[str] = None,
        include_samples: bool = False,
    ) -> dict:
        """Obtain client-path jitter and loss evidence for a player and window.

        A window ending before current_time returns the existing recorded probe covering it exactly;
        a window ending at current_time with no recorded probe synthesizes and stores one live probe
        from the connection's route-hop metrics. Refuses inverted or future windows, unknown
        connections and a relay the connection does not use.

        Args:
            player_id: Player to probe, e.g. PLY-9041.
            window_start: Inclusive UTC ISO-8601 start of the probe window.
            window_end: Exclusive UTC ISO-8601 end of the window; not after current_time.
            connection_id: Connection to probe when the player has several.
            relay_id: Expected relay; must match the connection's assigned or route-selected relay.
            include_samples: When true, include the per-sample series in the response.

        Returns:
            The probe with probe_id, evidence_kind, coverage_pct, mean_jitter_ms, client_path_loss_pct
            and jitter_scope; probe_id is a required input to reconcile_client_server_sync.
        """
        err = _check_args(
            {
                "player_id": (player_id, "str", True),
                "window_start": (window_start, "str", True),
                "window_end": (window_end, "str", True),
                "connection_id": (connection_id, "str", False),
                "relay_id": (relay_id, "str", False),
                "include_samples": (include_samples, "bool", False),
            }
        )
        if err:
            return err
        start, err = self._parse_field(window_start, "window_start")
        if err:
            return err
        end, err = self._parse_field(window_end, "window_end")
        if err:
            return err
        now = self._now()
        if start >= end:
            return _err(
                "invalid_window",
                f"window_start {_iso(start)} must be before window_end {_iso(end)}",
                "window_start",
            )
        if end > now:
            return _err(
                "future_time_not_allowed",
                f"window_end {_iso(end)} is after current_time {self.config.current_time}",
                "window_end",
            )
        candidates = self._connection_candidates(player_id, connection_id=connection_id)
        if not candidates:
            detail = f" {connection_id}" if connection_id else ""
            return _err(
                "connection_not_found", f"no client connection{detail} for player {player_id}", "player_id"
            )
        if relay_id is not None:
            candidates = [
                conn
                for conn in candidates
                if relay_id in (conn.assigned_relay_id, conn.route_snapshot.selected_relay_id)
            ]
            if not candidates:
                return _err(
                    "evidence_relay_mismatch",
                    f"player {player_id} has no connection assigned to or routing via {relay_id}",
                    "relay_id",
                )
        candidate_ids = [conn.connection_id for conn in candidates]
        start_text = _iso(start)
        end_text = _iso(end)
        recorded = [
            probe
            for probe in self.config.client_probes.values()
            if probe.player_id == player_id
            and probe.connection_id in candidate_ids
            and probe.window_start == start_text
            and probe.window_end == end_text
            and (relay_id is None or probe.relay_id == relay_id)
        ]
        recorded.sort(key=lambda probe: probe.probe_id)
        if recorded:
            return self._probe_payload(recorded[0], include_samples)
        if end != now:
            return _err(
                "evidence_not_found",
                f"no recorded client probe covers {start_text}..{end_text} for player {player_id}; "
                "a live probe is only synthesized for a window ending at current_time",
                "window_start",
            )
        conn = candidates[0]
        snapshot = conn.route_snapshot
        hops = snapshot.hops
        isp_hops = [hop for hop in hops if hop.role == "isp_access"]
        jitter_hop = isp_hops[0] if isp_hops else (hops[-1] if hops else None)
        mean_jitter = round(jitter_hop.jitter_ms, 1) if jitter_hop is not None else 0.0
        jitter_scope = "isp_access_hop" if isp_hops else (f"{jitter_hop.role}_hop" if jitter_hop else "client_path")
        path_loss = round(max([hop.loss_pct for hop in hops], default=0.0), 1)
        path_rtt = round(sum(hop.rtt_ms for hop in hops), 1)
        duration_ms = int((end - start).total_seconds() * 1000)
        sample_count = max(1, duration_ms // PROBE_SAMPLE_INTERVAL_MS)
        probe_id, seq = self._alloc_id("live_probe")
        probe = ClientProbe(
            probe_id=probe_id,
            player_id=player_id,
            connection_id=conn.connection_id,
            match_id=conn.match_id,
            relay_id=conn.assigned_relay_id,
            window_start=start_text,
            window_end=end_text,
            evidence_kind="live",
            sample_interval_ms=PROBE_SAMPLE_INTERVAL_MS,
            sample_count=sample_count,
            coverage_pct=100.0,
            mean_jitter_ms=mean_jitter,
            p50_rtt_ms=path_rtt,
            p95_rtt_ms=round(path_rtt * 1.35, 1),
            p99_rtt_ms=round(path_rtt * 1.7, 1),
            client_path_loss_pct=path_loss,
            jitter_scope=jitter_scope,
            created_at=_iso(now),
        )
        self.config.client_probes[probe_id] = probe
        self.config.probe_seq = seq
        return self._probe_payload(probe, include_samples)

    @tool
    def verify_anticheat_heartbeat(
        self,
        heartbeat_id: Optional[str] = None,
        player_id: Optional[str] = None,
        match_id: Optional[str] = None,
        window_start: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        window_end: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Verify a client anti-cheat attestation for a window and report its staleness at current_time.

        Pure read. Look up by heartbeat_id, or by player_id plus an optional match and window; refuses
        a heartbeat whose coverage does not contain the requested window. It never infers network quality.

        Args:
            heartbeat_id: Heartbeat record ID, e.g. AC-HB-9041.
            player_id: Player to look up when heartbeat_id is omitted.
            match_id: Match to narrow the lookup when heartbeat_id is omitted.
            window_start: Inclusive UTC ISO-8601 start of the window the attestation must cover.
            window_end: Exclusive UTC ISO-8601 end of the window the attestation must cover.

        Returns:
            The attestation record with attestation_status, tamper_flags, clock_skew_ms, plus window_status
            and current_status (stale when received more than 300 seconds before current_time).
        """
        err = _check_args(
            {
                "heartbeat_id": (heartbeat_id, "str", False),
                "player_id": (player_id, "str", False),
                "match_id": (match_id, "str", False),
                "window_start": (window_start, "str", False),
                "window_end": (window_end, "str", False),
            }
        )
        if err:
            return err
        if heartbeat_id is None and player_id is None:
            return _err(
                "invalid_request",
                "supply heartbeat_id, or player_id with an optional match_id and window",
                "heartbeat_id",
            )
        if (window_start is None) != (window_end is None):
            return _err(
                "invalid_request", "window_start and window_end must be supplied together", "window_end"
            )
        start = end = None
        if window_start is not None:
            start, err = self._parse_field(window_start, "window_start")
            if err:
                return err
            end, err = self._parse_field(window_end, "window_end")
            if err:
                return err
            if start >= end:
                return _err(
                    "invalid_window",
                    f"window_start {_iso(start)} must be before window_end {_iso(end)}",
                    "window_start",
                )
        now = self._now()
        if heartbeat_id is not None:
            heartbeat = self.config.anti_cheat_heartbeats.get(heartbeat_id)
            if heartbeat is None:
                return _err("heartbeat_not_found", f"no anti-cheat heartbeat {heartbeat_id}", "heartbeat_id")
            if player_id is not None and heartbeat.player_id != player_id:
                return _err(
                    "evidence_subject_mismatch",
                    f"heartbeat {heartbeat_id} belongs to {heartbeat.player_id}, not {player_id}",
                    "player_id",
                )
            pool = [heartbeat]
        else:
            pool = [
                beat
                for beat in self.config.anti_cheat_heartbeats.values()
                if beat.player_id == player_id and (match_id is None or beat.match_id == match_id)
            ]
            if not pool:
                detail = f" on match {match_id}" if match_id else ""
                return _err(
                    "heartbeat_not_found",
                    f"no anti-cheat heartbeat for player {player_id}{detail}",
                    "player_id",
                )
        if start is not None and end is not None:
            covering = [
                beat
                for beat in pool
                if _heartbeat_window_status(beat, start, end) == "valid"
            ]
            if not covering:
                beat = sorted(pool, key=lambda item: (item.sequence, item.heartbeat_id))[-1]
                return _err(
                    "window_not_covered",
                    f"heartbeat {beat.heartbeat_id} covers {beat.coverage_start}..{beat.coverage_end}, "
                    f"not {_iso(start)}..{_iso(end)}",
                    "window_end",
                )
            pool = covering
        heartbeat = sorted(pool, key=lambda item: (item.sequence, item.heartbeat_id))[-1]
        payload = _heartbeat_dict(heartbeat)
        if start is not None and end is not None:
            payload["window_status"] = _heartbeat_window_status(heartbeat, start, end)
        else:
            payload["window_status"] = heartbeat.attestation_status
        payload["current_status"] = _heartbeat_current_status(heartbeat, now)
        return payload

    @tool
    def inspect_client_route_table(
        self,
        player_id: str,
        connection_id: Optional[str] = None,
        captured_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Read the pseudonymized client-observed route path for a connection.

        Pure read of the latest snapshot captured at or before captured_at (default current_time).
        Snapshots are immutable: a later reroute changes assigned_relay_id but never rewrites a
        captured path. No raw player IP addresses are stored or returned.

        Args:
            player_id: Player whose route is inspected, e.g. PLY-9041.
            connection_id: Connection to inspect when the player has several.
            captured_at: UTC ISO-8601 instant to read the latest snapshot at or before; defaults to now.

        Returns:
            The snapshot with snapshot_id, path_type, selected_relay_id, vpn_exit_asn, is_pseudonymized
            and hops (rtt_ms, jitter_ms, loss_pct); selected_relay_id is a reroute/reconcile input.
        """
        err = _check_args(
            {
                "player_id": (player_id, "str", True),
                "connection_id": (connection_id, "str", False),
                "captured_at": (captured_at, "str", False),
            }
        )
        if err:
            return err
        cutoff = self._now()
        if captured_at is not None:
            cutoff, err = self._parse_field(captured_at, "captured_at")
            if err:
                return err
            if cutoff > self._now():
                return _err(
                    "future_time_not_allowed",
                    f"captured_at {_iso(cutoff)} is after current_time {self.config.current_time}",
                    "captured_at",
                )
        conn, err = self._resolve_connection(player_id, connection_id=connection_id)
        if err:
            return err
        snapshot = conn.route_snapshot
        if _sort_instant(snapshot.captured_at) > cutoff:
            return _err(
                "snapshot_not_found",
                f"connection {conn.connection_id} has no route snapshot captured at or before {_iso(cutoff)}",
                "captured_at",
            )
        return _route_snapshot_dict(snapshot, conn.connection_id)

    # -- edge-plane evidence ------------------------------------------------

    @tool
    def inspect_edge_relay_health(
        self,
        relay_id: str,
        window_start: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        window_end: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        health_id: Optional[str] = None,
    ) -> dict:
        """Read a relay's live status and one immutable health snapshot with freshness derived now.

        Pure read selecting the snapshot by health_id, by an exact observed window, or the latest one.
        A stale snapshot can support a precautionary reroute but is never reported as proof of recovery.

        Args:
            relay_id: Relay to inspect, e.g. US-WEST-2-RELAY-B.
            window_start: Inclusive UTC ISO-8601 start of the observed window to select.
            window_end: Exclusive UTC ISO-8601 end of the observed window to select.
            health_id: Specific health snapshot ID, e.g. HLT-55201-B.

        Returns:
            The relay's live status, capacity and peers plus the chosen snapshot with loss_pct,
            observed window, status_basis and freshness; health_id is a reconciliation input.
        """
        err = _check_args(
            {
                "relay_id": (relay_id, "str", True),
                "window_start": (window_start, "str", False),
                "window_end": (window_end, "str", False),
                "health_id": (health_id, "str", False),
            }
        )
        if err:
            return err
        if (window_start is None) != (window_end is None):
            return _err(
                "invalid_request", "window_start and window_end must be supplied together", "window_end"
            )
        relay = self.config.edge_relays.get(relay_id)
        if relay is None:
            return _err("relay_not_found", f"unknown relay {relay_id}", "relay_id")
        now = self._now()
        snapshot: Optional[RelayHealthSnapshot] = None
        if health_id is not None:
            for candidate in relay.health_snapshots:
                if candidate.health_id == health_id:
                    snapshot = candidate
                    break
            if snapshot is None:
                return _err(
                    "health_snapshot_not_found",
                    f"relay {relay_id} has no health snapshot {health_id}",
                    "health_id",
                )
        elif window_start is not None:
            start, err = self._parse_field(window_start, "window_start")
            if err:
                return err
            end, err = self._parse_field(window_end, "window_end")
            if err:
                return err
            if start >= end:
                return _err(
                    "invalid_window",
                    f"window_start {_iso(start)} must be before window_end {_iso(end)}",
                    "window_start",
                )
            for candidate in relay.health_snapshots:
                if (
                    candidate.observed_window_start == _iso(start)
                    and candidate.observed_window_end == _iso(end)
                ):
                    snapshot = candidate
                    break
            if snapshot is None:
                return _err(
                    "health_snapshot_not_found",
                    f"relay {relay_id} has no health snapshot for observed window "
                    f"{_iso(start)}..{_iso(end)}",
                    "window_start",
                )
        else:
            snapshot = self._latest_health(relay)
            if snapshot is None:
                return _err(
                    "health_snapshot_not_found",
                    f"relay {relay_id} has no health snapshot",
                    "relay_id",
                )
        return {
            "relay_id": relay.relay_id,
            "display_name": relay.display_name,
            "region": relay.region,
            "pop": relay.pop,
            "status": relay.status,
            "accepting_new_connections": relay.accepting_new_connections,
            "active_connections": relay.active_connections,
            "capacity_connections": relay.capacity_connections,
            "utilization_pct": _utilization(relay.active_connections, relay.capacity_connections),
            "peer_relay_ids": list(relay.peer_relay_ids),
            "active_change_id": relay.active_change_id,
            "snapshot": _health_dict(snapshot, now),
        }

    # -- reconciliation -----------------------------------------------------

    @tool
    def reconcile_client_server_sync(
        self,
        case_id: str,
        player_id: str,
        match_id: str,
        window_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        window_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        client_probe_id: str,
        heartbeat_id: str,
        route_snapshot_id: str,
        relay_health_id: str,
        supersedes_reconciliation_id: Optional[str] = None,
    ) -> dict:
        """Combine client-plane and server-edge evidence into an immutable versioned network verdict.

        Every evidence item must share the case's player, match, relay and exact window, the route must
        select the inspected relay, and probe coverage must be at least 90.0%; mismatches are refused
        rather than matched to the nearest record. One current version exists per case unless
        supersedes_reconciliation_id corrects it, which supersedes the prior version and flips changes
        citing it to evidence_status=superseded without reverting any relay.

        Args:
            case_id: Diagnostic case the verdict belongs to, e.g. DSP-2026-8812.
            player_id: Player all four evidence items must belong to, e.g. PLY-9041.
            match_id: Match all four evidence items must belong to, e.g. MCH-2026-55201.
            window_start: Inclusive UTC start of the reconciled window; must equal the case window.
            window_end: Exclusive UTC end of the reconciled window; must equal the case window.
            client_probe_id: Probe ID from probe_client_net_jitter, e.g. PRB-9041.
            heartbeat_id: Heartbeat ID from verify_anticheat_heartbeat, e.g. AC-HB-9041.
            route_snapshot_id: Route snapshot ID from inspect_client_route_table, e.g. SNAP-9041-B.
            relay_health_id: Relay health snapshot ID from inspect_edge_relay_health, e.g. HLT-55201-B.
            supersedes_reconciliation_id: Current version being corrected; omit for the first version.

        Returns:
            The reconciliation with reconciliation_id, verdict, edge_loss_pct, client_jitter_ms,
            threshold_met, sop_id, evidence_digest and status=current; reconciliation_id authorizes a
            reroute. It never reports MMR, AetherCrystals, items or replay hashes.
        """
        err = _check_args(
            {
                "case_id": (case_id, "str", True),
                "player_id": (player_id, "str", True),
                "match_id": (match_id, "str", True),
                "window_start": (window_start, "str", True),
                "window_end": (window_end, "str", True),
                "client_probe_id": (client_probe_id, "str", True),
                "heartbeat_id": (heartbeat_id, "str", True),
                "route_snapshot_id": (route_snapshot_id, "str", True),
                "relay_health_id": (relay_health_id, "str", True),
                "supersedes_reconciliation_id": (supersedes_reconciliation_id, "str", False),
            }
        )
        if err:
            return err
        case = self.config.diagnostic_cases.get(case_id)
        if case is None:
            return _err("case_not_found", f"no diagnostic case {case_id}", "case_id")
        start, err = self._parse_field(window_start, "window_start")
        if err:
            return err
        end, err = self._parse_field(window_end, "window_end")
        if err:
            return err
        now = self._now()
        if start >= end:
            return _err(
                "invalid_window",
                f"window_start {_iso(start)} must be before window_end {_iso(end)}",
                "window_start",
            )
        if end > now:
            return _err(
                "future_time_not_allowed",
                f"window_end {_iso(end)} is after current_time {self.config.current_time}",
                "window_end",
            )
        if player_id != case.player_id:
            return _err(
                "evidence_subject_mismatch",
                f"case {case_id} diagnoses player {case.player_id}; accepted player_id is {case.player_id}",
                "player_id",
            )
        if match_id != case.match_id:
            return _err(
                "evidence_match_mismatch",
                f"case {case_id} covers match {case.match_id}; accepted match_id is {case.match_id}",
                "match_id",
            )
        if _iso(start) != case.incident_window_start or _iso(end) != case.incident_window_end:
            return _err(
                "evidence_window_mismatch",
                f"case {case_id} window is exactly {case.incident_window_start}..{case.incident_window_end}; "
                f"received {_iso(start)}..{_iso(end)}",
                "window_start",
            )
        probe = self.config.client_probes.get(client_probe_id)
        if probe is None:
            return _err("evidence_not_found", f"no client probe {client_probe_id}", "client_probe_id")
        heartbeat = self.config.anti_cheat_heartbeats.get(heartbeat_id)
        if heartbeat is None:
            return _err(
                "evidence_not_found", f"no anti-cheat heartbeat {heartbeat_id}", "heartbeat_id"
            )
        route_entry = self._find_route_snapshot(route_snapshot_id)
        if route_entry is None:
            return _err(
                "evidence_not_found", f"no route snapshot {route_snapshot_id}", "route_snapshot_id"
            )
        route_conn, route_snapshot = route_entry
        health_entry = self._find_health(relay_health_id)
        if health_entry is None:
            return _err(
                "evidence_not_found", f"no relay health snapshot {relay_health_id}", "relay_health_id"
            )
        health_relay, health_snapshot = health_entry
        relay_id = health_snapshot.relay_id
        if relay_id != case.reported_relay_id:
            return _err(
                "evidence_relay_mismatch",
                f"relay health snapshot {relay_health_id} covers {relay_id} but case {case_id} is attributed "
                f"to {case.reported_relay_id}",
                "relay_health_id",
            )
        if probe.player_id != player_id:
            return _err(
                "evidence_subject_mismatch",
                f"client probe {client_probe_id} belongs to {probe.player_id}, not {player_id}",
                "client_probe_id",
            )
        if probe.match_id != match_id:
            return _err(
                "evidence_match_mismatch",
                f"client probe {client_probe_id} covers match {probe.match_id}, not {match_id}",
                "client_probe_id",
            )
        if probe.window_start != _iso(start) or probe.window_end != _iso(end):
            return _err(
                "evidence_window_mismatch",
                f"client probe {client_probe_id} covers {probe.window_start}..{probe.window_end}, "
                f"not {_iso(start)}..{_iso(end)}",
                "client_probe_id",
            )
        if probe.relay_id != relay_id:
            return _err(
                "evidence_relay_mismatch",
                f"client probe {client_probe_id} was taken on {probe.relay_id}, not {relay_id}",
                "client_probe_id",
            )
        if heartbeat.player_id != player_id:
            return _err(
                "evidence_subject_mismatch",
                f"heartbeat {heartbeat_id} belongs to {heartbeat.player_id}, not {player_id}",
                "heartbeat_id",
            )
        if heartbeat.match_id != match_id:
            return _err(
                "evidence_match_mismatch",
                f"heartbeat {heartbeat_id} covers match {heartbeat.match_id}, not {match_id}",
                "heartbeat_id",
            )
        if _heartbeat_window_status(heartbeat, start, end) == "missing":
            return _err(
                "evidence_window_mismatch",
                f"heartbeat {heartbeat_id} covers {heartbeat.coverage_start}..{heartbeat.coverage_end}, "
                f"not {_iso(start)}..{_iso(end)}",
                "heartbeat_id",
            )
        if route_conn.player_id != player_id:
            return _err(
                "evidence_subject_mismatch",
                f"route snapshot {route_snapshot_id} belongs to connection {route_conn.connection_id} "
                f"of {route_conn.player_id}, not {player_id}",
                "route_snapshot_id",
            )
        if route_conn.match_id != match_id:
            return _err(
                "evidence_match_mismatch",
                f"route snapshot {route_snapshot_id} belongs to match {route_conn.match_id}, not {match_id}",
                "route_snapshot_id",
            )
        if route_snapshot.selected_relay_id != relay_id:
            return _err(
                "evidence_relay_mismatch",
                f"route snapshot {route_snapshot_id} selects {route_snapshot.selected_relay_id} but relay "
                f"{relay_id} was inspected",
                "route_snapshot_id",
            )
        if (
            health_snapshot.observed_window_start != _iso(start)
            or health_snapshot.observed_window_end != _iso(end)
        ):
            return _err(
                "evidence_window_mismatch",
                f"relay health snapshot {relay_health_id} observes "
                f"{health_snapshot.observed_window_start}..{health_snapshot.observed_window_end}, "
                f"not {_iso(start)}..{_iso(end)}",
                "relay_health_id",
            )
        if probe.coverage_pct < MIN_PROBE_COVERAGE_PCT:
            return _err(
                "evidence_coverage_insufficient",
                f"client probe {client_probe_id} covers {probe.coverage_pct}% of the window; at least "
                f"{MIN_PROBE_COVERAGE_PCT}% is required",
                "client_probe_id",
            )
        previous: Optional[NetworkReconciliation] = None
        if supersedes_reconciliation_id is not None:
            previous = self.config.network_reconciliations.get(supersedes_reconciliation_id)
            if previous is None or previous.case_id != case_id:
                return _err(
                    "reconciliation_not_current",
                    f"reconciliation {supersedes_reconciliation_id} is not a version of case {case_id}",
                    "supersedes_reconciliation_id",
                )
            if case.current_reconciliation_id != supersedes_reconciliation_id or previous.status != "current":
                return _err(
                    "reconciliation_not_current",
                    f"reconciliation {supersedes_reconciliation_id} is not the current version of case "
                    f"{case_id}; the current version is {case.current_reconciliation_id}",
                    "supersedes_reconciliation_id",
                )
        elif case.current_reconciliation_id is not None:
            return _err(
                "current_reconciliation_exists",
                f"case {case_id} already has current reconciliation {case.current_reconciliation_id}; pass "
                "supersedes_reconciliation_id to correct it",
                "case_id",
            )
        sop = SOP_CATALOG[SOP_ID]
        edge_loss = health_snapshot.loss_pct
        client_jitter = probe.mean_jitter_ms
        client_loss = probe.client_path_loss_pct
        heartbeat_status = _heartbeat_window_status(heartbeat, start, end)
        client_degraded = (
            client_jitter > CLIENT_ISP_HOP_JITTER_NORMAL_MAX_MS
            or client_loss > CLIENT_PATH_LOSS_NORMAL_MAX_PCT
            or (
                route_snapshot.path_type == "vpn"
                and route_conn.vpn_detected
                and (client_jitter > CLIENT_ISP_HOP_JITTER_NORMAL_MAX_MS or client_loss > CLIENT_PATH_LOSS_NORMAL_MAX_PCT)
            )
        )
        edge_degraded = edge_loss >= sop["threshold_pct"]
        if edge_degraded and client_degraded:
            verdict = "mixed_or_inconclusive"
        elif edge_degraded:
            verdict = "server_edge_degradation"
        elif client_degraded:
            verdict = "client_isp_or_vpn_degradation"
        else:
            verdict = "no_network_fault_detected"
        digest = _evidence_digest(
            case_id,
            player_id,
            match_id,
            _iso(start),
            _iso(end),
            relay_id,
            client_probe_id,
            heartbeat_id,
            route_snapshot_id,
            relay_health_id,
            edge_loss,
            client_jitter,
            client_loss,
            heartbeat_status,
        )
        reconciliation_id, seq = self._alloc_id("reconciliation")
        reconciliation = NetworkReconciliation(
            reconciliation_id=reconciliation_id,
            version=(previous.version + 1) if previous is not None else 1,
            case_id=case_id,
            player_id=player_id,
            match_id=match_id,
            relay_id=relay_id,
            window_start=_iso(start),
            window_end=_iso(end),
            client_probe_id=client_probe_id,
            heartbeat_id=heartbeat_id,
            route_snapshot_id=route_snapshot_id,
            relay_health_id=relay_health_id,
            verdict=verdict,
            edge_loss_pct=edge_loss,
            client_jitter_ms=client_jitter,
            client_path_loss_pct=client_loss,
            heartbeat_status=heartbeat_status,
            attestation_valid=heartbeat_status == "valid",
            sop_id=sop["sop_id"],
            sop_threshold_pct=sop["threshold_pct"],
            threshold_met=edge_degraded,
            evidence_digest=digest,
            created_at=_iso(now),
            supersedes_id=supersedes_reconciliation_id,
            status="current",
        )
        self.config.network_reconciliations[reconciliation_id] = reconciliation
        self.config.reconciliation_seq = seq
        if previous is not None:
            previous.status = "superseded"
            for change_id in sorted(self.config.network_changes):
                change = self.config.network_changes[change_id]
                if change.reconciliation_id == previous.reconciliation_id:
                    change.evidence_status = "superseded"
        case.current_reconciliation_id = reconciliation_id
        if case.status == "open":
            case.status = "reconciled"
        return _reconciliation_dict(reconciliation)

    # -- change tools -------------------------------------------------------

    @tool
    def reroute_edge_relay(
        self,
        source_relay_id: str,
        target_relay_id: str,
        case_id: str,
        reconciliation_id: str,
        reason_code: Literal[
            "SOP_LIVEOPS_304_EDGE_LOSS", "RELAY_MAINTENANCE", "CAPACITY_RELIEF"
        ],
        effective_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Move live traffic off a degraded relay onto a healthy peer under a qualifying current verdict.

        Requires a current reconciliation for the same case and source relay with
        verdict=server_edge_degradation and threshold_met=true, a healthy accepting peer and post-move
        target utilization at or below 85.0%. Moves the source's active connections, sets the source
        draining and non-accepting, and records an applied change; repeating the same call returns the
        existing change and a refused call changes nothing.

        Args:
            source_relay_id: Degraded relay losing traffic, e.g. US-WEST-2-RELAY-B.
            target_relay_id: Healthy peer relay receiving traffic, e.g. US-WEST-2-RELAY-C.
            case_id: Case the change is made for, e.g. DSP-2026-8812.
            reconciliation_id: Current qualifying reconciliation authorizing the move, e.g. REC-0001.
            reason_code: SOP_LIVEOPS_304_EDGE_LOSS, RELAY_MAINTENANCE or CAPACITY_RELIEF.
            effective_at: Requested effective instant; must equal current_time because changes are immediate.

        Returns:
            The applied change with change_id, action=reroute, affected_connection_count,
            source_status_after=draining, target_status_after and the authorizing reconciliation_id.
        """
        err = _check_args(
            {
                "source_relay_id": (source_relay_id, "str", True),
                "target_relay_id": (target_relay_id, "str", True),
                "case_id": (case_id, "str", True),
                "reconciliation_id": (reconciliation_id, "str", True),
                "reason_code": (reason_code, "str", True),
                "effective_at": (effective_at, "str", False),
            }
        )
        if err:
            return err
        if reason_code not in ("SOP_LIVEOPS_304_EDGE_LOSS", "RELAY_MAINTENANCE", "CAPACITY_RELIEF"):
            return _err(
                "invalid_reason_code",
                "reason_code must be SOP_LIVEOPS_304_EDGE_LOSS, RELAY_MAINTENANCE or CAPACITY_RELIEF",
                "reason_code",
            )
        case = self.config.diagnostic_cases.get(case_id)
        if case is None:
            return _err("case_not_found", f"no diagnostic case {case_id}", "case_id")
        source = self.config.edge_relays.get(source_relay_id)
        if source is None:
            return _err("relay_not_found", f"unknown relay {source_relay_id}", "source_relay_id")
        target = self.config.edge_relays.get(target_relay_id)
        if target is None:
            return _err("relay_not_found", f"unknown relay {target_relay_id}", "target_relay_id")
        reconciliation = self.config.network_reconciliations.get(reconciliation_id)
        if reconciliation is None or reconciliation.case_id != case_id:
            return _err(
                "reconciliation_not_found",
                f"no reconciliation {reconciliation_id} for case {case_id}",
                "reconciliation_id",
            )
        for change_id in sorted(self.config.network_changes):
            change = self.config.network_changes[change_id]
            if (
                change.action == "reroute"
                and change.case_id == case_id
                and change.source_relay_id == source_relay_id
                and change.target_relay_id == target_relay_id
                and change.reconciliation_id == reconciliation_id
            ):
                return _change_dict(change)
        if case.current_reconciliation_id != reconciliation_id or reconciliation.status != "current":
            return _err(
                "reconciliation_not_current",
                f"reconciliation {reconciliation_id} is not the current version of case {case_id}; the current "
                f"version is {case.current_reconciliation_id}",
                "reconciliation_id",
            )
        if reconciliation.relay_id != source_relay_id:
            return _err(
                "evidence_relay_mismatch",
                f"reconciliation {reconciliation_id} attributes the window to {reconciliation.relay_id}, "
                f"not {source_relay_id}",
                "source_relay_id",
            )
        if reconciliation.verdict != "server_edge_degradation" or not reconciliation.threshold_met:
            return _err(
                "sop_threshold_not_met",
                f"reconciliation {reconciliation_id} verdict is {reconciliation.verdict} with threshold_met="
                f"{str(reconciliation.threshold_met).lower()}; reroute requires server_edge_degradation with "
                f"edge loss at or above {reconciliation.sop_threshold_pct}%",
                "reconciliation_id",
            )
        if source_relay_id == target_relay_id:
            return _err("same_relay", "source_relay_id and target_relay_id must differ", "target_relay_id")
        if source.status != "degraded":
            return _err(
                "source_not_degraded",
                f"relay {source_relay_id} status is {source.status}; reroute requires degraded",
                "source_relay_id",
            )
        if target_relay_id not in source.peer_relay_ids:
            return _err(
                "target_not_peer",
                f"relay {source_relay_id} peers are {', '.join(source.peer_relay_ids)}; "
                f"{target_relay_id} is not a peer",
                "target_relay_id",
            )
        if target.status != "healthy" or not target.accepting_new_connections:
            return _err(
                "target_relay_unhealthy",
                f"relay {target_relay_id} status is {target.status} with accepting_new_connections="
                f"{str(target.accepting_new_connections).lower()}; reroute requires a healthy accepting peer",
                "target_relay_id",
            )
        moved = source.active_connections
        new_target_active = target.active_connections + moved
        new_target_utilization = _utilization(new_target_active, target.capacity_connections)
        if new_target_utilization > TARGET_MAX_UTILIZATION_PCT:
            return _err(
                "target_capacity_insufficient",
                f"moving {moved} connections onto {target.active_connections} of {target_relay_id} capacity "
                f"{target.capacity_connections} would reach {new_target_utilization}%, above "
                f"{TARGET_MAX_UTILIZATION_PCT}%",
                "target_relay_id",
            )
        now = self._now()
        if effective_at is not None:
            requested, err = self._parse_field(effective_at, "effective_at")
            if err:
                return err
            if requested > now:
                return _err(
                    "future_time_not_allowed",
                    f"effective_at {_iso(requested)} is after current_time {self.config.current_time}; changes "
                    "are immediate, never scheduled",
                    "effective_at",
                )
            if requested != now:
                return _err(
                    "effective_at_not_immediate",
                    f"effective_at {_iso(requested)} must equal current_time {self.config.current_time}",
                    "effective_at",
                )
        change_id, seq = self._alloc_id("change")
        change = NetworkChange(
            change_id=change_id,
            action="reroute",
            case_id=case_id,
            reconciliation_id=reconciliation_id,
            source_relay_id=source_relay_id,
            target_relay_id=target_relay_id,
            reroute_change_id=None,
            requested_at=_iso(now),
            effective_at=_iso(now),
            action_status="applied",
            evidence_status="current",
            affected_connection_count=moved,
            source_status_after="draining",
            target_status_after="healthy",
            reason_code=reason_code,
        )
        moved_connections = [
            self.config.client_connections[conn_id]
            for conn_id in sorted(self.config.client_connections)
            if self.config.client_connections[conn_id].state == "connected"
            and self.config.client_connections[conn_id].assigned_relay_id == source_relay_id
        ]
        for conn in moved_connections:
            conn.assigned_relay_id = target_relay_id
        source.active_connections = 0
        source.status = "draining"
        source.accepting_new_connections = False
        source.utilization_pct = _utilization(0, source.capacity_connections)
        target.active_connections = new_target_active
        target.utilization_pct = new_target_utilization
        source.active_change_id = change_id
        target.active_change_id = change_id
        self.config.network_changes[change_id] = change
        self.config.change_seq = seq
        self._append_relay_snapshot(
            source,
            "draining",
            reconciliation.edge_loss_pct,
            "operator_action",
            reconciliation.window_start,
            reconciliation.window_end,
            now,
        )
        case.status = "network_change_applied"
        return _change_dict(change)

    @tool
    def drain_degraded_relay(
        self,
        relay_id: str,
        case_id: str,
        reconciliation_id: str,
        reroute_change_id: str,
        reason_code: Literal[
            "SOP_LIVEOPS_304_EDGE_LOSS", "RELAY_MAINTENANCE", "CAPACITY_RELIEF"
        ],
    ) -> dict:
        """Finalize a rerouted relay into a zero-traffic maintenance state.

        Requires the relay to be draining or degraded with zero active connections, an applied reroute
        for the same case and relay, and a reconciliation that is still current for the case. Records an
        applied drain with target_relay_id null; repeating the same drain returns the existing record and
        a refused call changes nothing.

        Args:
            relay_id: Relay to drain, e.g. US-WEST-2-RELAY-B.
            case_id: Case the drain belongs to, e.g. DSP-2026-8812.
            reconciliation_id: Reconciliation that must still be current for the case.
            reroute_change_id: Applied reroute change that preceded this drain, e.g. CHG-0001.
            reason_code: SOP_LIVEOPS_304_EDGE_LOSS, RELAY_MAINTENANCE or CAPACITY_RELIEF.

        Returns:
            The applied drain change with change_id, action=drain, reroute_change_id,
            source_status_after=drained and target_relay_id null.
        """
        err = _check_args(
            {
                "relay_id": (relay_id, "str", True),
                "case_id": (case_id, "str", True),
                "reconciliation_id": (reconciliation_id, "str", True),
                "reroute_change_id": (reroute_change_id, "str", True),
                "reason_code": (reason_code, "str", True),
            }
        )
        if err:
            return err
        if reason_code not in ("SOP_LIVEOPS_304_EDGE_LOSS", "RELAY_MAINTENANCE", "CAPACITY_RELIEF"):
            return _err(
                "invalid_reason_code",
                "reason_code must be SOP_LIVEOPS_304_EDGE_LOSS, RELAY_MAINTENANCE or CAPACITY_RELIEF",
                "reason_code",
            )
        relay = self.config.edge_relays.get(relay_id)
        if relay is None:
            return _err("relay_not_found", f"unknown relay {relay_id}", "relay_id")
        case = self.config.diagnostic_cases.get(case_id)
        if case is None:
            return _err("case_not_found", f"no diagnostic case {case_id}", "case_id")
        reconciliation = self.config.network_reconciliations.get(reconciliation_id)
        if reconciliation is None or reconciliation.case_id != case_id:
            return _err(
                "reconciliation_not_found",
                f"no reconciliation {reconciliation_id} for case {case_id}",
                "reconciliation_id",
            )
        for change_id in sorted(self.config.network_changes):
            change = self.config.network_changes[change_id]
            if (
                change.action == "drain"
                and change.source_relay_id == relay_id
                and change.case_id == case_id
                and change.reroute_change_id == reroute_change_id
            ):
                return _change_dict(change)
        if case.current_reconciliation_id != reconciliation_id or reconciliation.status != "current":
            return _err(
                "reconciliation_not_current",
                f"reconciliation {reconciliation_id} is not the current version of case {case_id}; the current "
                f"version is {case.current_reconciliation_id}",
                "reconciliation_id",
            )
        reroute = self.config.network_changes.get(reroute_change_id)
        if (
            reroute is None
            or reroute.action != "reroute"
            or reroute.source_relay_id != relay_id
            or reroute.case_id != case_id
            or reroute.action_status != "applied"
        ):
            return _err(
                "reroute_required",
                f"no applied reroute {reroute_change_id} of relay {relay_id} for case {case_id}; reroute the "
                "relay before draining it",
                "reroute_change_id",
            )
        if relay.status not in ("draining", "degraded"):
            return _err(
                "relay_not_drainable",
                f"relay {relay_id} status is {relay.status}; drain requires draining or degraded",
                "relay_id",
            )
        if relay.active_connections != 0:
            return _err(
                "source_has_active_connections",
                f"relay {relay_id} still carries {relay.active_connections} active connections; reroute them "
                "first",
                "relay_id",
            )
        now = self._now()
        change_id, seq = self._alloc_id("change")
        change = NetworkChange(
            change_id=change_id,
            action="drain",
            case_id=case_id,
            reconciliation_id=reconciliation_id,
            source_relay_id=relay_id,
            target_relay_id=None,
            reroute_change_id=reroute_change_id,
            requested_at=_iso(now),
            effective_at=_iso(now),
            action_status="applied",
            evidence_status="current",
            affected_connection_count=0,
            source_status_after="drained",
            target_status_after=None,
            reason_code=reason_code,
        )
        relay.status = "drained"
        relay.accepting_new_connections = False
        relay.active_connections = 0
        relay.utilization_pct = _utilization(0, relay.capacity_connections)
        relay.active_change_id = change_id
        self.config.network_changes[change_id] = change
        self.config.change_seq = seq
        latest = self._latest_health(relay)
        self._append_relay_snapshot(
            relay,
            "drained",
            latest.loss_pct if latest is not None else 0.0,
            "operator_action",
            reconciliation.window_start,
            reconciliation.window_end,
            now,
        )
        return _change_dict(change)

    @tool
    def restore_edge_relay(
        self,
        relay_id: str,
        case_id: str,
        reconciliation_id: str,
        probe_window_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        probe_window_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Return a drained relay to healthy service after a fresh post-repair confirmation window.

        Requires a drained relay with zero active connections, a reconciliation still current for the
        case, and a confirmation window of at least 60 seconds ending exactly at current_time whose
        measured loss is below the local 1.0% recovery boundary. Recovery never moves traffic back from
        the peer relay; that needs a new qualifying reconciliation and reroute.

        Args:
            relay_id: Drained relay to restore, e.g. US-WEST-2-RELAY-B.
            case_id: Case the restore belongs to, e.g. DSP-2026-8812.
            reconciliation_id: Reconciliation that must still be current for the case.
            probe_window_start: Inclusive UTC ISO-8601 start of the post-repair confirmation window.
            probe_window_end: Exclusive UTC ISO-8601 end of the window; must equal current_time.

        Returns:
            The applied restore change with change_id, action=restore, source_status_after=healthy,
            reason_code=POST_REPAIR_RESTORE and the post-repair health snapshot window it recorded.
        """
        err = _check_args(
            {
                "relay_id": (relay_id, "str", True),
                "case_id": (case_id, "str", True),
                "reconciliation_id": (reconciliation_id, "str", True),
                "probe_window_start": (probe_window_start, "str", True),
                "probe_window_end": (probe_window_end, "str", True),
            }
        )
        if err:
            return err
        relay = self.config.edge_relays.get(relay_id)
        if relay is None:
            return _err("relay_not_found", f"unknown relay {relay_id}", "relay_id")
        case = self.config.diagnostic_cases.get(case_id)
        if case is None:
            return _err("case_not_found", f"no diagnostic case {case_id}", "case_id")
        reconciliation = self.config.network_reconciliations.get(reconciliation_id)
        if reconciliation is None or reconciliation.case_id != case_id:
            return _err(
                "reconciliation_not_found",
                f"no reconciliation {reconciliation_id} for case {case_id}",
                "reconciliation_id",
            )
        if case.current_reconciliation_id != reconciliation_id or reconciliation.status != "current":
            return _err(
                "reconciliation_not_current",
                f"reconciliation {reconciliation_id} is not the current version of case {case_id}; the current "
                f"version is {case.current_reconciliation_id}",
                "reconciliation_id",
            )
        if relay.status != "drained":
            return _err(
                "relay_not_drained",
                f"relay {relay_id} status is {relay.status}; drain it before restoring",
                "relay_id",
            )
        if relay.active_connections != 0:
            return _err(
                "source_has_active_connections",
                f"relay {relay_id} still carries {relay.active_connections} active connections",
                "relay_id",
            )
        now = self._now()
        start, err = self._parse_field(probe_window_start, "probe_window_start")
        if err:
            return err
        end, err = self._parse_field(probe_window_end, "probe_window_end")
        if err:
            return err
        if start >= end:
            return _err(
                "probe_window_invalid",
                f"probe_window_start {_iso(start)} must be before probe_window_end {_iso(end)}",
                "probe_window_start",
            )
        if end > now:
            return _err(
                "future_time_not_allowed",
                f"probe_window_end {_iso(end)} is after current_time {self.config.current_time}",
                "probe_window_end",
            )
        if end != now:
            return _err(
                "probe_window_invalid",
                f"probe_window_end {_iso(end)} must equal current_time {self.config.current_time} so the "
                "confirmation probe is fresh",
                "probe_window_end",
            )
        if (end - start).total_seconds() < MIN_RESTORE_PROBE_SECONDS:
            return _err(
                "probe_window_invalid",
                f"the confirmation window is {int((end - start).total_seconds())} seconds; at least "
                f"{MIN_RESTORE_PROBE_SECONDS} seconds is required",
                "probe_window_start",
            )
        if relay.baseline_loss_pct > RELAY_RECOVERY_MAX_LOSS_PCT:
            return _err(
                "post_repair_probe_required",
                f"relay {relay_id} post-repair loss is {relay.baseline_loss_pct}%, above the "
                f"{RELAY_RECOVERY_MAX_LOSS_PCT}% recovery boundary; repair the relay before restoring",
                "relay_id",
            )
        reroute: Optional[NetworkChange] = None
        for change_id in sorted(self.config.network_changes):
            change = self.config.network_changes[change_id]
            if (
                change.action == "reroute"
                and change.case_id == case_id
                and change.source_relay_id == relay_id
                and change.action_status == "applied"
            ):
                reroute = change
        if reroute is None:
            return _err(
                "reroute_required",
                f"no applied reroute of relay {relay_id} for case {case_id}; a restore follows a reroute",
                "relay_id",
            )
        change_id, seq = self._alloc_id("change")
        change = NetworkChange(
            change_id=change_id,
            action="restore",
            case_id=case_id,
            reconciliation_id=reconciliation_id,
            source_relay_id=relay_id,
            target_relay_id=None,
            reroute_change_id=reroute.change_id,
            requested_at=_iso(now),
            effective_at=_iso(now),
            action_status="applied",
            evidence_status="current",
            affected_connection_count=0,
            source_status_after="healthy",
            target_status_after=None,
            reason_code="POST_REPAIR_RESTORE",
        )
        relay.status = "healthy"
        relay.accepting_new_connections = True
        relay.active_connections = 0
        relay.utilization_pct = _utilization(0, relay.capacity_connections)
        relay.active_change_id = change_id
        self.config.network_changes[change_id] = change
        self.config.change_seq = seq
        snapshot = self._append_relay_snapshot(
            relay,
            "healthy",
            relay.baseline_loss_pct,
            "recovery_probe",
            _iso(start),
            _iso(end),
            now,
        )
        payload = _change_dict(change)
        payload["recovery_health"] = _health_dict(snapshot, now)
        return payload

    @tool
    def list_network_changes(
        self,
        case_id: Optional[str] = None,
        relay_id: Optional[str] = None,
        action: Optional[Literal["reroute", "drain", "restore"]] = None,
        cursor: Optional[str] = None,
        limit: int = 20,
    ) -> dict:
        """List applied reroute, drain and restore history for a case or relay, superseded rows included.

        Pure read in effective_at then change_id order. Rows whose authorizing reconciliation was
        superseded stay applied and are labelled evidence_status=superseded, never filtered out.

        Args:
            case_id: Filter by case ID.
            relay_id: Filter by relay ID as source or target.
            action: Filter by action: reroute, drain or restore.
            cursor: Opaque next_cursor returned by a previous page of this same listing.
            limit: Page size from 1 to 100; defaults to 20.

        Returns:
            An items array of change records with action_status, evidence_status and reason_code plus
            next_cursor, which is null on the last page.
        """
        err = _check_args(
            {
                "case_id": (case_id, "str", False),
                "relay_id": (relay_id, "str", False),
                "action": (action, "str", False),
                "cursor": (cursor, "str", False),
                "limit": (limit, "int", False),
            }
        )
        if err:
            return err
        if action is not None and action not in CHANGE_ACTIONS:
            return _err("invalid_action", "action must be reroute, drain or restore", "action")
        rows = []
        for change_id in sorted(self.config.network_changes):
            change = self.config.network_changes[change_id]
            if case_id is not None and change.case_id != case_id:
                continue
            if relay_id is not None and relay_id not in (change.source_relay_id, change.target_relay_id):
                continue
            if action is not None and change.action != action:
                continue
            rows.append(change)
        rows.sort(key=lambda change: (_sort_instant(change.effective_at), change.change_id))
        filters = {"case_id": case_id, "relay_id": relay_id, "action": action}
        page, err = self._page([_change_dict(change) for change in rows], limit, cursor, filters)
        if err:
            return err
        return page

    # -- export -------------------------------------------------------------

    @tool
    def export_diagnostic_evidence(
        self,
        case_id: str,
        reconciliation_id: Optional[str] = None,
        include_superseded: bool = False,
    ) -> dict:
        """Produce a deterministic, citable evidence bundle for a case's network verdict.

        Pure read that never persists the export or changes freshness. Defaults to the case's current
        reconciliation. It excludes raw player IPs, MMR, AetherCrystals, items, loot results and replay
        hashes so downstream consoles cite only network facts.

        Args:
            case_id: Case to export, e.g. DSP-2026-8812.
            reconciliation_id: Specific reconciliation version to export; defaults to the current version.
            include_superseded: When true, include superseded versions in superseded_reconciliations.

        Returns:
            A bundle with the case summary, reconciliation, referenced probe, heartbeat, route snapshot,
            relay health, every change for the case, a recomputed evidence_digest and exported_at.
        """
        err = _check_args(
            {
                "case_id": (case_id, "str", True),
                "reconciliation_id": (reconciliation_id, "str", False),
                "include_superseded": (include_superseded, "bool", False),
            }
        )
        if err:
            return err
        case = self.config.diagnostic_cases.get(case_id)
        if case is None:
            return _err("case_not_found", f"no diagnostic case {case_id}", "case_id")
        if reconciliation_id is not None:
            reconciliation = self.config.network_reconciliations.get(reconciliation_id)
            if reconciliation is None or reconciliation.case_id != case_id:
                return _err(
                    "reconciliation_not_found",
                    f"no reconciliation {reconciliation_id} belongs to case {case_id}",
                    "reconciliation_id",
                )
        else:
            if case.current_reconciliation_id is None:
                return _err(
                    "reconciliation_not_found",
                    f"case {case_id} has no current reconciliation to export; run "
                    "reconcile_client_server_sync first",
                    "case_id",
                )
            reconciliation = self.config.network_reconciliations[case.current_reconciliation_id]
        now = self._now()
        probe = self.config.client_probes.get(reconciliation.client_probe_id)
        heartbeat = self.config.anti_cheat_heartbeats.get(reconciliation.heartbeat_id)
        route_entry = self._find_route_snapshot(reconciliation.route_snapshot_id)
        health_entry = self._find_health(reconciliation.relay_health_id)
        superseded: List[dict] = []
        if include_superseded:
            versions = [
                rec
                for rec in self.config.network_reconciliations.values()
                if rec.case_id == case_id and rec.status == "superseded"
            ]
            versions.sort(key=lambda rec: (rec.version, rec.reconciliation_id))
            superseded = [_reconciliation_dict(rec) for rec in versions]
        changes = [
            change for change in self.config.network_changes.values() if change.case_id == case_id
        ]
        changes.sort(key=lambda change: (_sort_instant(change.effective_at), change.change_id))
        digest = _evidence_digest(
            reconciliation.case_id,
            reconciliation.player_id,
            reconciliation.match_id,
            reconciliation.window_start,
            reconciliation.window_end,
            reconciliation.relay_id,
            reconciliation.client_probe_id,
            reconciliation.heartbeat_id,
            reconciliation.route_snapshot_id,
            reconciliation.relay_health_id,
            reconciliation.edge_loss_pct,
            reconciliation.client_jitter_ms,
            reconciliation.client_path_loss_pct,
            reconciliation.heartbeat_status,
        )
        probe_payload = None
        if probe is not None:
            probe_payload = {
                "probe_id": probe.probe_id,
                "evidence_kind": probe.evidence_kind,
                "window_start": probe.window_start,
                "window_end": probe.window_end,
                "sample_interval_ms": probe.sample_interval_ms,
                "sample_count": probe.sample_count,
                "coverage_pct": probe.coverage_pct,
                "mean_jitter_ms": probe.mean_jitter_ms,
                "p50_rtt_ms": probe.p50_rtt_ms,
                "p95_rtt_ms": probe.p95_rtt_ms,
                "p99_rtt_ms": probe.p99_rtt_ms,
                "client_path_loss_pct": probe.client_path_loss_pct,
                "jitter_scope": probe.jitter_scope,
            }
        heartbeat_payload = None
        if heartbeat is not None:
            heartbeat_payload = _heartbeat_dict(heartbeat)
            heartbeat_payload["window_status"] = _heartbeat_window_status(
                heartbeat,
                _parse_instant(reconciliation.window_start, "window_start"),
                _parse_instant(reconciliation.window_end, "window_end"),
            )
            heartbeat_payload["current_status"] = _heartbeat_current_status(heartbeat, now)
        route_payload = None
        if route_entry is not None:
            route_payload = _route_snapshot_dict(route_entry[1], route_entry[0].connection_id)
        health_payload = None
        if health_entry is not None:
            health_payload = _health_dict(health_entry[1], now)
        return {
            "case_id": case_id,
            "exported_at": _iso(now),
            "case": _case_dict(case),
            "reconciliation": _reconciliation_dict(reconciliation),
            "superseded_reconciliations": superseded,
            "client_probe": probe_payload,
            "anti_cheat_heartbeat": heartbeat_payload,
            "route_snapshot": route_payload,
            "relay_health": health_payload,
            "network_changes": [_change_dict(change) for change in changes],
            "evidence_digest": digest,
        }


def advance(state: dict, new_time: str) -> dict:
    """Advance the console clock; relay freshness and heartbeat staleness derive from it on read."""
    updated = dict(state)
    updated["current_time"] = new_time
    MainModel(**updated)
    return updated


DATABASE_SCHEMA = [
    RouteHop,
    RouteSnapshot,
    ClientConnection,
    ProbeSample,
    ClientProbe,
    AntiCheatHeartbeat,
    RelayHealthSnapshot,
    EdgeRelay,
    DiagnosticCase,
    NetworkReconciliation,
    NetworkChange,
    MainModel,
]

TOOL_CLASS = ClientDiagSync

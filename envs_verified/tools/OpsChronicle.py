"""OpsChronicle — Incident Commander workspace for KubeChronicle incident INC-K8S-4092.

Records a typed causal graph, bounded incident summaries, service-owner pages, war-room
threads and versioned customer status advisories.  Every record cites the member that
owns the underlying fact; nothing here authorizes cluster, code, or security action.
"""

import hashlib
import math
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Fixed reference data
# ---------------------------------------------------------------------------

INCIDENT_ID = "INC-K8S-4092"
LOCAL_TZ_NAME = "America/Denver"

NODE_TYPES = [
    "service",
    "deployment",
    "commit",
    "cronjob",
    "pvc",
    "webhook",
    "symptom",
    "remediation",
]
EDGE_RELATIONS = ["caused", "contributed_to", "amplified"]
EVIDENCE_SOURCES = [
    "TraceSQLVault",
    "RepoASTBox",
    "ClusterControl",
    "ChangeGate",
    "OpsChronicle",
]
ADVISORY_STATUS_ORDER = [
    "investigating",
    "identified",
    "monitoring",
    "resolved",
    "postmortem",
]
ADVISORY_IMPACTS = ["none", "minor", "major", "critical"]
PAGE_URGENCIES = ["high", "low", "critical"]
STATUS_COMPONENTS: Dict[str, str] = {
    "checkout-api": "Checkout API",
    "payments-processing": "Payments Processing",
    "webhook-delivery": "Partner Webhook Delivery",
}

SUMMARY_LIMIT = 4096
ADVISORY_BODY_LIMIT = 4096
MESSAGE_LIMIT = 4000
PAGE_REASON_LIMIT = 1000
SUPERSEDE_REASON_LIMIT = 500
REF_LIMIT = 200
LABEL_LIMIT = 200
EVIDENCE_REF_LIMIT = 512
NOTE_LIMIT = 1000
RETRACTION_REASON_LIMIT = 500
NODE_OUTPUT_CAP = 200
EDGE_OUTPUT_CAP = 400
PATH_OUTPUT_CAP = 200

NodeType = Literal[
    "service", "deployment", "commit", "cronjob", "pvc", "webhook", "symptom", "remediation"
]
EdgeRelation = Literal["caused", "contributed_to", "amplified"]
EvidenceSource = Literal[
    "TraceSQLVault", "RepoASTBox", "ClusterControl", "ChangeGate", "OpsChronicle"
]
AdvisoryStatus = Literal["investigating", "identified", "monitoring", "resolved", "postmortem"]
AdvisoryImpact = Literal["none", "minor", "major", "critical"]
PageUrgency = Literal["high", "low", "critical"]
RecordState = Literal["active", "retracted"]
Direction = Literal["downstream", "causes", "both"]

try:  # pragma: no cover - tz database availability differs between runtimes
    from zoneinfo import ZoneInfo

    _LOCAL_TZ = ZoneInfo(LOCAL_TZ_NAME)
except Exception:  # pragma: no cover
    _LOCAL_TZ = timezone(timedelta(hours=-6))


def _parse_instant(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("timestamp must be a string")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _local_stamp(current_time: str) -> str:
    rendered = _parse_instant(current_time).astimezone(_LOCAL_TZ).replace(microsecond=0)
    return rendered.isoformat()


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    body: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _text(
    value: object, field: str, max_len: Optional[int] = None, min_len: int = 1
) -> "tuple[Optional[str], Optional[dict]]":
    if not isinstance(value, str):
        return None, _err("validation_error", f"{field} must be a string", field)
    count = len(value)
    if count < min_len:
        return None, _err("validation_error", f"{field} must be non-empty", field)
    if max_len is not None and count > max_len:
        return None, _err(
            "validation_error",
            f"{field} is {count} code points; limit is {max_len}",
            field,
        )
    return value, None


def _choice(value: object, field: str, allowed: List[str]) -> "tuple[Optional[str], Optional[dict]]":
    if not isinstance(value, str) or value not in allowed:
        return None, _err(
            "validation_error",
            f"unknown {field} {value!r}; allowed values are {allowed}",
            field,
        )
    return value, None


def _choice_list(
    value: object, field: str, allowed: List[str]
) -> "tuple[Optional[List[str]], Optional[dict]]":
    if value is None:
        return None, None
    if not isinstance(value, list):
        return None, _err("validation_error", f"{field} must be an array of strings", field)
    picked: List[str] = []
    for item in value:
        if not isinstance(item, str) or item not in allowed:
            return None, _err(
                "validation_error",
                f"unknown {field} value {item!r}; allowed values are {allowed}",
                field,
            )
        if item not in picked:
            picked.append(item)
    return picked, None


def _attributes(
    value: object,
) -> "tuple[Optional[Dict[str, Union[str, int, float]]], Optional[dict]]":
    if value is None:
        return None, None
    if not isinstance(value, dict):
        return None, _err(
            "validation_error",
            "attributes must be an object of string keys to string or finite-number values",
            "attributes",
        )
    cleaned: Dict[str, Union[str, int, float]] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not key:
            return None, _err(
                "validation_error", "attributes keys must be non-empty strings", "attributes"
            )
        if len(key) > 100:
            return None, _err(
                "validation_error",
                f"attributes key {key!r} is {len(key)} code points; limit is 100",
                "attributes",
            )
        if isinstance(item, bool) or not isinstance(item, (str, int, float)):
            return None, _err(
                "validation_error",
                f"attributes value for {key!r} must be a string or a finite number",
                "attributes",
            )
        if isinstance(item, float) and not math.isfinite(item):
            return None, _err(
                "validation_error",
                f"attributes value for {key!r} must be finite",
                "attributes",
            )
        cleaned[key] = item
    return cleaned, None


def _components(
    value: object,
) -> "tuple[Optional[List[str]], Optional[dict]]":
    if value is None:
        return [], None
    if not isinstance(value, list):
        return None, _err(
            "validation_error",
            "affected_component_codes must be an array of component codes",
            "affected_component_codes",
        )
    picked: List[str] = []
    for code in value:
        if not isinstance(code, str) or code not in STATUS_COMPONENTS:
            return None, _err(
                "validation_error",
                f"unknown affected component code {code!r}; known codes are "
                f"{sorted(STATUS_COMPONENTS)}",
                "affected_component_codes",
            )
        if code not in picked:
            picked.append(code)
    return picked, None


def _find_cycle(pairs: "List[tuple]") -> Optional[List[str]]:
    adjacency: Dict[str, List[str]] = {}
    for source, target in pairs:
        adjacency.setdefault(source, []).append(target)
    for key in list(adjacency):
        adjacency[key] = sorted(set(adjacency[key]))

    color: Dict[str, int] = {}
    stack: List[str] = []

    def dive(node: str) -> Optional[List[str]]:
        color[node] = 1
        stack.append(node)
        for nxt in adjacency.get(node, []):
            state = color.get(nxt, 0)
            if state == 1:
                start = stack.index(nxt)
                return stack[start:] + [nxt]
            if state == 0:
                found = dive(nxt)
                if found:
                    return found
        stack.pop()
        color[node] = 2
        return None

    for node in sorted(adjacency):
        if color.get(node, 0) == 0:
            found = dive(node)
            if found:
                return found
    return None


def _sha256(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


class Incident(BaseModel):
    incident_id: str = Field(description="Fixed case identifier INC-K8S-4092.")
    service: str = Field(description="Affected service, checkout-gateway.")
    cluster: str = Field(description="Production cluster PROD-US-CENTRAL-K8S.")
    namespace: str = Field(description="Kubernetes namespace checkout-prod.")
    title: str = Field(description="Short human-readable incident title.")
    detected_at: str = Field(description="Detection instant 2026-08-18T14:40:00Z.")
    opened_at: str = Field(description="Record opening instant 2026-08-18T14:40:00Z.")
    canary_version: str = Field(description="Affected canary release v2.14.0.")
    last_known_good_version: str = Field(description="Last-known-good stable release v2.13.4.")


class CausalNode(BaseModel):
    node_id: str = Field(description="Local identifier N-0001, N-0002, and so on.")
    incident_id: str = Field(description="Owning incident, INC-K8S-4092.")
    node_type: NodeType = Field(description="Closed node vocabulary.")
    ref: str = Field(description="Natural business key such as c8f41a2 or pvc-ledger-wal-01.")
    label: str = Field(description="Human-readable node label; mutable on upsert.")
    evidence_source: EvidenceSource = Field(description="Citing KubeChronicle member code.")
    evidence_ref: str = Field(description="Locator inside the citing member.")
    attributes: Dict[str, Union[str, int, float]] = Field(
        default_factory=dict,
        description="Cited measurements such as quota_gib, used_gib or wal_autocheckpoint.",
    )
    state: RecordState = Field(default="active", description="active or retracted.")
    retraction_reason: Optional[str] = Field(
        default=None, description="Reason stored when the node is retracted."
    )
    created_at: str = Field(description="Creation instant from the environment clock.")
    updated_at: str = Field(description="Last upsert instant from the environment clock.")


class CausalEdge(BaseModel):
    edge_id: str = Field(description="Local identifier E-0001, E-0002, and so on.")
    incident_id: str = Field(description="Owning incident, INC-K8S-4092.")
    from_node_id: str = Field(description="Cause-side CausalNode.node_id.")
    to_node_id: str = Field(description="Effect-side CausalNode.node_id.")
    relation: EdgeRelation = Field(description="caused, contributed_to or amplified.")
    note: Optional[str] = Field(default=None, description="Short operator note for the edge.")
    evidence_source: EvidenceSource = Field(description="Citing KubeChronicle member code.")
    evidence_ref: str = Field(description="Locator inside the citing member.")
    state: RecordState = Field(default="active", description="active or retracted.")
    retraction_reason: Optional[str] = Field(
        default=None, description="Reason stored when the edge is retracted."
    )
    created_at: str = Field(description="Creation instant from the environment clock.")
    updated_at: str = Field(description="Last link or state-change instant.")


class GraphSnapshot(BaseModel):
    node_count: int = Field(ge=0, description="Active causal nodes at consolidation.")
    edge_count: int = Field(ge=0, description="Visible active edges at consolidation.")


class IncidentSummary(BaseModel):
    summary_id: str = Field(description="Local identifier SUM-0001, SUM-0002, and so on.")
    incident_id: str = Field(description="Owning incident, INC-K8S-4092.")
    version: int = Field(ge=1, description="Strictly increasing summary version from 1.")
    content: str = Field(description="Operator-supplied summary text, at most 4096 code points.")
    char_count: int = Field(ge=0, description="Unicode code-point count of content.")
    content_sha256: str = Field(description="SHA-256 digest used for duplicate detection.")
    consolidated_at: str = Field(description="Consolidation instant from the environment clock.")
    supersedes_summary_id: Optional[str] = Field(
        default=None, description="Previous summary_id; null for version 1."
    )
    graph_snapshot: GraphSnapshot = Field(description="Active graph counts at consolidation.")


class Page(BaseModel):
    page_id: str = Field(description="Local identifier P-0001, P-0002, and so on.")
    incident_id: str = Field(description="Owning incident, INC-K8S-4092.")
    service: str = Field(description="Paged service code.")
    owner_id: str = Field(description="On-call owner identifier resolved from the directory.")
    owner_name: str = Field(description="Owner name resolved from the directory.")
    team: str = Field(description="Owning team resolved from the directory.")
    escalation_policy_code: str = Field(description="Escalation policy code resolved.")
    escalation_level: int = Field(ge=1, description="Escalation level used for this page.")
    on_call_start: str = Field(description="Coverage window start (America/Denver offset).")
    on_call_end: str = Field(description="Coverage window end (America/Denver offset).")
    reason: str = Field(description="Operator-supplied paging reason.")
    urgency: PageUrgency = Field(description="high, low or critical.")
    status: str = Field(description="Terminal local status paged.")
    created_at: str = Field(description="Page creation instant from the environment clock.")


class WarRoomMessage(BaseModel):
    message_id: str = Field(description="Slack-style ts string epoch_seconds.six-digit-sequence.")
    incident_id: str = Field(description="Owning incident, INC-K8S-4092.")
    thread_id: str = Field(description="Root message_id of the thread.")
    is_thread_root: bool = Field(description="True only for a thread root.")
    body: str = Field(description="Immutable message text, at most 4000 code points.")
    author: str = Field(description="Signed-in operator label, Incident Commander.")
    posted_at: str = Field(description="Posting instant from the environment clock.")


class StatusAdvisory(BaseModel):
    advisory_id: str = Field(description="Local identifier ADV-0001, ADV-0002, and so on.")
    incident_id: str = Field(description="Owning incident, INC-K8S-4092.")
    version: int = Field(ge=1, description="Strictly increasing advisory version from 1.")
    status: AdvisoryStatus = Field(description="Statuspage-style incident status.")
    impact: AdvisoryImpact = Field(description="none, minor, major or critical.")
    body: str = Field(description="Customer-safe advisory text, immutable once published.")
    affected_component_codes: List[str] = Field(
        default_factory=list, description="Affected status-page component codes."
    )
    published_at: str = Field(description="Publication instant from the environment clock.")
    published_at_local: str = Field(description="Publication instant in America/Denver.")
    state: Literal["published", "superseded"] = Field(description="published or superseded.")
    supersedes_advisory_id: Optional[str] = Field(
        default=None, description="Prior advisory_id; null for version 1."
    )
    superseded_by_advisory_id: Optional[str] = Field(
        default=None, description="Successor advisory_id once superseded."
    )
    superseded_at: Optional[str] = Field(
        default=None, description="Supersession instant once superseded."
    )
    supersede_reason: Optional[str] = Field(
        default=None, description="Reason supplied when this advisory was superseded."
    )


class OnCallLevel(BaseModel):
    escalation_level: int = Field(ge=1, description="Escalation level in the policy.")
    owner_id: str = Field(description="On-call owner identifier.")
    owner_name: str = Field(description="Role-style owner name.")
    on_call_start: str = Field(description="Coverage window start, offset timestamp.")
    on_call_end: str = Field(description="Coverage window end, offset timestamp.")


class ServiceOwner(BaseModel):
    service: str = Field(description="Service code, the directory key.")
    team: str = Field(description="Owning team name.")
    escalation_policy_code: str = Field(description="Escalation policy code.")
    levels: List[OnCallLevel] = Field(description="Ordered escalation levels with coverage.")


def _default_service_owners() -> Dict[str, ServiceOwner]:
    window_start = "2026-08-18T06:00:00-06:00"
    window_end = "2026-08-18T18:00:00-06:00"

    def entry(
        service: str,
        team: str,
        policy: str,
        primary: "tuple[str, str]",
        secondary: "tuple[str, str]",
    ) -> ServiceOwner:
        return ServiceOwner(
            service=service,
            team=team,
            escalation_policy_code=policy,
            levels=[
                OnCallLevel(
                    escalation_level=1,
                    owner_id=primary[0],
                    owner_name=primary[1],
                    on_call_start=window_start,
                    on_call_end=window_end,
                ),
                OnCallLevel(
                    escalation_level=2,
                    owner_id=secondary[0],
                    owner_name=secondary[1],
                    on_call_start=window_start,
                    on_call_end=window_end,
                ),
            ],
        )

    return {
        "checkout-gateway": entry(
            "checkout-gateway",
            "Payments Platform",
            "EP-CHECKOUT",
            ("OC-PAY-PRIMARY", "Payments Platform Primary On-Call"),
            ("OC-PAY-SECONDARY", "Payments Platform Secondary On-Call"),
        ),
        "checkout-web": entry(
            "checkout-web",
            "Storefront",
            "EP-STOREFRONT",
            ("OC-WEB-PRIMARY", "Storefront Primary On-Call"),
            ("OC-WEB-SECONDARY", "Storefront Secondary On-Call"),
        ),
        "payments-ledger": entry(
            "payments-ledger",
            "Ledger Platform",
            "EP-LEDGER",
            ("OC-LEDGER-PRIMARY", "Ledger Platform Primary On-Call"),
            ("OC-LEDGER-SECONDARY", "Ledger Platform Secondary On-Call"),
        ),
    }


def _default_incidents() -> Dict[str, Incident]:
    return {
        INCIDENT_ID: Incident(
            incident_id=INCIDENT_ID,
            service="checkout-gateway",
            cluster="PROD-US-CENTRAL-K8S",
            namespace="checkout-prod",
            title="checkout-gateway elevated 5xx errors and p99 latency",
            detected_at="2026-08-18T14:40:00Z",
            opened_at="2026-08-18T14:40:00Z",
            canary_version="v2.14.0",
            last_known_good_version="v2.13.4",
        )
    }


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-08-18T15:00:00+00:00",
        description="Environment clock; the opening instant 2026-08-18T15:00:00Z.",
    )
    incidents: Dict[str, Incident] = Field(
        default_factory=_default_incidents, description="Prerecorded incident cases."
    )
    causal_nodes: Dict[str, CausalNode] = Field(
        default_factory=dict, description="Causal graph nodes keyed by node_id."
    )
    causal_edges: Dict[str, CausalEdge] = Field(
        default_factory=dict, description="Causal graph edges keyed by edge_id."
    )
    incident_summaries: Dict[str, IncidentSummary] = Field(
        default_factory=dict, description="Bounded summary versions keyed by summary_id."
    )
    pages: Dict[str, Page] = Field(
        default_factory=dict, description="On-call page records keyed by page_id."
    )
    war_room_messages: Dict[str, WarRoomMessage] = Field(
        default_factory=dict, description="War-room thread roots and replies keyed by message_id."
    )
    status_advisories: Dict[str, StatusAdvisory] = Field(
        default_factory=dict, description="Status advisory versions keyed by advisory_id."
    )
    service_owners: Dict[str, ServiceOwner] = Field(
        default_factory=_default_service_owners, description="Service-owner on-call directory."
    )
    node_seq: int = Field(default=0, ge=0, description="Last issued causal node sequence.")
    edge_seq: int = Field(default=0, ge=0, description="Last issued causal edge sequence.")
    summary_seq: int = Field(default=0, ge=0, description="Last issued summary sequence.")
    page_seq: int = Field(default=0, ge=0, description="Last issued page sequence.")
    advisory_seq: int = Field(default=0, ge=0, description="Last issued advisory sequence.")
    war_room_seq: int = Field(default=0, ge=0, description="Last issued war-room message sequence.")


DATABASE_SCHEMA = [
    Incident,
    CausalNode,
    CausalEdge,
    GraphSnapshot,
    IncidentSummary,
    Page,
    WarRoomMessage,
    StatusAdvisory,
    OnCallLevel,
    ServiceOwner,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/service_owners"],
    "advance": [],
    "protected": [
        "/current_time",
        "/incidents",
        "/causal_nodes/*/node_id",
        "/causal_nodes/*/incident_id",
        "/causal_nodes/*/node_type",
        "/causal_nodes/*/ref",
        "/causal_nodes/*/created_at",
        "/causal_edges/*/edge_id",
        "/causal_edges/*/incident_id",
        "/causal_edges/*/from_node_id",
        "/causal_edges/*/to_node_id",
        "/causal_edges/*/relation",
        "/causal_edges/*/created_at",
        "/incident_summaries/*/summary_id",
        "/incident_summaries/*/version",
        "/incident_summaries/*/content",
        "/incident_summaries/*/char_count",
        "/incident_summaries/*/content_sha256",
        "/incident_summaries/*/consolidated_at",
        "/pages/*/page_id",
        "/pages/*/incident_id",
        "/pages/*/owner_id",
        "/pages/*/created_at",
        "/war_room_messages/*/message_id",
        "/war_room_messages/*/body",
        "/status_advisories/*/advisory_id",
        "/status_advisories/*/version",
        "/status_advisories/*/status",
        "/status_advisories/*/impact",
        "/status_advisories/*/body",
        "/status_advisories/*/published_at",
    ],
    "collections": {
        "/causal_nodes": {"key": "node_id", "counter": "/node_seq", "counter_prefix": "N-"},
        "/causal_edges": {"key": "edge_id", "counter": "/edge_seq", "counter_prefix": "E-"},
        "/incident_summaries": {
            "key": "summary_id",
            "counter": "/summary_seq",
            "counter_prefix": "SUM-",
        },
        "/pages": {"key": "page_id", "counter": "/page_seq", "counter_prefix": "P-"},
        "/status_advisories": {
            "key": "advisory_id",
            "counter": "/advisory_seq",
            "counter_prefix": "ADV-",
        },
        "/war_room_messages": {"key": "message_id"},
        "/service_owners": {"key": "service"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for Seed/Advance edits of this environment."""

    before_incidents = before.get("incidents") or {}
    after_incidents = after.get("incidents") or {}
    if sorted(before_incidents) != sorted(after_incidents):
        raise ValueError(
            "incidents: the case set is fixed; set incidents to "
            f"{sorted(before_incidents)} and change no incident record"
        )
    for incident_id in sorted(before_incidents):
        if after_incidents.get(incident_id) != before_incidents[incident_id]:
            raise ValueError(
                f"incidents[{incident_id}]: the case record is immutable; "
                "correct incident facts through the graph tools instead"
            )

    before_owners = before.get("service_owners") or {}
    after_owners = after.get("service_owners") or {}
    for service in sorted(set(before_owners) | set(after_owners)):
        record = after_owners.get(service)
        if not isinstance(record, dict):
            raise ValueError(
                f"service_owners[{service}]: removing a directory entry is not supported; "
                f"keep a record keyed by {service!r}"
            )
        if record.get("service") != service:
            raise ValueError(
                f"service_owners[{service}].service must equal the directory key {service!r}, "
                f"got {record.get('service')!r}"
            )
        for field in ("team", "escalation_policy_code"):
            value = record.get(field)
            if not isinstance(value, str) or not value:
                raise ValueError(
                    f"service_owners[{service}].{field} must be a non-empty string"
                )
        levels = record.get("levels")
        if not isinstance(levels, list) or not levels:
            raise ValueError(
                f"service_owners[{service}].levels must list at least escalation_level 1"
            )
        seen: List[int] = []
        for level in levels:
            if not isinstance(level, dict):
                raise ValueError(
                    f"service_owners[{service}].levels entries must be objects with "
                    "escalation_level, owner_id, owner_name, on_call_start, on_call_end"
                )
            number = level.get("escalation_level")
            if not _is_int(number) or number < 1:
                raise ValueError(
                    f"service_owners[{service}].levels escalation_level must be a positive "
                    f"integer, got {number!r}"
                )
            if number in seen:
                raise ValueError(
                    f"service_owners[{service}].levels has duplicate escalation_level {number}"
                )
            seen.append(number)
            if not level.get("owner_id") or not level.get("owner_name"):
                raise ValueError(
                    f"service_owners[{service}] level {number} needs non-empty owner_id "
                    "and owner_name"
                )
            try:
                start = _parse_instant(level.get("on_call_start"))
                end = _parse_instant(level.get("on_call_end"))
            except Exception:
                raise ValueError(
                    f"service_owners[{service}] level {number} on_call_start/on_call_end must be "
                    "offset timestamps such as 2026-08-18T06:00:00-06:00"
                )
            if start >= end:
                raise ValueError(
                    f"service_owners[{service}] level {number} on_call_start must precede "
                    "on_call_end"
                )
        if 1 not in seen:
            raise ValueError(
                f"service_owners[{service}]: escalation level 1 is required, got levels {seen}"
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class OpsChronicle:
    """Incident Commander workspace for KubeChronicle incident INC-K8S-4092."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- private helpers ----------------------------------------------------

    def _incident_error(self, incident_id: object) -> Optional[dict]:
        if not isinstance(incident_id, str):
            return _err("validation_error", "incident_id must be a string", "incident_id")
        if incident_id not in self.config.incidents:
            return _err("not_found", f"unknown incident_id {incident_id!r}", "incident_id")
        return None

    def _alloc(
        self, candidate: MainModel, collection_name: str, counter_name: str, prefix: str, width: int
    ) -> str:
        collection = getattr(candidate, collection_name)
        sequence = int(getattr(candidate, counter_name)) + 1
        while f"{prefix}{sequence:0{width}d}" in collection:
            sequence += 1
        setattr(candidate, counter_name, sequence)
        return f"{prefix}{sequence:0{width}d}"

    def _next_message_id(self, candidate: MainModel) -> str:
        epoch = int(_parse_instant(candidate.current_time).timestamp())
        sequence = int(candidate.war_room_seq) + 1
        while f"{epoch}.{sequence:06d}" in candidate.war_room_messages:
            sequence += 1
        candidate.war_room_seq = sequence
        return f"{epoch}.{sequence:06d}"

    def _summaries_for(self, incident_id: str) -> List[IncidentSummary]:
        items = [
            summary
            for summary in self.config.incident_summaries.values()
            if summary.incident_id == incident_id
        ]
        items.sort(key=lambda summary: summary.version)
        return items

    def _advisories_for(self, incident_id: str) -> List[StatusAdvisory]:
        items = [
            advisory
            for advisory in self.config.status_advisories.values()
            if advisory.incident_id == incident_id
        ]
        items.sort(key=lambda advisory: advisory.version)
        return items

    def _current_summary(self, incident_id: str) -> Optional[IncidentSummary]:
        summaries = self._summaries_for(incident_id)
        return summaries[-1] if summaries else None

    def _current_advisory(self, incident_id: str) -> Optional[StatusAdvisory]:
        published = [
            advisory
            for advisory in self._advisories_for(incident_id)
            if advisory.state == "published"
        ]
        return published[-1] if published else None

    def _active_pairs(
        self,
        candidate: MainModel,
        incident_id: str,
        exclude_edge_id: Optional[str] = None,
        extra_pairs: Optional[List["tuple[str, str]"]] = None,
        node_override: Optional[str] = None,
    ) -> "List[tuple]":
        nodes = candidate.causal_nodes
        pairs: List["tuple[str, str]"] = []
        for edge in candidate.causal_edges.values():
            if edge.incident_id != incident_id:
                continue
            if edge.state != "active":
                continue
            if exclude_edge_id is not None and edge.edge_id == exclude_edge_id:
                continue
            source = nodes.get(edge.from_node_id)
            target = nodes.get(edge.to_node_id)
            if source is None or target is None:
                continue
            if source.state != "active" and source.node_id != node_override:
                continue
            if target.state != "active" and target.node_id != node_override:
                continue
            pairs.append((edge.from_node_id, edge.to_node_id))
        if extra_pairs:
            pairs.extend(extra_pairs)
        return pairs

    def _active_graph_counts(self, incident_id: str) -> "tuple[int, int]":
        nodes = [
            node
            for node in self.config.causal_nodes.values()
            if node.incident_id == incident_id
        ]
        active_ids = {node.node_id for node in nodes if node.state == "active"}
        edges = [
            edge
            for edge in self.config.causal_edges.values()
            if edge.incident_id == incident_id
            and edge.state == "active"
            and edge.from_node_id in active_ids
            and edge.to_node_id in active_ids
        ]
        return len(active_ids), len(edges)

    # -- discovery ----------------------------------------------------------

    @tool
    def get_incident(self, incident_id: str) -> dict:
        """Read the INC-K8S-4092 case record together with live record counts.

        Args:
            incident_id: Incident identifier; the only opening case is INC-K8S-4092.

        Returns:
            Dict with the incident record and counts of active and retracted nodes and edges,
            pages, war-room messages, plus current summary and advisory identifiers.
        """
        problem = self._incident_error(incident_id)
        if problem:
            return problem
        incident = self.config.incidents[incident_id]
        nodes = [
            node for node in self.config.causal_nodes.values() if node.incident_id == incident_id
        ]
        active_ids = {node.node_id for node in nodes if node.state == "active"}
        edges = [
            edge for edge in self.config.causal_edges.values() if edge.incident_id == incident_id
        ]
        visible_edges = [
            edge
            for edge in edges
            if edge.state == "active"
            and edge.from_node_id in active_ids
            and edge.to_node_id in active_ids
        ]
        retracted_edges = [edge for edge in edges if edge.state == "retracted"]
        pages = [
            page for page in self.config.pages.values() if page.incident_id == incident_id
        ]
        messages = [
            message
            for message in self.config.war_room_messages.values()
            if message.incident_id == incident_id
        ]
        summary = self._current_summary(incident_id)
        advisory = self._current_advisory(incident_id)
        return {
            "incident": incident.model_dump(),
            "counts": {
                "node_count": len(active_ids),
                "retracted_node_count": len(nodes) - len(active_ids),
                "edge_count": len(visible_edges),
                "retracted_edge_count": len(retracted_edges),
                "page_count": len(pages),
                "message_count": len(messages),
                "current_summary_id": summary.summary_id if summary else None,
                "current_summary_version": summary.version if summary else None,
                "current_advisory_id": advisory.advisory_id if advisory else None,
                "current_advisory_version": advisory.version if advisory else None,
            },
        }

    # -- causal graph -------------------------------------------------------

    @tool
    def upsert_causal_node(
        self,
        incident_id: str,
        node_type: NodeType,
        ref: str,
        label: str,
        evidence_source: EvidenceSource,
        evidence_ref: str,
        attributes: Optional[Dict[str, Union[str, int, float]]] = None,
        state: Optional[RecordState] = None,
        retraction_reason: Optional[str] = None,
    ) -> dict:
        """Create or update one cited causal node of the incident graph.

        Identity is (incident_id, node_type, ref); those fields cannot change afterwards, so a
        wrong identity is retracted and recreated. Provenance is stored only, never verified: a
        node is a claim citing another member's fact and never authorizes an action.

        Args:
            incident_id: Incident identifier; the only opening case is INC-K8S-4092.
            node_type: service, deployment, commit, cronjob, pvc, webhook, symptom or remediation.
            ref: Natural business key, non-empty and at most 200 code points, e.g. c8f41a2.
            label: Human-readable label, non-empty and at most 200 code points.
            evidence_source: TraceSQLVault, RepoASTBox, ClusterControl, ChangeGate or OpsChronicle.
            evidence_ref: Non-empty source locator, at most 512 code points.
            attributes: Optional flat map of string keys to string or finite-number values.
            state: Optional active or retracted; omit to keep the stored state.
            retraction_reason: Required with state retracted, at most 500 code points.

        Returns:
            created flag and the full stored node; node_id is the identifier to link or retract,
            and re-upserting the same identity updates instead of duplicating.
        """
        problem = self._incident_error(incident_id)
        if problem:
            return problem
        node_type, problem = _choice(node_type, "node_type", NODE_TYPES)
        if problem:
            return problem
        ref, problem = _text(ref, "ref", REF_LIMIT)
        if problem:
            return problem
        label, problem = _text(label, "label", LABEL_LIMIT)
        if problem:
            return problem
        evidence_source, problem = _choice(evidence_source, "evidence_source", EVIDENCE_SOURCES)
        if problem:
            return problem
        evidence_ref, problem = _text(evidence_ref, "evidence_ref", EVIDENCE_REF_LIMIT)
        if problem:
            return problem
        cleaned_attributes, problem = _attributes(attributes)
        if problem:
            return problem
        if state is not None:
            state, problem = _choice(state, "state", ["active", "retracted"])
            if problem:
                return problem
        if retraction_reason is not None:
            retraction_reason, problem = _text(
                retraction_reason, "retraction_reason", RETRACTION_REASON_LIMIT
            )
            if problem:
                return problem
            if state != "retracted":
                return _err(
                    "validation_error",
                    "retraction_reason is only accepted together with state 'retracted'",
                    "retraction_reason",
                )
        elif state == "retracted":
            return _err(
                "validation_error",
                "state 'retracted' requires a non-empty retraction_reason",
                "retraction_reason",
            )

        existing = None
        for node in self.config.causal_nodes.values():
            if (
                node.incident_id == incident_id
                and node.node_type == node_type
                and node.ref == ref
            ):
                existing = node
                break

        candidate = self.config.model_copy(deep=True)
        if existing is None:
            if state == "retracted":
                return _err(
                    "validation_error",
                    "a new causal node cannot be created retracted; create it active first",
                    "state",
                )
            node_id = self._alloc(candidate, "causal_nodes", "node_seq", "N-", 4)
            node = CausalNode(
                node_id=node_id,
                incident_id=incident_id,
                node_type=node_type,
                ref=ref,
                label=label,
                evidence_source=evidence_source,
                evidence_ref=evidence_ref,
                attributes=cleaned_attributes or {},
                state="active",
                retraction_reason=None,
                created_at=candidate.current_time,
                updated_at=candidate.current_time,
            )
            candidate.causal_nodes[node_id] = node
            created = True
        else:
            node = candidate.causal_nodes[existing.node_id]
            node.label = label
            node.evidence_source = evidence_source
            node.evidence_ref = evidence_ref
            if cleaned_attributes is not None:
                node.attributes = cleaned_attributes
            node.updated_at = candidate.current_time
            created = False
            if state == "retracted":
                node.state = "retracted"
                node.retraction_reason = retraction_reason
            elif state == "active":
                if node.state == "retracted":
                    pairs = self._active_pairs(candidate, incident_id, node_override=node.node_id)
                    cycle = _find_cycle(pairs)
                    if cycle:
                        return _err(
                            "cycle_detected",
                            f"reactivating {node.node_id} would restore cycle "
                            f"{' -> '.join(cycle)}; retract an edge on that path first",
                            "state",
                        )
                node.state = "active"
                node.retraction_reason = None

        self.config = MainModel(**candidate.model_dump())
        return {"created": created, "node": node.model_dump()}

    @tool
    def link_causal_edge(
        self,
        incident_id: str,
        from_node_id: str,
        to_node_id: str,
        relation: EdgeRelation,
        evidence_source: EvidenceSource,
        evidence_ref: str,
        note: Optional[str] = None,
        state: Optional[RecordState] = None,
        retraction_reason: Optional[str] = None,
    ) -> dict:
        """Record a directed cause, contribution or amplification edge between two active nodes.

        Edges connect only active nodes of the same incident, have no self-loops and keep the
        active graph acyclic; a wrong edge is retired by retracting its exact quad and linking a
        corrected one. Provenance is stored only and authorizes nothing.

        Args:
            incident_id: Incident identifier; the only opening case is INC-K8S-4092.
            from_node_id: Cause-side node_id returned by upsert_causal_node.
            to_node_id: Effect-side node_id returned by upsert_causal_node.
            relation: caused, contributed_to or amplified.
            evidence_source: TraceSQLVault, RepoASTBox, ClusterControl, ChangeGate or OpsChronicle.
            evidence_ref: Non-empty source locator supporting the edge, at most 512 code points.
            note: Optional operator note, at most 1000 code points.
            state: Optional active or retracted; omit to keep the stored state.
            retraction_reason: Required with state retracted, at most 500 code points.

        Returns:
            created flag and the full stored edge; edge_id identifies it for later retraction,
            and relinking the same quad updates note and evidence instead of duplicating.
        """
        problem = self._incident_error(incident_id)
        if problem:
            return problem
        for name, value in (("from_node_id", from_node_id), ("to_node_id", to_node_id)):
            text, problem = _text(value, name, 64)
            if problem:
                return problem
            if name == "from_node_id":
                from_node_id = text
            else:
                to_node_id = text
        relation, problem = _choice(relation, "relation", EDGE_RELATIONS)
        if problem:
            return problem
        evidence_source, problem = _choice(evidence_source, "evidence_source", EVIDENCE_SOURCES)
        if problem:
            return problem
        evidence_ref, problem = _text(evidence_ref, "evidence_ref", EVIDENCE_REF_LIMIT)
        if problem:
            return problem
        if note is not None:
            note, problem = _text(note, "note", NOTE_LIMIT)
            if problem:
                return problem
        if state is not None:
            state, problem = _choice(state, "state", ["active", "retracted"])
            if problem:
                return problem
        if retraction_reason is not None:
            retraction_reason, problem = _text(
                retraction_reason, "retraction_reason", RETRACTION_REASON_LIMIT
            )
            if problem:
                return problem
            if state != "retracted":
                return _err(
                    "validation_error",
                    "retraction_reason is only accepted together with state 'retracted'",
                    "retraction_reason",
                )
        elif state == "retracted":
            return _err(
                "validation_error",
                "state 'retracted' requires a non-empty retraction_reason",
                "retraction_reason",
            )
        if from_node_id == to_node_id:
            return _err(
                "validation_error",
                "a causal edge cannot be a self-loop; from_node_id and to_node_id must differ",
                "to_node_id",
            )
        source_node = self.config.causal_nodes.get(from_node_id)
        if source_node is None or source_node.incident_id != incident_id:
            return _err(
                "not_found",
                f"unknown causal node {from_node_id!r} in incident {incident_id}",
                "from_node_id",
            )
        target_node = self.config.causal_nodes.get(to_node_id)
        if target_node is None or target_node.incident_id != incident_id:
            return _err(
                "not_found",
                f"unknown causal node {to_node_id!r} in incident {incident_id}",
                "to_node_id",
            )

        existing = None
        for edge in self.config.causal_edges.values():
            if (
                edge.incident_id == incident_id
                and edge.from_node_id == from_node_id
                and edge.to_node_id == to_node_id
                and edge.relation == relation
            ):
                existing = edge
                break

        candidate = self.config.model_copy(deep=True)
        if existing is None:
            if state == "retracted":
                return _err(
                    "validation_error",
                    "a new causal edge cannot be created retracted; create it active first",
                    "state",
                )
            if source_node.state != "active" or target_node.state != "active":
                return _err(
                    "validation_error",
                    f"edge endpoints must both be active: {from_node_id} is {source_node.state} "
                    f"and {to_node_id} is {target_node.state}",
                    "from_node_id",
                )
            pairs = self._active_pairs(
                candidate, incident_id, extra_pairs=[(from_node_id, to_node_id)]
            )
            cycle = _find_cycle(pairs)
            if cycle:
                return _err(
                    "cycle_detected",
                    f"edge would create cycle {' -> '.join(cycle)}",
                    "from_node_id",
                )
            edge_id = self._alloc(candidate, "causal_edges", "edge_seq", "E-", 4)
            edge = CausalEdge(
                edge_id=edge_id,
                incident_id=incident_id,
                from_node_id=from_node_id,
                to_node_id=to_node_id,
                relation=relation,
                note=note,
                evidence_source=evidence_source,
                evidence_ref=evidence_ref,
                state="active",
                retraction_reason=None,
                created_at=candidate.current_time,
                updated_at=candidate.current_time,
            )
            candidate.causal_edges[edge_id] = edge
            created = True
        else:
            edge = candidate.causal_edges[existing.edge_id]
            if note is not None:
                edge.note = note
            edge.evidence_source = evidence_source
            edge.evidence_ref = evidence_ref
            edge.updated_at = candidate.current_time
            created = False
            if state == "retracted":
                edge.state = "retracted"
                edge.retraction_reason = retraction_reason
            elif state == "active":
                current_source = candidate.causal_nodes.get(from_node_id)
                current_target = candidate.causal_nodes.get(to_node_id)
                if (
                    current_source is None
                    or current_target is None
                    or current_source.state != "active"
                    or current_target.state != "active"
                ):
                    return _err(
                        "validation_error",
                        "edge cannot be active while an endpoint is retracted or missing",
                        "state",
                    )
                pairs = self._active_pairs(
                    candidate,
                    incident_id,
                    exclude_edge_id=edge.edge_id,
                    extra_pairs=[(from_node_id, to_node_id)],
                )
                cycle = _find_cycle(pairs)
                if cycle:
                    return _err(
                        "cycle_detected",
                        f"reactivating {edge.edge_id} would create cycle {' -> '.join(cycle)}",
                        "state",
                    )
                edge.state = "active"
                edge.retraction_reason = None

        self.config = MainModel(**candidate.model_dump())
        return {"created": created, "edge": edge.model_dump()}

    @tool
    def query_causal_subgraph(
        self,
        incident_id: str,
        root_node_id: Optional[str] = None,
        direction: Direction = "both",
        max_depth: int = 3,
        node_types: Optional[List[NodeType]] = None,
        relations: Optional[List[EdgeRelation]] = None,
        include_retracted: bool = False,
    ) -> dict:
        """Read incident nodes, their induced edges and deterministic paths from a chosen root.

        Without a root the whole filtered graph is returned with empty paths. Retracted records
        are hidden unless include_retracted is true. This is a read-only evidence view.

        Args:
            incident_id: Incident identifier; the only opening case is INC-K8S-4092.
            root_node_id: Optional node_id to traverse from; omit for a whole-graph read.
            direction: downstream, causes or both; default both.
            max_depth: Traversal depth from 1 to 5; default 3.
            node_types: Optional node_type filter array.
            relations: Optional relation filter array.
            include_retracted: Include retracted nodes and edges; default false.

        Returns:
            nodes, induced edges and paths from the root (root first, then BFS by depth and
            node_id), with truncated true when the node, edge or path cap was reached.
        """
        problem = self._incident_error(incident_id)
        if problem:
            return problem
        direction, problem = _choice(direction, "direction", ["downstream", "causes", "both"])
        if problem:
            return problem
        if not _is_int(max_depth) or max_depth < 1 or max_depth > 5:
            return _err(
                "validation_error",
                f"max_depth must be an integer from 1 to 5, got {max_depth!r}",
                "max_depth",
            )
        node_types, problem = _choice_list(node_types, "node_types", NODE_TYPES)
        if problem:
            return problem
        relations, problem = _choice_list(relations, "relations", EDGE_RELATIONS)
        if problem:
            return problem
        if not isinstance(include_retracted, bool):
            return _err(
                "validation_error", "include_retracted must be a boolean", "include_retracted"
            )

        selected: Dict[str, CausalNode] = {}
        for node in self.config.causal_nodes.values():
            if node.incident_id != incident_id:
                continue
            if node.state != "active" and not include_retracted:
                continue
            if node_types and node.node_type not in node_types:
                continue
            selected[node.node_id] = node

        root: Optional[CausalNode] = None
        if root_node_id is not None:
            if not isinstance(root_node_id, str) or not root_node_id:
                return _err(
                    "validation_error", "root_node_id must be a non-empty string", "root_node_id"
                )
            root = self.config.causal_nodes.get(root_node_id)
            if root is None or root.incident_id != incident_id:
                return _err(
                    "not_found",
                    f"unknown causal node {root_node_id!r} in incident {incident_id}",
                    "root_node_id",
                )
            if root.state != "active" and not include_retracted:
                return _err(
                    "validation_error",
                    f"root_node_id {root_node_id} is retracted; set include_retracted true to "
                    "inspect it",
                    "root_node_id",
                )
            selected.setdefault(root.node_id, root)

        edges: List[CausalEdge] = []
        for edge in self.config.causal_edges.values():
            if edge.incident_id != incident_id:
                continue
            if edge.state != "active" and not include_retracted:
                continue
            if relations and edge.relation not in relations:
                continue
            if edge.from_node_id not in selected or edge.to_node_id not in selected:
                continue
            edges.append(edge)
        edges.sort(key=lambda edge: edge.edge_id)

        adjacency: Dict[str, List[str]] = {}
        reverse: Dict[str, List[str]] = {}
        for edge in edges:
            adjacency.setdefault(edge.from_node_id, []).append(edge.to_node_id)
            reverse.setdefault(edge.to_node_id, []).append(edge.from_node_id)
        for mapping in (adjacency, reverse):
            for key in list(mapping):
                mapping[key] = sorted(set(mapping[key]))

        def neighbours(node_id: str) -> List[str]:
            found: List[str] = []
            if direction in ("downstream", "both"):
                found.extend(adjacency.get(node_id, []))
            if direction in ("causes", "both"):
                found.extend(reverse.get(node_id, []))
            return sorted(set(found))

        paths: List[List[str]] = []
        truncated = False
        if root is not None:
            depth: Dict[str, int] = {root.node_id: 0}
            order: List[str] = [root.node_id]
            frontier: List[str] = [root.node_id]
            while frontier:
                next_frontier: List[str] = []
                for current in sorted(frontier):
                    if depth[current] >= max_depth:
                        continue
                    for neighbour in neighbours(current):
                        if neighbour in depth or neighbour not in selected:
                            continue
                        depth[neighbour] = depth[current] + 1
                        order.append(neighbour)
                        next_frontier.append(neighbour)
                frontier = next_frontier
            node_ids = sorted(order, key=lambda node_id: (depth[node_id], node_id))

            def walk(current: str, trail: List[str]) -> None:
                if len(paths) > PATH_OUTPUT_CAP * 2:
                    return
                for neighbour in neighbours(current):
                    if neighbour in trail or neighbour not in selected:
                        continue
                    extended = trail + [neighbour]
                    paths.append(extended)
                    if len(extended) - 1 < max_depth:
                        walk(neighbour, extended)

            walk(root.node_id, [root.node_id])
            paths.sort(key=lambda trail: (len(trail), trail))
        else:
            node_ids = sorted(selected)

        node_ids = node_ids[:NODE_OUTPUT_CAP]
        kept = set(node_ids)
        edges = [edge for edge in edges if edge.from_node_id in kept and edge.to_node_id in kept]
        if len(edges) > EDGE_OUTPUT_CAP:
            edges = edges[:EDGE_OUTPUT_CAP]
            truncated = True
        if len(paths) > PATH_OUTPUT_CAP:
            paths = paths[:PATH_OUTPUT_CAP]
            truncated = True
        if (
            (len(selected) > NODE_OUTPUT_CAP)
            or (root is not None and len(order) > NODE_OUTPUT_CAP)
        ):
            truncated = True

        return {
            "nodes": [selected[node_id].model_dump() for node_id in node_ids],
            "edges": [edge.model_dump() for edge in edges],
            "paths": paths,
            "truncated": truncated,
        }

    # -- bounded memory -----------------------------------------------------

    @tool
    def consolidate_incident_summary(
        self, incident_id: str, content: str, supersedes_summary_id: Optional[str] = None
    ) -> dict:
        """Store the commander's bounded incident memory as a new immutable summary version.

        Content is never generated or truncated: empty or over-4096-code-point text is refused
        and the previous version stays current. Identical current content returns that version.

        Args:
            incident_id: Incident identifier; the only opening case is INC-K8S-4092.
            content: Operator-supplied summary text, non-empty, at most 4096 code points.
            supersedes_summary_id: Optional current summary_id; must match the current version.

        Returns:
            created flag and the full stored summary with summary_id, version, char_count,
            consolidated_at and the active graph snapshot taken at consolidation time.
        """
        problem = self._incident_error(incident_id)
        if problem:
            return problem
        if not isinstance(content, str):
            return _err("validation_error", "content must be a string", "content")
        char_count = len(content)
        if char_count == 0:
            return _err(
                "validation_error",
                "content must be non-empty; limit is 4096 code points",
                "content",
            )
        if char_count > SUMMARY_LIMIT:
            return _err(
                "validation_error",
                f"content is {char_count} code points; limit is {SUMMARY_LIMIT}; "
                f"overage {char_count - SUMMARY_LIMIT}",
                "content",
            )
        if supersedes_summary_id is not None:
            supersedes_summary_id, problem = _text(
                supersedes_summary_id, "supersedes_summary_id", 64
            )
            if problem:
                return problem
        current = self._current_summary(incident_id)
        if supersedes_summary_id is not None:
            if current is None:
                return _err(
                    "validation_error",
                    "no current summary exists to supersede; omit supersedes_summary_id",
                    "supersedes_summary_id",
                )
            if current.summary_id != supersedes_summary_id:
                return _err(
                    "conflict",
                    f"supersedes_summary_id {supersedes_summary_id} is not the current summary "
                    f"{current.summary_id}",
                    "supersedes_summary_id",
                )
        digest = _sha256(content)
        if current is not None and current.content_sha256 == digest:
            return {"created": False, "summary": current.model_dump()}

        candidate = self.config.model_copy(deep=True)
        node_count, edge_count = self._active_graph_counts(incident_id)
        summary_id = self._alloc(
            candidate, "incident_summaries", "summary_seq", "SUM-", 4
        )
        summary = IncidentSummary(
            summary_id=summary_id,
            incident_id=incident_id,
            version=(current.version + 1) if current else 1,
            content=content,
            char_count=char_count,
            content_sha256=digest,
            consolidated_at=candidate.current_time,
            supersedes_summary_id=current.summary_id if current else None,
            graph_snapshot=GraphSnapshot(node_count=node_count, edge_count=edge_count),
        )
        candidate.incident_summaries[summary_id] = summary
        self.config = MainModel(**candidate.model_dump())
        return {"created": True, "summary": summary.model_dump()}

    @tool
    def get_incident_summary(self, incident_id: str, version: Optional[int] = None) -> dict:
        """Read the current incident summary, a named historical version and the version index.

        Args:
            incident_id: Incident identifier; the only opening case is INC-K8S-4092.
            version: Optional summary version from the versions index; default current.

        Returns:
            current, selected (equal to current when version is omitted) and the ascending
            versions index; with no summary yet all of current, selected and versions are empty.
        """
        problem = self._incident_error(incident_id)
        if problem:
            return problem
        if version is not None and (not _is_int(version) or version < 1):
            return _err(
                "validation_error", f"version must be a positive integer, got {version!r}", "version"
            )
        summaries = self._summaries_for(incident_id)
        current = summaries[-1] if summaries else None
        if version is None:
            selected = current
        else:
            selected = next(
                (summary for summary in summaries if summary.version == version), None
            )
            if selected is None:
                return _err(
                    "not_found",
                    f"unknown summary version {version}; versions are "
                    f"{[summary.version for summary in summaries]}",
                    "version",
                )
        return {
            "current": current.model_dump() if current else None,
            "selected": selected.model_dump() if selected else None,
            "versions": [
                {
                    "summary_id": summary.summary_id,
                    "version": summary.version,
                    "char_count": summary.char_count,
                    "consolidated_at": summary.consolidated_at,
                    "supersedes_summary_id": summary.supersedes_summary_id,
                    "graph_snapshot": summary.graph_snapshot.model_dump(),
                }
                for summary in summaries
            ],
        }

    # -- coordination -------------------------------------------------------

    @tool
    def page_service_owner(
        self,
        incident_id: str,
        service: str,
        reason: str,
        urgency: PageUrgency,
        escalation_level: int = 1,
    ) -> dict:
        """Page the current on-call owner of a service, resolved from the on-call directory.

        The recipient is never free text: it comes from the service directory, escalation policy,
        level and a rotation that must cover the environment clock. Pages are immutable, so a
        wrong recipient is corrected by a new page, and an identical page is not sent twice.

        Args:
            incident_id: Incident identifier; the only opening case is INC-K8S-4092.
            service: Known service code: checkout-gateway, checkout-web or payments-ledger.
            reason: Paging reason, non-empty and at most 1000 code points; stored verbatim.
            urgency: high, low or critical.
            escalation_level: Escalation level in the resolved policy; default 1.

        Returns:
            created flag and the immutable page with page_id, resolved owner_id, owner_name,
            team, coverage window, urgency and status paged.
        """
        problem = self._incident_error(incident_id)
        if problem:
            return problem
        if not isinstance(service, str):
            return _err("validation_error", "service must be a string", "service")
        if service not in self.config.service_owners:
            return _err(
                "not_found",
                f"unknown service {service!r}; known service codes are "
                f"{sorted(self.config.service_owners)}",
                "service",
            )
        reason, problem = _text(reason, "reason", PAGE_REASON_LIMIT)
        if problem:
            return problem
        urgency, problem = _choice(urgency, "urgency", PAGE_URGENCIES)
        if problem:
            return problem
        if not _is_int(escalation_level) or escalation_level < 1:
            return _err(
                "validation_error",
                f"escalation_level must be a positive integer, got {escalation_level!r}",
                "escalation_level",
            )
        directory = self.config.service_owners[service]
        level = next(
            (
                item
                for item in directory.levels
                if item.escalation_level == escalation_level
            ),
            None,
        )
        if level is None:
            return _err(
                "validation_error",
                f"escalation_level {escalation_level} is not defined in policy "
                f"{directory.escalation_policy_code}; valid levels are "
                f"{[item.escalation_level for item in directory.levels]}",
                "escalation_level",
            )
        now = _parse_instant(self.config.current_time)
        start = _parse_instant(level.on_call_start)
        end = _parse_instant(level.on_call_end)
        if not (start <= now < end):
            return _err(
                "validation_error",
                f"no on-call rotation covers the current instant for service {service} at "
                f"level {escalation_level}; window is {level.on_call_start} to {level.on_call_end}",
                "service",
            )
        for page in self.config.pages.values():
            if (
                page.incident_id == incident_id
                and page.service == service
                and page.owner_id == level.owner_id
                and page.reason == reason
            ):
                return {"created": False, "page": page.model_dump()}

        candidate = self.config.model_copy(deep=True)
        page_id = self._alloc(candidate, "pages", "page_seq", "P-", 4)
        page = Page(
            page_id=page_id,
            incident_id=incident_id,
            service=service,
            owner_id=level.owner_id,
            owner_name=level.owner_name,
            team=directory.team,
            escalation_policy_code=directory.escalation_policy_code,
            escalation_level=level.escalation_level,
            on_call_start=level.on_call_start,
            on_call_end=level.on_call_end,
            reason=reason,
            urgency=urgency,
            status="paged",
            created_at=candidate.current_time,
        )
        candidate.pages[page_id] = page
        self.config = MainModel(**candidate.model_dump())
        return {"created": True, "page": page.model_dump()}

    @tool
    def list_incident_pages(self, incident_id: str, service: Optional[str] = None) -> dict:
        """Read the immutable pages recorded for an incident.

        Args:
            incident_id: Incident identifier; the only opening case is INC-K8S-4092.
            service: Optional known service code filter; an unknown code returns no pages.

        Returns:
            pages ordered by created_at then page_id, each with full page fields, plus the total
            count of returned records.
        """
        problem = self._incident_error(incident_id)
        if problem:
            return problem
        if service is not None and not isinstance(service, str):
            return _err("validation_error", "service must be a string", "service")
        pages = [
            page
            for page in self.config.pages.values()
            if page.incident_id == incident_id
            and (service is None or page.service == service)
        ]
        pages.sort(key=lambda page: (page.created_at, page.page_id))
        return {
            "pages": [page.model_dump() for page in pages],
            "total": len(pages),
        }

    @tool
    def post_war_room_update(self, incident_id: str, body: str) -> dict:
        """Start a new war-room thread whose replies reference its thread_id.

        Messages are immutable: a wrong statement is corrected by a follow-up reply, never edited.

        Args:
            incident_id: Incident identifier; the only opening case is INC-K8S-4092.
            body: Non-empty thread-root text, at most 4000 code points.

        Returns:
            the stored message with thread root message_id (equal to thread_id), author
            Incident Commander and posted_at; pass thread_id to reply_war_room_thread.
        """
        problem = self._incident_error(incident_id)
        if problem:
            return problem
        body, problem = _text(body, "body", MESSAGE_LIMIT)
        if problem:
            return problem
        candidate = self.config.model_copy(deep=True)
        message_id = self._next_message_id(candidate)
        message = WarRoomMessage(
            message_id=message_id,
            incident_id=incident_id,
            thread_id=message_id,
            is_thread_root=True,
            body=body,
            author="Incident Commander",
            posted_at=candidate.current_time,
        )
        candidate.war_room_messages[message_id] = message
        self.config = MainModel(**candidate.model_dump())
        return {"message": message.model_dump()}

    @tool
    def reply_war_room_thread(self, incident_id: str, thread_id: str, body: str) -> dict:
        """Append an immutable reply under an existing war-room thread root of this incident.

        Args:
            incident_id: Incident identifier; the only opening case is INC-K8S-4092.
            thread_id: Root message_id returned by post_war_room_update.
            body: Non-empty reply text, at most 4000 code points.

        Returns:
            the stored reply message with its own message_id, the parent thread_id,
            is_thread_root false, author Incident Commander and posted_at.
        """
        problem = self._incident_error(incident_id)
        if problem:
            return problem
        thread_id, problem = _text(thread_id, "thread_id", 64)
        if problem:
            return problem
        body, problem = _text(body, "body", MESSAGE_LIMIT)
        if problem:
            return problem
        parent = self.config.war_room_messages.get(thread_id)
        if parent is None or parent.incident_id != incident_id:
            return _err(
                "not_found",
                f"thread_id {thread_id!r} is not a thread root in this incident",
                "thread_id",
            )
        if not parent.is_thread_root:
            return _err(
                "invalid_thread_ts",
                f"thread_id {thread_id!r} is a reply, not a thread root; reply to its thread_id "
                f"{parent.thread_id!r}",
                "thread_id",
            )
        candidate = self.config.model_copy(deep=True)
        message_id = self._next_message_id(candidate)
        message = WarRoomMessage(
            message_id=message_id,
            incident_id=incident_id,
            thread_id=parent.thread_id,
            is_thread_root=False,
            body=body,
            author="Incident Commander",
            posted_at=candidate.current_time,
        )
        candidate.war_room_messages[message_id] = message
        self.config = MainModel(**candidate.model_dump())
        return {"message": message.model_dump()}

    @tool
    def list_war_room_messages(self, incident_id: str, thread_id: Optional[str] = None) -> dict:
        """Read war-room thread roots and replies, optionally restricted to one thread.

        Args:
            incident_id: Incident identifier; the only opening case is INC-K8S-4092.
            thread_id: Optional root message_id to return that root and all of its replies.

        Returns:
            messages ordered lexicographically by message_id, each with its full immutable
            fields, plus the total count; an unknown thread_id yields an empty list.
        """
        problem = self._incident_error(incident_id)
        if problem:
            return problem
        if thread_id is not None and not isinstance(thread_id, str):
            return _err("validation_error", "thread_id must be a string", "thread_id")
        messages = [
            message
            for message in self.config.war_room_messages.values()
            if message.incident_id == incident_id
            and (thread_id is None or message.thread_id == thread_id)
        ]
        messages.sort(key=lambda message: message.message_id)
        return {
            "messages": [message.model_dump() for message in messages],
            "total": len(messages),
        }

    # -- publication --------------------------------------------------------

    @tool
    def publish_status_advisory(
        self,
        incident_id: str,
        status: AdvisoryStatus,
        impact: AdvisoryImpact,
        body: str,
        affected_component_codes: List[str] = [],
    ) -> dict:
        """Create version 1 of the customer status advisory when no current advisory exists.

        Publishing changes only this environment's status-page record and delivers no external
        notification; later corrections must go through supersede_status_advisory.

        Args:
            incident_id: Incident identifier; the only opening case is INC-K8S-4092.
            status: investigating, identified, monitoring, resolved or postmortem.
            impact: none, minor, major or critical.
            body: Customer-safe text, non-empty and at most 4096 code points.
            affected_component_codes: Optional subset of checkout-api, payments-processing,
                webhook-delivery; default empty.

        Returns:
            the stored advisory with advisory_id, version 1, state published, published_at and
            published_at_local in America/Denver; supersede it to publish an update.
        """
        problem = self._incident_error(incident_id)
        if problem:
            return problem
        status, problem = _choice(status, "status", ADVISORY_STATUS_ORDER)
        if problem:
            return problem
        impact, problem = _choice(impact, "impact", ADVISORY_IMPACTS)
        if problem:
            return problem
        body, problem = _text(body, "body", ADVISORY_BODY_LIMIT)
        if problem:
            return problem
        components, problem = _components(affected_component_codes)
        if problem:
            return problem
        current = self._current_advisory(incident_id)
        if current is not None:
            return _err(
                "conflict",
                f"a current published advisory {current.advisory_id} already exists; use "
                "supersede_status_advisory to publish an update",
                "incident_id",
            )
        candidate = self.config.model_copy(deep=True)
        existing_versions = self._advisories_for(incident_id)
        next_version = (existing_versions[-1].version + 1) if existing_versions else 1
        advisory_id = self._alloc(candidate, "status_advisories", "advisory_seq", "ADV-", 4)
        advisory = StatusAdvisory(
            advisory_id=advisory_id,
            incident_id=incident_id,
            version=next_version,
            status=status,
            impact=impact,
            body=body,
            affected_component_codes=components or [],
            published_at=candidate.current_time,
            published_at_local=_local_stamp(candidate.current_time),
            state="published",
            supersedes_advisory_id=None,
            superseded_by_advisory_id=None,
            superseded_at=None,
            supersede_reason=None,
        )
        candidate.status_advisories[advisory_id] = advisory
        self.config = MainModel(**candidate.model_dump())
        return {"advisory": advisory.model_dump()}

    @tool
    def supersede_status_advisory(
        self,
        incident_id: str,
        advisory_id: str,
        status: AdvisoryStatus,
        impact: AdvisoryImpact,
        body: str,
        reason: str,
        affected_component_codes: List[str] = [],
    ) -> dict:
        """Append the next advisory version by superseding the current published version.

        The target must be the incident's current published advisory; it is marked superseded and
        keeps its immutable body. A new status may not precede the current status.

        Args:
            incident_id: Incident identifier; the only opening case is INC-K8S-4092.
            advisory_id: Current published advisory_id from publish_status_advisory or the read.
            status: investigating, identified, monitoring, resolved or postmortem.
            impact: none, minor, major or critical.
            body: Customer-safe text, non-empty and at most 4096 code points.
            reason: Non-empty supersession reason, at most 500 code points.
            affected_component_codes: Optional subset of checkout-api, payments-processing,
                webhook-delivery; default empty.

        Returns:
            superseded (the retired version with its successor pointer and reason) and advisory
            (the new published version with its advisory_id, version and local publish time).
        """
        problem = self._incident_error(incident_id)
        if problem:
            return problem
        advisory_id, problem = _text(advisory_id, "advisory_id", 64)
        if problem:
            return problem
        status, problem = _choice(status, "status", ADVISORY_STATUS_ORDER)
        if problem:
            return problem
        impact, problem = _choice(impact, "impact", ADVISORY_IMPACTS)
        if problem:
            return problem
        body, problem = _text(body, "body", ADVISORY_BODY_LIMIT)
        if problem:
            return problem
        reason, problem = _text(reason, "reason", SUPERSEDE_REASON_LIMIT)
        if problem:
            return problem
        components, problem = _components(affected_component_codes)
        if problem:
            return problem
        target = self.config.status_advisories.get(advisory_id)
        if target is None or target.incident_id != incident_id:
            return _err(
                "not_found",
                f"advisory_id {advisory_id!r} does not belong to incident {incident_id}",
                "advisory_id",
            )
        current = self._current_advisory(incident_id)
        if target.state != "published" or current is None or current.advisory_id != advisory_id:
            return _err(
                "conflict",
                f"target advisory is not the current published version; current published "
                f"advisory is {current.advisory_id if current else None}",
                "advisory_id",
            )
        if ADVISORY_STATUS_ORDER.index(status) < ADVISORY_STATUS_ORDER.index(target.status):
            return _err(
                "validation_error",
                f"status {status!r} may not precede the current status {target.status!r}; the "
                f"sequence is {ADVISORY_STATUS_ORDER}",
                "status",
            )

        candidate = self.config.model_copy(deep=True)
        retired = candidate.status_advisories[advisory_id]
        new_id = self._alloc(candidate, "status_advisories", "advisory_seq", "ADV-", 4)
        advisory = StatusAdvisory(
            advisory_id=new_id,
            incident_id=incident_id,
            version=retired.version + 1,
            status=status,
            impact=impact,
            body=body,
            affected_component_codes=components or [],
            published_at=candidate.current_time,
            published_at_local=_local_stamp(candidate.current_time),
            state="published",
            supersedes_advisory_id=retired.advisory_id,
            superseded_by_advisory_id=None,
            superseded_at=None,
            supersede_reason=None,
        )
        retired.state = "superseded"
        retired.superseded_by_advisory_id = new_id
        retired.superseded_at = candidate.current_time
        retired.supersede_reason = reason
        candidate.status_advisories[new_id] = advisory
        self.config = MainModel(**candidate.model_dump())
        return {
            "superseded": retired.model_dump(),
            "advisory": advisory.model_dump(),
        }

    @tool
    def get_status_advisory(self, incident_id: str, advisory_id: Optional[str] = None) -> dict:
        """Read the current customer advisory, a named version and the ordered version history.

        Args:
            incident_id: Incident identifier; the only opening case is INC-K8S-4092.
            advisory_id: Optional advisory_id to read one immutable version, including a
                superseded body.

        Returns:
            current, selected (equal to current when advisory_id is omitted) and the ascending
            history with state and successor pointers; all are empty when nothing is published.
        """
        problem = self._incident_error(incident_id)
        if problem:
            return problem
        if advisory_id is not None and not isinstance(advisory_id, str):
            return _err("validation_error", "advisory_id must be a string", "advisory_id")
        advisories = self._advisories_for(incident_id)
        current = self._current_advisory(incident_id)
        if advisory_id is None:
            selected = current
        else:
            selected = next(
                (item for item in advisories if item.advisory_id == advisory_id), None
            )
            if selected is None:
                return _err(
                    "not_found",
                    f"advisory_id {advisory_id!r} does not belong to incident {incident_id}",
                    "advisory_id",
                )
        return {
            "current": current.model_dump() if current else None,
            "selected": selected.model_dump() if selected else None,
            "history": [
                {
                    "advisory_id": item.advisory_id,
                    "version": item.version,
                    "status": item.status,
                    "impact": item.impact,
                    "state": item.state,
                    "published_at": item.published_at,
                    "superseded_by_advisory_id": item.superseded_by_advisory_id,
                }
                for item in advisories
            ],
        }


TOOL_CLASS = OpsChronicle

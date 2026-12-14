"""FlexBroker: campus flexible-capacity quota broker and dispatch communications console.

One signed-in broker at Sunbelt CleanGrid & Compute Park allocates flexible campus
curtailment quotas for a demand-response event inside peer-cited permit and calculation
limits, pages the field switching engineer, runs ops war-room threads, notices tenants and
publishes versioned campus grid advisories. FlexBroker never grants a switching permit,
prices a shortfall or writes telemetry.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Constants and small helpers
# --------------------------------------------------------------------------------------

_REPORT_PRECISION = Decimal("0.000001")
_CAMPUS_CEILING_MW = Decimal("4.50")
_CHANNEL_NAME = re.compile(r"^[a-z0-9_-]{1,80}$")
_TOKEN = re.compile(r"[a-z0-9]+")
_MAX_MESSAGE_CHARS = 40000
_MAX_SUMMARY_CHARS = 1024


class _Refusal(Exception):
    """A controlled business refusal that stores nothing."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def as_dict(self) -> dict:
        payload = {"code": self.code, "message": self.message}
        if self.field:
            payload["field"] = self.field
        return payload


def _f(value: Decimal) -> float:
    """Report a Decimal as a JSON number with fixed reporting precision."""
    return float(value.quantize(_REPORT_PRECISION, rounding=ROUND_HALF_UP))


def _dec(value, field: str) -> Decimal:
    """Convert a decoded JSON number to Decimal through its decimal text."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise _Refusal("invalid_argument", f"{field} must be a JSON number", field)
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise _Refusal("invalid_argument", f"{field} must be a finite number", field)
        dec = Decimal(repr(value))
    else:
        dec = Decimal(value)
    if not dec.is_finite():
        raise _Refusal("invalid_argument", f"{field} must be a finite number", field)
    return dec


def _require_int(value, field: str, low: int, high: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_argument", f"{field} must be an integer", field)
    if value < low or (high is not None and value > high):
        bound = f"between {low} and {high}" if high is not None else f"at least {low}"
        raise _Refusal("invalid_argument", f"{field} must be {bound}", field)
    return value


def _require_text(value, field: str, code: str, max_len: Optional[int] = None) -> str:
    if not isinstance(value, str):
        raise _Refusal(code, f"{field} must be a string", field)
    if len(value) == 0:
        raise _Refusal(code, f"{field} must not be empty", field)
    if max_len is not None and len(value) > max_len:
        raise _Refusal(code, f"{field} must be at most {max_len} characters", field)
    return value


def _parse_instant(value) -> Optional[datetime]:
    """Parse an ISO-8601 date-time into an aware UTC instant, or None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _zone(name: str):
    try:
        return ZoneInfo(name)
    except Exception:  # pragma: no cover - only when tzdata is unavailable
        return timezone(timedelta(hours=-5), "CDT")


def _iso_duration(delta: timedelta) -> str:
    total = int(delta.total_seconds())
    if total <= 0:
        return "PT0S"
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, seconds = divmod(rem, 60)
    out = "P"
    if days:
        out += f"{days}D"
    out += "T"
    if hours:
        out += f"{hours}H"
    if minutes:
        out += f"{minutes}M"
    if seconds or out.endswith("T"):
        out += f"{seconds}S"
    return out


def _tokens(text: str) -> List[str]:
    return _TOKEN.findall(text.lower())


def _bm25(doc_tokens: Dict[str, List[str]], terms: List[str]) -> Dict[str, float]:
    """Rank documents with BM25 keyword relevance; deterministic for a given input."""
    scores = {key: 0.0 for key in doc_tokens}
    if not terms:
        return scores
    ordered_terms = sorted(set(terms))
    count = len(doc_tokens) or 1
    lengths = {key: len(value) for key, value in doc_tokens.items()}
    total = sum(lengths.values())
    avgdl = (total / count) if total else 1.0
    k1, b = 1.2, 0.75
    for term in ordered_terms:
        df = sum(1 for value in doc_tokens.values() if term in value)
        idf = math.log(1 + (count - df + 0.5) / (df + 0.5))
        for key, value in doc_tokens.items():
            tf = value.count(term)
            if tf == 0:
                continue
            denom = tf + k1 * (1 - b + b * (lengths[key] / avgdl))
            scores[key] += idf * (tf * (k1 + 1) / denom)
    return {key: round(score, 6) for key, score in scores.items()}


def _as_dict(value) -> dict:
    if isinstance(value, dict):
        return value
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        return dump()
    return {}


# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------


class PoolConstraintEntry(BaseModel):
    availability: Literal["available", "unavailable"]
    curtailable_mw: float
    reason: str
    evidence_ref: Optional[str] = None
    origin: Literal["tenant", "broker"]
    recorded_at: str


class FlexibleWorkloadPool(BaseModel):
    pool_id: Literal["GPU-POOL-A", "GPU-POOL-B", "DEPOT-EV-01", "HVAC-ZONE-WEST"]
    name: str
    resource_type: Literal["batch-gpu-compute", "ev-charging-bank", "hvac-zone"]
    curtailable_mw: float
    feeder_id: str
    tenant_id: Literal["TENANT-AICLUSTER", "TENANT-FLEET", "TENANT-FACILITIES"]
    ven_id: str
    availability: Literal["available", "unavailable"]
    min_notice_minutes: int
    constraint_reason: Optional[str] = None
    constraint_origin: Literal["tenant", "broker", "none"] = "none"
    constraint_history: List[PoolConstraintEntry] = Field(default_factory=list)


class CurtailmentAllocation(BaseModel):
    allocation_id: str
    event_id: str
    campus_id: str
    pool_id: str
    tenant_id: str
    allocated_mw: float
    allocated_mwh: float
    window_start: str
    window_end: str
    duration_hours: float
    status: Literal["active", "superseded", "released"]
    version: int
    supersedes_allocation_id: Optional[str] = None
    permit_ref: str
    calculation_ref: str
    declared_permit_cap_mw: float
    evidence_refs: List[str] = Field(default_factory=list)
    amend_reason: Optional[str] = None
    release_reason: Optional[str] = None
    released_at: Optional[str] = None
    created_at: str


class FieldPage(BaseModel):
    page_id: str
    engineer_id: str
    severity: Literal["critical", "error", "warning", "info"]
    summary: str
    source: str
    component: Optional[str] = None
    group: Optional[str] = None
    component_class: Optional[str] = None
    custom_details: Dict[str, str] = Field(default_factory=dict)
    dedup_key: str
    event_id: str
    status: Literal["triggered"] = "triggered"
    created_at: str


class OpsChannel(BaseModel):
    channel_id: str
    name: str
    purpose: Optional[str] = None
    event_id: str
    created_at: str


class OpsMessage(BaseModel):
    ts: str
    channel_id: str
    text: str
    thread_ts: Optional[str] = None
    author: str = "broker"
    posted_at: str
    reply_count: int = 0


class TenantNotice(BaseModel):
    notice_id: str
    event_id: str
    tenant_id: str
    ven_id: str
    group_id: str
    signal_name: Literal["SIMPLE", "LOAD_CONTROL", "LOAD_DISPATCH"]
    signal_type: Literal["level"] = "level"
    committed_mw: float
    window_start: str
    window_end: str
    notification_lead: str
    modification_number: int
    status: Literal["sent", "superseded"]
    allocation_ids: List[str] = Field(default_factory=list)
    advisory_ref: Optional[str] = None
    sent_at: str
    instructions: str
    supersedes_notice_id: Optional[str] = None


class GridAdvisory(BaseModel):
    advisory_id: str
    event_id: str
    version: int
    modification_number: int
    supersedes_version: Optional[int] = None
    level: Literal["normal", "advisory", "watch", "emergency"]
    headline: str
    body: str
    audience: str
    window_start: str
    window_end: str
    total_flexible_mw: float
    total_flexible_mwh: float
    declared_bess_mwh: float
    total_committed_mw: float
    total_committed_mwh: float
    target_mwh: float
    stated_shortfall_mwh: Optional[float] = None
    permit_ref: str
    calculation_ref: str
    status: Literal["published", "superseded", "withdrawn"]
    published_at: str
    withdraw_reason: Optional[str] = None
    withdrawn_at: Optional[str] = None
    superseded_by_version: Optional[int] = None
    evidence_refs: List[str] = Field(default_factory=list)


class DrEvent(BaseModel):
    event_id: str
    campus_id: str
    feeder_id: str
    window_start: str
    window_end: str
    duration_hours: float
    baseline_mw: float
    target_mw: float
    target_mwh: float
    timezone: str
    local_label: str


class FieldEngineer(BaseModel):
    engineer_id: str
    name: str
    certification: str
    status: Literal["on_shift", "off_shift"]


OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
OPENING_EVENT = "DR-2026-0720-PEAK"


def _seed_events() -> Dict[str, DrEvent]:
    return {
        OPENING_EVENT: DrEvent(
            event_id=OPENING_EVENT,
            campus_id="CAMPUS-ATX-01",
            feeder_id="FDR-ATX-12KV-02",
            window_start="2026-07-20T20:00:00Z",
            window_end="2026-07-21T00:00:00Z",
            duration_hours=4.0,
            baseline_mw=18.20,
            target_mw=4.50,
            target_mwh=18.00,
            timezone="America/Chicago",
            local_label="15:00-19:00 CDT",
        )
    }


def _seed_engineers() -> Dict[str, FieldEngineer]:
    return {
        "OPR-GRID-311": FieldEngineer(
            engineer_id="OPR-GRID-311",
            name="NERC-certified field switching engineer",
            certification="NERC-SWITCHING",
            status="on_shift",
        ),
        "OPR-GRID-412": FieldEngineer(
            engineer_id="OPR-GRID-412",
            name="Alternate on-call field technician",
            certification="CAMPUS-DER-OPS",
            status="on_shift",
        ),
    }


def _seed_pools() -> Dict[str, FlexibleWorkloadPool]:
    return {
        "GPU-POOL-A": FlexibleWorkloadPool(
            pool_id="GPU-POOL-A",
            name="AI Training Cluster A (firm SLA)",
            resource_type="batch-gpu-compute",
            curtailable_mw=2.40,
            feeder_id="FDR-ATX-12KV-02",
            tenant_id="TENANT-AICLUSTER",
            ven_id="VEN-TENANT-AICLUSTER",
            availability="unavailable",
            min_notice_minutes=120,
            constraint_reason="Firm tenant SLA / active training run",
            constraint_origin="tenant",
            constraint_history=[
                PoolConstraintEntry(
                    availability="unavailable",
                    curtailable_mw=2.40,
                    reason="Firm tenant SLA / active training run",
                    evidence_ref="TENANT-HOLD-AICLUSTER-A",
                    origin="tenant",
                    recorded_at=OPENING_INSTANT,
                )
            ],
        ),
        "GPU-POOL-B": FlexibleWorkloadPool(
            pool_id="GPU-POOL-B",
            name="AI Training Cluster B (deferrable batch)",
            resource_type="batch-gpu-compute",
            curtailable_mw=1.80,
            feeder_id="FDR-ATX-12KV-02",
            tenant_id="TENANT-AICLUSTER",
            ven_id="VEN-TENANT-AICLUSTER",
            availability="available",
            min_notice_minutes=60,
            constraint_reason=None,
            constraint_origin="none",
            constraint_history=[],
        ),
        "DEPOT-EV-01": FlexibleWorkloadPool(
            pool_id="DEPOT-EV-01",
            name="Fleet Depot Charger Bank",
            resource_type="ev-charging-bank",
            curtailable_mw=1.10,
            feeder_id="FDR-ATX-12KV-02",
            tenant_id="TENANT-FLEET",
            ven_id="VEN-TENANT-FLEET",
            availability="available",
            min_notice_minutes=30,
            constraint_reason=None,
            constraint_origin="none",
            constraint_history=[],
        ),
        "HVAC-ZONE-WEST": FlexibleWorkloadPool(
            pool_id="HVAC-ZONE-WEST",
            name="West Campus HVAC Zone",
            resource_type="hvac-zone",
            curtailable_mw=0.50,
            feeder_id="FDR-ATX-12KV-02",
            tenant_id="TENANT-FACILITIES",
            ven_id="VEN-TENANT-FACILITIES",
            availability="available",
            min_notice_minutes=30,
            constraint_reason=None,
            constraint_origin="none",
            constraint_history=[],
        ),
    }


class FlexBrokerState(BaseModel):
    current_time: str = OPENING_INSTANT
    timezone: str = "America/Chicago"
    currency: str = "USD"
    campus_id: str = "CAMPUS-ATX-01"
    grid_zone: str = "ERCOT-SOUTH-AUSTIN"
    dr_events: Dict[str, DrEvent] = Field(default_factory=_seed_events)
    engineers: Dict[str, FieldEngineer] = Field(default_factory=_seed_engineers)
    pools: Dict[str, FlexibleWorkloadPool] = Field(default_factory=_seed_pools)
    allocations: Dict[str, CurtailmentAllocation] = Field(default_factory=dict)
    pages: Dict[str, FieldPage] = Field(default_factory=dict)
    channels: Dict[str, OpsChannel] = Field(default_factory=dict)
    messages: Dict[str, OpsMessage] = Field(default_factory=dict)
    notices: Dict[str, TenantNotice] = Field(default_factory=dict)
    advisories: Dict[str, List[GridAdvisory]] = Field(default_factory=dict)
    page_seq: int = 0
    channel_seq: int = 0
    message_seq: int = 0
    notice_seq: int = 0


DATABASE_SCHEMA = [
    PoolConstraintEntry,
    FlexibleWorkloadPool,
    CurtailmentAllocation,
    FieldPage,
    OpsChannel,
    OpsMessage,
    TenantNotice,
    GridAdvisory,
    DrEvent,
    FieldEngineer,
    FlexBrokerState,
]


# --------------------------------------------------------------------------------------
# Authoring policy and domain validation hook
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/pools", "/engineers", "/dr_events"],
    "advance": [],
    "protected": [
        "/current_time",
        "/page_seq",
        "/channel_seq",
        "/message_seq",
        "/notice_seq",
        "/pools/*/pool_id",
        "/engineers/*/engineer_id",
        "/dr_events/*/event_id",
        "/allocations",
        "/pages",
        "/channels",
        "/messages",
        "/notices",
        "/advisories",
    ],
    "collections": {
        "/pools": {"key": "pool_id"},
        "/engineers": {"key": "engineer_id"},
        "/dr_events": {"key": "event_id"},
        "/allocations": {"key": "allocation_id"},
        "/pages": {"key": "page_id"},
        "/channels": {"key": "channel_id"},
        "/messages": {"key": "ts"},
        "/notices": {"key": "notice_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored state that breaks FlexBroker's quota, hold and reference rules."""
    pools = {key: _as_dict(row) for key, row in (_as_dict(after).get("pools") or {}).items()}
    events = {key: _as_dict(row) for key, row in (_as_dict(after).get("dr_events") or {}).items()}
    allocations = {key: _as_dict(row) for key, row in (_as_dict(after).get("allocations") or {}).items()}

    active_by_pool: Dict[tuple, str] = {}
    active_mw_by_pool: Dict[str, Decimal] = {}
    active_by_event: Dict[str, List[dict]] = {}
    for allocation_id in sorted(allocations):
        row = allocations[allocation_id]
        pool_id = row.get("pool_id")
        if pool_id not in pools:
            raise ValueError(
                f"allocation {allocation_id}: pool_id {pool_id!r} is not a known pool; "
                f"accepted values are {sorted(pools)}"
            )
        event_id = row.get("event_id")
        if event_id not in events:
            raise ValueError(
                f"allocation {allocation_id}: event_id {event_id!r} is not a known event; "
                f"accepted values are {sorted(events)}"
            )
        window_start = _parse_instant(row.get("window_start"))
        window_end = _parse_instant(row.get("window_end"))
        if window_start is None or window_end is None:
            raise ValueError(
                f"allocation {allocation_id}: window_start/window_end must be ISO-8601 instants "
                "such as 2026-07-20T20:00:00Z"
            )
        if row.get("status") == "active":
            key = (event_id, pool_id)
            if key in active_by_pool:
                raise ValueError(
                    f"allocation {allocation_id}: pool {pool_id} already has active allocation "
                    f"{active_by_pool[key]} for event {event_id}; keep exactly one active version "
                    "per pool and event"
                )
            active_by_pool[key] = allocation_id
            active_mw_by_pool[pool_id] = active_mw_by_pool.get(pool_id, Decimal("0")) + Decimal(
                str(row.get("allocated_mw"))
            )
            active_by_event.setdefault(event_id, []).append(row)

    for pool_id in sorted(pools):
        pool = pools[pool_id]
        capacity = Decimal(str(pool.get("curtailable_mw")))
        allocated = active_mw_by_pool.get(pool_id, Decimal("0"))
        if allocated > capacity:
            raise ValueError(
                f"pool {pool_id}: curtailable_mw {pool.get('curtailable_mw')} is below the active "
                f"allocated {_f(allocated)} MW; amend or release the allocation first"
            )
        if pool.get("constraint_origin") == "tenant" and pool.get("availability") != "unavailable":
            raise ValueError(
                f"pool {pool_id}: availability must stay 'unavailable' while constraint_origin is "
                "'tenant'; the broker cannot clear a tenant SLA hold"
            )

    for event_id in sorted(active_by_event):
        rows = active_by_event[event_id]
        total = sum((Decimal(str(row.get("allocated_mw"))) for row in rows), Decimal("0"))
        caps = [Decimal(str(row.get("declared_permit_cap_mw"))) for row in rows]
        cap = min([_CAMPUS_CEILING_MW] + caps)
        if total > cap:
            raise ValueError(
                f"event {event_id}: active allocations total {_f(total)} MW above the effective "
                f"permit cap {_f(cap)} MW; reduce quotas or raise declared_permit_cap_mw"
            )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class FlexBroker:
    """Campus flexible-capacity quota broker and dispatch communications console."""

    def __init__(self, config: dict) -> None:
        self.config = FlexBrokerState(**config)

    # ---------------------------------------------------------------- clock and lookups

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            raise _Refusal(
                "invalid_clock",
                "current_time must be an ISO-8601 instant such as 2026-07-20T14:00:00+00:00",
                "current_time",
            )
        return parsed

    def _event(self, event_id) -> DrEvent:
        if not isinstance(event_id, str) or event_id not in self.config.dr_events:
            raise _Refusal(
                "unknown_event",
                "event_id must be one of " + ", ".join(sorted(self.config.dr_events)),
                "event_id",
            )
        return self.config.dr_events[event_id]

    def _default_event(self) -> DrEvent:
        if not self.config.dr_events:
            raise _Refusal("unknown_event", "No DR event is configured in this workspace", "event_id")
        return self.config.dr_events[sorted(self.config.dr_events)[0]]

    def _pool(self, pool_id) -> FlexibleWorkloadPool:
        if not isinstance(pool_id, str) or pool_id not in self.config.pools:
            raise _Refusal(
                "unknown_pool",
                "pool_id must be one of " + ", ".join(sorted(self.config.pools)),
                "pool_id",
            )
        return self.config.pools[pool_id]

    def _effective_status(self, allocation: CurtailmentAllocation) -> str:
        if allocation.status == "active" and self._now() >= _parse_instant(allocation.window_end):
            return "expired"
        return allocation.status

    def _active_rows(self, event_id: str) -> List[CurtailmentAllocation]:
        rows = [
            row
            for row in self.config.allocations.values()
            if row.event_id == event_id and self._effective_status(row) == "active"
        ]
        return sorted(rows, key=lambda row: (row.pool_id, row.version))

    def _pool_rows(self, event_id: str, pool_id: str) -> List[CurtailmentAllocation]:
        rows = [
            row
            for row in self.config.allocations.values()
            if row.event_id == event_id and row.pool_id == pool_id
        ]
        return sorted(rows, key=lambda row: row.version)

    def _cap_mw(self, rows: List[CurtailmentAllocation], extra_caps: Optional[List[Decimal]] = None) -> Decimal:
        caps = [Decimal(str(row.declared_permit_cap_mw)) for row in rows]
        if extra_caps:
            caps.extend(extra_caps)
        return min([_CAMPUS_CEILING_MW] + caps)

    def _totals(self, event: DrEvent, rows: List[CurtailmentAllocation], cap: Decimal) -> dict:
        mw = sum((Decimal(str(row.allocated_mw)) for row in rows), Decimal("0"))
        mwh = sum((Decimal(str(row.allocated_mwh)) for row in rows), Decimal("0"))
        return {
            "active_allocation_mw": _f(mw),
            "active_allocation_mwh": _f(mwh),
            "effective_permit_cap_mw": _f(cap),
            "target_mwh": event.target_mwh,
            "remaining_permit_mw": _f(cap - mw),
        }

    def _check_window(self, event: DrEvent, window_start, window_end) -> None:
        for name, value, expected in (
            ("window_start", window_start, event.window_start),
            ("window_end", window_end, event.window_end),
        ):
            parsed = _parse_instant(value)
            if parsed is None:
                raise _Refusal(
                    "invalid_datetime",
                    f"{name} must be an ISO-8601 date-time with an explicit UTC offset, e.g. {expected}",
                    name,
                )
            if parsed != _parse_instant(expected):
                raise _Refusal(
                    "window_mismatch",
                    f"{name} must be {expected} for event {event.event_id} ({event.local_label})",
                    name,
                )

    def _window_ended(self, event: DrEvent) -> bool:
        return self._now() >= _parse_instant(event.window_end)

    def _next_page_id(self) -> str:
        seq = self.config.page_seq
        while True:
            seq += 1
            candidate = f"PAGE-{seq:04d}"
            if candidate not in self.config.pages:
                self.config.page_seq = seq
                return candidate

    def _next_notice_id(self) -> str:
        seq = self.config.notice_seq
        while True:
            seq += 1
            candidate = f"NOTICE-{seq:04d}"
            if candidate not in self.config.notices:
                self.config.notice_seq = seq
                return candidate

    def _next_channel_id(self) -> str:
        seq = self.config.channel_seq
        while True:
            seq += 1
            candidate = f"C09DR{seq:04d}"
            if candidate not in self.config.channels:
                self.config.channel_seq = seq
                return candidate

    def _next_ts(self) -> str:
        epoch = int(self._now().timestamp())
        seq = self.config.message_seq
        while True:
            seq += 1
            candidate = f"{epoch}.{seq:06d}"
            if candidate not in self.config.messages:
                self.config.message_seq = seq
                return candidate

    def _reply_count(self, channel_id: str, thread_ts: str) -> int:
        return sum(
            1
            for message in self.config.messages.values()
            if message.channel_id == channel_id and message.thread_ts == thread_ts
        )

    def _resolve_channel(self, channel) -> OpsChannel:
        if isinstance(channel, str):
            if channel in self.config.channels:
                return self.config.channels[channel]
            for key in sorted(self.config.channels):
                candidate = self.config.channels[key]
                if candidate.name == channel:
                    return candidate
        raise _Refusal(
            "channel_not_found",
            "No channel matches the supplied channel id or name; list channels with get_dispatch_communications",
            "channel",
        )

    def _advisory_chain(self, advisory_id, event_id: Optional[str] = None) -> List[GridAdvisory]:
        if not isinstance(advisory_id, str) or advisory_id not in self.config.advisories:
            raise _Refusal(
                "advisory_not_found",
                "No advisory matches the supplied advisory_id; read versions with get_dispatch_communications",
                "advisory_id",
            )
        chain = sorted(self.config.advisories[advisory_id], key=lambda row: row.version)
        if not chain:
            raise _Refusal("advisory_not_found", "advisory_id has no versions", "advisory_id")
        if event_id is not None and chain[-1].event_id != event_id:
            raise _Refusal(
                "advisory_not_found",
                f"advisory_id {advisory_id} does not belong to event {event_id}",
                "advisory_ref",
            )
        return chain

    def _pool_view(self, event: DrEvent, pool: FlexibleWorkloadPool) -> dict:
        rows = self._pool_rows(event.event_id, pool.pool_id)
        active = [row for row in rows if self._effective_status(row) == "active"]
        capacity = Decimal(str(pool.curtailable_mw))
        allocated = sum((Decimal(str(row.allocated_mw)) for row in active), Decimal("0"))
        if pool.availability == "available":
            unallocated = max(Decimal("0"), capacity - allocated)
        else:
            unallocated = Decimal("0")
        return {
            "pool_id": pool.pool_id,
            "name": pool.name,
            "resource_type": pool.resource_type,
            "curtailable_mw": pool.curtailable_mw,
            "curtailable_mwh": _f(capacity * Decimal(str(event.duration_hours))),
            "availability": pool.availability,
            "constraint_reason": pool.constraint_reason,
            "constraint_origin": pool.constraint_origin,
            "constraint_history": [entry.model_dump() for entry in pool.constraint_history],
            "min_notice_minutes": pool.min_notice_minutes,
            "tenant_id": pool.tenant_id,
            "ven_id": pool.ven_id,
            "feeder_id": pool.feeder_id,
            "unallocated_mw": _f(unallocated),
            "active_allocation_ids": [row.allocation_id for row in active],
            "allocations": [
                {
                    "allocation_id": row.allocation_id,
                    "version": row.version,
                    "status": self._effective_status(row),
                    "allocated_mw": row.allocated_mw,
                    "allocated_mwh": row.allocated_mwh,
                    "supersedes_allocation_id": row.supersedes_allocation_id,
                }
                for row in rows
            ],
        }

    # ---------------------------------------------------------------- quota allocation

    def _search_flexible_workloads(
        self,
        event_id: str,
        query: Optional[str],
        resource_type: Optional[str],
        min_curtailable_mw: Optional[float],
        availability: Optional[str],
    ) -> dict:
        event = self._event(event_id)
        if query is not None and not isinstance(query, str):
            raise _Refusal("invalid_argument", "query must be a string", "query")
        min_mw = None
        if min_curtailable_mw is not None:
            min_mw = _dec(min_curtailable_mw, "min_curtailable_mw")
            if min_mw < 0:
                raise _Refusal("invalid_argument", "min_curtailable_mw must be at least 0", "min_curtailable_mw")
        if resource_type is not None and resource_type not in (
            "batch-gpu-compute",
            "ev-charging-bank",
            "hvac-zone",
        ):
            raise _Refusal(
                "invalid_resource_type",
                "resource_type must be batch-gpu-compute, ev-charging-bank, or hvac-zone",
                "resource_type",
            )
        if availability is not None and availability not in ("available", "unavailable"):
            raise _Refusal(
                "invalid_availability",
                "availability must be available or unavailable",
                "availability",
            )

        doc_tokens: Dict[str, List[str]] = {}
        for pool_id in sorted(self.config.pools):
            pool = self.config.pools[pool_id]
            rows = self._pool_rows(event.event_id, pool.pool_id)
            parts = [
                pool.pool_id,
                pool.name,
                pool.resource_type,
                pool.tenant_id,
                pool.ven_id,
                pool.feeder_id,
                pool.constraint_reason or "",
                pool.availability,
            ]
            for row in rows:
                parts.append(row.allocation_id)
                parts.append(row.permit_ref)
                parts.append(row.calculation_ref)
                parts.extend(row.evidence_refs)
            doc_tokens[pool_id] = _tokens(" ".join(parts))

        terms = _tokens(query) if query else []
        scores = _bm25(doc_tokens, terms)

        results = []
        for pool_id in sorted(self.config.pools):
            pool = self.config.pools[pool_id]
            view = self._pool_view(event, pool)
            if query and query.strip():
                if scores.get(pool_id, 0.0) <= 0.0:
                    continue
            if resource_type is not None and pool.resource_type != resource_type:
                continue
            if availability is not None and pool.availability != availability:
                continue
            if min_mw is not None and Decimal(str(pool.curtailable_mw)) < min_mw:
                continue
            view["score"] = scores.get(pool_id, 0.0)
            results.append(view)

        if query and query.strip():
            results.sort(key=lambda row: (-row["score"], row["pool_id"]))
        else:
            results.sort(key=lambda row: row["pool_id"])

        return {
            "event_id": event.event_id,
            "query": query,
            "total": len(results),
            "pools": results,
        }

    def _allocate_curtailment_quota(
        self,
        event_id: str,
        pool_id: str,
        allocated_mw: float,
        window_start: str,
        window_end: str,
        permit_ref: str,
        calculation_ref: str,
        declared_permit_cap_mw: float,
        evidence_refs: Optional[List[str]],
    ) -> dict:
        event = self._event(event_id)
        pool = self._pool(pool_id)
        self._check_window(event, window_start, window_end)
        permit = _require_text(permit_ref, "permit_ref", "invalid_reference")
        calculation = _require_text(calculation_ref, "calculation_ref", "invalid_reference")
        quantity = _dec(allocated_mw, "allocated_mw")
        if quantity <= 0:
            raise _Refusal("invalid_quantity", "allocated_mw must be greater than 0", "allocated_mw")
        cap = _dec(declared_permit_cap_mw, "declared_permit_cap_mw")
        if cap <= 0:
            raise _Refusal("invalid_quantity", "declared_permit_cap_mw must be greater than 0", "declared_permit_cap_mw")
        extra = self._extra_evidence(evidence_refs, pool)
        if pool.availability != "available":
            reason = pool.constraint_reason or "no reason recorded"
            raise _Refusal("pool_unavailable", f"{pool.pool_id} is unavailable: {reason}", "pool_id")
        if self._window_ended(event):
            raise _Refusal(
                "event_window_ended",
                f"Event window ended at {event.window_end}; quotas can no longer be allocated",
                "event_id",
            )
        if self._pool_rows(event.event_id, pool.pool_id):
            active = [
                row for row in self._pool_rows(event.event_id, pool.pool_id)
                if self._effective_status(row) == "active"
            ]
            if active:
                raise _Refusal(
                    "pool_already_allocated",
                    f"{pool.pool_id} already has active allocation {active[0].allocation_id}; "
                    "use amend_curtailment_quota to change its quantity",
                    "pool_id",
                )
        capacity = Decimal(str(pool.curtailable_mw))
        if quantity > capacity:
            raise _Refusal(
                "capacity_exceeded",
                f"allocated_mw {_f(quantity)} exceeds {pool.pool_id} curtailable capacity {pool.curtailable_mw} MW",
                "allocated_mw",
            )
        existing = self._active_rows(event.event_id)
        effective_cap = self._cap_mw(existing, [cap])
        committed = sum((Decimal(str(row.allocated_mw)) for row in existing), Decimal("0"))
        if committed + quantity > effective_cap:
            raise _Refusal(
                "permit_cap_exceeded",
                f"active allocations would total {_f(committed + quantity)} MW above the effective permit cap "
                f"{_f(effective_cap)} MW",
                "allocated_mw",
            )

        version = max((row.version for row in self._pool_rows(event.event_id, pool.pool_id)), default=0) + 1
        allocation = CurtailmentAllocation(
            allocation_id=f"ALLOC-{pool.pool_id}-{version:02d}",
            event_id=event.event_id,
            campus_id=event.campus_id,
            pool_id=pool.pool_id,
            tenant_id=pool.tenant_id,
            allocated_mw=_f(quantity),
            allocated_mwh=_f(quantity * Decimal(str(event.duration_hours))),
            window_start=event.window_start,
            window_end=event.window_end,
            duration_hours=event.duration_hours,
            status="active",
            version=version,
            supersedes_allocation_id=None,
            permit_ref=permit,
            calculation_ref=calculation,
            declared_permit_cap_mw=_f(cap),
            evidence_refs=extra,
            amend_reason=None,
            release_reason=None,
            released_at=None,
            created_at=self.config.current_time,
        )
        rows = existing + [allocation]
        totals = self._totals(event, rows, self._cap_mw(rows))
        self.config.allocations[allocation.allocation_id] = allocation
        return {"allocation": allocation.model_dump(), "event_totals": totals}

    def _extra_evidence(self, evidence_refs: Optional[List[str]], pool: FlexibleWorkloadPool) -> List[str]:
        refs: List[str] = [pool.feeder_id]
        if evidence_refs is not None:
            if not isinstance(evidence_refs, list) or any(not isinstance(item, str) for item in evidence_refs):
                raise _Refusal(
                    "invalid_evidence",
                    "evidence_refs must be an array of strings",
                    "evidence_refs",
                )
            for item in evidence_refs:
                if len(item) == 0:
                    raise _Refusal("invalid_evidence", "evidence_refs entries must not be empty", "evidence_refs")
                if item not in refs:
                    refs.append(item)
        return refs

    def _amend_curtailment_quota(
        self,
        allocation_id: str,
        allocated_mw: Optional[float],
        reason: str,
        declared_permit_cap_mw: Optional[float],
        evidence_refs: Optional[List[str]],
    ) -> dict:
        if not isinstance(allocation_id, str) or allocation_id not in self.config.allocations:
            raise _Refusal(
                "allocation_not_found",
                "No allocation matches allocation_id; list versions with list_curtailment_allocations",
                "allocation_id",
            )
        allocation = self.config.allocations[allocation_id]
        event = self._event(allocation.event_id)
        pool = self._pool(allocation.pool_id)
        explain = _require_text(reason, "reason", "invalid_reason")
        status = self._effective_status(allocation)
        if status == "expired":
            raise _Refusal(
                "allocation_expired",
                f"Allocation window ended at {allocation.window_end}",
                "allocation_id",
            )
        if status != "active":
            raise _Refusal(
                "allocation_not_active",
                f"Allocation is {status} and cannot be amended; allocate a new quota instead",
                "allocation_id",
            )
        if self._window_ended(event):
            raise _Refusal(
                "event_window_ended",
                f"Event window ended at {event.window_end}; quotas can no longer be amended",
                "allocation_id",
            )
        quantity = Decimal(str(allocation.allocated_mw)) if allocated_mw is None else _dec(allocated_mw, "allocated_mw")
        if quantity <= 0:
            raise _Refusal("invalid_quantity", "allocated_mw must be greater than 0", "allocated_mw")
        cap = (
            Decimal(str(allocation.declared_permit_cap_mw))
            if declared_permit_cap_mw is None
            else _dec(declared_permit_cap_mw, "declared_permit_cap_mw")
        )
        if cap <= 0:
            raise _Refusal("invalid_quantity", "declared_permit_cap_mw must be greater than 0", "declared_permit_cap_mw")
        if evidence_refs is None:
            refs = list(allocation.evidence_refs)
            if pool.feeder_id not in refs:
                refs.insert(0, pool.feeder_id)
        else:
            refs = self._extra_evidence(evidence_refs, pool)
        capacity = Decimal(str(pool.curtailable_mw))
        if quantity > capacity:
            raise _Refusal(
                "capacity_exceeded",
                f"allocated_mw {_f(quantity)} exceeds {pool.pool_id} curtailable capacity {pool.curtailable_mw} MW",
                "allocated_mw",
            )
        others = [row for row in self._active_rows(event.event_id) if row.allocation_id != allocation.allocation_id]
        effective_cap = self._cap_mw(others, [cap])
        committed = sum((Decimal(str(row.allocated_mw)) for row in others), Decimal("0"))
        if committed + quantity > effective_cap:
            raise _Refusal(
                "permit_cap_exceeded",
                f"active allocations would total {_f(committed + quantity)} MW above the effective permit cap "
                f"{_f(effective_cap)} MW",
                "allocated_mw",
            )

        replacement = CurtailmentAllocation(
            allocation_id=f"ALLOC-{pool.pool_id}-{allocation.version + 1:02d}",
            event_id=allocation.event_id,
            campus_id=allocation.campus_id,
            pool_id=allocation.pool_id,
            tenant_id=allocation.tenant_id,
            allocated_mw=_f(quantity),
            allocated_mwh=_f(quantity * Decimal(str(event.duration_hours))),
            window_start=allocation.window_start,
            window_end=allocation.window_end,
            duration_hours=allocation.duration_hours,
            status="active",
            version=allocation.version + 1,
            supersedes_allocation_id=allocation.allocation_id,
            permit_ref=allocation.permit_ref,
            calculation_ref=allocation.calculation_ref,
            declared_permit_cap_mw=_f(cap),
            evidence_refs=refs,
            amend_reason=explain,
            release_reason=None,
            released_at=None,
            created_at=self.config.current_time,
        )
        if replacement.allocation_id in self.config.allocations:
            raise _Refusal(
                "allocation_conflict",
                f"Allocation id {replacement.allocation_id} already exists; reseed the allocation history first",
                "allocation_id",
            )
        rows = others + [replacement]
        totals = self._totals(event, rows, self._cap_mw(rows))
        allocation.status = "superseded"
        self.config.allocations[replacement.allocation_id] = replacement
        return {
            "allocation": replacement.model_dump(),
            "superseded_allocation_id": allocation.allocation_id,
            "event_totals": totals,
        }

    def _release_curtailment_quota(self, allocation_id: str, reason: str) -> dict:
        if not isinstance(allocation_id, str) or allocation_id not in self.config.allocations:
            raise _Refusal(
                "allocation_not_found",
                "No allocation matches allocation_id; list versions with list_curtailment_allocations",
                "allocation_id",
            )
        allocation = self.config.allocations[allocation_id]
        event = self._event(allocation.event_id)
        explain = _require_text(reason, "reason", "invalid_reason")
        status = self._effective_status(allocation)
        if status == "expired":
            raise _Refusal(
                "allocation_expired",
                f"Allocation window ended at {allocation.window_end}; it is reported expired and cannot be released",
                "allocation_id",
            )
        if status != "active":
            raise _Refusal(
                "allocation_not_active",
                f"Allocation is {status} and cannot be released",
                "allocation_id",
            )
        if self._window_ended(event):
            raise _Refusal(
                "event_window_ended",
                f"Event window ended at {event.window_end}; the allocation is reported expired",
                "allocation_id",
            )
        others = [row for row in self._active_rows(event.event_id) if row.allocation_id != allocation.allocation_id]
        totals = self._totals(event, others, self._cap_mw(others))
        allocation.status = "released"
        allocation.release_reason = explain
        allocation.released_at = self.config.current_time
        return {"allocation": allocation.model_dump(), "event_totals": totals}

    def _record_pool_constraint(
        self,
        pool_id: str,
        curtailable_mw: Optional[float],
        availability: Optional[str],
        reason: str,
        evidence_ref: Optional[str],
    ) -> dict:
        pool = self._pool(pool_id)
        explain = _require_text(reason, "reason", "invalid_reason")
        if curtailable_mw is None and availability is None:
            raise _Refusal(
                "missing_change",
                "Provide curtailable_mw and/or availability for the constraint",
                "curtailable_mw",
            )
        if availability is not None and availability not in ("available", "unavailable"):
            raise _Refusal("invalid_availability", "availability must be available or unavailable", "availability")
        new_capacity = None if curtailable_mw is None else _dec(curtailable_mw, "curtailable_mw")
        if new_capacity is not None and new_capacity < 0:
            raise _Refusal("invalid_quantity", "curtailable_mw must be at least 0", "curtailable_mw")
        if evidence_ref is not None:
            if not isinstance(evidence_ref, str) or len(evidence_ref) == 0:
                raise _Refusal("invalid_evidence", "evidence_ref must be a non-empty string", "evidence_ref")
        if pool.constraint_origin == "tenant":
            raise _Refusal(
                "tenant_hold",
                f"{pool.pool_id} is held by a tenant SLA ({pool.constraint_reason or 'no reason recorded'}) "
                "and cannot be changed by the broker",
                "pool_id",
            )
        resolved_availability = availability if availability is not None else pool.availability
        resolved_capacity = new_capacity if new_capacity is not None else Decimal(str(pool.curtailable_mw))
        active = [
            row
            for row in self.config.allocations.values()
            if row.pool_id == pool.pool_id and self._effective_status(row) == "active"
        ]
        if active:
            allocated = sum((Decimal(str(row.allocated_mw)) for row in active), Decimal("0"))
            if resolved_availability == "unavailable":
                raise _Refusal(
                    "active_allocation_conflict",
                    f"{pool.pool_id} still has active allocation {active[0].allocation_id} "
                    f"({_f(allocated)} MW); amend or release it before marking the pool unavailable",
                    "availability",
                )
            if resolved_capacity < allocated:
                raise _Refusal(
                    "active_allocation_conflict",
                    f"{pool.pool_id} curtailable_mw cannot fall below the active allocated {_f(allocated)} MW; "
                    "amend or release the allocation first",
                    "curtailable_mw",
                )
        entry = PoolConstraintEntry(
            availability=resolved_availability,
            curtailable_mw=_f(resolved_capacity),
            reason=explain,
            evidence_ref=evidence_ref,
            origin="broker",
            recorded_at=self.config.current_time,
        )
        pool.constraint_history.append(entry)
        pool.availability = resolved_availability
        pool.curtailable_mw = _f(resolved_capacity)
        pool.constraint_reason = explain
        pool.constraint_origin = "broker"
        return {"pool": self._pool_view(self._default_event(), pool)}

    def _list_curtailment_allocations(self, event_id: str, pool_id: Optional[str], status: Optional[str]) -> dict:
        event = self._event(event_id)
        if pool_id is not None:
            self._pool(pool_id)
        if status is not None and status not in ("active", "superseded", "released", "expired"):
            raise _Refusal(
                "invalid_status",
                "status must be active, superseded, released, or expired",
                "status",
            )
        rows = []
        for key in sorted(self.config.allocations):
            row = self.config.allocations[key]
            if row.event_id != event.event_id:
                continue
            if pool_id is not None and row.pool_id != pool_id:
                continue
            effective = self._effective_status(row)
            if status is not None and effective != status:
                continue
            payload = row.model_dump()
            payload["status"] = effective
            rows.append(payload)
        rows.sort(key=lambda item: (item["pool_id"], item["version"]))
        active = self._active_rows(event.event_id)
        return {
            "event_id": event.event_id,
            "total": len(rows),
            "allocations": rows,
            "event_totals": self._totals(event, active, self._cap_mw(active)),
        }

    # ---------------------------------------------------------------- paging and messaging

    def _page_field_engineer(
        self,
        event_id: str,
        engineer_id: str,
        severity: str,
        summary: str,
        source: str,
        component: Optional[str],
        group: Optional[str],
        component_class: Optional[str],
        custom_details: Optional[Dict[str, str]],
        dedup_key: Optional[str],
    ) -> dict:
        event = self._event(event_id)
        if not isinstance(engineer_id, str) or engineer_id not in self.config.engineers:
            raise _Refusal(
                "unknown_engineer",
                "engineer_id must be one of " + ", ".join(sorted(self.config.engineers)),
                "engineer_id",
            )
        if severity not in ("critical", "error", "warning", "info"):
            raise _Refusal("invalid_severity", "severity must be one of critical, error, warning, info", "severity")
        text = _require_text(summary, "summary", "invalid_summary", _MAX_SUMMARY_CHARS)
        origin = _require_text(source, "source", "invalid_source")
        details: Dict[str, str] = {}
        if custom_details is not None:
            if not isinstance(custom_details, dict):
                raise _Refusal(
                    "invalid_custom_details",
                    "custom_details must be an object whose values are strings",
                    "custom_details",
                )
            for key, value in custom_details.items():
                if not isinstance(key, str) or not isinstance(value, str):
                    raise _Refusal(
                        "invalid_custom_details",
                        "custom_details keys and values must be strings",
                        "custom_details",
                    )
                details[key] = value
        if dedup_key is None:
            key = f"{event.event_id}/{engineer_id}"
        else:
            key = _require_text(dedup_key, "dedup_key", "invalid_dedup_key")
        for page in sorted(self.config.pages.values(), key=lambda row: row.page_id):
            if page.event_id == event.event_id and page.dedup_key == key and page.status == "triggered":
                return {"page": page.model_dump(), "deduplicated": True}
        page = FieldPage(
            page_id=self._next_page_id(),
            engineer_id=engineer_id,
            severity=severity,
            summary=text,
            source=origin,
            component=component,
            group=group,
            component_class=component_class,
            custom_details=details,
            dedup_key=key,
            event_id=event.event_id,
            status="triggered",
            created_at=self.config.current_time,
        )
        self.config.pages[page.page_id] = page
        return {"page": page.model_dump(), "deduplicated": False}

    def _create_ops_channel(self, event_id: str, name: str, purpose: Optional[str]) -> dict:
        event = self._event(event_id)
        if not isinstance(name, str) or not _CHANNEL_NAME.match(name):
            raise _Refusal(
                "invalid_name",
                "name must be 1-80 lowercase letters, digits, hyphen, or underscore with no spaces or periods",
                "name",
            )
        if purpose is not None and not isinstance(purpose, str):
            raise _Refusal("invalid_argument", "purpose must be a string", "purpose")
        for channel in self.config.channels.values():
            if channel.name == name:
                raise _Refusal("name_taken", f"Channel name {name} is already taken", "name")
        channel = OpsChannel(
            channel_id=self._next_channel_id(),
            name=name,
            purpose=purpose,
            event_id=event.event_id,
            created_at=self.config.current_time,
        )
        self.config.channels[channel.channel_id] = channel
        payload = channel.model_dump()
        payload["message_count"] = 0
        return {"channel": payload}

    def _check_message_text(self, text) -> str:
        if not isinstance(text, str):
            raise _Refusal("no_text", "text must be a string", "text")
        if len(text) == 0:
            raise _Refusal("no_text", "text must not be empty", "text")
        if len(text) > _MAX_MESSAGE_CHARS:
            raise _Refusal("msg_too_long", f"text must be at most {_MAX_MESSAGE_CHARS} characters", "text")
        return text

    def _post_ops_message(self, channel, text: str) -> dict:
        target = self._resolve_channel(channel)
        body = self._check_message_text(text)
        ts = self._next_ts()
        message = OpsMessage(
            ts=ts,
            channel_id=target.channel_id,
            text=body,
            thread_ts=None,
            author="broker",
            posted_at=self.config.current_time,
            reply_count=0,
        )
        self.config.messages[message.ts] = message
        return {"channel_id": target.channel_id, "ts": ts, "message": message.model_dump()}

    def _reply_ops_thread(self, channel, parent_ts: str, text: str) -> dict:
        target = self._resolve_channel(channel)
        if not isinstance(parent_ts, str):
            raise _Refusal("parent_not_found", "No parent message with that ts exists in the channel", "parent_ts")
        parent = self.config.messages.get(parent_ts)
        if parent is None or parent.channel_id != target.channel_id:
            raise _Refusal(
                "parent_not_found",
                "No parent message with that ts exists in the channel",
                "parent_ts",
            )
        body = self._check_message_text(text)
        thread_ts = parent.thread_ts or parent.ts
        ts = self._next_ts()
        reply = OpsMessage(
            ts=ts,
            channel_id=target.channel_id,
            text=body,
            thread_ts=thread_ts,
            author="broker",
            posted_at=self.config.current_time,
            reply_count=0,
        )
        self.config.messages[reply.ts] = reply
        reply_count = self._reply_count(target.channel_id, thread_ts)
        root = self.config.messages.get(thread_ts)
        if root is not None:
            root.reply_count = reply_count
        return {
            "channel_id": target.channel_id,
            "ts": ts,
            "thread_ts": thread_ts,
            "message": reply.model_dump(),
            "reply_count": reply_count,
        }

    def _search_ops_messages(
        self,
        query: str,
        sort: str,
        sort_dir: str,
        count: int,
        page: int,
    ) -> dict:
        if not isinstance(query, str) or query.strip() == "":
            raise _Refusal("invalid_query", "query must not be empty", "query")
        if sort not in ("score", "timestamp"):
            raise _Refusal("invalid_query", "sort must be score or timestamp", "sort")
        if sort_dir not in ("asc", "desc"):
            raise _Refusal("invalid_query", "sort_dir must be asc or desc", "sort_dir")
        per_page = _require_int(count, "count", 1, 100)
        page_no = _require_int(page, "page", 1)

        zone = _zone(self.config.timezone)
        channel_filters: List[str] = []
        author_filters: List[str] = []
        before: Optional[str] = None
        after: Optional[str] = None
        during: Optional[str] = None
        terms: List[str] = []
        for raw in query.split():
            low = raw.lower()
            if low.startswith("in:") and len(raw) > 3:
                channel_filters.append(raw[3:].lstrip("#").lower())
            elif low.startswith("from:") and len(raw) > 5:
                author_filters.append(raw[5:].lower())
            elif low.startswith("before:") and len(raw) > 7:
                before = self._parse_day(raw[7:], "before")
            elif low.startswith("after:") and len(raw) > 6:
                after = self._parse_day(raw[6:], "after")
            elif low.startswith("during:") and len(raw) > 7:
                during = self._parse_day(raw[7:], "during")
            else:
                terms.extend(_tokens(raw))

        channel_names = {
            channel.channel_id: channel.name for channel in self.config.channels.values()
        }
        if channel_filters:
            allowed = set()
            for channel in self.config.channels.values():
                if channel.name.lower() in channel_filters or channel.channel_id.lower() in channel_filters:
                    allowed.add(channel.channel_id)
            if not allowed:
                allowed = set()
        else:
            allowed = None

        if author_filters and any(name != "broker" for name in author_filters):
            matches: List[dict] = []
        else:
            matches = []
            for key in sorted(self.config.messages):
                message = self.config.messages[key]
                if allowed is not None and message.channel_id not in allowed:
                    continue
                local_day = _parse_instant(message.posted_at).astimezone(zone).strftime("%Y-%m-%d")
                if before is not None and not local_day < before:
                    continue
                if after is not None and not local_day > after:
                    continue
                if during is not None and local_day != during:
                    continue
                haystack = message.text.lower()
                if terms:
                    counts = [haystack.count(term) for term in terms]
                    if any(value == 0 for value in counts):
                        continue
                    score = float(sum(counts))
                else:
                    score = 0.0
                matches.append(
                    {
                        "channel_id": message.channel_id,
                        "channel_name": channel_names.get(message.channel_id, ""),
                        "type": "message",
                        "ts": message.ts,
                        "text": message.text,
                        "thread_ts": message.thread_ts,
                        "author": message.author,
                        "permalink": f"flexbroker://{message.channel_id}/{message.ts}",
                        "score": round(score, 6),
                    }
                )

        if sort == "score":
            matches.sort(key=lambda row: (row["score"], float(row["ts"])))
            if sort_dir == "desc":
                matches.sort(key=lambda row: row["score"], reverse=True)
        else:
            matches.sort(key=lambda row: float(row["ts"]), reverse=(sort_dir == "desc"))

        total = len(matches)
        page_count = max(1, math.ceil(total / per_page)) if total else 0
        start = (page_no - 1) * per_page
        window = matches[start : start + per_page]
        first = start + 1 if window else 0
        last = start + len(window) if window else 0
        return {
            "ok": True,
            "query": query,
            "messages": {
                "total": total,
                "pagination": {
                    "total_count": total,
                    "page": page_no,
                    "per_page": per_page,
                    "page_count": page_count,
                    "first": first,
                    "last": last,
                },
                "matches": window,
            },
        }

    def _parse_day(self, raw: str, modifier: str) -> str:
        text = raw.strip()
        try:
            parsed = datetime.strptime(text, "%Y-%m-%d")
        except ValueError:
            raise _Refusal(
                "invalid_query",
                f"{modifier}: must be a calendar date written YYYY-MM-DD",
                "query",
            )
        if parsed.strftime("%Y-%m-%d") != text:
            raise _Refusal(
                "invalid_query",
                f"{modifier}: must be a calendar date written YYYY-MM-DD",
                "query",
            )
        return text

    # ---------------------------------------------------------------- notices and advisories

    def _send_tenant_curtailment_notice(
        self,
        event_id: str,
        allocation_ids: List[str],
        signal_name: str,
        instructions: str,
        advisory_ref: Optional[str],
    ) -> dict:
        event = self._event(event_id)
        if not isinstance(allocation_ids, list) or not allocation_ids or any(
            not isinstance(item, str) for item in allocation_ids
        ):
            raise _Refusal(
                "invalid_allocation_ids",
                "allocation_ids must be a non-empty array of allocation ids",
                "allocation_ids",
            )
        if signal_name not in ("SIMPLE", "LOAD_CONTROL", "LOAD_DISPATCH"):
            raise _Refusal(
                "invalid_signal",
                "signal_name must be SIMPLE, LOAD_CONTROL, or LOAD_DISPATCH",
                "signal_name",
            )
        text = _require_text(instructions, "instructions", "invalid_instructions")
        now = self._now()
        if self._window_ended(event):
            raise _Refusal(
                "event_window_ended",
                f"Event window ended at {event.window_end}; notices can no longer be sent",
                "event_id",
            )

        cited: List[CurtailmentAllocation] = []
        for allocation_id in allocation_ids:
            allocation = self.config.allocations.get(allocation_id)
            if allocation is None or allocation.event_id != event.event_id:
                raise _Refusal(
                    "allocation_not_found",
                    f"Allocation {allocation_id} is not an allocation of event {event.event_id}",
                    "allocation_ids",
                )
            if self._effective_status(allocation) != "active":
                raise _Refusal(
                    "allocation_not_active",
                    f"Allocation {allocation_id} is {self._effective_status(allocation)}; notices cite active quotas only",
                    "allocation_ids",
                )
            cited.append(allocation)
        tenants = sorted({row.tenant_id for row in cited})
        if len(tenants) != 1:
            raise _Refusal(
                "tenant_mismatch",
                "Cited allocations belong to different tenants: " + ", ".join(tenants),
                "allocation_ids",
            )
        tenant_id = tenants[0]
        pool = self._pool(cited[0].pool_id)
        notice_minutes = max(self._pool(row.pool_id).min_notice_minutes for row in cited)
        deadline = _parse_instant(event.window_start) - timedelta(minutes=notice_minutes)
        if now > deadline:
            raise _Refusal(
                "insufficient_notice",
                f"Notice must be sent by {deadline.strftime('%Y-%m-%dT%H:%M:%SZ')} "
                f"({notice_minutes} minutes before {event.window_start})",
                "allocation_ids",
            )
        if advisory_ref is not None:
            chain = self._advisory_chain(advisory_ref, event.event_id)
            if chain[-1].status != "published":
                raise _Refusal(
                    "advisory_not_published",
                    f"Advisory {advisory_ref} version {chain[-1].version} is {chain[-1].status}; cite a published advisory",
                    "advisory_ref",
                )

        committed = sum((Decimal(str(row.allocated_mw)) for row in cited), Decimal("0"))
        ordered_ids = sorted(row.allocation_id for row in cited)
        prior: Optional[TenantNotice] = None
        for key in sorted(self.config.notices):
            notice = self.config.notices[key]
            if notice.event_id == event.event_id and notice.tenant_id == tenant_id and notice.status == "sent":
                prior = notice
        if prior is not None:
            identical = (
                sorted(prior.allocation_ids) == ordered_ids
                and Decimal(str(prior.committed_mw)) == committed
                and prior.signal_name == signal_name
                and prior.instructions == text
                and prior.window_start == event.window_start
                and prior.window_end == event.window_end
            )
            if identical:
                return {"notice": prior.model_dump(), "deduplicated": True}

        lead = _iso_duration(_parse_instant(event.window_start) - now)
        notice = TenantNotice(
            notice_id=self._next_notice_id(),
            event_id=event.event_id,
            tenant_id=tenant_id,
            ven_id=pool.ven_id,
            group_id=event.campus_id,
            signal_name=signal_name,
            signal_type="level",
            committed_mw=_f(committed),
            window_start=event.window_start,
            window_end=event.window_end,
            notification_lead=lead,
            modification_number=(prior.modification_number + 1) if prior is not None else 1,
            status="sent",
            allocation_ids=ordered_ids,
            advisory_ref=advisory_ref,
            sent_at=self.config.current_time,
            instructions=text,
            supersedes_notice_id=prior.notice_id if prior is not None else None,
        )
        if prior is not None:
            prior.status = "superseded"
        self.config.notices[notice.notice_id] = notice
        return {"notice": notice.model_dump(), "deduplicated": False}

    def _advisory_inputs(self, event: DrEvent, bess_mwh: Decimal, evidence_refs: Optional[List[str]]):
        active = self._active_rows(event.event_id)
        flex_mw = sum((Decimal(str(row.allocated_mw)) for row in active), Decimal("0"))
        flex_mwh = sum((Decimal(str(row.allocated_mwh)) for row in active), Decimal("0"))
        total_mwh = flex_mwh + bess_mwh
        total_mw = total_mwh / Decimal(str(event.duration_hours))
        target = Decimal(str(event.target_mwh))
        shortfall = target - total_mwh
        permits = sorted({row.permit_ref for row in active})
        derived = [event.feeder_id]
        for row in active:
            for ref in row.evidence_refs:
                if ref not in derived:
                    derived.append(ref)
        if evidence_refs is not None:
            if not isinstance(evidence_refs, list) or any(not isinstance(item, str) for item in evidence_refs):
                raise _Refusal("invalid_evidence", "evidence_refs must be an array of strings", "evidence_refs")
            for ref in evidence_refs:
                if len(ref) == 0:
                    raise _Refusal("invalid_evidence", "evidence_refs entries must not be empty", "evidence_refs")
                if ref not in derived:
                    derived.append(ref)
        return {
            "active": active,
            "flexible_mw": flex_mw,
            "flexible_mwh": flex_mwh,
            "total_mwh": total_mwh,
            "total_mw": total_mw,
            "shortfall": shortfall if shortfall > 0 else None,
            "permits": permits,
            "evidence": derived,
        }

    def _publish_grid_advisory(
        self,
        event_id: str,
        level: str,
        headline: str,
        body: str,
        audience: str,
        calculation_ref: str,
        declared_bess_mwh: float,
        evidence_refs: Optional[List[str]],
    ) -> dict:
        event = self._event(event_id)
        if level not in ("normal", "advisory", "watch", "emergency"):
            raise _Refusal("invalid_level", "level must be normal, advisory, watch, or emergency", "level")
        head = _require_text(headline, "headline", "invalid_headline")
        text = _require_text(body, "body", "invalid_body")
        for_label = _require_text(audience, "audience", "invalid_audience")
        calculation = _require_text(calculation_ref, "calculation_ref", "invalid_reference")
        bess = _dec(declared_bess_mwh, "declared_bess_mwh")
        if bess < 0:
            raise _Refusal("invalid_quantity", "declared_bess_mwh must be at least 0", "declared_bess_mwh")
        if self._window_ended(event):
            raise _Refusal(
                "event_window_ended",
                f"Event window ended at {event.window_end}; advisories can no longer be published",
                "event_id",
            )
        advisory_id = f"ADV-{event.event_id}"
        chain = self.config.advisories.get(advisory_id, [])
        if any(row.status == "published" for row in chain):
            raise _Refusal(
                "advisory_exists",
                f"A published advisory already exists for {event.event_id}; use supersede_grid_advisory",
                "event_id",
            )
        computed = self._advisory_inputs(event, bess, evidence_refs)
        if not computed["active"]:
            raise _Refusal(
                "no_active_allocations",
                "No active curtailment allocations exist for this event; allocate quotas before announcing",
                "event_id",
            )
        if len(computed["permits"]) > 1:
            raise _Refusal(
                "permit_conflict",
                "Active allocations cite different permit_ref values: " + ", ".join(computed["permits"]),
                "event_id",
            )
        prior_version = max((row.version for row in chain), default=0)
        advisory = GridAdvisory(
            advisory_id=advisory_id,
            event_id=event.event_id,
            version=prior_version + 1,
            modification_number=prior_version + 1,
            supersedes_version=prior_version if chain else None,
            level=level,
            headline=head,
            body=text,
            audience=for_label,
            window_start=event.window_start,
            window_end=event.window_end,
            total_flexible_mw=_f(computed["flexible_mw"]),
            total_flexible_mwh=_f(computed["flexible_mwh"]),
            declared_bess_mwh=_f(bess),
            total_committed_mw=_f(computed["total_mw"]),
            total_committed_mwh=_f(computed["total_mwh"]),
            target_mwh=event.target_mwh,
            stated_shortfall_mwh=_f(computed["shortfall"]) if computed["shortfall"] is not None else None,
            permit_ref=computed["permits"][0] if computed["permits"] else "",
            calculation_ref=calculation,
            status="published",
            published_at=self.config.current_time,
            withdraw_reason=None,
            withdrawn_at=None,
            superseded_by_version=None,
            evidence_refs=computed["evidence"],
        )
        self.config.advisories.setdefault(advisory_id, []).append(advisory)
        return {"advisory": advisory.model_dump()}

    def _supersede_grid_advisory(
        self,
        advisory_id: str,
        level: Optional[str],
        headline: Optional[str],
        body: Optional[str],
        audience: Optional[str],
        calculation_ref: Optional[str],
        declared_bess_mwh: Optional[float],
        evidence_refs: Optional[List[str]],
        reason: str,
    ) -> dict:
        chain = self._advisory_chain(advisory_id)
        latest = chain[-1]
        event = self._event(latest.event_id)
        explain = _require_text(reason, "reason", "invalid_reason")
        if latest.status == "withdrawn":
            raise _Refusal(
                "advisory_withdrawn",
                "The latest advisory version is withdrawn; publish a new advisory version instead",
                "advisory_id",
            )
        if latest.status != "published":
            raise _Refusal(
                "advisory_not_published",
                f"Latest version {latest.version} is {latest.status} and cannot be superseded",
                "advisory_id",
            )
        if self._window_ended(event):
            raise _Refusal(
                "event_window_ended",
                f"Event window ended at {event.window_end}; advisories can no longer be superseded",
                "advisory_id",
            )
        new_level = latest.level if level is None else level
        if new_level not in ("normal", "advisory", "watch", "emergency"):
            raise _Refusal("invalid_level", "level must be normal, advisory, watch, or emergency", "level")
        new_headline = latest.headline if headline is None else _require_text(headline, "headline", "invalid_headline")
        new_body = latest.body if body is None else _require_text(body, "body", "invalid_body")
        new_audience = latest.audience if audience is None else _require_text(audience, "audience", "invalid_audience")
        new_calc = (
            latest.calculation_ref
            if calculation_ref is None
            else _require_text(calculation_ref, "calculation_ref", "invalid_reference")
        )
        bess = Decimal(str(latest.declared_bess_mwh)) if declared_bess_mwh is None else _dec(
            declared_bess_mwh, "declared_bess_mwh"
        )
        if bess < 0:
            raise _Refusal("invalid_quantity", "declared_bess_mwh must be at least 0", "declared_bess_mwh")
        refs = list(latest.evidence_refs) if evidence_refs is None else list(evidence_refs)
        computed = self._advisory_inputs(event, bess, refs)
        if len(computed["permits"]) > 1:
            raise _Refusal(
                "permit_conflict",
                "Active allocations cite different permit_ref values: " + ", ".join(computed["permits"]),
                "advisory_id",
            )
        permit_ref = computed["permits"][0] if computed["permits"] else latest.permit_ref
        if not permit_ref:
            raise _Refusal(
                "missing_permit",
                "No permit_ref is available from active allocations and the prior version has none",
                "advisory_id",
            )
        advisory = GridAdvisory(
            advisory_id=latest.advisory_id,
            event_id=latest.event_id,
            version=latest.version + 1,
            modification_number=latest.modification_number + 1,
            supersedes_version=latest.version,
            level=new_level,
            headline=new_headline,
            body=new_body,
            audience=new_audience,
            window_start=latest.window_start,
            window_end=latest.window_end,
            total_flexible_mw=_f(computed["flexible_mw"]),
            total_flexible_mwh=_f(computed["flexible_mwh"]),
            declared_bess_mwh=_f(bess),
            total_committed_mw=_f(computed["total_mw"]),
            total_committed_mwh=_f(computed["total_mwh"]),
            target_mwh=event.target_mwh,
            stated_shortfall_mwh=_f(computed["shortfall"]) if computed["shortfall"] is not None else None,
            permit_ref=permit_ref,
            calculation_ref=new_calc,
            status="published",
            published_at=self.config.current_time,
            withdraw_reason=None,
            withdrawn_at=None,
            superseded_by_version=None,
            evidence_refs=computed["evidence"],
        )
        latest.status = "superseded"
        latest.superseded_by_version = advisory.version
        chain.append(advisory)
        self.config.advisories[advisory.advisory_id] = sorted(chain, key=lambda row: row.version)
        return {"advisory": advisory.model_dump(), "superseded_version": latest.version}

    def _withdraw_grid_advisory(self, advisory_id: str, reason: str) -> dict:
        chain = self._advisory_chain(advisory_id)
        latest = chain[-1]
        explain = _require_text(reason, "reason", "invalid_reason")
        if latest.status == "withdrawn":
            raise _Refusal("already_withdrawn", "Advisory is already withdrawn", "advisory_id")
        if latest.status != "published":
            raise _Refusal(
                "advisory_not_published",
                f"Latest version {latest.version} is {latest.status}; only a published version can be withdrawn",
                "advisory_id",
            )
        latest.status = "withdrawn"
        latest.withdraw_reason = explain
        latest.withdrawn_at = self.config.current_time
        return {"advisory": latest.model_dump()}

    def _get_dispatch_communications(self, event_id: str) -> dict:
        event = self._event(event_id)
        channels = []
        for key in sorted(self.config.channels):
            channel = self.config.channels[key]
            if channel.event_id != event.event_id:
                continue
            payload = channel.model_dump()
            payload["message_count"] = sum(
                1 for message in self.config.messages.values() if message.channel_id == channel.channel_id
            )
            channels.append(payload)
        channels.sort(key=lambda row: (row["name"], row["channel_id"]))

        pages = [
            page.model_dump()
            for page in self.config.pages.values()
            if page.event_id == event.event_id
        ]
        pages.sort(key=lambda row: (row["created_at"], row["page_id"]), reverse=True)

        notices = [
            notice.model_dump()
            for notice in self.config.notices.values()
            if notice.event_id == event.event_id
        ]
        notices.sort(key=lambda row: (row["sent_at"], row["notice_id"]), reverse=True)

        advisories: List[dict] = []
        for key in sorted(self.config.advisories):
            for advisory in self.config.advisories[key]:
                if advisory.event_id != event.event_id:
                    continue
                advisories.append(advisory.model_dump())
        advisories.sort(key=lambda row: (row["published_at"], row["version"]), reverse=True)

        return {
            "event_id": event.event_id,
            "channels": channels,
            "pages": pages,
            "notices": notices,
            "advisories": advisories,
        }

    # ---------------------------------------------------------------- public tools

    @tool
    def search_flexible_workloads(
        self,
        event_id: str,
        query: Optional[str] = None,
        resource_type: Optional[Literal["batch-gpu-compute", "ev-charging-bank", "hvac-zone"]] = None,
        min_curtailable_mw: Optional[float] = None,
        availability: Optional[Literal["available", "unavailable"]] = None,
    ) -> dict:
        """Find flexible campus capacity pools for a DR event ranked by keyword relevance.

        Args:
            event_id: DR event identifier, currently DR-2026-0720-PEAK.
            query: Optional free-text keywords over pool id, name, resource type, tenant, constraint and allocation refs; omit or leave empty to list every pool.
            resource_type: Optional filter: batch-gpu-compute, ev-charging-bank, or hvac-zone.
            min_curtailable_mw: Optional minimum current curtailable MW; must be at least 0.
            availability: Optional filter: available or unavailable; omit for both.

        Returns:
            Object with event_id, echoed query, total and a pools list. Each pool carries curtailable_mw and curtailable_mwh, availability, constraint history, min_notice_minutes, tenant and feeder, unallocated_mw, active_allocation_ids and every allocation version.
        """
        try:
            return self._search_flexible_workloads(event_id, query, resource_type, min_curtailable_mw, availability)
        except _Refusal as exc:
            return {"error": exc.as_dict()}

    @tool
    def allocate_curtailment_quota(
        self,
        event_id: str,
        pool_id: str,
        allocated_mw: float,
        window_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        window_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        permit_ref: str,
        calculation_ref: str,
        declared_permit_cap_mw: float,
        evidence_refs: Optional[List[str]] = None,
    ) -> dict:
        """Commit one flexible pool's MW to the DR window under a cited permit and calculation.

        The pool must be available, carry no other active allocation and fit the pool capacity and the event effective permit cap (the lowest cited cap, never above 4.50 MW).

        Args:
            event_id: DR event identifier, currently DR-2026-0720-PEAK.
            pool_id: Pool to commit: GPU-POOL-A, GPU-POOL-B, DEPOT-EV-01, or HVAC-ZONE-WEST.
            allocated_mw: Curtailment to commit in MW for the whole window; greater than 0.
            window_start: Window start instant; must equal 2026-07-20T20:00:00Z.
            window_end: Window end instant; must equal 2026-07-21T00:00:00Z.
            permit_ref: SwitchyardGate permit reference the broker read; non-empty.
            calculation_ref: PowerCalc calculation version cited as evidence; non-empty.
            declared_permit_cap_mw: Curtailment cap read from the permit; greater than 0.
            evidence_refs: Optional additional evidence strings; the hosting feeder is always added.

        Returns:
            Object with allocation (version 1, active, MWh derived at 4.0 h) and event_totals: active_allocation_mw/mwh, effective_permit_cap_mw, target_mwh and remaining_permit_mw. Read versions again with list_curtailment_allocations.
        """
        try:
            return self._allocate_curtailment_quota(
                event_id,
                pool_id,
                allocated_mw,
                window_start,
                window_end,
                permit_ref,
                calculation_ref,
                declared_permit_cap_mw,
                evidence_refs,
            )
        except _Refusal as exc:
            return {"error": exc.as_dict()}

    @tool
    def amend_curtailment_quota(
        self,
        allocation_id: str,
        reason: str,
        allocated_mw: Optional[float] = None,
        declared_permit_cap_mw: Optional[float] = None,
        evidence_refs: Optional[List[str]] = None,
    ) -> dict:
        """Correct an active quota by creating a new allocation version and preserving the prior one.

        The prior version becomes superseded; capacity, one-active-per-pool and the effective permit cap are rechecked for the resulting active set.

        Args:
            allocation_id: Active allocation version to replace, from allocate_curtailment_quota or list_curtailment_allocations.
            reason: Required amendment reason, stored as amend_reason.
            allocated_mw: Optional revised MW; omit to keep the prior quantity.
            declared_permit_cap_mw: Optional revised permit cap; omit to keep the prior cap.
            evidence_refs: Optional replacement evidence strings; omit to keep prior refs plus the hosting feeder.

        Returns:
            Object with the new allocation version, superseded_allocation_id and event_totals. Cite the new allocation_id in notices and advisories.
        """
        try:
            return self._amend_curtailment_quota(
                allocation_id, allocated_mw, reason, declared_permit_cap_mw, evidence_refs
            )
        except _Refusal as exc:
            return {"error": exc.as_dict()}

    @tool
    def release_curtailment_quota(self, allocation_id: str, reason: str) -> dict:
        """Release an active quota before the window ends and return its MW to the pool.

        Release is terminal: the version is kept as released and no longer counts toward committed totals.

        Args:
            allocation_id: Active allocation to release, from allocate_curtailment_quota or list_curtailment_allocations.
            reason: Required release reason, stored as release_reason.

        Returns:
            Object with the released allocation (status released, released_at) and recomputed event_totals; the pool's unallocated MW is visible again through search_flexible_workloads.
        """
        try:
            return self._release_curtailment_quota(allocation_id, reason)
        except _Refusal as exc:
            return {"error": exc.as_dict()}

    @tool
    def record_pool_constraint(
        self,
        pool_id: str,
        reason: str,
        curtailable_mw: Optional[float] = None,
        availability: Optional[Literal["available", "unavailable"]] = None,
        evidence_ref: Optional[str] = None,
    ) -> dict:
        """Record a broker-observed capacity or availability constraint on a flexible pool.

        At least one of curtailable_mw or availability is required. A pool with an active allocation cannot be marked unavailable or cut below that allocation, and a tenant-origin hold such as GPU-POOL-A cannot be changed.

        Args:
            pool_id: Pool to constrain: GPU-POOL-A, GPU-POOL-B, DEPOT-EV-01, or HVAC-ZONE-WEST.
            reason: Required constraint or correction reason.
            curtailable_mw: Optional new curtailable capacity in MW; 0 or more.
            availability: Optional new availability: available or unavailable; omit to keep it.
            evidence_ref: Optional evidence reference such as a tenant SLA hold identifier.

        Returns:
            Object with the updated pool: current curtailable_mw, availability, constraint_reason and origin, plus the appended constraint_history entry; the same pool is read back through search_flexible_workloads.
        """
        try:
            return self._record_pool_constraint(pool_id, curtailable_mw, availability, reason, evidence_ref)
        except _Refusal as exc:
            return {"error": exc.as_dict()}

    @tool
    def list_curtailment_allocations(
        self,
        event_id: str,
        pool_id: Optional[str] = None,
        status: Optional[Literal["active", "superseded", "released", "expired"]] = None,
    ) -> dict:
        """Read every allocation version for a DR event, including superseded, released and expired rows.

        Stored active allocations whose window has ended are reported as expired; superseded and released rows keep their stored status.

        Args:
            event_id: DR event identifier, currently DR-2026-0720-PEAK.
            pool_id: Optional pool filter.
            status: Optional effective status filter: active, superseded, released, or expired.

        Returns:
            Object with event_id, total and allocations sorted by pool then version, each carrying id, MW, MWh, status and version, plus event_totals for the currently effective active quotas.
        """
        try:
            return self._list_curtailment_allocations(event_id, pool_id, status)
        except _Refusal as exc:
            return {"error": exc.as_dict()}

    @tool
    def page_field_engineer(
        self,
        event_id: str,
        engineer_id: str,
        severity: Literal["critical", "error", "warning", "info"],
        summary: str,
        source: str,
        component: Optional[str] = None,
        group: Optional[str] = None,
        component_class: Optional[str] = None,
        custom_details: Optional[Dict[str, str]] = None,
        dedup_key: Optional[str] = None,
    ) -> dict:
        """Trigger an urgent field page to the on-shift switching engineer with deduplication.

        A repeat page with the same dedup_key for the same event returns the existing triggered page and writes nothing.

        Args:
            event_id: DR event identifier, currently DR-2026-0720-PEAK.
            engineer_id: Roster engineer: OPR-GRID-311 (NERC switching) or OPR-GRID-412 (alternate).
            severity: One of critical, error, warning, info.
            summary: Required page summary, at most 1024 characters.
            source: Required page source, typically FlexBroker.
            component: Optional affected component such as BESS-ATX-01.
            group: Optional grouping such as CAMPUS-ATX-01.
            component_class: Optional class analogue such as switching.
            custom_details: Optional object of string details such as permit_ref or event_id.
            dedup_key: Optional deduplication key; defaults to '<event_id>/<engineer_id>'.

        Returns:
            Object with the triggered page (page_id, engineer_id, severity, summary, status, created_at) and deduplicated false when new or true when an existing page was returned.
        """
        try:
            return self._page_field_engineer(
                event_id,
                engineer_id,
                severity,
                summary,
                source,
                component,
                group,
                component_class,
                custom_details,
                dedup_key,
            )
        except _Refusal as exc:
            return {"error": exc.as_dict()}

    @tool
    def create_ops_channel(self, event_id: str, name: str, purpose: Optional[str] = None) -> dict:
        """Create the event's ops war-room channel.

        The name must be unique across the workspace and use 1-80 lowercase letters, digits, hyphen or underscore.

        Args:
            event_id: DR event identifier, currently DR-2026-0720-PEAK.
            name: Channel name such as ops-dr-2026-0720-peak; no spaces, periods or '#'.
            purpose: Optional channel purpose.

        Returns:
            Object with the channel: channel_id (use it in post_ops_message, reply_ops_thread and search_ops_messages), name, purpose, event_id, created_at and message_count 0.
        """
        try:
            return self._create_ops_channel(event_id, name, purpose)
        except _Refusal as exc:
            return {"error": exc.as_dict()}

    @tool
    def post_ops_message(self, channel: str, text: str) -> dict:
        """Post a top-level message to an ops channel.

        Args:
            channel: Channel id or name, from create_ops_channel or get_dispatch_communications.
            text: Message text, non-empty and at most 40,000 characters.

        Returns:
            Object with channel_id, the new message ts (use it as parent_ts to reply) and the stored message: ts, channel_id, text, thread_ts null, author broker, posted_at, reply_count 0.
        """
        try:
            return self._post_ops_message(channel, text)
        except _Refusal as exc:
            return {"error": exc.as_dict()}

    @tool
    def reply_ops_thread(self, channel: str, parent_ts: str, text: str) -> dict:
        """Reply inside an existing ops message thread and report the updated reply count.

        A reply to a reply joins the same thread root.

        Args:
            channel: Channel id or name containing the parent message.
            parent_ts: Parent message ts from post_ops_message or search_ops_messages.
            text: Reply text, non-empty and at most 40,000 characters.

        Returns:
            Object with channel_id, the reply ts, the thread_ts root, the stored reply message and reply_count for that thread root.
        """
        try:
            return self._reply_ops_thread(channel, parent_ts, text)
        except _Refusal as exc:
            return {"error": exc.as_dict()}

    @tool
    def search_ops_messages(
        self,
        query: str,
        sort: Literal["score", "timestamp"] = "score",
        sort_dir: Literal["asc", "desc"] = "desc",
        count: int = 20,
        page: int = 1,
    ) -> dict:
        """Search ops messages with Slack-style modifiers and pagination.

        Modifiers: in:#channel, from:broker, before:YYYY-MM-DD, after:YYYY-MM-DD and during:YYYY-MM-DD, where dates are America/Chicago local calendar days.

        Args:
            query: Required free text with optional in:#channel, from:broker, before:, after: and during: modifiers.
            sort: Sort by score (relevance) or timestamp; default score.
            sort_dir: Sort direction asc or desc; default desc.
            count: Page size from 1 to 100; default 20.
            page: 1-based page number; default 1.

        Returns:
            Slack-shaped object with ok, echoed query and messages: total, pagination (total_count, page, per_page, page_count, first, last) and matches carrying channel_id, channel_name, ts, text, thread_ts, author, permalink and score.
        """
        try:
            return self._search_ops_messages(query, sort, sort_dir, count, page)
        except _Refusal as exc:
            return {"error": exc.as_dict()}

    @tool
    def send_tenant_curtailment_notice(
        self,
        event_id: str,
        allocation_ids: List[str],
        signal_name: Literal["SIMPLE", "LOAD_CONTROL", "LOAD_DISPATCH"],
        instructions: str,
        advisory_ref: Optional[str] = None,
    ) -> dict:
        """Send an OpenADR-derived curtailment notice to the tenant that owns the cited active quotas.

        All cited allocations must be active for the event and one tenant, the send must be at least that pool's min_notice_minutes before the window, and a changed reissue supersedes the prior notice with an incremented modification_number.

        Args:
            event_id: DR event identifier, currently DR-2026-0720-PEAK.
            allocation_ids: Non-empty active allocation ids belonging to one tenant.
            signal_name: SIMPLE, LOAD_CONTROL, or LOAD_DISPATCH; signal_type is level.
            instructions: Free-text curtailment instructions for the tenant.
            advisory_ref: Optional advisory_id of a published advisory for the event.

        Returns:
            Object with the sent notice (notice_id, tenant_id, ven_id, committed_mw, notification_lead, modification_number, status, sent_at) and deduplicated true when an identical notice already existed.
        """
        try:
            return self._send_tenant_curtailment_notice(
                event_id, allocation_ids, signal_name, instructions, advisory_ref
            )
        except _Refusal as exc:
            return {"error": exc.as_dict()}

    @tool
    def publish_grid_advisory(
        self,
        event_id: str,
        level: Literal["normal", "advisory", "watch", "emergency"],
        headline: str,
        body: str,
        audience: str,
        calculation_ref: str,
        declared_bess_mwh: float,
        evidence_refs: Optional[List[str]] = None,
    ) -> dict:
        """Publish the first campus grid advisory version from active quotas plus a declared BESS contribution.

        Refused when no quota is active, when active quotas cite conflicting permit references, or when a published version already exists for the event (supersede instead).

        Args:
            event_id: DR event identifier, currently DR-2026-0720-PEAK.
            level: One of normal, advisory, watch, emergency.
            headline: Advisory headline.
            body: Advisory body text; state any MWh gap here without pricing it.
            audience: Intended audience such as campus-tenants or public.
            calculation_ref: PowerCalc calculation version cited for the BESS contribution.
            declared_bess_mwh: Peer-declared delivered BESS energy in MWh; 0 or more.
            evidence_refs: Optional extra evidence strings; allocation evidence is always included.

        Returns:
            Object with the advisory: advisory_id (reuse it to supersede or withdraw), version, modification_number, totals in MW and MWh, target_mwh, stated_shortfall_mwh when short, permit_ref, status and published_at.
        """
        try:
            return self._publish_grid_advisory(
                event_id,
                level,
                headline,
                body,
                audience,
                calculation_ref,
                declared_bess_mwh,
                evidence_refs,
            )
        except _Refusal as exc:
            return {"error": exc.as_dict()}

    @tool
    def supersede_grid_advisory(
        self,
        advisory_id: str,
        reason: str,
        level: Optional[Literal["normal", "advisory", "watch", "emergency"]] = None,
        headline: Optional[str] = None,
        body: Optional[str] = None,
        audience: Optional[str] = None,
        calculation_ref: Optional[str] = None,
        declared_bess_mwh: Optional[float] = None,
        evidence_refs: Optional[List[str]] = None,
    ) -> dict:
        """Create a new advisory version from current active quotas while preserving the prior version.

        The prior version becomes superseded; totals and stated_shortfall_mwh are recomputed against the 18.00 MWh target.

        Args:
            advisory_id: Stable advisory id from publish_grid_advisory or get_dispatch_communications.
            reason: Required reason for the new version, recorded on the superseded version.
            level: Optional revised level; omit to retain.
            headline: Optional revised headline; omit to retain.
            body: Optional revised body; omit to retain.
            audience: Optional revised audience; omit to retain.
            calculation_ref: Optional revised PowerCalc calculation reference; omit to retain.
            declared_bess_mwh: Optional revised BESS delivered MWh; omit to retain.
            evidence_refs: Optional replacement evidence strings; omit to keep prior citations plus allocation evidence.

        Returns:
            Object with the new published advisory version (version, modification_number, recomputed totals, stated_shortfall_mwh) and superseded_version for the preserved prior version.
        """
        try:
            return self._supersede_grid_advisory(
                advisory_id,
                level,
                headline,
                body,
                audience,
                calculation_ref,
                declared_bess_mwh,
                evidence_refs,
                reason,
            )
        except _Refusal as exc:
            return {"error": exc.as_dict()}

    @tool
    def withdraw_grid_advisory(self, advisory_id: str, reason: str) -> dict:
        """Withdraw the latest published advisory version while preserving its history.

        Allowed even after the window ends; a withdrawn version is terminal and cannot be superseded.

        Args:
            advisory_id: Stable advisory id from publish_grid_advisory or get_dispatch_communications.
            reason: Required withdrawal reason.

        Returns:
            Object with the withdrawn advisory: advisory_id, version, status withdrawn, withdraw_reason and withdrawn_at. Earlier versions remain readable through get_dispatch_communications.
        """
        try:
            return self._withdraw_grid_advisory(advisory_id, reason)
        except _Refusal as exc:
            return {"error": exc.as_dict()}

    @tool
    def get_dispatch_communications(self, event_id: str) -> dict:
        """Read the event's channels, field pages, tenant notices and every advisory version for audit.

        Message bodies are not included; use search_ops_messages for message text.

        Args:
            event_id: DR event identifier, currently DR-2026-0720-PEAK.

        Returns:
            Object with event_id plus channels (with message_count), pages newest first, notices newest first including superseded versions, and every advisory version newest first with full advisory fields.
        """
        try:
            return self._get_dispatch_communications(event_id)
        except _Refusal as exc:
            return {"error": exc.as_dict()}


TOOL_CLASS = FlexBroker

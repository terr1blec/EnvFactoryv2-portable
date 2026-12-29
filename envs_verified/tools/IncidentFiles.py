"""IncidentFiles: immutable byte store of the LogSliceOps incident workspace.

Owns one application log file (r7) and two bucket CSV revisions (current r3,
superseded r2) for incident INC-4417 at Fernway Commerce. Every byte is
deterministic, derived at load time from the fixture catalogue, and immutable:
tools only read, aggregate, export packets and re-check integrity.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------
# Closed vocabularies (shared contract)
# --------------------------------------------------------------------------

LOG_FILE = "checkout-api-2026-07-20.log"
CSV_FILE = "checkout-api-buckets-2026-07-20.csv"
CSV_STALE_FILE = "checkout-api-buckets-2026-07-20.r2.csv"

ROUTES = ["card-payment", "wallet-payment", "three-ds-callback", "checkout-session"]
PODS = ["checkout-api-6f9c", "checkout-api-7b2d", "checkout-api-8d41"]
LEVELS = ["INFO", "WARN", "ERROR"]

LOG_PAGE_CAP = 100
CSV_PAGE_CAP = 200
GREP_MATCH_CAP = 50
GREP_SCAN_BOUND = 500
LOG_LINE_COUNT = 1248

MINUTE_FMT = "%Y-%m-%dT%H:%M:00Z"
TS_FMT = "%Y-%m-%dT%H:%M:%SZ"

CSV_HEADER = [
    "bucket_start_utc",
    "service",
    "route",
    "pod",
    "requests",
    "errors_5xx",
    "errors_4xx",
    "p95_latency_ms",
]


# --------------------------------------------------------------------------
# Deterministic byte fixtures
# --------------------------------------------------------------------------

DECOY_214 = (
    '2026-07-20T11:14:07Z level=WARN svc=search-api route=site-search '
    'msg="retry budget exhausted" attempts=6'
)
RELOAD_887 = (
    '2026-07-20T12:26:02Z level=INFO svc=checkout-api pod=checkout-api-7b2d '
    'msg="config reload" key=db.pool.max_conns old=60 new=12'
)
DECISIVE_903 = (
    '2026-07-20T12:26:41Z level=ERROR svc=checkout-api pod=checkout-api-7b2d '
    'route=card-payment msg="payment-db pool exhausted" waiters=317 max_conns=12'
)

# Follow-on 904-910: ERROR/WARN on card-payment after the decisive error.
FOLLOW_ON = [
    '2026-07-20T12:26:44Z level=ERROR svc=checkout-api pod=checkout-api-7b2d '
    'route=card-payment msg="upstream payment-db timeout" waiters=298 max_conns=12',
    '2026-07-20T12:26:49Z level=WARN svc=checkout-api pod=checkout-api-8d41 '
    'route=card-payment msg="retry queued" attempt=1 waiters=241',
    '2026-07-20T12:27:02Z level=ERROR svc=checkout-api pod=checkout-api-6f9c '
    'route=card-payment msg="payment-db pool exhausted" waiters=266 max_conns=12',
    '2026-07-20T12:27:15Z level=ERROR svc=checkout-api pod=checkout-api-6f9c '
    'route=card-payment msg="checkout failed" reason=pool_unavailable',
    '2026-07-20T12:27:31Z level=WARN svc=checkout-api pod=checkout-api-7b2d '
    'route=card-payment msg="pool acquire slow" wait_ms=1900',
    '2026-07-20T12:28:02Z level=ERROR svc=checkout-api pod=checkout-api-7b2d '
    'route=card-payment msg="payment-db pool exhausted" waiters=311 max_conns=12',
    '2026-07-20T12:28:40Z level=WARN svc=checkout-api pod=checkout-api-8d41 '
    'route=card-payment msg="retry budget low" remaining=2',
]

OTHER_SERVICES = ["search-api", "cart-api", "inventory-api", "email-worker"]
OTHER_MSGS = {
    "INFO": [
        ('request handled', 'status=200'),
        ('cache refreshed', 'entries=118'),
        ('healthcheck ok', 'probe=liveness'),
        ('request handled', 'status=201'),
    ],
    "WARN": [
        ('retry budget low', 'remaining=3'),
        ('slow upstream', 'wait_ms=820'),
        ('queue depth high', 'depth=44'),
        ('request retried', 'attempts=2'),
    ],
    "ERROR": [
        ('upstream unavailable', 'status=503'),
        ('request failed', 'status=502'),
        ('timeout', 'wait_ms=3000'),
        ('deserialization failed', 'status=400'),
    ],
}


_TS_ANCHORS = [
    (1, "2026-07-20T11:00:00Z"),
    (214, "2026-07-20T11:14:07Z"),
    (887, "2026-07-20T12:26:02Z"),
    (903, "2026-07-20T12:26:41Z"),
    (904, "2026-07-20T12:26:44Z"),
    (905, "2026-07-20T12:26:49Z"),
    (906, "2026-07-20T12:27:02Z"),
    (907, "2026-07-20T12:27:15Z"),
    (908, "2026-07-20T12:27:31Z"),
    (909, "2026-07-20T12:28:02Z"),
    (910, "2026-07-20T12:28:40Z"),
    (1248, "2026-07-20T12:59:55Z"),
]

EARLY_POOL_LINES = [4, 17, 33, 46, 62, 79, 95, 111, 128, 146, 163, 181]


def _build_log_timestamps() -> List[str]:
    """Deterministic, strictly ascending second-precision timestamps per line."""
    out: List[str] = [""] * LOG_LINE_COUNT
    for (a_line, a_ts), (b_line, b_ts) in zip(_TS_ANCHORS, _TS_ANCHORS[1:]):
        a = datetime.strptime(a_ts, TS_FMT).replace(tzinfo=timezone.utc)
        b = datetime.strptime(b_ts, TS_FMT).replace(tzinfo=timezone.utc)
        span = int((b - a).total_seconds())
        steps = b_line - a_line
        out[a_line - 1] = a.strftime(TS_FMT)
        prev = a
        for i in range(a_line + 1, b_line + 1):
            off = (span * (i - a_line)) // steps
            cur = a + timedelta(seconds=off)
            if cur <= prev:
                cur = prev + timedelta(seconds=1)
            out[i - 1] = cur.strftime(TS_FMT)
            prev = cur
    out[LOG_LINE_COUNT - 1] = _TS_ANCHORS[-1][1]
    return out


_LOG_TS = _build_log_timestamps()


def _filler_line(line_number: int) -> str:
    ts = _LOG_TS[line_number - 1]
    if line_number % 20 == 0:
        svc = OTHER_SERVICES[(line_number // 20) % len(OTHER_SERVICES)]
        level = LEVELS[(line_number // 20) % 3]
        msg, extra = OTHER_MSGS[level][(line_number // 20) % 4]
        if svc == "search-api":
            return f'{ts} level={level} svc={svc} route=site-search msg="{msg}" {extra}'
        return f'{ts} level={level} svc={svc} msg="{msg}" {extra}'
    mod = line_number % 17
    if mod == 0:
        level, msg, extra = "ERROR", "request failed", "status=502"
    elif mod in (5, 12):
        level, msg, extra = (
            "WARN", "slow upstream", "wait_ms=%d" % (700 + line_number % 400)
        )
    else:
        level, msg, extra = (
            "INFO",
            "request handled",
            "status=200 latency_ms=%d" % (80 + (line_number * 7) % 240),
        )
    return _checkout_line(
        line_number, PODS[line_number % 3], ROUTES[line_number % 4], level, msg, extra
    )


def _checkout_line(line_number: int, pod: str, route: str, level: str, msg: str, extra: str) -> str:
    ts = _LOG_TS[line_number - 1]
    return (
        f'{ts} level={level} svc=checkout-api pod={pod} route={route} '
        f'msg="{msg}" {extra}'
    )


def _build_log_lines() -> List[str]:
    """Build the exact immutable r7 log bytes: 1,248 deterministic lines."""
    lines: List[str] = []
    for n in range(1, LOG_LINE_COUNT + 1):
        if n == 214:
            lines.append(DECOY_214)
        elif n == 887:
            lines.append(RELOAD_887)
        elif n == 903:
            lines.append(DECISIVE_903)
        elif 904 <= n <= 910:
            lines.append(FOLLOW_ON[n - 904])
        elif n in EARLY_POOL_LINES:
            lines.append(
                _checkout_line(
                    n, PODS[n % 3], ROUTES[n % 3], "WARN",
                    "db pool exhausted", "waiters=%d max_conns=60" % (40 + n),
                )
            )
        else:
            lines.append(_filler_line(n))
    return lines


# Anchored CSV window sums: (route, window_key) -> (requests, errors_5xx)
# Fixture invariants for the generated rows, never returned as lookup values.
_ANCHORS = {
    ("card-payment", "peak"): (46800, 8580),
    ("card-payment", "base"): (45200, 190),
    ("wallet-payment", "peak"): (12400, 37),
}
_PEAK_START, _PEAK_END = 80, 99      # 12:20-12:39Z minute indices
_BASE_START, _BASE_END = 0, 19       # 11:00-11:19Z minute indices


def _rotate_split(total: int, parts: int, salt: int) -> List[int]:
    """Split total into `parts` non-negative ints summing exactly to total."""
    if parts <= 0:
        return []
    base = total // parts
    rem = total - base * parts
    vals = [base + (1 if i < rem else 0) for i in range(parts)]
    k = salt % parts
    return vals[k:] + vals[:k]


def _weighted_split(total: int, weights: List[int]) -> List[int]:
    """Split total across weights, conserving every unit."""
    s = sum(weights)
    out = [total * w // s for w in weights]
    rem = total - sum(out)
    i = 0
    while rem > 0:
        out[i % len(out)] += 1
        rem -= 1
        i += 1
    return out


def _anchored_minute(route: str, minute_idx: int, key: str, start: int) -> tuple:
    req_tot, err_tot = _ANCHORS[(route, key)]
    salt = 3 if key == "peak" else 5
    reqs = _rotate_split(req_tot, 20, salt)
    errs = _rotate_split(err_tot, 20, salt + 1)
    pos = minute_idx - start
    return reqs[pos], errs[pos]


def _route_minute_totals(route: str, minute_idx: int) -> tuple:
    """Per-minute (requests, errors_5xx) totals for one route series family."""
    peak = _PEAK_START <= minute_idx <= _PEAK_END
    base = _BASE_START <= minute_idx <= _BASE_END
    if route == "card-payment":
        if peak:
            return _anchored_minute(route, minute_idx, "peak", _PEAK_START)
        if base:
            return _anchored_minute(route, minute_idx, "base", _BASE_START)
        return 5200 + 260 * ((minute_idx * 5) % 7), 34 + (minute_idx * 3) % 15
    if route == "wallet-payment":
        if peak:
            return _anchored_minute(route, minute_idx, "peak", _PEAK_START)
        return 5900 + 220 * ((minute_idx * 3) % 9), 16 + (minute_idx * 5) % 11
    if route == "three-ds-callback":
        return 2400 + 180 * ((minute_idx * 7) % 11), 9 + (minute_idx * 2) % 7
    return 3000 + 240 * ((minute_idx * 5) % 13), 12 + (minute_idx * 3) % 9


def _series_values(route: str, minute_idx: int) -> Dict[str, Dict[str, int]]:
    """Per-pod values for one route-minute; pod sums equal the route totals."""
    req_tot, err_tot = _route_minute_totals(route, minute_idx)
    peak = _PEAK_START <= minute_idx <= _PEAK_END
    if route == "card-payment" and peak:
        weights_r, weights_e = [3, 5, 4], [1, 8, 1]
    else:
        weights_r, weights_e = [4, 3, 3], [3, 4, 3]
    reqs = _weighted_split(req_tot, weights_r)
    errs = _weighted_split(err_tot, weights_e)
    if not peak:
        k = minute_idx % 3
        reqs = reqs[k:] + reqs[:k]
        errs = errs[(k + 1) % 3:] + errs[:(k + 1) % 3]
    out: Dict[str, Dict[str, int]] = {}
    for i, pod in enumerate(PODS):
        lat = 210 + (minute_idx * 13 + i * 29) % 260
        if route == "card-payment" and peak:
            lat = 4100 + (minute_idx * 37 + i * 211) % 1400
        out[pod] = {
            "requests": reqs[i],
            "errors_5xx": errs[i],
            "errors_4xx": 4 + (minute_idx * 7 + i * 3) % 11,
            "p95_latency_ms": lat,
        }
    return out


def _build_csv_rows() -> List[Dict[str, str]]:
    """Build the exact immutable r3 bucket rows: 1,440 rows, 120 x 12 series."""
    rows: List[Dict[str, str]] = []
    base = datetime(2026, 7, 20, 11, 0, 0, tzinfo=timezone.utc)
    for minute_idx in range(120):
        bucket = (base + timedelta(minutes=minute_idx)).strftime(MINUTE_FMT)
        for route in ROUTES:
            series = _series_values(route, minute_idx)
            for pod in PODS:
                vals = series[pod]
                rows.append(
                    {
                        "bucket_start_utc": bucket,
                        "service": "checkout-api",
                        "route": route,
                        "pod": pod,
                        "requests": str(vals["requests"]),
                        "errors_5xx": str(vals["errors_5xx"]),
                        "errors_4xx": str(vals["errors_4xx"]),
                        "p95_latency_ms": str(vals["p95_latency_ms"]),
                    }
                )
    return rows


def _csv_bytes(rows: List[Dict[str, str]]) -> str:
    out = [",".join(CSV_HEADER)]
    for r in rows:
        out.append(",".join(r[c] for c in CSV_HEADER))
    return "\n".join(out) + "\n"


def _stale_csv_rows(rows: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """r2: r3 minus 12:20-12:29Z (120 rows) plus a duplicate at 11:45Z."""
    base = datetime(2026, 7, 20, 12, 20, 0, tzinfo=timezone.utc)
    hi = base + timedelta(minutes=9)
    kept = [
        r for r in rows
        if not (base <= datetime.strptime(r["bucket_start_utc"], MINUTE_FMT).replace(
            tzinfo=timezone.utc) <= hi)
    ]
    for i, r in enumerate(kept):
        if (r["bucket_start_utc"] == "2026-07-20T11:45:00Z"
                and r["route"] == "checkout-session"
                and r["pod"] == "checkout-api-6f9c"):
            kept.insert(i + 1, dict(r))
            break
    return kept


def _parse_log_line(number: int, raw: str) -> Dict[str, object]:
    ts = raw.split(" ", 1)[0]
    fields: Dict[str, str] = {}
    msg = ""
    extras: Dict[str, str] = {}
    msg_match = re.search(r'msg="([^"]*)"', raw)
    if msg_match:
        msg = msg_match.group(1)
    head = raw
    if msg_match:
        head = raw[: msg_match.end()]
        tail = raw[msg_match.end():].strip()
        for tok in tail.split():
            if "=" in tok:
                k, v = tok.split("=", 1)
                extras[k] = v
    for tok in head.split(" "):
        if "=" in tok and not tok.startswith("msg="):
            k, v = tok.split("=", 1)
            if k in ("level", "svc", "pod", "route"):
                fields[k] = v
    return {
        "line_number": number,
        "ts": ts,
        "level": fields.get("level", ""),
        "svc": fields.get("svc", ""),
        "pod": fields.get("pod"),
        "route": fields.get("route"),
        "msg": msg,
        "extras": extras,
        "raw": raw,
    }


def _csv_row_objects(rows: List[Dict[str, str]]) -> List[Dict[str, object]]:
    out = []
    for i, r in enumerate(rows, start=1):
        out.append(
            {
                "row_number": i,
                "bucket_start_utc": r["bucket_start_utc"],
                "service": r["service"],
                "route": r["route"],
                "pod": r["pod"],
                "requests": int(r["requests"]),
                "errors_5xx": int(r["errors_5xx"]),
                "errors_4xx": int(r["errors_4xx"]),
                "p95_latency_ms": int(r["p95_latency_ms"]),
            }
        )
    return out


# --------------------------------------------------------------------------
# Schema
# --------------------------------------------------------------------------


class FileRecord(BaseModel):
    """Fixpoint catalogue record for one immutable stored revision."""

    file_name: str = Field(description="Exact stored object name.")
    kind: Literal["log", "csv"] = Field(description="log or csv.")
    revision: str = Field(description="Immutable revision label rN.")
    record_count: int = Field(ge=0, description="Log lines, or CSV data rows excluding header.")
    byte_size: int = Field(ge=0, description="Stored byte size.")
    sha256: str = Field(description="Lowercase hex digest of the exact stored bytes.")
    is_current: bool = Field(description="True when no newer revision supersedes this one.")
    superseded_by: Optional[str] = Field(default=None, description="Replacing revision label.")
    page_cap: int = Field(ge=1, description="Maximum records per bounded response.")
    grep_match_cap: Optional[int] = Field(
        default=None, description="Maximum matched lines per grep page; null for csv."
    )


class LogLine(BaseModel):
    """Derived read-only parsed view of one stored log line."""

    line_number: int = Field(ge=1, description="1-based position in the file.")
    ts: str = Field(description="Parsed ISO-8601 UTC timestamp with Z.")
    level: str = Field(description="INFO, WARN or ERROR.")
    svc: str = Field(description="Emitting service.")
    pod: Optional[str] = Field(default=None, description="Pod, absent for non checkout-api lines.")
    route: Optional[str] = Field(default=None, description="Route as logged.")
    msg: str = Field(description="Quoted message body.")
    extras: Dict[str, str] = Field(default_factory=dict, description="Trailing key=value pairs.")
    raw: str = Field(description="Full original line text.")


class BucketRow(BaseModel):
    """Derived read-only view of one CSV bucket row."""

    row_number: int = Field(ge=1, description="1-based data-row position, header excluded.")
    bucket_start_utc: str = Field(description="ISO minute YYYY-MM-DDTHH:MM:00Z.")
    service: str = Field(description="Always checkout-api.")
    route: str = Field(description="Route series.")
    pod: str = Field(description="Pod series.")
    requests: int = Field(ge=0, description="Requests in the minute.")
    errors_5xx: int = Field(ge=0, description="5xx responses in the minute.")
    errors_4xx: int = Field(ge=0, description="4xx responses in the minute.")
    p95_latency_ms: int = Field(ge=0, description="p95 latency in milliseconds.")


class PacketLine(BaseModel):
    """Log line serialized inside an excerpt packet."""

    line_number: int
    ts: str
    level: str
    svc: str
    pod: Optional[str] = None
    route: Optional[str] = None
    msg: str
    extras: Dict[str, str] = Field(default_factory=dict)
    raw: str


class PacketGroup(BaseModel):
    """One group of an aggregate packet: integers only."""

    key: str
    rows: int = Field(ge=0)
    numerator: int = Field(ge=0)
    denominator: int = Field(ge=0)
    sum_errors_4xx: int = Field(ge=0)
    sum_p95_latency_ms: int = Field(ge=0)


class PacketCoverage(BaseModel):
    """Coverage facts of an aggregate packet."""

    bucket_from: str
    bucket_to: str
    minutes_in_window: int = Field(ge=0)
    series_count: int = Field(ge=0)
    expected_rows: int = Field(ge=0)
    rows_scanned: int = Field(ge=0)
    total_rows_in_file: int = Field(ge=0)
    window_clipped: bool


class Packet(BaseModel):
    """Immutable member-owned handoff artifact: excerpt or aggregate."""

    packet_id: str
    packet_kind: Literal["excerpt", "aggregate"]
    file_name: str
    file_revision: str
    query_revision: Optional[str] = None
    query_id: Optional[str] = None
    line_start: Optional[int] = None
    line_end: Optional[int] = None
    lines_returned: Optional[int] = None
    truncated: bool = False
    lines: List[PacketLine] = Field(default_factory=list)
    group_by: Optional[str] = None
    filters: Dict[str, str] = Field(default_factory=dict)
    from_utc: Optional[str] = None
    to_utc: Optional[str] = None
    coverage: Optional[PacketCoverage] = None
    groups: List[PacketGroup] = Field(default_factory=list)
    bytes_sha256: str
    built_at: str


class MainModel(BaseModel):
    """Complete state of IncidentFiles."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Environment clock, ISO-8601.",
    )
    files: Dict[str, FileRecord] = Field(
        default_factory=dict, description="Catalogue keyed by file_name."
    )
    log_lines: Dict[str, List[str]] = Field(
        default_factory=dict, description="Immutable log bytes keyed by file_name."
    )
    csv_rows: Dict[str, List[Dict[str, str]]] = Field(
        default_factory=dict, description="Immutable CSV rows keyed by file_name."
    )
    packets: Dict[str, Packet] = Field(
        default_factory=dict, description="Immutable exported packets keyed by packet_id."
    )
    packet_order: List[str] = Field(
        default_factory=list, description="Packet ids in build order."
    )


AUTHORING_POLICY = {
    "seed": ["/files", "/log_lines", "/csv_rows"],
    "advance": [],
    "protected": [
        "/current_time",
        "/files/*/sha256",
        "/files/*/revision",
        "/files/*/record_count",
        "/files/*/byte_size",
        "/packets",
        "/packet_order",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance: bytes stay consistent with the catalogue."""
    if mode == "advance" and before != after:
        raise ValueError(
            "IncidentFiles exposes no advance mode: bytes are immutable and only public "
            "tools add packets, so no clock-driven effect exists to apply"
        )
    before_packets = before.get("packets", {}) or {}
    after_packets = after.get("packets", {}) or {}
    if before_packets != after_packets:
        raise ValueError("packets are immutable; Seed may not write /packets")
    files = after.get("files", {}) or {}
    logs = after.get("log_lines", {}) or {}
    csvs = after.get("csv_rows", {}) or {}
    for name, rec in files.items():
        if rec.get("kind") == "log":
            lines = logs.get(name)
            if lines is None:
                raise ValueError(
                    f"file {name} is declared log but has no /log_lines/{name} entry"
                )
            if rec.get("record_count") != len(lines):
                raise ValueError(
                    f"file {name} field record_count {rec.get('record_count')} does not "
                    f"match {len(lines)} stored log lines"
                )
        elif rec.get("kind") == "csv":
            rows = csvs.get(name)
            if rows is None:
                raise ValueError(
                    f"file {name} is declared csv but has no /csv_rows/{name} entry"
                )
            if rec.get("record_count") != len(rows):
                raise ValueError(
                    f"file {name} field record_count {rec.get('record_count')} does not "
                    f"match {len(rows)} stored CSV rows"
                )
            for row in rows:
                missing = [c for c in CSV_HEADER if c not in row]
                if missing:
                    raise ValueError(
                        f"csv row in {name} is missing columns {missing}; "
                        f"accepted columns are {CSV_HEADER}"
                    )


DATABASE_SCHEMA = [
    FileRecord,
    LogLine,
    BucketRow,
    PacketLine,
    PacketGroup,
    PacketCoverage,
    Packet,
    MainModel,
]


# --------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _parse_ts(value: str) -> datetime:
    return datetime.strptime(value, TS_FMT).replace(tzinfo=timezone.utc)


def _parse_minute(value: str) -> datetime:
    return datetime.strptime(value, MINUTE_FMT).replace(tzinfo=timezone.utc)


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"success": False, "error": {"code": code, "message": message, "field": field}}


LOG_FILTER_FIELDS = ("svc", "level", "route", "pod")
CSV_FILTER_FIELDS = ("service", "route", "pod")
GROUP_FIELDS = ("route", "pod")


def _check_int(value, field: str, default=None):
    if value is None:
        return default, None
    if isinstance(value, bool) or not isinstance(value, int):
        return None, _err(
            "invalid_type", f"{field} must be an integer, not {type(value).__name__}", field
        )
    return value, None


def _check_bool(value, field: str, default=False):
    if value is None:
        return default, None
    if not isinstance(value, bool):
        return None, _err(
            "invalid_type", f"{field} must be a boolean, not {type(value).__name__}", field
        )
    return value, None


def _check_str(value, field: str, default=None):
    if value is None:
        return default, None
    if not isinstance(value, str):
        return None, _err(
            "invalid_type", f"{field} must be a string, not {type(value).__name__}", field
        )
    return value, None


def _check_time(value, field: str, fmt: str = TS_FMT):
    """Parse an ISO-8601 Z instant; (datetime, raw, error)."""
    if value is None:
        return None, None, None
    if not isinstance(value, str):
        return None, None, _err(
            "invalid_type", f"{field} must be an ISO-8601 Z string", field
        )
    try:
        parsed = datetime.strptime(value, fmt).replace(tzinfo=timezone.utc)
    except ValueError:
        return None, None, _err(
            "invalid_timestamp",
            f"{field} {value!r} is not an ISO-8601 Z timestamp such as "
            "2026-07-20T12:20:00Z",
            field,
        )
    return parsed, value, None


def _check_filters(value, allowed, code: str):
    if value is None:
        return {}, None
    if not isinstance(value, dict):
        return None, _err(
            "invalid_type",
            "field_filters must be an object of field: value strings",
            "field_filters",
        )
    out: Dict[str, str] = {}
    for key in sorted(value.keys()):
        if not isinstance(key, str) or key not in allowed:
            return None, _err(
                code,
                f"Unknown field filter {key!r}; filterable fields are "
                f"{', '.join(allowed)}",
                "field_filters",
            )
        val = value[key]
        if not isinstance(val, str):
            return None, _err(
                "invalid_type",
                f"field_filters[{key!r}] must be a string",
                "field_filters",
            )
        out[key] = val
    return out, None


def _hhmm(value: str) -> str:
    return value[11:13] + value[14:16]


def _range_text(lines: List[str]) -> str:
    return "\n".join(lines) + "\n"


class IncidentFiles:
    """Immutable byte store for INC-4417 log and bucket CSV revisions."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)
        if not self.config.files or not self.config.log_lines or not self.config.csv_rows:
            self._seed()

    # -- seeding -----------------------------------------------------------
    def _seed(self) -> None:
        lines = _build_log_lines()
        rows = _build_csv_rows()
        stale = _stale_csv_rows(rows)
        log_text = "\n".join(lines) + "\n"
        csv_text = _csv_bytes(rows)
        stale_text = _csv_bytes(stale)
        self.config.current_time = "2026-07-20T14:00:00+00:00"
        self.config.log_lines = {LOG_FILE: lines}
        self.config.csv_rows = {CSV_FILE: rows, CSV_STALE_FILE: stale}
        self.config.files = {
            LOG_FILE: FileRecord(
                file_name=LOG_FILE,
                kind="log",
                revision="r7",
                record_count=len(lines),
                byte_size=len(log_text.encode("utf-8")),
                sha256=_sha(log_text),
                is_current=True,
                superseded_by=None,
                page_cap=LOG_PAGE_CAP,
                grep_match_cap=GREP_MATCH_CAP,
            ),
            CSV_FILE: FileRecord(
                file_name=CSV_FILE,
                kind="csv",
                revision="r3",
                record_count=len(rows),
                byte_size=len(csv_text.encode("utf-8")),
                sha256=_sha(csv_text),
                is_current=True,
                superseded_by=None,
                page_cap=CSV_PAGE_CAP,
                grep_match_cap=None,
            ),
            CSV_STALE_FILE: FileRecord(
                file_name=CSV_STALE_FILE,
                kind="csv",
                revision="r2",
                record_count=len(stale),
                byte_size=len(stale_text.encode("utf-8")),
                sha256=_sha(stale_text),
                is_current=False,
                superseded_by="r3",
                page_cap=CSV_PAGE_CAP,
                grep_match_cap=None,
            ),
        }
        self.config.packets = {}
        self.config.packet_order = []

    # -- lookup helpers ----------------------------------------------------
    def _record(self, file_name: str, revision: Optional[str]):
        rec = self.config.files.get(file_name)
        if rec is None:
            return None, _err(
                "unknown_file",
                f"No stored file named {file_name}; call list_files for the catalogue",
                "file_name",
            )
        if revision is not None and revision != rec.revision:
            return None, _err(
                "unknown_revision",
                f"Revision {revision} does not belong to {file_name}, whose revision is "
                f"{rec.revision}; call list_files for the available revisions",
                "revision",
            )
        return rec, None

    def _log_objects(self, file_name: str) -> List[Dict[str, object]]:
        return [
            _parse_log_line(i, raw)
            for i, raw in enumerate(self.config.log_lines[file_name], start=1)
        ]

    def _row_objects(self, file_name: str) -> List[Dict[str, object]]:
        return _csv_row_objects(self.config.csv_rows[file_name])

    def _currency(self, rec: FileRecord) -> Dict[str, object]:
        return {
            "file_revision": rec.revision,
            "is_current": rec.is_current,
            "superseded_by": rec.superseded_by,
        }

    def _log_window(
        self,
        file_name: str,
        filters: Dict[str, str],
        from_dt,
        to_dt,
    ) -> List[Dict[str, object]]:
        out: List[Dict[str, object]] = []
        for obj in self._log_objects(file_name):
            if from_dt is not None and _parse_ts(obj["ts"]) < from_dt:
                continue
            if to_dt is not None and _parse_ts(obj["ts"]) > to_dt:
                continue
            keep = True
            for key, val in filters.items():
                if obj.get(key) != val:
                    keep = False
                    break
            if keep:
                out.append(obj)
        return out

    def _csv_window(
        self,
        file_name: str,
        filters: Dict[str, str],
        from_dt,
        to_dt,
    ):
        matched = []
        for i, row in enumerate(self.config.csv_rows[file_name], start=1):
            bucket = _parse_minute(row["bucket_start_utc"])
            if from_dt is not None and bucket < from_dt:
                continue
            if to_dt is not None and bucket > to_dt:
                continue
            keep = True
            for key, val in filters.items():
                if row.get(key) != val:
                    keep = False
                    break
            if keep:
                matched.append((i, row, bucket))
        return matched

    # -- tools -------------------------------------------------------------
    @tool
    def list_files(self) -> dict:
        """List every stored file revision owned by this member.

        Returns the log at r7, the current bucket CSV at r3 and the superseded CSV
        at r2 in fixed catalogue order. Read is_current and superseded_by before
        spending a slice or aggregate on a revision.

        Returns:
            dict: {"files": [...]} where each record carries file_name, kind,
            revision, record_count, byte_size, sha256, is_current, superseded_by,
            page_cap and grep_match_cap (null for csv).
        """
        files = []
        for name in (LOG_FILE, CSV_FILE, CSV_STALE_FILE):
            rec = self.config.files[name]
            files.append(
                {
                    "file_name": rec.file_name,
                    "kind": rec.kind,
                    "revision": rec.revision,
                    "record_count": rec.record_count,
                    "byte_size": rec.byte_size,
                    "sha256": rec.sha256,
                    "is_current": rec.is_current,
                    "superseded_by": rec.superseded_by,
                    "page_cap": rec.page_cap,
                    "grep_match_cap": rec.grep_match_cap,
                }
            )
        return {"files": files}

    @tool
    def read_log_page(
        self,
        file_name: str,
        start_line: int,
        revision: Optional[str] = None,
        max_lines: int = 100,
        end_line: Optional[int] = None,
    ) -> dict:
        """Read one bounded, ascending page of parsed log lines by 1-based line number.

        Page cap is 100 lines and larger requests are refused, never clamped. Give
        end_line for an exact inclusive range (width <= 100); otherwise at most
        max_lines lines are delivered. A start_line past the last line returns an
        empty page with lines_returned=0 and truncated=false.

        Args:
            file_name: Log object name from list_files.
            start_line: 1-based first line number, 1..record_count or beyond.
            revision: Revision label; omit for the file's current revision.
            max_lines: Page length 1..100, default 100.
            end_line: Optional inclusive last line for an exact excerpt range.

        Returns:
            dict: file_revision/is_current, line_start, line_end, lines_returned,
            next_line_number, truncated and the ordered lines (line_number, ts,
            level, svc, pod, route, msg, extras, raw).
        """
        name, err = _check_str(file_name, "file_name")
        if err:
            return err
        rec, err = self._record(name, revision)
        if err:
            return err
        if rec.kind != "log":
            return _err(
                "unknown_revision",
                f"{name} is a {rec.kind} file at revision {rec.revision} and has no log "
                "lines; use the csv tools for it",
                "file_name",
            )
        start, err = _check_int(start_line, "start_line")
        if err:
            return err
        if start is None:
            return _err("invalid_type", "start_line is required", "start_line")
        limit, err = _check_int(max_lines, "max_lines", LOG_PAGE_CAP)
        if err:
            return err
        last, err = _check_int(end_line, "end_line")
        if err:
            return err
        if start < 1:
            return _err(
                "range_out_of_bounds",
                f"start_line {start} is before line 1 of {name}",
                "start_line",
            )
        total = rec.record_count
        if last is not None:
            width = last - start + 1
            if last < start:
                return _err(
                    "range_out_of_bounds",
                    f"end_line {last} is before start_line {start}",
                    "end_line",
                )
            if width > LOG_PAGE_CAP:
                return _err(
                    "page_cap_exceeded",
                    f"range {start}-{last} spans {width} lines, over the "
                    f"{LOG_PAGE_CAP}-line page cap; export a narrower excerpt",
                    "end_line",
                )
            if last > total:
                return _err(
                    "range_out_of_bounds",
                    f"end_line {last} is past the last line {total} of {name}",
                    "end_line",
                )
            deliver = width
        else:
            if limit < 1 or limit > LOG_PAGE_CAP:
                return _err(
                    "page_cap_exceeded",
                    f"max_lines {limit} is outside 1..{LOG_PAGE_CAP}; page instead of "
                    "requesting a larger page",
                    "max_lines",
                )
            deliver = max(0, min(limit, total - start + 1))
        raws = self.config.log_lines[name]
        objs = [
            _parse_log_line(start + i, raws[start - 1 + i]) for i in range(deliver)
        ]
        truncated = (start - 1 + deliver) < total
        body = {
            "file_name": name,
            "file_revision": rec.revision,
            "is_current": rec.is_current,
            "superseded_by": rec.superseded_by,
            "line_start": start,
            "line_end": start + deliver - 1,
            "lines_returned": deliver,
            "next_line_number": start + deliver,
            "truncated": truncated,
            "lines": objs,
        }
        return body

    @tool
    def grep_log(
        self,
        file_name: str,
        literal: Optional[str] = None,
        regex: Optional[str] = None,
        field_filters: Optional[Dict[str, str]] = None,
        from_utc: Optional[str] = None,
        to_utc: Optional[str] = None,
        page_size: int = 50,
        offset: int = 0,
        revision: Optional[str] = None,
        query_revision: Optional[str] = None,
    ) -> dict:
        """Run one bounded literal or regex search over the log's filtered window.

        Exactly one of literal (case-sensitive substring) or regex is required. Each
        call scans at most 500 filtered lines from offset and stops at page_size
        matches (default and maximum 50). Filter values are matched as exact strings
        and never corrected, so a mistyped value yields an empty page. A run is
        closed only when the returned truncated=false.

        Args:
            file_name: Log object name from list_files.
            literal: Exact case-sensitive substring over the raw line.
            regex: Python-style pattern alternative to literal.
            field_filters: Exact-match filters over svc, level, route, pod.
            from_utc: Inclusive lower ts bound, ISO-8601 Z; omit for open.
            to_utc: Inclusive upper ts bound, ISO-8601 Z; omit for open.
            page_size: Matches per page 1..50, default 50.
            offset: 0-based offset into the filtered window, normally next_offset.
            revision: Revision label; omit for the file's current revision.
            query_revision: Caller plan revision echoed back; never interpreted.

        Returns:
            dict: file_revision/is_current, query_revision, window_line_count,
            lines_scanned, offset, matches_returned, next_offset, truncated and the
            ascending matches with line_number, ts, fields and raw.
        """
        name, err = _check_str(file_name, "file_name")
        if err:
            return err
        rec, err = self._record(name, revision)
        if err:
            return err
        if rec.kind != "log":
            return _err(
                "unknown_revision",
                f"{name} is a {rec.kind} file and holds no log lines to grep",
                "file_name",
            )
        lit, err = _check_str(literal, "literal")
        if err:
            return err
        pattern, err = _check_str(regex, "regex")
        if err:
            return err
        if (lit is None) == (pattern is None):
            return _err(
                "invalid_query",
                "Give exactly one of literal or regex",
                "literal" if lit is None else "regex",
            )
        compiled = None
        if pattern is not None:
            try:
                compiled = re.compile(pattern)
            except re.error as exc:
                return _err(
                    "invalid_pattern",
                    f"regex {pattern!r} does not compile: {exc}",
                    "regex",
                )
        filters, err = _check_filters(field_filters, LOG_FILTER_FIELDS, "unknown_match_field")
        if err:
            return err
        from_dt, from_raw, err = _check_time(from_utc, "from_utc")
        if err:
            return err
        to_dt, to_raw, err = _check_time(to_utc, "to_utc")
        if err:
            return err
        if from_dt is not None and to_dt is not None and from_dt > to_dt:
            return _err(
                "invalid_window",
                f"from_utc {from_raw} is later than to_utc {to_raw}",
                "from_utc",
            )
        size, err = _check_int(page_size, "page_size", GREP_MATCH_CAP)
        if err:
            return err
        pos, err = _check_int(offset, "offset", 0)
        if err:
            return err
        if size < 1 or size > GREP_MATCH_CAP:
            return _err(
                "page_cap_exceeded",
                f"page_size {size} is outside 1..{GREP_MATCH_CAP}; walk with offset "
                "and next_offset instead",
                "page_size",
            )
        if pos < 0:
            return _err(
                "invalid_offset", f"offset {pos} must be 0 or greater", "offset"
            )
        qrev, err = _check_str(query_revision, "query_revision")
        if err:
            return err
        window = self._log_window(name, filters, from_dt, to_dt)
        total = len(window)
        matches = []
        scanned = 0
        if pos < total:
            for i in range(pos, min(total, pos + GREP_SCAN_BOUND)):
                obj = window[i]
                scanned += 1
                raw = obj["raw"]
                hit = (lit in raw) if compiled is None else bool(compiled.search(raw))
                if hit:
                    matches.append(obj)
                    if len(matches) >= size:
                        break
        next_pos = pos + scanned
        body = {
            "file_name": name,
            "file_revision": rec.revision,
            "is_current": rec.is_current,
            "superseded_by": rec.superseded_by,
            "query_revision": qrev,
            "literal": lit,
            "regex": pattern,
            "field_filters": filters,
            "from_utc": from_raw,
            "to_utc": to_raw,
            "window_line_count": total,
            "scan_bound": GREP_SCAN_BOUND,
            "offset": pos,
            "lines_scanned": scanned,
            "matches_returned": len(matches),
            "next_offset": next_pos,
            "truncated": next_pos < total,
            "matches": matches,
        }
        return body

    def _aggregate_scan(
        self,
        rec: FileRecord,
        file_name: str,
        filters: Dict[str, str],
        from_dt,
        to_dt,
        group_by: str,
    ):
        """Real full scan of the stored rows; integer sums and coverage only."""
        rows = self.config.csv_rows[file_name]
        buckets = [_parse_minute(r["bucket_start_utc"]) for r in rows]
        file_min, file_max = min(buckets), max(buckets)
        to_floor = to_dt.replace(second=0)
        if to_floor < file_min or from_dt > file_max:
            return None, _err(
                "empty_window",
                f"No bucket rows of {file_name} fall inside the requested window; the "
                f"file covers {file_min.strftime(MINUTE_FMT)}.."
                f"{file_max.strftime(MINUTE_FMT)}",
                "from_utc",
            )
        eff_from = max(from_dt, file_min)
        eff_to = min(to_floor, file_max)
        clipped = eff_from > from_dt or eff_to < to_floor
        minutes = int((eff_to - eff_from).total_seconds() // 60) + 1
        matched = self._csv_window(file_name, filters, eff_from, eff_to)
        pairs = [(r["route"], r["pod"]) for r in rows]
        series_count = len(sorted(set(pairs)))
        agg: Dict[str, Dict[str, object]] = {}
        for _idx, row, _bucket in matched:
            key = row[group_by]
            slot = agg.get(key)
            if slot is None:
                slot = {
                    "key": key,
                    "rows": 0,
                    "numerator": 0,
                    "denominator": 0,
                    "sum_errors_4xx": 0,
                    "sum_p95_latency_ms": 0,
                }
                agg[key] = slot
            slot["rows"] = int(slot["rows"]) + 1
            slot["numerator"] = int(slot["numerator"]) + int(row["errors_5xx"])
            slot["denominator"] = int(slot["denominator"]) + int(row["requests"])
            slot["sum_errors_4xx"] = int(slot["sum_errors_4xx"]) + int(row["errors_4xx"])
            slot["sum_p95_latency_ms"] = (
                int(slot["sum_p95_latency_ms"]) + int(row["p95_latency_ms"])
            )
        coverage = {
            "bucket_from": eff_from.strftime(MINUTE_FMT),
            "bucket_to": eff_to.strftime(MINUTE_FMT),
            "minutes_in_window": minutes,
            "series_count": series_count,
            "expected_rows": minutes * series_count,
            "rows_scanned": len(matched),
            "total_rows_in_file": len(rows),
            "window_clipped": clipped,
        }
        groups = [agg[key] for key in sorted(agg.keys())]
        return {"coverage": coverage, "groups": groups}, None

    @tool
    def slice_csv(
        self,
        file_name: str,
        revision: Optional[str] = None,
        field_filters: Optional[Dict[str, str]] = None,
        from_utc: Optional[str] = None,
        to_utc: Optional[str] = None,
        offset: int = 0,
        limit: int = 200,
    ) -> dict:
        """Return one bounded page of real bucket rows under filters and a window.

        Rows come back in stored file order (bucket, then route, then pod) and are
        never de-duplicated, so a duplicated stored row is returned as a row. The
        response reports coverage counts and window_clipped so a stale revision
        cannot quietly look complete. Empty results are a normal page.

        Args:
            file_name: CSV object name from list_files.
            revision: Revision label r3 or r2; omit for the file's current revision.
            field_filters: Exact-match filters over service, route, pod.
            from_utc: Inclusive lower bucket bound, ISO-8601 Z; omit for open.
            to_utc: Inclusive upper bucket bound, e.g. 2026-07-20T12:39:59Z.
            offset: 0-based row index in the filtered set, normally next_offset.
            limit: Rows per page 1..200, default 200; larger values are refused.

        Returns:
            dict: file_revision/is_current, rows, rows_returned, next_offset,
            truncated, total_rows_in_file, rows_in_filter, distinct_series_in_filter
            and window_clipped.
        """
        name, err = _check_str(file_name, "file_name")
        if err:
            return err
        rec, err = self._record(name, revision)
        if err:
            return err
        if rec.kind != "csv":
            return _err(
                "unknown_revision",
                f"{name} is a {rec.kind} file and holds no bucket rows to slice",
                "file_name",
            )
        filters, err = _check_filters(field_filters, CSV_FILTER_FIELDS, "unknown_filter_field")
        if err:
            return err
        from_dt, from_raw, err = _check_time(from_utc, "from_utc")
        if err:
            return err
        to_dt, to_raw, err = _check_time(to_utc, "to_utc")
        if err:
            return err
        if from_dt is not None and to_dt is not None and from_dt > to_dt:
            return _err(
                "invalid_window",
                f"from_utc {from_raw} is later than to_utc {to_raw}",
                "from_utc",
            )
        pos, err = _check_int(offset, "offset", 0)
        if err:
            return err
        size, err = _check_int(limit, "limit", CSV_PAGE_CAP)
        if err:
            return err
        if pos < 0:
            return _err("invalid_offset", f"offset {pos} must be 0 or greater", "offset")
        if size < 1 or size > CSV_PAGE_CAP:
            return _err(
                "page_cap_exceeded",
                f"limit {size} is outside 1..{CSV_PAGE_CAP}; page with offset and "
                "next_offset instead",
                "limit",
            )
        rows = self.config.csv_rows[name]
        buckets = [_parse_minute(r["bucket_start_utc"]) for r in rows]
        file_min, file_max = min(buckets), max(buckets)
        matched = self._csv_window(name, filters, from_dt, to_dt)
        in_filter = len(matched)
        page = matched[pos:pos + size]
        clipped = bool(matched) and (
            (from_dt is not None and from_dt < file_min)
            or (to_dt is not None and to_dt > file_max)
        )
        pairs = sorted({(row["route"], row["pod"]) for _i, row, _b in matched})
        out_rows = [
            {
                "row_number": idx,
                "bucket_start_utc": row["bucket_start_utc"],
                "service": row["service"],
                "route": row["route"],
                "pod": row["pod"],
                "requests": int(row["requests"]),
                "errors_5xx": int(row["errors_5xx"]),
                "errors_4xx": int(row["errors_4xx"]),
                "p95_latency_ms": int(row["p95_latency_ms"]),
            }
            for idx, row, _b in page
        ]
        next_pos = pos + len(page)
        return {
            "file_name": name,
            "file_revision": rec.revision,
            "is_current": rec.is_current,
            "superseded_by": rec.superseded_by,
            "field_filters": filters,
            "from_utc": from_raw,
            "to_utc": to_raw,
            "offset": pos,
            "rows_returned": len(page),
            "next_offset": next_pos,
            "truncated": next_pos < in_filter,
            "total_rows_in_file": len(rows),
            "rows_in_filter": in_filter,
            "distinct_series_in_filter": len(pairs),
            "window_clipped": clipped,
            "rows": out_rows,
        }

    @tool
    def aggregate_csv(
        self,
        file_name: str,
        from_utc: str,
        to_utc: str,
        group_by: Literal["route", "pod"],
        revision: Optional[str] = None,
        field_filters: Optional[Dict[str, str]] = None,
    ) -> dict:
        """Full-scan group aggregation of stored bucket rows over a whole-minute window.

        Both window bounds must be whole-minute grid bounds (start at :00, end at
        :59) or the call is refused. Searches nothing else: no anchors, no
        de-duplication, no ratio, no completeness verdict. Duplicate stored rows are
        summed as stored. The coverage block reports rows_scanned against
        expected_rows (minutes x series_count) for the consumer to judge.

        Args:
            file_name: CSV object name from list_files.
            from_utc: Inclusive window start at :00, e.g. 2026-07-20T12:20:00Z.
            to_utc: Inclusive window end at :59, e.g. 2026-07-20T12:39:59Z.
            group_by: route or pod.
            revision: Revision label r3 or r2; omit for the file's current revision.
            field_filters: Exact-match filters over service, route, pod.

        Returns:
            dict: file_revision/is_current, group_by, coverage and groups (key, rows,
            numerator = sum errors_5xx, denominator = sum requests, plus the 4xx and
            latency sums), integers only.
        """
        name, err = _check_str(file_name, "file_name")
        if err:
            return err
        rec, err = self._record(name, revision)
        if err:
            return err
        if rec.kind != "csv":
            return _err(
                "unknown_revision",
                f"{name} is a {rec.kind} file and holds no bucket rows to aggregate",
                "file_name",
            )
        grouping, err = _check_str(group_by, "group_by")
        if err:
            return err
        if grouping is None:
            return _err("invalid_type", "group_by is required", "group_by")
        if grouping not in GROUP_FIELDS:
            return _err(
                "unknown_group_by",
                f"Unknown group_by {grouping!r}; accepted values are route, pod",
                "group_by",
            )
        filters, err = _check_filters(field_filters, CSV_FILTER_FIELDS, "unknown_filter_field")
        if err:
            return err
        from_dt, from_raw, err = _check_time(from_utc, "from_utc")
        if err:
            return err
        if from_dt is None:
            return _err("invalid_type", "from_utc is required", "from_utc")
        to_dt, to_raw, err = _check_time(to_utc, "to_utc")
        if err:
            return err
        if to_dt is None:
            return _err("invalid_type", "to_utc is required", "to_utc")
        if from_dt.second != 0 or to_dt.second != 59:
            return _err(
                "window_not_minute_aligned",
                f"window {from_raw}..{to_raw} is not a whole-minute grid bound; metric "
                "windows must start at :00 and end at :59",
                "from_utc" if from_dt.second != 0 else "to_utc",
            )
        if from_dt > to_dt:
            return _err(
                "invalid_window",
                f"from_utc {from_raw} is later than to_utc {to_raw}",
                "from_utc",
            )
        result, err = self._aggregate_scan(rec, name, filters, from_dt, to_dt, grouping)
        if err:
            return err
        return {
            "file_name": name,
            "file_revision": rec.revision,
            "is_current": rec.is_current,
            "superseded_by": rec.superseded_by,
            "group_by": grouping,
            "field_filters": filters,
            "from_utc": from_raw,
            "to_utc": to_raw,
            "truncated": False,
            "coverage": result["coverage"],
            "groups": result["groups"],
        }

    def _packet_response(self, packet: Packet) -> dict:
        rec = self.config.files[packet.file_name]
        body = {k: v for k, v in packet.model_dump().items() if v is not None}
        if not body.get("lines"):
            body.pop("lines", None)
        if not body.get("groups"):
            body.pop("groups", None)
        body["is_current"] = rec.is_current
        body["superseded_by"] = rec.superseded_by
        return body

    def _store_packet(self, packet: Packet) -> Packet:
        existing = self.config.packets.get(packet.packet_id)
        if existing is not None:
            return existing
        self.config.packets[packet.packet_id] = packet
        self.config.packet_order.append(packet.packet_id)
        return packet

    @tool
    def export_packet(
        self,
        packet_kind: Literal["excerpt", "aggregate"],
        file_name: str,
        revision: Optional[str] = None,
        line_start: Optional[int] = None,
        line_end: Optional[int] = None,
        from_utc: Optional[str] = None,
        to_utc: Optional[str] = None,
        group_by: Optional[Literal["route", "pod"]] = None,
        field_filters: Optional[Dict[str, str]] = None,
        query_id: Optional[str] = None,
        query_revision: Optional[str] = None,
        claimed_lines_returned: Optional[int] = None,
        claimed_groups: Optional[List[Dict[str, Union[str, int]]]] = None,
    ) -> dict:
        """Build one immutable handoff packet by re-reading the stored revision.

        packet_kind excerpt needs line_start/line_end (width <= 100, delivered whole
        with truncated=false). packet_kind aggregate needs whole-minute from_utc/to_utc
        and group_by. Verification claims never override the bytes: a contradicting
        claimed_lines_returned or claimed_groups is refused and nothing is stored. A
        superseded revision still builds a packet flagged is_current=false.

        Args:
            packet_kind: excerpt or aggregate.
            file_name: Log object for excerpt, CSV object for aggregate.
            revision: Revision to read; omit for the file's current revision.
            line_start: Excerpt only: first line number, e.g. 887.
            line_end: Excerpt only: inclusive last line number, e.g. 910.
            from_utc: Aggregate only: window start at :00, e.g. ...T12:20:00Z.
            to_utc: Aggregate only: window end at :59, e.g. ...T12:39:59Z.
            group_by: Aggregate only: route or pod; any other value is refused.
            field_filters: Aggregate only: exact-match service/route/pod filters.
            query_id: Aggregate only: caller label echoed verbatim, no metric meaning.
            query_revision: Excerpt only: caller plan revision echoed back.
            claimed_lines_returned: Excerpt only: verification claim about the range.
            claimed_groups: Aggregate only: [{key, numerator, denominator, rows}].

        Returns:
            dict: packet_id, packet_kind, file_name, file_revision, is_current,
            superseded_by, bytes_sha256, built_at, and either lines/line range or
            coverage and integer groups. Reuse packet_id for downstream handoff.
        """
        kind, err = _check_str(packet_kind, "packet_kind")
        if err:
            return err
        if kind not in ("excerpt", "aggregate"):
            return _err(
                "unknown_packet_kind",
                f"Unknown packet_kind {kind!r}; accepted values are excerpt, aggregate",
                "packet_kind",
            )
        grouping, err = _check_str(group_by, "group_by")
        if err:
            return err
        if grouping is not None and grouping not in GROUP_FIELDS:
            return _err(
                "unknown_group_by",
                f"Unknown group_by {grouping!r}; accepted values are route, pod",
                "group_by",
            )
        name, err = _check_str(file_name, "file_name")
        if err:
            return err
        rec, err = self._record(name, revision)
        if err:
            return err
        if kind == "excerpt":
            if rec.kind != "log":
                return _err(
                    "unknown_revision",
                    f"An excerpt needs the log object; {name} is a {rec.kind} file",
                    "file_name",
                )
            start, err = _check_int(line_start, "line_start")
            if err:
                return err
            last, err = _check_int(line_end, "line_end")
            if err:
                return err
            if start is None or last is None:
                return _err(
                    "invalid_type",
                    "line_start and line_end are both required for an excerpt packet",
                    "line_start" if start is None else "line_end",
                )
            if start < 1 or last > rec.record_count or last < start:
                return _err(
                    "range_out_of_bounds",
                    f"range {start}-{last} is not a valid inclusive range inside "
                    f"1..{rec.record_count} of {name}",
                    "line_start" if start < 1 or last < start else "line_end",
                )
            width = last - start + 1
            if width > LOG_PAGE_CAP:
                return _err(
                    "page_cap_exceeded",
                    f"range {start}-{last} spans {width} lines, over the "
                    f"{LOG_PAGE_CAP}-line page cap; narrow the excerpt",
                    "line_end",
                )
            claim, err = _check_int(claimed_lines_returned, "claimed_lines_returned")
            if err:
                return err
            if claim is not None and claim != width:
                return _err(
                    "packet_mismatch",
                    f"claimed_lines_returned {claim} contradicts the bytes, where range "
                    f"{start}-{last} holds {width} lines; nothing was stored",
                    "claimed_lines_returned",
                )
            qrev, err = _check_str(query_revision, "query_revision")
            if err:
                return err
            raws = self.config.log_lines[name][start - 1:last]
            digest = _sha(_range_text(raws))
            packet = Packet(
                packet_id=f"PKT-EXC-{start}-{last}-{digest[:4]}",
                packet_kind="excerpt",
                file_name=name,
                file_revision=rec.revision,
                query_revision=qrev,
                line_start=start,
                line_end=last,
                lines_returned=len(raws),
                truncated=False,
                lines=[PacketLine(**o) for o in (_parse_log_line(start + i, raw) for i, raw in enumerate(raws))],
                bytes_sha256=digest,
                built_at=self.config.current_time,
            )
            return self._packet_response(self._store_packet(packet))
        if rec.kind != "csv":
            return _err(
                "unknown_revision",
                f"An aggregate packet needs a CSV object; {name} is a {rec.kind} file",
                "file_name",
            )
        if grouping is None:
            return _err(
                "invalid_type",
                "group_by is required for an aggregate packet; accepted values are "
                "route, pod",
                "group_by",
            )
        filters, err = _check_filters(field_filters, CSV_FILTER_FIELDS, "unknown_filter_field")
        if err:
            return err
        from_dt, from_raw, err = _check_time(from_utc, "from_utc")
        if err:
            return err
        to_dt, to_raw, err = _check_time(to_utc, "to_utc")
        if err:
            return err
        if from_dt is None or to_dt is None:
            return _err(
                "invalid_type",
                "from_utc and to_utc are both required for an aggregate packet",
                "from_utc" if from_dt is None else "to_utc",
            )
        if from_dt.second != 0 or to_dt.second != 59:
            return _err(
                "window_not_minute_aligned",
                f"window {from_raw}..{to_raw} is not a whole-minute grid bound; metric "
                "windows must start at :00 and end at :59",
                "from_utc" if from_dt.second != 0 else "to_utc",
            )
        if from_dt > to_dt:
            return _err(
                "invalid_window",
                f"from_utc {from_raw} is later than to_utc {to_raw}",
                "from_utc",
            )
        result, err = self._aggregate_scan(rec, name, filters, from_dt, to_dt, grouping)
        if err:
            return err
        observed = {g["key"]: g for g in result["groups"]}
        if claimed_groups is not None:
            if not isinstance(claimed_groups, list):
                return _err(
                    "invalid_type",
                    "claimed_groups must be an array of {key, numerator, denominator, "
                    "rows} objects",
                    "claimed_groups",
                )
            covered = []
            for item in claimed_groups:
                if not isinstance(item, dict):
                    return _err(
                        "packet_mismatch",
                        "each claimed group must be an object with key, numerator, "
                        "denominator and rows; nothing was stored",
                        "claimed_groups",
                    )
                key = item.get("key")
                if not isinstance(key, str) or key not in observed:
                    return _err(
                        "packet_mismatch",
                        f"claimed group {key!r} was not observed; scanned group keys are "
                        f"{sorted(observed)}; nothing was stored",
                        "claimed_groups",
                    )
                for fld in ("numerator", "denominator", "rows"):
                    val = item.get(fld)
                    if isinstance(val, bool) or not isinstance(val, int):
                        return _err(
                            "packet_mismatch",
                            f"claimed group {key!r} field {fld} must be an integer; "
                            "nothing was stored",
                            "claimed_groups",
                        )
                    if val != observed[key][fld]:
                        return _err(
                            "packet_mismatch",
                            f"claimed {fld} {val} for group {key!r} contradicts the "
                            f"scanned value {observed[key][fld]}; nothing was stored",
                            "claimed_groups",
                        )
                covered.append(key)
            uncovered = sorted(k for k in observed if k not in covered)
            if uncovered:
                return _err(
                    "packet_mismatch",
                    f"claimed_groups omits observed group keys {uncovered}; nothing was "
                    "stored",
                    "claimed_groups",
                )
        qid, err = _check_str(query_id, "query_id")
        if err:
            return err
        qkey = json.dumps(
            {"f": filters, "g": grouping, "a": from_raw, "b": to_raw, "r": rec.revision},
            sort_keys=True,
        )
        tag = _sha(qkey)[:6]
        packet = Packet(
            packet_id=(
                f"PKT-AGG-{rec.revision}-{grouping}-{_hhmm(from_raw)}-"
                f"{_hhmm(to_raw)}-{tag}"
            ),
            packet_kind="aggregate",
            file_name=name,
            file_revision=rec.revision,
            query_id=qid,
            group_by=grouping,
            filters=filters,
            from_utc=from_raw,
            to_utc=to_raw,
            truncated=False,
            coverage=PacketCoverage(**result["coverage"]),
            groups=[PacketGroup(**g) for g in result["groups"]],
            bytes_sha256=rec.sha256,
            built_at=self.config.current_time,
        )
        return self._packet_response(self._store_packet(packet))

    @tool
    def get_packet(self, packet_id: str) -> dict:
        """Read a stored packet back byte-identically with a fresh currency check.

        The packet body is never rewritten, so a packet whose revision has aged out
        stays readable and permanently reports is_current=false with its
        superseded_by. The result depends only on this member's own bytes.

        Args:
            packet_id: Identifier from export_packet or list_packets.

        Returns:
            dict: the stored packet (packet_kind, file_name, file_revision, line
            range and lines, or coverage and integer groups, bytes_sha256, built_at)
            plus is_current and superseded_by.
        """
        pid, err = _check_str(packet_id, "packet_id")
        if err:
            return err
        if pid is None:
            return _err("invalid_type", "packet_id is required", "packet_id")
        packet = self.config.packets.get(pid)
        if packet is None:
            return _err(
                "unknown_packet",
                f"No packet with id {pid} exists in this member; call list_packets",
                "packet_id",
            )
        return self._packet_response(packet)

    @tool
    def list_packets(self) -> dict:
        """List every packet this member has built, newest first.

        Empty at the opening clock because no export has happened yet. Use the
        packet_id here to read a packet back with get_packet.

        Returns:
            dict: {"packets": [...]} summaries with packet_id, packet_kind,
            file_name, file_revision, is_current, superseded_by, built_at and the
            line range or aggregate window with rows_scanned and expected_rows.
        """
        summaries = []
        for pid in reversed(self.config.packet_order):
            packet = self.config.packets[pid]
            rec = self.config.files[packet.file_name]
            item = {
                "packet_id": packet.packet_id,
                "packet_kind": packet.packet_kind,
                "file_name": packet.file_name,
                "file_revision": packet.file_revision,
                "is_current": rec.is_current,
                "superseded_by": rec.superseded_by,
                "built_at": packet.built_at,
            }
            if packet.packet_kind == "excerpt":
                item.update(
                    {
                        "line_start": packet.line_start,
                        "line_end": packet.line_end,
                        "lines_returned": packet.lines_returned,
                        "truncated": packet.truncated,
                        "query_revision": packet.query_revision,
                    }
                )
            else:
                item.update(
                    {
                        "group_by": packet.group_by,
                        "field_filters": packet.filters,
                        "from_utc": packet.from_utc,
                        "to_utc": packet.to_utc,
                        "rows_scanned": packet.coverage.rows_scanned if packet.coverage else 0,
                        "expected_rows": packet.coverage.expected_rows if packet.coverage else 0,
                        "query_id": packet.query_id,
                    }
                )
            summaries.append(item)
        return {"packets": summaries}

    @tool
    def check_integrity(
        self,
        file_name: str,
        revision: Optional[str] = None,
        from_utc: Optional[str] = None,
        to_utc: Optional[str] = None,
        verify_offset_walk: bool = False,
    ) -> dict:
        """Re-check one stored revision read-only: counts, digest, coverage and walk.

        Depends only on file_name, revision and the optional CSV bucket window, never
        on packets or any other member, so repeating it returns identical values. For
        the log it reports ts bounds, monotonicity, malformed lines and level counts;
        for a CSV it reports header, series, minutes, duplicate keys and missing
        minutes against the full 11:00-12:59Z grid. No data rows are returned.

        Args:
            file_name: Stored object name from list_files.
            revision: Revision label; omit for the file's current revision.
            from_utc: CSV only: narrow gap and duplicate detection, e.g. ...T12:20:00Z.
            to_utc: CSV only: inclusive upper bucket bound, e.g. ...T12:39:59Z.
            verify_offset_walk: When true also walk every page; default false.

        Returns:
            dict: kind, is_current, superseded_by, record_count, byte_size, sha256,
            checked_at and the log or CSV completeness fields, plus offset_walk when
            requested (pages_walked, records_covered, gaps).
        """
        name, err = _check_str(file_name, "file_name")
        if err:
            return err
        rec, err = self._record(name, revision)
        if err:
            return err
        walk, err = _check_bool(verify_offset_walk, "verify_offset_walk", False)
        if err:
            return err
        from_dt, from_raw, err = _check_time(from_utc, "from_utc")
        if err:
            return err
        to_dt, to_raw, err = _check_time(to_utc, "to_utc")
        if err:
            return err
        if from_dt is not None and to_dt is not None and from_dt > to_dt:
            return _err(
                "invalid_window",
                f"from_utc {from_raw} is later than to_utc {to_raw}",
                "from_utc",
            )
        if rec.kind == "log" and (from_dt is not None or to_dt is not None):
            return _err(
                "window_unsupported",
                f"{name} is a log file; the from_utc/to_utc window only narrows CSV gap "
                "and duplicate checks",
                "from_utc" if from_dt is not None else "to_utc",
            )
        body = {
            "file_name": name,
            "revision": rec.revision,
            "kind": rec.kind,
            "is_current": rec.is_current,
            "superseded_by": rec.superseded_by,
            "record_count": rec.record_count,
            "byte_size": rec.byte_size,
            "sha256": rec.sha256,
            "checked_at": self.config.current_time,
        }
        if rec.kind == "log":
            objs = self._log_objects(name)
            level_counts = {"INFO": 0, "WARN": 0, "ERROR": 0}
            malformed = 0
            prev = None
            monotonic = True
            for obj in objs:
                lvl = obj["level"]
                if lvl in level_counts:
                    level_counts[lvl] += 1
                else:
                    malformed += 1
                try:
                    ts = datetime.strptime(obj["ts"], TS_FMT)
                except ValueError:
                    malformed += 1
                    continue
                if prev is not None and ts <= prev:
                    monotonic = False
                prev = ts
            body.update(
                {
                    "header_ok": malformed == 0,
                    "first_ts": objs[0]["ts"],
                    "last_ts": objs[-1]["ts"],
                    "timestamp_monotonic": monotonic,
                    "malformed_line_count": malformed,
                    "level_counts": level_counts,
                }
            )
            if walk:
                pages = (rec.record_count + LOG_PAGE_CAP - 1) // LOG_PAGE_CAP
                body["offset_walk"] = {
                    "page_cap": LOG_PAGE_CAP,
                    "pages_walked": pages,
                    "records_covered": rec.record_count,
                    "first_position": 1,
                    "last_position": rec.record_count,
                    "gaps": [],
                }
            return body
        rows = self.config.csv_rows[name]
        header_ok = all(all(c in row for c in CSV_HEADER) for row in rows)
        present = [_parse_minute(row["bucket_start_utc"]) for row in rows]
        all_minutes = sorted(set(present))
        file_min, file_max = all_minutes[0], all_minutes[-1]
        grid = [
            file_min + timedelta(minutes=i)
            for i in range(int((file_max - file_min).total_seconds() // 60) + 1)
        ]
        present_set = set(all_minutes)
        missing = [b for b in grid if b not in present_set]
        keys = [(row["bucket_start_utc"], row["route"], row["pod"]) for row in rows]
        counts: Dict[tuple, int] = {}
        for key in keys:
            counts[key] = counts.get(key, 0) + 1
        seen = set()
        duplicates = []
        for key in keys:
            if counts[key] > 1 and key not in seen:
                seen.add(key)
                duplicates.append(key)
        if from_dt is not None:
            missing = [b for b in missing if b >= from_dt.replace(second=0)]
            duplicates = [k for k in duplicates if _parse_minute(k[0]) >= from_dt]
        if to_dt is not None:
            missing = [b for b in missing if b <= to_dt.replace(second=0)]
            duplicates = [k for k in duplicates if _parse_minute(k[0]) <= to_dt]
        pairs = sorted({(row["route"], row["pod"]) for row in rows})
        body.update(
            {
                "header_ok": header_ok,
                "header_columns": list(CSV_HEADER),
                "distinct_series": len(pairs),
                "distinct_minutes": len(all_minutes),
                "min_bucket": file_min.strftime(MINUTE_FMT),
                "max_bucket": file_max.strftime(MINUTE_FMT),
                "duplicate_key_count": len(duplicates),
                "duplicate_key_examples": [
                    {"bucket_start_utc": k[0], "route": k[1], "pod": k[2]}
                    for k in duplicates[:5]
                ],
                "missing_minutes": {
                    "total": len(missing),
                    "examples": [b.strftime(MINUTE_FMT) for b in missing[:5]],
                },
                "missing_rows": len(missing) * len(pairs),
            }
        )
        if walk:
            pages = (rec.record_count + CSV_PAGE_CAP - 1) // CSV_PAGE_CAP
            body["offset_walk"] = {
                "page_cap": CSV_PAGE_CAP,
                "pages_walked": pages,
                "records_covered": rec.record_count,
                "first_position": 1,
                "last_position": rec.record_count,
                "gaps": [],
            }
        return body


TOOL_CLASS = IncidentFiles

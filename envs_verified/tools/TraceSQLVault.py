"""TraceSQLVault - read-only observability evidence vault for INC-K8S-4092.

One signed-in Observability Engineer at Northstar Cloud Platform reads a fixed,
immutable snapshot of the 08:40-09:00 MDT (2026-08-18T14:40:00Z-<15:00:00Z)
incident window for checkout-gateway v2.14.0 on PROD-US-CENTRAL-K8S / checkout-prod.

Every tool is read-only: nothing here creates, updates or deletes evidence, edits
code, changes cluster state, or grants permission.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Fixed case constants (shared KubeChronicle facts)
# --------------------------------------------------------------------------- #

_INCIDENT_ID = "INC-K8S-4092"
_CLUSTER = "PROD-US-CENTRAL-K8S"
_NAMESPACE = "checkout-prod"
_SERVICE = "checkout-gateway"

_WINDOW_START_ISO = "2026-08-18T14:40:00.000Z"
_SNAPSHOT_END_ISO = "2026-08-18T15:00:00.000Z"
# The fixed snapshot clock, rendered in the same UTC ISO-8601 millisecond TEXT form as
# every timestamp column so boundary comparisons sort identically to the seeded rows.
_NOW_ISO = "2026-08-18T15:00:00.000Z"
_NOW_INSTANT = datetime(2026, 8, 18, 15, 0, 0, tzinfo=timezone.utc)

_WINDOW_BASE = datetime(2026, 8, 18, 14, 40, 0, tzinfo=timezone.utc)

_SQL_MAX_CHARS = 4000
_SQL_MAX_ROWS = 500
_SQL_DEFAULT_ROWS = 100

_PAGE_DEFAULT = 25
_PAGE_MAX = 100

_ALLOWED_TABLES = ("spans", "http_errors", "storage_metrics")

_TABLE_ORDER: Dict[str, Tuple[str, ...]] = {
    "spans": ("trace_id", "span_id"),
    "http_errors": ("window_start", "service_version", "route", "status_code"),
    "storage_metrics": ("metric_time", "pvc_name"),
}

# name, sqlite type, nullable, documentation note
_TABLE_COLUMNS: Dict[str, List[Tuple[str, str, bool, str]]] = {
    "spans": [
        ("trace_id", "TEXT", False, "W3C trace-id: 32 lowercase hex characters, one per distributed request."),
        ("span_id", "TEXT", False, "16 lowercase hex characters, unique inside its trace_id."),
        ("parent_span_id", "TEXT", True, "Enclosing span of the same trace_id, NULL for the trace root."),
        ("name", "TEXT", False, "Operation name, e.g. 'POST /api/v1/checkout/confirm' or 'wal_write'."),
        ("kind", "TEXT", False, "OpenTelemetry SpanKind: INTERNAL, SERVER, CLIENT, PRODUCER, CONSUMER."),
        ("service_name", "TEXT", False, "service.name, e.g. checkout-gateway."),
        ("service_version", "TEXT", False, "service.version: v2.14.0 (canary) or v2.13.4 (last-known-good)."),
        ("start_time", "TEXT", False, "UTC ISO-8601 with milliseconds and trailing Z; lexicographic order is chronological."),
        ("end_time", "TEXT", False, "UTC ISO-8601 millisecond end, never earlier than start_time."),
        ("duration_ms", "REAL", False, "Non-negative milliseconds between start_time and end_time."),
        ("status_code", "TEXT", False, "OpenTelemetry Status.code: UNSET, ERROR, OK."),
        ("status_message", "TEXT", False, "Status.message; empty string when the exporter recorded no message."),
        ("attributes", "TEXT", False, "Span attributes as JSON-encoded TEXT; filter with LIKE or json_extract."),
    ],
    "http_errors": [
        ("window_start", "TEXT", False, "Inclusive UTC start of the 60-second bucket; the incident window starts 2026-08-18T14:40:00.000Z."),
        ("window_end", "TEXT", False, "Exclusive UTC end of the bucket, always window_start + 60 s."),
        ("service_name", "TEXT", False, "Service the bucket aggregates."),
        ("service_version", "TEXT", False, "Deployment version observed in the bucket; only v2.14.0 has incident buckets."),
        ("route", "TEXT", False, "HTTP route template, e.g. /api/v1/checkout/confirm."),
        ("method", "TEXT", False, "HTTP method of the route."),
        ("status_code", "INTEGER", False, "HTTP response status of the row: 500 or 503."),
        ("error_count", "INTEGER", False, "Requests in the bucket that returned this status_code; safe to SUM."),
        ("request_count", "INTEGER", False, "DENORMALIZED: identical on both status rows of one bucket; de-duplicate per window_start instead of summing across rows."),
        ("error_rate_pct", "REAL", False, "100 * error_count / request_count rounded to 2 decimals, per status row."),
        ("p99_latency_ms", "REAL", False, "DENORMALIZED bucket p99 in milliseconds, repeated on both status rows."),
    ],
    "storage_metrics": [
        ("metric_time", "TEXT", False, "UTC ISO-8601 millisecond timestamp of the sample."),
        ("cluster", "TEXT", False, "Cluster identifier, PROD-US-CENTRAL-K8S."),
        ("namespace", "TEXT", False, "Kubernetes namespace, checkout-prod."),
        ("pvc_name", "TEXT", False, "PersistentVolumeClaim name, e.g. pvc-ledger-wal-01."),
        ("capacity_gib", "REAL", False, "Provisioned quota in gibibytes."),
        ("used_gib", "REAL", False, "Used storage in gibibytes at metric_time."),
        ("utilization_pct", "REAL", False, "100 * used_gib / capacity_gib rounded to 1 decimal."),
        ("db_system", "TEXT", True, "Marker that the volume hosts the ledger SQLite database and its WAL; NULL otherwise."),
    ],
}

_FORBIDDEN_KEYWORDS = (
    "insert", "update", "delete", "drop", "create", "alter", "attach", "detach",
    "pragma", "vacuum", "reindex", "analyze", "begin", "commit", "rollback",
    "savepoint", "release", "load_extension", "writefile", "readfile",
)


# --------------------------------------------------------------------------- #
# Small deterministic helpers
# --------------------------------------------------------------------------- #

def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    payload: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _ts(offset_ms: int) -> str:
    """UTC ISO-8601 millisecond timestamp, offset_ms after 2026-08-18T14:40:00Z."""
    moment = _WINDOW_BASE + timedelta(milliseconds=offset_ms)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def _rounded(value: Decimal, places: str) -> float:
    return float(value.quantize(Decimal(places), rounding=ROUND_HALF_UP))


def _sha256_lines(lines: "List[CachedStreamLine]") -> str:
    payload = json.dumps(
        [[line.line_no, line.ts, line.severity, line.message] for line in lines],
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _split_sql(sql: str) -> List[Tuple[str, str]]:
    """Split SQL into ('code'|'string'|'ident'|'comment', text) segments."""
    segments: List[Tuple[str, str]] = []
    buffer: List[str] = []
    index = 0
    length = len(sql)
    while index < length:
        char = sql[index]
        if char in ("'", '"', "`"):
            if buffer:
                segments.append(("code", "".join(buffer)))
                buffer = []
            quote = char
            cursor = index + 1
            body: List[str] = []
            while cursor < length:
                if sql[cursor] == quote:
                    if cursor + 1 < length and sql[cursor + 1] == quote:
                        body.append(quote)
                        cursor += 2
                        continue
                    break
                body.append(sql[cursor])
                cursor += 1
            segments.append(("string" if quote == "'" else "ident", "".join(body)))
            index = cursor + 1
            continue
        if char == "[":
            if buffer:
                segments.append(("code", "".join(buffer)))
                buffer = []
            cursor = sql.find("]", index + 1)
            if cursor == -1:
                cursor = length
            segments.append(("ident", sql[index + 1:cursor]))
            index = cursor + 1
            continue
        if char == "-" and index + 1 < length and sql[index + 1] == "-":
            if buffer:
                segments.append(("code", "".join(buffer)))
                buffer = []
            cursor = sql.find("\n", index)
            if cursor == -1:
                cursor = length
            segments.append(("comment", sql[index:cursor]))
            index = cursor
            continue
        if char == "/" and index + 1 < length and sql[index + 1] == "*":
            if buffer:
                segments.append(("code", "".join(buffer)))
                buffer = []
            cursor = sql.find("*/", index + 2)
            cursor = length if cursor == -1 else cursor + 2
            segments.append(("comment", sql[index:cursor]))
            index = cursor
            continue
        buffer.append(char)
        index += 1
    if buffer:
        segments.append(("code", "".join(buffer)))
    return segments


def _apply_fixed_clock(segments: List[Tuple[str, str]]) -> str:
    parts: List[str] = []
    for kind, text in segments:
        if kind == "code":
            text = re.sub(r"\bCURRENT_TIMESTAMP\b", "'" + _NOW_ISO + "'", text, flags=re.IGNORECASE)
            text = re.sub(r"\bCURRENT_DATE\b", "'2026-08-18'", text, flags=re.IGNORECASE)
            text = re.sub(r"\bCURRENT_TIME\b", "'15:00:00'", text, flags=re.IGNORECASE)
            parts.append(text)
        elif kind == "string":
            parts.append("'" + text.replace("'", "''") + "'")
        elif kind == "ident":
            parts.append('"' + text.replace('"', '""') + '"')
        else:
            parts.append(" ")
    return "".join(parts)


def _validate_sql(code: str, literals: List[str]) -> Tuple[Optional[dict], List[str]]:
    """Return (refusal, referenced_tables)."""
    stripped = code.strip()
    if not stripped:
        return _err(
            "SQL_NOT_READ_ONLY",
            "Only a single read-only SELECT statement over spans, http_errors, storage_metrics is accepted.",
            "sql",
        ), []

    semicolons = code.count(";")
    if semicolons:
        tail = code[code.rfind(";"):]
        if semicolons > 1 or tail[1:].strip():
            return _err(
                "SQL_MULTIPLE_STATEMENTS",
                "Exactly one statement is accepted; remove the extra ';' separated statements.",
                "sql",
            ), []
        code = code[: code.rfind(";")]

    lowered = code.lower()
    head = lowered.strip()
    if not (head.startswith("select") or head.startswith("with")):
        return _err(
            "SQL_NOT_READ_ONLY",
            "Only a single read-only SELECT statement over spans, http_errors, storage_metrics is accepted.",
            "sql",
        ), []
    if head.startswith("with") and "select" not in head:
        return _err(
            "SQL_NOT_READ_ONLY",
            "A WITH clause must end in SELECT over spans, http_errors, storage_metrics.",
            "sql",
        ), []

    for keyword in _FORBIDDEN_KEYWORDS:
        if re.search(r"\b" + keyword + r"\b", lowered):
            return _err(
                "SQL_NOT_READ_ONLY",
                "The keyword " + keyword.upper() + " is not allowed: this engine only reads spans, "
                "http_errors and storage_metrics and never writes.",
                "sql",
            ), []

    if re.search(r"\b(random|randomblob)\s*\(", lowered):
        return _err(
            "SQL_NONDETERMINISTIC",
            "random() and randomblob() are not available: results must be identical on every run.",
            "sql",
        ), []
    if any("localtime" in literal.lower() for literal in literals):
        return _err(
            "SQL_NONDETERMINISTIC",
            "The 'localtime' modifier is not available; the snapshot clock is fixed at "
            "2026-08-18T15:00:00Z (America/Denver, -06:00 during MDT).",
            "sql",
        ), []
    if re.search(r"\b(strftime|julianday|unixepoch|date|time)\s*\(", lowered):
        return _err(
            "SQL_NONDETERMINISTIC",
            "Only datetime('now') and CURRENT_TIMESTAMP are accepted clock sources; compare the TEXT "
            "timestamp columns lexicographically instead of using strftime/julianday/unixepoch/date/time.",
            "sql",
        ), []

    ctes = set(re.findall(r"(?:with|,)\s*([a-z_][a-z0-9_]*)\s+as\s*\(", lowered))
    references = re.findall(r"\b(?:from|join)\s+([a-z_][a-z0-9_]*)", lowered)
    tables: List[str] = []
    for reference in references:
        if reference in ctes:
            continue
        if reference not in _ALLOWED_TABLES:
            return _err(
                "SQL_UNKNOWN_RELATION",
                "Relation '" + reference + "' is not available; only spans, http_errors and "
                "storage_metrics are queryable.",
                "sql",
            ), []
        if reference not in tables:
            tables.append(reference)
    return None, tables


def _sort_token(value: object) -> Tuple[int, float, str]:
    if value is None:
        return (0, 0.0, "")
    if isinstance(value, bool):
        return (1, float(value), "")
    if isinstance(value, (int, float)):
        return (1, float(value), "")
    return (2, 0.0, str(value))


def _order_rows(rows: List[tuple], names: List[str], tables: List[str], has_order_by: bool) -> List[tuple]:
    if has_order_by or not rows:
        return list(rows)
    key_indexes: List[int] = []
    if len(tables) == 1:
        for column in _TABLE_ORDER.get(tables[0], ()):
            if column in names:
                key_indexes.append(names.index(column))
    if key_indexes:
        return sorted(rows, key=lambda row: tuple(_sort_token(row[i]) for i in key_indexes))
    return sorted(rows, key=lambda row: tuple(_sort_token(value) for value in row))


# --------------------------------------------------------------------------- #
# Record models
# --------------------------------------------------------------------------- #

class TelemetrySpan(BaseModel):
    """One OpenTelemetry-shaped span: structural trace evidence, never a verdict."""

    trace_id: str = Field(description="W3C trace-id: 32 lowercase hex characters.")
    span_id: str = Field(description="16 lowercase hex characters, unique within the trace_id.")
    parent_span_id: Optional[str] = Field(
        default=None, description="Enclosing span of the same trace_id, or null for the trace root."
    )
    name: str = Field(description="Operation name, e.g. 'POST /api/v1/checkout/confirm' or 'wal_write'.")
    kind: Literal["INTERNAL", "SERVER", "CLIENT", "PRODUCER", "CONSUMER"] = Field(
        description="OpenTelemetry SpanKind."
    )
    service_name: str = Field(description="service.name attribute.")
    service_version: str = Field(description="service.version attribute: v2.14.0 or v2.13.4.")
    start_time: str = Field(description="UTC ISO-8601 millisecond start with trailing Z.")
    end_time: str = Field(description="UTC ISO-8601 millisecond end, never earlier than start_time.")
    duration_ms: float = Field(ge=0, description="Derived non-negative duration in milliseconds.")
    status_code: Literal["UNSET", "ERROR", "OK"] = Field(description="OpenTelemetry Status.code.")
    status_message: str = Field(default="", description="Status.message; empty when no message was recorded.")
    attributes: Dict[str, Union[str, int, float, bool]] = Field(
        default_factory=dict, description="Flat scalar span attributes."
    )


class HttpErrorBucket(BaseModel):
    """Per-minute HTTP aggregation row for one service version, route and status code."""

    window_start: str = Field(description="Inclusive UTC start of the 60-second bucket.")
    window_end: str = Field(description="Exclusive UTC end of the bucket (window_start + 60 s).")
    service_name: str = Field(description="Service the bucket aggregates.")
    service_version: str = Field(description="Deployment version observed in the bucket.")
    route: str = Field(description="HTTP route template.")
    method: str = Field(description="HTTP method of the route.")
    status_code: Literal[500, 503] = Field(description="HTTP response status of this row.")
    error_count: int = Field(ge=0, description="Requests in the bucket that returned this status_code.")
    request_count: int = Field(
        ge=0, description="Denormalized total requests for the route in the bucket; identical across status rows."
    )
    error_rate_pct: float = Field(ge=0, description="100 * error_count / request_count, 2 decimals.")
    p99_latency_ms: float = Field(ge=0, description="Denormalized bucket p99 latency in milliseconds.")


class StorageMetricSample(BaseModel):
    """One periodic PVC capacity/utilization sample."""

    metric_time: str = Field(description="UTC ISO-8601 millisecond timestamp of the sample.")
    cluster: str = Field(description="Cluster identifier.")
    namespace: str = Field(description="Kubernetes namespace.")
    pvc_name: str = Field(description="PersistentVolumeClaim name.")
    capacity_gib: float = Field(ge=0, description="Provisioned quota in gibibytes.")
    used_gib: float = Field(ge=0, description="Used storage in gibibytes at metric_time.")
    utilization_pct: float = Field(ge=0, description="100 * used_gib / capacity_gib, 1 decimal.")
    db_system: Optional[Literal["sqlite"]] = Field(
        default=None, description="Marker that the volume hosts the ledger SQLite database and WAL."
    )


class CachedStreamLine(BaseModel):
    """One immutable captured log line."""

    line_no: int = Field(ge=1, description="1-based, contiguous line number inside the stream.")
    ts: str = Field(description="UTC ISO-8601 millisecond timestamp of the line.")
    severity: Literal["INFO", "WARN", "ERROR", "CRITICAL"] = Field(description="Line severity.")
    message: str = Field(description="Captured log message text.")


class CachedStream(BaseModel):
    """Immutable overlong log capture, paged by read_cached_output_page."""

    stream_id: str = Field(description="Primary key, e.g. ERR-STREAM-4092.")
    title: str = Field(description="Human-readable capture description.")
    service_name: str = Field(description="Service that produced the captured output.")
    service_version: str = Field(description="Deployment version that produced the output.")
    pod_name: str = Field(description="Pod whose output was captured.")
    window_start: str = Field(description="UTC ISO-8601 millisecond capture start.")
    window_end: str = Field(description="UTC ISO-8601 millisecond capture end.")
    severity_range: str = Field(description="Lowest and highest spanned severity, e.g. INFO..CRITICAL.")
    total_lines: int = Field(ge=1, description="Number of captured lines.")
    default_page_size: int = Field(ge=1, description="Page size assumed when the caller omits page_size.")
    content_sha256: str = Field(description="SHA-256 of the full captured content, returned with every page.")
    lines: List[CachedStreamLine] = Field(description="Ordered captured lines.")


class SdkDocSection(BaseModel):
    """One headed section of a documentation record."""

    section_id: str = Field(description="Section identifier used to narrow fetch_sdk_doc.")
    heading: str = Field(description="Human-readable section heading.")
    body: str = Field(description="Full section body text.")


class SdkDoc(BaseModel):
    """One seeded documentation record of the local SQLite / Kubernetes / OTel corpus."""

    doc_id: str = Field(description="Stable identifier, the only accepted input to fetch_sdk_doc.")
    title: str = Field(description="Document title.")
    product: Literal["sqlite", "kubernetes", "opentelemetry"] = Field(description="Documentation family.")
    doc_version: str = Field(description="Documented product version; equals the index 'version' value.")
    keywords: List[str] = Field(default_factory=list, description="Lowercase search terms for stage-1 ranking.")
    sections: List[SdkDocSection] = Field(description="Ordered headed sections.")


class TimeZoneInfo(BaseModel):
    """Time zone of the operation, stored in state rather than hard-coded per call."""

    name: str = Field(description="IANA time zone name.")
    utc_offset: str = Field(description="UTC offset in effect during the snapshot.")
    label: str = Field(description="Local abbreviation in effect during the snapshot.")


# --------------------------------------------------------------------------- #
# Fixed snapshot fixtures
# --------------------------------------------------------------------------- #

_TRACE_CANARY = "4bf92f3577b34da6a3ce929d0e0e4736"
_TRACE_503 = "9c2a17d1e4b8036f5a7c9e2d1b4f6a83"
_TRACE_500 = "3d5e7a9c1f2b4d6e8a0c2e4f6b8d0a1c"
_TRACE_SLOW = "77c1e0b4a2d35f6890ab12cd34ef5678"
_TRACE_BASELINE = "1a2b3c4d5e6f708192a3b4c5d6e7f809"

_ROUTE = "/api/v1/checkout/confirm"


def _make_span(
    trace_id: str,
    span_id: str,
    parent_span_id: Optional[str],
    name: str,
    kind: Literal["INTERNAL", "SERVER", "CLIENT", "PRODUCER", "CONSUMER"],
    service_version: str,
    start_ms: int,
    duration_ms: float,
    status_code: Literal["UNSET", "ERROR", "OK"],
    attributes: Dict[str, Union[str, int, float, bool]],
) -> TelemetrySpan:
    return TelemetrySpan(
        trace_id=trace_id,
        span_id=span_id,
        parent_span_id=parent_span_id,
        name=name,
        kind=kind,
        service_name=_SERVICE,
        service_version=service_version,
        start_time=_ts(start_ms),
        end_time=_ts(start_ms + int(duration_ms)),
        duration_ms=float(duration_ms),
        status_code=status_code,
        status_message="",
        attributes=dict(attributes),
    )


def _build_spans() -> Dict[str, TelemetrySpan]:
    spans: List[TelemetrySpan] = [
        # Canonical failing canary trace: root -> checkout.confirm -> wal_write -> retry.
        _make_span(
            _TRACE_CANARY, "00f067aa0ba902b7", None, "POST " + _ROUTE, "SERVER", "v2.14.0", 0, 2840.0,
            "ERROR",
            {"http.request.method": "POST", "http.response.status_code": 500, "url.path": _ROUTE},
        ),
        _make_span(
            _TRACE_CANARY, "a1b2c3d4e5f60718", "00f067aa0ba902b7", "checkout.confirm", "INTERNAL",
            "v2.14.0", 120, 2680.0, "ERROR", {"checkout.stage": "ledger_persist"},
        ),
        _make_span(
            _TRACE_CANARY, "b7c8d9e0f1a2b3c4", "a1b2c3d4e5f60718", "wal_write", "CLIENT", "v2.14.0",
            2410, 380.0, "ERROR",
            {
                "db.system": "sqlite",
                "db.name": "ledger",
                "db.operation.name": "wal_write",
                "error.type": "sqlite_error",
                "retry.attempt": 3,
            },
        ),
        _make_span(
            _TRACE_CANARY, "c4d5e6f7a8b9c0d1", "b7c8d9e0f1a2b3c4", "wal_write.retry", "INTERNAL",
            "v2.14.0", 2500, 280.0, "ERROR", {"error.type": "sqlite_error", "retry.attempt": 4},
        ),
        # 503 canary trace at 14:52:11Z.
        _make_span(
            _TRACE_503, "1f0e2d3c4b5a6978", None, "POST " + _ROUTE, "SERVER", "v2.14.0", 731000,
            2610.0, "ERROR",
            {"http.request.method": "POST", "http.response.status_code": 503, "url.path": _ROUTE},
        ),
        _make_span(
            _TRACE_503, "2a3b4c5d6e7f8091", "1f0e2d3c4b5a6978", "checkout.confirm", "INTERNAL",
            "v2.14.0", 731090, 2490.0, "ERROR", {"checkout.stage": "ledger_persist"},
        ),
        _make_span(
            _TRACE_503, "3b4c5d6e7f8091a2", "2a3b4c5d6e7f8091", "wal_write", "CLIENT", "v2.14.0",
            733170, 400.0, "ERROR",
            {
                "db.system": "sqlite",
                "db.name": "ledger",
                "db.operation.name": "wal_write",
                "error.type": "sqlite_error",
            },
        ),
        # 500 canary trace at 14:58:30Z.
        _make_span(
            _TRACE_500, "4c5d6e7f8091a2b3", None, "POST " + _ROUTE, "SERVER", "v2.14.0", 1110000,
            2720.0, "ERROR",
            {"http.request.method": "POST", "http.response.status_code": 500, "url.path": _ROUTE},
        ),
        _make_span(
            _TRACE_500, "5d6e7f8091a2b3c4", "4c5d6e7f8091a2b3", "checkout.confirm", "INTERNAL",
            "v2.14.0", 1110100, 2590.0, "ERROR", {"checkout.stage": "ledger_persist"},
        ),
        _make_span(
            _TRACE_500, "6e7f8091a2b3c4d5", "5d6e7f8091a2b3c4", "wal_write", "CLIENT", "v2.14.0",
            1112280, 400.0, "ERROR",
            {
                "db.system": "sqlite",
                "db.name": "ledger",
                "db.operation.name": "wal_write",
                "error.type": "sqlite_error",
            },
        ),
        # Slow but successful canary request at 14:45:22Z.
        _make_span(
            _TRACE_SLOW, "7f8091a2b3c4d5e6", None, "POST " + _ROUTE, "SERVER", "v2.14.0", 322000,
            1940.0, "OK",
            {"http.request.method": "POST", "http.response.status_code": 200, "url.path": _ROUTE},
        ),
        _make_span(
            _TRACE_SLOW, "8091a2b3c4d5e6f7", "7f8091a2b3c4d5e6", "checkout.confirm", "INTERNAL",
            "v2.14.0", 322080, 1820.0, "OK", {"checkout.stage": "ledger_persist"},
        ),
        # Healthy v2.13.4 baseline at 14:32:00Z (before the incident window).
        _make_span(
            _TRACE_BASELINE, "91a2b3c4d5e6f708", None, "POST " + _ROUTE, "SERVER", "v2.13.4",
            -480000, 210.0, "OK",
            {"http.request.method": "POST", "http.response.status_code": 200, "url.path": _ROUTE},
        ),
        _make_span(
            _TRACE_BASELINE, "a2b3c4d5e6f70819", "91a2b3c4d5e6f708", "checkout.confirm", "INTERNAL",
            "v2.13.4", -479970, 160.0, "OK", {"checkout.stage": "ledger_persist"},
        ),
    ]
    return {f"{span.trace_id}|{span.span_id}": span for span in spans}


def _build_http_errors() -> Dict[str, HttpErrorBucket]:
    buckets: Dict[str, HttpErrorBucket] = {}
    for minute in range(20):
        window_start = _ts(minute * 60_000)
        window_end = _ts((minute + 1) * 60_000)
        counts = {500: 303 if minute < 8 else 302, 503: 176}
        for status_code in (500, 503):
            error_count = counts[status_code]
            key = f"{window_start}|v2.14.0|{_ROUTE}|{status_code}"
            buckets[key] = HttpErrorBucket(
                window_start=window_start,
                window_end=window_end,
                service_name=_SERVICE,
                service_version="v2.14.0",
                route=_ROUTE,
                method="POST",
                status_code=status_code,
                error_count=error_count,
                request_count=2600,
                error_rate_pct=_rounded(Decimal(100 * error_count) / Decimal(2600), "0.01"),
                p99_latency_ms=2840.0,
            )
    return buckets


_USED_GIB = (
    "60.16", "60.45", "60.74", "61.02", "61.31", "61.60",
    "61.89", "62.18", "62.46", "62.75", "63.04",
)


def _build_storage_metrics() -> Dict[str, StorageMetricSample]:
    samples: Dict[str, StorageMetricSample] = {}
    for index, used_text in enumerate(_USED_GIB):
        metric_time = _ts(index * 120_000)
        used = Decimal(used_text)
        samples[metric_time] = StorageMetricSample(
            metric_time=metric_time,
            cluster=_CLUSTER,
            namespace=_NAMESPACE,
            pvc_name="pvc-ledger-wal-01",
            capacity_gib=64.0,
            used_gib=float(used),
            utilization_pct=_rounded(used / Decimal("64.0") * Decimal(100), "0.1"),
            db_system="sqlite",
        )
    return samples


def _stream_lines() -> List[CachedStreamLine]:
    lines: List[CachedStreamLine] = []
    for number in range(1, 121):
        ts = _ts((number - 1) * 10_000)
        if number <= 50:
            if number % 5 == 0:
                severity = "WARN"
                message = (
                    "wal checkpoint skipped on commit: wal_autocheckpoint=0, "
                    f"wal pages pending={1150 + number * 43}"
                )
            else:
                severity = "INFO"
                message = (
                    "request completed path=" + _ROUTE
                    + f" status=200 duration_ms={140 + (number * 17) % 260}"
                )
        elif number <= 75:
            attempt = number - 50
            if number % 7 == 0:
                severity = "WARN"
                message = f"wal_write retry {attempt} scheduled after SQLITE_FULL (result code 13)"
            elif number % 4 == 0:
                severity = "CRITICAL"
                message = (
                    "ledger persist aborted: sqlite3.OperationalError: database or disk is full "
                    f"(SQLITE_FULL) attempt={attempt}"
                )
            else:
                severity = "ERROR"
                message = (
                    "wal_write failed: sqlite3.OperationalError: database or disk is full "
                    f"(SQLITE_FULL) attempt={attempt}"
                )
        else:
            attempt = number - 75
            if number % 5 == 0:
                severity = "WARN"
                message = f"checkout request retried: ledger persist unavailable attempt={attempt}"
            else:
                severity = "ERROR"
                message = f"persist ledger event failed: storage write unavailable attempt={attempt}"
        lines.append(CachedStreamLine(line_no=number, ts=ts, severity=severity, message=message))
    return lines


def _build_cached_streams() -> Dict[str, CachedStream]:
    lines = _stream_lines()
    stream = CachedStream(
        stream_id="ERR-STREAM-4092",
        title="checkout-gateway v2.14.0 error stream (cached)",
        service_name=_SERVICE,
        service_version="v2.14.0",
        pod_name="checkout-gateway-7d9c4b8f6-x2m4q",
        window_start=_WINDOW_START_ISO,
        window_end=_SNAPSHOT_END_ISO,
        severity_range="INFO..CRITICAL",
        total_lines=len(lines),
        default_page_size=_PAGE_DEFAULT,
        content_sha256=_sha256_lines(lines),
        lines=lines,
    )
    return {stream.stream_id: stream}


def _build_sdk_docs() -> Dict[str, SdkDoc]:
    docs = [
        SdkDoc(
            doc_id="sqlite.pragma.wal_autocheckpoint",
            title="PRAGMA wal_autocheckpoint",
            product="sqlite",
            doc_version="3.45.1",
            keywords=["wal", "autocheckpoint", "checkpoint", "write-ahead log", "sqlite_full", "wal_autocheckpoint"],
            sections=[
                SdkDocSection(
                    section_id="overview",
                    heading="PRAGMA wal_autocheckpoint",
                    body=(
                        "PRAGMA wal_autocheckpoint=N sets how many pages a connection may add to the "
                        "write-ahead log before a COMMIT runs an automatic checkpoint that copies WAL "
                        "frames back into the database file. The value is a page count, not a byte count, "
                        "so the effective size is N multiplied by page_size."
                    ),
                ),
                SdkDocSection(
                    section_id="default_threshold",
                    heading="The default threshold",
                    body=(
                        "The default is 1000 pages, roughly 3.9 MiB with the default page_size of 4096 "
                        "bytes. Automatic checkpointing keeps the -wal file small on a healthy volume and "
                        "lets SQLite reset or truncate the log instead of letting it grow without bound."
                    ),
                ),
                SdkDocSection(
                    section_id="disabling",
                    heading="A threshold of 0",
                    body=(
                        "A value of 0 disables automatic checkpointing completely: committed frames "
                        "accumulate in the write-ahead log until the filesystem holding the database and "
                        "its -wal file can no longer be extended, and the next write then fails with "
                        "SQLITE_FULL (result code 13, 'database or disk is full'). Restoring the value to "
                        "1000 re-enables the default threshold."
                    ),
                ),
            ],
        ),
        SdkDoc(
            doc_id="sqlite.wal.checkpointing",
            title="Write-Ahead Logging: Checkpointing",
            product="sqlite",
            doc_version="3.45.1",
            keywords=["wal", "checkpoint", "checkpointing", "wal file", "truncate", "autocheckpoint"],
            sections=[
                SdkDocSection(
                    section_id="mechanism",
                    heading="How a checkpoint works",
                    body=(
                        "A checkpoint transfers committed frames from the write-ahead log back into the "
                        "main database file so that the log can be reused. Checkpoints run automatically "
                        "when a writer commits and the WAL has grown past the autocheckpoint threshold, or "
                        "explicitly through sqlite3_wal_checkpoint()."
                    ),
                ),
                SdkDocSection(
                    section_id="growth",
                    heading="When no checkpoint succeeds",
                    body=(
                        "If no checkpoint succeeds the WAL only grows. On a volume with a fixed quota the "
                        "-wal file consumes the remaining free space until an extend fails; the write that "
                        "needed the space returns SQLITE_FULL and its transaction is rolled back."
                    ),
                ),
            ],
        ),
        SdkDoc(
            doc_id="sqlite.rescode.full",
            title="Result Codes: SQLITE_FULL (13)",
            product="sqlite",
            doc_version="3.45.1",
            keywords=["sqlite_full", "result code", "13", "disk full", "database or disk is full"],
            sections=[
                SdkDocSection(
                    section_id="sqlite_full",
                    heading="SQLITE_FULL (13)",
                    body=(
                        "SQLITE_FULL is result code 13 with the message 'database or disk is full'. SQLite "
                        "returns it when a write or commit cannot extend the database file or its write-ahead "
                        "log because the filesystem has no free space or the volume quota is exhausted."
                    ),
                ),
                SdkDocSection(
                    section_id="related",
                    heading="Related result codes",
                    body=(
                        "SQLITE_READONLY is code 8, returned when the database is opened or attached "
                        "read-only. SQLITE_BUSY is code 5, returned when another connection holds a "
                        "conflicting lock. A full volume reports SQLITE_FULL rather than SQLITE_IOERR."
                    ),
                ),
            ],
        ),
        SdkDoc(
            doc_id="sqlite.pragma.page_size",
            title="PRAGMA page_size",
            product="sqlite",
            doc_version="3.45.1",
            keywords=["page_size", "page size", "4096", "database page", "wal"],
            sections=[
                SdkDocSection(
                    section_id="setting",
                    heading="PRAGMA page_size",
                    body=(
                        "PRAGMA page_size reports or sets the size in bytes of one database page; 4096 "
                        "bytes is the default. It also sizes the frames of the write-ahead log, so a WAL "
                        "threshold of 1000 pages is roughly 3.9 MiB of log per automatic checkpoint."
                    ),
                ),
            ],
        ),
        SdkDoc(
            doc_id="k8s.batch.v1.cronjob",
            title="CronJob (batch/v1)",
            product="kubernetes",
            doc_version="v1.30",
            keywords=["cronjob", "schedule", "job", "batch", "suspend"],
            sections=[
                SdkDocSection(
                    section_id="overview",
                    heading="CronJob",
                    body=(
                        "A CronJob creates Jobs on a cron schedule inside a namespace. batch/v1 "
                        "CronJobSpec carries the schedule, the job template, concurrency and history "
                        "limits, and the suspend flag. The controller records the last schedule time and "
                        "the active Jobs in status."
                    ),
                ),
                SdkDocSection(
                    section_id="health",
                    heading="Confirming a CronJob is healthy",
                    body=(
                        "Operators confirm that a CronJob is healthy by checking that spec.suspend is false, "
                        "that status.active lists a running Job, and that status.lastScheduleTime keeps "
                        "advancing."
                    ),
                ),
            ],
        ),
        SdkDoc(
            doc_id="k8s.batch.v1.cronjob.spec.suspend",
            title="CronJobSpec.suspend",
            product="kubernetes",
            doc_version="v1.30",
            keywords=["suspend", "suspended", "cronjob", "pause", "spec.suspend"],
            sections=[
                SdkDocSection(
                    section_id="suspend",
                    heading="CronJobSpec.suspend",
                    body=(
                        "suspend: true instructs the CronJob controller to stop creating new Jobs from the "
                        "schedule. Jobs and Pods that already exist are not deleted and keep running. "
                        "Setting suspend back to false resumes the schedule, and a window missed while "
                        "suspended is not replayed unless startingDeadlineSeconds allows it."
                    ),
                ),
            ],
        ),
        SdkDoc(
            doc_id="otel.semconv.http.spans",
            title="Semantic conventions for HTTP spans",
            product="opentelemetry",
            doc_version="1.26.0",
            keywords=["http", "span", "status_code", "semconv", "server", "url.path"],
            sections=[
                SdkDocSection(
                    section_id="overview",
                    heading="HTTP span attributes",
                    body=(
                        "HTTP server spans carry http.request.method, url.path, "
                        "http.response.status_code and, on failure, error.type. The span status is ERROR "
                        "when the server reports a 5xx class response; the status message may stay empty."
                    ),
                ),
                SdkDocSection(
                    section_id="naming",
                    heading="Span naming",
                    body=(
                        "Span names follow the route template, for example "
                        "'POST /api/v1/checkout/confirm', so spans of one route group together regardless "
                        "of concrete request identifiers."
                    ),
                ),
            ],
        ),
        SdkDoc(
            doc_id="otel.trace.data-model",
            title="Traces: spans, parent/child, status",
            product="opentelemetry",
            doc_version="1.3.0",
            keywords=["trace", "span", "parent_span_id", "status", "trace_id", "span_id"],
            sections=[
                SdkDocSection(
                    section_id="model",
                    heading="Span tree",
                    body=(
                        "A trace is a set of spans sharing one 16-byte trace_id; each span has an 8-byte "
                        "span_id and an optional parent_span_id. The root span has no parent, and the "
                        "parent/child links reconstruct the request tree inside one trace."
                    ),
                ),
                SdkDocSection(
                    section_id="status",
                    heading="Span status",
                    body=(
                        "Span status is UNSET, ERROR or OK. ERROR marks a failed operation and may carry a "
                        "human-readable message; the status alone does not identify the failing component."
                    ),
                ),
            ],
        ),
    ]
    return {doc.doc_id: doc for doc in docs}


# --------------------------------------------------------------------------- #
# Main state model (last)
# --------------------------------------------------------------------------- #

class TraceVaultState(BaseModel):
    """Complete read-only state of the TraceSQLVault evidence snapshot."""

    current_time: str = Field(
        default="2026-08-18T15:00:00+00:00",
        description="Snapshot instant; runtime-owned, never advanced by a tool in this environment.",
    )
    incident_id: str = Field(default=_INCIDENT_ID, description="Incident case the snapshot belongs to.")
    cluster: str = Field(default=_CLUSTER, description="Production cluster under observation.")
    namespace: str = Field(default=_NAMESPACE, description="Namespace under observation.")
    service_name: str = Field(default=_SERVICE, description="Service under observation.")
    snapshot_window_start: str = Field(
        default=_WINDOW_START_ISO, description="Inclusive UTC start of the captured window."
    )
    snapshot_end: str = Field(
        default=_SNAPSHOT_END_ISO, description="UTC end of the captured window; no row exists after it."
    )
    slo_p99_latency_ms: float = Field(default=400.0, description="Latency SLO cap in milliseconds.")
    time_zone: TimeZoneInfo = Field(
        default_factory=lambda: TimeZoneInfo(name="America/Denver", utc_offset="-06:00", label="MDT"),
        description="Time zone of the operators handling the incident.",
    )
    spans: Dict[str, TelemetrySpan] = Field(
        default_factory=_build_spans, description="Spans keyed by 'trace_id|span_id'."
    )
    http_errors: Dict[str, HttpErrorBucket] = Field(
        default_factory=_build_http_errors, description="HTTP error buckets keyed by window/version/route/status."
    )
    storage_metrics: Dict[str, StorageMetricSample] = Field(
        default_factory=_build_storage_metrics, description="PVC samples keyed by metric_time."
    )
    cached_streams: Dict[str, CachedStream] = Field(
        default_factory=_build_cached_streams, description="Immutable log captures keyed by stream_id."
    )
    sdk_docs: Dict[str, SdkDoc] = Field(
        default_factory=_build_sdk_docs, description="Documentation corpus keyed by doc_id."
    )


DATABASE_SCHEMA = [
    TelemetrySpan,
    HttpErrorBucket,
    StorageMetricSample,
    CachedStreamLine,
    CachedStream,
    SdkDocSection,
    SdkDoc,
    TimeZoneInfo,
    TraceVaultState,
]

AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/incident_id",
        "/cluster",
        "/namespace",
        "/service_name",
        "/snapshot_window_start",
        "/snapshot_end",
        "/slo_p99_latency_ms",
        "/time_zone",
        "/spans",
        "/http_errors",
        "/storage_metrics",
        "/cached_streams",
        "/sdk_docs",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject any authored change to the immutable evidence snapshot."""
    for key in sorted(set(before) | set(after)):
        if key == "current_time":
            continue
        if before.get(key) != after.get(key):
            raise ValueError(
                "TraceSQLVault is read-only: field '/"
                + key
                + "' cannot be changed by "
                + mode
                + "; every evidence row under /spans, /http_errors, /storage_metrics, /cached_streams "
                "and /sdk_docs is a fixed snapshot ending "
                + _SNAPSHOT_END_ISO
                + ", and only the runtime-owned /current_time may move."
            )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #

class TraceSQLVault:
    """Read-only observability evidence vault for INC-K8S-4092."""

    def __init__(self, config: dict) -> None:
        self.config = TraceVaultState(**config)

    # -- internal helpers --------------------------------------------------- #

    def _sqlite_view(self) -> sqlite3.Connection:
        connection = sqlite3.connect(":memory:")
        for table in _ALLOWED_TABLES:
            columns = ", ".join(
                f"{name} {column_type}" + ("" if nullable else " NOT NULL")
                for name, column_type, nullable, _ in _TABLE_COLUMNS[table]
            )
            connection.execute(f"CREATE TABLE {table} ({columns})")

        span_placeholders = ",".join("?" for _ in _TABLE_COLUMNS["spans"])
        for span in sorted(self.config.spans.values(), key=lambda item: (item.trace_id, item.span_id)):
            connection.execute(
                f"INSERT INTO spans VALUES ({span_placeholders})",
                (
                    span.trace_id,
                    span.span_id,
                    span.parent_span_id,
                    span.name,
                    span.kind,
                    span.service_name,
                    span.service_version,
                    span.start_time,
                    span.end_time,
                    span.duration_ms,
                    span.status_code,
                    span.status_message,
                    json.dumps(span.attributes, sort_keys=True, separators=(",", ":")),
                ),
            )

        bucket_placeholders = ",".join("?" for _ in _TABLE_COLUMNS["http_errors"])
        for bucket in sorted(
            self.config.http_errors.values(),
            key=lambda item: (item.window_start, item.service_version, item.route, item.status_code),
        ):
            connection.execute(
                f"INSERT INTO http_errors VALUES ({bucket_placeholders})",
                (
                    bucket.window_start,
                    bucket.window_end,
                    bucket.service_name,
                    bucket.service_version,
                    bucket.route,
                    bucket.method,
                    bucket.status_code,
                    bucket.error_count,
                    bucket.request_count,
                    bucket.error_rate_pct,
                    bucket.p99_latency_ms,
                ),
            )

        sample_placeholders = ",".join("?" for _ in _TABLE_COLUMNS["storage_metrics"])
        for sample in sorted(
            self.config.storage_metrics.values(), key=lambda item: (item.metric_time, item.pvc_name)
        ):
            connection.execute(
                f"INSERT INTO storage_metrics VALUES ({sample_placeholders})",
                (
                    sample.metric_time,
                    sample.cluster,
                    sample.namespace,
                    sample.pvc_name,
                    sample.capacity_gib,
                    sample.used_gib,
                    sample.utilization_pct,
                    sample.db_system,
                ),
            )

        connection.create_function("datetime", -1, _sql_datetime)
        connection.execute("PRAGMA query_only = 1")
        return connection

    # -- public tools ------------------------------------------------------- #

    @tool
    def execute_log_sql(self, sql: str, max_rows: int = 100) -> dict:
        """Run one deterministic read-only SQL statement over the telemetry tables.

        Accepts a single SELECT or WITH ... SELECT statement (at most 4,000 characters)
        over `spans`, `http_errors` and `storage_metrics`; nothing is written, and no tool
        in this environment creates, updates or deletes evidence. `attributes` is
        JSON-encoded TEXT, `datetime('now')` and CURRENT_TIMESTAMP resolve to the fixed
        snapshot clock '2026-08-18T15:00:00.000Z' in the same millisecond ISO-8601 TEXT form
        as the timestamp columns (so `start_time < datetime('now')` keeps the whole window),
        and random()/localtime are refused.

        Args:
            sql: One read-only statement. Timestamps are UTC ISO-8601 TEXT with trailing Z,
                so compare them as strings, e.g. window_start >= '2026-08-18T14:40:00'.
            max_rows: Maximum rows returned, 1-500, default 100; extra rows are dropped
                and `truncated` is set instead of raising.

        Returns:
            Dict with `engine`, `dialect`, `columns` (name/type), `rows`, `row_count` and
            `truncated`. A valid statement matching nothing returns row_count 0, not an
            error; refusals carry a top-level `error`.
        """
        if not isinstance(sql, str) or not sql.strip():
            return _err(
                "INVALID_ARGUMENT",
                "sql must be a non-empty string containing one read-only SELECT or WITH ... SELECT statement.",
                "sql",
            )
        if len(sql) > _SQL_MAX_CHARS:
            return _err(
                "SQL_TOO_LONG",
                f"sql must be at most {_SQL_MAX_CHARS} characters; received {len(sql)}.",
                "sql",
            )
        if not _is_int(max_rows):
            return _err("INVALID_ARGUMENT", "max_rows must be an integer between 1 and 500.", "max_rows")
        if max_rows < 1 or max_rows > _SQL_MAX_ROWS:
            return _err(
                "INVALID_ARGUMENT",
                f"max_rows must be between 1 and {_SQL_MAX_ROWS}; received {max_rows}.",
                "max_rows",
            )

        segments = _split_sql(sql)
        code = "".join(text for kind, text in segments if kind == "code")
        literals = [text for kind, text in segments if kind == "string"]
        refusal, tables = _validate_sql(code, literals)
        if refusal is not None:
            return refusal

        statement = _apply_fixed_clock(segments)
        has_order_by = "order by" in code.lower()
        connection = self._sqlite_view()
        try:
            cursor = connection.execute(statement)
            fetched = cursor.fetchmany(max_rows + 1)
            names = [description[0] for description in (cursor.description or [])]
        except sqlite3.Error as exc:
            return _err(
                "SQL_INVALID",
                "The statement could not be executed: "
                + str(exc)
                + ". Queryable tables are spans, http_errors and storage_metrics.",
                "sql",
            )
        finally:
            connection.close()

        truncated = len(fetched) > max_rows
        raw_rows = [tuple(row) for row in fetched[:max_rows]]
        ordered = _order_rows(raw_rows, names, tables, has_order_by)

        declared_types: List[str] = []
        for position, name in enumerate(names):
            column_type = ""
            for table in tables:
                for column_name, sqlite_type, _nullable, _note in _TABLE_COLUMNS[table]:
                    if column_name == name:
                        column_type = sqlite_type
                        break
                if column_type:
                    break
            if not column_type:
                column_type = "TEXT"
                for row in ordered:
                    value = row[position]
                    if value is None:
                        continue
                    if isinstance(value, float):
                        column_type = "REAL"
                    elif isinstance(value, int) and not isinstance(value, bool):
                        column_type = "INTEGER"
                    else:
                        column_type = "TEXT"
                    break
            declared_types.append(column_type)

        return {
            "engine": "sqlite",
            "dialect": "sqlite 3.45.1 (read-only)",
            "columns": [
                {"name": name, "type": column_type}
                for name, column_type in zip(names, declared_types)
            ],
            "rows": [dict(zip(names, row)) for row in ordered],
            "row_count": len(ordered),
            "truncated": truncated,
        }

    @tool
    def trace_causal_chain(
        self,
        trace_id: str,
        span_id: Optional[str] = None,
        direction: Literal["ancestors", "descendants", "both"] = "both",
        max_depth: int = 8,
    ) -> dict:
        """Walk one trace's span tree structurally from an optional focus span.

        Read-only: nothing is written. Only parent/child links inside the named trace are
        followed (cross-trace links are out of scope), and the result is structural linkage
        evidence, never a root-cause verdict. Get a trace_id from execute_log_sql.

        Args:
            trace_id: 32 lowercase hex characters, e.g. 4bf92f3577b34da6a3ce929d0e0e4736.
            span_id: Optional 16 lowercase hex focus span inside that trace; default the root.
            direction: 'ancestors', 'descendants' or 'both' (default 'both').
            max_depth: Maximum hops from the focus, 1-16, default 8; deeper spans are
                dropped and `truncated` becomes true.

        Returns:
            Dict with `trace_id`, `root_span_id`, `focus_span_id`, `direction`, `hop_count`,
            `truncated` and `hops` ordered root-to-leaf (depth, relation, and the span
            fields). Unknown trace_ids are refused, never returned as an empty list.
        """
        if not isinstance(trace_id, str) or not re.fullmatch(r"[0-9a-f]{32}", trace_id):
            return _err(
                "INVALID_TRACE_ID",
                "trace_id must be exactly 32 lowercase hexadecimal characters, e.g. "
                "4bf92f3577b34da6a3ce929d0e0e4736.",
                "trace_id",
            )
        if span_id is not None:
            if not isinstance(span_id, str) or not re.fullmatch(r"[0-9a-f]{16}", span_id):
                return _err(
                    "INVALID_SPAN_ID",
                    "span_id must be exactly 16 lowercase hexadecimal characters when supplied.",
                    "span_id",
                )
        if direction not in ("ancestors", "descendants", "both"):
            return _err(
                "INVALID_ARGUMENT",
                "direction must be 'ancestors', 'descendants' or 'both'.",
                "direction",
            )
        if not _is_int(max_depth):
            return _err("INVALID_ARGUMENT", "max_depth must be an integer between 1 and 16.", "max_depth")
        if max_depth < 1 or max_depth > 16:
            return _err(
                "INVALID_ARGUMENT",
                f"max_depth must be between 1 and 16; received {max_depth}.",
                "max_depth",
            )

        trace_spans: Dict[str, TelemetrySpan] = {}
        for span in self.config.spans.values():
            if span.trace_id == trace_id:
                trace_spans[span.span_id] = span
        if not trace_spans:
            return _err(
                "TRACE_NOT_FOUND",
                "No spans exist for this trace_id in the captured window "
                + self.config.snapshot_window_start
                + " - "
                + self.config.snapshot_end
                + "; use execute_log_sql to list available trace_ids.",
                "trace_id",
            )

        roots = sorted(
            (span for span in trace_spans.values() if not span.parent_span_id),
            key=lambda item: (item.start_time, item.span_id),
        )
        root = roots[0] if roots else min(trace_spans.values(), key=lambda item: (item.start_time, item.span_id))

        if span_id is None:
            focus = root
        else:
            focus = trace_spans.get(span_id)
            if focus is None:
                return _err(
                    "SPAN_NOT_FOUND",
                    "span_id "
                    + span_id
                    + " is not part of trace "
                    + trace_id
                    + "; omit span_id to start at the trace root.",
                    "span_id",
                )

        children: Dict[str, List[TelemetrySpan]] = {}
        for span in trace_spans.values():
            if span.parent_span_id:
                children.setdefault(span.parent_span_id, []).append(span)
        for child_list in children.values():
            child_list.sort(key=lambda item: (item.start_time, item.span_id))

        hops: Dict[str, Tuple[int, str]] = {focus.span_id: (0, "self")}
        truncated = False

        if direction in ("ancestors", "both"):
            visited = {focus.span_id}
            current = focus
            depth = 0
            while current.parent_span_id:
                if depth >= max_depth:
                    truncated = True
                    break
                parent = trace_spans.get(current.parent_span_id)
                if parent is None or parent.span_id in visited:
                    break
                visited.add(parent.span_id)
                depth += 1
                hops[parent.span_id] = (-depth, "parent")
                current = parent

        if direction in ("descendants", "both"):
            seen = {focus.span_id}
            queue: List[Tuple[str, int]] = [(focus.span_id, 0)]
            while queue:
                current_id, depth = queue.pop(0)
                for child in children.get(current_id, []):
                    if child.span_id in seen:
                        continue
                    if depth + 1 > max_depth:
                        truncated = True
                        continue
                    seen.add(child.span_id)
                    hops[child.span_id] = (depth + 1, "child")
                    queue.append((child.span_id, depth + 1))

        ordered_hops = sorted(
            ((hops[sid][0], hops[sid][1], trace_spans[sid]) for sid in hops),
            key=lambda item: (item[2].start_time, item[2].span_id),
        )

        return {
            "trace_id": trace_id,
            "root_span_id": root.span_id,
            "focus_span_id": focus.span_id,
            "direction": direction,
            "hop_count": len(ordered_hops),
            "truncated": truncated,
            "hops": [
                {
                    "depth": depth,
                    "relation": relation,
                    "trace_id": span.trace_id,
                    "span_id": span.span_id,
                    "parent_span_id": span.parent_span_id,
                    "name": span.name,
                    "kind": span.kind,
                    "service_name": span.service_name,
                    "service_version": span.service_version,
                    "start_time": span.start_time,
                    "end_time": span.end_time,
                    "duration_ms": span.duration_ms,
                    "status_code": span.status_code,
                    "status_message": span.status_message,
                    "attributes": dict(span.attributes),
                }
                for depth, relation, span in ordered_hops
            ],
        }

    @tool
    def read_cached_output_page(
        self,
        stream_id: str,
        cursor: Optional[str] = None,
        page_size: int = 25,
    ) -> dict:
        """Read one page of an immutable cached log stream.

        Read-only and replayable: a stream never changes, so the same cursor always
        returns identical lines and the same content_sha256. Cursors are opaque tokens
        minted only by this tool; they never expire and are refused on a different
        stream_id. At the default page size of 25, page 3 of ERR-STREAM-4092 (lines
        51-75) carries the SQLITE_FULL evidence.

        Args:
            stream_id: Cached stream identifier, e.g. ERR-STREAM-4092.
            cursor: `next_cursor` from the previous page read; omit for page 1.
            page_size: Lines per page, 1-100, default 25. Changing it mid-stream simply
                re-slices from the cursor offset.

        Returns:
            Dict with `stream_id`, `title`, `page_number`, `page_size`, `lines`,
            `total_lines`, `next_cursor` (null on the last page) and `content_sha256`
            (the immutability proof). Refusals carry a top-level `error`.
        """
        if not isinstance(stream_id, str) or not stream_id.strip():
            return _err("INVALID_ARGUMENT", "stream_id must be a non-empty string, e.g. ERR-STREAM-4092.", "stream_id")
        stream = self.config.cached_streams.get(stream_id)
        if stream is None:
            available = ", ".join(sorted(self.config.cached_streams))
            return _err(
                "STREAM_NOT_FOUND",
                "No cached stream has this stream_id; available streams: " + available + ".",
                "stream_id",
            )
        if not _is_int(page_size):
            return _err("INVALID_ARGUMENT", "page_size must be an integer between 1 and 100.", "page_size")
        if page_size < 1 or page_size > _PAGE_MAX:
            return _err(
                "INVALID_ARGUMENT",
                f"page_size must be between 1 and {_PAGE_MAX}; received {page_size}.",
                "page_size",
            )

        offset = 0
        if cursor is not None:
            if not isinstance(cursor, str) or not cursor.strip():
                return _err(
                    "CURSOR_INVALID",
                    "cursor must be a non-empty next_cursor token returned by this tool; omit it to read page 1.",
                    "cursor",
                )
            try:
                padded = cursor + "=" * (-len(cursor) % 4)
                decoded = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
            except Exception:
                return _err(
                    "CURSOR_INVALID",
                    "cursor is not a token minted by read_cached_output_page; omit it to read page 1.",
                    "cursor",
                )
            if (
                not isinstance(decoded, dict)
                or decoded.get("v") != 1
                or not isinstance(decoded.get("stream_id"), str)
                or not _is_int(decoded.get("offset"))
            ):
                return _err(
                    "CURSOR_INVALID",
                    "cursor is not a token minted by read_cached_output_page; omit it to read page 1.",
                    "cursor",
                )
            if decoded["stream_id"] != stream_id:
                return _err(
                    "CURSOR_STREAM_MISMATCH",
                    "The supplied cursor was issued for stream_id "
                    + decoded["stream_id"]
                    + ", not "
                    + stream_id
                    + ".",
                    "cursor",
                )
            offset = decoded["offset"]
            if offset < 0 or offset > stream.total_lines:
                return _err(
                    "CURSOR_INVALID",
                    "The cursor points outside stream "
                    + stream_id
                    + ", which has "
                    + str(stream.total_lines)
                    + " lines; omit the cursor to restart at page 1.",
                    "cursor",
                )

        page_lines = stream.lines[offset: offset + page_size]
        next_offset = offset + len(page_lines)
        next_cursor = None
        if next_offset < stream.total_lines:
            payload = json.dumps(
                {"v": 1, "stream_id": stream.stream_id, "offset": next_offset},
                sort_keys=True,
                separators=(",", ":"),
            )
            next_cursor = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")

        return {
            "stream_id": stream.stream_id,
            "title": stream.title,
            "page_number": offset // page_size + 1,
            "page_size": page_size,
            "lines": [
                {
                    "line_no": line.line_no,
                    "ts": line.ts,
                    "severity": line.severity,
                    "message": line.message,
                }
                for line in page_lines
            ],
            "total_lines": stream.total_lines,
            "next_cursor": next_cursor,
            "content_sha256": stream.content_sha256,
        }

    @tool
    def search_sdk_index(
        self,
        query: str,
        product: Optional[Literal["sqlite", "kubernetes", "opentelemetry"]] = None,
        version: Optional[str] = None,
        limit: int = 5,
    ) -> dict:
        """Stage 1 documentation search: return doc_id, title and version only.

        Read-only. Entries never include a body, snippet, score or any other field; call
        fetch_sdk_doc with a returned doc_id to read content. Ranking is deterministic:
        exact doc_id or whole-title-token matches first, then descending query-term
        coverage over title and keywords, then doc_id ascending.

        Args:
            query: Space-separated search terms, e.g. 'wal autocheckpoint' or
                'sqlite_full result code'; matched case-insensitively.
            product: Optional family filter: sqlite, kubernetes or opentelemetry.
            version: Optional exact document version filter, e.g. 3.45.1, v1.30, 1.26.0.
            limit: Maximum entries returned, 1-20, default 5.

        Returns:
            Dict with `results` (each exactly doc_id, title, version) and `match_count`
            (documents matching before `limit`). No match is an empty list, not an error.
        """
        if not isinstance(query, str) or not query.strip():
            return _err(
                "INVALID_ARGUMENT",
                "query must contain at least one search term, e.g. 'wal autocheckpoint'.",
                "query",
            )
        if product is not None and product not in ("sqlite", "kubernetes", "opentelemetry"):
            return _err(
                "INVALID_ARGUMENT",
                "product must be sqlite, kubernetes or opentelemetry when supplied.",
                "product",
            )
        if version is not None and not isinstance(version, str):
            return _err("INVALID_ARGUMENT", "version must be a string when supplied, e.g. 3.45.1.", "version")
        if not _is_int(limit):
            return _err("INVALID_ARGUMENT", "limit must be an integer between 1 and 20.", "limit")
        if limit < 1 or limit > 20:
            return _err("INVALID_ARGUMENT", f"limit must be between 1 and 20; received {limit}.", "limit")

        lowered = query.strip().lower()
        terms = [term for term in re.findall(r"[a-z0-9_.]+", lowered) if term]
        if not terms:
            return _err(
                "INVALID_ARGUMENT",
                "query must contain at least one search term, e.g. 'wal autocheckpoint'.",
                "query",
            )
        unique_terms = sorted(set(terms))

        scored: List[Tuple[Tuple[int, int, str], SdkDoc]] = []
        for doc in self.config.sdk_docs.values():
            if product is not None and doc.product != product:
                continue
            if version is not None and doc.doc_version != version:
                continue
            title_lower = doc.title.lower()
            title_tokens = set(re.findall(r"[a-z0-9_.]+", title_lower))
            doc_id_lower = doc.doc_id.lower()
            keywords_lower = [keyword.lower() for keyword in doc.keywords]
            haystack = " ".join([doc_id_lower, title_lower] + keywords_lower)

            tier = 1
            if lowered == doc_id_lower or lowered == title_lower or any(
                term == doc_id_lower or term in title_tokens for term in unique_terms
            ):
                tier = 0
            coverage = sum(1 for term in unique_terms if term in haystack)
            scored.append(((tier, -coverage, doc.doc_id), doc))

        scored.sort(key=lambda item: item[0])
        results = [
            {"doc_id": doc.doc_id, "title": doc.title, "version": doc.doc_version}
            for _key, doc in scored[:limit]
        ]
        return {"results": results, "match_count": len(scored)}

    @tool
    def fetch_sdk_doc(
        self,
        doc_id: str,
        section_id: Optional[str] = None,
        max_chars: Optional[int] = None,
    ) -> dict:
        """Stage 2 documentation fetch: resolve a doc_id into full section bodies.

        Read-only. Only a doc_id returned by search_sdk_index is accepted; a title is
        never substituted. The returned doc_version always equals the version the index
        reported, and the sqlite.pragma.wal_autocheckpoint sections state the 1000-page
        default, that 0 disables automatic checkpointing, and the resulting SQLITE_FULL.

        Args:
            doc_id: Identifier taken verbatim from search_sdk_index, e.g.
                sqlite.pragma.wal_autocheckpoint.
            section_id: Optional section to narrow the fetch, e.g. overview, disabling,
                default_threshold; omitted returns every section in corpus order.
            max_chars: Optional per-section character cap on the returned body; omitted
                returns the full body.

        Returns:
            Dict with `doc_id`, `title`, `product`, `doc_version`, `sections` (section_id,
            heading, body) and `truncated`, which is true only when `max_chars` cut a body.
        """
        if not isinstance(doc_id, str) or not doc_id.strip():
            return _err(
                "INVALID_ARGUMENT",
                "doc_id must be a non-empty identifier taken from search_sdk_index.",
                "doc_id",
            )
        doc = self.config.sdk_docs.get(doc_id)
        if doc is None:
            return _err(
                "DOC_NOT_FOUND",
                "No documentation record has doc_id '"
                + doc_id
                + "'; run search_sdk_index first and pass a returned doc_id (titles are not accepted).",
                "doc_id",
            )
        if section_id is not None and not isinstance(section_id, str):
            return _err("INVALID_ARGUMENT", "section_id must be a string when supplied.", "section_id")
        if max_chars is not None:
            if not _is_int(max_chars):
                return _err("INVALID_ARGUMENT", "max_chars must be a positive integer when supplied.", "max_chars")
            if max_chars < 1:
                return _err(
                    "INVALID_ARGUMENT",
                    f"max_chars must be at least 1; received {max_chars}.",
                    "max_chars",
                )

        if section_id is not None:
            selected = [section for section in doc.sections if section.section_id == section_id]
            if not selected:
                available = ", ".join(section.section_id for section in doc.sections)
                return _err(
                    "DOC_SECTION_NOT_FOUND",
                    "doc_id "
                    + doc_id
                    + " has no section '"
                    + section_id
                    + "'; available sections: "
                    + available
                    + ".",
                    "section_id",
                )
        else:
            selected = list(doc.sections)

        truncated = False
        sections: List[dict] = []
        for section in selected:
            body = section.body
            if max_chars is not None and len(body) > max_chars:
                body = body[:max_chars]
                truncated = True
            sections.append(
                {"section_id": section.section_id, "heading": section.heading, "body": body}
            )

        return {
            "doc_id": doc.doc_id,
            "title": doc.title,
            "product": doc.product,
            "doc_version": doc.doc_version,
            "sections": sections,
            "truncated": truncated,
        }

    @tool
    def describe_telemetry_schema(
        self,
        table: Optional[Literal["spans", "http_errors", "storage_metrics"]] = None,
    ) -> dict:
        """Describe the read-only telemetry tables, their columns and time conventions.

        Read-only metadata: nothing is persisted. Use it to write correct SQL, including
        the denormalized http_errors.request_count and p99_latency_ms columns (identical
        on both status rows of a bucket, so never summed across rows), the JSON-encoded
        spans.attributes column, and the UTC storage convention.

        Args:
            table: Optional single table to describe: spans, http_errors or
                storage_metrics; omitted describes all three.

        Returns:
            Dict with `tables` (name, row_count, columns of name/type/nullable/note),
            `window` (start, end, snapshot_end), `time_zone`, `slo_p99_latency_ms`,
            `incident_id` and `engine`.
        """
        if table is not None and table not in _ALLOWED_TABLES:
            return _err(
                "TABLE_NOT_FOUND",
                "Only spans, http_errors and storage_metrics are describable; received '"
                + str(table)
                + "'.",
                "table",
            )

        row_counts = {
            "spans": len(self.config.spans),
            "http_errors": len(self.config.http_errors),
            "storage_metrics": len(self.config.storage_metrics),
        }
        selected = _ALLOWED_TABLES if table is None else (table,)

        described: List[dict] = []
        for name in selected:
            described.append(
                {
                    "name": name,
                    "row_count": row_counts[name],
                    "columns": [
                        {
                            "name": column_name,
                            "type": column_type,
                            "nullable": nullable,
                            "note": note,
                        }
                        for column_name, column_type, nullable, note in _TABLE_COLUMNS[name]
                    ],
                }
            )

        return {
            "tables": described,
            "window": {
                "start": self.config.snapshot_window_start,
                "end": self.config.snapshot_end,
                "snapshot_end": self.config.snapshot_end,
            },
            "time_zone": {
                "name": self.config.time_zone.name,
                "offset": self.config.time_zone.utc_offset,
                "label": self.config.time_zone.label,
            },
            "incident_id": self.config.incident_id,
            "slo_p99_latency_ms": self.config.slo_p99_latency_ms,
            "engine": "sqlite 3.45.1",
        }


_ISO_TEXT_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})"
    r"(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,6}))?)?)?"
    r"(Z|[+-]\d{2}:\d{2})?$"
)
_MODIFIER_RE = re.compile(r"^([+-]?\d+)\s+(second|minute|hour|day|month|year)s?$", re.IGNORECASE)
_MONTH_LENGTHS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def _iso_ms(moment: datetime) -> str:
    """UTC ISO-8601 with millisecond precision and a trailing Z."""
    moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def _shift_months(moment: datetime, months: int) -> datetime:
    index = moment.month - 1 + months
    year = moment.year + index // 12
    month = index % 12 + 1
    length = _MONTH_LENGTHS[month - 1]
    if month == 2 and (year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)):
        length = 29
    return moment.replace(year=year, month=month, day=min(moment.day, length))


def _parse_sql_datetime(text: str) -> Optional[datetime]:
    match = _ISO_TEXT_RE.match(text)
    if not match:
        return None
    fraction = match.group(7) or ""
    zone = match.group(8)
    if zone in (None, "Z"):
        offset = timezone.utc
    else:
        sign = 1 if zone[0] == "+" else -1
        offset = timezone(sign * timedelta(hours=int(zone[1:3]), minutes=int(zone[4:6])))
    try:
        return datetime(
            int(match.group(1)),
            int(match.group(2)),
            int(match.group(3)),
            int(match.group(4) or 0),
            int(match.group(5) or 0),
            int(match.group(6) or 0),
            int((fraction + "000000")[:6]),
            tzinfo=offset,
        )
    except ValueError:
        return None


def _apply_modifier(moment: datetime, modifier: str) -> datetime:
    text = modifier.strip()
    if text.lower() == "utc":
        return moment.astimezone(timezone.utc)
    match = _MODIFIER_RE.match(text)
    if not match:
        raise ValueError(
            "datetime() accepts 'now', ISO-8601 text and signed second/minute/hour/day/"
            "month/year modifiers in this fixed snapshot"
        )
    amount = int(match.group(1))
    unit = match.group(2).lower()
    if unit == "year":
        return _shift_months(moment, amount * 12)
    if unit == "month":
        return _shift_months(moment, amount)
    return moment + timedelta(**{unit + "s": amount})


def _sql_datetime(*args: object) -> str:
    """Fixed-clock replacement for SQLite's datetime() inside the read-only view.

    'now' resolves to the snapshot instant 2026-08-18T15:00:00.000Z, and every result is
    rendered in the same UTC ISO-8601 millisecond TEXT form as the seeded start_time,
    window_start and metric_time columns, so a boundary filter such as
    start_time < datetime('now') keeps the whole 14:40:00Z-<15:00:00Z window.
    """
    if not args or args[0] is None:
        return _NOW_ISO
    first = str(args[0]).strip()
    if first.lower() == "now":
        moment = _NOW_INSTANT
    else:
        parsed = _parse_sql_datetime(first)
        if parsed is None:
            raise ValueError("datetime() accepts 'now' or ISO-8601 text in this fixed snapshot")
        moment = parsed
    for modifier in args[1:]:
        moment = _apply_modifier(moment, str(modifier))
    return _iso_ms(moment)


TOOL_CLASS = TraceSQLVault

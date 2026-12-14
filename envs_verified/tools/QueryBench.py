"""QueryBench: the analyst's query desk at Bellwether Data Workshop.

Mirrors DataShelf dataset versions, runs filtered row queries and grouped
aggregations pinned to exactly one dataset version, and saves each execution as
an immutable numbered query version with rows, grouping labels, counts and a
citeable SHA-256 checksum.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from functools import cmp_to_key
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Constants / static reference data
# ---------------------------------------------------------------------------

CASE_REFERENCE = "CASE-HAL-2026-Q2"
DATASET_V1 = "DSV-0001"
FOLDER_V1 = "FLD-0001"
SHIPMENTS_CSV_SHA = (
    "9f2c1a4e7b60d538f0a12c9e4b7d8a31c5e0f9b27d4a6c8e1f30b5d7a9c2e4f6"
)
STOPS_CSV_SHA = (
    "4b8e2d0a6f1c39e7b5d2a8f0c3e6b9d1a4f7c0e2b5d8a1f3c6e9b2d4a7f0c1e3"
)
TERMINALS_CSV_SHA = (
    "7d3f0b2e9a4c1f6d8b5e2a0c7f4d1b8e5a2c9f6d3b0e7a4c1f8d5b2e9a6c3f0d"
)

QUERY_KINDS = ["FILTERED_ROWS", "GROUPED_AGGREGATION"]
FILTER_OPERATORS = [
    "EQ",
    "NE",
    "LT",
    "LTE",
    "GT",
    "GTE",
    "IN",
    "NOT_IN",
    "BETWEEN",
    "IS_NULL",
    "IS_NOT_NULL",
]
AGGREGATE_FUNCTIONS = ["COUNT", "COUNT_DISTINCT", "SUM", "AVG", "MIN", "MAX"]
SORT_DIRECTIONS = ["ASC", "DESC"]
VERSION_STATES = ["SUCCEEDED", "FAILED", "VOID"]
STANDINGS = ["CURRENT", "SUPERSEDED", "VOID"]
DATASET_STATES = ["CURRENT", "SUPERSEDED"]
VOID_REASON_CODES = [
    "WRONG_DATASET_VERSION",
    "WRONG_CASE",
    "WRONG_FILTER",
    "DUPLICATE_QUERY",
    "OTHER",
]
EXECUTION_ERROR_CODES = [
    "SYNTAX_ERROR",
    "COLUMN_NOT_FOUND",
    "TYPE_MISMATCH",
    "INVALID_FUNCTION_ARGUMENT",
    "NOT_SUPPORTED",
]
REFUSAL_CODES = [
    "VALIDATION_ERROR",
    "CASE_MISMATCH",
    "DATASET_VERSION_NOT_FOUND",
    "DATASET_VERSION_SUPERSEDED",
    "DATASET_VERSION_ALREADY_RECORDED",
    "TABLE_NOT_FOUND",
    "QUERY_NOT_FOUND",
    "VERSION_NOT_FOUND",
    "QUERY_VOIDED",
    "RESULT_NOT_AVAILABLE",
    "LIMIT_EXCEEDED",
]
PAGE_SIZE_MIN = 1
PAGE_SIZE_MAX = 1000
PAGE_SIZE_DEFAULT = 1000
ROW_LIMIT_MAX = 10000
CHECKSUM_ALGORITHM = "SHA-256"
NULL_TOKEN = "\\N"
EMPTY_STRING_TOKEN = '""'
FIELD_SEPARATOR = "\u001f"
ROW_SEPARATOR = "\u000a"

NUMERIC_TYPES = ["int", "bigint", "double", "decimal"]
DATA_TYPES = [
    "string",
    "varchar",
    "int",
    "bigint",
    "double",
    "decimal",
    "date",
    "timestamp",
    "boolean",
]
UNITS = ["minutes", "pounds", "miles"]
BLANK_HANDLINGS = ["NULL", "EMPTY_STRING", "UNSPECIFIED"]

LOCAL_OFFSET = timezone(timedelta(hours=-5))


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


class ColumnDoc(BaseModel):
    name: str
    data_type: Literal[
        "string",
        "varchar",
        "int",
        "bigint",
        "double",
        "decimal",
        "date",
        "timestamp",
        "boolean",
    ]
    unit: Optional[Literal["minutes", "pounds", "miles"]] = None
    nullable: bool = True
    description: str = ""
    documented_values: Optional[List[str]] = None
    blank_handling: Literal["NULL", "EMPTY_STRING", "UNSPECIFIED"] = "UNSPECIFIED"


class TableSnapshot(BaseModel):
    table_name: str
    source_files: List[str] = Field(default_factory=list)
    row_count: int = 0
    columns: List[ColumnDoc] = Field(default_factory=list)
    rows: List[Dict[str, Optional[str]]] = Field(default_factory=list)


class DatasetVersionMirror(BaseModel):
    dataset_version_reference: str
    case_reference: str
    version_number: int
    published_at: str
    published_at_local: str
    state: Literal["CURRENT", "SUPERSEDED"] = "CURRENT"
    supersedes_version_reference: Optional[str] = None
    superseded_by_version_reference: Optional[str] = None
    supersedes_reason: Optional[str] = None
    source_folder_reference: str
    source_file_checksums: Dict[str, str] = Field(default_factory=dict)
    tables: List[TableSnapshot] = Field(default_factory=list)
    recorded_at: str


class FilterSpec(BaseModel):
    column: str
    operator: Literal[
        "EQ",
        "NE",
        "LT",
        "LTE",
        "GT",
        "GTE",
        "IN",
        "NOT_IN",
        "BETWEEN",
        "IS_NULL",
        "IS_NOT_NULL",
    ]
    values: List[str] = Field(default_factory=list)


class AggregateSpec(BaseModel):
    function: str
    column: str
    alias: str


class OrderSpec(BaseModel):
    column: str
    direction: Literal["ASC", "DESC"] = "ASC"


class QuerySpec(BaseModel):
    select_columns: List[str] = Field(default_factory=list)
    filters: List[FilterSpec] = Field(default_factory=list)
    group_by: List[str] = Field(default_factory=list)
    aggregates: List[AggregateSpec] = Field(default_factory=list)
    order_by: List[OrderSpec] = Field(default_factory=list)
    row_limit: int = ROW_LIMIT_MAX


class ResultColumn(BaseModel):
    name: str
    label: str
    data_type: str
    unit: Optional[str] = None
    nullable: bool = True


class QueryError(BaseModel):
    code: str
    message: str
    offending_column: Optional[str] = None
    offending_value: Optional[str] = None


class Query(BaseModel):
    query_reference: str
    case_reference: str
    purpose: str
    query_kind: Literal["FILTERED_ROWS", "GROUPED_AGGREGATION"]
    table_name: str
    current_version_number: Optional[int] = None
    latest_version_number: int = 0
    latest_dataset_version_reference: Optional[str] = None
    created_at: str


class QueryVersion(BaseModel):
    query_reference: str
    version_number: int
    supersedes_version_number: Optional[int] = None
    state: Literal["SUCCEEDED", "FAILED", "VOID"]
    standing: Optional[Literal["CURRENT", "SUPERSEDED", "VOID"]] = None
    superseded_by_version_number: Optional[int] = None
    superseded_reason: Optional[str] = None
    purpose: str = ""
    query_kind: Literal["FILTERED_ROWS", "GROUPED_AGGREGATION"]
    table_name: str
    dataset_version_reference: str
    dataset_version_number: int
    executed_statement: str = ""
    spec: QuerySpec = Field(default_factory=QuerySpec)
    effective_order_by: List[OrderSpec] = Field(default_factory=list)
    submitted_at: str = ""
    completed_at: str = ""
    completed_at_local: str = ""
    elapsed_ms: int = 0
    rows_scanned: int = 0
    columns: List[ResultColumn] = Field(default_factory=list)
    row_count: int = 0
    matched_row_count: Optional[int] = None
    group_count: Optional[int] = None
    grouping_labels: List[Dict[str, Optional[str]]] = Field(default_factory=list)
    truncated: bool = False
    checksum_algorithm: str = CHECKSUM_ALGORITHM
    checksum_value: Optional[str] = None
    rows: List[List[Optional[str]]] = Field(default_factory=list)
    error: Optional[QueryError] = None
    void_reason_code: Optional[str] = None
    void_note: Optional[str] = None
    voided_at: Optional[str] = None


class QueryEvent(BaseModel):
    event_reference: str
    event_type: Literal[
        "DATASET_VERSION_RECORDED",
        "DATASET_VERSION_SUPERSEDED",
        "QUERY_CREATED",
        "VERSION_SUCCEEDED",
        "VERSION_FAILED",
        "VERSION_SUPERSEDED",
        "VERSION_VOIDED",
    ]
    occurred_at: str
    occurred_at_local: str
    case_reference: str
    query_reference: Optional[str] = None
    version_number: Optional[int] = None
    dataset_version_reference: Optional[str] = None
    detail: str = ""


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    dataset_versions: Dict[str, DatasetVersionMirror] = Field(default_factory=dict)
    queries: Dict[str, Query] = Field(default_factory=dict)
    query_versions: Dict[str, QueryVersion] = Field(default_factory=dict)
    query_events: Dict[str, QueryEvent] = Field(default_factory=dict)
    query_seq: int = 0
    event_seq: int = 0


DATABASE_SCHEMA = [
    ColumnDoc,
    TableSnapshot,
    DatasetVersionMirror,
    FilterSpec,
    AggregateSpec,
    OrderSpec,
    QuerySpec,
    ResultColumn,
    QueryError,
    Query,
    QueryVersion,
    QueryEvent,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/dataset_versions",
        "/queries",
        "/query_versions",
        "/query_events",
    ],
    "advance": [],
    "protected": [
        "/dataset_versions/*/dataset_version_reference",
        "/dataset_versions/*/case_reference",
        "/dataset_versions/*/version_number",
        "/query_versions/*/query_reference",
        "/query_versions/*/version_number",
        "/query_versions/*/checksum_value",
        "/queries/*/query_reference",
        "/query_events/*/event_reference",
    ],
    "collections": {
        "/dataset_versions": {"key": "dataset_version_reference"},
        "/queries": {
            "key": "query_reference",
            "counter": "/query_seq",
            "counter_prefix": "QRY-",
        },
        "/query_events": {
            "key": "event_reference",
            "counter": "/event_seq",
            "counter_prefix": "EVT-",
        },
    },
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_instant(text: str) -> datetime:
    value = text.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("timestamp must carry a UTC offset")
    return parsed.astimezone(timezone.utc)


def _utc_z(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local(moment: datetime) -> str:
    return moment.astimezone(LOCAL_OFFSET).isoformat()


def _render(value: Optional[str]) -> str:
    if value is None:
        return NULL_TOKEN
    if value == "":
        return EMPTY_STRING_TOKEN
    return value


def _canonical_checksum(columns: List[ResultColumn], rows: List[List[Optional[str]]]) -> str:
    payload = [FIELD_SEPARATOR.join(col.label for col in columns)]
    for row in rows:
        payload.append(FIELD_SEPARATOR.join(_render(v) for v in row))
    return hashlib.sha256(ROW_SEPARATOR.join(payload).encode("utf-8")).hexdigest()


def _error(code: str, message: str, field: Optional[str] = None, **extra) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    body.update(extra)
    return {"error": body}


def _sort_key(value: Optional[str]):
    if value is None:
        return (1, "")
    return (0, value)


def _as_number(value: Optional[str]):
    if value is None:
        return None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not dec.is_finite():
        return None
    return dec


def _num_text(dec: Decimal) -> str:
    if dec == dec.to_integral_value():
        return str(int(dec))
    normalized = dec.normalize()
    return format(normalized, "f")


def _column_kind(col: ColumnDoc) -> str:
    if col.data_type in NUMERIC_TYPES:
        return "num"
    if col.data_type == "boolean":
        return "bool"
    return "str"


def _cmp_key(kind: str, text: str):
    if kind == "num":
        value = Decimal(str(text))
        if not value.is_finite():
            raise ValueError("non-finite number")
        return value
    if kind == "bool":
        return str(text).strip().lower() in ("true", "1")
    return text


def _cmp_rows(left, right, keys) -> int:
    for index, kind, direction in keys:
        a = left[index]
        b = right[index]
        if a is None and b is None:
            continue
        if a is None:
            return 1
        if b is None:
            return -1
        ka = _cmp_key(kind, a)
        kb = _cmp_key(kind, b)
        if ka == kb:
            continue
        outcome = -1 if ka < kb else 1
        return outcome if direction == "ASC" else -outcome
    return 0


def _sort_rows(rows: List[List[Optional[str]]], keys) -> List[List[Optional[str]]]:
    return sorted(rows, key=cmp_to_key(lambda a, b: _cmp_rows(a, b, keys)))


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


ColumnArg = Dict[str, Union[str, bool, None, List[str]]]
RowArg = Dict[str, Optional[str]]
TableArg = Dict[str, Union[str, int, List[str], List[ColumnArg], List[RowArg]]]
FilterArg = Dict[str, Union[str, List[str]]]
OrderArg = Dict[str, str]
AggregateArg = Dict[str, str]


def _serialize_columns(columns: List[ResultColumn]) -> List[dict]:
    return [col.model_dump() for col in columns]


def _mirror_public(mirror: DatasetVersionMirror) -> dict:
    return {
        "dataset_version_reference": mirror.dataset_version_reference,
        "case_reference": mirror.case_reference,
        "version_number": mirror.version_number,
        "state": mirror.state,
        "published_at": mirror.published_at,
        "published_at_local": mirror.published_at_local,
        "supersedes_version_reference": mirror.supersedes_version_reference,
        "superseded_by_version_reference": mirror.superseded_by_version_reference,
        "supersedes_reason": mirror.supersedes_reason,
        "source_folder_reference": mirror.source_folder_reference,
        "source_file_checksums": dict(mirror.source_file_checksums),
        "tables": [
            {
                "table_name": table.table_name,
                "row_count": table.row_count,
                "source_files": list(table.source_files),
                "columns": [col.model_dump() for col in table.columns],
            }
            for table in mirror.tables
        ],
        "recorded_at": mirror.recorded_at,
    }


def _version_public(version: QueryVersion, query: Query) -> dict:
    return {
        "query_reference": version.query_reference,
        "version_number": version.version_number,
        "supersedes_version_number": version.supersedes_version_number,
        "state": version.state,
        "standing": version.standing,
        "superseded_by_version_number": version.superseded_by_version_number,
        "superseded_reason": version.superseded_reason,
        "case_reference": query.case_reference,
        "purpose": version.purpose,
        "query_kind": version.query_kind,
        "table_name": version.table_name,
        "dataset_version_reference": version.dataset_version_reference,
        "dataset_version_number": version.dataset_version_number,
        "executed_statement": version.executed_statement,
        "spec": version.spec.model_dump(),
        "effective_order_by": [o.model_dump() for o in version.effective_order_by],
        "columns": _serialize_columns(version.columns),
        "row_count": version.row_count,
        "matched_row_count": version.matched_row_count,
        "group_count": version.group_count,
        "grouping_labels": [dict(label) for label in version.grouping_labels],
        "truncated": version.truncated,
        "checksum_algorithm": version.checksum_algorithm,
        "checksum_value": version.checksum_value,
        "rows_scanned": version.rows_scanned,
        "elapsed_ms": version.elapsed_ms,
        "submitted_at": version.submitted_at,
        "completed_at": version.completed_at,
        "completed_at_local": version.completed_at_local,
        "execution_error": version.error.model_dump() if version.error else None,
        "citeable": version.state == "SUCCEEDED" and version.standing == "CURRENT",
    }


def _event_public(event: QueryEvent) -> dict:
    return {
        "event_reference": event.event_reference,
        "event_type": event.event_type,
        "occurred_at": event.occurred_at,
        "occurred_at_local": event.occurred_at_local,
        "case_reference": event.case_reference,
        "query_reference": event.query_reference,
        "version_number": event.version_number,
        "dataset_version_reference": event.dataset_version_reference,
        "detail": event.detail,
    }


def _vkey(query_reference: str, version_number: int) -> str:
    return f"{query_reference}#{version_number}"


# ---------------------------------------------------------------------------
# Opening fixtures: DataShelf dataset version 1 for the Halverson engagement
# ---------------------------------------------------------------------------

SHIPMENT_COLUMNS = [
    ColumnDoc(
        name="shipment_id",
        data_type="string",
        unit=None,
        nullable=False,
        description="Client shipment identifier",
        documented_values=None,
        blank_handling="UNSPECIFIED",
    ),
    ColumnDoc(
        name="terminal_code",
        data_type="string",
        unit=None,
        nullable=False,
        description="Crossdock terminal code",
        documented_values=["DUL", "SUP", "CLQ"],
        blank_handling="UNSPECIFIED",
    ),
    ColumnDoc(
        name="reason_code",
        data_type="string",
        unit=None,
        nullable=True,
        description="Client exception reason code; blank when the client left it empty",
        documented_values=["WX", "DRV", "DOCK", "MECH", "CUST"],
        blank_handling="EMPTY_STRING",
    ),
    ColumnDoc(
        name="dwell_minutes",
        data_type="bigint",
        unit="minutes",
        nullable=False,
        description="Crossdock dwell, source unit minutes",
        documented_values=None,
        blank_handling="NULL",
    ),
    ColumnDoc(
        name="weight_lb",
        data_type="bigint",
        unit="pounds",
        nullable=True,
        description="Shipment weight in pounds",
        documented_values=None,
        blank_handling="NULL",
    ),
    ColumnDoc(
        name="distance_mi",
        data_type="bigint",
        unit="miles",
        nullable=True,
        description="Shipment distance in miles",
        documented_values=None,
        blank_handling="NULL",
    ),
    ColumnDoc(
        name="ship_date",
        data_type="date",
        unit=None,
        nullable=False,
        description="Shipment date (ISO 8601 calendar date)",
        documented_values=None,
        blank_handling="UNSPECIFIED",
    ),
]

STOP_COLUMNS = [
    ColumnDoc(
        name="stop_id",
        data_type="string",
        unit=None,
        nullable=False,
        description="Stop event identifier",
        documented_values=None,
        blank_handling="UNSPECIFIED",
    ),
    ColumnDoc(
        name="shipment_id",
        data_type="string",
        unit=None,
        nullable=False,
        description="Shipment the stop belongs to",
        documented_values=None,
        blank_handling="UNSPECIFIED",
    ),
    ColumnDoc(
        name="terminal_code",
        data_type="string",
        unit=None,
        nullable=False,
        description="Terminal where the stop happened",
        documented_values=["DUL", "SUP", "CLQ"],
        blank_handling="UNSPECIFIED",
    ),
    ColumnDoc(
        name="stop_type",
        data_type="string",
        unit=None,
        nullable=False,
        description="Stop type: ARRIVE, DEPART, LOAD, UNLOAD",
        documented_values=["ARRIVE", "DEPART", "LOAD", "UNLOAD"],
        blank_handling="UNSPECIFIED",
    ),
    ColumnDoc(
        name="stop_at",
        data_type="timestamp",
        unit=None,
        nullable=False,
        description="Stop instant (ISO 8601 UTC)",
        documented_values=None,
        blank_handling="UNSPECIFIED",
    ),
]

TERMINAL_COLUMNS = [
    ColumnDoc(
        name="terminal_code",
        data_type="string",
        unit=None,
        nullable=False,
        description="Terminal code",
        documented_values=["DUL", "SUP", "CLQ"],
        blank_handling="UNSPECIFIED",
    ),
    ColumnDoc(
        name="terminal_name",
        data_type="string",
        unit=None,
        nullable=False,
        description="Terminal city name",
        documented_values=None,
        blank_handling="UNSPECIFIED",
    ),
    ColumnDoc(
        name="time_zone",
        data_type="string",
        unit=None,
        nullable=False,
        description="Terminal local time zone",
        documented_values=["America/Chicago"],
        blank_handling="UNSPECIFIED",
    ),
]


def _shipment_rows() -> List[Dict[str, Optional[str]]]:
    """Deterministic opening shipment rows for Q2 2026 (2026-04-01..2026-06-30)."""
    rows: List[Dict[str, Optional[str]]] = []
    spec = [
        # (terminal, reason, dwell_minutes, weight_lb, distance_mi, count, start_day)
        ("DUL", "WX", 145, 18200, 210, 4, 1),
        ("DUL", "DRV", 92, 12400, 145, 3, 6),
        ("DUL", "DOCK", 210, 26500, 320, 3, 11),
        ("DUL", "MECH", 388, 9800, 88, 2, 16),
        ("DUL", "CUST", 264, 31000, 410, 2, 21),
        ("DUL", "", 118, 15100, 176, 3, 26),
        ("SUP", "WX", 168, 22400, 265, 3, 2),
        ("SUP", "DRV", 104, 11200, 132, 3, 8),
        ("SUP", "DOCK", 246, 28700, 355, 2, 14),
        ("SUP", "MECH", 402, 10500, 96, 2, 19),
        ("SUP", "CUST", 288, 33800, 448, 2, 24),
        ("SUP", "", 131, 16800, 198, 2, 29),
        ("CLQ", "WX", 122, 9600, 84, 3, 3),
        ("CLQ", "DRV", 78, 8900, 72, 2, 9),
        ("CLQ", "DOCK", 188, 19300, 240, 3, 15),
        ("CLQ", "MECH", 344, 7400, 65, 2, 20),
        ("CLQ", "CUST", 232, 25600, 310, 2, 25),
        ("CLQ", "", 96, 11400, 118, 2, 30),
    ]
    seq = 0
    for terminal, reason, dwell, weight, dist, count, start in spec:
        for offset in range(count):
            seq += 1
            day = start + offset * 5
            month = 4 + (day - 1) // 30
            dom = (day - 1) % 30 + 1
            rows.append(
                {
                    "shipment_id": f"SHP-{seq:04d}",
                    "terminal_code": terminal,
                    "reason_code": reason,
                    "dwell_minutes": str(dwell + offset * 7),
                    "weight_lb": str(weight + offset * 250),
                    "distance_mi": str(dist + offset * 11),
                    "ship_date": f"2026-{month:02d}-{dom:02d}",
                }
            )
    return rows


def _stop_rows(shipments: List[Dict[str, Optional[str]]]) -> List[Dict[str, Optional[str]]]:
    rows: List[Dict[str, Optional[str]]] = []
    for shipment in shipments[:12]:
        rows.append(
            {
                "stop_id": f"STP-{len(rows) + 1:04d}",
                "shipment_id": shipment["shipment_id"],
                "terminal_code": shipment["terminal_code"],
                "stop_type": "ARRIVE",
                "stop_at": f"{shipment['ship_date']}T13:05:00Z",
            }
        )
        rows.append(
            {
                "stop_id": f"STP-{len(rows) + 1:04d}",
                "shipment_id": shipment["shipment_id"],
                "terminal_code": shipment["terminal_code"],
                "stop_type": "DEPART",
                "stop_at": f"{shipment['ship_date']}T15:30:00Z",
            }
        )
    return rows


def _opening_shipments() -> List[Dict[str, Optional[str]]]:
    return _shipment_rows()


def _opening_stops() -> List[Dict[str, Optional[str]]]:
    return _stop_rows(_opening_shipments())


def _opening_terminals() -> List[Dict[str, Optional[str]]]:
    return [
        {"terminal_code": "DUL", "terminal_name": "Duluth", "time_zone": "America/Chicago"},
        {"terminal_code": "SUP", "terminal_name": "Superior", "time_zone": "America/Chicago"},
        {"terminal_code": "CLQ", "terminal_name": "Cloquet", "time_zone": "America/Chicago"},
    ]


def _opening_dataset_version() -> DatasetVersionMirror:
    shipments = _opening_shipments()
    stops = _opening_stops()
    terminals = _opening_terminals()
    return DatasetVersionMirror(
        dataset_version_reference=DATASET_V1,
        case_reference=CASE_REFERENCE,
        version_number=1,
        published_at="2026-07-20T13:40:00Z",
        published_at_local="2026-07-20T08:40:00-05:00",
        state="CURRENT",
        supersedes_version_reference=None,
        superseded_by_version_reference=None,
        supersedes_reason=None,
        source_folder_reference=FOLDER_V1,
        source_file_checksums={
            "shipments.csv": SHIPMENTS_CSV_SHA,
            "stops.csv": STOPS_CSV_SHA,
            "terminals.csv": TERMINALS_CSV_SHA,
        },
        tables=[
            TableSnapshot(
                table_name="shipments",
                source_files=["shipments.csv"],
                row_count=len(shipments),
                columns=SHIPMENT_COLUMNS,
                rows=shipments,
            ),
            TableSnapshot(
                table_name="stops",
                source_files=["stops.csv"],
                row_count=len(stops),
                columns=STOP_COLUMNS,
                rows=stops,
            ),
            TableSnapshot(
                table_name="terminals",
                source_files=["terminals.csv"],
                row_count=len(terminals),
                columns=TERMINAL_COLUMNS,
                rows=terminals,
            ),
        ],
        recorded_at="2026-07-20T14:00:00Z",
    )


def _initial_state() -> dict:
    mirror = _opening_dataset_version()
    return {
        "current_time": "2026-07-20T14:00:00+00:00",
        "dataset_versions": {mirror.dataset_version_reference: mirror.model_dump()},
        "queries": {},
        "query_versions": {},
        "query_events": {},
        "query_seq": 0,
        "event_seq": 0,
    }


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class QueryBench:
    """The analyst's query desk: pinned, versioned, checksummed result sets."""

    def __init__(self, config: dict) -> None:
        if not config:
            config = _initial_state()
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_parts(self) -> tuple:
        moment = self._now()
        return _utc_z(moment), _local(moment)

    def _next_event_ref(self) -> str:
        self.config.event_seq += 1
        return f"EVT-{self.config.event_seq:04d}"

    def _peek_query_ref(self) -> tuple:
        """Return (next free query reference, sequence) without touching state."""
        taken = set(self.config.queries.keys())
        seq = self.config.query_seq
        while True:
            seq += 1
            candidate = f"QRY-{seq:04d}"
            if candidate not in taken:
                return candidate, seq

    def _record_event(
        self,
        event_type: str,
        case_reference: str,
        detail: str,
        query_reference: Optional[str] = None,
        version_number: Optional[int] = None,
        dataset_version_reference: Optional[str] = None,
        occurred_at: Optional[str] = None,
    ) -> None:
        reference = self._next_event_ref()
        now_utc, now_local = self._now_parts()
        self.config.query_events[reference] = QueryEvent(
            event_reference=reference,
            event_type=event_type,
            occurred_at=occurred_at or now_utc,
            occurred_at_local=now_local,
            case_reference=case_reference,
            query_reference=query_reference,
            version_number=version_number,
            dataset_version_reference=dataset_version_reference,
            detail=detail,
        )

    def _current_version(self, query: Query) -> Optional[QueryVersion]:
        if query.current_version_number is None:
            return None
        return self.config.query_versions.get(
            _vkey(query.query_reference, query.current_version_number)
        )

    def _latest_version(self, query: Query) -> Optional[QueryVersion]:
        if not query.latest_version_number:
            return None
        return self.config.query_versions.get(
            _vkey(query.query_reference, query.latest_version_number)
        )

    def _table(self, mirror: DatasetVersionMirror, table_name: str):
        for table in mirror.tables:
            if table.table_name == table_name:
                return table
        return None

    def _columns_by_name(self, table: TableSnapshot) -> Dict[str, ColumnDoc]:
        return {col.name: col for col in table.columns}

    def _resolve_pin(self, case_reference: str, dataset_version_reference: str):
        mirror = self.config.dataset_versions.get(dataset_version_reference)
        if mirror is None:
            return None, _error(
                "DATASET_VERSION_NOT_FOUND",
                f"No dataset version {dataset_version_reference} is mirrored.",
                "dataset_version_reference",
            )
        if mirror.case_reference != case_reference:
            return None, _error(
                "CASE_MISMATCH",
                (
                    f"Dataset version {dataset_version_reference} belongs to case "
                    f"{mirror.case_reference}, not {case_reference}."
                ),
                "case_reference",
            )
        if mirror.state != "CURRENT":
            return None, _error(
                "DATASET_VERSION_SUPERSEDED",
                (
                    f"Dataset version {dataset_version_reference} is {mirror.state}"
                    + (
                        f" by {mirror.superseded_by_version_reference}"
                        if mirror.superseded_by_version_reference
                        else ""
                    )
                    + "; pin the query to the case's current version."
                ),
                "dataset_version_reference",
            )
        return mirror, None

    # -- argument shape helpers --------------------------------------------

    def _str_list(self, raw, field: str, allow_empty: bool = True):
        if raw is None:
            if allow_empty:
                return [], None
            return None, _error("VALIDATION_ERROR", f"{field} is required.", field)
        if not isinstance(raw, list):
            return None, _error(
                "VALIDATION_ERROR", f"{field} must be an array of column names.", field
            )
        cleaned: List[str] = []
        for index, item in enumerate(raw):
            if not isinstance(item, str) or item == "":
                return None, _error(
                    "VALIDATION_ERROR",
                    f"{field}[{index}] must be a non-empty string.",
                    field,
                )
            cleaned.append(item)
        if not cleaned and not allow_empty:
            return None, _error(
                "VALIDATION_ERROR", f"{field} must name at least one column.", field
            )
        return cleaned, None

    def _int_arg(self, value, field: str, minimum: int, maximum: int, code: str):
        if isinstance(value, bool) or not isinstance(value, int):
            return None, _error(
                code,
                f"{field} must be an integer between {minimum} and {maximum}.",
                field,
            )
        if value < minimum or value > maximum:
            return None, _error(
                code,
                f"{field} must be between {minimum} and {maximum}; got {value}.",
                field,
            )
        return value, None

    # -- spec parsing -------------------------------------------------------

    def _parse_filters(self, raw, cols: Dict[str, ColumnDoc]):
        """Return (filters, engine_error, refusal)."""
        if raw is None:
            return [], None, None
        if not isinstance(raw, list):
            return None, None, _error(
                "VALIDATION_ERROR",
                "filters must be an array of predicate objects {column, operator, values}.",
                "filters",
            )
        parsed: List[FilterSpec] = []
        available = ", ".join(cols.keys())
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                return None, None, _error(
                    "VALIDATION_ERROR",
                    f"filters[{index}] must be an object with column, operator and values.",
                    "filters",
                )
            column = item.get("column")
            operator = item.get("operator")
            values = item.get("values", [])
            if not isinstance(column, str) or column == "":
                return None, None, _error(
                    "VALIDATION_ERROR",
                    f"filters[{index}].column must be a non-empty string.",
                    "filters",
                )
            if not isinstance(operator, str) or operator == "":
                return None, None, _error(
                    "VALIDATION_ERROR",
                    f"filters[{index}].operator must be a non-empty string.",
                    "filters",
                )
            if values is None:
                values = []
            if not isinstance(values, list):
                return None, None, _error(
                    "VALIDATION_ERROR",
                    f"filters[{index}].values must be an array of strings.",
                    "filters",
                )
            cleaned: List[str] = []
            for value in values:
                if not isinstance(value, str):
                    return None, None, _error(
                        "VALIDATION_ERROR",
                        (
                            f"filters[{index}].values must contain only strings; "
                            f"got {json.dumps(value)}."
                        ),
                        "filters",
                    )
                cleaned.append(value)
            if operator not in FILTER_OPERATORS:
                return None, QueryError(
                    code="SYNTAX_ERROR",
                    message=(
                        f"Filter operator {operator} is not supported; use one of "
                        f"{', '.join(FILTER_OPERATORS)}."
                    ),
                    offending_value=operator,
                ), None
            col = cols.get(column)
            if col is None:
                return None, QueryError(
                    code="COLUMN_NOT_FOUND",
                    message=f"Column {column} does not exist; available columns: {available}.",
                    offending_column=column,
                ), None
            if operator in ("IS_NULL", "IS_NOT_NULL"):
                if cleaned:
                    return None, QueryError(
                        code="SYNTAX_ERROR",
                        message=f"{operator} on {column} takes no values.",
                        offending_column=column,
                    ), None
            elif operator == "BETWEEN":
                if len(cleaned) != 2:
                    return None, QueryError(
                        code="SYNTAX_ERROR",
                        message=f"BETWEEN on {column} takes exactly two values [low, high].",
                        offending_column=column,
                    ), None
            elif operator in ("IN", "NOT_IN"):
                if len(cleaned) < 1:
                    return None, QueryError(
                        code="SYNTAX_ERROR",
                        message=f"{operator} on {column} needs at least one value.",
                        offending_column=column,
                    ), None
            else:
                if len(cleaned) != 1:
                    return None, QueryError(
                        code="SYNTAX_ERROR",
                        message=f"{operator} on {column} takes exactly one value.",
                        offending_column=column,
                    ), None
            kind = _column_kind(col)
            for value in cleaned:
                try:
                    _cmp_key(kind, value)
                except (InvalidOperation, ValueError):
                    return None, QueryError(
                        code="TYPE_MISMATCH",
                        message=(
                            f"Value {value} cannot be compared with {col.data_type} "
                            f"column {column}."
                        ),
                        offending_column=column,
                        offending_value=value,
                    ), None
            parsed.append(FilterSpec(column=column, operator=operator, values=cleaned))
        return parsed, None, None

    def _parse_order(self, raw, allowed: List[str], cols: Dict[str, ColumnDoc]):
        if raw is None:
            return [], None, None
        if not isinstance(raw, list):
            return None, None, _error(
                "VALIDATION_ERROR",
                "order_by must be an array of {column, direction} objects.",
                "order_by",
            )
        parsed: List[OrderSpec] = []
        seen: List[str] = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                return None, None, _error(
                    "VALIDATION_ERROR",
                    f"order_by[{index}] must be an object with column and direction.",
                    "order_by",
                )
            column = item.get("column")
            direction = item.get("direction", "ASC")
            if not isinstance(column, str) or column == "":
                return None, None, _error(
                    "VALIDATION_ERROR",
                    f"order_by[{index}].column must be a non-empty string.",
                    "order_by",
                )
            if not isinstance(direction, str):
                return None, None, _error(
                    "VALIDATION_ERROR",
                    f"order_by[{index}].direction must be ASC or DESC.",
                    "order_by",
                )
            if direction not in SORT_DIRECTIONS:
                return None, QueryError(
                    code="SYNTAX_ERROR",
                    message=f"Sort direction {direction} is not supported; use ASC or DESC.",
                    offending_value=direction,
                ), None
            if column in seen:
                return None, QueryError(
                    code="SYNTAX_ERROR",
                    message=f"Column {column} appears more than once in order_by.",
                    offending_column=column,
                ), None
            if column not in allowed:
                if column not in cols:
                    return None, QueryError(
                        code="COLUMN_NOT_FOUND",
                        message=(
                            f"Column {column} does not exist; available columns: "
                            f"{', '.join(cols.keys())}."
                        ),
                        offending_column=column,
                    ), None
                return None, QueryError(
                    code="SYNTAX_ERROR",
                    message=(
                        f"order_by column {column} is not part of the result; "
                        f"orderable names: {', '.join(allowed)}."
                    ),
                    offending_column=column,
                ), None
            seen.append(column)
            parsed.append(OrderSpec(column=column, direction=direction))
        return parsed, None, None

    # -- spec validation ---------------------------------------------------

    def _validate_filtered_spec(self, spec: QuerySpec, cols: Dict[str, ColumnDoc]):
        if not spec.select_columns:
            return QueryError(
                code="SYNTAX_ERROR",
                message="select_columns must name at least one column of the pinned table.",
            )
        seen: List[str] = []
        for name in spec.select_columns:
            if name in seen:
                return QueryError(
                    code="SYNTAX_ERROR",
                    message=f"Column {name} is selected more than once.",
                    offending_column=name,
                )
            if name not in cols:
                return QueryError(
                    code="COLUMN_NOT_FOUND",
                    message=(
                        f"Column {name} does not exist; available columns: "
                        f"{', '.join(cols.keys())}."
                    ),
                    offending_column=name,
                )
            seen.append(name)
        return None

    def _validate_grouped_spec(self, spec: QuerySpec, cols: Dict[str, ColumnDoc]):
        if not spec.group_by:
            return QueryError(
                code="SYNTAX_ERROR", message="group_by must name at least one column."
            )
        seen: List[str] = []
        for name in spec.group_by:
            if name in seen:
                return QueryError(
                    code="SYNTAX_ERROR",
                    message=f"Column {name} is grouped more than once.",
                    offending_column=name,
                )
            if name not in cols:
                return QueryError(
                    code="COLUMN_NOT_FOUND",
                    message=(
                        f"Column {name} does not exist; available columns: "
                        f"{', '.join(cols.keys())}."
                    ),
                    offending_column=name,
                )
            seen.append(name)
        if not spec.aggregates:
            return QueryError(
                code="SYNTAX_ERROR",
                message="aggregates must name at least one aggregate expression.",
            )
        aliases: List[str] = list(spec.group_by)
        for agg in spec.aggregates:
            function = agg.function
            if function not in AGGREGATE_FUNCTIONS:
                return QueryError(
                    code="NOT_SUPPORTED",
                    message=(
                        f"Aggregate function {function} is not supported by QueryBench; "
                        f"supported functions are {', '.join(AGGREGATE_FUNCTIONS)}. "
                        "Medians and percentiles are computed in CalcDesk."
                    ),
                    offending_value=function,
                )
            if not agg.alias:
                return QueryError(
                    code="SYNTAX_ERROR",
                    message="Every aggregate needs a non-empty alias.",
                )
            if agg.alias in aliases:
                return QueryError(
                    code="SYNTAX_ERROR",
                    message=f"Result name {agg.alias} is used more than once.",
                    offending_value=agg.alias,
                )
            if agg.column == "*":
                if function == "COUNT":
                    aliases.append(agg.alias)
                    continue
                return QueryError(
                    code="INVALID_FUNCTION_ARGUMENT",
                    message=(
                        f"{function}(*) is not a valid aggregate argument; "
                        "only COUNT accepts *."
                    ),
                    offending_value=f"{function}(*)",
                )
            if agg.column not in cols:
                return QueryError(
                    code="COLUMN_NOT_FOUND",
                    message=(
                        f"Column {agg.column} does not exist; available columns: "
                        f"{', '.join(cols.keys())}."
                    ),
                    offending_column=agg.column,
                )
            if function in ("SUM", "AVG", "MIN", "MAX"):
                if _column_kind(cols[agg.column]) != "num":
                    return QueryError(
                        code="TYPE_MISMATCH",
                        message=(
                            f"{function} needs a numeric column; {agg.column} is "
                            f"{cols[agg.column].data_type}."
                        ),
                        offending_column=agg.column,
                    )
            aliases.append(agg.alias)
        return None

    # -- execution engine ---------------------------------------------------

    def _filter_matches(self, row: RowArg, filters: List[FilterSpec], cols: Dict[str, ColumnDoc]) -> bool:
        for item in filters:
            kind = _column_kind(cols[item.column])
            raw = row.get(item.column)
            operator = item.operator
            values = item.values
            if operator == "IS_NULL":
                if raw is not None:
                    return False
                continue
            if operator == "IS_NOT_NULL":
                if raw is None:
                    return False
                continue
            if raw is None:
                return False
            if operator == "EQ":
                if raw != values[0]:
                    return False
                continue
            if operator == "NE":
                if raw == values[0]:
                    return False
                continue
            if operator == "IN":
                if raw not in values:
                    return False
                continue
            if operator == "NOT_IN":
                if raw in values:
                    return False
                continue
            actual = _cmp_key(kind, raw)
            if operator == "BETWEEN":
                low = _cmp_key(kind, values[0])
                high = _cmp_key(kind, values[1])
                if not (low <= actual <= high):
                    return False
                continue
            target = _cmp_key(kind, values[0])
            if operator == "LT" and not actual < target:
                return False
            if operator == "LTE" and not actual <= target:
                return False
            if operator == "GT" and not actual > target:
                return False
            if operator == "GTE" and not actual >= target:
                return False
        return True

    def _compile_statement(
        self,
        spec: QuerySpec,
        kind: str,
        table_name: str,
        order: List[OrderSpec],
    ) -> str:
        if kind == "FILTERED_ROWS":
            select_text = ", ".join(spec.select_columns)
        else:
            parts = list(spec.group_by)
            for agg in spec.aggregates:
                if agg.function == "COUNT_DISTINCT":
                    parts.append(f"count(DISTINCT {agg.column}) AS {agg.alias}")
                else:
                    parts.append(f"{agg.function.lower()}({agg.column}) AS {agg.alias}")
            select_text = ", ".join(parts)
        statement = f"SELECT {select_text} FROM {table_name}"
        clauses: List[str] = []
        for item in spec.filters:
            if item.operator == "IS_NULL":
                clauses.append(f"{item.column} IS NULL")
            elif item.operator == "IS_NOT_NULL":
                clauses.append(f"{item.column} IS NOT NULL")
            elif item.operator == "BETWEEN":
                clauses.append(
                    f"{item.column} BETWEEN {_sql_literal(item.values[0])} "
                    f"AND {_sql_literal(item.values[1])}"
                )
            elif item.operator in ("IN", "NOT_IN"):
                keyword = "IN" if item.operator == "IN" else "NOT IN"
                rendered = ", ".join(_sql_literal(v) for v in item.values)
                clauses.append(f"{item.column} {keyword} ({rendered})")
            elif item.operator == "EQ":
                clauses.append(f"{item.column} = {_sql_literal(item.values[0])}")
            elif item.operator == "NE":
                clauses.append(f"{item.column} <> {_sql_literal(item.values[0])}")
            elif item.operator == "LT":
                clauses.append(f"{item.column} < {_sql_literal(item.values[0])}")
            elif item.operator == "LTE":
                clauses.append(f"{item.column} <= {_sql_literal(item.values[0])}")
            elif item.operator == "GT":
                clauses.append(f"{item.column} > {_sql_literal(item.values[0])}")
            elif item.operator == "GTE":
                clauses.append(f"{item.column} >= {_sql_literal(item.values[0])}")
        if clauses:
            statement += " WHERE " + " AND ".join(clauses)
        if kind == "GROUPED_AGGREGATION":
            positions = ", ".join(str(i + 1) for i in range(len(spec.group_by)))
            statement += f" GROUP BY {positions}"
        if order:
            rendered = ", ".join(f"{o.column} {o.direction}" for o in order)
            statement += f" ORDER BY {rendered}"
        statement += f" LIMIT {spec.row_limit}"
        return statement

    def _aggregate_value(
        self, function: str, column: str, group_rows: List[RowArg], col: Optional[ColumnDoc]
    ) -> Optional[str]:
        if function == "COUNT" and column == "*":
            return str(len(group_rows))
        values = [row.get(column) for row in group_rows]
        present = [v for v in values if v is not None]
        if function == "COUNT":
            return str(len(present))
        if function == "COUNT_DISTINCT":
            distinct: List[str] = []
            for value in present:
                if value not in distinct:
                    distinct.append(value)
            return str(len(distinct))
        numbers = [_as_number(v) for v in present]
        numbers = [n for n in numbers if n is not None]
        if not numbers:
            return None
        if function == "SUM":
            return _num_text(sum(numbers, Decimal(0)))
        if function == "AVG":
            total = sum(numbers, Decimal(0))
            return _num_text((total / Decimal(len(numbers))).quantize(
                Decimal("0.000001"), rounding=ROUND_HALF_UP
            ))
        if function == "MIN":
            return _num_text(min(numbers))
        return _num_text(max(numbers))

    def _execute_version(
        self,
        mirror: DatasetVersionMirror,
        table: TableSnapshot,
        query: Query,
        spec: QuerySpec,
        kind: str,
        version_number: int,
        purpose: str,
        supersedes: Optional[int],
    ) -> QueryVersion:
        cols = self._columns_by_name(table)
        now_utc, now_local = self._now_parts()
        base = dict(
            query_reference=query.query_reference,
            version_number=version_number,
            supersedes_version_number=supersedes,
            purpose=purpose,
            query_kind=kind,
            table_name=table.table_name,
            dataset_version_reference=mirror.dataset_version_reference,
            dataset_version_number=mirror.version_number,
            spec=spec.model_copy(deep=True),
            submitted_at=now_utc,
            completed_at=now_utc,
            completed_at_local=now_local,
            rows_scanned=len(table.rows),
        )

        def failed(err: QueryError) -> QueryVersion:
            return QueryVersion(
                state="FAILED",
                standing=None,
                error=err,
                elapsed_ms=1,
                **base,
            )

        if kind == "FILTERED_ROWS":
            problem = self._validate_filtered_spec(spec, cols)
            allowed = list(spec.select_columns)
        else:
            problem = self._validate_grouped_spec(spec, cols)
            allowed = list(spec.group_by) + [a.alias for a in spec.aggregates]
        if problem is not None:
            return failed(problem)

        filters, filter_error, filter_refusal = self._parse_filters(
            [item.model_dump() for item in spec.filters], cols
        )
        if filter_refusal is not None:
            return failed(
                QueryError(
                    code="SYNTAX_ERROR",
                    message=filter_refusal["error"]["message"],
                )
            )
        if filter_error is not None:
            return failed(filter_error)

        order, order_error, order_refusal = self._parse_order(
            [item.model_dump() for item in spec.order_by], allowed, cols
        )
        if order_refusal is not None:
            return failed(QueryError(code="SYNTAX_ERROR", message=order_refusal["error"]["message"]))
        if order_error is not None:
            return failed(order_error)
        if not order:
            if kind == "FILTERED_ROWS":
                order = [OrderSpec(column=name, direction="ASC") for name in spec.select_columns]
            else:
                order = [OrderSpec(column=name, direction="ASC") for name in spec.group_by]

        for row in table.rows:
            for name, col in cols.items():
                cell = row.get(name)
                if cell is None:
                    continue
                try:
                    _cmp_key(_column_kind(col), cell)
                except (InvalidOperation, ValueError):
                    return failed(
                        QueryError(
                            code="TYPE_MISMATCH",
                            message=(
                                f"Table {table.table_name} of dataset version "
                                f"{mirror.dataset_version_reference} holds {cell!r} in "
                                f"column {name}, which cannot be read as {col.data_type}."
                            ),
                            offending_column=name,
                            offending_value=str(cell),
                        )
                    )

        try:
            matched = [
                row for row in table.rows if self._filter_matches(row, filters, cols)
            ]
        except (InvalidOperation, ValueError):
            return failed(
                QueryError(
                    code="TYPE_MISMATCH",
                    message=(
                        f"Table {table.table_name} of dataset version "
                        f"{mirror.dataset_version_reference} holds a value that cannot be "
                        "compared with its documented column type."
                    ),
                )
            )

        if kind == "FILTERED_ROWS":
            result_columns = [
                ResultColumn(
                    name=name,
                    label=name,
                    data_type=cols[name].data_type,
                    unit=cols[name].unit,
                    nullable=cols[name].nullable,
                )
                for name in spec.select_columns
            ]
            matched_count = len(matched)
            truncated = matched_count > spec.row_limit
            keys = [
                (spec.select_columns.index(o.column), _column_kind(cols[o.column]), o.direction)
                for o in order
            ]
            rows = [[row.get(name) for name in spec.select_columns] for row in matched]
            rows = _sort_rows(rows, keys)[: spec.row_limit]
            labels: List[Dict[str, Optional[str]]] = []
            group_count = None
        else:
            result_columns = [
                ResultColumn(
                    name=name,
                    label=name,
                    data_type=cols[name].data_type,
                    unit=cols[name].unit,
                    nullable=cols[name].nullable,
                )
                for name in spec.group_by
            ]
            for agg in spec.aggregates:
                if agg.column == "*":
                    result_columns.append(
                        ResultColumn(
                            name=agg.alias,
                            label=agg.alias,
                            data_type="bigint",
                            unit=None,
                            nullable=False,
                        )
                    )
                    continue
                source = cols[agg.column]
                if agg.function == "COUNT":
                    data_type = "bigint"
                elif agg.function == "COUNT_DISTINCT":
                    data_type = "bigint"
                elif agg.function == "AVG":
                    data_type = "double"
                else:
                    data_type = source.data_type
                result_columns.append(
                    ResultColumn(
                        name=agg.alias,
                        label=agg.alias,
                        data_type=data_type,
                        unit=source.unit,
                        nullable=agg.function not in ("COUNT", "COUNT_DISTINCT"),
                    )
                )
            groups: Dict[tuple, List[RowArg]] = {}
            order_keys: List[tuple] = []
            for row in matched:
                key = tuple(row.get(name) for name in spec.group_by)
                if key not in groups:
                    groups[key] = []
                    order_keys.append(key)
                groups[key].append(row)
            group_count = len(order_keys)
            truncated = group_count > spec.row_limit
            combined: List[List[Optional[str]]] = []
            for key in order_keys:
                members = groups[key]
                line: List[Optional[str]] = list(key)
                for agg in spec.aggregates:
                    source = None if agg.column == "*" else cols[agg.column]
                    line.append(self._aggregate_value(agg.function, agg.column, members, source))
                combined.append(line)
            label_of: Dict[tuple, Dict[str, Optional[str]]] = {
                key: {name: key[i] for i, name in enumerate(spec.group_by)} for key in order_keys
            }
            positions = {col.label: index for index, col in enumerate(result_columns)}
            keys = [
                (positions[o.column], _column_kind(
                    cols[o.column] if o.column in cols else ColumnDoc(
                        name=o.column,
                        data_type=(
                            "bigint"
                            if result_columns[positions[o.column]].data_type == "bigint"
                            else result_columns[positions[o.column]].data_type
                        ),
                    )
                ), o.direction)
                for o in order
            ]
            combined = _sort_rows(combined, keys)
            rows = combined[: spec.row_limit]
            labels = [dict(label_of[tuple(row[: len(spec.group_by)])]) for row in rows]
            matched_count = None

        checksum = _canonical_checksum(result_columns, rows)
        elapsed = 1 + len(rows)
        return QueryVersion(
            state="SUCCEEDED",
            standing="CURRENT",
            effective_order_by=order,
            executed_statement=self._compile_statement(
                spec, kind, table.table_name, order
            ),
            columns=result_columns,
            row_count=len(rows),
            matched_row_count=matched_count,
            group_count=group_count,
            grouping_labels=labels,
            truncated=truncated,
            checksum_algorithm=CHECKSUM_ALGORITHM,
            checksum_value=checksum,
            rows=rows,
            elapsed_ms=elapsed,
            **base,
        )

    # -- commit helpers -----------------------------------------------------

    def _require_query(self, query_reference: str):
        query = self.config.queries.get(query_reference)
        if query is None:
            return None, _error(
                "QUERY_NOT_FOUND",
                f"No query {query_reference} exists on this desk.",
                "query_reference",
            )
        return query, None

    def _require_version(self, query_reference: str, version_number: int):
        query, refusal = self._require_query(query_reference)
        if refusal is not None:
            return None, None, refusal
        version = self.config.query_versions.get(_vkey(query_reference, version_number))
        if version is None:
            return query, None, _error(
                "VERSION_NOT_FOUND",
                (
                    f"Query {query_reference} has no version {version_number}; latest "
                    f"version is {query.latest_version_number}."
                ),
                "version_number",
            )
        return query, version, None

    def _install_version(
        self, query: Query, version: QueryVersion, supersede_reason: str
    ) -> None:
        if version.state == "SUCCEEDED":
            previous = self._current_version(query)
            if previous is not None and previous.version_number != version.version_number:
                previous.standing = "SUPERSEDED"
                previous.superseded_by_version_number = version.version_number
                previous.superseded_reason = supersede_reason
                version.supersedes_version_number = previous.version_number
                self._record_event(
                    "VERSION_SUPERSEDED",
                    query.case_reference,
                    (
                        f"{query.query_reference} version {previous.version_number} "
                        f"SUPERSEDED by version {version.version_number}"
                    ),
                    query.query_reference,
                    previous.version_number,
                    previous.dataset_version_reference,
                )
            query.current_version_number = version.version_number
        self.config.query_versions[_vkey(query.query_reference, version.version_number)] = version
        query.latest_version_number = version.version_number
        query.latest_dataset_version_reference = version.dataset_version_reference
        query.purpose = version.purpose
        if version.state == "SUCCEEDED":
            self._record_event(
                "VERSION_SUCCEEDED",
                query.case_reference,
                (
                    f"{query.query_reference} version {version.version_number} SUCCEEDED "
                    f"with {version.row_count} rows against "
                    f"{version.dataset_version_reference}"
                ),
                query.query_reference,
                version.version_number,
                version.dataset_version_reference,
            )
        else:
            code = version.error.code if version.error else "FAILED"
            column = version.error.offending_column if version.error else None
            self._record_event(
                "VERSION_FAILED",
                query.case_reference,
                (
                    f"{query.query_reference} version {version.version_number} FAILED "
                    f"{code}" + (f" {column}" if column else "")
                ),
                query.query_reference,
                version.version_number,
                version.dataset_version_reference,
            )

    # -- table snapshot parsing -------------------------------------------

    def _parse_tables(self, raw):
        if not isinstance(raw, list) or not raw:
            return None, _error(
                "VALIDATION_ERROR",
                "tables must be a non-empty array of table snapshots.",
                "tables",
            )
        parsed: List[TableSnapshot] = []
        seen: List[str] = []
        for t_index, item in enumerate(raw):
            if not isinstance(item, dict):
                return None, _error(
                    "VALIDATION_ERROR",
                    f"tables[{t_index}] must be an object.",
                    "tables",
                )
            table_name = item.get("table_name")
            if not isinstance(table_name, str) or table_name == "":
                return None, _error(
                    "VALIDATION_ERROR",
                    f"tables[{t_index}].table_name must be a non-empty string.",
                    "tables",
                )
            if table_name in seen:
                return None, _error(
                    "VALIDATION_ERROR",
                    f"Table {table_name} appears more than once in tables.",
                    "tables",
                )
            seen.append(table_name)
            source_files, refusal = self._str_list(
                item.get("source_files"), f"tables[{t_index}].source_files"
            )
            if refusal is not None:
                return None, refusal
            raw_columns = item.get("columns")
            if not isinstance(raw_columns, list) or not raw_columns:
                return None, _error(
                    "VALIDATION_ERROR",
                    f"Table {table_name} needs at least one column definition.",
                    "tables",
                )
            columns: List[ColumnDoc] = []
            for c_index, col in enumerate(raw_columns):
                if not isinstance(col, dict):
                    return None, _error(
                        "VALIDATION_ERROR",
                        f"tables[{t_index}].columns[{c_index}] must be an object.",
                        "tables",
                    )
                name = col.get("name")
                if not isinstance(name, str) or name == "":
                    return None, _error(
                        "VALIDATION_ERROR",
                        f"tables[{t_index}].columns[{c_index}].name must be a non-empty string.",
                        "tables",
                    )
                data_type = col.get("data_type")
                if not isinstance(data_type, str) or data_type not in DATA_TYPES:
                    return None, _error(
                        "VALIDATION_ERROR",
                        (
                            f"Column {name} has data_type {json.dumps(data_type)}; "
                            f"documented types are {', '.join(DATA_TYPES)}."
                        ),
                        "tables",
                    )
                unit = col.get("unit")
                if unit is not None and unit not in UNITS:
                    return None, _error(
                        "VALIDATION_ERROR",
                        (
                            f"Column {name} has unit {json.dumps(unit)}; documented "
                            f"units are {', '.join(UNITS)} or null."
                        ),
                        "tables",
                    )
                nullable = col.get("nullable", True)
                if not isinstance(nullable, bool):
                    return None, _error(
                        "VALIDATION_ERROR",
                        f"Column {name} nullable must be true or false.",
                        "tables",
                    )
                description = col.get("description", "")
                if description is None:
                    description = ""
                if not isinstance(description, str):
                    return None, _error(
                        "VALIDATION_ERROR",
                        f"Column {name} description must be a string.",
                        "tables",
                    )
                documented_values = col.get("documented_values")
                if documented_values is not None:
                    if not isinstance(documented_values, list):
                        return None, _error(
                            "VALIDATION_ERROR",
                            f"Column {name} documented_values must be an array or null.",
                            "tables",
                        )
                    cleaned_values: List[str] = []
                    for value in documented_values:
                        if not isinstance(value, str):
                            return None, _error(
                                "VALIDATION_ERROR",
                                (
                                    f"Column {name} documented_values must contain only "
                                    "strings."
                                ),
                                "tables",
                            )
                        cleaned_values.append(value)
                    documented_values = cleaned_values
                blank_handling = col.get("blank_handling", "UNSPECIFIED")
                if blank_handling is None:
                    blank_handling = "UNSPECIFIED"
                if blank_handling not in BLANK_HANDLINGS:
                    return None, _error(
                        "VALIDATION_ERROR",
                        (
                            f"Column {name} blank_handling must be one of "
                            f"{', '.join(BLANK_HANDLINGS)}."
                        ),
                        "tables",
                    )
                columns.append(
                    ColumnDoc(
                        name=name,
                        data_type=data_type,
                        unit=unit,
                        nullable=nullable,
                        description=description,
                        documented_values=documented_values,
                        blank_handling=blank_handling,
                    )
                )
            names = [col.name for col in columns]
            if len(names) != len(set(names)):
                return None, _error(
                    "VALIDATION_ERROR",
                    f"Table {table_name} declares a column name twice.",
                    "tables",
                )
            if "rows" not in item or item.get("rows") is None:
                return None, _error(
                    "VALIDATION_ERROR",
                    f"Table {table_name} must include a rows array of row objects so queries can execute over the mirrored dataset.",
                    "tables",
                )
            raw_rows = item.get("rows")
            if not isinstance(raw_rows, list):
                return None, _error(
                    "VALIDATION_ERROR",
                    f"Table {table_name} rows must be an array of row objects.",
                    "tables",
                )
            rows: List[Dict[str, Optional[str]]] = []
            for r_index, row in enumerate(raw_rows):
                if not isinstance(row, dict):
                    return None, _error(
                        "VALIDATION_ERROR",
                        f"Table {table_name} rows[{r_index}] must be an object.",
                        "tables",
                    )
                clean_row: Dict[str, Optional[str]] = {}
                for key, value in row.items():
                    if key not in names:
                        return None, _error(
                            "VALIDATION_ERROR",
                            (
                                f"Table {table_name} rows[{r_index}] carries column {key} "
                                f"that is not documented; documented columns: "
                                f"{', '.join(names)}."
                            ),
                            "tables",
                        )
                    if value is None or isinstance(value, str):
                        clean_row[key] = value
                    elif isinstance(value, (int, float)) and not isinstance(value, bool):
                        clean_row[key] = str(value)
                    else:
                        return None, _error(
                            "VALIDATION_ERROR",
                            (
                                f"Table {table_name} rows[{r_index}].{key} must be a string, "
                                "number, or null so blanks stay distinct."
                            ),
                            "tables",
                        )
                rows.append(clean_row)
            parsed.append(
                TableSnapshot(
                    table_name=table_name,
                    source_files=source_files,
                    row_count=len(rows),
                    columns=columns,
                    rows=rows,
                )
            )
        if all(len(t.rows) == 0 for t in parsed):
            return None, _error(
                "VALIDATION_ERROR",
                "At least one mirrored table must include non-empty rows so queries can run over this dataset version.",
                "tables",
            )
        return parsed, None

    # -- public tools -------------------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Return the fixed vocabularies and limits QueryBench validates against.

        Pure read of static catalogues; no case data and no state change. Terminal
        and reason codes are deliberately absent because they are read from each
        pinned dataset version's column documentation instead.

        Returns:
            One object with query_kind, filter_operator, aggregate_function,
            sort_direction, version_state, standing, dataset_version_state,
            void_reason_code, paging, checksum, execution_error_code and
            refusal_code catalogues.
        """
        return {
            "query_kind": list(QUERY_KINDS),
            "filter_operator": list(FILTER_OPERATORS),
            "aggregate_function": list(AGGREGATE_FUNCTIONS),
            "sort_direction": list(SORT_DIRECTIONS),
            "version_state": list(VERSION_STATES),
            "standing": list(STANDINGS),
            "dataset_version_state": list(DATASET_STATES),
            "void_reason_code": list(VOID_REASON_CODES),
            "paging": {
                "page_size_min": PAGE_SIZE_MIN,
                "page_size_max": PAGE_SIZE_MAX,
                "page_size_default": PAGE_SIZE_DEFAULT,
                "row_limit_max": ROW_LIMIT_MAX,
            },
            "checksum": {
                "algorithm": CHECKSUM_ALGORITHM,
                "null_token": NULL_TOKEN,
                "empty_string_token": EMPTY_STRING_TOKEN,
                "field_separator": "U+001F",
                "row_separator": "U+000A",
            },
            "execution_error_code": list(EXECUTION_ERROR_CODES),
            "refusal_code": list(REFUSAL_CODES),
        }

    @tool
    def record_dataset_version(
        self,
        case_reference: str,
        dataset_version_reference: str,
        version_number: int,
        published_at: str,
        source_folder_reference: str,
        source_file_checksums: Dict[str, str],
        tables: List[TableArg],
        supersedes_version_reference: Optional[str] = None,
        supersedes_reason: Optional[str] = None,
    ) -> dict:
        """Mirror one published DataShelf dataset version so queries can pin to it.

        Records the version and its table/column documentation exactly as the data
        steward published it, then returns the mirror without row data. Supplying
        supersedes_version_reference flips that CURRENT version to SUPERSEDED, sets
        every query version pinned to it to standing SUPERSEDED and clears those
        queries' current version until a rerun succeeds. A recorded version is never
        editable; a correction must arrive as a new superseding version.

        Args:
            case_reference: BriefDesk case reference, e.g. CASE-HAL-2026-Q2.
            dataset_version_reference: DataShelf's own reference, e.g. DSV-0001.
            version_number: DataShelf version number within the case; 1 for the first
                publication, exactly one higher than the version it supersedes.
            published_at: UTC instant DataShelf published it, ISO 8601 with Z; it may
                not be later than the current clock.
            source_folder_reference: DataShelf folder the client files arrived in.
            source_file_checksums: Map of source file name to SHA-256 hex digest.
            tables: Table snapshots, each {table_name, source_files, columns, rows};
                a column is {name, data_type, unit, nullable, description,
                documented_values, blank_handling} and rows keep null and "" apart.
            supersedes_version_reference: The CURRENT version this publication
                corrects; omit for a first publication.
            supersedes_reason: Why the earlier version is replaced; required when
                supersedes_version_reference is supplied.

        Returns:
            The stored mirror: dataset_version_reference, case_reference,
            version_number, state, published_at and published_at_local, the
            supersession links and reason, source folder and checksums, each table's
            row_count, source_files and column documentation, and recorded_at.
        """
        if not isinstance(case_reference, str) or case_reference.strip() == "":
            return _error("VALIDATION_ERROR", "case_reference must be a non-empty string.", "case_reference")
        if not isinstance(dataset_version_reference, str) or dataset_version_reference.strip() == "":
            return _error(
                "VALIDATION_ERROR",
                "dataset_version_reference must be a non-empty string.",
                "dataset_version_reference",
            )
        if isinstance(version_number, bool) or not isinstance(version_number, int) or version_number < 1:
            return _error(
                "VALIDATION_ERROR",
                "version_number must be a positive integer.",
                "version_number",
            )
        if not isinstance(published_at, str):
            return _error("VALIDATION_ERROR", "published_at must be an ISO 8601 string.", "published_at")
        try:
            published_moment = _parse_instant(published_at)
        except ValueError:
            return _error(
                "VALIDATION_ERROR",
                "published_at must be an ISO 8601 instant such as 2026-07-20T13:40:00Z.",
                "published_at",
            )
        if published_moment > self._now():
            return _error(
                "VALIDATION_ERROR",
                (
                    f"published_at {published_at} is later than the current clock "
                    f"{self.config.current_time}; DataShelf cannot publish in the future."
                ),
                "published_at",
            )
        if not isinstance(source_folder_reference, str) or source_folder_reference.strip() == "":
            return _error(
                "VALIDATION_ERROR",
                "source_folder_reference must be a non-empty string.",
                "source_folder_reference",
            )
        if not isinstance(source_file_checksums, dict) or not source_file_checksums:
            return _error(
                "VALIDATION_ERROR",
                "source_file_checksums must be a non-empty map of file name to SHA-256 digest.",
                "source_file_checksums",
            )
        checksums: Dict[str, str] = {}
        for name, digest in source_file_checksums.items():
            if not isinstance(name, str) or name == "":
                return _error(
                    "VALIDATION_ERROR",
                    "source_file_checksums keys must be non-empty file names.",
                    "source_file_checksums",
                )
            if not isinstance(digest, str) or digest == "":
                return _error(
                    "VALIDATION_ERROR",
                    f"Checksum for {name} must be a non-empty string.",
                    "source_file_checksums",
                )
            checksums[name] = digest
        parsed_tables, refusal = self._parse_tables(tables)
        if refusal is not None:
            return refusal
        if supersedes_version_reference is not None and (
            not isinstance(supersedes_version_reference, str)
            or supersedes_version_reference.strip() == ""
        ):
            return _error(
                "VALIDATION_ERROR",
                "supersedes_version_reference must be a non-empty string or omitted.",
                "supersedes_version_reference",
            )
        reason: Optional[str] = None
        if supersedes_version_reference is not None:
            if not isinstance(supersedes_reason, str) or supersedes_reason.strip() == "":
                return _error(
                    "VALIDATION_ERROR",
                    (
                        "supersedes_reason is required when supersedes_version_reference "
                        "is supplied, e.g. Superior shipments were coded DUL."
                    ),
                    "supersedes_reason",
                )
            reason = supersedes_reason

        existing = self.config.dataset_versions.get(dataset_version_reference)
        if existing is not None:
            return _error(
                "DATASET_VERSION_ALREADY_RECORDED",
                (
                    f"Dataset version {dataset_version_reference} is already mirrored with "
                    "different content; a correction must arrive as a new DataShelf version."
                ),
                "dataset_version_reference",
            )

        case_versions = [
            mirror
            for mirror in self.config.dataset_versions.values()
            if mirror.case_reference == case_reference
        ]
        previous = None
        if supersedes_version_reference is not None:
            previous = self.config.dataset_versions.get(supersedes_version_reference)
            if previous is None:
                return _error(
                    "DATASET_VERSION_NOT_FOUND",
                    (
                        f"Cannot supersede {supersedes_version_reference}: no such dataset "
                        "version is mirrored."
                    ),
                    "supersedes_version_reference",
                )
            if previous.case_reference != case_reference:
                return _error(
                    "CASE_MISMATCH",
                    (
                        f"Dataset version {supersedes_version_reference} belongs to case "
                        f"{previous.case_reference}, not {case_reference}."
                    ),
                    "case_reference",
                )
            if previous.state != "CURRENT":
                return _error(
                    "VALIDATION_ERROR",
                    (
                        f"Dataset version {supersedes_version_reference} is already "
                        f"{previous.state}; only a CURRENT version can be superseded."
                    ),
                    "supersedes_version_reference",
                )
            if version_number != previous.version_number + 1:
                return _error(
                    "VALIDATION_ERROR",
                    (
                        f"version_number must be {previous.version_number + 1} to supersede "
                        f"{supersedes_version_reference} (version {previous.version_number}); "
                        f"got {version_number}."
                    ),
                    "version_number",
                )
        else:
            if version_number != 1:
                return _error(
                    "VALIDATION_ERROR",
                    (
                        f"A first publication for case {case_reference} must be version 1; "
                        f"got {version_number}. Name supersedes_version_reference to publish "
                        "a later version."
                    ),
                    "version_number",
                )
            if case_versions:
                return _error(
                    "VALIDATION_ERROR",
                    (
                        f"Case {case_reference} already has dataset version(s) "
                        f"{', '.join(sorted(v.dataset_version_reference for v in case_versions))}; "
                        "a later publication must name supersedes_version_reference."
                    ),
                    "supersedes_version_reference",
                )

        now_utc, now_local = self._now_parts()
        mirror = DatasetVersionMirror(
            dataset_version_reference=dataset_version_reference,
            case_reference=case_reference,
            version_number=version_number,
            published_at=_utc_z(published_moment),
            published_at_local=_local(published_moment),
            state="CURRENT",
            supersedes_version_reference=supersedes_version_reference,
            superseded_by_version_reference=None,
            supersedes_reason=reason,
            source_folder_reference=source_folder_reference,
            source_file_checksums=checksums,
            tables=parsed_tables,
            recorded_at=now_utc,
        )

        if previous is not None:
            previous.state = "SUPERSEDED"
            previous.superseded_by_version_reference = dataset_version_reference
            if not previous.supersedes_reason:
                previous.supersedes_reason = reason
            self._record_event(
                "DATASET_VERSION_SUPERSEDED",
                case_reference,
                (
                    f"{supersedes_version_reference} superseded by "
                    f"{dataset_version_reference}: {reason}"
                ),
                None,
                None,
                supersedes_version_reference,
            )
            for query in self.config.queries.values():
                if query.case_reference != case_reference:
                    continue
                for version in self.config.query_versions.values():
                    if version.query_reference != query.query_reference:
                        continue
                    if version.dataset_version_reference != supersedes_version_reference:
                        continue
                    if version.state != "SUCCEEDED" or version.standing != "CURRENT":
                        continue
                    version.standing = "SUPERSEDED"
                    version.superseded_reason = (
                        f"dataset version {supersedes_version_reference} superseded by "
                        f"{dataset_version_reference}"
                    )
                    self._record_event(
                        "VERSION_SUPERSEDED",
                        case_reference,
                        (
                            f"{version.query_reference} version {version.version_number} "
                            f"SUPERSEDED: dataset version {supersedes_version_reference} "
                            f"superseded by {dataset_version_reference}"
                        ),
                        version.query_reference,
                        version.version_number,
                        version.dataset_version_reference,
                    )
                query.current_version_number = None

        self.config.dataset_versions[dataset_version_reference] = mirror
        self._record_event(
            "DATASET_VERSION_RECORDED",
            case_reference,
            (
                f"{dataset_version_reference} version {version_number} recorded with "
                f"{len(parsed_tables)} tables"
            ),
            None,
            None,
            dataset_version_reference,
        )
        return _mirror_public(mirror)

    @tool
    def list_dataset_versions(
        self,
        case_reference: str,
        state: Optional[Literal["CURRENT", "SUPERSEDED"]] = None,
    ) -> dict:
        """List the mirrored dataset versions of a case, newest first.

        Pure read. Each entry carries the state, version numbers, supersession links
        and per-table row counts but no column documentation and no rows; use
        get_dataset_version for the column documentation.

        Args:
            case_reference: BriefDesk case reference to list versions for.
            state: Optional filter, CURRENT or SUPERSEDED; omit for all versions.

        Returns:
            {case_reference, dataset_versions: [...], count} newest version first; an
            unknown case returns an empty list.
        """
        if not isinstance(case_reference, str) or case_reference.strip() == "":
            return _error("VALIDATION_ERROR", "case_reference must be a non-empty string.", "case_reference")
        if state is not None and state not in DATASET_STATES:
            return _error(
                "VALIDATION_ERROR",
                f"state must be one of {', '.join(DATASET_STATES)} or omitted.",
                "state",
            )
        matches = [
            mirror
            for mirror in self.config.dataset_versions.values()
            if mirror.case_reference == case_reference
            and (state is None or mirror.state == state)
        ]
        matches.sort(key=lambda m: (-m.version_number, m.dataset_version_reference))
        return {
            "case_reference": case_reference,
            "dataset_versions": [
                {
                    "dataset_version_reference": m.dataset_version_reference,
                    "version_number": m.version_number,
                    "state": m.state,
                    "published_at": m.published_at,
                    "published_at_local": m.published_at_local,
                    "supersedes_version_reference": m.supersedes_version_reference,
                    "superseded_by_version_reference": m.superseded_by_version_reference,
                    "supersedes_reason": m.supersedes_reason,
                    "tables": [
                        {"table_name": t.table_name, "row_count": t.row_count}
                        for t in m.tables
                    ],
                }
                for m in matches
            ],
            "count": len(matches),
        }

    @tool
    def get_dataset_version(self, dataset_version_reference: str) -> dict:
        """Read one mirrored dataset version with its full column documentation.

        Pure read by DataShelf reference: names, types, units, documented values,
        blank handling and per-table row counts, but never the stored rows.

        Args:
            dataset_version_reference: DataShelf dataset version reference, e.g.
                DSV-0001, from list_dataset_versions.

        Returns:
            The mirror record: case and version numbers, state, published instants,
            supersession links and reason, source folder and checksums, each table's
            row_count, source_files and columns, and recorded_at.
        """
        if not isinstance(dataset_version_reference, str) or dataset_version_reference.strip() == "":
            return _error(
                "VALIDATION_ERROR",
                "dataset_version_reference must be a non-empty string.",
                "dataset_version_reference",
            )
        mirror = self.config.dataset_versions.get(dataset_version_reference)
        if mirror is None:
            return _error(
                "DATASET_VERSION_NOT_FOUND",
                f"No dataset version {dataset_version_reference} is mirrored.",
                "dataset_version_reference",
            )
        return _mirror_public(mirror)

    # -- public run tools ---------------------------------------------------

    def _parse_filters_arg(self, raw):
        if raw is None:
            return [], None
        if not isinstance(raw, list):
            return None, _error(
                "VALIDATION_ERROR",
                "filters must be an array of {column, operator, values} objects.",
                "filters",
            )
        parsed: List[FilterSpec] = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                return None, _error(
                    "VALIDATION_ERROR",
                    f"filters[{index}] must be an object with column, operator and values.",
                    "filters",
                )
            column = item.get("column")
            operator = item.get("operator")
            values = item.get("values", [])
            if not isinstance(column, str) or column == "":
                return None, _error(
                    "VALIDATION_ERROR",
                    f"filters[{index}].column must be a non-empty column name.",
                    "filters",
                )
            if not isinstance(operator, str) or operator not in FILTER_OPERATORS:
                return None, _error(
                    "VALIDATION_ERROR",
                    (
                        f"filters[{index}].operator must be one of the documented filter "
                        "operators."
                    ),
                    "filters",
                )
            if values is None:
                values = []
            if not isinstance(values, list):
                return None, _error(
                    "VALIDATION_ERROR",
                    f"filters[{index}].values must be an array of strings.",
                    "filters",
                )
            cleaned: List[str] = []
            for value in values:
                if not isinstance(value, str):
                    return None, _error(
                        "VALIDATION_ERROR",
                        (
                            f"filters[{index}].values must contain only strings so values are "
                            "recorded verbatim."
                        ),
                        "filters",
                    )
                cleaned.append(value)
            parsed.append(FilterSpec(column=column, operator=operator, values=cleaned))
        return parsed, None

    def _parse_order_arg(self, raw):
        if raw is None:
            return [], None
        if not isinstance(raw, list):
            return None, _error(
                "VALIDATION_ERROR",
                "order_by must be an array of {column, direction} objects.",
                "order_by",
            )
        parsed: List[OrderSpec] = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                return None, _error(
                    "VALIDATION_ERROR",
                    f"order_by[{index}] must be an object with column and direction.",
                    "order_by",
                )
            column = item.get("column")
            direction = item.get("direction", "ASC")
            if not isinstance(column, str) or column == "":
                return None, _error(
                    "VALIDATION_ERROR",
                    f"order_by[{index}].column must be a non-empty column name.",
                    "order_by",
                )
            if not isinstance(direction, str) or direction not in SORT_DIRECTIONS:
                return None, _error(
                    "VALIDATION_ERROR",
                    f"order_by[{index}].direction must be ASC or DESC.",
                    "order_by",
                )
            parsed.append(OrderSpec(column=column, direction=direction))
        return parsed, None

    def _parse_aggregates_arg(self, raw):
        if raw is None:
            return [], None
        if not isinstance(raw, list):
            return None, _error(
                "VALIDATION_ERROR",
                "aggregates must be an array of {function, column, alias} objects.",
                "aggregates",
            )
        parsed: List[AggregateSpec] = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                return None, _error(
                    "VALIDATION_ERROR",
                    f"aggregates[{index}] must be an object with function, column and alias.",
                    "aggregates",
                )
            function = item.get("function")
            column = item.get("column")
            alias = item.get("alias")
            for name, value in (
                ("function", function),
                ("column", column),
                ("alias", alias),
            ):
                if not isinstance(value, str) or value == "":
                    return None, _error(
                        "VALIDATION_ERROR",
                        f"aggregates[{index}].{name} must be a non-empty string.",
                        "aggregates",
                    )
            parsed.append(AggregateSpec(function=function, column=column, alias=alias))
        return parsed, None

    def _run_new_query(
        self,
        case_reference: str,
        dataset_version_reference: str,
        table_name: str,
        purpose: str,
        kind: str,
        spec: QuerySpec,
    ) -> dict:
        if not isinstance(case_reference, str) or case_reference.strip() == "":
            return _error(
                "VALIDATION_ERROR", "case_reference must be a non-empty string.", "case_reference"
            )
        if not isinstance(purpose, str) or purpose.strip() == "":
            return _error(
                "VALIDATION_ERROR",
                "purpose must be a one-line statement of the analytical question.",
                "purpose",
            )
        if not isinstance(table_name, str) or table_name.strip() == "":
            return _error(
                "VALIDATION_ERROR", "table_name must be a non-empty string.", "table_name"
            )
        mirror, refusal = self._resolve_pin(case_reference, dataset_version_reference)
        if refusal is not None:
            return refusal
        table = self._table(mirror, table_name)
        if table is None:
            return _error(
                "TABLE_NOT_FOUND",
                (
                    f"Table {table_name} does not exist in dataset version "
                    f"{dataset_version_reference}; available tables: "
                    f"{', '.join(t.table_name for t in mirror.tables)}."
                ),
                "table_name",
            )
        if spec.row_limit < 1 or spec.row_limit > ROW_LIMIT_MAX:
            return _error(
                "LIMIT_EXCEEDED",
                f"row_limit must be between 1 and {ROW_LIMIT_MAX}; got {spec.row_limit}.",
                "row_limit",
            )
        now_utc, _ignored = self._now_parts()
        reference, seq = self._peek_query_ref()
        query = Query(
            query_reference=reference,
            case_reference=mirror.case_reference,
            purpose=purpose,
            query_kind=kind,
            table_name=table_name,
            current_version_number=None,
            latest_version_number=0,
            latest_dataset_version_reference=None,
            created_at=now_utc,
        )
        version = self._execute_version(
            mirror, table, query, spec, kind, 1, purpose, None
        )
        self.config.query_seq = seq
        self.config.queries[reference] = query
        self._record_event(
            "QUERY_CREATED",
            mirror.case_reference,
            f"{reference} created for {kind} on {table_name}",
            reference,
            None,
            mirror.dataset_version_reference,
        )
        self._install_version(query, version, f"first version of {reference}")
        return _version_public(version, query)

    @tool
    def run_filtered_query(
        self,
        case_reference: str,
        dataset_version_reference: str,
        table_name: str,
        purpose: str,
        select_columns: List[str],
        filters: Optional[List[FilterArg]] = None,
        order_by: Optional[List[OrderArg]] = None,
        row_limit: Optional[int] = None,
    ) -> dict:
        """Run a filtered row query over one pinned dataset version and save version 1.

        The dataset version must be CURRENT and belong to the case, and the table must
        exist in it, or the call is refused and nothing is stored. An engine failure
        (unknown column, malformed spec, type-incompatible comparison) is stored as a
        FAILED version with its error text and no rows. Rows are ordered by order_by
        when given, otherwise by every selected column ascending.

        Args:
            case_reference: BriefDesk case reference, e.g. CASE-HAL-2026-Q2.
            dataset_version_reference: CURRENT version to pin to, from
                list_dataset_versions.
            table_name: Table inside that version, normally shipments.
            purpose: One-line statement of the question, e.g. Q2 2026 shipments in
                window.
            select_columns: Column names of the pinned table to return, in result
                order.
            filters: Predicates ANDed together, each {column, operator, values} with
                operator EQ, NE, LT, LTE, GT, GTE, IN, NOT_IN, BETWEEN (two values),
                IS_NULL or IS_NOT_NULL (no values). Omit for no predicate; values are
                recorded verbatim.
            order_by: Optional [{column, direction}] over selected columns, direction
                ASC or DESC; omit for all selected columns ascending.
            row_limit: Maximum stored rows, 1-10000; default 10000. A smaller limit
                sets truncated true when more rows matched.

        Returns:
            The stored version: query_reference and version_number to cite, state,
            standing, the dataset pin, the executed statement and spec, result
            columns with units, row_count, matched_row_count, truncated,
            checksum_value, timings and execution_error (null on success). A stored
            FAILED version keeps no rows; rows are read with read_query_rows.
        """
        selected, refusal = self._str_list(select_columns, "select_columns")
        if refusal is not None:
            return refusal
        parsed_filters, refusal = self._parse_filters_arg(filters)
        if refusal is not None:
            return refusal
        parsed_order, refusal = self._parse_order_arg(order_by)
        if refusal is not None:
            return refusal
        if row_limit is None:
            limit = ROW_LIMIT_MAX
        else:
            limit, refusal = self._int_arg(
                row_limit, "row_limit", 1, ROW_LIMIT_MAX, "LIMIT_EXCEEDED"
            )
            if refusal is not None:
                return refusal
        spec = QuerySpec(
            select_columns=selected,
            filters=parsed_filters,
            group_by=[],
            aggregates=[],
            order_by=parsed_order,
            row_limit=limit,
        )
        return self._run_new_query(
            case_reference,
            dataset_version_reference,
            table_name,
            purpose,
            "FILTERED_ROWS",
            spec,
        )

    @tool
    def run_grouped_aggregation(
        self,
        case_reference: str,
        dataset_version_reference: str,
        table_name: str,
        purpose: str,
        group_by: List[str],
        aggregates: List[AggregateArg],
        filters: Optional[List[FilterArg]] = None,
        order_by: Optional[List[OrderArg]] = None,
        row_limit: Optional[int] = None,
    ) -> dict:
        """Group one pinned dataset version's rows and save the result as version 1.

        The dataset version must be CURRENT and belong to the case, and the table must
        exist in it, or the call is refused and nothing is stored. One result row is
        produced per distinct group including the blank group, whose label keeps null
        or the empty string exactly as the pinned documentation describes. Only COUNT,
        COUNT_DISTINCT, SUM, AVG, MIN and MAX are storable; medians and percentiles
        belong to CalcDesk and store a FAILED version with NOT_SUPPORTED.

        Args:
            case_reference: BriefDesk case reference, e.g. CASE-HAL-2026-Q2.
            dataset_version_reference: CURRENT version to pin to, from
                list_dataset_versions.
            table_name: Table inside that version, normally shipments.
            purpose: One-line statement, e.g. dwell by terminal and reason code.
            group_by: One or more column names to group by, e.g. ["terminal_code",
                "reason_code"].
            aggregates: One or more {function, column, alias}: function is COUNT,
                COUNT_DISTINCT, SUM, AVG, MIN or MAX; column is a table column or "*"
                for COUNT; alias is the result column label.
            filters: Predicates ANDed before grouping, same shape and operators as
                run_filtered_query. Omit for all rows.
            order_by: Optional [{column, direction}] over group-by columns or aggregate
                aliases; omit for group-by columns ascending with nulls last.
            row_limit: Maximum stored group rows, 1-10000; default 10000. A smaller
                limit sets truncated true when more groups exist.

        Returns:
            The stored version: query_reference and version_number, state, standing,
            dataset pin, executed statement and spec, result columns with units,
            row_count, group_count, grouping_labels aligned to rows, truncated,
            checksum_value, timings and execution_error (null on success). Rows come
            from read_query_rows.
        """
        groups, refusal = self._str_list(group_by, "group_by")
        if refusal is not None:
            return refusal
        parsed_aggregates, refusal = self._parse_aggregates_arg(aggregates)
        if refusal is not None:
            return refusal
        parsed_filters, refusal = self._parse_filters_arg(filters)
        if refusal is not None:
            return refusal
        parsed_order, refusal = self._parse_order_arg(order_by)
        if refusal is not None:
            return refusal
        if row_limit is None:
            limit = ROW_LIMIT_MAX
        else:
            limit, refusal = self._int_arg(
                row_limit, "row_limit", 1, ROW_LIMIT_MAX, "LIMIT_EXCEEDED"
            )
            if refusal is not None:
                return refusal
        spec = QuerySpec(
            select_columns=[],
            filters=parsed_filters,
            group_by=groups,
            aggregates=parsed_aggregates,
            order_by=parsed_order,
            row_limit=limit,
        )
        return self._run_new_query(
            case_reference,
            dataset_version_reference,
            table_name,
            purpose,
            "GROUPED_AGGREGATION",
            spec,
        )

    @tool
    def rerun_query(
        self,
        query_reference: str,
        dataset_version_reference: str,
        supersedes_reason: str,
        purpose: Optional[str] = None,
        select_columns: Optional[List[str]] = None,
        group_by: Optional[List[str]] = None,
        aggregates: Optional[List[AggregateArg]] = None,
        filters: Optional[List[FilterArg]] = None,
        order_by: Optional[List[OrderArg]] = None,
        row_limit: Optional[int] = None,
    ) -> dict:
        """Rerun an existing query against the case's current dataset version.

        Stores the next version number of the same query_reference, pinned to the
        supplied CURRENT dataset version, optionally with a corrected spec such as a
        renamed column. A successful rerun supersedes exactly the version that was
        standing CURRENT, which keeps its rows, labels and checksum readable; a FAILED
        rerun supersedes nothing so the previous citeable version stays CURRENT. Fields
        that do not belong to the query's kind are refused.

        Args:
            query_reference: The query to advance, e.g. QRY-0002, from list_queries.
            dataset_version_reference: The CURRENT dataset version to pin the new
                version to, normally the case's current version.
            supersedes_reason: Stated reason the earlier citeable version is replaced.
            purpose: Replacement purpose text; omit to keep the previous purpose.
            select_columns: Replacement selected columns for a FILTERED_ROWS query.
            group_by: Replacement group-by columns for a GROUPED_AGGREGATION query.
            aggregates: Replacement {function, column, alias} list for an aggregation.
            filters: Replacement predicates, e.g. to fix a mistaken filter.
            order_by: Replacement ordering; omit for the previous spec's ordering.
            row_limit: Replacement row limit 1-10000; omit to keep the previous limit.

        Returns:
            The new stored version with query_reference, version_number,
            supersedes_version_number, state, standing, dataset pin, columns, counts,
            grouping_labels, checksum_value and execution_error, plus
            superseded_version when a predecessor was replaced or
            previous_current_version_number when it was not.
        """
        if not isinstance(supersedes_reason, str) or supersedes_reason.strip() == "":
            return _error(
                "VALIDATION_ERROR",
                "supersedes_reason must state why the earlier version is replaced.",
                "supersedes_reason",
            )
        query, refusal = self._require_query(query_reference)
        if refusal is not None:
            return refusal
        latest = self._latest_version(query)
        if latest is None:
            return _error(
                "VERSION_NOT_FOUND",
                f"Query {query_reference} has no version to rerun.",
                "query_reference",
            )
        if query.query_kind == "FILTERED_ROWS":
            if group_by is not None or aggregates is not None:
                return _error(
                    "VALIDATION_ERROR",
                    (
                        f"Query {query_reference} is FILTERED_ROWS; group_by and aggregates "
                        "do not apply. Run a grouped aggregation for that question."
                    ),
                    "group_by" if group_by is not None else "aggregates",
                )
        else:
            if select_columns is not None:
                return _error(
                    "VALIDATION_ERROR",
                    (
                        f"Query {query_reference} is GROUPED_AGGREGATION; select_columns "
                        "does not apply. Supply group_by and aggregates instead."
                    ),
                    "select_columns",
                )
        mirror, refusal = self._resolve_pin(query.case_reference, dataset_version_reference)
        if refusal is not None:
            return refusal
        table = self._table(mirror, query.table_name)
        if table is None:
            return _error(
                "TABLE_NOT_FOUND",
                (
                    f"Table {query.table_name} does not exist in dataset version "
                    f"{dataset_version_reference}; available tables: "
                    f"{', '.join(t.table_name for t in mirror.tables)}."
                ),
                "table_name",
            )

        spec = latest.spec.model_copy(deep=True)
        if purpose is not None:
            if not isinstance(purpose, str) or purpose.strip() == "":
                return _error(
                    "VALIDATION_ERROR", "purpose must be a non-empty string when supplied.", "purpose"
                )
            new_purpose = purpose
        else:
            new_purpose = latest.purpose
        if select_columns is not None:
            selected, refusal = self._str_list(select_columns, "select_columns")
            if refusal is not None:
                return refusal
            spec.select_columns = selected
        if group_by is not None:
            groups, refusal = self._str_list(group_by, "group_by")
            if refusal is not None:
                return refusal
            spec.group_by = groups
        if aggregates is not None:
            parsed_aggregates, refusal = self._parse_aggregates_arg(aggregates)
            if refusal is not None:
                return refusal
            spec.aggregates = parsed_aggregates
        if filters is not None:
            parsed_filters, refusal = self._parse_filters_arg(filters)
            if refusal is not None:
                return refusal
            spec.filters = parsed_filters
        if order_by is not None:
            parsed_order, refusal = self._parse_order_arg(order_by)
            if refusal is not None:
                return refusal
            spec.order_by = parsed_order
        if row_limit is not None:
            limit, refusal = self._int_arg(
                row_limit, "row_limit", 1, ROW_LIMIT_MAX, "LIMIT_EXCEEDED"
            )
            if refusal is not None:
                return refusal
            spec.row_limit = limit

        previous_current = self._current_version(query)
        previous_number = previous_current.version_number if previous_current else None
        next_number = query.latest_version_number + 1
        version = self._execute_version(
            mirror, table, query, spec, query.query_kind, next_number, new_purpose, None
        )
        reason = (
            f"{supersedes_reason} (version {next_number} against "
            f"{dataset_version_reference})"
        )
        self._install_version(query, version, reason)
        payload = _version_public(version, query)
        if version.supersedes_version_number is not None:
            old = self.config.query_versions.get(
                _vkey(query.query_reference, version.supersedes_version_number)
            )
            payload["superseded_version"] = {
                "version_number": old.version_number,
                "state": old.state,
                "standing": old.standing,
                "superseded_by_version_number": old.superseded_by_version_number,
                "superseded_reason": old.superseded_reason,
            }
            payload["previous_current_version_number"] = None
        else:
            payload["superseded_version"] = None
            payload["previous_current_version_number"] = previous_number
        return payload

    @tool
    def get_query(self, query_reference: str, version_number: Optional[int] = None) -> dict:
        """Read one saved query version in full, without its result rows.

        Pure read. Omitting version_number reads the latest version, including a FAILED
        one. Rows are not returned here; use read_query_rows for the stored values.

        Args:
            query_reference: Query reference to read, e.g. QRY-0002.
            version_number: Version within that query, e.g. 2; omit for the latest.

        Returns:
            The version record: state and standing, supersession links and reason, case,
            purpose, kind, table, dataset pin, executed statement and spec, effective
            ordering, result columns with units, row_count, matched_row_count,
            group_count, grouping_labels, truncated, checksum_value, timings,
            execution_error and citeable.
        """
        query, refusal = self._require_query(query_reference)
        if refusal is not None:
            return refusal
        if version_number is None:
            if not query.latest_version_number:
                return _error(
                    "VERSION_NOT_FOUND",
                    f"Query {query_reference} has no stored version.",
                    "version_number",
                )
            version = self._latest_version(query)
            return _version_public(version, query)
        if isinstance(version_number, bool) or not isinstance(version_number, int):
            return _error(
                "VALIDATION_ERROR", "version_number must be an integer.", "version_number"
            )
        query, version, refusal = self._require_version(query_reference, version_number)
        if refusal is not None:
            return refusal
        return _version_public(version, query)

    @tool
    def read_query_rows(
        self,
        query_reference: str,
        version_number: int,
        page_index: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Page the stored result rows of a saved query version.

        Pure read; never changes the checksum, row count or standing. CURRENT,
        SUPERSEDED and VOID versions all keep their rows readable - only a FAILED
        version stores none. Rows are arrays aligned to the returned columns, with JSON
        null kept distinct from the empty string so a blank group stays identifiable.

        Args:
            query_reference: Query reference whose stored result to page.
            version_number: Version within that query whose rows to read.
            page_index: Zero-based page to read; default 0.
            page_size: Rows per page, 1-1000; default 1000.

        Returns:
            {query_reference, version_number, dataset_version_reference, columns,
            rows, page_index, page_size, row_count, next_page_index,
            checksum_value}; next_page_index is null on the last page.
        """
        query, version, refusal = self._require_version(query_reference, version_number)
        if refusal is not None:
            return refusal
        if version.state == "FAILED" or version.checksum_value is None:
            code = version.error.code if version.error else version.state
            return _error(
                "RESULT_NOT_AVAILABLE",
                (
                    f"Version {version_number} of {query_reference} FAILED with {code} and "
                    "stores no rows; CURRENT, SUPERSEDED and VOID versions keep theirs."
                ),
                "version_number",
            )
        if page_index is None:
            page = 0
        else:
            page, refusal = self._int_arg(
                page_index, "page_index", 0, 1000000, "VALIDATION_ERROR"
            )
            if refusal is not None:
                return refusal
        if page_size is None:
            size = PAGE_SIZE_DEFAULT
        else:
            size, refusal = self._int_arg(
                page_size, "page_size", PAGE_SIZE_MIN, PAGE_SIZE_MAX, "VALIDATION_ERROR"
            )
            if refusal is not None:
                return refusal
        total = version.row_count
        start = page * size
        if total == 0:
            if page != 0:
                return _error(
                    "VALIDATION_ERROR",
                    f"page_index {page} is beyond the last page; the result has 0 rows.",
                    "page_index",
                )
        elif start >= total:
            last = (total - 1) // size
            return _error(
                "VALIDATION_ERROR",
                (
                    f"page_index {page} is beyond the last page {last} of {total} rows "
                    f"at page_size {size}."
                ),
                "page_index",
            )
        end = min(start + size, total)
        rows = [list(row) for row in version.rows[start:end]]
        next_page = page + 1 if end < total else None
        return {
            "query_reference": version.query_reference,
            "version_number": version.version_number,
            "dataset_version_reference": version.dataset_version_reference,
            "columns": _serialize_columns(version.columns),
            "rows": rows,
            "page_index": page,
            "page_size": size,
            "row_count": total,
            "next_page_index": next_page,
            "checksum_value": version.checksum_value,
        }

    @tool
    def list_queries(
        self,
        case_reference: str,
        query_kind: Optional[Literal["FILTERED_ROWS", "GROUPED_AGGREGATION"]] = None,
        standing: Optional[Literal["CURRENT", "SUPERSEDED", "VOID"]] = None,
        dataset_version_reference: Optional[str] = None,
    ) -> dict:
        """List a case's saved queries with their latest and citeable versions.

        Pure read, newest query first. Each entry names the version to cite and its
        checksum; rows are never returned here.

        Args:
            case_reference: BriefDesk case reference to list queries for.
            query_kind: Optional filter, FILTERED_ROWS or GROUPED_AGGREGATION.
            standing: Optional filter on the standing of the current/latest version:
                CURRENT, SUPERSEDED or VOID.
            dataset_version_reference: Optional filter keeping only queries whose latest
                version is pinned to this dataset version.

        Returns:
            {case_reference, queries: [...], count} newest query reference first, where
            each query carries kind, purpose, table, current_version_number,
            latest_version_number, latest_version_state,
            latest_dataset_version_reference, current_checksum_value, current_standing
            and created_at.
        """
        if not isinstance(case_reference, str) or case_reference.strip() == "":
            return _error(
                "VALIDATION_ERROR", "case_reference must be a non-empty string.", "case_reference"
            )
        if query_kind is not None and query_kind not in QUERY_KINDS:
            return _error(
                "VALIDATION_ERROR",
                f"query_kind must be one of {', '.join(QUERY_KINDS)} or omitted.",
                "query_kind",
            )
        if standing is not None and standing not in STANDINGS:
            return _error(
                "VALIDATION_ERROR",
                f"standing must be one of {', '.join(STANDINGS)} or omitted.",
                "standing",
            )
        entries: List[dict] = []
        ordered = sorted(
            (
                q
                for q in self.config.queries.values()
                if q.case_reference == case_reference
            ),
            key=lambda q: q.query_reference,
            reverse=True,
        )
        for query in ordered:
            latest = self._latest_version(query)
            current = self._current_version(query)
            effective = current if current is not None else latest
            current_standing = effective.standing if effective is not None else None
            latest_reference = (
                latest.dataset_version_reference if latest is not None else None
            )
            if query_kind is not None and query.query_kind != query_kind:
                continue
            if standing is not None and current_standing != standing:
                continue
            if (
                dataset_version_reference is not None
                and latest_reference != dataset_version_reference
            ):
                continue
            entries.append(
                {
                    "query_reference": query.query_reference,
                    "query_kind": query.query_kind,
                    "purpose": query.purpose,
                    "table_name": query.table_name,
                    "current_version_number": query.current_version_number,
                    "latest_version_number": query.latest_version_number,
                    "latest_version_state": latest.state if latest is not None else None,
                    "latest_dataset_version_reference": latest_reference,
                    "current_checksum_value": (
                        current.checksum_value if current is not None else None
                    ),
                    "current_standing": current_standing,
                    "created_at": query.created_at,
                }
            )
        return {
            "case_reference": case_reference,
            "queries": entries,
            "count": len(entries),
        }

    @tool
    def verify_result_checksum(self, query_reference: str, version_number: int) -> dict:
        """Recompute a stored result's SHA-256 and compare it with the recorded value.

        Pure read. The checksum covers the result columns in order then the rows in
        effective order, with NULL and the empty string rendered distinctly, so paging
        and repeated reads never change it. Works for CURRENT, SUPERSEDED and VOID
        versions because their rows stay readable; only a FAILED version, which stores
        no rows and no digest, is refused.

        Args:
            query_reference: Query reference whose stored result to verify.
            version_number: Version within that query to verify.

        Returns:
            {query_reference, version_number, dataset_version_reference,
            checksum_algorithm, recorded_checksum_value, recomputed_checksum_value,
            match, row_count, verified_at}.
        """
        query, version, refusal = self._require_version(query_reference, version_number)
        if refusal is not None:
            return refusal
        if version.state == "FAILED" or version.checksum_value is None:
            code = version.error.code if version.error else version.state
            return _error(
                "RESULT_NOT_AVAILABLE",
                (
                    f"Version {version_number} of {query_reference} FAILED with {code} and "
                    "has no stored result to verify; only a stored result carries a digest."
                ),
                "version_number",
            )
        recomputed = _canonical_checksum(version.columns, version.rows)
        now_utc, _ignored = self._now_parts()
        return {
            "query_reference": version.query_reference,
            "version_number": version.version_number,
            "dataset_version_reference": version.dataset_version_reference,
            "checksum_algorithm": CHECKSUM_ALGORITHM,
            "recorded_checksum_value": version.checksum_value,
            "recomputed_checksum_value": recomputed,
            "match": recomputed == version.checksum_value,
            "row_count": version.row_count,
            "verified_at": now_utc,
        }

    @tool
    def void_query_version(
        self,
        query_reference: str,
        version_number: int,
        void_reason_code: Literal[
            "WRONG_DATASET_VERSION", "WRONG_CASE", "WRONG_FILTER", "DUPLICATE_QUERY", "OTHER"
        ],
        void_note: Optional[str] = None,
    ) -> dict:
        """Retire a succeeded query version so it stops being citeable.

        Sets the version's state and standing to VOID while its rows, grouping labels
        and checksum stay readable through read_query_rows and
        verify_result_checksum. The query reference is not consumed, so a later
        rerun_query continues the version numbering and is the correction path. A
        FAILED version is already unciteable and is refused.

        Args:
            query_reference: Query owning the version to retire.
            version_number: The SUCCEEDED version to retire.
            void_reason_code: WRONG_DATASET_VERSION, WRONG_CASE, WRONG_FILTER,
                DUPLICATE_QUERY or OTHER.
            void_note: Optional stated detail, stored and readable with the version.

        Returns:
            The retired version: query_reference, version_number, state and standing
            VOID, supersession link, void_reason_code, void_note, voided_at, dataset
            pin, row_count, group_count, checksum_value,
            query_current_version_number and citeable.
        """
        if void_reason_code not in VOID_REASON_CODES:
            return _error(
                "VALIDATION_ERROR",
                (
                    "void_reason_code must be one of "
                    f"{', '.join(VOID_REASON_CODES)}."
                ),
                "void_reason_code",
            )
        if void_note is not None and not isinstance(void_note, str):
            return _error(
                "VALIDATION_ERROR", "void_note must be a string when supplied.", "void_note"
            )
        query, version, refusal = self._require_version(query_reference, version_number)
        if refusal is not None:
            return refusal
        if version.state != "SUCCEEDED":
            return _error(
                "VALIDATION_ERROR",
                (
                    f"Version {version_number} of {query_reference} is {version.state} and "
                    "already unciteable; only a SUCCEEDED version can be voided."
                ),
                "version_number",
            )
        now_utc, _ignored = self._now_parts()
        was_current = query.current_version_number == version.version_number
        version.state = "VOID"
        version.standing = "VOID"
        version.void_reason_code = void_reason_code
        version.void_note = void_note
        version.voided_at = now_utc
        if was_current:
            replacement: Optional[QueryVersion] = None
            for other in self.config.query_versions.values():
                if other.query_reference != query.query_reference:
                    continue
                if other.version_number == version.version_number:
                    continue
                if other.state != "SUCCEEDED" or other.standing != "CURRENT":
                    continue
                if replacement is None or other.version_number > replacement.version_number:
                    replacement = other
            query.current_version_number = (
                replacement.version_number if replacement is not None else None
            )
        self._record_event(
            "VERSION_VOIDED",
            query.case_reference,
            (
                f"{query.query_reference} version {version.version_number} VOIDED "
                f"{void_reason_code}" + (f": {void_note}" if void_note else "")
            ),
            query.query_reference,
            version.version_number,
            version.dataset_version_reference,
        )
        return {
            "query_reference": query.query_reference,
            "version_number": version.version_number,
            "state": version.state,
            "standing": version.standing,
            "superseded_by_version_number": version.superseded_by_version_number,
            "void_reason_code": version.void_reason_code,
            "void_note": version.void_note,
            "voided_at": version.voided_at,
            "dataset_version_reference": version.dataset_version_reference,
            "row_count": version.row_count,
            "group_count": version.group_count,
            "checksum_value": version.checksum_value,
            "query_current_version_number": query.current_version_number,
            "citeable": False,
        }

    @tool
    def list_query_events(
        self,
        case_reference: str,
        query_reference: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> dict:
        """Read the query desk's append-only audit trail for a case, newest first.

        Pure read. Shows which dataset version was recorded or superseded, which
        queries were created, which versions succeeded, failed, were superseded or
        were voided.

        Args:
            case_reference: BriefDesk case reference whose events to read.
            query_reference: Optional filter keeping only one query's events.
            limit: Maximum events to return, 1-500; default 100.

        Returns:
            {case_reference, events: [...], count} where each event carries
            event_reference, event_type, occurred_at and occurred_at_local, case,
            query_reference, version_number, dataset_version_reference and detail.
        """
        if not isinstance(case_reference, str) or case_reference.strip() == "":
            return _error(
                "VALIDATION_ERROR", "case_reference must be a non-empty string.", "case_reference"
            )
        if limit is None:
            cap = 100
        else:
            cap, refusal = self._int_arg(limit, "limit", 1, 500, "VALIDATION_ERROR")
            if refusal is not None:
                return refusal
        events = [
            event
            for event in self.config.query_events.values()
            if event.case_reference == case_reference
            and (query_reference is None or event.query_reference == query_reference)
        ]
        events.sort(key=lambda e: e.event_reference, reverse=True)
        selected = events[:cap]
        return {
            "case_reference": case_reference,
            "events": [_event_public(event) for event in selected],
            "count": len(selected),
        }


def _suffix(reference: str, prefix: str) -> Optional[int]:
    if not reference.startswith(prefix):
        return None
    tail = reference[len(prefix):]
    if not tail.isdigit():
        return None
    return int(tail)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain links Seed and Advance could break on a QueryBench state."""
    dataset_versions = after.get("dataset_versions") or {}
    queries = after.get("queries") or {}
    versions = after.get("query_versions") or {}
    events = after.get("query_events") or {}

    for reference, mirror in dataset_versions.items():
        if mirror.get("dataset_version_reference") != reference:
            raise ValueError(
                f"dataset_versions[{reference}].dataset_version_reference is "
                f"{mirror.get('dataset_version_reference')!r}; it must equal its key {reference!r}."
            )
        state = mirror.get("state")
        if state not in DATASET_STATES:
            raise ValueError(
                f"dataset_versions[{reference}].state is {state!r}; accepted values are "
                f"{', '.join(DATASET_STATES)}."
            )
        successor = mirror.get("superseded_by_version_reference")
        if successor is not None:
            if successor not in dataset_versions:
                raise ValueError(
                    f"dataset_versions[{reference}].superseded_by_version_reference is "
                    f"{successor!r}, which is not a mirrored version; accepted values are "
                    f"{', '.join(sorted(dataset_versions)) or 'an existing reference'}."
                )
            if state != "SUPERSEDED":
                raise ValueError(
                    f"dataset_versions[{reference}].state is {state!r} but it names a "
                    f"successor {successor!r}; state must be 'SUPERSEDED'."
                )
        predecessor = mirror.get("supersedes_version_reference")
        if predecessor is not None:
            earlier = dataset_versions.get(predecessor)
            if earlier is None:
                raise ValueError(
                    f"dataset_versions[{reference}].supersedes_version_reference is "
                    f"{predecessor!r}, which is not a mirrored version."
                )
            if earlier.get("version_number", 0) + 1 != mirror.get("version_number"):
                raise ValueError(
                    f"dataset_versions[{reference}].version_number is "
                    f"{mirror.get('version_number')!r} but it supersedes {predecessor!r} "
                    f"version {earlier.get('version_number')!r}; it must be "
                    f"{earlier.get('version_number', 0) + 1}."
                )

    for key, version in versions.items():
        owner = version.get("query_reference")
        if owner not in queries:
            raise ValueError(
                f"query_versions[{key}].query_reference is {owner!r}, which is not a saved "
                f"query; accepted values are {', '.join(sorted(queries)) or 'an existing reference'}."
            )
        pin = version.get("dataset_version_reference")
        if pin not in dataset_versions:
            raise ValueError(
                f"query_versions[{key}].dataset_version_reference is {pin!r}, which is not a "
                f"mirrored dataset version; accepted values are "
                f"{', '.join(sorted(dataset_versions)) or 'an existing reference'}."
            )
        state = version.get("state")
        if state not in VERSION_STATES:
            raise ValueError(
                f"query_versions[{key}].state is {state!r}; accepted values are "
                f"{', '.join(VERSION_STATES)}."
            )
        standing = version.get("standing")
        if state == "FAILED":
            if standing is not None:
                raise ValueError(
                    f"query_versions[{key}] is FAILED, so standing must be null; got {standing!r}."
                )
        elif standing not in STANDINGS:
            raise ValueError(
                f"query_versions[{key}].standing is {standing!r} for a {state} version; "
                f"accepted values are {', '.join(STANDINGS)}."
            )
        elif state == "VOID" and standing != "VOID":
            raise ValueError(
                f"query_versions[{key}] is VOID, so standing must be 'VOID'; got {standing!r}."
            )
        elif state == "SUCCEEDED" and standing == "VOID":
            raise ValueError(
                f"query_versions[{key}] is SUCCEEDED, so standing must be 'CURRENT' or "
                "'SUPERSEDED'; got 'VOID'."
            )
        if state == "SUCCEEDED" and not version.get("checksum_value"):
            raise ValueError(
                f"query_versions[{key}].checksum_value is empty for a SUCCEEDED version; "
                "a citeable result needs its SHA-256 digest."
            )

    for reference, query in queries.items():
        if query.get("query_reference") != reference:
            raise ValueError(
                f"queries[{reference}].query_reference is {query.get('query_reference')!r}; "
                f"it must equal its key {reference!r}."
            )
        kind = query.get("query_kind")
        if kind not in QUERY_KINDS:
            raise ValueError(
                f"queries[{reference}].query_kind is {kind!r}; accepted values are "
                f"{', '.join(QUERY_KINDS)}."
            )
        latest = query.get("latest_version_number") or 0
        owned = [
            v for v in versions.values() if v.get("query_reference") == reference
        ]
        numbers = sorted(v.get("version_number") or 0 for v in owned)
        if latest and latest not in numbers:
            raise ValueError(
                f"queries[{reference}].latest_version_number is {latest!r} but no such "
                f"version exists; accepted values are {numbers or 'no version yet'}."
            )
        if numbers and latest != numbers[-1]:
            raise ValueError(
                f"queries[{reference}].latest_version_number is {latest!r} but the highest "
                f"stored version is {numbers[-1]}; it must be {numbers[-1]}."
            )
        current = query.get("current_version_number")
        if current is not None:
            match = [
                v
                for v in owned
                if v.get("version_number") == current
            ]
            if not match:
                raise ValueError(
                    f"queries[{reference}].current_version_number is {current!r} but no such "
                    f"version exists; accepted values are {numbers or 'null'}."
                )
            chosen = match[0]
            if chosen.get("state") != "SUCCEEDED" or chosen.get("standing") != "CURRENT":
                raise ValueError(
                    f"queries[{reference}].current_version_number is {current!r}, which is "
                    f"{chosen.get('state')}/{chosen.get('standing')}; only a SUCCEEDED version "
                    "with standing CURRENT may be the current version."
                )
        latest_pin = query.get("latest_dataset_version_reference")
        if latest_pin is not None and latest_pin not in dataset_versions:
            raise ValueError(
                f"queries[{reference}].latest_dataset_version_reference is {latest_pin!r}, "
                "which is not a mirrored dataset version; accepted values are "
                f"{', '.join(sorted(dataset_versions)) or 'an existing reference'}."
            )

    query_seq = after.get("query_seq") or 0
    for reference in queries:
        number = _suffix(reference, "QRY-")
        if number is not None and number > query_seq:
            raise ValueError(
                f"queries[{reference}] uses sequence {number} but query_seq is {query_seq}; "
                f"query_seq must be at least {number}."
            )
    for reference, event in events.items():
        owner = event.get("query_reference")
        if owner is not None and owner not in queries:
            raise ValueError(
                f"query_events[{reference}].query_reference is {owner!r}, which is not a "
                "saved query; accepted values are "
                f"{', '.join(sorted(queries)) or 'an existing reference'}."
            )
    event_seq = after.get("event_seq") or 0
    for reference in events:
        number = _suffix(reference, "EVT-")
        if number is not None and number > event_seq:
            raise ValueError(
                f"query_events[{reference}] uses sequence {number} but event_seq is "
                f"{event_seq}; event_seq must be at least {number}."
            )

    if mode in ("advance", "replace"):
        for key, old in (before.get("query_versions") or {}).items():
            new = versions.get(key)
            if new is None:
                raise ValueError(
                    f"query_versions[{key}] was removed; stored query versions are immutable "
                    "history and must stay readable."
                )
            if old.get("checksum_value") != new.get("checksum_value"):
                raise ValueError(
                    f"query_versions[{key}].checksum_value changed from "
                    f"{old.get('checksum_value')!r} to {new.get('checksum_value')!r}; a stored "
                    "result's checksum is immutable."
                )
            if old.get("rows") != new.get("rows"):
                raise ValueError(
                    f"query_versions[{key}].rows changed; a stored result's rows are immutable."
                )


TOOL_CLASS = QueryBench

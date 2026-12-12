"""TableGate — the Ridgeway Model Lab data platform administrator's authorized-table console.

Registers the lab's predictions table with its ordered schema, grants and revokes
table-level SELECT for a named principal, records numbered table content versions,
executes run-filtered queries and keeps immutable, checksummed result sets.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

ColumnType = Literal["STRING", "INT64", "FLOAT64", "BOOL", "TIMESTAMP"]
ColumnMode = Literal["REQUIRED", "NULLABLE", "REPEATED"]
RowScalar = Union[str, bool, int, float, None]
RowValue = Union[str, bool, int, float, None, List[RowScalar]]

COLUMN_TYPES = ["STRING", "INT64", "FLOAT64", "BOOL", "TIMESTAMP"]
SCHEMA_MODES = ["REQUIRED", "NULLABLE", "REPEATED"]
GRANT_STATES = ["ACTIVE", "REVOKED"]
GRANT_REVOCATION_REASONS = [
    "access_no_longer_needed",
    "principal_changed",
    "campaign_ended",
    "granted_in_error",
]
RETIREMENT_REASONS = ["superseded_by_reregistration", "schema_error", "table_obsolete"]
QUERY_STATES = ["SUCCEEDED", "FAILED"]
QUERY_ERROR_REASONS = [
    "accessDenied",
    "notFound",
    "invalidQuery",
    "invalid",
    "required",
    "stalePolicy",
]
VOID_REASONS = [
    "wrong_table",
    "wrong_filter_value",
    "wrong_limit",
    "superseded_table_content",
    "recorded_in_error",
    "retracted_by_analyst",
]
EVENT_TYPES = [
    "TABLE_REGISTERED",
    "TABLE_RETIRED",
    "CONTENT_VERSION_RECORDED",
    "GRANT_CREATED",
    "GRANT_REVOKED",
    "GRANT_REFUSED",
    "QUERY_SUBMITTED",
    "QUERY_REFUSED",
    "QUERY_SUCCEEDED",
    "CHECKSUM_VERIFIED",
    "RESULT_VOIDED",
]
SELECT_ROLE = "roles/bigquery.dataViewer"
ADMIN_PRINCIPAL = "data-platform-admin@ridgewaylab.example"
MAX_ROWS_PER_QUERY = 10000
MAX_ROWS_PER_LOAD = 5000
DEFAULT_PAGE_SIZE = 100
PAGE_SIZE_MAX = 1000
MAX_RESULTS_READ = 1000
LIST_QUERY_LIMIT_DEFAULT = 50
LIST_QUERY_LIMIT_MAX = 200
CANONICALISATION = (
    "SHA-256 over UTF-8 NDJSON, one compact JSON object per row in result order, "
    "columns in executed schema order, each row newline terminated; an empty result "
    "is the SHA-256 of empty input"
)

OPENING_TIME = "2026-07-20T14:00:00+00:00"
OPENING_TABLE_REFERENCE = "ridgeway-lab.predictions.eval_rows"
OPENING_REGISTRATION = "tbl_0001"


class _Descending:
    """Sort key wrapper that reverses ordering for a descending order_by."""

    __slots__ = ("value",)

    def __init__(self, value):
        self.value = value

    def __lt__(self, other):
        return other.value < self.value

    def __eq__(self, other):
        return self.value == other.value


def _policy_etag(registration_reference: str, version: int) -> str:
    digest = hashlib.sha256(
        f"{registration_reference}|policy|{version}".encode("utf-8")
    ).hexdigest()[:8]
    return f"tgpolicy-v{version}-{digest}"


def _content_etag(registration_reference: str, version: int) -> str:
    digest = hashlib.sha256(
        f"{registration_reference}|content|{version}".encode("utf-8")
    ).hexdigest()[:8]
    return f"tgcontent-v{version}-{digest}"


class SchemaField(BaseModel):
    name: str = Field(description="Column name as declared at registration.")
    type: ColumnType = Field(description="BigQuery-style column type.")
    mode: ColumnMode = Field(default="NULLABLE", description="REQUIRED, NULLABLE or REPEATED.")
    description: Optional[str] = Field(default=None, description="Optional column note.")


class ContentRow(BaseModel):
    values: Dict[str, RowValue] = Field(
        default_factory=dict, description="One snapshot row keyed by schema column name."
    )


class TableContentVersion(BaseModel):
    version_reference: str
    table_registration_reference: str
    table_reference: str
    version_number: int
    row_count: int = 0
    byte_size: int = 0
    loaded_at: str
    source_run_references: List[str] = Field(default_factory=list)
    state: Literal["CURRENT", "SUPERSEDED"] = "CURRENT"
    superseded_by_version_number: Optional[int] = None
    superseded_at: Optional[str] = None
    rows: List[ContentRow] = Field(default_factory=list)


class AuthorizedTable(BaseModel):
    registration_reference: str
    table_reference: str
    friendly_name: str
    description: str = ""
    schema_fields: List[SchemaField] = Field(default_factory=list)
    state: Literal["ACTIVE", "RETIRED"] = "ACTIVE"
    registered_at: str
    retired_at: Optional[str] = None
    retirement_reason_code: Optional[
        Literal["superseded_by_reregistration", "schema_error", "table_obsolete"]
    ] = None
    policy_version: int = 1
    policy_etag: str
    content_etag: str


class TableGrant(BaseModel):
    grant_reference: str
    table_registration_reference: str
    table_reference: str
    principal: str
    privilege: Literal["SELECT"] = "SELECT"
    role: Literal["roles/bigquery.dataViewer"] = "roles/bigquery.dataViewer"
    state: Literal["ACTIVE", "REVOKED"] = "ACTIVE"
    granted_at: str
    granted_by: str
    revoked_at: Optional[str] = None
    revocation_reason_code: Optional[
        Literal[
            "access_no_longer_needed",
            "principal_changed",
            "campaign_ended",
            "granted_in_error",
        ]
    ] = None
    policy_version: int = 1


class QuerySpec(BaseModel):
    filter_run_request_reference: str
    filter_split: Optional[str] = None
    select_columns: List[str] = Field(default_factory=list)
    order_by: Optional[str] = None
    max_rows: int = MAX_ROWS_PER_QUERY
    page_size: int = DEFAULT_PAGE_SIZE


class QueryError(BaseModel):
    reason: Literal[
        "accessDenied", "notFound", "invalidQuery", "invalid", "required", "stalePolicy"
    ]
    message: str
    location: str


class QueryExecution(BaseModel):
    query_reference: str
    table_registration_reference: Optional[str] = None
    table_reference: str
    table_content_version: Optional[int] = None
    principal: str
    query_spec: Optional[QuerySpec] = None
    state: Literal["SUCCEEDED", "FAILED"]
    submitted_at: str
    started_at: str
    ended_at: str
    rows_matched: Optional[int] = None
    row_count: Optional[int] = None
    total_bytes_processed: Optional[int] = None
    schema_fields: List[SchemaField] = Field(default_factory=list)
    checksum_algorithm: Literal["SHA-256"] = "SHA-256"
    checksum_value: Optional[str] = None
    page_count: Optional[int] = None
    page_size: int = DEFAULT_PAGE_SIZE
    grant_reference_used: Optional[str] = None
    cache_hit: bool = False
    error: Optional[QueryError] = None
    voided_at: Optional[str] = None
    void_reason_code: Optional[
        Literal[
            "wrong_table",
            "wrong_filter_value",
            "wrong_limit",
            "superseded_table_content",
            "recorded_in_error",
            "retracted_by_analyst",
        ]
    ] = None
    void_note: Optional[str] = None


class QueryResultRow(BaseModel):
    row_reference: str
    query_reference: str
    page_index: int
    row_index: int
    values: Dict[str, RowValue] = Field(default_factory=dict)


class QueryEvent(BaseModel):
    event_reference: str
    event_type: Literal[
        "TABLE_REGISTERED",
        "TABLE_RETIRED",
        "CONTENT_VERSION_RECORDED",
        "GRANT_CREATED",
        "GRANT_REVOKED",
        "GRANT_REFUSED",
        "QUERY_SUBMITTED",
        "QUERY_REFUSED",
        "QUERY_SUCCEEDED",
        "CHECKSUM_VERIFIED",
        "RESULT_VOIDED",
    ]
    occurred_at: str
    table_reference: Optional[str] = None
    query_reference: Optional[str] = None
    grant_reference: Optional[str] = None
    detail: str = ""


OPENING_SCHEMA = [
    SchemaField(
        name="run_request_reference",
        type="STRING",
        mode="REQUIRED",
        description="Run request reference issued by RunDesk.",
    ),
    SchemaField(
        name="example_id",
        type="STRING",
        mode="REQUIRED",
        description="Identifier of the scored example.",
    ),
    SchemaField(
        name="split",
        type="STRING",
        mode="NULLABLE",
        description="Dataset split the example belongs to.",
    ),
    SchemaField(name="label", type="INT64", mode="NULLABLE", description="Gold label."),
    SchemaField(
        name="predicted_label", type="INT64", mode="NULLABLE", description="Predicted label."
    ),
    SchemaField(
        name="score",
        type="FLOAT64",
        mode="NULLABLE",
        description="Model score as a fraction, no percent scaling.",
    ),
    SchemaField(
        name="scored_at",
        type="TIMESTAMP",
        mode="NULLABLE",
        description="UTC instant the row was scored.",
    ),
]


class MainModel(BaseModel):
    current_time: str = Field(
        default=OPENING_TIME, description="Runtime clock; tools stamp new records with it."
    )
    tables: Dict[str, AuthorizedTable] = {
        OPENING_REGISTRATION: AuthorizedTable(
            registration_reference=OPENING_REGISTRATION,
            table_reference=OPENING_TABLE_REFERENCE,
            friendly_name="July 2026 sparse-attention predictions",
            description="Prediction rows written by Ridgeway runs for the July 2026 sparse-attention comparison.",
            schema_fields=OPENING_SCHEMA,
            state="ACTIVE",
            registered_at=OPENING_TIME,
            policy_version=1,
            policy_etag=_policy_etag(OPENING_REGISTRATION, 1),
            content_etag=_content_etag(OPENING_REGISTRATION, 1),
        )
    }
    content_versions: Dict[str, TableContentVersion] = {
        "tbl_0001:v1": TableContentVersion(
            version_reference="tbl_0001:v1",
            table_registration_reference=OPENING_REGISTRATION,
            table_reference=OPENING_TABLE_REFERENCE,
            version_number=1,
            row_count=0,
            byte_size=0,
            loaded_at=OPENING_TIME,
            source_run_references=[],
            state="CURRENT",
            rows=[],
        )
    }
    table_grants: Dict[str, TableGrant] = {}
    queries: Dict[str, QueryExecution] = {}
    result_rows: Dict[str, QueryResultRow] = {}
    query_events: Dict[str, QueryEvent] = {}
    table_registration_seq: int = 2
    grant_seq: int = 1
    query_seq: int = 1
    event_seq: int = 1


AUTHORING_POLICY = {
    "seed": [
        "/tables",
        "/content_versions",
        "/table_grants",
        "/queries",
        "/result_rows",
        "/query_events",
    ],
    "advance": ["/table_grants", "/queries", "/result_rows", "/query_events"],
    "protected": [
        "/tables/*/registration_reference",
        "/tables/*/table_reference",
        "/tables/*/schema_fields",
        "/content_versions/*/version_reference",
        "/content_versions/*/rows",
        "/table_grants/*/grant_reference",
        "/queries/*/query_reference",
        "/queries/*/checksum_value",
        "/result_rows/*/row_reference",
        "/query_events/*/event_reference",
    ],
    "collections": {
        "/tables": {"key": "registration_reference", "counter": "/table_registration_seq"},
        "/content_versions": {"key": "version_reference"},
        "/table_grants": {"key": "grant_reference", "counter": "/grant_seq"},
        "/queries": {"key": "query_reference", "counter": "/query_seq"},
        "/result_rows": {"key": "row_reference"},
        "/query_events": {"key": "event_reference", "counter": "/event_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring; the host owns paths and counters."""

    def fail(message: str) -> None:
        raise ValueError(message)

    before_tables = before.get("tables") or {}
    after_tables = after.get("tables") or {}
    for key, old in before_tables.items():
        new = after_tables.get(key)
        if new is None:
            fail(f"tables[{key}]: record must not be removed; retire it instead")
        for field in ("registration_reference", "table_reference", "schema_fields", "registered_at"):
            if old.get(field) != new.get(field):
                fail(
                    f"tables[{key}].{field}: immutable, was {old.get(field)!r}, "
                    f"would become {new.get(field)!r}"
                )
        if new.get("policy_version", 0) < old.get("policy_version", 0):
            fail(
                f"tables[{key}].policy_version: must not decrease, was "
                f"{old.get('policy_version')!r}, would become {new.get('policy_version')!r}"
            )
        if old.get("state") == "RETIRED" and new.get("state") != "RETIRED":
            fail(
                f"tables[{key}].state: RETIRED is terminal, would become {new.get('state')!r}"
            )
        if new.get("state") == "RETIRED" and not new.get("retired_at"):
            fail(f"tables[{key}].retired_at: required when state is RETIRED")
    for key, table in after_tables.items():
        reference = table.get("table_reference")
        if not reference:
            fail(f"tables[{key}].table_reference: required")
        if not table.get("schema_fields"):
            fail(f"tables[{key}].schema_fields: at least one column is required")

    before_versions = before.get("content_versions") or {}
    after_versions = after.get("content_versions") or {}
    for key, old in before_versions.items():
        new = after_versions.get(key)
        if new is None:
            fail(f"content_versions[{key}]: committed snapshot must not be removed")
        for field in ("version_reference", "version_number", "rows", "row_count", "byte_size", "loaded_at"):
            if old.get(field) != new.get(field):
                fail(
                    f"content_versions[{key}].{field}: committed snapshot content is immutable"
                )
        if old.get("state") == "SUPERSEDED" and new.get("state") != "SUPERSEDED":
            fail(f"content_versions[{key}].state: SUPERSEDED is terminal")
        if new.get("state") == "SUPERSEDED" and not new.get("superseded_by_version_number"):
            fail(
                f"content_versions[{key}].superseded_by_version_number: required when "
                "the snapshot is SUPERSEDED"
            )
    for key, version in after_versions.items():
        registration = version.get("table_registration_reference")
        if registration not in after_tables:
            fail(
                f"content_versions[{key}].table_registration_reference: unknown registration "
                f"{registration!r}"
            )
        if version.get("row_count") != len(version.get("rows") or []):
            fail(
                f"content_versions[{key}].row_count: must equal the {len(version.get('rows') or [])} "
                f"stored rows, got {version.get('row_count')!r}"
            )

    before_grants = before.get("table_grants") or {}
    after_grants = after.get("table_grants") or {}
    for key, old in before_grants.items():
        new = after_grants.get(key)
        if new is None:
            fail(f"table_grants[{key}]: grant record must not be removed; revoke it instead")
        for field in (
            "grant_reference",
            "table_registration_reference",
            "table_reference",
            "principal",
            "privilege",
            "role",
            "granted_at",
            "granted_by",
        ):
            if old.get(field) != new.get(field):
                fail(
                    f"table_grants[{key}].{field}: immutable, was {old.get(field)!r}, "
                    f"would become {new.get(field)!r}"
                )
        if old.get("state") == "REVOKED" and new.get("state") != "REVOKED":
            fail(f"table_grants[{key}].state: REVOKED is terminal")
        if new.get("state") == "REVOKED" and not new.get("revoked_at"):
            fail(f"table_grants[{key}].revoked_at: required when state is REVOKED")
    for key, grant in after_grants.items():
        if grant.get("table_registration_reference") not in after_tables:
            fail(
                f"table_grants[{key}].table_registration_reference: unknown registration "
                f"{grant.get('table_registration_reference')!r}"
            )

    before_queries = before.get("queries") or {}
    after_queries = after.get("queries") or {}
    for key, old in before_queries.items():
        new = after_queries.get(key)
        if new is None:
            fail(f"queries[{key}]: executed result set must not be removed")
        for field in (
            "query_reference",
            "table_registration_reference",
            "table_content_version",
            "principal",
            "query_spec",
            "state",
            "row_count",
            "rows_matched",
            "checksum_value",
            "schema_fields",
            "page_size",
            "grant_reference_used",
            "error",
        ):
            if old.get(field) != new.get(field):
                fail(f"queries[{key}].{field}: executed result metadata is immutable")
        if old.get("voided_at") and old.get("voided_at") != new.get("voided_at"):
            fail(f"queries[{key}].voided_at: a void cannot be rewritten")
    for key, query in after_queries.items():
        if query.get("state") == "FAILED" and query.get("error") is None:
            fail(f"queries[{key}].error: required when state is FAILED")

    before_rows = before.get("result_rows") or {}
    after_rows = after.get("result_rows") or {}
    for key, old in before_rows.items():
        new = after_rows.get(key)
        if new is None:
            fail(f"result_rows[{key}]: stored result rows must not be removed")
        if old.get("values") != new.get("values") or old.get("row_index") != new.get("row_index"):
            fail(f"result_rows[{key}].values: stored result rows are immutable")
    for key, row in after_rows.items():
        if row.get("query_reference") not in after_queries:
            fail(f"result_rows[{key}].query_reference: unknown query {row.get('query_reference')!r}")

    before_events = before.get("query_events") or {}
    after_events = after.get("query_events") or {}
    for key, old in before_events.items():
        if after_events.get(key) != old:
            fail(f"query_events[{key}]: the audit trail is append-only")
    for key, event in after_events.items():
        if event.get("query_reference") and event["query_reference"] not in after_queries:
            fail(
                f"query_events[{key}].query_reference: unknown query "
                f"{event['query_reference']!r}"
            )
        if event.get("grant_reference") and event["grant_reference"] not in after_grants:
            fail(
                f"query_events[{key}].grant_reference: unknown grant "
                f"{event['grant_reference']!r}"
            )


class TableGate:
    """Authorized-table console for the Ridgeway Model Lab data platform administrator."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers

    @property
    def _now(self) -> str:
        return self.config.current_time

    @staticmethod
    def _error(code: int, reason: str, message: str, location: str) -> dict:
        return {
            "error": {
                "code": code,
                "message": message,
                "errors": [
                    {
                        "message": message,
                        "domain": "global",
                        "reason": reason,
                        "location": location,
                    }
                ],
            }
        }

    @staticmethod
    def _text(value) -> bool:
        return isinstance(value, str) and value.strip() != ""

    @staticmethod
    def _whole(value) -> bool:
        return isinstance(value, int) and not isinstance(value, bool)

    @staticmethod
    def _instant(value):
        if not isinstance(value, str):
            return None
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return None
        return parsed

    def _registrations(self, table_reference: str) -> List[AuthorizedTable]:
        rows = [t for t in self.config.tables.values() if t.table_reference == table_reference]
        rows.sort(key=lambda t: t.registration_reference, reverse=True)
        rows.sort(key=lambda t: t.registered_at, reverse=True)
        return rows

    def _active_table(self, table_reference: str) -> Optional[AuthorizedTable]:
        for table in self._registrations(table_reference):
            if table.state == "ACTIVE":
                return table
        return None

    def _latest_registration(self, table_reference: str) -> Optional[AuthorizedTable]:
        rows = self._registrations(table_reference)
        return rows[0] if rows else None

    def _versions(self, registration_reference: str) -> List[TableContentVersion]:
        rows = [
            v
            for v in self.config.content_versions.values()
            if v.table_registration_reference == registration_reference
        ]
        rows.sort(key=lambda v: v.version_number)
        return rows

    def _current_version(self, registration_reference: str) -> Optional[TableContentVersion]:
        for version in self._versions(registration_reference):
            if version.state == "CURRENT":
                return version
        return None

    def _version(self, registration_reference: str, number: int):
        return self.config.content_versions.get(f"{registration_reference}:v{number}")

    def _grants_for(
        self, registration_reference: str, principal: Optional[str] = None
    ) -> List[TableGrant]:
        rows = [
            g
            for g in self.config.table_grants.values()
            if g.table_registration_reference == registration_reference
            and (principal is None or g.principal == principal)
        ]
        rows.sort(key=lambda g: g.grant_reference)
        return rows

    def _active_grant(
        self, registration_reference: str, principal: str
    ) -> Optional[TableGrant]:
        for grant in self._grants_for(registration_reference, principal):
            if grant.state == "ACTIVE":
                return grant
        return None

    def _alloc(self, prefix: str, counter_field: str, taken) -> str:
        number = getattr(self.config, counter_field)
        while True:
            candidate = f"{prefix}{number:04d}"
            if candidate not in taken:
                setattr(self.config, counter_field, number + 1)
                return candidate
            number += 1

    def _append_event(
        self,
        event_type: str,
        detail: str,
        table_reference: Optional[str] = None,
        query_reference: Optional[str] = None,
        grant_reference: Optional[str] = None,
    ) -> QueryEvent:
        reference = self._alloc("event_", "event_seq", self.config.query_events)
        event = QueryEvent(
            event_reference=reference,
            event_type=event_type,
            occurred_at=self._now,
            table_reference=table_reference,
            query_reference=query_reference,
            grant_reference=grant_reference,
            detail=detail,
        )
        self.config.query_events[reference] = event
        return event

    def _store_failed_query(
        self,
        table_reference: str,
        principal: str,
        reason: str,
        message: str,
        location: str,
        table_registration_reference: Optional[str] = None,
        grant_reference: Optional[str] = None,
        spec: Optional[QuerySpec] = None,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> dict:
        """Store a FAILED QueryExecution with its QUERY_REFUSED event and return it."""
        reference = self._alloc("qry_", "query_seq", self.config.queries)
        query = QueryExecution(
            query_reference=reference,
            table_registration_reference=table_registration_reference,
            table_reference=table_reference,
            table_content_version=None,
            principal=principal,
            query_spec=spec,
            state="FAILED",
            submitted_at=self._now,
            started_at=self._now,
            ended_at=self._now,
            rows_matched=None,
            row_count=None,
            total_bytes_processed=None,
            schema_fields=[],
            checksum_algorithm="SHA-256",
            checksum_value=None,
            page_count=None,
            page_size=page_size,
            grant_reference_used=grant_reference,
            cache_hit=False,
            error=QueryError(reason=reason, message=message, location=location),
        )
        self.config.queries[reference] = query
        self._append_event(
            "QUERY_REFUSED",
            f"query {reference} refused: {reason} at {location}",
            table_reference=table_reference,
            query_reference=reference,
            grant_reference=grant_reference,
        )
        # A stored FAILED execution is a completed negative outcome, not a refused
        # request: its reason travels under `failure` so the response is not mistaken
        # for the error envelope, while get_query still returns the recorded `error`.
        payload = self._query_payload(query)
        payload["failure"] = payload.pop("error")
        return payload

    @staticmethod
    def _canonical(values: Dict[str, RowValue], columns: List[str]) -> str:
        ordered = {column: values.get(column) for column in columns}
        return json.dumps(ordered, ensure_ascii=False, separators=(",", ":"))

    def _checksum(self, rows: List[Dict[str, RowValue]], columns: List[str]) -> str:
        digest = hashlib.sha256()
        for values in rows:
            digest.update((self._canonical(values, columns) + "\n").encode("utf-8"))
        return digest.hexdigest()

    @staticmethod
    def _order_key(value):
        if value is None:
            return (1, 0)
        if isinstance(value, bool):
            return (0, int(value))
        if isinstance(value, (int, float)):
            return (0, value)
        return (0, str(value))

    @staticmethod
    def _fields_out(fields: List[SchemaField], with_description: bool = False) -> List[dict]:
        out = []
        for field in fields:
            item = {"name": field.name, "type": field.type, "mode": field.mode}
            if with_description:
                item["description"] = field.description
            out.append(item)
        return out

    def _table_summary(self, table: AuthorizedTable) -> dict:
        versions = self._versions(table.registration_reference)
        current = self._current_version(table.registration_reference)
        shown = current or (versions[-1] if versions else None)
        grants = self._grants_for(table.registration_reference)
        return {
            "table_reference": table.table_reference,
            "registration_reference": table.registration_reference,
            "friendly_name": table.friendly_name,
            "state": table.state,
            "schema": {"fields": self._fields_out(table.schema_fields)},
            "current_content_version": shown.version_number if shown else None,
            "numRows": shown.row_count if shown else 0,
            "numBytes": shown.byte_size if shown else 0,
            "grant_counts": {
                "active": sum(1 for g in grants if g.state == "ACTIVE"),
                "revoked": sum(1 for g in grants if g.state == "REVOKED"),
            },
            "policy_version": table.policy_version,
            "content_etag": table.content_etag,
            "registered_at": table.registered_at,
            "retired_at": table.retired_at,
        }

    def _table_resource(self, table: AuthorizedTable) -> dict:
        versions = self._versions(table.registration_reference)
        current = self._current_version(table.registration_reference)
        shown = current or (versions[-1] if versions else None)
        grants = self._grants_for(table.registration_reference)
        return {
            "table_reference": table.table_reference,
            "registration_reference": table.registration_reference,
            "friendly_name": table.friendly_name,
            "description": table.description,
            "state": table.state,
            "schema": {"fields": self._fields_out(table.schema_fields, True)},
            "current_content_version": shown.version_number if shown else None,
            "content_versions": [
                {
                    "version_number": v.version_number,
                    "row_count": v.row_count,
                    "byte_size": v.byte_size,
                    "loaded_at": v.loaded_at,
                    "state": v.state,
                    "superseded_by_version_number": v.superseded_by_version_number,
                    "superseded_at": v.superseded_at,
                    "source_run_references": list(v.source_run_references),
                }
                for v in versions
            ],
            "numRows": shown.row_count if shown else 0,
            "numBytes": shown.byte_size if shown else 0,
            "policy_version": table.policy_version,
            "policy_etag": table.policy_etag,
            "content_etag": table.content_etag,
            "registered_at": table.registered_at,
            "retired_at": table.retired_at,
            "retirement_reason_code": table.retirement_reason_code,
            "active_grant_count": sum(1 for g in grants if g.state == "ACTIVE"),
        }

    @staticmethod
    def _grant_out(grant: TableGrant) -> dict:
        return {
            "grant_reference": grant.grant_reference,
            "table_reference": grant.table_reference,
            "table_registration_reference": grant.table_registration_reference,
            "principal": grant.principal,
            "privilege": grant.privilege,
            "role": grant.role,
            "state": grant.state,
            "granted_at": grant.granted_at,
            "granted_by": grant.granted_by,
            "revoked_at": grant.revoked_at,
            "revocation_reason_code": grant.revocation_reason_code,
            "policy_version": grant.policy_version,
        }

    def _query_payload(self, query: QueryExecution) -> dict:
        version_state = None
        superseded = False
        if query.table_registration_reference and query.table_content_version is not None:
            version = self._version(
                query.table_registration_reference, query.table_content_version
            )
            if version is not None:
                version_state = version.state
                superseded = version.state == "SUPERSEDED"
        spec = query.query_spec
        return {
            "query_reference": query.query_reference,
            "table_reference": query.table_reference,
            "table_registration_reference": query.table_registration_reference,
            "table_content_version": query.table_content_version,
            "content_version_state": version_state,
            "content_is_superseded": superseded,
            "principal": query.principal,
            "query_spec": None
            if spec is None
            else {
                "filter_run_request_reference": spec.filter_run_request_reference,
                "filter_split": spec.filter_split,
                "select_columns": list(spec.select_columns),
                "order_by": spec.order_by,
                "max_rows": spec.max_rows,
                "page_size": spec.page_size,
            },
            "state": query.state,
            "submitted_at": query.submitted_at,
            "started_at": query.started_at,
            "ended_at": query.ended_at,
            "rows_matched": query.rows_matched,
            "row_count": query.row_count,
            "total_bytes_processed": query.total_bytes_processed,
            "schema": None
            if not query.schema_fields
            else {"fields": self._fields_out(query.schema_fields)},
            "checksum_algorithm": query.checksum_algorithm,
            "checksum_value": query.checksum_value,
            "page_count": query.page_count,
            "page_size": query.page_size,
            "grant_reference_used": query.grant_reference_used,
            "cache_hit": query.cache_hit,
            "error": None
            if query.error is None
            else {
                "reason": query.error.reason,
                "message": query.error.message,
                "location": query.error.location,
            },
            "voided_at": query.voided_at,
            "void_reason_code": query.void_reason_code,
            "void_note": query.void_note,
        }

    def _result_rows(self, query_reference: str) -> List[QueryResultRow]:
        rows = [
            r for r in self.config.result_rows.values() if r.query_reference == query_reference
        ]
        rows.sort(key=lambda r: r.row_index)
        return rows

    def _page_token(self, query_reference: str, page_index: int) -> str:
        return f"{query_reference}:p{page_index}"

    def _matches_type(self, column_type: str, value) -> bool:
        if column_type == "STRING":
            return isinstance(value, str)
        if column_type == "INT64":
            return self._whole(value)
        if column_type == "FLOAT64":
            if isinstance(value, float):
                return math.isfinite(value)
            return self._whole(value)
        if column_type == "BOOL":
            return isinstance(value, bool)
        if column_type == "TIMESTAMP":
            return self._instant(value) is not None
        return False

    def _check_row(self, raw, schema: List[SchemaField], index: int):
        """Return (values, location, message); location/message are None when valid."""
        if not isinstance(raw, dict):
            return None, f"rows[{index}]", f"rows[{index}] must be an object"
        names = {field.name for field in schema}
        for key in raw:
            if key not in names:
                return None, f"rows[{index}].{key}", f"Unknown column in rows[{index}]: {key}"
        values: Dict[str, RowValue] = {}
        for field in schema:
            location = f"rows[{index}].{field.name}"
            if field.name not in raw:
                if field.mode == "REQUIRED":
                    return None, location, (
                        f"rows[{index}] is missing REQUIRED column {field.name}"
                    )
                values[field.name] = None
                continue
            value = raw[field.name]
            if value is None:
                if field.mode == "REQUIRED":
                    return None, location, (
                        f"Value for REQUIRED column {field.name} must not be null"
                    )
                values[field.name] = None
                continue
            if field.mode == "REPEATED":
                if not isinstance(value, list):
                    return None, location, (
                        f"Value for REPEATED column {field.name} must be an array"
                    )
                for item in value:
                    if item is not None and not self._matches_type(field.type, item):
                        return None, location, (
                            f"Value for {field.type} column {field.name} must be "
                            f"{field.type} or null"
                        )
                values[field.name] = list(value)
                continue
            if not self._matches_type(field.type, value):
                return None, location, (
                    f"Value for {field.type} column {field.name} must be {field.type}"
                )
            values[field.name] = value
        return values, None, None

    def _validate_schema(self, raw):
        """Return (fields, location, message); location/message are None when valid."""
        if not isinstance(raw, list) or not raw:
            return [], "schema_fields", "schema_fields must be a non-empty array of column definitions"
        fields: List[SchemaField] = []
        seen = []
        for index, item in enumerate(raw):
            location = f"schema_fields[{index}]"
            if not isinstance(item, dict):
                return [], location, f"{location} must be an object"
            name = item.get("name")
            column_type = item.get("type")
            mode = item.get("mode", "NULLABLE")
            description = item.get("description")
            if not self._text(name):
                return [], f"{location}.name", f"{location}.name must be a non-empty string"
            if name in seen:
                return [], f"{location}.name", f"Duplicate column name: {name}"
            if not isinstance(column_type, str) or column_type not in COLUMN_TYPES:
                return [], f"{location}.type", f"Unknown column type: {column_type}"
            if not isinstance(mode, str) or mode not in SCHEMA_MODES:
                return [], f"{location}.mode", f"Unknown schema mode: {mode}"
            if description is not None and not isinstance(description, str):
                return [], f"{location}.description", (
                    f"{location}.description must be a string or null"
                )
            seen.append(name)
            fields.append(
                SchemaField(name=name, type=column_type, mode=mode, description=description)
            )
        key = [f for f in fields if f.name == "run_request_reference"]
        if not key:
            return [], "schema_fields", "schema_fields must declare run_request_reference"
        if key[0].type != "STRING" or key[0].mode != "REQUIRED":
            return [], "schema_fields", "run_request_reference must be STRING REQUIRED"
        return fields, None, None

    # ------------------------------------------------------------------- tools

    @tool
    def get_reference_data(self) -> dict:
        """Return the closed catalogues this desk validates against.

        Returns column types, schema modes, the SELECT privilege and its IAM role, grant
        states and revocation codes, retirement codes, query states and error reasons, void
        reason codes, event types, paging bounds, the SHA-256 result checksum specification,
        and the retention note for this console.
        """
        return {
            "column_types": list(COLUMN_TYPES),
            "schema_modes": list(SCHEMA_MODES),
            "privileges_and_roles": [
                {
                    "privilege": "SELECT",
                    "role": SELECT_ROLE,
                    "permissions": ["bigquery.tables.get", "bigquery.tables.getData"],
                }
            ],
            "grant_states": list(GRANT_STATES),
            "grant_revocation_reason_codes": list(GRANT_REVOCATION_REASONS),
            "table_retirement_reason_codes": list(RETIREMENT_REASONS),
            "query_states": list(QUERY_STATES),
            "query_error_reasons": list(QUERY_ERROR_REASONS),
            "void_reason_codes": list(VOID_REASONS),
            "event_types": list(EVENT_TYPES),
            "bounds": {
                "max_rows_per_query": MAX_ROWS_PER_QUERY,
                "page_size_min": 1,
                "page_size_max": PAGE_SIZE_MAX,
                "default_page_size": DEFAULT_PAGE_SIZE,
                "max_rows_per_load": MAX_ROWS_PER_LOAD,
                "max_results_per_read": MAX_RESULTS_READ,
                "list_limit_default": LIST_QUERY_LIMIT_DEFAULT,
                "list_limit_max": LIST_QUERY_LIMIT_MAX,
            },
            "checksum_spec": {
                "algorithm": "SHA-256",
                "canonicalisation": CANONICALISATION,
                "empty_result": "digest of empty input",
            },
            "retention_note": (
                "Result sets, their rows and their checksums are kept readable and "
                "re-verifiable indefinitely; this is a TableGate divergence from BigQuery "
                "job-result retention, so a comparison record stays traceable."
            ),
            "wire_note": (
                "Row values are typed JSON per column and row_count/total_bytes_processed "
                "are integers locally, unlike the BigQuery string-typed uint64 fields."
            ),
        }

    @tool
    def list_tables(self, state: Optional[str] = None) -> dict:
        """List the registered table records, ACTIVE first then newest first.

        Args:
            state: Optional filter, one of ACTIVE or RETIRED; omit to list both.

        Returns an object with a `tables` list; each entry carries table_reference,
            registration_reference, friendly_name, state, schema, current_content_version,
            numRows, numBytes, grant counts, policy_version, content_etag and registration
            and retirement instants.
        """
        if state is not None:
            if not isinstance(state, str) or state not in ("ACTIVE", "RETIRED"):
                message = f"Invalid state: {state}"
                return self._error(400, "invalid", message, "state")
        rows = list(self.config.tables.values())
        rows.sort(key=lambda t: t.registration_reference, reverse=True)
        rows.sort(key=lambda t: t.registered_at, reverse=True)
        rows.sort(key=lambda t: 0 if t.state == "ACTIVE" else 1)
        if state is not None:
            rows = [t for t in rows if t.state == state]
        return {"tables": [self._table_summary(t) for t in rows], "total": len(rows)}

    @tool
    def get_table(self, table_reference: str) -> dict:
        """Read one table's schema, content history and policy token.

        Args:
            table_reference: Fully-qualified table name project.dataset.table as returned by
                list_tables or register_table.

        Returns the Table resource with schema fields, content version history,
            current_content_version, numRows, numBytes, policy_version, policy_etag and
            content_etag; a retired registration is returned with state RETIRED.
        """
        if not self._text(table_reference):
            return self._error(404, "notFound", "Table not found: ", "table_reference")
        table = self._active_table(table_reference) or self._latest_registration(table_reference)
        if table is None:
            return self._error(
                404, "notFound", f"Table not found: {table_reference}", "table_reference"
            )
        return self._table_resource(table)

    @tool
    def get_table_access(self, table_reference: str, principal: str) -> dict:
        """Explain whether a principal may read the table right now, and why.

        Args:
            table_reference: Fully-qualified table name to evaluate.
            principal: Analyst identity as stated on the grant, for example
                user:analyst@ridgewaylab.example.

        Returns allowed with the governing grant_reference, or denied with reason
            no_grant, grant_revoked, table_retired or unknown_table, plus grant_state,
            last_grant_reference and the table's policy_version and policy_etag.
        """
        if not self._text(table_reference) or not self._text(principal):
            missing = "table_reference" if not self._text(table_reference) else "principal"
            return self._error(400, "required", f"{missing} is required", missing)
        table = self._active_table(table_reference) or self._latest_registration(table_reference)
        base = {
            "principal": principal,
            "table_reference": table_reference,
            "privilege": "SELECT",
            "role": SELECT_ROLE,
            "evaluated_at": self._now,
        }
        if table is None:
            base.update(
                {
                    "allowed": False,
                    "reason": "unknown_table",
                    "grant_reference": None,
                    "grant_state": None,
                    "last_grant_reference": None,
                    "policy_version": None,
                    "policy_etag": None,
                }
            )
            return base
        grants = self._grants_for(table.registration_reference, principal)
        active = self._active_grant(table.registration_reference, principal)
        latest = grants[-1] if grants else None
        if table.state == "RETIRED":
            allowed, reason, governing = False, "table_retired", None
        elif active is not None:
            allowed, reason, governing = True, "granted", active.grant_reference
        elif latest is not None:
            allowed, reason, governing = False, "grant_revoked", None
        else:
            allowed, reason, governing = False, "no_grant", None
        base.update(
            {
                "allowed": allowed,
                "reason": reason,
                "grant_reference": governing,
                "grant_state": latest.state if latest is not None else None,
                "last_grant_reference": latest.grant_reference if latest is not None else None,
                "policy_version": table.policy_version,
                "policy_etag": table.policy_etag,
            }
        )
        return base

    @tool
    def register_table(
        self,
        table_reference: str,
        friendly_name: str,
        schema_fields: List[Dict[str, str]],
        description: Optional[str] = None,
    ) -> dict:
        """Register the authorized cloud table and its ordered column schema.

        Args:
            table_reference: Fully-qualified name project.dataset.table; must be unique
                among ACTIVE registrations.
            friendly_name: Human label shown by list_tables and get_table.
            schema_fields: Ordered column objects with name, type (STRING, INT64, FLOAT64,
                BOOL or TIMESTAMP), mode (REQUIRED, NULLABLE or REPEATED) and optional
                description; must declare run_request_reference as STRING REQUIRED.
            description: Optional purpose of the table, returned by get_table.

        Returns the new Table resource with policy_version 1, its policy_etag and
            content_etag, and an empty CURRENT content version 1.
        """
        if not self._text(table_reference):
            return self._error(400, "invalid", "table_reference is required", "table_reference")
        parts = table_reference.split(".")
        if len(parts) != 3 or any(not part.strip() for part in parts):
            return self._error(
                400,
                "invalid",
                f"table_reference must be project.dataset.table: {table_reference}",
                "table_reference",
            )
        if not self._text(friendly_name):
            return self._error(400, "invalid", "friendly_name is required", "friendly_name")
        if description is not None and not isinstance(description, str):
            return self._error(
                400, "invalid", "description must be a string", "description"
            )
        if self._active_table(table_reference) is not None:
            return self._error(
                409,
                "invalid",
                f"Table already registered: {table_reference}",
                "table_reference",
            )
        fields, location, message = self._validate_schema(schema_fields)
        if message is not None:
            return self._error(400, "invalidQuery", message, location)
        registration = self._alloc("tbl_", "table_registration_seq", self.config.tables)
        table = AuthorizedTable(
            registration_reference=registration,
            table_reference=table_reference,
            friendly_name=friendly_name,
            description=description or "",
            schema_fields=fields,
            state="ACTIVE",
            registered_at=self._now,
            policy_version=1,
            policy_etag=_policy_etag(registration, 1),
            content_etag=_content_etag(registration, 1),
        )
        version = TableContentVersion(
            version_reference=f"{registration}:v1",
            table_registration_reference=registration,
            table_reference=table_reference,
            version_number=1,
            row_count=0,
            byte_size=0,
            loaded_at=self._now,
            source_run_references=[],
            state="CURRENT",
            rows=[],
        )
        self.config.tables[registration] = table
        self.config.content_versions[version.version_reference] = version
        self._append_event(
            "TABLE_REGISTERED",
            f"registered {table_reference} as {registration} with {len(fields)} columns",
            table_reference=table_reference,
        )
        return self._table_resource(table)

    @tool
    def grant_table_read_access(
        self, table_reference: str, principal: str, policy_etag: str
    ) -> dict:
        """Grant a principal table-level SELECT read access to the registered table.

        Args:
            table_reference: ACTIVE table to grant read on.
            principal: Analyst identity as the operator states it, for example
                user:analyst@ridgewaylab.example.
            policy_etag: Current policy_etag from get_table, get_table_access or
                list_table_grants; a stale token is refused with stalePolicy.

        Returns the new ACTIVE grant with its grant_reference plus the table's new
            policy_version and policy_etag. A grant covers the whole table, never one run.
        """
        if not self._text(table_reference) or not self._text(principal):
            missing = "table_reference" if not self._text(table_reference) else "principal"
            return self._error(400, "required", f"{missing} is required", missing)
        if not self._text(policy_etag):
            return self._error(400, "required", "policy_etag is required", "policy_etag")
        table = self._active_table(table_reference)
        if table is None:
            return self._error(
                404, "notFound", f"Table not found: {table_reference}", "table_reference"
            )
        if policy_etag != table.policy_etag:
            message = (
                f"Stale policy etag: expected {table.policy_etag}, received {policy_etag}"
            )
            return self._error(409, "stalePolicy", message, "policy_etag")
        if self._active_grant(table.registration_reference, principal) is not None:
            message = f"Active SELECT grant already exists for {principal} on {table_reference}"
            return self._error(409, "invalid", message, "principal")
        reference = self._alloc("grant_", "grant_seq", self.config.table_grants)
        version = table.policy_version + 1
        grant = TableGrant(
            grant_reference=reference,
            table_registration_reference=table.registration_reference,
            table_reference=table_reference,
            principal=principal,
            privilege="SELECT",
            role=SELECT_ROLE,
            state="ACTIVE",
            granted_at=self._now,
            granted_by=ADMIN_PRINCIPAL,
            policy_version=version,
        )
        table.policy_version = version
        table.policy_etag = _policy_etag(table.registration_reference, version)
        self.config.table_grants[reference] = grant
        self._append_event(
            "GRANT_CREATED",
            f"SELECT granted to {principal} on {table_reference} as {reference}",
            table_reference=table_reference,
            grant_reference=reference,
        )
        return {
            "grant": self._grant_out(grant),
            "policy_version": table.policy_version,
            "policy_etag": table.policy_etag,
        }

    @tool
    def revoke_table_read_access(
        self, grant_reference: str, policy_etag: str, revocation_reason_code: str
    ) -> dict:
        """Revoke an ACTIVE table-level read grant, keeping the table and old results.

        Args:
            grant_reference: ACTIVE grant to revoke, from grant_table_read_access or
                list_table_grants.
            policy_etag: Current policy_etag of the grant's table; a mismatch is refused
                with stalePolicy and nothing changes.
            revocation_reason_code: One of access_no_longer_needed, principal_changed,
                campaign_ended, granted_in_error.

        Returns the revoked grant with revoked_at and the reason code plus the table's new
            policy_version and policy_etag; earlier result sets stay readable and verifiable.
        """
        if not self._text(grant_reference):
            return self._error(400, "required", "grant_reference is required", "grant_reference")
        if not self._text(policy_etag):
            return self._error(400, "required", "policy_etag is required", "policy_etag")
        if (
            not isinstance(revocation_reason_code, str)
            or revocation_reason_code not in GRANT_REVOCATION_REASONS
        ):
            message = f"Unknown revocation reason: {revocation_reason_code}"
            return self._error(400, "invalid", message, "revocation_reason_code")
        grant = self.config.table_grants.get(grant_reference)
        if grant is None:
            return self._error(
                404, "notFound", f"Grant not found: {grant_reference}", "grant_reference"
            )
        if grant.state != "ACTIVE":
            message = f"Grant {grant_reference} is already REVOKED"
            return self._error(409, "invalid", message, "grant_reference")
        table = self.config.tables.get(grant.table_registration_reference)
        if table is None:
            return self._error(
                404, "notFound", f"Table not found: {grant.table_reference}", "grant_reference"
            )
        if policy_etag != table.policy_etag:
            message = (
                f"Stale policy etag: expected {table.policy_etag}, received {policy_etag}"
            )
            return self._error(409, "stalePolicy", message, "policy_etag")
        version = table.policy_version + 1
        grant.state = "REVOKED"
        grant.revoked_at = self._now
        grant.revocation_reason_code = revocation_reason_code
        grant.policy_version = version
        table.policy_version = version
        table.policy_etag = _policy_etag(table.registration_reference, version)
        self._append_event(
            "GRANT_REVOKED",
            f"SELECT revoked for {grant.principal} on {grant.table_reference}: "
            f"{revocation_reason_code}",
            table_reference=grant.table_reference,
            grant_reference=grant.grant_reference,
        )
        return {
            "grant": self._grant_out(grant),
            "policy_version": table.policy_version,
            "policy_etag": table.policy_etag,
        }

    @tool
    def list_table_grants(
        self,
        table_reference: str,
        principal: Optional[str] = None,
        state: Optional[str] = None,
    ) -> dict:
        """List the table-level read grants so the administrator can audit access.

        Args:
            table_reference: Table whose grants to list.
            principal: Optional exact principal filter.
            state: Optional state filter, ACTIVE or REVOKED.

        Returns a grants list (ACTIVE first, then newest first) plus the table's
            policy_version, policy_etag and counts by state; use the grant_reference and
            policy_etag to revoke or re-grant.
        """
        if not self._text(table_reference):
            return self._error(400, "required", "table_reference is required", "table_reference")
        if state is not None and (not isinstance(state, str) or state not in GRANT_STATES):
            return self._error(400, "invalid", f"Invalid state: {state}", "state")
        if principal is not None and not isinstance(principal, str):
            return self._error(400, "invalid", "principal must be a string", "principal")
        table = self._active_table(table_reference) or self._latest_registration(table_reference)
        if table is None:
            return self._error(
                404, "notFound", f"Table not found: {table_reference}", "table_reference"
            )
        grants = self._grants_for(table.registration_reference, principal)
        if state is not None:
            grants = [g for g in grants if g.state == state]
        grants.sort(key=lambda g: g.granted_at, reverse=True)
        grants.sort(key=lambda g: 0 if g.state == "ACTIVE" else 1)
        return {
            "table_reference": table.table_reference,
            "registration_reference": table.registration_reference,
            "policy_version": table.policy_version,
            "policy_etag": table.policy_etag,
            "grant_counts": {
                "active": sum(
                    1
                    for g in self._grants_for(table.registration_reference)
                    if g.state == "ACTIVE"
                ),
                "revoked": sum(
                    1
                    for g in self._grants_for(table.registration_reference)
                    if g.state == "REVOKED"
                ),
            },
            "grants": [self._grant_out(g) for g in grants],
            "total": len(grants),
        }

    @tool
    def record_table_content_version(
        self,
        table_reference: str,
        source_run_references: List[str],
        rows: List[Dict[str, Union[str, int, float, bool, None, List]]],
    ) -> dict:
        """Record that a completed load added run predictions to the table.

        Args:
            table_reference: ACTIVE table receiving the load.
            source_run_references: Run request references whose predictions these rows are;
                every row's run_request_reference must appear in this list.
            rows: Non-empty row objects keyed by schema column name, typed per column
                (STRING string, INT64 integer, FLOAT64 finite number, BOOL boolean,
                TIMESTAMP RFC 3339 string), at most 5000 rows.

        Returns the new CURRENT version summary with version_number, row_count, byte_size,
            loaded_at and source_run_references, the superseded previous version, and the
            table's rotated content_etag.
        """
        if not self._text(table_reference):
            return self._error(400, "required", "table_reference is required", "table_reference")
        table = self._active_table(table_reference)
        if table is None:
            return self._error(
                404, "notFound", f"Table not found: {table_reference}", "table_reference"
            )
        if not isinstance(source_run_references, list) or not source_run_references:
            return self._error(
                400,
                "required",
                "source_run_references must be a non-empty array of run request references",
                "source_run_references",
            )
        for index, reference in enumerate(source_run_references):
            if not self._text(reference):
                return self._error(
                    400,
                    "invalid",
                    f"source_run_references[{index}] must be a non-empty string",
                    f"source_run_references[{index}]",
                )
        if not isinstance(rows, list) or not rows:
            return self._error(
                400, "required", "rows must be a non-empty array of row objects", "rows"
            )
        if len(rows) > MAX_ROWS_PER_LOAD:
            return self._error(
                400,
                "invalidQuery",
                f"At most {MAX_ROWS_PER_LOAD} rows may be loaded per version, got {len(rows)}",
                "rows",
            )
        schema = list(table.schema_fields)
        checked: List[Dict[str, RowValue]] = []
        for index, raw in enumerate(rows):
            values, location, message = self._check_row(raw, schema, index)
            if message is not None:
                return self._error(400, "invalidQuery", message, location)
            run_reference = values.get("run_request_reference")
            if run_reference not in source_run_references:
                return self._error(
                    400,
                    "invalidQuery",
                    f"rows[{index}].run_request_reference {run_reference!r} is not listed in "
                    "source_run_references",
                    f"rows[{index}].run_request_reference",
                )
            checked.append(values)

        versions = self._versions(table.registration_reference)
        previous = self._current_version(table.registration_reference)
        if previous is None and versions:
            previous = versions[-1]
        number = (versions[-1].version_number if versions else 0) + 1
        base_rows: List[Dict[str, RowValue]] = []
        if previous is not None:
            base_rows = [dict(row.values) for row in previous.rows]
        merged: List[Dict[str, RowValue]] = []
        positions: Dict[tuple, int] = {}
        for values in base_rows + checked:
            identity = (values.get("run_request_reference"), values.get("example_id"))
            if identity in positions:
                merged[positions[identity]] = values
            else:
                positions[identity] = len(merged)
                merged.append(values)
        columns = [field.name for field in schema]
        byte_size = 0
        for values in merged:
            byte_size += len((self._canonical(values, columns) + "\n").encode("utf-8"))
        version = TableContentVersion(
            version_reference=f"{table.registration_reference}:v{number}",
            table_registration_reference=table.registration_reference,
            table_reference=table_reference,
            version_number=number,
            row_count=len(merged),
            byte_size=byte_size,
            loaded_at=self._now,
            source_run_references=list(source_run_references),
            state="CURRENT",
            rows=[ContentRow(values=values) for values in merged],
        )
        previous_summary = None
        if previous is not None:
            previous.state = "SUPERSEDED"
            previous.superseded_by_version_number = number
            previous.superseded_at = self._now
            previous_summary = {
                "version_number": previous.version_number,
                "state": previous.state,
                "superseded_by_version_number": previous.superseded_by_version_number,
            }
        table.content_etag = _content_etag(table.registration_reference, number)
        self.config.content_versions[version.version_reference] = version
        self._append_event(
            "CONTENT_VERSION_RECORDED",
            f"version {number} recorded for {table_reference} with {len(merged)} rows from "
            f"{len(source_run_references)} run reference(s)",
            table_reference=table_reference,
        )
        return {
            "table_reference": table_reference,
            "version": {
                "version_number": version.version_number,
                "row_count": version.row_count,
                "byte_size": version.byte_size,
                "loaded_at": version.loaded_at,
                "source_run_references": list(version.source_run_references),
                "state": version.state,
            },
            "previous_version": previous_summary,
            "content_etag": table.content_etag,
        }

    @tool
    def run_table_query(
        self,
        table_reference: str,
        principal: str,
        run_request_reference: str,
        select_columns: Optional[List[str]] = None,
        filter_split: Optional[str] = None,
        order_by: Optional[str] = None,
        max_rows: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Execute a run-filtered SELECT against the current table content, synchronously.

        Args:
            table_reference: ACTIVE registered table to query.
            principal: Analyst identity whose ACTIVE SELECT grant authorizes this query.
            run_request_reference: Shared case key from RunDesk; the mandatory equality
                filter, for example RUN-2026-0714-001.
            select_columns: Columns to return in output order; omit or pass an empty array
                for all declared columns.
            filter_split: Optional equality filter on the split column, for example test.
            order_by: Column name, optionally prefixed with - for descending, for example
                score or -score; defaults to example_id ascending then run_request_reference.
            max_rows: Maximum rows in the stored result, 1-10000; default 10000.
            page_size: Rows per stored page, 1-1000; default 100.

        Returns the stored query metadata (query_reference, state, row_count,
            total_bytes_processed, checksum_value, page_count, page_token) plus the first page
            of typed rows. A query that fails validation is still recorded under its own
            query_reference with state FAILED and a failure {reason, message, location}; read it
            again with get_query, whose error field carries the same detail.
        """
        if not isinstance(table_reference, str) or not self._text(table_reference):
            return self._error(400, "required", "table_reference is required", "table_reference")
        if not isinstance(principal, str) or not self._text(principal):
            return self._error(400, "required", "principal is required", "principal")

        table = self._active_table(table_reference)
        if table is None:
            return self._store_failed_query(
                table_reference=table_reference,
                principal=principal,
                reason="notFound",
                message=f"Table not found: {table_reference}",
                location="table_reference",
            )
        grant = self._active_grant(table.registration_reference, principal)
        if grant is None:
            message = (
                f"Access Denied: Table {table_reference}: User {principal} does not have "
                f"permission to query table {table_reference}."
            )
            return self._store_failed_query(
                table_reference=table_reference,
                principal=principal,
                reason="accessDenied",
                message=message,
                location="principal",
                table_registration_reference=table.registration_reference,
            )

        def refuse(reason: str, message: str, location: str) -> dict:
            """Store and return a FAILED query record bound to this table and grant."""
            return self._store_failed_query(
                table_reference=table_reference,
                principal=principal,
                reason=reason,
                message=message,
                location=location,
                table_registration_reference=table.registration_reference,
                grant_reference=grant.grant_reference,
            )

        if not isinstance(run_request_reference, str) or not self._text(run_request_reference):
            return refuse(
                "required", "run_request_reference is required", "run_request_reference"
            )

        selected: Optional[List[str]] = None
        if select_columns is not None:
            if not isinstance(select_columns, list) or not all(
                isinstance(column, str) for column in select_columns
            ):
                return refuse(
                    "invalidQuery",
                    "select_columns must be an array of column names",
                    "select_columns",
                )
            selected = list(select_columns)

        schema = list(table.schema_fields)
        declared = [field.name for field in schema]
        if selected:
            for column in selected:
                if column not in declared:
                    return refuse(
                        "invalidQuery", f"Unrecognized name: {column}", "select_columns"
                    )
            columns: List[str] = []
            for column in selected:
                if column not in columns:
                    columns.append(column)
        else:
            columns = list(declared)
        fields = [field for field in schema if field.name in columns]
        fields.sort(key=lambda field: columns.index(field.name))

        if filter_split is not None:
            if not isinstance(filter_split, str):
                return refuse(
                    "invalidQuery", "filter_split must be a string", "filter_split"
                )
            if "split" not in declared:
                return refuse("invalidQuery", "Unrecognized name: split", "filter_split")

        descending = False
        sort_column = None
        if order_by is not None:
            if not isinstance(order_by, str) or order_by == "":
                return refuse("invalidQuery", "order_by must be a column name", "order_by")
            token = order_by
            if token.startswith("-"):
                descending = True
                token = token[1:]
            if token not in declared:
                return refuse("invalidQuery", f"Unrecognized name: {token}", "order_by")
            sort_column = token

        max_value = MAX_ROWS_PER_QUERY if max_rows is None else max_rows
        if not self._whole(max_value) or max_value < 1 or max_value > MAX_ROWS_PER_QUERY:
            return refuse(
                "invalidQuery",
                f"max_rows must be an integer between 1 and {MAX_ROWS_PER_QUERY}, "
                f"got {max_value}",
                "max_rows",
            )
        page_value = DEFAULT_PAGE_SIZE if page_size is None else page_size
        if not self._whole(page_value) or page_value < 1 or page_value > PAGE_SIZE_MAX:
            return refuse(
                "invalidQuery",
                f"page_size must be an integer between 1 and {PAGE_SIZE_MAX}, got {page_value}",
                "page_size",
            )

        spec = QuerySpec(
            filter_run_request_reference=run_request_reference,
            filter_split=filter_split,
            select_columns=list(selected) if selected else [],
            order_by=order_by,
            max_rows=max_value,
            page_size=page_value,
        )

        version = self._current_version(table.registration_reference)
        if version is None:
            return refuse(
                "notFound",
                f"Table {table_reference} has no current content version",
                "table_reference",
            )

        matched: List[Dict[str, RowValue]] = []
        for row in version.rows:
            values = dict(row.values)
            if values.get("run_request_reference") != run_request_reference:
                continue
            if filter_split is not None and values.get("split") != filter_split:
                continue
            matched.append(values)

        if sort_column:
            if descending:
                matched.sort(
                    key=lambda values: (
                        _Descending(self._order_key(values.get(sort_column))),
                        self._order_key(values.get("example_id")),
                        self._order_key(values.get("run_request_reference")),
                    )
                )
            else:
                matched.sort(
                    key=lambda values: (
                        self._order_key(values.get(sort_column)),
                        self._order_key(values.get("example_id")),
                        self._order_key(values.get("run_request_reference")),
                    )
                )
        else:
            matched.sort(
                key=lambda values: (
                    self._order_key(values.get("example_id")),
                    self._order_key(values.get("run_request_reference")),
                )
            )
        rows_matched = len(matched)
        projected = [
            {column: values.get(column) for column in columns}
            for values in matched[:max_value]
        ]
        checksum = self._checksum(projected, columns)
        reference = self._alloc("qry_", "query_seq", self.config.queries)
        page_count = max(1, math.ceil(len(projected) / page_value))
        query = QueryExecution(
            query_reference=reference,
            table_registration_reference=table.registration_reference,
            table_reference=table_reference,
            table_content_version=version.version_number,
            principal=principal,
            query_spec=spec,
            state="SUCCEEDED",
            submitted_at=self._now,
            started_at=self._now,
            ended_at=self._now,
            rows_matched=rows_matched,
            row_count=len(projected),
            total_bytes_processed=version.byte_size,
            schema_fields=fields,
            checksum_algorithm="SHA-256",
            checksum_value=checksum,
            page_count=page_count,
            page_size=page_value,
            grant_reference_used=grant.grant_reference,
            cache_hit=False,
        )
        self.config.queries[reference] = query
        for index, values in enumerate(projected):
            row_reference = f"{reference}:r{index:06d}"
            self.config.result_rows[row_reference] = QueryResultRow(
                row_reference=row_reference,
                query_reference=reference,
                page_index=index // page_value,
                row_index=index,
                values=values,
            )
        self._append_event(
            "QUERY_SUBMITTED",
            f"query {reference} submitted by {principal} on {table_reference} for run "
            f"{run_request_reference} against content version {version.version_number}",
            table_reference=table_reference,
            query_reference=reference,
            grant_reference=grant.grant_reference,
        )
        self._append_event(
            "QUERY_SUCCEEDED",
            f"query {reference} succeeded with {len(projected)} of {rows_matched} matched "
            f"rows",
            table_reference=table_reference,
            query_reference=reference,
            grant_reference=grant.grant_reference,
        )
        payload = self._query_payload(query)
        payload.pop("error", None)
        payload["rows"] = projected[:page_value]
        payload["page_token"] = self._page_token(reference, 1) if page_count > 1 else None
        return payload

    @tool
    def retire_table(self, table_reference: str, retirement_reason_code: str) -> dict:
        """Retire a mis-registered or obsolete table record without erasing anything.

        Args:
            table_reference: ACTIVE table registration to retire.
            retirement_reason_code: One of superseded_by_reregistration, schema_error,
                table_obsolete.

        Returns the retired record's table_reference, registration_reference, state,
            retired_at, reason code and current content version; its schema, content
            versions, grants and earlier result sets stay readable.
        """
        if not self._text(table_reference):
            return self._error(400, "required", "table_reference is required", "table_reference")
        if (
            not isinstance(retirement_reason_code, str)
            or retirement_reason_code not in RETIREMENT_REASONS
        ):
            message = f"Unknown retirement reason: {retirement_reason_code}"
            return self._error(400, "invalid", message, "retirement_reason_code")
        table = self._active_table(table_reference)
        if table is None:
            return self._error(
                404, "notFound", f"Table not found: {table_reference}", "table_reference"
            )
        table.state = "RETIRED"
        table.retired_at = self._now
        table.retirement_reason_code = retirement_reason_code
        self._append_event(
            "TABLE_RETIRED",
            f"retired {table_reference} ({table.registration_reference}): "
            f"{retirement_reason_code}",
            table_reference=table_reference,
        )
        current = self._current_version(table.registration_reference)
        return {
            "table_reference": table.table_reference,
            "registration_reference": table.registration_reference,
            "state": table.state,
            "retired_at": table.retired_at,
            "retirement_reason_code": table.retirement_reason_code,
            "current_content_version": current.version_number if current else None,
            "policy_version": table.policy_version,
            "policy_etag": table.policy_etag,
            "content_etag": table.content_etag,
        }

    @tool
    def get_query(self, query_reference: str) -> dict:
        """Read one stored query's metadata, checksum and supersession state.

        Args:
            query_reference: Query identifier from run_table_query or list_queries.

        Returns the full query record: state, query_spec, table_content_version,
            content_is_superseded, row_count, rows_matched, total_bytes_processed, schema,
            checksum_value, page_count, grant_reference_used, error or void fields.
        """
        if not self._text(query_reference):
            return self._error(400, "required", "query_reference is required", "query_reference")
        query = self.config.queries.get(query_reference)
        if query is None:
            return self._error(
                404, "notFound", f"Query not found: {query_reference}", "query_reference"
            )
        return self._query_payload(query)

    @tool
    def read_query_result(
        self, query_reference: str, page_index: Optional[int] = None, max_results: Optional[int] = None
    ) -> dict:
        """Page the stored rows of a succeeded result set, including a voided one.

        Args:
            query_reference: Result set to page, from run_table_query or list_queries.
            page_index: Zero-based page index below page_count; default 0.
            max_results: Rows to return, 1-1000; defaults to the query's stored page_size.

        Returns query_reference, state, voided_at, page_index, page_count, total_rows,
            row_count, typed rows, page_checksum and next_page_token (null on the last page).
        """
        if not self._text(query_reference):
            return self._error(400, "required", "query_reference is required", "query_reference")
        query = self.config.queries.get(query_reference)
        if query is None:
            return self._error(
                404, "notFound", f"Query not found: {query_reference}", "query_reference"
            )
        if query.state != "SUCCEEDED":
            message = f"Query {query_reference} FAILED and has no rows"
            return self._error(400, "invalid", message, "state")
        index = 0 if page_index is None else page_index
        if not self._whole(index):
            return self._error(400, "invalid", "page_index must be an integer", "page_index")
        if index < 0 or index >= (query.page_count or 0):
            return self._error(
                400,
                "invalid",
                f"page_index must be between 0 and {(query.page_count or 1) - 1}, got {index}",
                "page_index",
            )
        size = query.page_size if max_results is None else max_results
        if not self._whole(size) or size < 1 or size > MAX_RESULTS_READ:
            return self._error(
                400,
                "invalid",
                f"max_results must be between 1 and {MAX_RESULTS_READ}",
                "max_results",
            )
        stored = self._result_rows(query_reference)
        columns = [field.name for field in query.schema_fields]
        start = index * query.page_size
        page_rows = stored[start : start + size]
        values = [dict(row.values) for row in page_rows]
        last = (index + 1) * query.page_size >= (query.page_count or 1) * query.page_size
        return {
            "query_reference": query_reference,
            "state": query.state,
            "voided_at": query.voided_at,
            "page_index": index,
            "page_count": query.page_count,
            "total_rows": query.row_count,
            "row_count": len(values),
            "rows": values,
            "page_checksum": self._checksum(values, columns),
            "next_page_token": None
            if last
            else self._page_token(query_reference, index + 1),
        }

    @tool
    def list_queries(
        self,
        table_reference: Optional[str] = None,
        principal: Optional[str] = None,
        run_request_reference: Optional[str] = None,
        state: Optional[str] = None,
        submitted_after: Optional[str] = None,
        submitted_before: Optional[str] = None,
        voided: Optional[bool] = None,
        limit: Optional[int] = None,
    ) -> dict:
        """Find stored queries by table, principal, run reference, state or time window.

        Args:
            table_reference: Optional table filter.
            principal: Optional exact principal filter.
            run_request_reference: Optional filter on the run reference the query filtered by.
            state: Optional state filter, SUCCEEDED or FAILED.
            submitted_after: Optional inclusive lower bound on submitted_at, RFC 3339 instant.
            submitted_before: Optional inclusive upper bound on submitted_at, RFC 3339 instant.
            voided: Optional void filter; true for voided result sets only, false for unvoided.
            limit: Maximum queries returned, 1-200; default 50.

        Returns a queries list newest first with query_reference, table_reference,
            table_content_version, content_is_superseded, principal, state, submitted_at,
            run_request_reference, row_count, checksum_value and voided_at, plus the total.
        """
        if state is not None and (not isinstance(state, str) or state not in QUERY_STATES):
            return self._error(400, "invalid", f"Invalid state: {state}", "state")
        lower = None
        if submitted_after is not None:
            lower = self._instant(submitted_after)
            if lower is None:
                return self._error(
                    400,
                    "invalid",
                    "submitted_after must be an RFC 3339 instant with an offset",
                    "submitted_after",
                )
        upper = None
        if submitted_before is not None:
            upper = self._instant(submitted_before)
            if upper is None:
                return self._error(
                    400,
                    "invalid",
                    "submitted_before must be an RFC 3339 instant with an offset",
                    "submitted_before",
                )
        if voided is not None and not isinstance(voided, bool):
            return self._error(400, "invalid", "voided must be a boolean", "voided")
        cap = LIST_QUERY_LIMIT_DEFAULT if limit is None else limit
        if not self._whole(cap) or cap < 1 or cap > LIST_QUERY_LIMIT_MAX:
            return self._error(
                400,
                "invalid",
                f"limit must be between 1 and {LIST_QUERY_LIMIT_MAX}",
                "limit",
            )
        rows = list(self.config.queries.values())
        rows.sort(key=lambda q: (q.submitted_at, q.query_reference), reverse=True)
        out = []
        for query in rows:
            if table_reference is not None and query.table_reference != table_reference:
                continue
            if principal is not None and query.principal != principal:
                continue
            if state is not None and query.state != state:
                continue
            spec = query.query_spec
            if run_request_reference is not None and (
                spec is None or spec.filter_run_request_reference != run_request_reference
            ):
                continue
            if voided is not None and bool(query.voided_at) != voided:
                continue
            moment = self._instant(query.submitted_at)
            if lower is not None and (moment is None or moment < lower):
                continue
            if upper is not None and (moment is None or moment > upper):
                continue
            payload = self._query_payload(query)
            out.append(
                {
                    "query_reference": query.query_reference,
                    "table_reference": query.table_reference,
                    "table_content_version": query.table_content_version,
                    "content_is_superseded": payload["content_is_superseded"],
                    "principal": query.principal,
                    "state": query.state,
                    "submitted_at": query.submitted_at,
                    "run_request_reference": spec.filter_run_request_reference
                    if spec is not None
                    else None,
                    "row_count": query.row_count,
                    "checksum_value": query.checksum_value,
                    "voided_at": query.voided_at,
                    "error_reason": query.error.reason if query.error is not None else None,
                }
            )
            if len(out) >= cap:
                break
        return {"queries": out, "total": len(out), "limit": cap}

    @tool
    def verify_result_checksum(self, query_reference: str) -> dict:
        """Recompute the SHA-256 of a stored result set and compare it with the record.

        Args:
            query_reference: Result set whose checksum to re-verify.

        Returns query_reference, status (match, mismatch or unavailable), recorded_checksum,
            recomputed_checksum, rows_checked, content_is_superseded and voided_at; the audit
            trail gains a CHECKSUM_VERIFIED event and no row or checksum is altered.
        """
        if not self._text(query_reference):
            return self._error(400, "required", "query_reference is required", "query_reference")
        query = self.config.queries.get(query_reference)
        if query is None:
            return self._error(
                404, "notFound", f"Query not found: {query_reference}", "query_reference"
            )
        stored = self._result_rows(query_reference)
        if query.state != "SUCCEEDED" or not stored:
            status = "unavailable"
            recomputed = None
            checked = 0
        else:
            columns = [field.name for field in query.schema_fields]
            values = [dict(row.values) for row in stored]
            recomputed = self._checksum(values, columns)
            checked = len(values)
            status = "match" if recomputed == query.checksum_value else "mismatch"
        payload = self._query_payload(query)
        self._append_event(
            "CHECKSUM_VERIFIED",
            f"result checksum verified: {status}",
            table_reference=query.table_reference,
            query_reference=query_reference,
        )
        return {
            "query_reference": query_reference,
            "status": status,
            "recorded_checksum": query.checksum_value,
            "recomputed_checksum": recomputed,
            "rows_checked": checked,
            "content_is_superseded": payload["content_is_superseded"],
            "voided_at": query.voided_at,
        }

    @tool
    def void_result_set(
        self, query_reference: str, void_reason_code: str, void_note: str
    ) -> dict:
        """Void a stored result set while keeping its rows and checksum readable.

        Args:
            query_reference: Succeeded result set to void.
            void_reason_code: One of wrong_table, wrong_filter_value, wrong_limit,
                superseded_table_content, recorded_in_error, retracted_by_analyst.
            void_note: Explanation kept with the void and returned by get_query.

        Returns the voided record summary with voided_at, void_reason_code and void_note;
            rows, row_count and checksum stay readable and verifiable, and a replacement is a
            new run_table_query with a new query_reference.
        """
        if not self._text(query_reference):
            return self._error(400, "required", "query_reference is required", "query_reference")
        if not isinstance(void_reason_code, str) or void_reason_code not in VOID_REASONS:
            message = f"Unknown void reason: {void_reason_code}"
            return self._error(400, "invalid", message, "void_reason_code")
        if not isinstance(void_note, str):
            return self._error(400, "invalid", "void_note must be a string", "void_note")
        query = self.config.queries.get(query_reference)
        if query is None:
            return self._error(
                404, "notFound", f"Query not found: {query_reference}", "query_reference"
            )
        if query.state != "SUCCEEDED":
            message = f"Query {query_reference} FAILED and cannot be voided"
            return self._error(400, "invalid", message, "state")
        if query.voided_at is not None:
            message = f"Query {query_reference} is already voided"
            return self._error(409, "invalid", message, "query_reference")
        query.voided_at = self._now
        query.void_reason_code = void_reason_code
        query.void_note = void_note
        self._append_event(
            "RESULT_VOIDED",
            f"result set voided: {void_reason_code}",
            table_reference=query.table_reference,
            query_reference=query_reference,
        )
        return {
            "query_reference": query.query_reference,
            "table_reference": query.table_reference,
            "table_content_version": query.table_content_version,
            "state": query.state,
            "row_count": query.row_count,
            "checksum_value": query.checksum_value,
            "voided_at": query.voided_at,
            "void_reason_code": query.void_reason_code,
            "void_note": query.void_note,
        }

    @tool
    def list_query_events(
        self,
        event_type: Optional[str] = None,
        table_reference: Optional[str] = None,
        query_reference: Optional[str] = None,
        grant_reference: Optional[str] = None,
        occurred_after: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> dict:
        """Read the append-only audit trail of grants, loads, queries, checks and voids.

        Args:
            event_type: Optional event type filter, one of TABLE_REGISTERED,
                TABLE_RETIRED, CONTENT_VERSION_RECORDED, GRANT_CREATED, GRANT_REVOKED,
                GRANT_REFUSED, QUERY_SUBMITTED, QUERY_REFUSED, QUERY_SUCCEEDED,
                CHECKSUM_VERIFIED, RESULT_VOIDED.
            table_reference: Optional table filter.
            query_reference: Optional query filter.
            grant_reference: Optional grant filter.
            occurred_after: Optional inclusive lower bound on occurred_at, RFC 3339 instant.
            limit: Maximum events returned, 1-200; default 50.

        Returns an events list newest first with event_reference, event_type, occurred_at,
            table_reference, query_reference, grant_reference and detail, plus the total.
        """
        if event_type is not None and (
            not isinstance(event_type, str) or event_type not in EVENT_TYPES
        ):
            message = f"Unknown event type: {event_type}"
            return self._error(400, "invalid", message, "event_type")
        lower = None
        if occurred_after is not None:
            lower = self._instant(occurred_after)
            if lower is None:
                return self._error(
                    400,
                    "invalid",
                    "occurred_after must be an RFC 3339 instant with an offset",
                    "occurred_after",
                )
        cap = LIST_QUERY_LIMIT_DEFAULT if limit is None else limit
        if not self._whole(cap) or cap < 1 or cap > LIST_QUERY_LIMIT_MAX:
            return self._error(
                400,
                "invalid",
                f"limit must be between 1 and {LIST_QUERY_LIMIT_MAX}",
                "limit",
            )
        events = list(self.config.query_events.values())
        events.sort(key=lambda e: (e.occurred_at, e.event_reference), reverse=True)
        out = []
        for event in events:
            if event_type is not None and event.event_type != event_type:
                continue
            if table_reference is not None and event.table_reference != table_reference:
                continue
            if query_reference is not None and event.query_reference != query_reference:
                continue
            if grant_reference is not None and event.grant_reference != grant_reference:
                continue
            if lower is not None:
                moment = self._instant(event.occurred_at)
                if moment is None or moment < lower:
                    continue
            out.append(
                {
                    "event_reference": event.event_reference,
                    "event_type": event.event_type,
                    "occurred_at": event.occurred_at,
                    "table_reference": event.table_reference,
                    "query_reference": event.query_reference,
                    "grant_reference": event.grant_reference,
                    "detail": event.detail,
                }
            )
            if len(out) >= cap:
                break
        return {"events": out, "total": len(out), "limit": cap}


DATABASE_SCHEMA = [
    SchemaField,
    ContentRow,
    TableContentVersion,
    AuthorizedTable,
    TableGrant,
    QuerySpec,
    QueryError,
    QueryExecution,
    QueryResultRow,
    QueryEvent,
    MainModel,
]

TOOL_CLASS = TableGate

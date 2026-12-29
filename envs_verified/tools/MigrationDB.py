"""MigrationDB - isolated release-lab console over one real in-memory sqlite3 database.

Kestrel Freight, Manchester release lab.  One live ``sqlite3`` ``:memory:``
connection holds the canonical revision-17 fixture; migrations are executed from
caller-supplied SQL in one explicit transaction, verified by fresh queries,
snapshotted with the sqlite3 online backup API and restored in place.
"""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Canonical fixture - Kestrel Freight lab, revision 17
# ---------------------------------------------------------------------------
DEPOT_ROWS = [
    ("NTH", "Northgate Depot"),
    ("SOU", "Southbank Depot"),
    ("EAS", "Eastfield Depot"),
]
ORDER_ROWS = [
    ("D-1001", "NTH", "Alder & Co", "2026-07-16", 12450, "paid"),
    ("D-1002", "NTH", "Birch Retail", "2026-07-17", 8800, "open"),
    ("D-1003", "SOU", "Cedar Works", "2026-07-17", 15600, "paid"),
    ("D-1004", "SOU", "Dale Foods", "2026-07-18", 4500, "open"),
    ("D-1005", "EAS", "Elm Supply", "2026-07-18", 1999, "paid"),
    ("D-1006", "EAS", "Fern Logistics", "2026-07-19", 7200, "void"),
    ("D-1007", "NTH", "Gorse Motors", "2026-07-19", 22000, "open"),
]
STAGING_ROWS = [
    ("S-9001", "NTH", "Hazel Foods", 3100, "paid"),
    ("S-9002", "ZZZ", "Iris Tools", 5000, "paid"),
]
OPENING_LEDGER = (17, "CR-198", "2026-07-13T16:00:00+01:00")

FIXTURE_DDL = [
    "CREATE TABLE depots (\n"
    "    depot_id TEXT PRIMARY KEY,\n"
    "    name TEXT NOT NULL\n"
    ")",
    "CREATE TABLE dispatch_orders (\n"
    "    order_id TEXT PRIMARY KEY,\n"
    "    depot_id TEXT NOT NULL REFERENCES depots(depot_id),\n"
    "    customer_ref TEXT NOT NULL,\n"
    "    dispatched_on TEXT,\n"
    "    total_pence INTEGER NOT NULL,\n"
    "    status TEXT NOT NULL CHECK (status IN ('paid','open','void','cancelled'))\n"
    ")",
    "CREATE TABLE intake_staging (\n"
    "    staging_id TEXT PRIMARY KEY,\n"
    "    depot_id TEXT NOT NULL,\n"
    "    customer_ref TEXT NOT NULL,\n"
    "    total_pence INTEGER NOT NULL,\n"
    "    status TEXT NOT NULL CHECK (status IN ('paid','open','void','cancelled'))\n"
    ")",
    "CREATE TABLE _revision_ledger (\n"
    "    revision INTEGER PRIMARY KEY,\n"
    "    change_id TEXT NOT NULL,\n"
    "    applied_at TEXT\n"
    ")",
]

STATIC_TABLES = ("_revision_ledger", "depots", "dispatch_orders", "intake_staging")
READABLE_TABLES = ("depots", "dispatch_orders", "intake_staging", "dispatch_orders_v2")
TABLE_KEY = {
    "depots": "depot_id",
    "dispatch_orders": "order_id",
    "intake_staging": "staging_id",
    "dispatch_orders_v2": "order_id",
}
DIGEST_SPECS = (
    ("depots", ("depot_id", "name"), "depot_id"),
    ("dispatch_orders",
     ("order_id", "depot_id", "customer_ref", "dispatched_on", "total_pence", "status"),
     "order_id"),
    ("intake_staging",
     ("staging_id", "depot_id", "customer_ref", "total_pence", "status"),
     "staging_id"),
    ("dispatch_orders_v2",
     ("order_id", "depot_id", "customer_ref", "dispatched_on", "total_pence", "status"),
     "order_id"),
)
ELIGIBLE_STATUSES = ("paid", "open")
DENIED_VERBS = (
    "ATTACH", "DETACH", "PRAGMA", "BEGIN", "COMMIT", "END",
    "ROLLBACK", "SAVEPOINT", "RELEASE",
)
ROWCOUNT_VERBS = ("INSERT", "UPDATE", "DELETE", "REPLACE")
MAX_PAGE = 25


# ---------------------------------------------------------------------------
# Small deterministic helpers
# ---------------------------------------------------------------------------
def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_text(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _last_sunday(year: int, month: int) -> date:
    if month == 12:
        nxt = date(year + 1, 1, 1)
    else:
        nxt = date(year, month + 1, 1)
    day = nxt - timedelta(days=1)
    while day.weekday() != 6:
        day -= timedelta(days=1)
    return day


def _london_offset(utc_dt: datetime) -> timedelta:
    year = utc_dt.year
    start = datetime.combine(_last_sunday(year, 3), time(1, 0), tzinfo=timezone.utc)
    end = datetime.combine(_last_sunday(year, 10), time(1, 0), tzinfo=timezone.utc)
    if start <= utc_dt < end:
        return timedelta(hours=1)
    return timedelta(0)


def _to_london_iso(iso_text: str) -> str:
    dt = datetime.fromisoformat(iso_text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    utc_dt = dt.astimezone(timezone.utc)
    return utc_dt.astimezone(timezone(_london_offset(utc_dt))).isoformat(timespec="seconds")


def _strip_leading_comments(text: str) -> str:
    body = text.lstrip()
    while True:
        if body.startswith("--"):
            newline = body.find("\n")
            if newline == -1:
                return ""
            body = body[newline + 1:].lstrip()
        elif body.startswith("/*"):
            end = body.find("*/")
            if end == -1:
                return ""
            body = body[end + 2:].lstrip()
        else:
            return body


def _verb_of(statement: str) -> str:
    body = _strip_leading_comments(statement)
    token = ""
    for char in body:
        if char.isalpha() or char == "_":
            token += char
        else:
            break
    return token.upper()


def _split_sql(text: str) -> List[str]:
    statements: List[str] = []
    buffer = ""
    for char in text:
        buffer += char
        if char == ";" and sqlite3.complete_statement(buffer):
            piece = buffer.strip()
            if piece and _verb_of(piece):
                statements.append(piece)
            buffer = ""
    tail = buffer.strip()
    if tail and _verb_of(tail):
        statements.append(tail)
    return statements


def canonical_digest(conn: sqlite3.Connection) -> str:
    """Lowercase SHA-256 over '#table' headers and pipe-joined PK-ordered rows."""
    lines: List[str] = []
    for table, columns, key in DIGEST_SPECS:
        if not _table_exists(conn, table):
            continue
        lines.append("#" + table)
        sql = "SELECT {} FROM {} ORDER BY {}".format(", ".join(columns), table, key)
        try:
            rows = conn.execute(sql).fetchall()
        except sqlite3.Error:
            rows = []
        for row in rows:
            lines.append("|".join("NULL" if value is None else str(value) for value in row))
    return hashlib.sha256("\n".join(lines).encode("utf-8")).digest().hex()


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    try:
        row = conn.execute(
            "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = ?", (table,)
        ).fetchone()
    except sqlite3.Error:
        return False
    return row is not None


def _present_tables(conn: sqlite3.Connection) -> List[str]:
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_schema WHERE type = 'table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
    except sqlite3.Error:
        return []
    return [row[0] for row in rows]


def _revision(conn: sqlite3.Connection) -> int:
    try:
        row = conn.execute("SELECT MAX(revision) FROM _revision_ledger").fetchone()
    except sqlite3.Error:
        return 0
    return int(row[0]) if row and row[0] is not None else 0


def _ledger_row(conn: sqlite3.Connection) -> Optional[dict]:
    try:
        row = conn.execute(
            "SELECT revision, change_id, applied_at FROM _revision_ledger "
            "ORDER BY revision DESC LIMIT 1"
        ).fetchone()
    except sqlite3.Error:
        return None
    if row is None:
        return None
    return {"revision": int(row[0]), "change_id": row[1], "applied_at": row[2]}


def _fk_rows(conn: sqlite3.Connection) -> List[dict]:
    try:
        rows = conn.execute("PRAGMA foreign_key_check").fetchall()
    except sqlite3.Error:
        return []
    return [
        {"table": r[0], "rowid": r[1], "parent": r[2], "fkid": r[3]} for r in rows
    ]


def _count(conn: sqlite3.Connection, sql: str, params=()) -> int:
    row = conn.execute(sql, params).fetchone()
    return int(row[0]) if row and row[0] is not None else 0


_ATTACH_ACTIONS = {getattr(sqlite3, "SQLITE_ATTACH", 24), getattr(sqlite3, "SQLITE_DETACH", 25)}


def _authorizer(action, arg1, arg2, dbname, trigger):
    if action in _ATTACH_ACTIONS:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------
class EngineFailure(BaseModel):
    error_class: str = Field(description="Python sqlite3 exception class name.")
    sqlite_errorname: Optional[str] = Field(
        default=None, description="sqlite_errorname when the interpreter exposes it."
    )
    message: str = Field(description="Raw engine message.")
    statement_index: int = Field(description="1-based index of the failing statement.")


class StatementEffect(BaseModel):
    index: int = Field(description="1-based statement index.")
    verb: str = Field(description="Leading keyword uppercased.")
    rowcount: Optional[int] = Field(
        default=None, description="Rows changed for INSERT/UPDATE/DELETE/REPLACE, else null."
    )


class MigrationAttempt(BaseModel):
    attempt_id: str = Field(description="ATT-<change digits>-<sequence>, e.g. ATT-204-01.")
    change_id: str = Field(description="Change identifier supplied by MigrationRunner.")
    base_revision: int = Field(description="Revision the caller claimed.")
    target_revision: int = Field(description="Revision the run produces on commit.")
    approval_id: str = Field(description="Opaque approval reference.")
    started_at: str = Field(description="ISO 8601 lab-local start timestamp.")
    finished_at: str = Field(description="ISO 8601 lab-local finish timestamp.")
    operation_status: Literal["committed", "rolled_back"] = Field(
        description="Outcome of the recorded transaction."
    )
    statements: List[StatementEffect] = Field(
        default_factory=list, description="One entry per executed statement."
    )
    failure: Optional[EngineFailure] = Field(
        default=None, description="Real engine error of a rolled_back run, else null."
    )


class BackupSnapshot(BaseModel):
    backup_id: str = Field(description="Caller-supplied unique snapshot id, e.g. BK-204-R17.")
    change_id: str = Field(description="Change case the snapshot belongs to.")
    revision: int = Field(description="Ledger revision in force when the snapshot was taken.")
    ledger_change_id: str = Field(description="Ledger change_id at that revision.")
    source_count: int = Field(description="dispatch_orders count inside the copied state.")
    digest: str = Field(description="Canonical digest of the copied state.")
    taken_at: str = Field(description="ISO 8601 lab-local snapshot timestamp.")


class RestoreRecord(BaseModel):
    authorization_id: str = Field(description="Recovery authorization reference, e.g. RST-204-01.")
    change_id: str = Field(description="Change being recovered.")
    backup_id: str = Field(description="Snapshot that was copied back.")
    expected_restore_revision: int = Field(description="Revision the authorization claims.")
    failure_audit_id: str = Field(description="Opaque audit reference, stored only.")
    reason: str = Field(description="Caller-supplied recovery reason.")
    restored_at: str = Field(description="ISO 8601 lab-local restore timestamp.")
    restored_revision: int = Field(description="Ledger revision read fresh after the copy.")
    source_count: int = Field(description="dispatch_orders count after the copy.")
    target_present: bool = Field(description="Whether dispatch_orders_v2 exists after the copy.")
    fk_violations: int = Field(description="foreign_key_check violations after the copy.")
    digest: str = Field(description="Canonical digest read fresh after the copy.")
    backup_digest: str = Field(description="Digest registered with the backup.")
    digest_matches_backup: bool = Field(description="True when the restore was faithful.")


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Lab clock in ISO 8601 UTC; every timestamp is derived from it.",
    )
    attempts: Dict[str, MigrationAttempt] = Field(
        default_factory=dict, description="Process-local migration attempt log keyed by attempt id."
    )
    backups: Dict[str, BackupSnapshot] = Field(
        default_factory=dict, description="Registered snapshots keyed by backup id."
    )
    restores: Dict[str, RestoreRecord] = Field(
        default_factory=dict, description="Immutable restore records keyed by authorization id."
    )


AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": ["/current_time", "/attempts", "/backups", "/restores"],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Process-local engine records are written only by public MigrationDB tools."""
    for path in ("attempts", "backups", "restores"):
        if before.get(path) != after.get(path):
            raise ValueError(
                "/{} is written only by public MigrationDB tools; Seed and Advance "
                "must not change it (mode={})".format(path, mode)
            )


DATABASE_SCHEMA = [
    EngineFailure,
    StatementEffect,
    MigrationAttempt,
    BackupSnapshot,
    RestoreRecord,
    MainModel,
]


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class MigrationDB:
    """Operator console over one real in-memory SQLite database."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)
        self._snapshots: Dict[str, sqlite3.Connection] = {}
        self._conn = self._open_connection()
        self._install_fixture()

    # -- engine plumbing ---------------------------------------------------
    @staticmethod
    def _open_connection() -> sqlite3.Connection:
        conn = sqlite3.connect(":memory:", isolation_level=None)
        try:
            conn.enable_load_extension(False)
        except (AttributeError, sqlite3.Error):
            pass
        conn.set_authorizer(_authorizer)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA temp_store = MEMORY")
        return conn

    def _install_fixture(self) -> None:
        conn = self._conn
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        for statement in (
            "DROP TABLE IF EXISTS dispatch_orders_v2",
            "DROP TABLE IF EXISTS dispatch_orders",
            "DROP TABLE IF EXISTS intake_staging",
            "DROP TABLE IF EXISTS depots",
            "DROP TABLE IF EXISTS _revision_ledger",
        ):
            conn.execute(statement)
        for ddl in FIXTURE_DDL:
            conn.execute(ddl)
        conn.executemany(
            "INSERT INTO depots (depot_id, name) VALUES (?, ?)", DEPOT_ROWS
        )
        conn.executemany(
            "INSERT INTO dispatch_orders (order_id, depot_id, customer_ref, "
            "dispatched_on, total_pence, status) VALUES (?, ?, ?, ?, ?, ?)",
            ORDER_ROWS,
        )
        conn.executemany(
            "INSERT INTO intake_staging (staging_id, depot_id, customer_ref, "
            "total_pence, status) VALUES (?, ?, ?, ?, ?)",
            STAGING_ROWS,
        )
        conn.execute(
            "INSERT INTO _revision_ledger (revision, change_id, applied_at) "
            "VALUES (?, ?, ?)",
            OPENING_LEDGER,
        )
        conn.execute("PRAGMA foreign_keys = ON")

    # -- shared helpers ----------------------------------------------------
    def _now(self) -> str:
        return _to_london_iso(self.config.current_time)

    @staticmethod
    def _err(code: str, message: str, field: Optional[str] = None) -> dict:
        return {"error": {"code": code, "message": message, "field": field}}

    def _page_args(self, limit, offset):
        if not _is_int(limit) or limit < 1 or limit > MAX_PAGE:
            return None, None, self._err(
                "INVALID_PAGE_LIMIT",
                "limit must be an integer between 1 and {}".format(MAX_PAGE),
                "limit",
            )
        if not _is_int(offset) or offset < 0:
            return None, None, self._err(
                "INVALID_PAGE_OFFSET", "offset must be an integer of zero or more", "offset"
            )
        return limit, offset, None

    def _ledger(self) -> Optional[dict]:
        return _ledger_row(self._conn)

    def _revision_now(self) -> int:
        return _revision(self._conn)

    def _state_facts(self) -> dict:
        conn = self._conn
        target_present = _table_exists(conn, "dispatch_orders_v2")
        source_count = _count(conn, "SELECT COUNT(*) FROM dispatch_orders")
        eligible_count = _count(
            conn,
            "SELECT COUNT(*) FROM dispatch_orders WHERE status IN (?, ?)",
            ELIGIBLE_STATUSES,
        )
        target_count = (
            _count(conn, "SELECT COUNT(*) FROM dispatch_orders_v2") if target_present else 0
        )
        return {
            "observed_revision": _revision(conn),
            "ledger": _ledger_row(conn),
            "target_present": target_present,
            "source_count": source_count,
            "eligible_count": eligible_count,
            "target_count": target_count,
            "fk_violations": len(_fk_rows(conn)),
            "digest": canonical_digest(conn),
            "foreign_keys_enabled": bool(conn.execute("PRAGMA foreign_keys").fetchone()[0]),
            "in_transaction": bool(conn.in_transaction),
        }

    # -- public tools ------------------------------------------------------
    @tool
    def reset_fixture(self) -> dict:
        """Rebuild the single in-memory database to the canonical revision-17 fixture.

        Rolls back any open transaction, drops ``dispatch_orders_v2`` and recreates
        depots, dispatch_orders, intake_staging and the revision ledger with the
        canonical rows, then re-asserts ``PRAGMA foreign_keys = ON``. Every
        registered backup, migration attempt and restore record is discarded so a
        snapshot or attempt from an earlier state can never be replayed; the counts
        cleared are reported.

        Returns:
            dict: revision, ledger row, foreign_keys_enabled, tables, source_count,
            eligible_count, target_present, fk_violations, digest, reset_at and the
            cleared counts, or an error envelope with code RESET_FAILED.
        """
        cleared = {
            "backups": len(self.config.backups),
            "attempts": len(self.config.attempts),
            "restores": len(self.config.restores),
        }
        for snapshot in self._snapshots.values():
            try:
                snapshot.close()
            except sqlite3.Error:
                pass
        self._snapshots = {}
        self.config.backups = {}
        self.config.attempts = {}
        self.config.restores = {}
        try:
            self._install_fixture()
            facts = self._state_facts()
        except sqlite3.Error as exc:
            return self._err(
                "RESET_FAILED", "sqlite3.{}: {}".format(type(exc).__name__, exc), None
            )
        return {
            "revision": facts["observed_revision"],
            "ledger": facts["ledger"],
            "foreign_keys_enabled": facts["foreign_keys_enabled"],
            "tables": _present_tables(self._conn),
            "source_count": facts["source_count"],
            "eligible_count": facts["eligible_count"],
            "target_present": facts["target_present"],
            "fk_violations": facts["fk_violations"],
            "digest": facts["digest"],
            "reset_at": self._now(),
            "cleared": cleared,
        }

    @tool
    def read_state(self) -> dict:
        """Read a fresh summary of the live database without writing anything.

        Queries the one live connection: current ledger revision and row, present
        tables, target presence, source/eligible/target counts, foreign-key
        violations and the canonical digest. Use it to detect stale downstream
        evidence before authorizing or accepting a recovery.

        Returns:
            dict: observed_revision, ledger {revision, change_id, applied_at},
            tables, target_present, source_count, eligible_count, target_count,
            fk_violations, digest, foreign_keys_enabled, in_transaction and
            checked_at.
        """
        facts = self._state_facts()
        return {
            "observed_revision": facts["observed_revision"],
            "ledger": facts["ledger"],
            "tables": _present_tables(self._conn),
            "target_present": facts["target_present"],
            "source_count": facts["source_count"],
            "eligible_count": facts["eligible_count"],
            "target_count": facts["target_count"],
            "fk_violations": facts["fk_violations"],
            "digest": facts["digest"],
            "foreign_keys_enabled": facts["foreign_keys_enabled"],
            "in_transaction": facts["in_transaction"],
            "checked_at": self._now(),
        }

    @tool
    def read_source_page(
        self,
        table: Literal["depots", "dispatch_orders", "intake_staging", "dispatch_orders_v2"],
        limit: int = 5,
        offset: int = 0,
    ) -> dict:
        """Page deterministically through a fixture table or the migrated target table.

        Rows are ordered by primary key (depot_id, order_id, staging_id) and the
        page is capped at 25 rows. ``dispatch_orders_v2`` is refused as
        TARGET_TABLE_ABSENT while the target does not exist.

        Args:
            table: depots, dispatch_orders, intake_staging or dispatch_orders_v2.
            limit: Page size, 1..25. Defaults to 5.
            offset: Zero-based row offset into the key ordering. Defaults to 0.

        Returns:
            dict: table, rows with the table's typed columns, total_rows, returned,
            next_offset (null on the last page) and truncated; or an error envelope
            with UNKNOWN_TABLE / TARGET_TABLE_ABSENT / INVALID_PAGE_* codes.
        """
        if not isinstance(table, str):
            return self._err("UNKNOWN_TABLE", "table must be a text table name", "table")
        if table not in READABLE_TABLES:
            return self._err(
                "UNKNOWN_TABLE",
                "unknown table {!r}; expected depots, dispatch_orders, "
                "intake_staging or dispatch_orders_v2".format(table),
                "table",
            )
        if not _table_exists(self._conn, table):
            return self._err(
                "TARGET_TABLE_ABSENT",
                "{} is absent at the current revision".format(table),
                "table",
            )
        page_limit, page_offset, error = self._page_args(limit, offset)
        if error is not None:
            return error
        total = _count(self._conn, "SELECT COUNT(*) FROM {}".format(table))
        cursor = self._conn.execute(
            "SELECT * FROM {} ORDER BY {} LIMIT ? OFFSET ?".format(table, TABLE_KEY[table]),
            (page_limit, page_offset),
        )
        columns = [description[0] for description in cursor.description]
        rows = [dict(zip(columns, record)) for record in cursor.fetchall()]
        next_offset = page_offset + page_limit if page_offset + page_limit < total else None
        return {
            "table": table,
            "rows": rows,
            "total_rows": total,
            "returned": len(rows),
            "next_offset": next_offset,
            "truncated": next_offset is not None,
        }

    @tool
    def create_backup(self, backup_id: str, change_id: str, expected_revision: int) -> dict:
        """Register a real page-level snapshot of the live database at its current revision.

        Copies the whole in-memory database with the sqlite3 online backup API into
        a private snapshot connection and registers the revision, ledger change,
        source count and canonical digest of the copied state. Nothing is written
        when ``expected_revision`` does not equal the current ledger revision.

        Args:
            backup_id: Unique snapshot identifier, e.g. BK-204-R17.
            change_id: Change case the snapshot is taken for, e.g. CR-204.
            expected_revision: Revision the operator believes is live; must equal
                the current ledger revision.

        Returns:
            dict: backup_id, change_id, revision, ledger_change_id, source_count,
            digest and taken_at; or an error envelope with BACKUP_ID_REQUIRED,
            CHANGE_ID_REQUIRED, DUPLICATE_BACKUP, STALE_REVISION,
            TRANSACTION_PENDING or BACKUP_FAILED.
        """
        if not _is_text(backup_id):
            return self._err(
                "BACKUP_ID_REQUIRED", "backup_id must be a non-blank snapshot id", "backup_id"
            )
        if not _is_text(change_id):
            return self._err(
                "CHANGE_ID_REQUIRED", "change_id must be a non-blank change reference", "change_id"
            )
        if not _is_int(expected_revision):
            return self._err(
                "INVALID_ARGUMENT", "expected_revision must be an integer", "expected_revision"
            )
        if backup_id in self.config.backups or backup_id in self._snapshots:
            return self._err(
                "DUPLICATE_BACKUP", "backup {} is already registered".format(backup_id), "backup_id"
            )
        if self._conn.in_transaction:
            return self._err(
                "TRANSACTION_PENDING", "cannot snapshot with a transaction open", None
            )
        current = self._revision_now()
        if expected_revision != current:
            return self._err(
                "STALE_REVISION",
                "expected_revision {} does not match the current ledger revision {}".format(
                    expected_revision, current
                ),
                "expected_revision",
            )
        try:
            snapshot = sqlite3.connect(":memory:")
            self._conn.backup(snapshot)
        except sqlite3.Error as exc:
            try:
                snapshot.close()
            except (UnboundLocalError, sqlite3.Error):
                pass
            return self._err(
                "BACKUP_FAILED", "sqlite3.{}: {}".format(type(exc).__name__, exc), None
            )
        ledger = _ledger_row(snapshot) or {}
        record = BackupSnapshot(
            backup_id=backup_id,
            change_id=change_id,
            revision=int(ledger.get("revision") or 0),
            ledger_change_id=str(ledger.get("change_id") or ""),
            source_count=_count(snapshot, "SELECT COUNT(*) FROM dispatch_orders"),
            digest=canonical_digest(snapshot),
            taken_at=self._now(),
        )
        self.config.backups[backup_id] = record
        self._snapshots[backup_id] = snapshot
        return record.model_dump()

    @tool
    def list_backups(self, limit: int = 5, offset: int = 0) -> dict:
        """Page through registered snapshots in registration order.

        Args:
            limit: Maximum records to return, 1..25. Defaults to 5.
            offset: Zero-based record offset into registration order. Defaults to 0.

        Returns:
            dict: backups (backup_id, change_id, revision, ledger_change_id,
            source_count, digest, taken_at), total, next_offset (null on the last
            page) and truncated; or an error envelope with INVALID_PAGE_LIMIT or
            INVALID_PAGE_OFFSET.
        """
        page_limit, page_offset, error = self._page_args(limit, offset)
        if error is not None:
            return error
        ordered = list(self.config.backups.values())
        total = len(ordered)
        page = ordered[page_offset:page_offset + page_limit]
        next_offset = page_offset + page_limit if page_offset + page_limit < total else None
        return {
            "backups": [record.model_dump() for record in page],
            "total": total,
            "next_offset": next_offset,
            "truncated": next_offset is not None,
        }

    # -- attempt helpers ---------------------------------------------------
    def _next_attempt_id(self, change_id: str) -> str:
        digits = "".join(char for char in change_id if char.isdigit()) or "0"
        prefix = "ATT-{}-".format(digits)
        highest = 0
        for attempt_id in self.config.attempts:
            if attempt_id.startswith(prefix):
                suffix = attempt_id[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        return "{}{:02d}".format(prefix, highest + 1)

    def _last_attempt(self, change_id: str) -> Optional[MigrationAttempt]:
        latest = None
        for attempt in self.config.attempts.values():
            if attempt.change_id == change_id:
                latest = attempt
        return latest

    def _attempt_payload(self, attempt: MigrationAttempt) -> dict:
        return {
            "attempt_id": attempt.attempt_id,
            "change_id": attempt.change_id,
            "base_revision": attempt.base_revision,
            "target_revision": attempt.target_revision,
            "approval_id": attempt.approval_id,
            "operation_status": attempt.operation_status,
            "observed_revision": self._revision_now(),
            "started_at": attempt.started_at,
            "finished_at": attempt.finished_at,
            "in_transaction": bool(self._conn.in_transaction),
            "statements": [effect.model_dump() for effect in attempt.statements],
            "failure": attempt.failure.model_dump() if attempt.failure else None,
        }

    @tool
    def execute_change(
        self,
        change_id: str,
        base_revision: int,
        target_revision: int,
        approval_id: str,
        sql_text: str,
    ) -> dict:
        """Run approved migration SQL verbatim on the live database in one transaction.

        Accepts the MigrationRunner handoff exactly as received. Statements are split
        on sqlite3.complete_statement boundaries and run after an explicit BEGIN; on
        commit the target revision row is written to the ledger inside the same
        transaction, and on any real sqlite3 error the whole unit - DDL included - is
        rolled back and the engine failure is recorded. An accepted call always
        returns a stored attempt record (committed or rolled_back); refusals store
        nothing and change nothing.

        Args:
            change_id: Change identifier from the approved record, e.g. CR-204.
            base_revision: Revision the change was written against; must equal the
                current ledger revision.
            target_revision: Revision the change produces; must equal
                base_revision + 1.
            approval_id: Approval reference from MigrationRunner, e.g. APR-204-01.
            sql_text: Exact stored SQL text, one or more semicolon-terminated
                statements, run verbatim.

        Returns:
            dict: attempt_id, change_id, base_revision, target_revision, approval_id,
            operation_status, observed_revision, timestamps, per-statement effects
            and failure; or an error envelope with CHANGE_ID_REQUIRED, SQL_REQUIRED,
            APPROVAL_REQUIRED, BASE_REVISION_MISMATCH, NON_MONOTONIC_TARGET,
            NOT_AUTHORIZED or TRANSACTION_PENDING.
        """
        if not _is_text(change_id):
            return self._err(
                "CHANGE_ID_REQUIRED", "change_id must be a non-blank string", "change_id"
            )
        if not _is_text(sql_text):
            return self._err(
                "SQL_REQUIRED", "sql_text must be a non-blank string of statements", "sql_text"
            )
        if not _is_text(approval_id):
            return self._err(
                "APPROVAL_REQUIRED", "approval_id must be a non-blank approval reference",
                "approval_id",
            )
        if not _is_int(base_revision):
            return self._err(
                "INVALID_ARGUMENT", "base_revision must be an integer", "base_revision"
            )
        if not _is_int(target_revision):
            return self._err(
                "INVALID_ARGUMENT", "target_revision must be an integer", "target_revision"
            )
        if self._conn.in_transaction:
            return self._err(
                "TRANSACTION_PENDING", "a transaction is already open on the live connection", None
            )
        current = self._revision_now()
        if base_revision != current:
            return self._err(
                "BASE_REVISION_MISMATCH",
                "base_revision {} does not match the current ledger revision {}".format(
                    base_revision, current
                ),
                "base_revision",
            )
        if target_revision != base_revision + 1:
            return self._err(
                "NON_MONOTONIC_TARGET",
                "target_revision must equal base_revision + 1 ({}), got {}".format(
                    base_revision + 1, target_revision
                ),
                "target_revision",
            )
        statements = _split_sql(sql_text)
        if not statements:
            return self._err(
                "SQL_REQUIRED", "sql_text contains no executable statement", "sql_text"
            )
        for index, statement in enumerate(statements, start=1):
            if _verb_of(statement) in DENIED_VERBS:
                return self._err(
                    "NOT_AUTHORIZED",
                    "statement {} ({}) is not permitted in the isolated lab".format(
                        index, _verb_of(statement)
                    ),
                    "sql_text",
                )
        conn = self._conn
        started_at = self._now()
        effects: List[StatementEffect] = []
        failure: Optional[EngineFailure] = None
        try:
            conn.execute("BEGIN")
            for index, statement in enumerate(statements, start=1):
                verb = _verb_of(statement)
                try:
                    conn.execute(statement)
                except sqlite3.Error as exc:
                    effects.append(StatementEffect(index=index, verb=verb, rowcount=None))
                    failure = EngineFailure(
                        error_class=type(exc).__name__,
                        sqlite_errorname=getattr(exc, "sqlite_errorname", None),
                        message=str(exc),
                        statement_index=index,
                    )
                    raise
                rowcount = None
                if verb in ROWCOUNT_VERBS:
                    rowcount = int(conn.execute("SELECT changes()").fetchone()[0])
                effects.append(StatementEffect(index=index, verb=verb, rowcount=rowcount))
            conn.execute(
                "INSERT INTO _revision_ledger (revision, change_id, applied_at) "
                "VALUES (?, ?, ?)",
                (target_revision, change_id, started_at),
            )
            conn.execute("COMMIT")
            operation_status = "committed"
        except sqlite3.Error as exc:
            if failure is None:
                failure = EngineFailure(
                    error_class=type(exc).__name__,
                    sqlite_errorname=getattr(exc, "sqlite_errorname", None),
                    message=str(exc),
                    statement_index=len(effects) + 1,
                )
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            operation_status = "rolled_back"
        attempt = MigrationAttempt(
            attempt_id=self._next_attempt_id(change_id),
            change_id=change_id,
            base_revision=base_revision,
            target_revision=target_revision,
            approval_id=approval_id,
            started_at=started_at,
            finished_at=self._now(),
            operation_status=operation_status,
            statements=effects,
            failure=failure,
        )
        self.config.attempts[attempt.attempt_id] = attempt
        return self._attempt_payload(attempt)

    @tool
    def list_attempts(
        self, change_id: Optional[str] = None, limit: int = 5, offset: int = 0
    ) -> dict:
        """Page through the process-local migration attempt log, newest first.

        Attempts recorded before a restore rewound the database stay readable.

        Args:
            change_id: Optional change filter, e.g. CR-204; omit to list all.
            limit: Maximum records to return, 1..25. Defaults to 5.
            offset: Zero-based offset into the newest-first list. Defaults to 0.

        Returns:
            dict: attempts (full attempt records with operation_status, statements
            and failure), total, next_offset (null on the last page) and truncated;
            or an error envelope with CHANGE_ID_REQUIRED, INVALID_PAGE_LIMIT or
            INVALID_PAGE_OFFSET.
        """
        if change_id is not None:
            if not isinstance(change_id, str) or change_id.strip() == "":
                return self._err(
                    "CHANGE_ID_REQUIRED", "change_id must not be blank when supplied", "change_id"
                )
        page_limit, page_offset, error = self._page_args(limit, offset)
        if error is not None:
            return error
        records = [
            attempt
            for attempt in self.config.attempts.values()
            if change_id is None or attempt.change_id == change_id
        ]
        ordered = list(reversed(records))
        total = len(ordered)
        page = ordered[page_offset:page_offset + page_limit]
        next_offset = page_offset + page_limit if page_offset + page_limit < total else None
        return {
            "attempts": [attempt.model_dump() for attempt in page],
            "total": total,
            "next_offset": next_offset,
            "truncated": next_offset is not None,
        }

    @tool
    def verify_change(
        self, change_id: str, missing_limit: int = 3, missing_offset: int = 0
    ) -> dict:
        """Verify a change by fresh read-only queries instead of the run's status flag.

        Re-derives schema presence, source/target counts, eligible (paid, open)
        source-to-target key coverage with a bounded missing-key page, target keys
        with no eligible source row, foreign-key violations and the canonical digest
        from current data. The recorded attempt outcome is attached separately and is
        never used to compute a fact. An absent target is reported as
        schema_present false, not raised.

        Args:
            change_id: Change identifier the evidence is bound to, e.g. CR-204.
            missing_limit: Missing-key page size, 1..25. Defaults to 3.
            missing_offset: Zero-based offset into the missing keys ordered by
                order_id. Defaults to 0.

        Returns:
            dict: change_id, observed_revision, ledger_change_id, schema_present,
            source_count, eligible_count, target_count, missing_keys, missing_total,
            missing_next_offset, missing_truncated, ineligible_target_count,
            fk_violations, fk_violation_sample, digest, operation_status (recorded),
            attempt and checked_at; or an error envelope.
        """
        if not _is_text(change_id):
            return self._err(
                "CHANGE_ID_REQUIRED", "change_id must be a non-blank string", "change_id"
            )
        page_limit, page_offset, error = self._page_args(missing_limit, missing_offset)
        if error is not None:
            return error
        conn = self._conn
        missing_sql = (
            "SELECT s.order_id FROM dispatch_orders s "
            "WHERE s.status IN (?, ?) AND NOT EXISTS "
            "(SELECT 1 FROM dispatch_orders_v2 t WHERE t.order_id = s.order_id) "
            "ORDER BY s.order_id LIMIT ? OFFSET ?"
        )
        missing_count_sql = (
            "SELECT COUNT(*) FROM dispatch_orders s "
            "WHERE s.status IN (?, ?) AND NOT EXISTS "
            "(SELECT 1 FROM dispatch_orders_v2 t WHERE t.order_id = s.order_id)"
        )
        plain_missing_sql = (
            "SELECT s.order_id FROM dispatch_orders s WHERE s.status IN (?, ?) "
            "ORDER BY s.order_id LIMIT ? OFFSET ?"
        )
        try:
            target_present = _table_exists(conn, "dispatch_orders_v2")
            source_count = _count(conn, "SELECT COUNT(*) FROM dispatch_orders")
            eligible_count = _count(
                conn,
                "SELECT COUNT(*) FROM dispatch_orders WHERE status IN (?, ?)",
                ELIGIBLE_STATUSES,
            )
            if target_present:
                target_count = _count(conn, "SELECT COUNT(*) FROM dispatch_orders_v2")
                missing_total = _count(conn, missing_count_sql, ELIGIBLE_STATUSES)
                missing_rows = conn.execute(
                    missing_sql, ELIGIBLE_STATUSES + (page_limit, page_offset)
                ).fetchall()
                ineligible_target_count = _count(
                    conn,
                    "SELECT COUNT(*) FROM dispatch_orders_v2 t WHERE NOT EXISTS "
                    "(SELECT 1 FROM dispatch_orders s WHERE s.order_id = t.order_id "
                    "AND s.status IN (?, ?))",
                    ELIGIBLE_STATUSES,
                )
            else:
                target_count = 0
                missing_total = eligible_count
                missing_rows = conn.execute(
                    plain_missing_sql, ELIGIBLE_STATUSES + (page_limit, page_offset)
                ).fetchall()
                ineligible_target_count = 0
            fk_rows = _fk_rows(conn)
            ledger = _ledger_row(conn)
            digest = canonical_digest(conn)
        except sqlite3.Error as exc:
            return self._err(
                "VERIFY_FAILED", "sqlite3.{}: {}".format(type(exc).__name__, exc), None
            )
        next_offset = (
            page_offset + page_limit if page_offset + page_limit < missing_total else None
        )
        latest = self._last_attempt(change_id)
        attempt_summary = None
        if latest is not None:
            attempt_summary = {
                "attempt_id": latest.attempt_id,
                "base_revision": latest.base_revision,
                "target_revision": latest.target_revision,
                "approval_id": latest.approval_id,
                "finished_at": latest.finished_at,
            }
        return {
            "change_id": change_id,
            "observed_revision": int(ledger["revision"]) if ledger else 0,
            "ledger_change_id": ledger["change_id"] if ledger else None,
            "schema_present": target_present,
            "eligible_statuses": list(ELIGIBLE_STATUSES),
            "source_count": source_count,
            "eligible_count": eligible_count,
            "target_count": target_count,
            "missing_keys": [row[0] for row in missing_rows],
            "missing_total": missing_total,
            "missing_next_offset": next_offset,
            "missing_truncated": next_offset is not None,
            "ineligible_target_count": ineligible_target_count,
            "fk_violations": len(fk_rows),
            "fk_violation_sample": fk_rows[:5],
            "digest": digest,
            "operation_status": latest.operation_status if latest else None,
            "attempt": attempt_summary,
            "checked_at": self._now(),
        }

    @tool
    def restore_backup(
        self,
        authorization_id: str,
        change_id: str,
        backup_id: str,
        expected_restore_revision: int,
        failure_audit_id: str,
        reason: str,
    ) -> dict:
        """Copy an authorized snapshot back over the same live database in place.

        Accepts the MigrationRestore authorization as issued. The snapshot must be
        registered, at ``expected_restore_revision`` and for the same change; the
        live ledger must differ from that revision and the authorization may be
        recorded once only. After the page copy the tool re-asserts
        ``PRAGMA foreign_keys = ON`` and returns the fresh post-restore readback.
        It never judges whether the underlying audit deserved recovery.

        Args:
            authorization_id: Recovery authorization reference, e.g. RST-204-01.
            change_id: Change being recovered, e.g. CR-204; must match the backup.
            backup_id: Registered snapshot to copy back, e.g. BK-204-R17.
            expected_restore_revision: Revision the authorization claims, e.g. 17.
            failure_audit_id: MigrationChecks audit reference, e.g. AUD-204-01;
                stored as an opaque reference.
            reason: Short recovery reason carried from the authorization.

        Returns:
            dict: authorization_id, change_id, backup_id, expected_restore_revision,
            failure_audit_id, reason, restored_revision, source_count,
            target_present, fk_violations, digest, backup_digest,
            digest_matches_backup, restored_at and in_transaction; or an error
            envelope with UNKNOWN_BACKUP, REVISION_MISMATCH, CHANGE_MISMATCH,
            ALREADY_AT_REVISION, DUPLICATE_AUTHORIZATION, AUTHORIZATION_REQUIRED,
            AUDIT_REFERENCE_REQUIRED, TRANSACTION_PENDING or RESTORE_FAILED.
        """
        if not _is_text(authorization_id):
            return self._err(
                "AUTHORIZATION_REQUIRED",
                "authorization_id must be a non-blank recovery reference",
                "authorization_id",
            )
        if not _is_text(failure_audit_id):
            return self._err(
                "AUDIT_REFERENCE_REQUIRED",
                "failure_audit_id must be a non-blank audit reference",
                "failure_audit_id",
            )
        if not _is_text(backup_id):
            return self._err(
                "UNKNOWN_BACKUP", "backup_id must name a registered snapshot", "backup_id"
            )
        if not _is_text(change_id):
            return self._err(
                "CHANGE_MISMATCH", "change_id must be a non-blank change reference", "change_id"
            )
        if not _is_int(expected_restore_revision):
            return self._err(
                "INVALID_ARGUMENT",
                "expected_restore_revision must be an integer",
                "expected_restore_revision",
            )
        if not isinstance(reason, str):
            return self._err("INVALID_ARGUMENT", "reason must be text", "reason")
        if authorization_id in self.config.restores:
            return self._err(
                "DUPLICATE_AUTHORIZATION",
                "authorization {} has already been applied".format(authorization_id),
                "authorization_id",
            )
        backup = self.config.backups.get(backup_id)
        snapshot = self._snapshots.get(backup_id)
        if backup is None or snapshot is None:
            return self._err(
                "UNKNOWN_BACKUP", "backup {} is not registered".format(backup_id), "backup_id"
            )
        if backup.revision != expected_restore_revision:
            return self._err(
                "REVISION_MISMATCH",
                "backup {} is registered at revision {}, not {}".format(
                    backup_id, backup.revision, expected_restore_revision
                ),
                "expected_restore_revision",
            )
        if backup.change_id != change_id:
            return self._err(
                "CHANGE_MISMATCH",
                "backup {} belongs to {}, not {}".format(
                    backup_id, backup.change_id, change_id
                ),
                "change_id",
            )
        current = self._revision_now()
        if current == expected_restore_revision:
            return self._err(
                "ALREADY_AT_REVISION",
                "the live ledger is already at revision {}".format(current),
                "expected_restore_revision",
            )
        if self._conn.in_transaction:
            return self._err(
                "TRANSACTION_PENDING", "cannot restore with a transaction open", None
            )
        try:
            snapshot.backup(self._conn)
            self._conn.execute("PRAGMA foreign_keys = ON")
        except sqlite3.Error as exc:
            return self._err(
                "RESTORE_FAILED", "sqlite3.{}: {}".format(type(exc).__name__, exc), None
            )
        facts = self._state_facts()
        restored_at = self._now()
        record = RestoreRecord(
            authorization_id=authorization_id,
            change_id=change_id,
            backup_id=backup_id,
            expected_restore_revision=expected_restore_revision,
            failure_audit_id=failure_audit_id,
            reason=reason,
            restored_at=restored_at,
            restored_revision=facts["observed_revision"],
            source_count=facts["source_count"],
            target_present=facts["target_present"],
            fk_violations=facts["fk_violations"],
            digest=facts["digest"],
            backup_digest=backup.digest,
            digest_matches_backup=facts["digest"] == backup.digest,
        )
        self.config.restores[authorization_id] = record
        payload = record.model_dump()
        payload["in_transaction"] = bool(self._conn.in_transaction)
        return payload

    @tool
    def list_restores(self, limit: int = 5, offset: int = 0) -> dict:
        """Page through the immutable restore records in registration order.

        Args:
            limit: Maximum records to return, 1..25. Defaults to 5.
            offset: Zero-based record offset into registration order. Defaults to 0.

        Returns:
            dict: restores (authorization id, change, backup, expected and observed
            revision, audit reference, reason, timestamps, counts, target presence,
            foreign-key violations, digest and digest_matches_backup), total,
            next_offset (null on the last page) and truncated; or an error envelope
            with INVALID_PAGE_LIMIT or INVALID_PAGE_OFFSET.
        """
        page_limit, page_offset, error = self._page_args(limit, offset)
        if error is not None:
            return error
        ordered = list(self.config.restores.values())
        total = len(ordered)
        page = ordered[page_offset:page_offset + page_limit]
        next_offset = page_offset + page_limit if page_offset + page_limit < total else None
        return {
            "restores": [record.model_dump() for record in page],
            "total": total,
            "next_offset": next_offset,
            "truncated": next_offset is not None,
        }


TOOL_CLASS = MigrationDB


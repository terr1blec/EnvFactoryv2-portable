"""DataShelf: the data steward's source-file and table registry at Bellwether Data Workshop."""

from __future__ import annotations

import hashlib
from datetime import date, datetime
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# closed vocabularies
# ---------------------------------------------------------------------------

DATA_TYPES: List[str] = ["string", "integer", "number", "boolean", "date", "datetime", "year", "any"]
NUMERIC_DATA_TYPES = ("integer", "number")
UNITS: List[Dict[str, str]] = [
    {"code": "min", "measures": "duration"},
    {"code": "h", "measures": "duration"},
    {"code": "lb", "measures": "mass"},
    {"code": "kg", "measures": "mass"},
    {"code": "mi", "measures": "distance"},
    {"code": "km", "measures": "distance"},
    {"code": "count", "measures": "dimensionless"},
    {"code": "USD", "measures": "money"},
]
UNIT_CODES: List[str] = [unit["code"] for unit in UNITS]
FILE_ROLES: List[str] = ["table_source", "reference_master", "readme", "schema", "unexpected"]
DELIVERY_METHODS: List[str] = ["CLIENT_UPLOAD", "CLIENT_EMAIL", "SHARED_LINK", "PHYSICAL_MEDIA"]
FOLDER_STATUSES: List[str] = ["registered", "withdrawn"]
ENTRY_STATUSES: List[str] = ["registered", "replaced", "voided"]
VERSION_STATUSES: List[str] = ["published", "superseded", "withdrawn"]
INPUT_STATUSES: List[str] = ["current", "stale_input"]
CASE_CODE_SETS: List[str] = ["terminals", "reason_codes"]
TABLE_KINDS: List[str] = ["event_table", "master_table", "lookup_table"]
SUPERSESSION_REASON_CODES: List[str] = [
    "CLIENT_CORRECTION",
    "STEWARD_CORRECTION",
    "SCHEMA_CORRECTION",
    "WRONG_FILE_SUPPLIED",
    "SCOPE_CHANGE",
]
REPLACEMENT_REASON_CODES: List[str] = [
    "CLIENT_CORRECTION",
    "STEWARD_CORRECTION",
    "WRONG_FILE_SUPPLIED",
    "RE_EXPORT",
    "UNREADABLE_FILE",
]
VERSION_WITHDRAWAL_REASON_CODES: List[str] = [
    "PUBLISHED_IN_ERROR",
    "WRONG_FOLDER",
    "CHECKSUM_MISMATCH",
    "UNREADABLE_FILE",
]
FOLDER_WITHDRAWAL_REASON_CODES: List[str] = [
    "WRONG_CASE",
    "WRONG_CLIENT",
    "DUPLICATE_DELIVERY",
    "STRAY_FOLDER",
]
VOID_REASON_CODES: List[str] = [
    "STRAY_FILE",
    "REGISTERED_IN_ERROR",
    "UNREADABLE_FILE",
    "WRONG_CHECKSUM",
    "SUPERSEDED_BY_REPLACEMENT",
]
EVENT_TYPES: List[str] = [
    "case_reference_recorded",
    "case_reference_corrected",
    "folder_registered",
    "folder_withdrawn",
    "file_corrected",
    "file_replaced",
    "file_voided",
    "inventory_saved",
    "version_published",
    "version_superseded",
    "version_withdrawn",
]
PAGE_LIMIT_DEFAULT = 50
PAGE_LIMIT_MAX = 200

DataTypeCode = Literal["string", "integer", "number", "boolean", "date", "datetime", "year", "any"]
UnitCode = Literal["min", "h", "lb", "kg", "mi", "km", "count", "USD"]
CaseCodeSetCode = Literal["terminals", "reason_codes"]
FileRoleCode = Literal["table_source", "reference_master", "readme", "schema", "unexpected"]
EntryKindCode = Literal["folder", "file"]
EntryStatusCode = Literal["registered", "replaced", "voided"]
FolderStatusCode = Literal["registered", "withdrawn"]
VersionStatusCode = Literal["published", "superseded", "withdrawn"]
TableKindCode = Literal["event_table", "master_table", "lookup_table"]
DeliveryMethodCode = Literal["CLIENT_UPLOAD", "CLIENT_EMAIL", "SHARED_LINK", "PHYSICAL_MEDIA"]

ColumnValue = Union[str, int, bool, None, List[str]]
TableValue = Union[str, int, bool, None, List[str], List[Dict[str, ColumnValue]]]
EntryValue = Union[str, int, bool, None, List[str], Dict[str, List[str]]]


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------


class ColumnDefinition(BaseModel):
    position: int = Field(description="1-based position of the column inside its table.")
    name: str = Field(description="Column name as QueryBench writes it.")
    data_type: DataTypeCode = Field(description="Catalog data type of the column.")
    unit: Optional[UnitCode] = Field(default=None, description="Catalog unit code; required for numeric columns.")
    missing_values: List[str] = Field(default_factory=lambda: [""], description="Literal strings treated as blank.")
    allowed_values: Optional[List[str]] = Field(default=None, description="Closed value list, when the client documents one.")
    case_code_set: Optional[CaseCodeSetCode] = Field(default=None, description="Brief code set this column conforms to.")
    required: bool = Field(default=False, description="Whether the column must carry a value.")
    description: Optional[str] = Field(default=None, description="Steward documentation of the column.")
    observed_value_count: Optional[int] = Field(default=None, ge=0, description="Distinct non-blank values observed.")
    observed_blank_count: Optional[int] = Field(default=None, ge=0, description="Blank cells observed.")


class CaseReference(BaseModel):
    case_reference: str = Field(description="Opaque case identifier mirrored from BriefDesk.")
    client_name: str = Field(description="Client organization named on the brief.")
    analysis_window_start: str = Field(description="Inclusive first date of the analysis window, YYYY-MM-DD.")
    analysis_window_end: str = Field(description="Inclusive last date of the analysis window, YYYY-MM-DD.")
    expected_terminals: List[str] = Field(default_factory=list, description="Terminal codes the brief places in scope.")
    expected_reason_codes: List[str] = Field(default_factory=list, description="Reason codes the brief allows, \"\" for blank rows.")
    expected_tables: List[str] = Field(default_factory=list, description="Table names the brief expects.")
    deliverable_formats: List[str] = Field(default_factory=list, description="Deliverable format codes the brief commits to.")
    deliverable_due_at: str = Field(description="ISO 8601 instant with offset when the deliverable is due.")
    recorded_at: str = Field(description="Instant the mirror was created.")
    updated_at: str = Field(description="Instant of the latest correction.")
    revision: int = Field(default=1, ge=1, description="Starts at 1 and increments on each correction.")


class DeliveryFolder(BaseModel):
    folder_reference: str = Field(description="Local delivery folder identifier.")
    case_reference: str = Field(description="Case this delivery is registered against.")
    source_folder_name: str = Field(description="Folder name as delivered.")
    storage_path: str = Field(description="Opaque workshop storage location of the delivered folder.")
    received_at: str = Field(description="Instant the export arrived, not the registration moment.")
    registered_at: str = Field(description="Instant DataShelf registered the folder.")
    delivery_method: DeliveryMethodCode = Field(description="Closed delivery method code.")
    entry_count: int = Field(default=0, ge=0, description="Inventory lines, folders plus files.")
    file_count: int = Field(default=0, ge=0, description="Registered file entries.")
    total_bytes: int = Field(default=0, ge=0, description="Sum of size_bytes over registered file entries.")
    folder_manifest_digest: str = Field(default="", description="SHA-256 over the registered file manifest lines.")
    status: FolderStatusCode = Field(default="registered", description="registered or withdrawn.")
    withdrawal_reason_code: Optional[str] = Field(default=None, description="Null unless withdrawn.")
    withdrawal_note: Optional[str] = Field(default=None, description="Null unless withdrawn.")
    withdrawn_at: Optional[str] = Field(default=None, description="Null unless withdrawn.")


class SourceEntry(BaseModel):
    source_entry_id: str = Field(description="Local source entry identifier.")
    folder_reference: str = Field(description="Delivery folder containing this entry.")
    relative_path: str = Field(description="POSIX path relative to the delivered folder, no leading slash.")
    entry_kind: EntryKindCode = Field(description="folder or file.")
    file_name: Optional[str] = Field(default=None, description="File name for file entries.")
    media_type: Optional[str] = Field(default=None, description="Media type for files.")
    format: Optional[str] = Field(default=None, description="Format code for files.")
    size_bytes: Optional[int] = Field(default=None, ge=0, description="File size in bytes.")
    sha256: Optional[str] = Field(default=None, description="Lowercase 64-hex SHA-256 of the file bytes.")
    data_row_count: Optional[int] = Field(default=None, ge=0, description="Observed data rows, header excluded.")
    has_header: Optional[bool] = Field(default=None, description="Whether the file has a header row.")
    delimiter: Optional[str] = Field(default=None, description="Field delimiter for delimited text files.")
    encoding: Optional[str] = Field(default=None, description="Text encoding.")
    role: Optional[FileRoleCode] = Field(default=None, description="Table source, master, readme, schema or unexpected.")
    status: EntryStatusCode = Field(default="registered", description="registered, replaced or voided.")
    received_at: str = Field(description="Instant the file arrived.")
    registered_at: str = Field(description="Instant the entry was registered.")
    replaces_entry_id: Optional[str] = Field(default=None, description="Prior entry this one replaces.")
    void_reason_code: Optional[str] = Field(default=None, description="Null unless voided.")
    void_note: Optional[str] = Field(default=None, description="Null unless voided.")
    voided_at: Optional[str] = Field(default=None, description="Null unless voided.")
    observed_values: Optional[Dict[str, List[str]]] = Field(default=None, description="Distinct literal values observed per column.")


class TableInventory(BaseModel):
    inventory_id: str = Field(description="Local identifier of this working inventory row.")
    folder_reference: str = Field(description="Delivery folder whose working inventory this table belongs to.")
    table_name: str = Field(description="Table name, e.g. shipments.")
    source_entry_id: str = Field(description="Registered source entry the table was cut from.")
    source_sha256: str = Field(description="SHA-256 of the source file at inventory time.")
    table_kind: TableKindCode = Field(description="event_table, master_table or lookup_table.")
    row_count: int = Field(default=0, ge=0, description="Data rows counted in the source file.")
    column_count: int = Field(default=0, ge=0, description="Number of ordered column definitions.")
    primary_key: List[str] = Field(default_factory=list, description="Ordered primary key column names.")
    note: Optional[str] = Field(default=None, description="Steward note about the table.")
    saved_at: str = Field(description="Instant of the latest save.")
    columns: List[ColumnDefinition] = Field(default_factory=list, description="Ordered column documentation.")


class VersionTableSnapshot(BaseModel):
    table_name: str = Field(description="Frozen table name.")
    table_kind: TableKindCode = Field(description="Frozen table kind.")
    source_entry_id: str = Field(description="Source entry the table was cut from.")
    relative_path: str = Field(description="Frozen POSIX path of the source file.")
    sha256: str = Field(description="Frozen SHA-256 of the source file.")
    row_count: int = Field(default=0, ge=0, description="Frozen data row count.")
    column_count: int = Field(default=0, ge=0, description="Number of frozen column definitions.")
    primary_key: List[str] = Field(default_factory=list, description="Frozen primary key column names.")
    note: Optional[str] = Field(default=None, description="Frozen steward note.")
    columns: List[ColumnDefinition] = Field(default_factory=list, description="Frozen ordered column manifest.")


class DatasetVersion(BaseModel):
    version_reference: str = Field(description="Opaque stable version identifier QueryBench pins.")
    version_number: int = Field(ge=1, description="1, 2, 3, ... per case, never reused.")
    case_reference: str = Field(description="Case this version belongs to.")
    folder_reference: str = Field(description="Delivery folder the version was published from.")
    status: VersionStatusCode = Field(default="published", description="published, superseded or withdrawn.")
    published_at: str = Field(description="Instant of publication.")
    published_by: str = Field(default="data_steward", description="Operator this desk serves.")
    supersedes_version_reference: Optional[str] = Field(default=None, description="Predecessor replaced at publication.")
    superseded_by_version_reference: Optional[str] = Field(default=None, description="Successor that replaced this version.")
    supersession_reason_code: Optional[str] = Field(default=None, description="Closed supersession reason code.")
    superseded_at: Optional[str] = Field(default=None, description="Instant the successor was published.")
    note: Optional[str] = Field(default=None, description="Steward note for the publication.")
    withdrawal_reason_code: Optional[str] = Field(default=None, description="Null unless withdrawn.")
    withdrawal_note: Optional[str] = Field(default=None, description="Null unless withdrawn.")
    withdrawn_at: Optional[str] = Field(default=None, description="Null unless withdrawn.")
    table_count: int = Field(default=0, ge=0, description="Number of frozen table snapshots.")
    total_row_count: int = Field(default=0, ge=0, description="Sum of frozen table row counts.")
    manifest_digest: str = Field(default="", description="SHA-256 over the frozen snapshot manifest lines.")
    tables: List[VersionTableSnapshot] = Field(default_factory=list, description="Frozen table snapshots.")


class VersionEvent(BaseModel):
    event_id: str = Field(description="Local event identifier in append order.")
    event_type: str = Field(description="Closed event type code.")
    case_reference: str = Field(description="Case the event belongs to.")
    folder_reference: Optional[str] = Field(default=None, description="Folder involved, or null.")
    version_reference: Optional[str] = Field(default=None, description="Version involved, or null.")
    source_entry_id: Optional[str] = Field(default=None, description="Source entry involved, or null.")
    at: str = Field(description="Instant the event was recorded.")
    actor: str = Field(default="data_steward", description="Operator this desk serves.")
    reason_code: Optional[str] = Field(default=None, description="Reason code supplied on the call, or null.")
    note: Optional[str] = Field(default=None, description="Supplied note, or null.")
    changed_fields: List[str] = Field(default_factory=list, description="Field names this event changed.")


class DataShelfState(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Desk clock, ISO 8601 with offset.")
    case_references: Dict[str, CaseReference] = Field(default_factory=dict, description="Mirrored brief facts by case reference.")
    delivery_folders: Dict[str, DeliveryFolder] = Field(default_factory=dict, description="Registered deliveries by folder reference.")
    source_entries: Dict[str, SourceEntry] = Field(default_factory=dict, description="Registered source entries by entry id.")
    table_inventories: Dict[str, TableInventory] = Field(default_factory=dict, description="Working table inventory by inventory id.")
    dataset_versions: Dict[str, DatasetVersion] = Field(default_factory=dict, description="Published versions by version reference.")
    version_events: Dict[str, VersionEvent] = Field(default_factory=dict, description="Append-only audit events by event id.")
    folder_seq: int = Field(default=0, ge=0, description="Last issued folder identifier counter.")
    entry_seq: int = Field(default=0, ge=0, description="Last issued source entry identifier counter.")
    version_seq: int = Field(default=0, ge=0, description="Last issued version identifier counter.")
    event_seq: int = Field(default=0, ge=0, description="Last issued event identifier counter.")


AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/case_references",
        "/delivery_folders",
        "/source_entries",
        "/table_inventories",
        "/dataset_versions",
        "/version_events",
    ],
    "collections": {
        "/case_references": {"key": "case_reference"},
        "/delivery_folders": {
            "key": "folder_reference",
            "counter": "/folder_seq",
            "counter_prefix": "dlf_",
            "counter_base": 16,
            "counter_offset": 0,
        },
        "/source_entries": {
            "key": "source_entry_id",
            "counter": "/entry_seq",
            "counter_prefix": "src_",
            "counter_base": 16,
            "counter_offset": 0,
        },
        "/table_inventories": {"key": "inventory_id"},
        "/dataset_versions": {
            "key": "version_reference",
            "counter": "/version_seq",
            "counter_prefix": "dsv_",
            "counter_base": 16,
            "counter_offset": 0,
        },
        "/version_events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "evt_",
            "counter_base": 16,
            "counter_offset": 0,
        },
    },
}


# ---------------------------------------------------------------------------
# validation helpers
# ---------------------------------------------------------------------------


def _is_str(value) -> bool:
    return isinstance(value, str)


def _is_bool(value) -> bool:
    return isinstance(value, bool)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_dict(value) -> bool:
    return isinstance(value, dict)


def _is_list(value) -> bool:
    return isinstance(value, list)


def _refuse(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"success": False, "error": {"code": code, "message": message, "field": field}}


def _parse_date(value) -> Optional[date]:
    if not _is_str(value):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _parse_instant(value) -> Optional[datetime]:
    if not _is_str(value) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _instant_key(value: str) -> float:
    parsed = _parse_instant(value)
    return parsed.timestamp() if parsed is not None else 0.0


def _valid_sha(value) -> bool:
    if not _is_str(value) or len(value) != 64:
        return False
    return all(char in "0123456789abcdef" for char in value)


def _check_page(limit, offset):
    if limit is None:
        page_limit = PAGE_LIMIT_DEFAULT
    elif not _is_int(limit) or limit < 1 or limit > PAGE_LIMIT_MAX:
        return None, None, _refuse("invalid_pagination", "limit must be an integer between 1 and 200.", "limit")
    else:
        page_limit = limit
    if offset is None:
        page_offset = 0
    elif not _is_int(offset) or offset < 0:
        return None, None, _refuse("invalid_pagination", "offset must be an integer 0 or greater.", "offset")
    else:
        page_offset = offset
    return page_limit, page_offset, None


def _paginate(items: List[dict], limit: int, offset: int):
    page = items[offset: offset + limit]
    return page, len(items), offset + limit < len(items)


def _folder_digest(entries: List[SourceEntry]) -> str:
    lines = sorted(
        "{0}|{1}|{2}".format(entry.relative_path, entry.sha256, entry.size_bytes)
        for entry in entries
        if entry.entry_kind == "file" and entry.status == "registered"
    )
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def _version_digest(tables: List[VersionTableSnapshot]) -> str:
    lines = sorted(
        "{0}|{1}|{2}|{3}".format(snap.table_name, snap.relative_path, snap.sha256, snap.row_count)
        for snap in tables
    )
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# serializers
# ---------------------------------------------------------------------------


def _column_payload(column: ColumnDefinition) -> dict:
    return {
        "position": column.position,
        "name": column.name,
        "data_type": column.data_type,
        "unit": column.unit,
        "missing_values": list(column.missing_values),
        "allowed_values": list(column.allowed_values) if column.allowed_values is not None else None,
        "case_code_set": column.case_code_set,
        "required": column.required,
        "description": column.description,
        "observed_value_count": column.observed_value_count,
        "observed_blank_count": column.observed_blank_count,
    }


def _case_payload(case: CaseReference) -> dict:
    return {
        "case_reference": case.case_reference,
        "client_name": case.client_name,
        "analysis_window_start": case.analysis_window_start,
        "analysis_window_end": case.analysis_window_end,
        "expected_terminals": list(case.expected_terminals),
        "expected_reason_codes": list(case.expected_reason_codes),
        "expected_tables": list(case.expected_tables),
        "deliverable_formats": list(case.deliverable_formats),
        "deliverable_due_at": case.deliverable_due_at,
        "revision": case.revision,
        "recorded_at": case.recorded_at,
        "updated_at": case.updated_at,
    }


def _folder_payload(folder: DeliveryFolder) -> dict:
    return {
        "folder_reference": folder.folder_reference,
        "case_reference": folder.case_reference,
        "source_folder_name": folder.source_folder_name,
        "storage_path": folder.storage_path,
        "received_at": folder.received_at,
        "registered_at": folder.registered_at,
        "delivery_method": folder.delivery_method,
        "entry_count": folder.entry_count,
        "file_count": folder.file_count,
        "total_bytes": folder.total_bytes,
        "folder_manifest_digest": folder.folder_manifest_digest,
        "status": folder.status,
        "withdrawal_reason_code": folder.withdrawal_reason_code,
        "withdrawal_note": folder.withdrawal_note,
        "withdrawn_at": folder.withdrawn_at,
    }


def _folder_summary(folder: DeliveryFolder) -> dict:
    return {
        "folder_manifest_digest": folder.folder_manifest_digest,
        "file_count": folder.file_count,
        "total_bytes": folder.total_bytes,
    }


def _entry_payload(entry: SourceEntry) -> dict:
    observed = None
    if entry.observed_values is not None:
        observed = {name: list(values) for name, values in entry.observed_values.items()}
    return {
        "source_entry_id": entry.source_entry_id,
        "folder_reference": entry.folder_reference,
        "relative_path": entry.relative_path,
        "entry_kind": entry.entry_kind,
        "file_name": entry.file_name,
        "media_type": entry.media_type,
        "format": entry.format,
        "size_bytes": entry.size_bytes,
        "sha256": entry.sha256,
        "data_row_count": entry.data_row_count,
        "has_header": entry.has_header,
        "delimiter": entry.delimiter,
        "encoding": entry.encoding,
        "role": entry.role,
        "status": entry.status,
        "received_at": entry.received_at,
        "registered_at": entry.registered_at,
        "replaces_entry_id": entry.replaces_entry_id,
        "void_reason_code": entry.void_reason_code,
        "void_note": entry.void_note,
        "observed_values": observed,
    }


def _inventory_payload(table: TableInventory) -> dict:
    return {
        "table_name": table.table_name,
        "source_entry_id": table.source_entry_id,
        "source_sha256": table.source_sha256,
        "table_kind": table.table_kind,
        "row_count": table.row_count,
        "column_count": table.column_count,
        "primary_key": list(table.primary_key),
        "note": table.note,
        "saved_at": table.saved_at,
        "columns": [_column_payload(column) for column in sorted(table.columns, key=lambda item: item.position)],
    }


def _snapshot_payload(snap: VersionTableSnapshot) -> dict:
    return {
        "table_name": snap.table_name,
        "table_kind": snap.table_kind,
        "source_entry_id": snap.source_entry_id,
        "relative_path": snap.relative_path,
        "sha256": snap.sha256,
        "row_count": snap.row_count,
        "column_count": snap.column_count,
        "primary_key": list(snap.primary_key),
        "note": snap.note,
        "columns": [_column_payload(column) for column in sorted(snap.columns, key=lambda item: item.position)],
    }


def _version_payload(version: DatasetVersion, input_status: str, include_tables: bool = True) -> dict:
    payload = {
        "version_reference": version.version_reference,
        "version_number": version.version_number,
        "case_reference": version.case_reference,
        "folder_reference": version.folder_reference,
        "status": version.status,
        "published_at": version.published_at,
        "published_by": version.published_by,
        "supersedes_version_reference": version.supersedes_version_reference,
        "superseded_by_version_reference": version.superseded_by_version_reference,
        "supersession_reason_code": version.supersession_reason_code,
        "superseded_at": version.superseded_at,
        "note": version.note,
        "withdrawal_reason_code": version.withdrawal_reason_code,
        "withdrawal_note": version.withdrawal_note,
        "withdrawn_at": version.withdrawn_at,
        "table_count": version.table_count,
        "total_row_count": version.total_row_count,
        "manifest_digest": version.manifest_digest,
        "input_status": input_status,
    }
    if include_tables:
        payload["tables"] = [_snapshot_payload(snap) for snap in version.tables]
    return payload


def _event_payload(event: VersionEvent) -> dict:
    return {
        "event_id": event.event_id,
        "event_type": event.event_type,
        "case_reference": event.case_reference,
        "folder_reference": event.folder_reference,
        "version_reference": event.version_reference,
        "source_entry_id": event.source_entry_id,
        "at": event.at,
        "actor": event.actor,
        "reason_code": event.reason_code,
        "note": event.note,
        "changed_fields": list(event.changed_fields),
    }


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class DataShelf:
    """The data steward's source-file and table registry at Bellwether Data Workshop."""

    def __init__(self, config: dict):
        self.config = DataShelfState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _alloc(self, state: "DataShelfState", prefix: str, seq_field: str, taken: Dict[str, object]) -> str:
        value = getattr(state, seq_field)
        while True:
            value += 1
            candidate = "{0}{1:010x}".format(prefix, value)
            if candidate not in taken:
                break
        setattr(state, seq_field, value)
        return candidate

    def _append_event(
        self,
        event_type: str,
        case_reference: str,
        folder_reference: Optional[str] = None,
        version_reference: Optional[str] = None,
        source_entry_id: Optional[str] = None,
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
        changed_fields: Optional[List[str]] = None,
    ) -> VersionEvent:
        event_id = self._alloc(self.config, "evt_", "event_seq", self.config.version_events)
        event = VersionEvent(
            event_id=event_id,
            event_type=event_type,
            case_reference=case_reference,
            folder_reference=folder_reference,
            version_reference=version_reference,
            source_entry_id=source_entry_id,
            at=self._now(),
            actor="data_steward",
            reason_code=reason_code,
            note=note,
            changed_fields=list(changed_fields or []),
        )
        self.config.version_events[event_id] = event
        return event

    def _case_current_version(self, case_reference: str) -> Optional[DatasetVersion]:
        for version in self.config.dataset_versions.values():
            if version.case_reference == case_reference and version.status == "published":
                return version
        return None

    def _versions_citing_entry(self, source_entry_id: str) -> List[DatasetVersion]:
        citing = [
            version
            for version in self.config.dataset_versions.values()
            if any(snap.source_entry_id == source_entry_id for snap in version.tables)
        ]
        citing.sort(key=lambda version: (version.version_number, version.version_reference))
        return citing

    def _input_status(self, version: DatasetVersion) -> str:
        for snap in version.tables:
            entry = self.config.source_entries.get(snap.source_entry_id)
            if entry is None or entry.status != "registered" or entry.sha256 != snap.sha256:
                return "stale_input"
        return "current"

    def _folder_entries(self, folder_reference: str) -> List[SourceEntry]:
        entries = [
            entry
            for entry in self.config.source_entries.values()
            if entry.folder_reference == folder_reference
        ]
        entries.sort(key=lambda entry: (entry.relative_path, entry.source_entry_id))
        return entries

    def _folder_inventory(self, folder_reference: str) -> List[TableInventory]:
        tables = [
            table
            for table in self.config.table_inventories.values()
            if table.folder_reference == folder_reference
        ]
        tables.sort(key=lambda table: table.table_name)
        return tables

    def _recompute_folder(self, folder_reference: str) -> DeliveryFolder:
        folder = self.config.delivery_folders[folder_reference]
        entries = self._folder_entries(folder_reference)
        registered_files = [
            entry for entry in entries if entry.entry_kind == "file" and entry.status == "registered"
        ]
        folder.entry_count = len(entries)
        folder.file_count = len(registered_files)
        folder.total_bytes = sum(entry.size_bytes or 0 for entry in registered_files)
        folder.folder_manifest_digest = _folder_digest(registered_files)
        return folder

    def _entries_at_path(self, folder_reference: str, relative_path: str) -> List[SourceEntry]:
        entries = [
            entry
            for entry in self.config.source_entries.values()
            if entry.folder_reference == folder_reference and entry.relative_path == relative_path
        ]
        entries.sort(key=lambda entry: entry.source_entry_id)
        return entries

    # === public tools ===

    @tool
    def get_reference_catalog(self) -> dict:
        """Reads every closed vocabulary and convention DataShelf accepts.

        Returns the column data-type catalog, unit codes with what each measures, the default
        missing-value convention, file roles, delivery methods, folder, entry, version and input
        statuses, the case code-set selectors, supersession, withdrawal and void reason codes, the
        checksum algorithm and hex form, identifier prefixes and list pagination limits.

        Returns:
            dict: The catalog with keys data_types, units, missing_values_default, file_roles,
            delivery_methods, folder_statuses, entry_statuses, version_statuses, input_statuses,
            case_code_sets, supersession_reason_codes, version_withdrawal_reason_codes,
            folder_withdrawal_reason_codes, void_reason_codes, checksum, identifier_prefixes and
            pagination.
        """
        return {
            "data_types": list(DATA_TYPES),
            "units": [dict(unit) for unit in UNITS],
            "missing_values_default": [""],
            "file_roles": list(FILE_ROLES),
            "delivery_methods": list(DELIVERY_METHODS),
            "folder_statuses": list(FOLDER_STATUSES),
            "entry_statuses": list(ENTRY_STATUSES),
            "version_statuses": list(VERSION_STATUSES),
            "input_statuses": list(INPUT_STATUSES),
            "case_code_sets": list(CASE_CODE_SETS),
            "supersession_reason_codes": list(SUPERSESSION_REASON_CODES),
            "version_withdrawal_reason_codes": list(VERSION_WITHDRAWAL_REASON_CODES),
            "folder_withdrawal_reason_codes": list(FOLDER_WITHDRAWAL_REASON_CODES),
            "void_reason_codes": list(VOID_REASON_CODES),
            "checksum": {
                "algorithm": "sha256",
                "hex": "lowercase, 64 characters, computed over file bytes",
                "not_accepted": "quoted MD5 ETag from object storage",
            },
            "identifier_prefixes": {
                "case_reference": "mirrored opaque string",
                "folder": "dlf_",
                "source_entry": "src_",
                "dataset_version": "dsv_",
                "event": "evt_",
            },
            "pagination": {
                "limit_default": PAGE_LIMIT_DEFAULT,
                "limit_max": PAGE_LIMIT_MAX,
                "offset_default": 0,
            },
        }

    @tool
    def record_case_reference(
        self,
        case_reference: str,
        client_name: str,
        analysis_window_start: str,
        analysis_window_end: str,
        expected_terminals: List[str],
        expected_reason_codes: List[str],
        expected_tables: List[str],
        deliverable_formats: List[str],
        deliverable_due_at: str,
    ) -> dict:
        """Mirrors the engagement brief facts under the case reference BriefDesk issued.

        Args:
            case_reference: Case reference exactly as issued by BriefDesk; DataShelf mirrors it
                and never reissues it. Must not already be mirrored.
            client_name: Client organization named on the brief, e.g. Halverson Freight.
            analysis_window_start: Inclusive first date of the analysis window, YYYY-MM-DD.
            analysis_window_end: Inclusive last date of the analysis window, YYYY-MM-DD.
            expected_terminals: Terminal codes in scope, e.g. ["DUL","SUP","CLQ"]; at least one.
            expected_reason_codes: Allowed reason codes, including "" for the client's blank rows.
            expected_tables: Table names the brief expects; at least one.
            deliverable_formats: Deliverable format codes, e.g. ["XLSX","PDF"].
            deliverable_due_at: ISO 8601 instant with offset the deliverable is due, e.g.
                2026-07-24T17:00:00-05:00; stored as a future attribute and never processed early.

        Returns:
            dict: The mirrored case facts with revision 1 and recorded_at/updated_at stamped from the
            desk clock; cite case_reference on every later registration.
        """
        if not _is_str(case_reference) or not case_reference.strip():
            return _refuse("invalid_case_reference", "case_reference must be a non-blank string.", "case_reference")
        if not _is_str(client_name) or not client_name.strip():
            return _refuse("invalid_client_name", "client_name must be a non-blank string.", "client_name")
        if case_reference in self.config.case_references:
            return _refuse(
                "duplicate_case_reference",
                "That case reference is already mirrored; correct the existing record instead.",
                "case_reference",
            )
        start = _parse_date(analysis_window_start)
        if start is None:
            return _refuse(
                "invalid_window",
                "analysis_window_start must be a calendar date written exactly as YYYY-MM-DD.",
                "analysis_window_start",
            )
        end = _parse_date(analysis_window_end)
        if end is None:
            return _refuse(
                "invalid_window",
                "analysis_window_end must be a calendar date written exactly as YYYY-MM-DD.",
                "analysis_window_end",
            )
        if start > end:
            return _refuse("invalid_window", "analysis_window_start must be on or before analysis_window_end.", "analysis_window_start")
        for field, value, need in (
            ("expected_terminals", expected_terminals, 1),
            ("expected_reason_codes", expected_reason_codes, 0),
            ("expected_tables", expected_tables, 1),
            ("deliverable_formats", deliverable_formats, 1),
        ):
            if not _is_list(value) or any(not _is_str(item) for item in value):
                return _refuse("invalid_expected_set", "{0} must be a list of strings.".format(field), field)
            if len(value) < need:
                return _refuse(
                    "invalid_expected_set",
                    "{0} must contain at least {1} item(s).".format(field, need),
                    field,
                )
        if len(set(expected_tables)) != len(expected_tables):
            return _refuse("invalid_expected_set", "expected_tables must not repeat a table name.", "expected_tables")
        if _parse_instant(deliverable_due_at) is None:
            return _refuse(
                "invalid_deliverable_due_at",
                "deliverable_due_at must be an ISO 8601 instant with an offset, e.g. 2026-07-24T17:00:00-05:00.",
                "deliverable_due_at",
            )
        now = self._now()
        case = CaseReference(
            case_reference=case_reference,
            client_name=client_name,
            analysis_window_start=analysis_window_start,
            analysis_window_end=analysis_window_end,
            expected_terminals=list(expected_terminals),
            expected_reason_codes=list(expected_reason_codes),
            expected_tables=list(expected_tables),
            deliverable_formats=list(deliverable_formats),
            deliverable_due_at=deliverable_due_at,
            recorded_at=now,
            updated_at=now,
            revision=1,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.case_references[case_reference] = case
        DataShelfState(**candidate.model_dump())
        self.config = candidate
        self._append_event(
            "case_reference_recorded",
            case_reference,
            changed_fields=[
                "client_name",
                "analysis_window_start",
                "analysis_window_end",
                "expected_terminals",
                "expected_reason_codes",
                "expected_tables",
                "deliverable_formats",
                "deliverable_due_at",
            ],
        )
        return _case_payload(case)

    @tool
    def correct_case_reference(
        self,
        case_reference: str,
        client_name: Optional[str] = None,
        analysis_window_start: Optional[str] = None,
        analysis_window_end: Optional[str] = None,
        expected_terminals: Optional[List[str]] = None,
        expected_reason_codes: Optional[List[str]] = None,
        expected_tables: Optional[List[str]] = None,
        deliverable_formats: Optional[List[str]] = None,
        deliverable_due_at: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Corrects a mistyped window, client, code set, table list, format or due instant on the mirror.

        Omitted fields keep their stored values. The revision increments and a
        case_reference_corrected audit event is appended. A published snapshot is never altered, so
        removing a code a published version already documents is accepted and reported in warnings.

        Args:
            case_reference: Mirrored case to correct.
            client_name: Replacement client name; omit to keep the stored value.
            analysis_window_start: Replacement inclusive start date, YYYY-MM-DD.
            analysis_window_end: Replacement inclusive end date, YYYY-MM-DD.
            expected_terminals: Replacement terminal code list; omit to keep the stored list.
            expected_reason_codes: Replacement reason code list, "" still meaning the blank rows.
            expected_tables: Replacement expected table name list.
            deliverable_formats: Replacement deliverable format list.
            deliverable_due_at: Replacement ISO 8601 due instant with offset.
            note: Why the mirror was corrected; stored on the audit event.

        Returns:
            dict: The corrected case facts with the new revision, updated_at and a warnings list naming
            any published version still documenting a removed code.
        """
        case = self.config.case_references.get(case_reference)
        if case is None:
            return _refuse(
                "unknown_case_reference",
                "No mirrored case reference {0!r} exists; record it first.".format(case_reference),
                "case_reference",
            )
        changed: List[str] = []
        if client_name is not None:
            if not _is_str(client_name) or not client_name.strip():
                return _refuse("invalid_client_name", "client_name must be a non-blank string.", "client_name")
            changed.append("client_name")
        new_start = case.analysis_window_start
        new_end = case.analysis_window_end
        if analysis_window_start is not None:
            if _parse_date(analysis_window_start) is None:
                return _refuse(
                    "invalid_window",
                    "analysis_window_start must be a calendar date written exactly as YYYY-MM-DD.",
                    "analysis_window_start",
                )
            new_start = analysis_window_start
            changed.append("analysis_window_start")
        if analysis_window_end is not None:
            if _parse_date(analysis_window_end) is None:
                return _refuse(
                    "invalid_window",
                    "analysis_window_end must be a calendar date written exactly as YYYY-MM-DD.",
                    "analysis_window_end",
                )
            new_end = analysis_window_end
            changed.append("analysis_window_end")
        if _parse_date(new_start) > _parse_date(new_end):
            return _refuse("invalid_window", "analysis_window_start must be on or before analysis_window_end.", "analysis_window_start")
        for field, value, need in (
            ("expected_terminals", expected_terminals, 1),
            ("expected_reason_codes", expected_reason_codes, 0),
            ("expected_tables", expected_tables, 1),
            ("deliverable_formats", deliverable_formats, 1),
        ):
            if value is None:
                continue
            if not _is_list(value) or any(not _is_str(item) for item in value):
                return _refuse("invalid_expected_set", "{0} must be a list of strings.".format(field), field)
            if len(value) < need:
                return _refuse(
                    "invalid_expected_set",
                    "{0} must contain at least {1} item(s).".format(field, need),
                    field,
                )
            changed.append(field)
        if expected_tables is not None and len(set(expected_tables)) != len(expected_tables):
            return _refuse("invalid_expected_set", "expected_tables must not repeat a table name.", "expected_tables")
        if deliverable_due_at is not None:
            if _parse_instant(deliverable_due_at) is None:
                return _refuse(
                    "invalid_deliverable_due_at",
                    "deliverable_due_at must be an ISO 8601 instant with an offset.",
                    "deliverable_due_at",
                )
            changed.append("deliverable_due_at")
        if not changed:
            return _refuse("no_changes", "Supply at least one field to correct.", None)

        warnings: List[str] = []
        removed_codes: List[str] = []
        if expected_terminals is not None:
            removed_codes.extend(code for code in case.expected_terminals if code not in expected_terminals)
        if expected_reason_codes is not None:
            removed_codes.extend(code for code in case.expected_reason_codes if code not in expected_reason_codes)
        if removed_codes:
            for version in self.config.dataset_versions.values():
                if version.case_reference != case_reference:
                    continue
                documented = []
                for snap in version.tables:
                    for column in snap.columns:
                        for value in column.allowed_values or []:
                            if value in removed_codes:
                                documented.append(value)
                if documented:
                    warnings.append(
                        "Code {0} removed from the mirror; version {1} still documents it and is unchanged.".format(
                            sorted(set(documented))[0], version.version_reference
                        )
                    )

        candidate = self.config.model_copy(deep=True)
        target = candidate.case_references[case_reference]
        if client_name is not None:
            target.client_name = client_name
        target.analysis_window_start = new_start
        target.analysis_window_end = new_end
        if expected_terminals is not None:
            target.expected_terminals = list(expected_terminals)
        if expected_reason_codes is not None:
            target.expected_reason_codes = list(expected_reason_codes)
        if expected_tables is not None:
            target.expected_tables = list(expected_tables)
        if deliverable_formats is not None:
            target.deliverable_formats = list(deliverable_formats)
        if deliverable_due_at is not None:
            target.deliverable_due_at = deliverable_due_at
        target.revision = case.revision + 1
        target.updated_at = self._now()
        DataShelfState(**candidate.model_dump())
        self.config = candidate
        self._append_event(
            "case_reference_corrected",
            case_reference,
            reason_code=None,
            note=note,
            changed_fields=changed,
        )
        payload = _case_payload(self.config.case_references[case_reference])
        payload["warnings"] = warnings
        return payload

    @tool
    def list_case_references(
        self,
        case_reference: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Lists the mirrored case references, newest first, or reads the one matching a filter.

        Args:
            case_reference: Optional exact case reference to read; omit to list every mirrored case.
            limit: Page size, 1-200; defaults to 50.
            offset: Number of records to skip; defaults to 0.

        Returns:
            dict: items with the full mirrored brief facts including expected code sets and the
            deliverable commitment, plus total, limit, offset and has_more. An unknown filter value
            returns an empty page.
        """
        page_limit, page_offset, error = _check_page(limit, offset)
        if error is not None:
            return error
        cases = sorted(
            self.config.case_references.values(),
            key=lambda item: (_instant_key(item.recorded_at), item.case_reference),
            reverse=True,
        )
        if case_reference is not None:
            cases = [item for item in cases if item.case_reference == case_reference]
        payloads = [_case_payload(item) for item in cases]
        page, total, has_more = _paginate(payloads, page_limit, page_offset)
        return {
            "items": page,
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
            "has_more": has_more,
        }

    @tool
    def register_delivery_folder(
        self,
        case_reference: str,
        source_folder_name: str,
        storage_path: str,
        received_at: str,
        delivery_method: str,
        entries: List[Dict[str, EntryValue]],
    ) -> dict:
        """Registers a delivered client export against a mirrored case with one checksummed line per path.

        Nothing is refused for a stray file: it is stored with the role the steward gave it and
        excluded from tables. The response immediately reports missing expected files, unexpected
        entries and observed terminal or reason values outside the mirrored brief code sets.

        Args:
            case_reference: Mirrored case the export belongs to; must exist in DataShelf.
            source_folder_name: Delivered folder name as it arrived, e.g. halverson_q2_2026.
            storage_path: Opaque workshop storage location of the folder, not a URL.
            received_at: ISO 8601 instant with offset when the export arrived, not later than the desk
                clock; applied to every file entry registered in this call.
            delivery_method: One of CLIENT_UPLOAD, CLIENT_EMAIL, SHARED_LINK, PHYSICAL_MEDIA.
            entries: Inventory lines, at least one. Each item: relative_path (POSIX, no leading slash),
                entry_kind ("folder" or "file"), media_type, format, size_bytes (0 or greater for a
                file), sha256 (64 lowercase hex for a file), data_row_count (0 or greater or null),
                has_header, delimiter, encoding, role (table_source, reference_master, readme,
                schema or unexpected; null for folders) and observed_values (column name to the list
                of distinct literal strings observed, "" recording a blank).

        Returns:
            dict: The folder record with folder_reference, counts and manifest digest, the registered
            entries, and checks naming expected_files_present, missing_expected_files,
            unexpected_files and code_values_outside_case_set.
        """
        case = self.config.case_references.get(case_reference) if _is_str(case_reference) else None
        if case is None:
            return _refuse(
                "unknown_case_reference",
                "No mirrored case reference {0!r} exists; record it first.".format(case_reference),
                "case_reference",
            )
        if not _is_str(source_folder_name) or not source_folder_name.strip():
            return _refuse("invalid_folder_name", "source_folder_name must be a non-blank string.", "source_folder_name")
        if not _is_str(storage_path) or not storage_path.strip():
            return _refuse("invalid_storage_path", "storage_path must be a non-blank string.", "storage_path")
        if not _is_str(delivery_method) or delivery_method not in DELIVERY_METHODS:
            return _refuse(
                "invalid_delivery_method",
                "delivery_method must be one of {0}.".format(", ".join(DELIVERY_METHODS)),
                "delivery_method",
            )
        arrival = _parse_instant(received_at)
        if arrival is None:
            return _refuse(
                "invalid_received_at",
                "received_at must be an ISO 8601 instant with an offset, e.g. 2026-07-20T08:12:00-05:00.",
                "received_at",
            )
        if arrival.timestamp() > _instant_key(self._now()):
            return _refuse("received_at_in_future", "received_at is later than the desk clock {0}.".format(self._now()), "received_at")
        if not _is_list(entries) or not entries:
            return _refuse("empty_manifest", "entries must be a non-empty list of inventory lines.", "entries")

        now = self._now()
        staged: List[Dict[str, EntryValue]] = []
        seen_paths: List[str] = []
        for index, raw in enumerate(entries):
            prefix = "entries[{0}]".format(index)
            if not _is_dict(raw):
                return _refuse("invalid_entry", "{0} must be an object.".format(prefix), prefix)
            path = raw.get("relative_path")
            if not _is_str(path) or not path.strip():
                return _refuse("invalid_entry", "{0}.relative_path must be a non-blank string.".format(prefix), prefix + ".relative_path")
            if path.startswith("/") or "//" in path or "\\" in path:
                return _refuse(
                    "invalid_entry",
                    "{0}.relative_path {1!r} must be a POSIX path with no leading slash.".format(prefix, path),
                    prefix + ".relative_path",
                )
            if path in seen_paths:
                return _refuse("duplicate_relative_path", "relative_path {0!r} appears twice in the manifest.".format(path), prefix + ".relative_path")
            seen_paths.append(path)
            kind = raw.get("entry_kind")
            if kind not in ("folder", "file"):
                return _refuse("invalid_entry", "{0}.entry_kind must be folder or file.".format(prefix), prefix + ".entry_kind")
            if kind == "folder":
                for field in ("media_type", "format", "size_bytes", "sha256", "data_row_count", "has_header", "delimiter", "encoding", "role", "observed_values"):
                    if raw.get(field) is not None:
                        return _refuse(
                            "invalid_entry",
                            "{0} is a folder entry, so {1} must be null.".format(prefix, field),
                            prefix + "." + field,
                        )
                staged.append(
                    {
                        "relative_path": path,
                        "entry_kind": "folder",
                        "file_name": None,
                        "media_type": None,
                        "format": None,
                        "size_bytes": None,
                        "sha256": None,
                        "data_row_count": None,
                        "has_header": None,
                        "delimiter": None,
                        "encoding": None,
                        "role": None,
                        "observed_values": None,
                    }
                )
                continue
            sha = raw.get("sha256")
            if not _valid_sha(sha):
                return _refuse(
                    "invalid_sha256",
                    "{0}.sha256 must be 64 lowercase hex characters of the SHA-256 over the file bytes.".format(prefix),
                    prefix + ".sha256",
                )
            size = raw.get("size_bytes")
            if not _is_int(size) or size < 0:
                return _refuse("invalid_size", "{0}.size_bytes must be an integer 0 or greater.".format(prefix), prefix + ".size_bytes")
            rows = raw.get("data_row_count")
            if rows is not None and (not _is_int(rows) or rows < 0):
                return _refuse(
                    "invalid_row_count",
                    "{0}.data_row_count must be an integer 0 or greater, or null when not observed.".format(prefix),
                    prefix + ".data_row_count",
                )
            role = raw.get("role")
            if not _is_str(role) or role not in FILE_ROLES:
                return _refuse(
                    "invalid_role",
                    "{0}.role must be one of {1}.".format(prefix, ", ".join(FILE_ROLES)),
                    prefix + ".role",
                )
            header = raw.get("has_header")
            if header is not None and not _is_bool(header):
                return _refuse("invalid_entry", "{0}.has_header must be true, false or null.".format(prefix), prefix + ".has_header")
            observed = raw.get("observed_values")
            if observed is not None:
                if not _is_dict(observed):
                    return _refuse(
                        "invalid_entry",
                        "{0}.observed_values must be an object of column name to string list, or null.".format(prefix),
                        prefix + ".observed_values",
                    )
                for column_name, values in observed.items():
                    if not _is_str(column_name) or not _is_list(values) or any(not _is_str(item) for item in values):
                        return _refuse(
                            "invalid_entry",
                            "{0}.observed_values[{1!r}] must be a list of strings.".format(prefix, column_name),
                            prefix + ".observed_values",
                        )
            for field in ("media_type", "format", "delimiter", "encoding"):
                value = raw.get(field)
                if value is not None and not _is_str(value):
                    return _refuse("invalid_entry", "{0}.{1} must be a string or null.".format(prefix, field), prefix + "." + field)
            staged.append(
                {
                    "relative_path": path,
                    "entry_kind": "file",
                    "file_name": path.split("/")[-1],
                    "media_type": raw.get("media_type"),
                    "format": raw.get("format"),
                    "size_bytes": size,
                    "sha256": sha,
                    "data_row_count": rows,
                    "has_header": header,
                    "delimiter": raw.get("delimiter"),
                    "encoding": raw.get("encoding"),
                    "role": role,
                    "observed_values": {name: list(values) for name, values in observed.items()} if observed is not None else None,
                }
            )

        candidate = self.config.model_copy(deep=True)
        folder_reference = self._alloc(candidate, "dlf_", "folder_seq", candidate.delivery_folders)
        folder = DeliveryFolder(
            folder_reference=folder_reference,
            case_reference=case_reference,
            source_folder_name=source_folder_name,
            storage_path=storage_path,
            received_at=received_at,
            registered_at=now,
            delivery_method=delivery_method,
            status="registered",
        )
        candidate.delivery_folders[folder_reference] = folder
        created: List[SourceEntry] = []
        for line in staged:
            entry_id = self._alloc(candidate, "src_", "entry_seq", candidate.source_entries)
            entry = SourceEntry(
                source_entry_id=entry_id,
                folder_reference=folder_reference,
                relative_path=str(line["relative_path"]),
                entry_kind=str(line["entry_kind"]),
                file_name=line["file_name"],
                media_type=line["media_type"],
                format=line["format"],
                size_bytes=line["size_bytes"],
                sha256=line["sha256"],
                data_row_count=line["data_row_count"],
                has_header=line["has_header"],
                delimiter=line["delimiter"],
                encoding=line["encoding"],
                role=line["role"],
                status="registered",
                received_at=received_at,
                registered_at=now,
                observed_values=line["observed_values"],
            )
            candidate.source_entries[entry_id] = entry
            created.append(entry)
        self.config = candidate
        folder = self._recompute_folder(folder_reference)
        DataShelfState(**self.config.model_dump())
        self._append_event("folder_registered", case_reference, folder_reference=folder_reference)

        file_paths = [entry.relative_path for entry in created if entry.entry_kind == "file"]
        file_names = [entry.file_name for entry in created if entry.entry_kind == "file"]
        present = [name for name in case.expected_tables if name + ".csv" in file_names]
        missing = [name for name in case.expected_tables if name + ".csv" not in file_names]
        unexpected = [entry.relative_path for entry in created if entry.role == "unexpected"]
        outside: List[Dict[str, str]] = []
        for entry in created:
            if entry.observed_values is None:
                continue
            for column_name, allowed in (
                ("terminal_code", case.expected_terminals),
                ("reason_code", case.expected_reason_codes),
            ):
                for value in entry.observed_values.get(column_name, []):
                    if value not in allowed:
                        outside.append(
                            {
                                "source_entry_id": entry.source_entry_id,
                                "relative_path": entry.relative_path,
                                "column": column_name,
                                "value": value,
                            }
                        )
        payload = _folder_payload(folder)
        payload["entries"] = [_entry_payload(entry) for entry in created]
        payload["checks"] = {
            "expected_files_present": present,
            "missing_expected_files": missing,
            "unexpected_files": unexpected,
            "code_values_outside_case_set": outside,
        }
        return payload

    @tool
    def list_delivery_folders(
        self,
        case_reference: Optional[str] = None,
        status: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Lists registered delivery folders newest first, with each folder's current dataset version.

        Args:
            case_reference: Optional exact case reference to filter by.
            status: Optional filter: registered or withdrawn.
            limit: Page size, 1-200; defaults to 50.
            offset: Number of records to skip; defaults to 0.

        Returns:
            dict: items carrying the folder facts plus current_version_reference, the case's published
            version published from that folder (null when none), and total, limit, offset, has_more.
            An unknown case filter returns an empty page.
        """
        page_limit, page_offset, error = _check_page(limit, offset)
        if error is not None:
            return error
        if status is not None and status not in FOLDER_STATUSES:
            return _refuse(
                "invalid_status",
                "status must be one of {0}.".format(", ".join(FOLDER_STATUSES)),
                "status",
            )
        folders = sorted(
            self.config.delivery_folders.values(),
            key=lambda item: (_instant_key(item.registered_at), item.folder_reference),
            reverse=True,
        )
        if case_reference is not None:
            folders = [item for item in folders if item.case_reference == case_reference]
        if status is not None:
            folders = [item for item in folders if item.status == status]
        payloads: List[dict] = []
        for folder in folders:
            payload = _folder_payload(folder)
            current = self._case_current_version(folder.case_reference)
            payload["current_version_reference"] = (
                current.version_reference if current is not None and current.folder_reference == folder.folder_reference else None
            )
            payloads.append(payload)
        page, total, has_more = _paginate(payloads, page_limit, page_offset)
        return {"items": page, "total": total, "limit": page_limit, "offset": page_offset, "has_more": has_more}

    @tool
    def list_source_entries(
        self,
        folder_reference: str,
        include_history: Optional[bool] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Reads the registered inventory lines of one folder, ordered by relative path.

        Args:
            folder_reference: Delivery folder whose entries to read.
            include_history: Also return replaced and voided entries; defaults to false.
            limit: Page size, 1-200; defaults to 50.
            offset: Number of records to skip; defaults to 0.

        Returns:
            dict: items carrying each entry's path, role, checksum, observed values and replacement or
            void history, plus total, limit, offset and has_more. Entries are never deleted.
        """
        page_limit, page_offset, error = _check_page(limit, offset)
        if error is not None:
            return error
        folder = self.config.delivery_folders.get(folder_reference) if _is_str(folder_reference) else None
        if folder is None:
            return _refuse(
                "unknown_folder",
                "No delivery folder {0!r} exists.".format(folder_reference),
                "folder_reference",
            )
        entries = self._folder_entries(folder_reference)
        if not include_history:
            entries = [entry for entry in entries if entry.status == "registered"]
        payloads = [_entry_payload(entry) for entry in entries]
        page, total, has_more = _paginate(payloads, page_limit, page_offset)
        return {"items": page, "total": total, "limit": page_limit, "offset": page_offset, "has_more": has_more}

    @tool
    def correct_source_file(
        self,
        folder_reference: str,
        source_entry_id: str,
        relative_path: Optional[str] = None,
        media_type: Optional[str] = None,
        format: Optional[str] = None,
        size_bytes: Optional[int] = None,
        sha256: Optional[str] = None,
        data_row_count: Optional[int] = None,
        has_header: Optional[bool] = None,
        delimiter: Optional[str] = None,
        encoding: Optional[str] = None,
        role: Optional[str] = None,
        received_at: Optional[str] = None,
        observed_values: Optional[Dict[str, List[str]]] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Fixes a registered file's facts before any published version cites it.

        Omitted fields keep their stored values. Once a version cites the entry the call is refused
        with file_cited_by_published_version; replace the file and publish a corrected version instead.

        Args:
            folder_reference: Delivery folder holding the entry.
            source_entry_id: Registered file entry to correct, from list_source_entries.
            relative_path: Corrected POSIX path within the folder.
            media_type: Corrected media type, e.g. text/csv.
            format: Corrected format code, e.g. csv.
            size_bytes: Corrected file size in bytes, 0 or greater.
            sha256: Corrected SHA-256, 64 lowercase hex characters.
            data_row_count: Corrected observed data row count, header excluded.
            has_header: Corrected header flag.
            delimiter: Corrected field delimiter.
            encoding: Corrected text encoding, e.g. utf-8.
            role: Corrected role: table_source, reference_master, readme, schema or unexpected.
            received_at: Corrected arrival instant with offset, not later than the desk clock.
            observed_values: Corrected map of column name to distinct literal strings; replaces the
                stored map.
            note: Why the entry was corrected; stored on the audit event.

        Returns:
            dict: The corrected entry with changed_fields and the recomputed folder digest, file_count
            and total_bytes.
        """
        folder = self.config.delivery_folders.get(folder_reference) if _is_str(folder_reference) else None
        if folder is None:
            return _refuse("unknown_folder", "No delivery folder {0!r} exists.".format(folder_reference), "folder_reference")
        entry = self.config.source_entries.get(source_entry_id) if _is_str(source_entry_id) else None
        if entry is None or entry.folder_reference != folder_reference:
            return _refuse("unknown_entry", "No source entry {0!r} exists in folder {1!r}.".format(source_entry_id, folder_reference), "source_entry_id")
        if entry.entry_kind != "file" or entry.status != "registered":
            return _refuse(
                "entry_not_registered",
                "Entry {0} is a {1} {2}; only registered files can be corrected.".format(source_entry_id, entry.status, entry.entry_kind),
                "source_entry_id",
            )
        citing = self._versions_citing_entry(source_entry_id)
        if citing:
            return _refuse(
                "file_cited_by_published_version",
                "Entry {0} is cited by version {1}; replace the file and publish a corrected version instead.".format(
                    source_entry_id, citing[0].version_reference
                ),
                "source_entry_id",
            )
        changes: Dict[str, EntryValue] = {}
        if relative_path is not None:
            if not _is_str(relative_path) or not relative_path.strip():
                return _refuse("invalid_entry", "relative_path must be a non-blank string.", "relative_path")
            if relative_path.startswith("/") or "//" in relative_path or "\\" in relative_path:
                return _refuse("invalid_entry", "relative_path must be a POSIX path with no leading slash.", "relative_path")
            for other in self._folder_entries(folder_reference):
                if other.source_entry_id == source_entry_id:
                    continue
                if other.relative_path == relative_path and other.status == "registered":
                    return _refuse(
                        "duplicate_relative_path",
                        "relative_path {0!r} is already used by live entry {1}.".format(relative_path, other.source_entry_id),
                        "relative_path",
                    )
            changes["relative_path"] = relative_path
            changes["file_name"] = relative_path.split("/")[-1]
        if sha256 is not None:
            if not _valid_sha(sha256):
                return _refuse("invalid_sha256", "sha256 must be 64 lowercase hex characters.", "sha256")
            for other in self._folder_entries(folder_reference):
                if other.source_entry_id == source_entry_id or other.status != "registered":
                    continue
                if other.sha256 == sha256:
                    return _refuse(
                        "duplicate_checksum",
                        "sha256 is already held by registered entry {0} in this folder.".format(other.source_entry_id),
                        "sha256",
                    )
            changes["sha256"] = sha256
        if size_bytes is not None:
            if not _is_int(size_bytes) or size_bytes < 0:
                return _refuse("invalid_size", "size_bytes must be an integer 0 or greater.", "size_bytes")
            changes["size_bytes"] = size_bytes
        if data_row_count is not None:
            if not _is_int(data_row_count) or data_row_count < 0:
                return _refuse("invalid_row_count", "data_row_count must be an integer 0 or greater.", "data_row_count")
            changes["data_row_count"] = data_row_count
        if has_header is not None:
            if not _is_bool(has_header):
                return _refuse("invalid_entry", "has_header must be true or false.", "has_header")
            changes["has_header"] = has_header
        if role is not None:
            if role not in FILE_ROLES:
                return _refuse("invalid_role", "role must be one of {0}.".format(", ".join(FILE_ROLES)), "role")
            changes["role"] = role
        for field, value in (("media_type", media_type), ("format", format), ("delimiter", delimiter), ("encoding", encoding)):
            if value is not None:
                if not _is_str(value):
                    return _refuse("invalid_entry", "{0} must be a string.".format(field), field)
                changes[field] = value
        if received_at is not None:
            arrival = _parse_instant(received_at)
            if arrival is None:
                return _refuse("invalid_received_at", "received_at must be an ISO 8601 instant with an offset.", "received_at")
            if arrival.timestamp() > _instant_key(self._now()):
                return _refuse("received_at_in_future", "received_at is later than the desk clock {0}.".format(self._now()), "received_at")
            changes["received_at"] = received_at
        if observed_values is not None:
            if not _is_dict(observed_values):
                return _refuse("invalid_entry", "observed_values must be an object of column name to string list.", "observed_values")
            for column_name, values in observed_values.items():
                if not _is_str(column_name) or not _is_list(values) or any(not _is_str(item) for item in values):
                    return _refuse(
                        "invalid_entry",
                        "observed_values[{0!r}] must be a list of strings.".format(column_name),
                        "observed_values",
                    )
            changes["observed_values"] = {name: list(values) for name, values in observed_values.items()}
        if not changes:
            return _refuse("no_changes", "Supply at least one field to correct.", None)

        candidate = self.config.model_copy(deep=True)
        target = candidate.source_entries[source_entry_id]
        for field, value in changes.items():
            setattr(target, field, value)
        DataShelfState(**candidate.model_dump())
        self.config = candidate
        folder = self._recompute_folder(folder_reference)
        self._append_event(
            "file_corrected",
            folder.case_reference,
            folder_reference=folder_reference,
            source_entry_id=source_entry_id,
            note=note,
            changed_fields=sorted(changes.keys()),
        )
        payload = _entry_payload(self.config.source_entries[source_entry_id])
        payload["changed_fields"] = sorted(changes.keys())
        payload["folder"] = _folder_summary(folder)
        return payload

    @tool
    def replace_source_file(
        self,
        folder_reference: str,
        relative_path: str,
        sha256: str,
        size_bytes: int,
        received_at: str,
        reason_code: str,
        data_row_count: Optional[int] = None,
        media_type: Optional[str] = None,
        format: Optional[str] = None,
        has_header: Optional[bool] = None,
        delimiter: Optional[str] = None,
        encoding: Optional[str] = None,
        role: Optional[str] = None,
        observed_values: Optional[Dict[str, List[str]]] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Records a corrected input arriving in the same delivered folder, retiring the previous file.

        The previous entry becomes replaced evidence and a new registered entry with the new checksum
        and arrival instant takes its place at the same path, so a superseding version can be
        published. A path whose latest entry is already voided or replaced can be registered fresh the
        same way: the new entry cites that row, and a voided row keeps its reason and note. Any version
        citing the previous entry keeps its frozen snapshot and now reads input_status stale_input;
        those version references are listed in the response.

        Args:
            folder_reference: Delivery folder containing the delivered file.
            relative_path: Path of the file being corrected, e.g. shipments.csv.
            sha256: SHA-256 of the corrected file bytes, 64 lowercase hex characters; must differ from
                the current entry's.
            size_bytes: Size of the corrected file in bytes, 0 or greater.
            received_at: ISO 8601 instant with offset when the corrected file arrived; not later than
                the desk clock and not earlier than the replaced file's arrival.
            reason_code: Why the file was replaced: CLIENT_CORRECTION, STEWARD_CORRECTION,
                WRONG_FILE_SUPPLIED, RE_EXPORT or UNREADABLE_FILE.
            data_row_count: Observed data rows in the corrected file, header excluded.
            media_type: Media type; inherits the previous entry's value when omitted.
            format: Format code; inherits the previous entry's value when omitted.
            has_header: Header flag; inherits the previous entry's value when omitted.
            delimiter: Field delimiter; inherits the previous entry's value when omitted.
            encoding: Text encoding; inherits the previous entry's value when omitted.
            role: table_source, reference_master, readme, schema or unexpected; inherits the previous
                entry's role when omitted.
            observed_values: Map of column name to distinct literal strings in the corrected file, ""
                recording a blank. Omitted means no observation is recorded, and publication then
                skips the observed-value comparison for those columns.
            note: What the correction changes, e.g. Superior shipments recoded from DUL to SUP; stored
                on the audit event.

        Returns:
            dict: replaced_entry, the new source_entry, the reason_code, affected_version_references
            and the recomputed folder digest, file_count and total_bytes.
        """
        folder = self.config.delivery_folders.get(folder_reference) if _is_str(folder_reference) else None
        if folder is None:
            return _refuse("unknown_folder", "No delivery folder {0!r} exists.".format(folder_reference), "folder_reference")
        if folder.status != "registered":
            return _refuse(
                "folder_withdrawn",
                "Folder {0} is withdrawn; a replaced file cannot be registered in it.".format(folder_reference),
                "folder_reference",
            )
        if not _is_str(relative_path) or not relative_path.strip():
            return _refuse("invalid_entry", "relative_path must be a non-blank string.", "relative_path")
        history = self._entries_at_path(folder_reference, relative_path)
        if not history:
            return _refuse(
                "unknown_entry",
                "Folder {0} has no entry at {1!r}; register the path first.".format(folder_reference, relative_path),
                "relative_path",
            )
        current = None
        for entry in history:
            if entry.status == "registered":
                current = entry
        restoring = current is None
        if restoring:
            prior = max(history, key=lambda item: (_instant_key(item.registered_at), item.source_entry_id))
            if prior.entry_kind != "file":
                return _refuse(
                    "entry_not_registered",
                    "The latest entry at {0!r} is a {1} {2}; only a file path can be registered fresh.".format(
                        relative_path, prior.status, prior.entry_kind
                    ),
                    "relative_path",
                )
            current = prior
        if not _valid_sha(sha256):
            return _refuse("invalid_sha256", "sha256 must be 64 lowercase hex characters.", "sha256")
        if not restoring and sha256 == current.sha256:
            return _refuse("no_change", "The supplied sha256 equals the current entry's checksum.", "sha256")
        if not _is_int(size_bytes) or size_bytes < 0:
            return _refuse("invalid_size", "size_bytes must be an integer 0 or greater.", "size_bytes")
        if data_row_count is not None and (not _is_int(data_row_count) or data_row_count < 0):
            return _refuse("invalid_row_count", "data_row_count must be an integer 0 or greater.", "data_row_count")
        if not _is_str(reason_code) or reason_code not in REPLACEMENT_REASON_CODES:
            return _refuse(
                "invalid_reason_code",
                "reason_code must be one of {0}.".format(", ".join(REPLACEMENT_REASON_CODES)),
                "reason_code",
            )
        if role is not None and role not in FILE_ROLES:
            return _refuse("invalid_role", "role must be one of {0}.".format(", ".join(FILE_ROLES)), "role")
        if has_header is not None and not _is_bool(has_header):
            return _refuse("invalid_entry", "has_header must be true or false.", "has_header")
        for field, value in (("media_type", media_type), ("format", format), ("delimiter", delimiter), ("encoding", encoding)):
            if value is not None and not _is_str(value):
                return _refuse("invalid_entry", "{0} must be a string.".format(field), field)
        arrival = _parse_instant(received_at)
        if arrival is None:
            return _refuse("invalid_received_at", "received_at must be an ISO 8601 instant with an offset.", "received_at")
        if arrival.timestamp() > _instant_key(self._now()):
            return _refuse("received_at_in_future", "received_at is later than the desk clock {0}.".format(self._now()), "received_at")
        if arrival.timestamp() < _instant_key(current.received_at):
            return _refuse(
                "received_before_previous",
                "received_at {0} is earlier than the replaced file's arrival {1}.".format(received_at, current.received_at),
                "received_at",
            )
        for other in self._folder_entries(folder_reference):
            if other.status == "registered" and other.sha256 == sha256:
                return _refuse(
                    "duplicate_checksum",
                    "sha256 is already held by registered entry {0} in this folder.".format(other.source_entry_id),
                    "sha256",
                )
        if observed_values is not None:
            if not _is_dict(observed_values):
                return _refuse("invalid_entry", "observed_values must be an object of column name to string list.", "observed_values")
            for column_name, values in observed_values.items():
                if not _is_str(column_name) or not _is_list(values) or any(not _is_str(item) for item in values):
                    return _refuse(
                        "invalid_entry",
                        "observed_values[{0!r}] must be a list of strings.".format(column_name),
                        "observed_values",
                    )
        citing = self._versions_citing_entry(current.source_entry_id)
        now = self._now()
        candidate = self.config.model_copy(deep=True)
        previous = candidate.source_entries[current.source_entry_id]
        if previous.status == "registered":
            previous.status = "replaced"
        new_id = self._alloc(candidate, "src_", "entry_seq", candidate.source_entries)
        replacement = SourceEntry(
            source_entry_id=new_id,
            folder_reference=folder_reference,
            relative_path=relative_path,
            entry_kind="file",
            file_name=relative_path.split("/")[-1],
            media_type=media_type if media_type is not None else current.media_type,
            format=format if format is not None else current.format,
            size_bytes=size_bytes,
            sha256=sha256,
            data_row_count=data_row_count if data_row_count is not None else current.data_row_count,
            has_header=has_header if has_header is not None else current.has_header,
            delimiter=delimiter if delimiter is not None else current.delimiter,
            encoding=encoding if encoding is not None else current.encoding,
            role=role if role is not None else current.role,
            status="registered",
            received_at=received_at,
            registered_at=now,
            replaces_entry_id=current.source_entry_id,
            observed_values={name: list(values) for name, values in observed_values.items()} if observed_values is not None else None,
        )
        candidate.source_entries[new_id] = replacement
        DataShelfState(**candidate.model_dump())
        self.config = candidate
        folder = self._recompute_folder(folder_reference)
        self._append_event(
            "file_replaced",
            folder.case_reference,
            folder_reference=folder_reference,
            source_entry_id=new_id,
            reason_code=reason_code,
            note=note,
            changed_fields=["status", "sha256", "size_bytes", "received_at", "replaces_entry_id"],
        )
        stored_previous = self.config.source_entries[current.source_entry_id]
        return {
            "replaced_entry": {
                "source_entry_id": stored_previous.source_entry_id,
                "relative_path": stored_previous.relative_path,
                "status": stored_previous.status,
                "sha256": stored_previous.sha256,
            },
            "source_entry": _entry_payload(replacement),
            "reason_code": reason_code,
            "affected_version_references": [version.version_reference for version in citing],
            "folder": _folder_summary(folder),
        }

    @tool
    def void_source_file(
        self,
        folder_reference: str,
        source_entry_id: str,
        reason_code: str,
        note: str,
    ) -> dict:
        """Retires a stray or wrongly registered file while keeping its record readable.

        The entry becomes voided with the reason and note, the folder's counts and manifest digest are
        recomputed, and any version that cited it keeps its frozen facts but reads input_status
        stale_input. Voided entries stay readable through list_source_entries with include_history.

        Args:
            folder_reference: Delivery folder holding the entry.
            source_entry_id: Registered entry to retire, from list_source_entries.
            reason_code: STRAY_FILE, REGISTERED_IN_ERROR, UNREADABLE_FILE, WRONG_CHECKSUM or
                SUPERSEDED_BY_REPLACEMENT.
            note: Why the file is retired; stays readable on the record.

        Returns:
            dict: The voided entry with void_reason_code, void_note, voided_at,
            affected_version_references and the recomputed folder digest, file_count and total_bytes.
        """
        folder = self.config.delivery_folders.get(folder_reference) if _is_str(folder_reference) else None
        if folder is None:
            return _refuse("unknown_folder", "No delivery folder {0!r} exists.".format(folder_reference), "folder_reference")
        entry = self.config.source_entries.get(source_entry_id) if _is_str(source_entry_id) else None
        if entry is None or entry.folder_reference != folder_reference:
            return _refuse(
                "unknown_entry",
                "No source entry {0!r} exists in folder {1!r}.".format(source_entry_id, folder_reference),
                "source_entry_id",
            )
        if entry.status != "registered":
            return _refuse(
                "entry_not_registered",
                "Entry {0} is already {1}.".format(source_entry_id, entry.status),
                "source_entry_id",
            )
        if not _is_str(reason_code) or reason_code not in VOID_REASON_CODES:
            return _refuse(
                "invalid_reason_code",
                "reason_code must be one of {0}.".format(", ".join(VOID_REASON_CODES)),
                "reason_code",
            )
        if not _is_str(note) or not note.strip():
            return _refuse("invalid_note", "note must be a non-blank string stating why the file is retired.", "note")
        citing = self._versions_citing_entry(source_entry_id)
        now = self._now()
        candidate = self.config.model_copy(deep=True)
        target = candidate.source_entries[source_entry_id]
        target.status = "voided"
        target.void_reason_code = reason_code
        target.void_note = note
        target.voided_at = now
        DataShelfState(**candidate.model_dump())
        self.config = candidate
        folder = self._recompute_folder(folder_reference)
        self._append_event(
            "file_voided",
            folder.case_reference,
            folder_reference=folder_reference,
            source_entry_id=source_entry_id,
            reason_code=reason_code,
            note=note,
            changed_fields=["status", "void_reason_code", "void_note", "voided_at"],
        )
        return {
            "source_entry_id": entry.source_entry_id,
            "folder_reference": folder_reference,
            "relative_path": entry.relative_path,
            "entry_kind": entry.entry_kind,
            "role": entry.role,
            "status": "voided",
            "void_reason_code": reason_code,
            "void_note": note,
            "voided_at": now,
            "affected_version_references": [version.version_reference for version in citing],
            "folder": _folder_summary(folder),
        }

    @tool
    def verify_source_checksum(
        self,
        folder_reference: Optional[str] = None,
        relative_path: Optional[str] = None,
        version_reference: Optional[str] = None,
        table_name: Optional[str] = None,
    ) -> dict:
        """Confirms the recorded SHA-256 and live status of the evidence behind a table.

        Supply exactly one selector: folder_reference with relative_path, or version_reference with
        table_name. This is a read; it never computes a hash from bytes and never serves file content.

        Args:
            folder_reference: Delivery folder for path mode.
            relative_path: Path inside the folder for path mode, e.g. shipments.csv.
            version_reference: Dataset version for table mode.
            table_name: Table name inside that version, e.g. shipments.

        Returns:
            dict: The recorded sha256 with algorithm and hex form, the entry_status, the
            replaced_by_entry_id when one exists, citing_version_references,
            current_version_reference and whether the newest citing version is current.
        """
        path_mode = folder_reference is not None or relative_path is not None
        table_mode = version_reference is not None or table_name is not None
        if path_mode == table_mode or (path_mode and (folder_reference is None or relative_path is None)) or (
            table_mode and (version_reference is None or table_name is None)
        ):
            return _refuse(
                "invalid_selector",
                "Supply either folder_reference with relative_path, or version_reference with table_name.",
                None,
            )
        if path_mode:
            folder = self.config.delivery_folders.get(folder_reference)
            if folder is None:
                return _refuse("unknown_folder", "No delivery folder {0!r} exists.".format(folder_reference), "folder_reference")
            history = self._entries_at_path(folder_reference, relative_path)
            if not history:
                return _refuse(
                    "unknown_entry",
                    "Folder {0} has no entry at {1!r}.".format(folder_reference, relative_path),
                    "relative_path",
                )
            target = history[0]
            for entry in history:
                if entry.status == "registered":
                    target = entry
            citing = self._versions_citing_entry(target.source_entry_id)
            replacement = None
            for entry in history:
                if entry.replaces_entry_id == target.source_entry_id:
                    replacement = entry.source_entry_id
            current = self._case_current_version(folder.case_reference)
            return {
                "mode": "path",
                "folder_reference": folder_reference,
                "relative_path": relative_path,
                "source_entry_id": target.source_entry_id,
                "algorithm": "sha256",
                "sha256": target.sha256,
                "hex": "lowercase, 64 characters",
                "entry_status": target.status,
                "replaced_by_entry_id": replacement,
                "void_reason_code": target.void_reason_code,
                "citing_version_references": [version.version_reference for version in citing],
                "current_version_reference": current.version_reference if current is not None else None,
                "cites_current_version": bool(citing) and current is not None and citing[-1].version_reference == current.version_reference,
            }
        version = self.config.dataset_versions.get(version_reference)
        if version is None:
            return _refuse("unknown_version", "No dataset version {0!r} exists.".format(version_reference), "version_reference")
        snap = None
        for candidate_snap in version.tables:
            if candidate_snap.table_name == table_name:
                snap = candidate_snap
        if snap is None:
            return _refuse(
                "unknown_table",
                "Version {0} has no table {1!r}.".format(version_reference, table_name),
                "table_name",
            )
        entry = self.config.source_entries.get(snap.source_entry_id)
        history = self._entries_at_path(version.folder_reference, snap.relative_path)
        replacement = None
        for other in history:
            if other.replaces_entry_id == snap.source_entry_id:
                replacement = other.source_entry_id
        current = self._case_current_version(version.case_reference)
        return {
            "mode": "version",
            "version_reference": version.version_reference,
            "table_name": snap.table_name,
            "source_entry_id": snap.source_entry_id,
            "relative_path": snap.relative_path,
            "algorithm": "sha256",
            "sha256": snap.sha256,
            "hex": "lowercase, 64 characters",
            "entry_status": entry.status if entry is not None else "missing",
            "replaced_by_entry_id": replacement,
            "void_reason_code": entry.void_reason_code if entry is not None else None,
            "citing_version_references": [item.version_reference for item in self._versions_citing_entry(snap.source_entry_id)],
            "current_version_reference": current.version_reference if current is not None else None,
            "cites_current_version": current is not None and current.version_reference == version.version_reference,
        }

    def _next_inventory_id(self, candidate: DataShelfState) -> str:
        highest = 0
        for existing in candidate.table_inventories:
            if existing.startswith("inv_"):
                suffix = existing[4:]
                if len(suffix) == 10 and all(char in "0123456789abcdef" for char in suffix):
                    highest = max(highest, int(suffix, 16))
        return "inv_{0:010x}".format(highest + 1)

    @tool
    def save_table_inventory(
        self,
        folder_reference: str,
        tables: List[Dict[str, TableValue]],
        note: Optional[str] = None,
    ) -> dict:
        """Records the steward's working table and column documentation for a delivered folder.

        The supplied array is the folder's complete working inventory and replaces what was stored; an
        empty array discards the draft. Nothing saved here is visible to QueryBench until
        publish_dataset_version runs.

        Args:
            folder_reference: Delivery folder whose working inventory is being saved.
            tables: Complete working inventory. Each item: table_name, source_entry_id (a registered
                entry in this folder), table_kind (event_table, master_table or lookup_table),
                row_count (0 or greater), primary_key (list of column names, may be empty), note, and
                columns (at least one). Each column: name, data_type from the catalog, unit (required
                for integer and number), missing_values (defaults to [""]), allowed_values, case_code_set
                (terminals or reason_codes), required, description, observed_value_count,
                observed_blank_count.
            note: Why the inventory was saved or corrected; stored on the audit event.

        Returns:
            dict: The saved working inventory with derived source_sha256, ordered columns and saved_at,
            plus table_count and total_row_count, so the steward can confirm what will be frozen.
        """
        folder = self.config.delivery_folders.get(folder_reference) if _is_str(folder_reference) else None
        if folder is None:
            return _refuse("unknown_folder", "No delivery folder {0!r} exists.".format(folder_reference), "folder_reference")
        if folder.status != "registered":
            return _refuse(
                "folder_withdrawn",
                "Folder {0} is withdrawn; no table may be sourced from it.".format(folder_reference),
                "folder_reference",
            )
        if not _is_list(tables):
            return _refuse("invalid_tables", "tables must be a list of table objects; an empty list discards the draft.", "tables")
        now = self._now()
        staged: List[TableInventory] = []
        seen_names: List[str] = []
        for index, raw in enumerate(tables):
            prefix = "tables[{0}]".format(index)
            if not _is_dict(raw):
                return _refuse("invalid_tables", "{0} must be an object.".format(prefix), prefix)
            table_name = raw.get("table_name")
            if not _is_str(table_name) or not table_name.strip():
                return _refuse("invalid_tables", "{0}.table_name must be a non-blank string.".format(prefix), prefix + ".table_name")
            if table_name in seen_names:
                return _refuse("duplicate_table_name", "Table {0!r} appears twice in the inventory.".format(table_name), prefix + ".table_name")
            seen_names.append(table_name)
            entry_id = raw.get("source_entry_id")
            entry = self.config.source_entries.get(entry_id) if _is_str(entry_id) else None
            if entry is None or entry.folder_reference != folder_reference or entry.status != "registered" or entry.entry_kind != "file":
                return _refuse(
                    "table_source_file_not_registered",
                    "Table {0} cites source_entry_id {1!r}, which is not a registered file in folder {2!r}.".format(
                        table_name, entry_id, folder_reference
                    ),
                    prefix + ".source_entry_id",
                )
            kind = raw.get("table_kind")
            if kind not in TABLE_KINDS:
                return _refuse(
                    "invalid_table_kind",
                    "Table {0}: table_kind must be one of {1}.".format(table_name, ", ".join(TABLE_KINDS)),
                    prefix + ".table_kind",
                )
            row_count = raw.get("row_count")
            if not _is_int(row_count) or row_count < 0:
                return _refuse(
                    "invalid_row_count",
                    "Table {0}: row_count must be an integer 0 or greater.".format(table_name),
                    prefix + ".row_count",
                )
            raw_columns = raw.get("columns")
            if not _is_list(raw_columns) or not raw_columns:
                return _refuse(
                    "column_without_type",
                    "Table {0} needs at least one documented column.".format(table_name),
                    prefix + ".columns",
                )
            columns: List[ColumnDefinition] = []
            seen_columns: List[str] = []
            for col_index, raw_column in enumerate(raw_columns):
                col_prefix = "{0}.columns[{1}]".format(prefix, col_index)
                if not _is_dict(raw_column):
                    return _refuse("invalid_columns", "{0} must be an object.".format(col_prefix), col_prefix)
                name = raw_column.get("name")
                if not _is_str(name) or not name.strip():
                    return _refuse("invalid_columns", "{0}.name must be a non-blank string.".format(col_prefix), col_prefix + ".name")
                if name in seen_columns:
                    return _refuse(
                        "duplicate_column_name",
                        "Table {0} documents column {1!r} twice.".format(table_name, name),
                        col_prefix + ".name",
                    )
                seen_columns.append(name)
                data_type = raw_column.get("data_type")
                if data_type is None or data_type == "":
                    return _refuse(
                        "column_without_type",
                        "Column {0} of table {1} needs a data_type.".format(name, table_name),
                        col_prefix + ".data_type",
                    )
                if not _is_str(data_type) or data_type not in DATA_TYPES:
                    return _refuse(
                        "unknown_type",
                        "Column {0} of table {1}: data_type {2!r} is not in the catalog {3}.".format(
                            name, table_name, data_type, ", ".join(DATA_TYPES)
                        ),
                        col_prefix + ".data_type",
                    )
                unit = raw_column.get("unit")
                if unit is not None and (not _is_str(unit) or unit not in UNIT_CODES):
                    return _refuse(
                        "unknown_unit",
                        "Column {0} of table {1}: unit {2!r} is not in the catalog {3}.".format(
                            name, table_name, unit, ", ".join(UNIT_CODES)
                        ),
                        col_prefix + ".unit",
                    )
                if data_type in NUMERIC_DATA_TYPES and unit is None:
                    return _refuse(
                        "numeric_column_without_unit",
                        "Column {0} has numeric type {1} and needs a unit from the catalog.".format(name, data_type),
                        col_prefix + ".unit",
                    )
                missing_values = raw_column.get("missing_values")
                if missing_values is None:
                    missing_values = [""]
                if not _is_list(missing_values) or any(not _is_str(item) for item in missing_values):
                    return _refuse(
                        "invalid_columns",
                        "Column {0} of table {1}: missing_values must be a list of strings.".format(name, table_name),
                        col_prefix + ".missing_values",
                    )
                allowed_values = raw_column.get("allowed_values")
                if allowed_values is not None:
                    if not _is_list(allowed_values) or any(not _is_str(item) for item in allowed_values):
                        return _refuse(
                            "invalid_columns",
                            "Column {0} of table {1}: allowed_values must be a list of strings or null.".format(name, table_name),
                            col_prefix + ".allowed_values",
                        )
                code_set = raw_column.get("case_code_set")
                if code_set is not None and code_set not in CASE_CODE_SETS:
                    return _refuse(
                        "invalid_columns",
                        "Column {0} of table {1}: case_code_set must be terminals, reason_codes or null.".format(name, table_name),
                        col_prefix + ".case_code_set",
                    )
                required = raw_column.get("required")
                if required is None:
                    required = False
                if not _is_bool(required):
                    return _refuse(
                        "invalid_columns",
                        "Column {0} of table {1}: required must be true or false.".format(name, table_name),
                        col_prefix + ".required",
                    )
                description = raw_column.get("description")
                if description is not None and not _is_str(description):
                    return _refuse(
                        "invalid_columns",
                        "Column {0} of table {1}: description must be a string or null.".format(name, table_name),
                        col_prefix + ".description",
                    )
                observed_count = raw_column.get("observed_value_count")
                if observed_count is not None and (not _is_int(observed_count) or observed_count < 0):
                    return _refuse(
                        "invalid_columns",
                        "Column {0} of table {1}: observed_value_count must be an integer 0 or greater, or null.".format(name, table_name),
                        col_prefix + ".observed_value_count",
                    )
                blank_count = raw_column.get("observed_blank_count")
                if blank_count is not None and (not _is_int(blank_count) or blank_count < 0):
                    return _refuse(
                        "invalid_columns",
                        "Column {0} of table {1}: observed_blank_count must be an integer 0 or greater, or null.".format(name, table_name),
                        col_prefix + ".observed_blank_count",
                    )
                columns.append(
                    ColumnDefinition(
                        position=col_index + 1,
                        name=name,
                        data_type=data_type,
                        unit=unit,
                        missing_values=list(missing_values),
                        allowed_values=list(allowed_values) if allowed_values is not None else None,
                        case_code_set=code_set,
                        required=required,
                        description=description,
                        observed_value_count=observed_count,
                        observed_blank_count=blank_count,
                    )
                )
            primary_key = raw.get("primary_key")
            if primary_key is None:
                primary_key = []
            if not _is_list(primary_key) or any(not _is_str(item) for item in primary_key):
                return _refuse(
                    "invalid_primary_key",
                    "Table {0}: primary_key must be a list of column names.".format(table_name),
                    prefix + ".primary_key",
                )
            for key in primary_key:
                if key not in seen_columns:
                    return _refuse(
                        "invalid_primary_key",
                        "Table {0}: primary_key names {1!r}, which is not a documented column; use one of {2}.".format(
                            table_name, key, ", ".join(seen_columns)
                        ),
                        prefix + ".primary_key",
                    )
            table_note = raw.get("note")
            if table_note is not None and not _is_str(table_note):
                return _refuse("invalid_tables", "Table {0}: note must be a string or null.".format(table_name), prefix + ".note")
            staged.append(
                TableInventory(
                    inventory_id="pending",
                    folder_reference=folder_reference,
                    table_name=table_name,
                    source_entry_id=str(entry_id),
                    source_sha256=str(entry.sha256),
                    table_kind=kind,
                    row_count=row_count,
                    column_count=len(columns),
                    primary_key=list(primary_key),
                    note=table_note,
                    saved_at=now,
                    columns=columns,
                )
            )

        candidate = self.config.model_copy(deep=True)
        reusable: Dict[str, str] = {}
        for inventory_id, existing in candidate.table_inventories.items():
            if existing.folder_reference == folder_reference:
                reusable[existing.table_name] = inventory_id
        for inventory_id in list(candidate.table_inventories.keys()):
            if candidate.table_inventories[inventory_id].folder_reference == folder_reference:
                del candidate.table_inventories[inventory_id]
        created: List[TableInventory] = []
        for table in staged:
            inventory_id = reusable.get(table.table_name)
            if inventory_id is None or inventory_id in candidate.table_inventories:
                inventory_id = self._next_inventory_id(candidate)
            table.inventory_id = inventory_id
            candidate.table_inventories[inventory_id] = table
            created.append(table)
        DataShelfState(**candidate.model_dump())
        self.config = candidate
        self._append_event(
            "inventory_saved",
            folder.case_reference,
            folder_reference=folder_reference,
            note=note,
            changed_fields=["tables"],
        )
        created.sort(key=lambda item: item.table_name)
        return {
            "folder_reference": folder_reference,
            "case_reference": folder.case_reference,
            "saved_at": now,
            "table_count": len(created),
            "total_row_count": sum(table.row_count for table in created),
            "tables": [_inventory_payload(table) for table in created],
        }

    @tool
    def get_table_inventory(self, folder_reference: str) -> dict:
        """Reads back the working inventory for one folder before it is frozen into a version.

        Args:
            folder_reference: Delivery folder whose working inventory to read.

        Returns:
            dict: The working tables with derived source_sha256 and ordered columns, saved_at,
            table_count, total_row_count and the folder's current_version_reference. An unsaved
            folder returns an empty tables array rather than a refusal.
        """
        folder = self.config.delivery_folders.get(folder_reference) if _is_str(folder_reference) else None
        if folder is None:
            return _refuse("unknown_folder", "No delivery folder {0!r} exists.".format(folder_reference), "folder_reference")
        tables = self._folder_inventory(folder_reference)
        current = self._case_current_version(folder.case_reference)
        saved_at = None
        if tables:
            saved_at = max(tables, key=lambda item: _instant_key(item.saved_at)).saved_at
        return {
            "folder_reference": folder_reference,
            "case_reference": folder.case_reference,
            "saved_at": saved_at,
            "table_count": len(tables),
            "total_row_count": sum(table.row_count for table in tables),
            "current_version_reference": current.version_reference if current is not None else None,
            "tables": [_inventory_payload(table) for table in tables],
        }

    @tool
    def publish_dataset_version(
        self,
        folder_reference: str,
        supersedes_version_reference: Optional[str] = None,
        supersession_reason_code: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Freezes the folder's working inventory into the next numbered, immutable dataset version.

        The complete resulting record is validated before anything is allocated. When the case already
        has a published version the call must name it in supersedes_version_reference with a
        supersession_reason_code; the predecessor then becomes superseded and stays readable.

        Args:
            folder_reference: Delivery folder whose working inventory is frozen into the new version.
            supersedes_version_reference: The case's current published version this one replaces; omit
                only when the case has no published version.
            supersession_reason_code: Required with a supersedes reference: CLIENT_CORRECTION,
                STEWARD_CORRECTION, SCHEMA_CORRECTION, WRONG_FILE_SUPPLIED or SCOPE_CHANGE.
            note: What changed in this version, e.g. shipments.csv replaced after Superior rows were
                recoded; stored on the version and readable by downstream desks.

        Returns:
            dict: The frozen version with version_reference, version_number, status, publication
            instant, supersession links, counts, manifest_digest, input_status and its tables with the
            ordered column manifest QueryBench pins.
        """
        folder = self.config.delivery_folders.get(folder_reference) if _is_str(folder_reference) else None
        if folder is None:
            return _refuse("unknown_folder", "No delivery folder {0!r} exists.".format(folder_reference), "folder_reference")
        if folder.status != "registered":
            return _refuse(
                "folder_withdrawn",
                "Folder {0} is withdrawn; no version may be published from it.".format(folder_reference),
                "folder_reference",
            )
        case = self.config.case_references[folder.case_reference]
        working = self._folder_inventory(folder_reference)
        if not working:
            return _refuse(
                "no_tables_inventoried",
                "Folder {0} has no saved table inventory; save the tables and columns first.".format(folder_reference),
                "folder_reference",
            )
        snapshots: List[VersionTableSnapshot] = []
        for table in working:
            entry = self.config.source_entries.get(table.source_entry_id)
            if entry is None or entry.folder_reference != folder_reference or entry.status != "registered":
                return _refuse(
                    "table_source_file_not_registered",
                    "Table {0} cites source entry {1!r}, which is no longer a registered file in this folder; re-inventory it against the current file.".format(
                        table.table_name, table.source_entry_id
                    ),
                    "tables[{0}].source_entry_id".format(table.table_name),
                )
            if table.source_sha256 != entry.sha256:
                return _refuse(
                    "file_checksum_mismatch",
                    "Table {0} records source_sha256 {1} but the registered file {2} now holds {3}; re-save the inventory against the current file.".format(
                        table.table_name, table.source_sha256, entry.relative_path, entry.sha256
                    ),
                    "tables[{0}].source_sha256".format(table.table_name),
                )
            if entry.data_row_count is not None and table.row_count != entry.data_row_count:
                return _refuse(
                    "file_checksum_mismatch",
                    "Table {0} records row_count {1} but the registered file {2} observed {3} data rows; correct the inventory row count.".format(
                        table.table_name, table.row_count, entry.relative_path, entry.data_row_count
                    ),
                    "tables[{0}].row_count".format(table.table_name),
                )
            seen_columns: List[str] = []
            for column in table.columns:
                if column.name in seen_columns:
                    return _refuse(
                        "duplicate_column_name",
                        "Table {0} documents column {1!r} twice; column names are unique per table.".format(table.table_name, column.name),
                        "tables[{0}].columns".format(table.table_name),
                    )
                seen_columns.append(column.name)
                if column.data_type not in DATA_TYPES:
                    return _refuse(
                        "column_without_type",
                        "Column {0} of table {1} has no catalog data type; use one of {2}.".format(
                            column.name, table.table_name, ", ".join(DATA_TYPES)
                        ),
                        "tables[{0}].columns".format(table.table_name),
                    )
                if column.data_type in NUMERIC_DATA_TYPES and column.unit is None:
                    return _refuse(
                        "numeric_column_without_unit",
                        "Column {0} of table {1} has numeric type {2} and needs a unit from the catalog.".format(
                            column.name, table.table_name, column.data_type
                        ),
                        "tables[{0}].columns".format(table.table_name),
                    )
                if column.unit is not None and column.unit not in UNIT_CODES:
                    return _refuse(
                        "unknown_unit",
                        "Column {0} of table {1} declares unit {2!r}, which is not in the catalog {3}.".format(
                            column.name, table.table_name, column.unit, ", ".join(UNIT_CODES)
                        ),
                        "tables[{0}].columns".format(table.table_name),
                    )
                declared_set = None
                if column.case_code_set == "terminals":
                    declared_set = case.expected_terminals
                elif column.case_code_set == "reason_codes":
                    declared_set = case.expected_reason_codes
                if declared_set is not None and column.allowed_values is not None:
                    for value in column.allowed_values:
                        if value not in declared_set:
                            return _refuse(
                                "code_outside_case_set",
                                "Column {0} of table {1} declares allowed value {2!r}, which is outside the case's {3} set {4}.".format(
                                    column.name, table.table_name, value, column.case_code_set, declared_set
                                ),
                                "tables[{0}].columns".format(table.table_name),
                            )
                if entry.observed_values is None:
                    continue
                observed = entry.observed_values.get(column.name)
                if observed is None:
                    continue
                declared_allowed = column.allowed_values if column.allowed_values is not None else []
                for value in observed:
                    if value in column.missing_values or value in declared_allowed:
                        continue
                    return _refuse(
                        "undeclared_observed_value",
                        "Column {0} of table {1}: value {2!r} was observed in {3} but is in neither allowed_values nor missing_values; document it.".format(
                            column.name, table.table_name, value, entry.relative_path
                        ),
                        "tables[{0}].columns".format(table.table_name),
                    )
                if declared_set is not None:
                    for value in observed:
                        if value in column.missing_values:
                            continue
                        if value not in declared_set:
                            return _refuse(
                                "code_outside_case_set",
                                "Column {0} of table {1}: value {2!r} was observed in {3} but sits outside the case's {4} set {5}.".format(
                                    column.name, table.table_name, value, entry.relative_path, column.case_code_set, declared_set
                                ),
                                "tables[{0}].columns".format(table.table_name),
                            )
            snapshots.append(
                VersionTableSnapshot(
                    table_name=table.table_name,
                    table_kind=table.table_kind,
                    source_entry_id=table.source_entry_id,
                    relative_path=entry.relative_path,
                    sha256=entry.sha256,
                    row_count=table.row_count,
                    column_count=len(table.columns),
                    primary_key=list(table.primary_key),
                    note=table.note,
                    columns=[column.model_copy(deep=True) for column in table.columns],
                )
            )
        inventoried_names = [snap.table_name for snap in snapshots]
        for expected in case.expected_tables:
            if expected not in inventoried_names:
                return _refuse(
                    "expected_table_missing",
                    "The case expects table {0} but the working inventory has no entry for it.".format(expected),
                    "folder_reference",
                )

        current = self._case_current_version(case.case_reference)
        predecessor: Optional[DatasetVersion] = None
        if current is not None:
            if supersedes_version_reference is None:
                return _refuse(
                    "current_version_not_superseded",
                    "Case {0} already has published version {1}; name it in supersedes_version_reference with a reason code.".format(
                        case.case_reference, current.version_reference
                    ),
                    "supersedes_version_reference",
                )
            named = self.config.dataset_versions.get(supersedes_version_reference)
            if named is None or named.case_reference != case.case_reference:
                return _refuse(
                    "case_mismatch",
                    "Version {0!r} does not belong to case {1!r}.".format(supersedes_version_reference, case.case_reference),
                    "supersedes_version_reference",
                )
            if named.status == "withdrawn":
                return _refuse(
                    "supersedes_not_current",
                    "Version {0} is withdrawn and can never be a supersession target.".format(named.version_reference),
                    "supersedes_version_reference",
                )
            if named.version_reference != current.version_reference:
                return _refuse(
                    "supersedes_not_current",
                    "Version {0} is not case {1}'s current published version ({2}).".format(
                        named.version_reference, case.case_reference, current.version_reference
                    ),
                    "supersedes_version_reference",
                )
            if supersession_reason_code is None or supersession_reason_code not in SUPERSESSION_REASON_CODES:
                return _refuse(
                    "invalid_supersession_reason",
                    "A supersession needs a reason code from {0}.".format(", ".join(SUPERSESSION_REASON_CODES)),
                    "supersession_reason_code",
                )
            predecessor = named
        elif supersedes_version_reference is not None:
            named = self.config.dataset_versions.get(supersedes_version_reference)
            if named is None or named.case_reference != case.case_reference:
                return _refuse(
                    "case_mismatch",
                    "Version {0!r} does not belong to case {1!r}.".format(supersedes_version_reference, case.case_reference),
                    "supersedes_version_reference",
                )
            return _refuse(
                "supersedes_not_current",
                "Case {0} has no published version, so {1} cannot be superseded; omit the supersedes reference.".format(
                    case.case_reference, named.version_reference
                ),
                "supersedes_version_reference",
            )

        now = self._now()
        next_number = 0
        for version in self.config.dataset_versions.values():
            if version.case_reference == case.case_reference:
                next_number = max(next_number, version.version_number)
        next_number += 1
        snapshots.sort(key=lambda snap: snap.table_name)
        candidate = self.config.model_copy(deep=True)
        version_reference = self._alloc(candidate, "dsv_", "version_seq", candidate.dataset_versions)
        version = DatasetVersion(
            version_reference=version_reference,
            version_number=next_number,
            case_reference=case.case_reference,
            folder_reference=folder_reference,
            status="published",
            published_at=now,
            published_by="data_steward",
            supersedes_version_reference=predecessor.version_reference if predecessor is not None else None,
            note=note,
            table_count=len(snapshots),
            total_row_count=sum(snap.row_count for snap in snapshots),
            manifest_digest=_version_digest(snapshots),
            tables=[snap.model_copy(deep=True) for snap in snapshots],
        )
        candidate.dataset_versions[version_reference] = version
        if predecessor is not None:
            prior = candidate.dataset_versions[predecessor.version_reference]
            prior.status = "superseded"
            prior.superseded_by_version_reference = version_reference
            prior.supersession_reason_code = supersession_reason_code
            prior.superseded_at = now
        DataShelfState(**candidate.model_dump())
        self.config = candidate
        self._append_event(
            "version_published",
            case.case_reference,
            folder_reference=folder_reference,
            version_reference=version_reference,
            reason_code=supersession_reason_code,
            note=note,
            changed_fields=["status", "version_number", "tables", "manifest_digest"],
        )
        if predecessor is not None:
            self._append_event(
                "version_superseded",
                case.case_reference,
                folder_reference=predecessor.folder_reference,
                version_reference=predecessor.version_reference,
                reason_code=supersession_reason_code,
                note=note,
                changed_fields=["status", "superseded_by_version_reference", "supersession_reason_code"],
            )
        stored = self.config.dataset_versions[version_reference]
        return _version_payload(stored, self._input_status(stored))

    @tool
    def get_dataset_version(self, version_reference: str) -> dict:
        """Serves the citable version read QueryBench performs, with its frozen column manifest.

        Published, superseded and withdrawn versions all stay readable; input_status is computed at
        read time and is never stored.

        Args:
            version_reference: Dataset version to read, e.g. dsv_3f9a1c2b07, from
                publish_dataset_version or list_dataset_versions.

        Returns:
            dict: The version's case, number, status, publication instant, supersession pointers and
            reason, input_status, counts, manifest_digest and per-table path, sha256, row count and
            ordered column manifest with type, unit, missing values, allowed values and key columns.
        """
        version = self.config.dataset_versions.get(version_reference) if _is_str(version_reference) else None
        if version is None:
            return _refuse(
                "unknown_version",
                "No dataset version {0!r} exists.".format(version_reference),
                "version_reference",
            )
        return _version_payload(version, self._input_status(version))

    @tool
    def list_dataset_versions(
        self,
        case_reference: Optional[str] = None,
        folder_reference: Optional[str] = None,
        status: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Lists dataset versions newest first so an operator can see what replaced what.

        Args:
            case_reference: Optional exact case reference to filter by.
            folder_reference: Optional delivery folder to filter by.
            status: Optional filter: published, superseded or withdrawn.
            limit: Page size, 1-200; defaults to 50.
            offset: Number of records to skip; defaults to 0.

        Returns:
            dict: items with version number, status, row totals, predecessor and successor links and
            computed input_status, plus current_version_reference, total, limit, offset and has_more.
            Unknown filter values return an empty page.
        """
        page_limit, page_offset, error = _check_page(limit, offset)
        if error is not None:
            return error
        if status is not None and status not in VERSION_STATUSES:
            return _refuse(
                "invalid_status",
                "status must be one of {0}.".format(", ".join(VERSION_STATUSES)),
                "status",
            )
        versions = sorted(
            self.config.dataset_versions.values(),
            key=lambda item: (item.case_reference, item.version_number, item.version_reference),
            reverse=True,
        )
        if case_reference is not None:
            versions = [item for item in versions if item.case_reference == case_reference]
        if folder_reference is not None:
            versions = [item for item in versions if item.folder_reference == folder_reference]
        if status is not None:
            versions = [item for item in versions if item.status == status]
        payloads: List[dict] = []
        for version in versions:
            payload = _version_payload(version, self._input_status(version), include_tables=False)
            payloads.append(payload)
        current = self._case_current_version(case_reference) if case_reference is not None else None
        page, total, has_more = _paginate(payloads, page_limit, page_offset)
        return {
            "items": page,
            "current_version_reference": current.version_reference if current is not None else None,
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
            "has_more": has_more,
        }

    @tool
    def withdraw_dataset_version(self, version_reference: str, reason_code: str, note: str) -> dict:
        """Retires a published version that must never be cited, without naming a replacement.

        The version stays readable for audit and its frozen tables never change; afterwards the case
        has no published version, so a later publication may omit the supersedes reference.

        Args:
            version_reference: Published version to withdraw, from list_dataset_versions.
            reason_code: PUBLISHED_IN_ERROR, WRONG_FOLDER, CHECKSUM_MISMATCH or UNREADABLE_FILE.
            note: Why the version must never be cited; stays readable on the record.

        Returns:
            dict: The withdrawn version with withdrawal_reason_code, withdrawal_note, withdrawn_at,
            counts and computed input_status.
        """
        version = self.config.dataset_versions.get(version_reference) if _is_str(version_reference) else None
        if version is None:
            return _refuse("unknown_version", "No dataset version {0!r} exists.".format(version_reference), "version_reference")
        if version.status != "published":
            return _refuse(
                "version_not_published",
                "Version {0} is {1}; withdraw the current published version instead.".format(version_reference, version.status),
                "version_reference",
            )
        if not _is_str(reason_code) or reason_code not in VERSION_WITHDRAWAL_REASON_CODES:
            return _refuse(
                "invalid_reason_code",
                "reason_code must be one of {0}.".format(", ".join(VERSION_WITHDRAWAL_REASON_CODES)),
                "reason_code",
            )
        if not _is_str(note) or not note.strip():
            return _refuse("invalid_note", "note must be a non-blank string stating why the version must never be cited.", "note")
        now = self._now()
        candidate = self.config.model_copy(deep=True)
        target = candidate.dataset_versions[version_reference]
        target.status = "withdrawn"
        target.withdrawal_reason_code = reason_code
        target.withdrawal_note = note
        target.withdrawn_at = now
        DataShelfState(**candidate.model_dump())
        self.config = candidate
        self._append_event(
            "version_withdrawn",
            version.case_reference,
            folder_reference=version.folder_reference,
            version_reference=version_reference,
            reason_code=reason_code,
            note=note,
            changed_fields=["status", "withdrawal_reason_code", "withdrawal_note", "withdrawn_at"],
        )
        stored = self.config.dataset_versions[version_reference]
        return _version_payload(stored, self._input_status(stored), include_tables=False)

    @tool
    def withdraw_delivery_folder(self, folder_reference: str, reason_code: str, note: str) -> dict:
        """Closes a folder registered against the wrong case, client or duplicate before any version exists.

        Every entry stays readable and no entry may source a new table. Once a version from the folder
        is still published the call is refused with published_version_exists; withdraw that version
        first. Versions already superseded or withdrawn do not block closing the folder.

        Args:
            folder_reference: Delivery folder to close, from list_delivery_folders.
            reason_code: WRONG_CASE, WRONG_CLIENT, DUPLICATE_DELIVERY or STRAY_FOLDER.
            note: Why the folder is closed; stays readable on the record.

        Returns:
            dict: The withdrawn folder with withdrawal_reason_code, withdrawal_note, withdrawn_at,
            counts, total_bytes and published_version_references.
        """
        folder = self.config.delivery_folders.get(folder_reference) if _is_str(folder_reference) else None
        if folder is None:
            return _refuse("unknown_folder", "No delivery folder {0!r} exists.".format(folder_reference), "folder_reference")
        if folder.status == "withdrawn":
            return _refuse(
                "folder_already_withdrawn",
                "Folder {0} is already withdrawn.".format(folder_reference),
                "folder_reference",
            )
        if not _is_str(reason_code) or reason_code not in FOLDER_WITHDRAWAL_REASON_CODES:
            return _refuse(
                "invalid_reason_code",
                "reason_code must be one of {0}.".format(", ".join(FOLDER_WITHDRAWAL_REASON_CODES)),
                "reason_code",
            )
        if not _is_str(note) or not note.strip():
            return _refuse("invalid_note", "note must be a non-blank string stating why the folder is closed.", "note")
        citing = [
            version
            for version in self.config.dataset_versions.values()
            if version.folder_reference == folder_reference and version.status == "published"
        ]
        if citing:
            citing.sort(key=lambda item: (item.version_number, item.version_reference))
            return _refuse(
                "published_version_exists",
                "Folder {0} has published version {1}; withdraw that version first.".format(folder_reference, citing[0].version_reference),
                "folder_reference",
            )
        now = self._now()
        candidate = self.config.model_copy(deep=True)
        target = candidate.delivery_folders[folder_reference]
        target.status = "withdrawn"
        target.withdrawal_reason_code = reason_code
        target.withdrawal_note = note
        target.withdrawn_at = now
        DataShelfState(**candidate.model_dump())
        self.config = candidate
        self._append_event(
            "folder_withdrawn",
            folder.case_reference,
            folder_reference=folder_reference,
            reason_code=reason_code,
            note=note,
            changed_fields=["status", "withdrawal_reason_code", "withdrawal_note", "withdrawn_at"],
        )
        stored = self.config.delivery_folders[folder_reference]
        payload = _folder_payload(stored)
        payload["published_version_references"] = []
        return payload

    @tool
    def list_version_events(
        self,
        case_reference: Optional[str] = None,
        folder_reference: Optional[str] = None,
        version_reference: Optional[str] = None,
        event_type: Optional[str] = None,
        at_or_after: Optional[str] = None,
        at_before: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Lists the append-only audit of what the steward registered, corrected and published.

        Events are returned newest first and are never edited or deleted. Unknown filter values return
        an empty page rather than a refusal.

        Args:
            case_reference: Optional exact case reference filter.
            folder_reference: Optional delivery folder filter.
            version_reference: Optional dataset version filter.
            event_type: Optional event type, e.g. folder_registered, file_replaced, inventory_saved,
                version_published, version_superseded or version_withdrawn.
            at_or_after: Optional ISO 8601 instant with offset; events stamped at or after it are
                returned.
            at_before: Optional ISO 8601 instant with offset; events stamped before it are returned.
            limit: Page size, 1-200; defaults to 50.
            offset: Number of records to skip; defaults to 0.

        Returns:
            dict: items with event_id, event_type, case, folder, version, source entry, at, actor,
            reason_code, note and changed_fields, plus total, limit, offset and has_more.
        """
        page_limit, page_offset, error = _check_page(limit, offset)
        if error is not None:
            return error
        if event_type is not None and event_type not in EVENT_TYPES:
            return _refuse(
                "invalid_event_type",
                "event_type must be one of {0}.".format(", ".join(EVENT_TYPES)),
                "event_type",
            )
        lower = None
        if at_or_after is not None:
            parsed = _parse_instant(at_or_after)
            if parsed is None:
                return _refuse("invalid_instant", "at_or_after must be an ISO 8601 instant with an offset.", "at_or_after")
            lower = parsed.timestamp()
        upper = None
        if at_before is not None:
            parsed = _parse_instant(at_before)
            if parsed is None:
                return _refuse("invalid_instant", "at_before must be an ISO 8601 instant with an offset.", "at_before")
            upper = parsed.timestamp()
        events = list(self.config.version_events.values())
        if case_reference is not None:
            events = [event for event in events if event.case_reference == case_reference]
        if folder_reference is not None:
            events = [event for event in events if event.folder_reference == folder_reference]
        if version_reference is not None:
            events = [event for event in events if event.version_reference == version_reference]
        if event_type is not None:
            events = [event for event in events if event.event_type == event_type]
        if lower is not None:
            events = [event for event in events if _instant_key(event.at) >= lower]
        if upper is not None:
            events = [event for event in events if _instant_key(event.at) < upper]
        events.sort(key=lambda event: (_instant_key(event.at), event.event_id), reverse=True)
        payloads = [_event_payload(event) for event in events]
        page, total, has_more = _paginate(payloads, page_limit, page_offset)
        return {"items": page, "total": total, "limit": page_limit, "offset": page_offset, "has_more": has_more}


# ---------------------------------------------------------------------------
# authoring validation
# ---------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Checks domain invariants that Seed or Advance could break."""
    if not isinstance(after, dict):
        raise ValueError("state must be a JSON object")
    cases = after.get("case_references") or {}
    folders = after.get("delivery_folders") or {}
    entries = after.get("source_entries") or {}
    inventories = after.get("table_inventories") or {}
    versions = after.get("dataset_versions") or {}
    events = after.get("version_events") or {}

    for folder_id, folder in folders.items():
        if folder.get("case_reference") not in cases:
            raise ValueError(
                "delivery folder {0}: case_reference {1!r} has no mirrored case reference; record that case first".format(
                    folder_id, folder.get("case_reference")
                )
            )
    for entry_id, entry in entries.items():
        if entry.get("folder_reference") not in folders:
            raise ValueError(
                "source entry {0}: folder_reference {1!r} does not exist; register the delivery folder first".format(
                    entry_id, entry.get("folder_reference")
                )
            )
    old_inventories = (before or {}).get("table_inventories") or {}
    for inventory_id, table in inventories.items():
        entry = entries.get(table.get("source_entry_id"))
        if entry is None:
            raise ValueError(
                "table inventory {0}: source_entry_id {1!r} does not exist; use a registered source entry".format(
                    inventory_id, table.get("source_entry_id")
                )
            )
        if inventory_id not in old_inventories and entry.get("status") != "registered":
            raise ValueError(
                "table inventory {0}: source entry {1!r} has status {2!r}; a new inventory row must cite a registered entry".format(
                    inventory_id, table.get("source_entry_id"), entry.get("status")
                )
            )
    for version_ref, version in versions.items():
        if version.get("case_reference") not in cases:
            raise ValueError(
                "dataset version {0}: case_reference {1!r} has no mirrored case reference".format(
                    version_ref, version.get("case_reference")
                )
            )
        predecessor = version.get("supersedes_version_reference")
        if predecessor is not None:
            prior = versions.get(predecessor)
            if prior is None or prior.get("case_reference") != version.get("case_reference"):
                raise ValueError(
                    "dataset version {0}: supersedes_version_reference {1!r} must be a version of the same case".format(
                        version_ref, predecessor
                    )
                )

    old_versions = (before or {}).get("dataset_versions") or {}
    for version_ref, old_version in old_versions.items():
        new_version = versions.get(version_ref)
        if new_version is None:
            raise ValueError(
                "dataset version {0} was removed; published versions stay readable and are never deleted".format(version_ref)
            )
        for field in ("tables", "manifest_digest", "table_count", "total_row_count", "version_number"):
            if old_version.get(field) != new_version.get(field):
                raise ValueError(
                    "dataset version {0}: frozen field {1} cannot change after publication; publish a new version instead".format(
                        version_ref, field
                    )
                )
    for event_id in ((before or {}).get("version_events") or {}):
        if event_id not in events:
            raise ValueError(
                "version event {0} was removed; the audit trail is append-only".format(event_id)
            )


DATABASE_SCHEMA = [
    ColumnDefinition,
    CaseReference,
    DeliveryFolder,
    SourceEntry,
    TableInventory,
    VersionTableSnapshot,
    DatasetVersion,
    VersionEvent,
    DataShelfState,
]

TOOL_CLASS = DataShelf

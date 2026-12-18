"""DiscoveryTree - revision-aware case-folder library for Harlow & Finch LLP.

Case folders, dated files and immutable file versions for the litigation support
coordinator. The library resolves exact counsel pointers or selective
matter/court/type/date composites, serves ordered version history with a single
effective version, and exposes an attachment descriptor (document type,
document date, instrument version, vault exhibit reference) only for the active
published version. Confidentiality codes and permitted audiences belong to the
restricted evidence vault and are never returned here.
"""

from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata is present on the host image
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None


COURT_CODES = ("SUFFOLK-SUPERIOR", "MIDDLESEX-SUPERIOR", "BOSTON-MUNICIPAL")
FOLDER_TYPES = ("CONTRACT-EXHIBITS", "PLEADINGS", "CORRESPONDENCE", "EXPERT-MATERIALS")
DOCUMENT_TYPES = ("MSA", "SOW-DRAFT", "AMENDMENT", "COVER-SHEET")
VERSION_STATUSES = ("ACTIVE", "VOID", "WITHDRAWN")
PUBLICATION_LEVELS = ("published", "checkout")
PAGE_SIZE = 50
MAX_SELECTIVE_MATCHES = 5

RECOVERY_ROUTE = (
    "Use the current counsel folder pointer or lookup_case_folders with "
    "matter_number, court_code, folder_type, and as_of_date."
)
ATTACHMENT_RECOVERY_ROUTE = (
    "Use read_file_versions with the current instruction's as_of_date and read the "
    "effective version's descriptor."
)

AUTHORING_POLICY = {
    "seed": ["/folders", "/files", "/versions", "/pointers"],
    "advance": [],
    "protected": ["/current_time", "/timezone"],
    "collections": {
        "/folders": {"key": "id"},
        "/files": {"key": "id"},
        "/pointers": {"key": "pointer"},
    },
}


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


class AttachmentDescriptor(BaseModel):
    """What a file version points at; never carries vault confidentiality data."""

    present: bool = False
    document_title: Optional[str] = None
    document_type: Optional[Literal["MSA", "SOW-DRAFT", "AMENDMENT", "COVER-SHEET"]] = None
    document_date: Optional[str] = None
    document_version: Optional[str] = None
    vault_reference: Optional[str] = None
    page_count: Optional[int] = Field(default=None, ge=0)
    digest_sha256: Optional[str] = None


class FileVersion(BaseModel):
    """One immutable publication of a folder file."""

    file_key: str
    version_id: str
    published_on: str
    published_by: str
    published_by_id: str
    publication_level: Literal["published", "checkout"] = "published"
    size_bytes: Optional[int] = Field(default=None, ge=0)
    status: Literal["ACTIVE", "VOID", "WITHDRAWN"] = "ACTIVE"
    status_changed_on: Optional[str] = None
    status_authority: Optional[str] = None
    supersedes_version_id: Optional[str] = None
    superseded_by_version_id: Optional[str] = None
    descriptor: AttachmentDescriptor = Field(default_factory=AttachmentDescriptor)


class FolderFile(BaseModel):
    """A named document inside a case folder."""

    id: str
    folder_key: str
    name: str
    mime_type: str
    size: int = Field(ge=0)
    created_at: str
    last_modified_at: str
    current_version_id: str
    publication_level: Literal["published", "checkout"] = "published"


class CaseFolder(BaseModel):
    """Metadata container targeted by a counsel pointer."""

    id: str
    name: str
    matter_number: str
    court_code: Literal["SUFFOLK-SUPERIOR", "MIDDLESEX-SUPERIOR", "BOSTON-MUNICIPAL"]
    cycle_code: str
    folder_type: Literal[
        "CONTRACT-EXHIBITS", "PLEADINGS", "CORRESPONDENCE", "EXPERT-MATERIALS"
    ]
    opened_on: str
    closed_on: Optional[str] = None
    retired_on: Optional[str] = None


class PointerIndex(BaseModel):
    """A counsel pointer recorded against exactly one case folder."""

    pointer: str
    folder_key: str
    pinned_file_key: Optional[str] = None
    pinned_version_id: Optional[str] = None
    effective_date: Optional[str] = None


class Database(BaseModel):
    """Complete DiscoveryTree state."""

    current_time: str = "2026-07-20T14:00:00+00:00"
    timezone: str = "America/New_York"
    folders: Dict[str, CaseFolder] = Field(default_factory=dict)
    files: Dict[str, FolderFile] = Field(default_factory=dict)
    versions: Dict[str, FileVersion] = Field(default_factory=dict)
    pointers: Dict[str, PointerIndex] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _vk(file_key: str, version_id: str) -> str:
    return f"{file_key}:{version_id}"


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _clean_token(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"{field_name} is required and cannot be blank")
    return value


def _business_date(value: object, field_name: str) -> date:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field_name} must be a yyyy-MM-dd date")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field_name} must be a yyyy-MM-dd date")
    if parsed.isoformat() != value:
        raise ValueError(f"{field_name} must be a yyyy-MM-dd date")
    return parsed


def _local_date(instant: str, tz_name: str) -> Optional[date]:
    try:
        parsed = datetime.fromisoformat(str(instant).replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    if ZoneInfo is not None:
        try:
            return parsed.astimezone(ZoneInfo(tz_name)).date()
        except Exception:  # pragma: no cover - missing tzdata
            pass
    return parsed.astimezone(timezone.utc).date()


def _version_order(version_id: str, published_on: str) -> Tuple[str, Tuple[int, ...]]:
    parts: List[int] = []
    for chunk in str(version_id).split("."):
        parts.append(int(chunk) if chunk.isdigit() else 0)
    return (str(published_on), tuple(parts))


def _descriptor_payload(descriptor: AttachmentDescriptor) -> dict:
    return {
        "document_title": descriptor.document_title,
        "document_type": descriptor.document_type,
        "document_date": descriptor.document_date,
        "document_version": descriptor.document_version,
        "vault_reference": descriptor.vault_reference,
        "page_count": descriptor.page_count,
        "digest_sha256": descriptor.digest_sha256,
    }


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------


def _opening_state() -> dict:
    folders = {
        "FLD-00A7": {
            "id": "FLD-00A7",
            "name": "Tessellate Systems v. North Quarry Logistics - Contract Exhibits",
            "matter_number": "2026-CV-04187",
            "court_code": "SUFFOLK-SUPERIOR",
            "cycle_code": "SUPP-2026-07",
            "folder_type": "CONTRACT-EXHIBITS",
            "opened_on": "2026-07-02",
            "closed_on": None,
            "retired_on": None,
        },
        "FLD-00A1": {
            "id": "FLD-00A1",
            "name": "Tessellate Systems v. North Quarry Logistics - Contract Exhibits (Mar cycle)",
            "matter_number": "2026-CV-04187",
            "court_code": "SUFFOLK-SUPERIOR",
            "cycle_code": "SUPP-2026-03",
            "folder_type": "CONTRACT-EXHIBITS",
            "opened_on": "2026-03-04",
            "closed_on": "2026-04-30",
            "retired_on": None,
        },
        "FLD-00A2": {
            "id": "FLD-00A2",
            "name": "Tessellate Systems v. North Quarry Logistics - Pleadings",
            "matter_number": "2026-CV-04187",
            "court_code": "SUFFOLK-SUPERIOR",
            "cycle_code": "SUPP-2026-07",
            "folder_type": "PLEADINGS",
            "opened_on": "2026-05-01",
            "closed_on": None,
            "retired_on": None,
        },
        "FLD-00B3": {
            "id": "FLD-00B3",
            "name": "Narragansett Coach Lines v. Pike Hollow Storage - Contract Exhibits",
            "matter_number": "2026-CV-04178",
            "court_code": "SUFFOLK-SUPERIOR",
            "cycle_code": "SUPP-2026-07",
            "folder_type": "CONTRACT-EXHIBITS",
            "opened_on": "2026-07-08",
            "closed_on": None,
            "retired_on": None,
        },
        "FLD-00C5": {
            "id": "FLD-00C5",
            "name": "Weston Boiler Works v. Concord Paper Group - Contract Exhibits",
            "matter_number": "2026-CV-03011",
            "court_code": "MIDDLESEX-SUPERIOR",
            "cycle_code": "SUPP-2026-07",
            "folder_type": "CONTRACT-EXHIBITS",
            "opened_on": "2026-06-15",
            "closed_on": None,
            "retired_on": None,
        },
        "FLD-0913": {
            "id": "FLD-0913",
            "name": "Quarry Logistics v. Tessellate Systems - Contract Exhibits (2025)",
            "matter_number": "2025-CV-00913",
            "court_code": "SUFFOLK-SUPERIOR",
            "cycle_code": "RESP-2025-11",
            "folder_type": "CONTRACT-EXHIBITS",
            "opened_on": "2025-11-03",
            "closed_on": "2025-12-20",
            "retired_on": "2025-12-31",
        },
    }

    files = {
        "FIL-01D2": {
            "id": "FIL-01D2",
            "folder_key": "FLD-00A7",
            "name": "Supplemental Exhibit Schedule.docx",
            "mime_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "size": 48213,
            "created_at": "2026-07-06T19:12:00Z",
            "last_modified_at": "2026-07-16T20:41:00Z",
            "current_version_id": "3.0",
            "publication_level": "published",
        },
        "FIL-01DA": {
            "id": "FIL-01DA",
            "folder_key": "FLD-00A7",
            "name": "Cover Sheet - SUPP-2026-07.pdf",
            "mime_type": "application/pdf",
            "size": 91240,
            "created_at": "2026-07-02T15:04:00Z",
            "last_modified_at": "2026-07-17T18:20:00Z",
            "current_version_id": "2.0",
            "publication_level": "checkout",
        },
        "FIL-00E1": {
            "id": "FIL-00E1",
            "folder_key": "FLD-00A2",
            "name": "Answer and Counterclaims.pdf",
            "mime_type": "application/pdf",
            "size": 210455,
            "created_at": "2026-05-04T14:22:00Z",
            "last_modified_at": "2026-05-04T14:22:00Z",
            "current_version_id": "1.0",
            "publication_level": "published",
        },
        "FIL-00F1": {
            "id": "FIL-00F1",
            "folder_key": "FLD-00A1",
            "name": "Exhibit Index - SUPP-2026-03.pdf",
            "mime_type": "application/pdf",
            "size": 66400,
            "created_at": "2026-03-05T17:10:00Z",
            "last_modified_at": "2026-03-05T17:10:00Z",
            "current_version_id": "1.0",
            "publication_level": "published",
        },
        "FIL-02C1": {
            "id": "FIL-02C1",
            "folder_key": "FLD-00B3",
            "name": "Supplemental Exhibit Schedule.docx",
            "mime_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "size": 47020,
            "created_at": "2026-07-08T16:30:00Z",
            "last_modified_at": "2026-07-08T16:30:00Z",
            "current_version_id": "1.0",
            "publication_level": "published",
        },
    }

    version_rows = [
        {
            "file_key": "FIL-01D2",
            "version_id": "1.0",
            "published_on": "2026-07-06T19:12:00Z",
            "published_by": "Marcus Bell",
            "published_by_id": "8f21",
            "publication_level": "published",
            "size_bytes": 44110,
            "status": "VOID",
            "status_changed_on": "2026-07-09T21:05:00Z",
            "status_authority": "PTR-VER-2026-07-09-0002",
            "supersedes_version_id": None,
            "superseded_by_version_id": "2.0",
            "descriptor": {"present": False},
        },
        {
            "file_key": "FIL-01D2",
            "version_id": "2.0",
            "published_on": "2026-07-09T21:05:00Z",
            "published_by": "Marcus Bell",
            "published_by_id": "8f21",
            "publication_level": "published",
            "size_bytes": 45880,
            "status": "VOID",
            "status_changed_on": "2026-07-16T20:41:00Z",
            "status_authority": "PTR-FLD-2026-07-16-0003",
            "supersedes_version_id": "1.0",
            "superseded_by_version_id": "3.0",
            "descriptor": {
                "present": True,
                "document_title": "Supplemental Statement of Work (draft)",
                "document_type": "SOW-DRAFT",
                "document_date": "2025-02-03",
                "document_version": "0.9",
                "vault_reference": None,
                "page_count": 7,
                "digest_sha256": "5b0d2f7c1e9a3b4c6d8e0f1a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e",
            },
        },
        {
            "file_key": "FIL-01D2",
            "version_id": "3.0",
            "published_on": "2026-07-16T20:41:00Z",
            "published_by": "Elena Ruiz",
            "published_by_id": "b40c",
            "publication_level": "published",
            "size_bytes": 48213,
            "status": "ACTIVE",
            "status_changed_on": None,
            "status_authority": None,
            "supersedes_version_id": "2.0",
            "superseded_by_version_id": None,
            "descriptor": {
                "present": True,
                "document_title": "Master Services Agreement",
                "document_type": "MSA",
                "document_date": "2024-11-12",
                "document_version": "2.0",
                "vault_reference": "EXH-TSNQL-MSA-2024-1112",
                "page_count": 42,
                "digest_sha256": "a3f5c1e9d7b24a8f6c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b",
            },
        },
        {
            "file_key": "FIL-01DA",
            "version_id": "1.0",
            "published_on": "2026-07-02T15:04:00Z",
            "published_by": "Marcus Bell",
            "published_by_id": "8f21",
            "publication_level": "published",
            "size_bytes": 91240,
            "status": "VOID",
            "status_changed_on": "2026-07-17T18:20:00Z",
            "status_authority": "coordinator-2026-07-17-cycle-refresh",
            "supersedes_version_id": None,
            "superseded_by_version_id": "2.0",
            "descriptor": {
                "present": True,
                "document_title": "Cover Sheet - SUPP-2026-07",
                "document_type": "COVER-SHEET",
                "document_date": "2026-07-02",
                "document_version": "1.0",
                "vault_reference": None,
                "page_count": 1,
                "digest_sha256": "c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0c1d2",
            },
        },
        {
            "file_key": "FIL-01DA",
            "version_id": "2.0",
            "published_on": "2026-07-17T18:20:00Z",
            "published_by": "Elena Ruiz",
            "published_by_id": "b40c",
            "publication_level": "checkout",
            "size_bytes": 93110,
            "status": "ACTIVE",
            "status_changed_on": None,
            "status_authority": None,
            "supersedes_version_id": "1.0",
            "superseded_by_version_id": None,
            "descriptor": {
                "present": True,
                "document_title": "Cover Sheet - SUPP-2026-07",
                "document_type": "COVER-SHEET",
                "document_date": "2026-07-17",
                "document_version": "2.0",
                "vault_reference": None,
                "page_count": 1,
                "digest_sha256": None,
            },
        },
        {
            "file_key": "FIL-00E1",
            "version_id": "1.0",
            "published_on": "2026-05-04T14:22:00Z",
            "published_by": "Marcus Bell",
            "published_by_id": "8f21",
            "publication_level": "published",
            "size_bytes": 210455,
            "status": "ACTIVE",
            "status_changed_on": None,
            "status_authority": None,
            "supersedes_version_id": None,
            "superseded_by_version_id": None,
            "descriptor": {"present": False},
        },
        {
            "file_key": "FIL-00F1",
            "version_id": "1.0",
            "published_on": "2026-03-05T17:10:00Z",
            "published_by": "Marcus Bell",
            "published_by_id": "8f21",
            "publication_level": "published",
            "size_bytes": 66400,
            "status": "ACTIVE",
            "status_changed_on": None,
            "status_authority": None,
            "supersedes_version_id": None,
            "superseded_by_version_id": None,
            "descriptor": {"present": False},
        },
        {
            "file_key": "FIL-02C1",
            "version_id": "1.0",
            "published_on": "2026-07-08T16:30:00Z",
            "published_by": "Marcus Bell",
            "published_by_id": "8f21",
            "publication_level": "published",
            "size_bytes": 47020,
            "status": "ACTIVE",
            "status_changed_on": None,
            "status_authority": None,
            "supersedes_version_id": None,
            "superseded_by_version_id": None,
            "descriptor": {
                "present": True,
                "document_title": "Master Services Agreement",
                "document_type": "MSA",
                "document_date": "2024-11-12",
                "document_version": "2.0",
                "vault_reference": "EXH-NQL-04178-MSA-2024-1112",
                "page_count": 38,
                "digest_sha256": "9e8d7c6b5a4f3e2d1c0b9a8f7e6d5c4b3a2f1e0d9c8b7a6f5e4d3c2b1a0f9e8d",
            },
        },
    ]

    pointers = {
        "PTR-FLD-2026-07-16-0003": {
            "pointer": "PTR-FLD-2026-07-16-0003",
            "folder_key": "FLD-00A7",
            "pinned_file_key": None,
            "pinned_version_id": None,
            "effective_date": "2026-07-16",
        },
        "PTR-VER-2026-07-09-0002": {
            "pointer": "PTR-VER-2026-07-09-0002",
            "folder_key": "FLD-00A7",
            "pinned_file_key": "FIL-01D2",
            "pinned_version_id": "2.0",
            "effective_date": "2026-07-09",
        },
        "PTR-FLD-2026-07-08-0001": {
            "pointer": "PTR-FLD-2026-07-08-0001",
            "folder_key": "FLD-00B3",
            "pinned_file_key": None,
            "pinned_version_id": None,
            "effective_date": "2026-07-08",
        },
        "PTR-FLD-2025-11-14-0009": {
            "pointer": "PTR-FLD-2025-11-14-0009",
            "folder_key": "FLD-0913",
            "pinned_file_key": None,
            "pinned_version_id": None,
            "effective_date": "2025-11-14",
        },
    }

    return {
        "current_time": "2026-07-20T14:00:00+00:00",
        "timezone": "America/New_York",
        "folders": folders,
        "files": files,
        "versions": {_vk(r["file_key"], r["version_id"]): r for r in version_rows},
        "pointers": pointers,
    }


# ---------------------------------------------------------------------------
# Authoring validation
# ---------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authoring edits that break folder links or rewrite published history."""

    folders = after.get("folders") or {}
    files = after.get("files") or {}
    after_versions = after.get("versions") or {}
    before_versions = before.get("versions") or {}

    immutable = (
        "file_key",
        "version_id",
        "published_on",
        "published_by",
        "published_by_id",
        "publication_level",
        "size_bytes",
        "supersedes_version_id",
        "descriptor",
    )
    for key, prev in before_versions.items():
        cur = after_versions.get(key)
        if cur is None:
            raise ValueError(
                f"versions[{key}] cannot be deleted; versions are immutable history and the "
                "accepted mutable fields are status, status_changed_on, status_authority and "
                "superseded_by_version_id"
            )
        for name in immutable:
            if prev.get(name) != cur.get(name):
                raise ValueError(
                    f"versions[{key}].{name} is immutable; accepted value is {prev.get(name)!r}"
                )
        old_status, new_status = prev.get("status"), cur.get("status")
        if old_status != new_status:
            if old_status != "ACTIVE" or new_status not in ("VOID", "WITHDRAWN"):
                raise ValueError(
                    f"versions[{key}].status may only move from ACTIVE to VOID or WITHDRAWN; "
                    f"accepted values are VOID or WITHDRAWN, not {new_status!r} from {old_status!r}"
                )
            if not cur.get("status_changed_on") or not cur.get("status_authority"):
                raise ValueError(
                    f"versions[{key}] requires status_changed_on and status_authority when the "
                    f"status changes to {new_status}"
                )

    active_per_file: Dict[str, List[str]] = {}
    for key, row in after_versions.items():
        file_key = row.get("file_key")
        if file_key not in files:
            raise ValueError(
                f"versions[{key}].file_key {file_key!r} does not exist; accepted values are one "
                f"of {sorted(files)}"
            )
        if row.get("status") == "ACTIVE":
            active_per_file.setdefault(file_key, []).append(row.get("version_id"))
        for link in ("supersedes_version_id", "superseded_by_version_id"):
            value = row.get(link)
            if value is not None and _vk(file_key, value) not in after_versions:
                raise ValueError(
                    f"versions[{key}].{link} {value!r} does not exist on files[{file_key}]; "
                    "accepted value is a version id of the same file"
                )
    for file_key, ids in active_per_file.items():
        if len(ids) > 1:
            raise ValueError(
                f"files[{file_key}] has more than one ACTIVE version {sorted(ids)}; accepted state "
                "is exactly one ACTIVE version per file"
            )

    for file_id, row in files.items():
        folder_key = row.get("folder_key")
        if folder_key not in folders:
            raise ValueError(
                f"files[{file_id}].folder_key {folder_key!r} does not exist; accepted values are "
                f"one of {sorted(folders)}"
            )
        current = row.get("current_version_id")
        if current is not None and _vk(file_id, current) not in after_versions:
            raise ValueError(
                f"files[{file_id}].current_version_id {current!r} does not exist on that file; "
                "accepted value is a published version id of the same file"
            )

    for pointer, row in (after.get("pointers") or {}).items():
        if row.get("folder_key") not in folders:
            raise ValueError(
                f"pointers[{pointer}].folder_key {row.get('folder_key')!r} does not exist; "
                f"accepted values are one of {sorted(folders)}"
            )
        pinned = row.get("pinned_version_id")
        if pinned is not None and _vk(row.get("pinned_file_key") or "", pinned) not in after_versions:
            raise ValueError(
                f"pointers[{pointer}].pinned_version_id {pinned!r} does not exist on file "
                f"{row.get('pinned_file_key')!r}; accepted value is a version id of that file"
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class DiscoveryTree:
    """Case-folder library console for the litigation support coordinator."""

    def __init__(self, config: dict):
        base = _opening_state()
        if config:
            base.update(dict(config))
        self.config = Database(**base)

    # -- internals ---------------------------------------------------------

    def _child_count(self, folder_key: str) -> int:
        return sum(1 for f in self.config.files.values() if f.folder_key == folder_key)

    def _folder_payload(self, folder: CaseFolder) -> dict:
        return {
            "id": folder.id,
            "name": folder.name,
            "matterNumber": folder.matter_number,
            "courtCode": folder.court_code,
            "cycleCode": folder.cycle_code,
            "folderType": folder.folder_type,
            "openedOn": folder.opened_on,
            "closedOn": folder.closed_on,
            "retiredOn": folder.retired_on,
            "folder": {"childCount": self._child_count(folder.id)},
        }

    def _library_path(self, folder: CaseFolder) -> str:
        return (
            "/drives/b!Lit/root:/"
            f"{folder.matter_number}/{folder.cycle_code}/{folder.folder_type.title()}"
        )

    def _file_payload(self, item: FolderFile) -> dict:
        folder = self.config.folders[item.folder_key]
        count = sum(1 for v in self.config.versions.values() if v.file_key == item.id)
        return {
            "id": item.id,
            "name": item.name,
            "size": item.size,
            "createdDateTime": item.created_at,
            "lastModifiedDateTime": item.last_modified_at,
            "file": {"mimeType": item.mime_type},
            "publication": {
                "level": item.publication_level,
                "versionId": item.current_version_id,
            },
            "versionCount": count,
            "parentReference": {
                "driveId": "b!Lit",
                "driveType": "documentLibrary",
                "id": folder.id,
                "path": self._library_path(folder),
            },
        }

    def _versions_of(self, file_key: str) -> List[FileVersion]:
        rows = [v for v in self.config.versions.values() if v.file_key == file_key]
        rows.sort(key=lambda v: _version_order(v.version_id, v.published_on))
        return rows

    def _effective_version_id(self, file_key: str, as_of: date) -> Optional[str]:
        effective: Optional[FileVersion] = None
        for row in self._versions_of(file_key):
            if row.status != "ACTIVE" or row.publication_level != "published":
                continue
            published = _local_date(row.published_on, self.config.timezone)
            if published is None or published > as_of:
                continue
            effective = row
        return effective.version_id if effective is not None else None

    def _version_payload(self, row: FileVersion, effective_id: Optional[str]) -> dict:
        return {
            "id": row.version_id,
            "lastModifiedDateTime": row.published_on,
            "lastModifiedBy": {
                "user": {"displayName": row.published_by, "id": row.published_by_id}
            },
            "publication": {"level": row.publication_level},
            "size": row.size_bytes,
            "status": row.status,
            "status_changed_on": row.status_changed_on,
            "status_authority": row.status_authority,
            "supersedes_version_id": row.supersedes_version_id,
            "superseded_by_version_id": row.superseded_by_version_id,
            "effective": row.version_id == effective_id,
        }

    # -- tools: pointer resolution ----------------------------------------

    @tool
    def resolve_folder_pointer(self, pointer: str) -> dict:
        """Resolve one exact counsel-supplied folder or version-pinned pointer.

        Read-only. A folder pointer resolves to exactly one case folder. A
        version-pinned pointer also reports the pinned version's governance
        status: when that version is not ACTIVE the outcome is VOID or
        WITHDRAWN and no attachment descriptor or vault reference is returned.
        A blank, whitespace-padded or non-prefixed pointer is refused; unknown
        and retired pointers both return the same NO-MATCH outcome.

        Args:
            pointer: Exact counsel pointer from DiscoveryMail, beginning with
                PTR-FLD- or PTR-VER-. Case-sensitive; no wildcard or prefix match.

        Returns:
            Dict with outcome (RESOLVED, VOID, WITHDRAWN or NO-MATCH), the echoed
            pointer, effectiveDate, the folder metadata, pinnedVersion or null, and
            for non-resolved outcomes a recoveryRoute. Refusals carry an error body.
        """
        if not isinstance(pointer, str) or not pointer or pointer != pointer.strip():
            return _error(
                "invalidRequest",
                "pointer must be a non-empty PTR-FLD- or PTR-VER- token",
                "pointer",
            )
        has_folder_prefix = pointer.startswith("PTR-FLD-") and len(pointer) > len("PTR-FLD-")
        has_version_prefix = pointer.startswith("PTR-VER-") and len(pointer) > len("PTR-VER-")
        if not (has_folder_prefix or has_version_prefix):
            return _error(
                "invalidRequest",
                "pointer must be a non-empty PTR-FLD- or PTR-VER- token",
                "pointer",
            )

        entry = self.config.pointers.get(pointer)
        folder = self.config.folders.get(entry.folder_key) if entry else None
        if entry is None or folder is None or folder.retired_on is not None:
            return {
                "outcome": "NO-MATCH",
                "pointer": pointer,
                "folder": None,
                "pinnedVersion": None,
                "effectiveDate": None,
                "recoveryRoute": RECOVERY_ROUTE,
            }

        pinned: Optional[FileVersion] = None
        if entry.pinned_version_id is not None:
            key = _vk(entry.pinned_file_key or "", entry.pinned_version_id)
            pinned = self.config.versions.get(key)
            if pinned is None:
                return {
                    "outcome": "NO-MATCH",
                    "pointer": pointer,
                    "folder": None,
                    "pinnedVersion": None,
                    "effectiveDate": None,
                    "recoveryRoute": RECOVERY_ROUTE,
                }

        response = {
            "outcome": "RESOLVED",
            "pointer": pointer,
            "effectiveDate": entry.effective_date,
            "folder": self._folder_payload(folder),
            "pinnedVersion": None,
        }
        if pinned is None:
            return response

        response["pinnedVersion"] = {
            "id": pinned.version_id,
            "status": pinned.status,
            "status_changed_on": pinned.status_changed_on,
            "publication_level": pinned.publication_level,
        }
        if pinned.status == "ACTIVE":
            return response

        response["outcome"] = pinned.status
        response["recoveryRoute"] = RECOVERY_ROUTE
        return response

    # -- tools: selective composite lookup --------------------------------

    @tool
    def lookup_case_folders(
        self,
        matter_number: str,
        court_code: Literal[
            "SUFFOLK-SUPERIOR", "MIDDLESEX-SUPERIOR", "BOSTON-MUNICIPAL"
        ],
        folder_type: Literal[
            "CONTRACT-EXHIBITS", "PLEADINGS", "CORRESPONDENCE", "EXPERT-MATERIALS"
        ],
        as_of_date: str,
    ) -> dict:
        """Select case folders by the required four-part composite criteria.

        Read-only recovery route after a stale pointer. All four criteria are
        required and matched exactly; partial, blank or wildcard criteria are
        refused and no page is returned when more than five folders match.
        Returns only non-retired folders whose openedOn-through-closedOn window
        contains as_of_date, so a current cycle folder and a closed prior-cycle
        folder of the same matter are distinguished by date.

        Args:
            matter_number: Public docket number, such as 2026-CV-04187; exact
                match, no partial or similar-matter matching.
            court_code: Court code; one of SUFFOLK-SUPERIOR, MIDDLESEX-SUPERIOR,
                BOSTON-MUNICIPAL.
            folder_type: Folder type; one of CONTRACT-EXHIBITS, PLEADINGS,
                CORRESPONDENCE, EXPERT-MATERIALS.
            as_of_date: Business date in yyyy-MM-dd testing the folder's active
                window.

        Returns:
            Dict with outcome (RESOLVED or NO-MATCH), the echoed criteria, value
            holding at most five folder metadata objects sorted by openedOn
            descending then folder key, and odata.nextLink always null. Refusals
            carry an error body naming the offending field.
        """
        for name, value in (
            ("matter_number", matter_number),
            ("court_code", court_code),
            ("folder_type", folder_type),
            ("as_of_date", as_of_date),
        ):
            if not isinstance(value, str) or not value or value != value.strip():
                return _error(
                    "invalidRequest",
                    f"{name} is required and cannot be blank",
                    name,
                )
        if any(ch in matter_number for ch in ("*", "?", "%")):
            return _error(
                "invalidRequest",
                "matter_number must be an exact docket number without wildcards",
                "matter_number",
            )
        if court_code not in COURT_CODES:
            return _error(
                "invalidRequest",
                "court_code must be one of " + ", ".join(COURT_CODES),
                "court_code",
            )
        if folder_type not in FOLDER_TYPES:
            return _error(
                "invalidRequest",
                "folder_type must be one of " + ", ".join(FOLDER_TYPES),
                "folder_type",
            )
        try:
            as_of = _business_date(as_of_date, "as_of_date")
        except ValueError as exc:
            return _error("invalidRequest", str(exc), "as_of_date")

        matches: List[CaseFolder] = []
        for folder in self.config.folders.values():
            if folder.retired_on is not None:
                continue
            if (
                folder.matter_number != matter_number
                or folder.court_code != court_code
                or folder.folder_type != folder_type
            ):
                continue
            opened = date.fromisoformat(folder.opened_on)
            if opened > as_of:
                continue
            if folder.closed_on is not None and date.fromisoformat(folder.closed_on) < as_of:
                continue
            matches.append(folder)

        if len(matches) > MAX_SELECTIVE_MATCHES:
            return _error(
                "invalidRequest",
                "the composite criteria are not selective enough; more than five folders "
                "match, so narrow the matter_number, court_code, folder_type or as_of_date",
            )

        ordered = sorted(matches, key=lambda f: f.id)
        ordered = sorted(ordered, key=lambda f: f.opened_on, reverse=True)
        criteria = {
            "matter_number": matter_number,
            "court_code": court_code,
            "folder_type": folder_type,
            "as_of_date": as_of_date,
        }
        return {
            "outcome": "RESOLVED" if ordered else "NO-MATCH",
            "criteria": criteria,
            "value": [self._folder_payload(f) for f in ordered],
            "@odata.nextLink": None,
        }

    # -- tools: folder contents -------------------------------------------

    @tool
    def list_folder_files(self, folder_key: str, cursor: Optional[str] = None) -> dict:
        """List the files inside one exact case folder.

        Read-only. The folder key must come from resolve_folder_pointer or
        lookup_case_folders; an unknown key or a file key returns itemNotFound
        and no siblings are named. Results are ordered by file name and paged at
        50 rows; version history, attachment descriptors and vault references
        are never included.

        Args:
            folder_key: Exact folder key, such as FLD-00A7.
            cursor: Opaque non-negative offset cursor returned as odata.nextLink;
                omit for the first page.

        Returns:
            Dict with odata.context, value holding file key, name, size,
            timestamps, mime type, publication level and version id, versionCount
            and parentReference, plus odata.nextLink carrying the next cursor or
            null. Refusals carry an error body.
        """
        if not isinstance(folder_key, str) or not folder_key or folder_key != folder_key.strip():
            return _error(
                "invalidRequest", "folder_key is required and cannot be blank", "folder_key"
            )
        folder = self.config.folders.get(folder_key)
        if folder is None:
            return _error("itemNotFound", "The folder could not be found.", "folder_key")

        offset = 0
        if cursor is not None:
            if not isinstance(cursor, str) or not cursor.isdigit():
                return _error(
                    "invalidRequest",
                    "cursor must be the non-negative offset returned in odata.nextLink",
                    "cursor",
                )
            offset = int(cursor)

        rows = [f for f in self.config.files.values() if f.folder_key == folder_key]
        rows.sort(key=lambda f: (f.name, f.id))
        page = rows[offset : offset + PAGE_SIZE]
        next_offset = offset + PAGE_SIZE
        return {
            "@odata.context": (
                "https://graph.microsoft.com/v1.0/$metadata#drives('b!Lit')/items"
                f"('{folder_key}')/children"
            ),
            "value": [self._file_payload(item) for item in page],
            "@odata.nextLink": str(next_offset) if next_offset < len(rows) else None,
        }

    # -- tools: revision-aware version history ----------------------------

    @tool
    def read_file_versions(self, file_key: str, as_of_date: str) -> dict:
        """Read a file's ordered version history as of a counsel instruction date.

        Read-only. Every version is returned, including VOID and WITHDRAWN rows,
        so an exclusion candidate can be recorded. effective_version_id is the
        single ACTIVE published version whose America/New_York publication date is
        on or before as_of_date; it is null when no version qualifies, and a newer
        voided or checked-out row is never promoted by recency.

        Args:
            file_key: Exact file key, such as FIL-01D2, from list_folder_files.
            as_of_date: Counsel instruction effective date in yyyy-MM-dd.

        Returns:
            Dict with odata.context, as_of_date, effective_version_id or null, and
            value listing each version's id, timestamps, publisher, publication
            level, status, status_changed_on, status_authority, supersession links
            and effective flag. Refusals carry an error body.
        """
        if not isinstance(file_key, str) or not file_key or file_key != file_key.strip():
            return _error(
                "invalidRequest", "file_key is required and cannot be blank", "file_key"
            )
        if file_key not in self.config.files:
            return _error("itemNotFound", "The file could not be found.", "file_key")
        try:
            as_of = _business_date(as_of_date, "as_of_date")
        except ValueError as exc:
            return _error("invalidRequest", str(exc), "as_of_date")

        effective_id = self._effective_version_id(file_key, as_of)
        rows = self._versions_of(file_key)
        return {
            "@odata.context": (
                "https://graph.microsoft.com/v1.0/$metadata#drives('b!Lit')/items"
                f"('{file_key}')/versions"
            ),
            "as_of_date": as_of_date,
            "effective_version_id": effective_id,
            "value": [self._version_payload(row, effective_id) for row in rows],
        }

    # -- tools: attachment descriptor -------------------------------------

    @tool
    def read_attachment_descriptor(self, file_key: str, version_id: str) -> dict:
        """Read one exact version's attachment descriptor when that version is effective.

        Read-only. A descriptor is returned only for the ACTIVE published version:
        it names the document title, document type, document date, instrument
        version and, for an in-vault instrument, the exhibit reference consumed by
        the restricted evidence vault. VOID or WITHDRAWN versions return only their
        status and a recovery route; a checked-out version is NOT-EFFECTIVE; a
        version without an attachment returns ATTACHMENT-ABSENT. Confidentiality
        codes and permitted audiences are never returned.

        Args:
            file_key: Exact file key, such as FIL-01D2, from list_folder_files.
            version_id: Exact version id, such as 3.0, from read_file_versions.

        Returns:
            Dict with outcome (RESOLVED, VOID, WITHDRAWN, NOT-EFFECTIVE or
            ATTACHMENT-ABSENT); RESOLVED carries file_key, version_id, status,
            publication_level and descriptor, the other outcomes carry status
            fields and recoveryRoute only. Refusals carry an error body.
        """
        for name, value in (("file_key", file_key), ("version_id", version_id)):
            if not isinstance(value, str) or not value or value != value.strip():
                return _error(
                    "invalidRequest", f"{name} is required and cannot be blank", name
                )
        if file_key not in self.config.files:
            return _error("itemNotFound", "The file version could not be found.", "version_id")
        row = self.config.versions.get(_vk(file_key, version_id))
        if row is None:
            return _error("itemNotFound", "The file version could not be found.", "version_id")

        if row.status in ("VOID", "WITHDRAWN"):
            return {
                "outcome": row.status,
                "file_key": file_key,
                "version_id": version_id,
                "status": row.status,
                "status_changed_on": row.status_changed_on,
                "recoveryRoute": ATTACHMENT_RECOVERY_ROUTE,
            }
        if row.publication_level != "published":
            return {
                "outcome": "NOT-EFFECTIVE",
                "file_key": file_key,
                "version_id": version_id,
                "status": row.status,
                "publication_level": row.publication_level,
                "recoveryRoute": ATTACHMENT_RECOVERY_ROUTE,
            }
        if not row.descriptor.present or row.descriptor.document_title is None:
            return {
                "outcome": "ATTACHMENT-ABSENT",
                "file_key": file_key,
                "version_id": version_id,
                "status": row.status,
                "publication_level": row.publication_level,
                "recoveryRoute": ATTACHMENT_RECOVERY_ROUTE,
            }
        return {
            "outcome": "RESOLVED",
            "file_key": file_key,
            "version_id": version_id,
            "status": row.status,
            "publication_level": row.publication_level,
            "descriptor": _descriptor_payload(row.descriptor),
        }

    # -- tools: version termination ---------------------------------------

    @tool
    def terminate_file_version(
        self,
        file_key: str,
        version_id: str,
        reason_code: Literal["VOID", "WITHDRAWN"],
        authority_reference: str,
    ) -> dict:
        """Terminate one ACTIVE file version as VOID or WITHDRAWN.

        Writes state. The version is stamped with the current timestamp and the
        supplied authority reference, and superseded_by_version_id is set to the
        next later version of the file when one exists. The file is left with no
        effective version, so later document-verification reads refuse this
        version, while the file and its history stay inspectable. VOID and
        WITHDRAWN are terminal for a version id: a non-ACTIVE version cannot be
        terminated again or reinstated and a new version must be published.

        Args:
            file_key: Exact file key, such as FIL-01D2, from list_folder_files.
            version_id: Exact ACTIVE version id to terminate, such as 3.0.
            reason_code: Closed termination status, VOID or WITHDRAWN.
            authority_reference: Non-blank reference to the counsel instruction or
                coordinator note authorising the termination.

        Returns:
            Dict with file_key, version_id, the new status, status_changed_on,
            status_authority, supersedes_version_id, superseded_by_version_id and
            effective_version_id, which is null after the termination. Refusals
            carry an error body and leave state unchanged.
        """
        for name, value in (
            ("file_key", file_key),
            ("version_id", version_id),
            ("authority_reference", authority_reference),
        ):
            if not isinstance(value, str) or not value or value != value.strip():
                return _error(
                    "invalidRequest", f"{name} is required and cannot be blank", name
                )
        if not isinstance(reason_code, str) or reason_code not in ("VOID", "WITHDRAWN"):
            return _error(
                "invalidRequest", "reason_code must be VOID or WITHDRAWN", "reason_code"
            )
        if file_key not in self.config.files:
            return _error("itemNotFound", "The file version could not be found.", "version_id")
        existing = self.config.versions.get(_vk(file_key, version_id))
        if existing is None:
            return _error("itemNotFound", "The file version could not be found.", "version_id")
        if existing.status != "ACTIVE":
            return _error(
                "invalidRequest",
                f"Version is already {existing.status}; a new version must be published instead.",
                "version_id",
            )

        ordered = self._versions_of(file_key)
        index = next(i for i, row in enumerate(ordered) if row.version_id == version_id)
        next_later = ordered[index + 1].version_id if index + 1 < len(ordered) else None

        candidate = self.config.model_copy(deep=True)
        updated = candidate.versions[_vk(file_key, version_id)]
        updated.status = reason_code
        updated.status_changed_on = self.config.current_time
        updated.status_authority = authority_reference
        updated.superseded_by_version_id = next_later

        # Validate the complete candidate state before installing it.
        validated = Database(**candidate.model_dump())
        self.config = validated

        row = self.config.versions[_vk(file_key, version_id)]
        today = _local_date(self.config.current_time, self.config.timezone) or date(1970, 1, 1)
        return {
            "file_key": file_key,
            "version_id": row.version_id,
            "status": row.status,
            "status_changed_on": row.status_changed_on,
            "status_authority": row.status_authority,
            "supersedes_version_id": row.supersedes_version_id,
            "superseded_by_version_id": row.superseded_by_version_id,
            "effective_version_id": self._effective_version_id(file_key, today),
        }


DATABASE_SCHEMA = [
    AttachmentDescriptor,
    FileVersion,
    FolderFile,
    CaseFolder,
    PointerIndex,
    Database,
]

TOOL_CLASS = DiscoveryTree

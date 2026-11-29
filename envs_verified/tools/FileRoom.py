"""FileRoom: the records clerk's client-folder document registry.

Ridgeline Project Office, Fort Collins, Colorado. All case dates are
America/Denver calendar dates; every instant is stamped from ``current_time``
held in state.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


TIME_ZONE = "America/Denver"
CHECKSUM_ALGORITHM = "SHA-256"
ACTOR = "records_clerk"

DOCUMENT_TYPE_CODES: List[str] = [
    "SCOPE_CHANGE_LETTER",
    "CONTRACT",
    "SOW",
    "CHANGE_ORDER",
    "MEETING_MINUTES",
    "STATUS_REPORT",
    "CLIENT_CORRESPONDENCE",
    "DELIVERABLE",
]
DOCUMENT_STATUSES: List[str] = ["DRAFT", "FILED", "VOID", "DISCARDED"]
FOLDER_STATUSES: List[str] = ["ACTIVE", "ARCHIVED"]
VOID_REASON_CODES: List[str] = [
    "FILED_IN_ERROR",
    "WRONG_ENGAGEMENT",
    "DUPLICATE_SCAN",
    "SUPERSEDED_BY_SIGNED_VERSION",
    "CLIENT_WITHDREW",
    "ILLEGIBLE_SCAN",
]
CONTENT_TYPES: List[Dict[str, str]] = [
    {"content_type": "application/pdf", "extension": ".pdf"},
    {"content_type": "image/tiff", "extension": ".tif"},
    {"content_type": "image/png", "extension": ".png"},
    {
        "content_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "extension": ".docx",
    },
]
EVENT_TYPES: List[str] = [
    "DRAFT_REGISTERED",
    "VERSION_ADDED",
    "DOCUMENT_FILED",
    "METADATA_CORRECTED",
    "DOCUMENT_MOVED",
    "CHECKSUM_VERIFIED",
    "CHECKSUM_MISMATCH",
    "DOCUMENT_VOIDED",
    "DRAFT_DISCARDED",
    "CORRESPONDENCE_RECORDED",
]

DocumentTypeCode = Literal[
    "SCOPE_CHANGE_LETTER",
    "CONTRACT",
    "SOW",
    "CHANGE_ORDER",
    "MEETING_MINUTES",
    "STATUS_REPORT",
    "CLIENT_CORRESPONDENCE",
    "DELIVERABLE",
]
DocumentStatus = Literal["DRAFT", "FILED", "VOID", "DISCARDED"]
FolderStatus = Literal["ACTIVE", "ARCHIVED"]
ContentType = Literal[
    "application/pdf",
    "image/tiff",
    "image/png",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
]
VoidReasonCode = Literal[
    "FILED_IN_ERROR",
    "WRONG_ENGAGEMENT",
    "DUPLICATE_SCAN",
    "SUPERSEDED_BY_SIGNED_VERSION",
    "CLIENT_WITHDREW",
    "ILLEGIBLE_SCAN",
]
EventType = Literal[
    "DRAFT_REGISTERED",
    "VERSION_ADDED",
    "DOCUMENT_FILED",
    "METADATA_CORRECTED",
    "DOCUMENT_MOVED",
    "CHECKSUM_VERIFIED",
    "CHECKSUM_MISMATCH",
    "DOCUMENT_VOIDED",
    "DRAFT_DISCARDED",
    "CORRESPONDENCE_RECORDED",
]


def _denver_tz():
    try:
        from zoneinfo import ZoneInfo

        tz = ZoneInfo(TIME_ZONE)
        datetime(2026, 7, 20, 15, 0, tzinfo=timezone.utc).astimezone(tz)
        return tz
    except Exception:  # pragma: no cover - fallback when tz data is absent
        return timezone(timedelta(hours=-6), "MDT")


DENVER_TZ = _denver_tz()
_CHECKSUM_RE = re.compile(r"^[0-9a-f]{64}$")
_CHECKSUM_LOOSE_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _parse_instant(value):
    """Parse an ISO 8601 instant that carries a UTC offset."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _parse_calendar_date(value):
    """Parse a strict YYYY-MM-DD America/Denver calendar date."""
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_bool(value) -> bool:
    return isinstance(value, bool)


def _is_str(value) -> bool:
    return isinstance(value, str)


def _denver_iso(moment: datetime) -> str:
    return moment.astimezone(DENVER_TZ).isoformat()


def _denver_date(moment: datetime) -> str:
    return moment.astimezone(DENVER_TZ).date().isoformat()


_ERROR_STATUS = {400: "INVALID_ARGUMENT", 404: "NOT_FOUND", 409: "FAILED_PRECONDITION"}


def _error(code: int, message: str, reason: str, location: str, location_type: str = "parameter"):
    return {
        "error": {
            "code": code,
            "message": message,
            "errors": [
                {
                    "domain": "global",
                    "reason": reason,
                    "message": message,
                    "locationType": location_type,
                    "location": location,
                }
            ],
            "status": _ERROR_STATUS.get(code, "FAILED_PRECONDITION"),
        }
    }


class ClientEngagement(BaseModel):
    engagement_code: str = Field(description="Shared engagement handle such as MP-2026.")
    client_name: str = Field(description="Client organisation name.")
    engagement_name: str = Field(description="Engagement title.")
    status: Literal["ACTIVE", "CLOSED"] = Field(
        description="ACTIVE engagements accept handoffs and filings; CLOSED engagements do not."
    )
    root_folder_id: str = Field(description="folder_id of the engagement root node.")
    created_at: str = Field(description="ISO 8601 instant with America/Denver offset.")


class ClientFolder(BaseModel):
    folder_id: str = Field(description="Local opaque folder identifier.")
    engagement_code: str = Field(description="Owning engagement.")
    name: str = Field(description="Segment name, or the full root path on the engagement root.")
    parent_folder_id: Optional[str] = Field(
        default=None, description="Parent folder_id; null on the engagement root node."
    )
    folder_path: str = Field(description="Slash-joined path from the engagement root.")
    status: FolderStatus = Field(description="ACTIVE or ARCHIVED.")
    created_at: str = Field(description="ISO 8601 instant with America/Denver offset.")


class CorrespondenceReference(BaseModel):
    correspondence_reference: str = Field(description="Local opaque identifier.")
    engagement_code: str = Field(description="Engagement the handoff belongs to.")
    message_reference: str = Field(description="MailDesk message identifier, stored verbatim.")
    attachment_reference: str = Field(description="MailDesk attachment identifier, stored verbatim.")
    subject_label: str = Field(description="Thread subject or label as recorded by the coordinator.")
    sender_name: str = Field(description="Sender named on the message.")
    client_document_number: str = Field(description="Client document number stated by the coordinator.")
    received_at: str = Field(description="Message instant with offset.")
    received_date: str = Field(description="America/Denver calendar date derived from received_at.")
    attachment_file_name: str = Field(description="Attachment file name as handed over.")
    attachment_content_type: ContentType = Field(description="Closed content type of the attachment.")
    attachment_size_bytes: int = Field(ge=1, description="Attachment size in bytes.")
    handoff_note: Optional[str] = Field(default=None, description="Coordinator's note.")
    supersedes_correspondence_reference: Optional[str] = Field(
        default=None, description="Earlier handoff this message corrects or withdraws."
    )
    recorded_at: str = Field(description="Instant the clerk recorded the handoff.")


class DocumentVersion(BaseModel):
    document_reference: str = Field(description="Owning document.")
    version_number: int = Field(ge=1, description="Contiguous version number, never reused.")
    file_name: str = Field(description="File name of this version's bytes.")
    content_type: ContentType = Field(description="Closed content type.")
    size_bytes: int = Field(gt=0, description="Byte size.")
    page_count: int = Field(ge=1, description="Page count.")
    checksum_algorithm: Literal["SHA-256"] = Field(default="SHA-256", description="Only SHA-256 is accepted.")
    checksum_value: str = Field(description="64 lowercase hexadecimal characters.")
    received_date: str = Field(description="America/Denver calendar date received.")
    filed_at: Optional[str] = Field(default=None, description="Instant this version entered the registry.")
    filed_note: Optional[str] = Field(default=None, description="Optional clerk note for the version.")
    source_message_reference: Optional[str] = Field(default=None, description="Message reference cited.")
    source_attachment_reference: Optional[str] = Field(default=None, description="Attachment reference cited.")
    replaces_version_number: Optional[int] = Field(default=None, description="Previous version superseded.")
    superseded_by_version_number: Optional[int] = Field(default=None, description="Later version, once added.")


class DocumentRecord(BaseModel):
    document_reference: str = Field(description="Stable local identifier, resolvable after void.")
    engagement_code: str = Field(description="Owning engagement.")
    folder_id: str = Field(description="Current folder.")
    folder_path: str = Field(description="Derived path of the current folder.")
    title: str = Field(description="Document title.")
    document_type_code: DocumentTypeCode = Field(description="Closed document type code.")
    client_document_number: str = Field(description="Client reference such as TAM-SC-014.")
    document_date: str = Field(description="America/Denver calendar date printed on the document.")
    effective_date: Optional[str] = Field(default=None, description="America/Denver effective date.")
    status: DocumentStatus = Field(description="DRAFT, FILED, VOID or DISCARDED.")
    current_version_number: int = Field(ge=1, description="Highest version number on the document.")
    first_filed_at: Optional[str] = Field(default=None, description="Instant the document first became FILED.")
    supersedes_document_reference: Optional[str] = Field(
        default=None, description="Earlier filed document this one replaces."
    )
    source_message_reference: Optional[str] = Field(default=None, description="Message reference cited by version 1.")
    source_attachment_reference: Optional[str] = Field(
        default=None, description="Attachment reference cited by version 1."
    )
    voided_at: Optional[str] = Field(default=None, description="Instant of the terminal void.")
    void_reason_code: Optional[VoidReasonCode] = Field(default=None, description="Closed void reason code.")
    void_note: Optional[str] = Field(default=None, description="Clerk's void note.")
    superseded_by_document_reference: Optional[str] = Field(
        default=None, description="Filed replacement that retires this one."
    )
    discarded_at: Optional[str] = Field(default=None, description="Instant an unfiled draft was abandoned.")
    discard_reason: Optional[str] = Field(default=None, description="Reason the draft was abandoned.")
    created_at: str = Field(description="Instant the draft was registered.")


class DocumentEvent(BaseModel):
    event_id: str = Field(description="Local opaque identifier.")
    document_reference: Optional[str] = Field(default=None, description="Document concerned; null for handoffs.")
    engagement_code: str = Field(description="Engagement scope of the event.")
    event_type: EventType = Field(description="Closed event type.")
    occurred_at: str = Field(description="Instant stamped from current_time.")
    actor: str = Field(description="The signed-in operator.")
    field_name: Optional[str] = Field(default=None, description="Field changed, when applicable.")
    previous_value: Optional[str] = Field(default=None, description="Value before the change, as text.")
    new_value: Optional[str] = Field(default=None, description="Value after the change, as text.")
    note: Optional[str] = Field(default=None, description="Free-text detail.")


def _seed_folder(folder_id, engagement_code, name, parent_folder_id, folder_path):
    return ClientFolder(
        folder_id=folder_id,
        engagement_code=engagement_code,
        name=name,
        parent_folder_id=parent_folder_id,
        folder_path=folder_path,
        status="ACTIVE",
        created_at="2026-07-01T09:00:00-06:00",
    )


def _opening_engagements() -> Dict[str, ClientEngagement]:
    rows = [
        ClientEngagement(
            engagement_code="MP-2026",
            client_name="Tamarack Utilities",
            engagement_name="Meter Portal Rollout",
            status="ACTIVE",
            root_folder_id="fld_0001",
            created_at="2026-07-01T09:00:00-06:00",
        ),
        ClientEngagement(
            engagement_code="CP-2027",
            client_name="Cache la Poudre Water District",
            engagement_name="Billing Conversion",
            status="ACTIVE",
            root_folder_id="fld_0007",
            created_at="2026-06-01T09:00:00-06:00",
        ),
        ClientEngagement(
            engagement_code="FR-2025",
            client_name="Front Range Transit Authority",
            engagement_name="Fleet Telemetry",
            status="CLOSED",
            root_folder_id="fld_0013",
            created_at="2025-11-03T09:00:00-07:00",
        ),
    ]
    return {row.engagement_code: row for row in rows}


def _opening_folders() -> Dict[str, ClientFolder]:
    rows = [
        _seed_folder("fld_0001", "MP-2026", "Tamarack Utilities/MP-2026", None, "Tamarack Utilities/MP-2026"),
        _seed_folder("fld_0002", "MP-2026", "Contracts", "fld_0001", "Tamarack Utilities/MP-2026/Contracts"),
        _seed_folder(
            "fld_0003", "MP-2026", "Scope changes", "fld_0002",
            "Tamarack Utilities/MP-2026/Contracts/Scope changes",
        ),
        _seed_folder(
            "fld_0004", "MP-2026", "Correspondence", "fld_0001",
            "Tamarack Utilities/MP-2026/Correspondence",
        ),
        _seed_folder("fld_0005", "MP-2026", "Deliverables", "fld_0001", "Tamarack Utilities/MP-2026/Deliverables"),
        _seed_folder("fld_0006", "MP-2026", "Meetings", "fld_0001", "Tamarack Utilities/MP-2026/Meetings"),
        _seed_folder(
            "fld_0007", "CP-2027", "Cache la Poudre Water District/CP-2027", None,
            "Cache la Poudre Water District/CP-2027",
        ),
        _seed_folder(
            "fld_0008", "CP-2027", "Contracts", "fld_0007",
            "Cache la Poudre Water District/CP-2027/Contracts",
        ),
        _seed_folder(
            "fld_0009", "CP-2027", "Scope changes", "fld_0008",
            "Cache la Poudre Water District/CP-2027/Contracts/Scope changes",
        ),
        _seed_folder(
            "fld_0010", "CP-2027", "Correspondence", "fld_0007",
            "Cache la Poudre Water District/CP-2027/Correspondence",
        ),
        _seed_folder(
            "fld_0011", "CP-2027", "Deliverables", "fld_0007",
            "Cache la Poudre Water District/CP-2027/Deliverables",
        ),
        _seed_folder(
            "fld_0012", "CP-2027", "Meetings", "fld_0007",
            "Cache la Poudre Water District/CP-2027/Meetings",
        ),
        _seed_folder(
            "fld_0013", "FR-2025", "Front Range Transit Authority/FR-2025", None,
            "Front Range Transit Authority/FR-2025",
        ),
        _seed_folder(
            "fld_0014", "FR-2025", "Contracts", "fld_0013",
            "Front Range Transit Authority/FR-2025/Contracts",
        ),
        _seed_folder(
            "fld_0015", "FR-2025", "Scope changes", "fld_0014",
            "Front Range Transit Authority/FR-2025/Contracts/Scope changes",
        ),
        _seed_folder(
            "fld_0016", "FR-2025", "Correspondence", "fld_0013",
            "Front Range Transit Authority/FR-2025/Correspondence",
        ),
        _seed_folder(
            "fld_0017", "FR-2025", "Deliverables", "fld_0013",
            "Front Range Transit Authority/FR-2025/Deliverables",
        ),
        _seed_folder(
            "fld_0018", "FR-2025", "Meetings", "fld_0013",
            "Front Range Transit Authority/FR-2025/Meetings",
        ),
    ]
    return {row.folder_id: row for row in rows}


def _opening_correspondence() -> Dict[str, CorrespondenceReference]:
    rows = [
        CorrespondenceReference(
            correspondence_reference="corr_0001",
            engagement_code="MP-2026",
            message_reference="msg_tam_20260702_0900",
            attachment_reference="att_tam_20260702_0900_pdf",
            subject_label="Tamarack / kickoff pack",
            sender_name="R. Sandoval, Tamarack Utilities",
            client_document_number="TAM-KO-002",
            received_at="2026-07-02T09:00:00-06:00",
            received_date="2026-07-02",
            attachment_file_name="TAM-KO-002.pdf",
            attachment_content_type="application/pdf",
            attachment_size_bytes=96400,
            handoff_note="Kickoff pack for the engagement file.",
            supersedes_correspondence_reference=None,
            recorded_at="2026-07-02T09:20:00-06:00",
        ),
        CorrespondenceReference(
            correspondence_reference="corr_0002",
            engagement_code="CP-2027",
            message_reference="msg_clp_20260616_1105",
            attachment_reference="att_clp_20260616_1105_pdf",
            subject_label="Cache la Poudre / signed contract",
            sender_name="M. Delgado, Cache la Poudre Water District",
            client_document_number="CLP-CT-001",
            received_at="2026-06-16T11:05:00-06:00",
            received_date="2026-06-16",
            attachment_file_name="CLP-CT-001.pdf",
            attachment_content_type="application/pdf",
            attachment_size_bytes=210455,
            handoff_note="Executed contract copy for filing.",
            supersedes_correspondence_reference=None,
            recorded_at="2026-06-16T11:30:00-06:00",
        ),
    ]
    return {row.correspondence_reference: row for row in rows}


def _opening_documents() -> Dict[str, DocumentRecord]:
    rows = [
        DocumentRecord(
            document_reference="doc_0001",
            engagement_code="MP-2026",
            folder_id="fld_0005",
            folder_path="Tamarack Utilities/MP-2026/Deliverables",
            title="Statement of work - Meter Portal Rollout",
            document_type_code="SOW",
            client_document_number="TAM-SOW-001",
            document_date="2026-06-15",
            effective_date="2026-06-22",
            status="FILED",
            current_version_number=1,
            first_filed_at="2026-07-01T09:30:00-06:00",
            supersedes_document_reference=None,
            source_message_reference=None,
            source_attachment_reference=None,
            created_at="2026-07-01T09:20:00-06:00",
        ),
        DocumentRecord(
            document_reference="doc_0002",
            engagement_code="MP-2026",
            folder_id="fld_0006",
            folder_path="Tamarack Utilities/MP-2026/Meetings",
            title="Kickoff meeting minutes - 2 July 2026",
            document_type_code="MEETING_MINUTES",
            client_document_number="TAM-MOM-003",
            document_date="2026-07-02",
            effective_date=None,
            status="FILED",
            current_version_number=1,
            first_filed_at="2026-07-02T10:00:00-06:00",
            supersedes_document_reference=None,
            source_message_reference=None,
            source_attachment_reference=None,
            created_at="2026-07-02T09:55:00-06:00",
        ),
        DocumentRecord(
            document_reference="doc_0003",
            engagement_code="MP-2026",
            folder_id="fld_0004",
            folder_path="Tamarack Utilities/MP-2026/Correspondence",
            title="Kickoff pack TAM-KO-002",
            document_type_code="CLIENT_CORRESPONDENCE",
            client_document_number="TAM-KO-002",
            document_date="2026-07-02",
            effective_date=None,
            status="FILED",
            current_version_number=1,
            first_filed_at="2026-07-02T09:25:00-06:00",
            supersedes_document_reference=None,
            source_message_reference="msg_tam_20260702_0900",
            source_attachment_reference="att_tam_20260702_0900_pdf",
            created_at="2026-07-02T09:21:00-06:00",
        ),
        DocumentRecord(
            document_reference="doc_0004",
            engagement_code="CP-2027",
            folder_id="fld_0008",
            folder_path="Cache la Poudre Water District/CP-2027/Contracts",
            title="Signed contract CLP-CT-001",
            document_type_code="CONTRACT",
            client_document_number="CLP-CT-001",
            document_date="2026-06-16",
            effective_date="2026-07-01",
            status="FILED",
            current_version_number=1,
            first_filed_at="2026-06-16T11:35:00-06:00",
            supersedes_document_reference=None,
            source_message_reference="msg_clp_20260616_1105",
            source_attachment_reference="att_clp_20260616_1105_pdf",
            created_at="2026-06-16T11:31:00-06:00",
        ),
        DocumentRecord(
            document_reference="doc_0005",
            engagement_code="FR-2025",
            folder_id="fld_0017",
            folder_path="Front Range Transit Authority/FR-2025/Deliverables",
            title="Fleet telemetry status report - June 2026",
            document_type_code="STATUS_REPORT",
            client_document_number="FTA-SR-004",
            document_date="2026-07-06",
            effective_date=None,
            status="FILED",
            current_version_number=1,
            first_filed_at="2026-07-06T14:00:00-06:00",
            supersedes_document_reference=None,
            source_message_reference=None,
            source_attachment_reference=None,
            created_at="2026-07-06T13:50:00-06:00",
        ),
    ]
    return {row.document_reference: row for row in rows}


def _opening_versions() -> Dict[str, DocumentVersion]:
    rows = [
        DocumentVersion(
            document_reference="doc_0001",
            version_number=1,
            file_name="TAM-SOW-001.pdf",
            content_type="application/pdf",
            size_bytes=512000,
            page_count=12,
            checksum_value="a1" * 32,
            received_date="2026-06-15",
            filed_at="2026-07-01T09:30:00-06:00",
        ),
        DocumentVersion(
            document_reference="doc_0002",
            version_number=1,
            file_name="TAM-MOM-003.pdf",
            content_type="application/pdf",
            size_bytes=88000,
            page_count=3,
            checksum_value="b2" * 32,
            received_date="2026-07-02",
            filed_at="2026-07-02T10:00:00-06:00",
        ),
        DocumentVersion(
            document_reference="doc_0003",
            version_number=1,
            file_name="TAM-KO-002.pdf",
            content_type="application/pdf",
            size_bytes=96400,
            page_count=5,
            checksum_value="c3" * 32,
            received_date="2026-07-02",
            filed_at="2026-07-02T09:25:00-06:00",
            source_message_reference="msg_tam_20260702_0900",
            source_attachment_reference="att_tam_20260702_0900_pdf",
        ),
        DocumentVersion(
            document_reference="doc_0004",
            version_number=1,
            file_name="CLP-CT-001.pdf",
            content_type="application/pdf",
            size_bytes=210455,
            page_count=18,
            checksum_value="d4" * 32,
            received_date="2026-06-16",
            filed_at="2026-06-16T11:35:00-06:00",
            source_message_reference="msg_clp_20260616_1105",
            source_attachment_reference="att_clp_20260616_1105_pdf",
        ),
        DocumentVersion(
            document_reference="doc_0005",
            version_number=1,
            file_name="FTA-SR-004.pdf",
            content_type="application/pdf",
            size_bytes=145000,
            page_count=6,
            checksum_value="e5" * 32,
            received_date="2026-07-06",
            filed_at="2026-07-06T14:00:00-06:00",
        ),
    ]
    return {f"{row.document_reference}|{row.version_number}": row for row in rows}


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T15:00:00+00:00", description="Runtime-owned instant.")
    engagements: Dict[str, ClientEngagement] = Field(default_factory=_opening_engagements)
    folders: Dict[str, ClientFolder] = Field(default_factory=_opening_folders)
    correspondence: Dict[str, CorrespondenceReference] = Field(default_factory=_opening_correspondence)
    documents: Dict[str, DocumentRecord] = Field(default_factory=_opening_documents)
    versions: Dict[str, DocumentVersion] = Field(default_factory=_opening_versions)
    events: Dict[str, DocumentEvent] = Field(default_factory=dict)
    corr_seq: int = 2
    doc_seq: int = 5
    evt_seq: int = 0


AUTHORING_POLICY = {
    "seed": ["/engagements", "/folders", "/correspondence", "/documents", "/versions", "/events"],
    "advance": ["/events"],
    "protected": [
        "/current_time",
        "/corr_seq",
        "/doc_seq",
        "/evt_seq",
        "/engagements/*/engagement_code",
        "/engagements/*/root_folder_id",
        "/folders/*/folder_id",
        "/documents/*/document_reference",
        "/documents/*/engagement_code",
        "/documents/*/created_at",
        "/correspondence/*/correspondence_reference",
        "/versions/*/document_reference",
        "/versions/*/version_number",
        "/events/*/event_id",
    ],
    "collections": {
        "/engagements": {"key": "engagement_code"},
        "/folders": {"key": "folder_id"},
        "/documents": {
            "key": "document_reference",
            "counter": "/doc_seq",
            "counter_prefix": "doc_",
            "counter_offset": 0,
        },
        "/correspondence": {
            "key": "correspondence_reference",
            "counter": "/corr_seq",
            "counter_prefix": "corr_",
            "counter_offset": 0,
        },
        "/events": {
            "key": "event_id",
            "counter": "/evt_seq",
            "counter_prefix": "evt_",
            "counter_offset": 0,
        },
    },
}


class FileRoom:
    """The records clerk's client-folder document registry for Ridgeline Project Office."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ clock
    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            parsed = datetime(2026, 7, 20, 15, 0, tzinfo=timezone.utc)
        return parsed

    def _now_iso(self) -> str:
        return _denver_iso(self._now())

    def _today(self) -> str:
        return _denver_date(self._now())

    # ------------------------------------------------------------- primitives
    def _check_page(self, limit, offset):
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _error(400, "limit must be an integer between 1 and 200.", "invalid", "limit")
        if not _is_int(offset) or offset < 0:
            return _error(400, "offset must be an integer of 0 or greater.", "invalid", "offset")
        return None

    def _alloc(self, counter_field: str, prefix: str, taken: List[str]) -> str:
        number = getattr(self.config, counter_field)
        while True:
            number += 1
            candidate = f"{prefix}{number:04d}"
            if candidate not in taken:
                break
        setattr(self.config, counter_field, number)
        return candidate

    def _version_of(self, document_reference: str, version_number: int):
        return self.config.versions.get(f"{document_reference}|{version_number}")

    def _current_version(self, document: DocumentRecord):
        return self._version_of(document.document_reference, document.current_version_number)

    def _doc_versions(self, document_reference: str) -> List[DocumentVersion]:
        rows = [v for v in self.config.versions.values() if v.document_reference == document_reference]
        rows.sort(key=lambda v: v.version_number)
        return rows

    def _path_of(self, folder: ClientFolder) -> str:
        if folder.parent_folder_id is None:
            return folder.folder_path
        parent = self.config.folders.get(folder.parent_folder_id)
        if parent is None:
            return folder.folder_path
        return f"{self._path_of(parent)}/{folder.name}"

    def _superseded_by(self, correspondence_reference: str) -> Optional[str]:
        rows = [
            c
            for c in self.config.correspondence.values()
            if c.supersedes_correspondence_reference == correspondence_reference
        ]
        rows.sort(key=lambda c: c.received_at)
        return rows[0].correspondence_reference if rows else None

    def _handoff_for(self, engagement_code: str, message_reference: Optional[str],
                     attachment_reference: Optional[str]):
        for record in self.config.correspondence.values():
            if record.engagement_code != engagement_code:
                continue
            if record.attachment_reference != attachment_reference:
                continue
            if message_reference is not None and record.message_reference != message_reference:
                continue
            return record
        return None

    def _append_event(self, document_reference, engagement_code, event_type,
                      field_name=None, previous_value=None, new_value=None, note=None) -> DocumentEvent:
        event_id = self._alloc("evt_seq", "evt_", list(self.config.events.keys()))
        event = DocumentEvent(
            event_id=event_id,
            document_reference=document_reference,
            engagement_code=engagement_code,
            event_type=event_type,
            occurred_at=self._now_iso(),
            actor=ACTOR,
            field_name=field_name,
            previous_value=previous_value,
            new_value=new_value,
            note=note,
        )
        self.config.events[event_id] = event
        return event

    # ------------------------------------------------------------ serializers
    def _version_dict(self, version: DocumentVersion) -> dict:
        return {
            "version_number": version.version_number,
            "file_name": version.file_name,
            "content_type": version.content_type,
            "size_bytes": version.size_bytes,
            "page_count": version.page_count,
            "checksum_algorithm": version.checksum_algorithm,
            "checksum_value": version.checksum_value,
            "received_date": version.received_date,
            "filed_at": version.filed_at,
            "filed_note": version.filed_note,
            "source_message_reference": version.source_message_reference,
            "source_attachment_reference": version.source_attachment_reference,
            "replaces_version_number": version.replaces_version_number,
            "superseded_by_version_number": version.superseded_by_version_number,
        }

    def _document_dict(self, document: DocumentRecord) -> dict:
        return {
            "document_reference": document.document_reference,
            "engagement_code": document.engagement_code,
            "folder_id": document.folder_id,
            "folder_path": document.folder_path,
            "title": document.title,
            "document_type_code": document.document_type_code,
            "client_document_number": document.client_document_number,
            "document_date": document.document_date,
            "effective_date": document.effective_date,
            "status": document.status,
            "current_version_number": document.current_version_number,
            "first_filed_at": document.first_filed_at,
            "source_message_reference": document.source_message_reference,
            "source_attachment_reference": document.source_attachment_reference,
            "supersedes_document_reference": document.supersedes_document_reference,
            "superseded_by_document_reference": document.superseded_by_document_reference,
            "voided_at": document.voided_at,
            "void_reason_code": document.void_reason_code,
            "void_note": document.void_note,
            "discarded_at": document.discarded_at,
            "discard_reason": document.discard_reason,
            "created_at": document.created_at,
            "current_version": self._version_dict(self._current_version(document)),
        }

    def _event_dict(self, event: DocumentEvent) -> dict:
        return {
            "event_id": event.event_id,
            "document_reference": event.document_reference,
            "engagement_code": event.engagement_code,
            "event_type": event.event_type,
            "occurred_at": event.occurred_at,
            "actor": event.actor,
            "field_name": event.field_name,
            "previous_value": event.previous_value,
            "new_value": event.new_value,
            "note": event.note,
        }

    def _correspondence_dict(self, record: CorrespondenceReference) -> dict:
        return {
            "correspondence_reference": record.correspondence_reference,
            "engagement_code": record.engagement_code,
            "message_reference": record.message_reference,
            "attachment_reference": record.attachment_reference,
            "subject_label": record.subject_label,
            "sender_name": record.sender_name,
            "client_document_number": record.client_document_number,
            "received_at": record.received_at,
            "received_date": record.received_date,
            "attachment_file_name": record.attachment_file_name,
            "attachment_content_type": record.attachment_content_type,
            "attachment_size_bytes": record.attachment_size_bytes,
            "handoff_note": record.handoff_note,
            "supersedes_correspondence_reference": record.supersedes_correspondence_reference,
            "superseded_by_correspondence_reference": self._superseded_by(record.correspondence_reference),
            "recorded_at": record.recorded_at,
        }

    # ------------------------------------------------------------ read tools
    @tool
    def get_registry_reference_data(self) -> dict:
        """Return the closed code catalogues and the office clock in one read.

        Returns:
            The time zone, the current instant rendered in America/Denver, today's
            Denver calendar date, the closed document type, status, folder status,
            void reason and content type catalogues, and the checksum algorithm and
            format every version must satisfy.
        """
        return {
            "time_zone": TIME_ZONE,
            "utc_offset": self._now().astimezone(DENVER_TZ).strftime("%z")[:3]
            + ":"
            + self._now().astimezone(DENVER_TZ).strftime("%z")[3:],
            "current_time": self._now_iso(),
            "current_local_date": self._today(),
            "document_type_codes": list(DOCUMENT_TYPE_CODES),
            "document_statuses": list(DOCUMENT_STATUSES),
            "folder_statuses": list(FOLDER_STATUSES),
            "void_reason_codes": list(VOID_REASON_CODES),
            "content_types": [dict(row) for row in CONTENT_TYPES],
            "checksum_algorithm": CHECKSUM_ALGORITHM,
            "checksum_format": "64 lowercase hexadecimal characters",
        }

    @tool
    def list_engagements(
        self,
        query: Optional[str] = None,
        engagement_code: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List client engagements by client or engagement name, or by exact code.

        Args:
            query: Case-insensitive substring matched against client_name and
                engagement_name, e.g. "Tamarack"; omit to list all engagements.
            engagement_code: Exact engagement code filter, e.g. MP-2026.
            limit: Maximum rows to return, 1-200; default 50.
            offset: Rows to skip before returning results; default 0.

        Returns:
            items of engagement rows with root_folder_id and folder and live document
            counts, plus total before paging and the limit and offset applied. An
            unmatched query returns an empty items array with total 0.
        """
        bad = self._check_page(limit, offset)
        if bad:
            return bad
        if query is not None and not _is_str(query):
            return _error(400, "query must be a string.", "invalid", "query")
        if engagement_code is not None and not _is_str(engagement_code):
            return _error(400, "engagement_code must be a string.", "invalid", "engagement_code")

        needle = query.lower() if isinstance(query, str) else None
        rows = []
        for engagement in self.config.engagements.values():
            if engagement_code is not None and engagement.engagement_code != engagement_code:
                continue
            if needle is not None:
                haystack = f"{engagement.client_name} {engagement.engagement_name}".lower()
                if needle not in haystack:
                    continue
            folder_count = sum(
                1 for f in self.config.folders.values() if f.engagement_code == engagement.engagement_code
            )
            document_count = sum(
                1
                for d in self.config.documents.values()
                if d.engagement_code == engagement.engagement_code and d.status == "FILED"
            )
            rows.append(
                {
                    "engagement_code": engagement.engagement_code,
                    "client_name": engagement.client_name,
                    "engagement_name": engagement.engagement_name,
                    "status": engagement.status,
                    "root_folder_id": engagement.root_folder_id,
                    "folder_count": folder_count,
                    "document_count": document_count,
                }
            )
        rows.sort(key=lambda row: row["engagement_code"])
        total = len(rows)
        return {
            "items": rows[offset:offset + limit],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def list_folders(
        self,
        engagement_code: str,
        path_prefix: Optional[str] = None,
        include_archived: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List one engagement's folder tree with folder_id and folder_path values.

        Args:
            engagement_code: Engagement whose tree to list, e.g. MP-2026; from
                list_engagements.
            path_prefix: Optional folder_path prefix filter, e.g.
                "Tamarack Utilities/MP-2026/Contracts".
            include_archived: Include ARCHIVED folders; default false.
            limit: Maximum rows, 1-200; default 50.
            offset: Rows to skip; default 0.

        Returns:
            items of folder rows ordered by folder_path with filed_document_count for
            documents filed directly in each folder, plus total, limit and offset.
        """
        if not _is_str(engagement_code) or not engagement_code:
            return _error(400, "engagement_code is required.", "invalid", "engagement_code")
        bad = self._check_page(limit, offset)
        if bad:
            return bad
        if path_prefix is not None and not _is_str(path_prefix):
            return _error(400, "path_prefix must be a string.", "invalid", "path_prefix")
        if not _is_bool(include_archived):
            return _error(400, "include_archived must be a boolean.", "invalid", "include_archived")
        if engagement_code not in self.config.engagements:
            return _error(404, f"Engagement not found: {engagement_code}.", "notFound", "engagement_code")

        rows = []
        for folder in self.config.folders.values():
            if folder.engagement_code != engagement_code:
                continue
            if folder.status == "ARCHIVED" and not include_archived:
                continue
            if path_prefix is not None and not folder.folder_path.startswith(path_prefix):
                continue
            rows.append(
                {
                    "folder_id": folder.folder_id,
                    "engagement_code": folder.engagement_code,
                    "name": folder.name,
                    "parent_folder_id": folder.parent_folder_id,
                    "folder_path": folder.folder_path,
                    "status": folder.status,
                    "filed_document_count": sum(
                        1
                        for d in self.config.documents.values()
                        if d.folder_id == folder.folder_id and d.status == "FILED"
                    ),
                }
            )
        rows.sort(key=lambda row: row["folder_path"])
        total = len(rows)
        return {
            "engagement_code": engagement_code,
            "items": rows[offset:offset + limit],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_folder(self, folder_id: str, limit: int = 50, offset: int = 0) -> dict:
        """Read one folder and the documents currently filed directly in it.

        Args:
            folder_id: Folder to read, e.g. fld_0003; from list_folders or
                get_document.
            limit: Maximum document rows, 1-200; default 50.
            offset: Rows to skip; default 0.

        Returns:
            The folder node plus documents carrying each FILED document's current
            version file name, page count, checksum and received date; drafts, voided
            and discarded documents are excluded. total counts before paging.
        """
        if not _is_str(folder_id) or not folder_id:
            return _error(400, "folder_id is required.", "invalid", "folder_id")
        bad = self._check_page(limit, offset)
        if bad:
            return bad
        folder = self.config.folders.get(folder_id)
        if folder is None:
            return _error(404, f"Folder not found: {folder_id}.", "notFound", "folder_id")

        rows = []
        for document in self.config.documents.values():
            if document.folder_id != folder_id or document.status != "FILED":
                continue
            version = self._current_version(document)
            rows.append(
                {
                    "document_reference": document.document_reference,
                    "title": document.title,
                    "document_type_code": document.document_type_code,
                    "client_document_number": document.client_document_number,
                    "document_date": document.document_date,
                    "effective_date": document.effective_date,
                    "current_version_number": document.current_version_number,
                    "file_name": version.file_name if version else None,
                    "page_count": version.page_count if version else None,
                    "checksum_value": version.checksum_value if version else None,
                    "received_date": version.received_date if version else None,
                    "filed_at": version.filed_at if version else None,
                }
            )
        rows.sort(key=lambda row: row["document_reference"])
        total = len(rows)
        return {
            "folder": {
                "folder_id": folder.folder_id,
                "engagement_code": folder.engagement_code,
                "name": folder.name,
                "parent_folder_id": folder.parent_folder_id,
                "folder_path": folder.folder_path,
                "status": folder.status,
                "created_at": folder.created_at,
            },
            "documents": rows[offset:offset + limit],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def record_correspondence(
        self,
        engagement_code: str,
        message_reference: str,
        attachment_reference: str,
        client_document_number: str,
        sender_name: str,
        subject_label: str,
        received_at: str,
        attachment_file_name: str,
        attachment_content_type: str,
        attachment_size_bytes: int,
        handoff_note: Optional[str] = None,
        supersedes_correspondence_reference: Optional[str] = None,
    ) -> dict:
        """Record the correspondence coordinator's handoff that authorises a filing.

        Args:
            engagement_code: Engagement the handoff belongs to, e.g. MP-2026; must be
                ACTIVE.
            message_reference: MailDesk message identifier, stored verbatim.
            attachment_reference: MailDesk attachment identifier, stored verbatim; every
                filing of this document must cite it.
            client_document_number: Client's own document number, e.g. TAM-SC-014.
            sender_name: Sender named on the message.
            subject_label: Thread subject or label.
            received_at: ISO 8601 instant with offset the message arrived, e.g.
                2026-07-17T15:12:00-06:00; must not be later than the current instant.
            attachment_file_name: Attachment file name, e.g. TAM-SC-014.pdf.
            attachment_content_type: One of the closed content types, e.g. application/pdf.
            attachment_size_bytes: Attachment size in bytes, greater than zero.
            handoff_note: Optional coordinator note, e.g. that it supersedes the unsigned
                3 July draft or withdraws the letter pending finance sign-off.
            supersedes_correspondence_reference: Earlier handoff this message corrects or
                withdraws; omit for a first handoff.

        Returns:
            The stored handoff with its correspondence_reference and derived received_date,
            plus created false when the same message and attachment were already recorded.
        """
        text_fields = {
            "engagement_code": engagement_code,
            "message_reference": message_reference,
            "attachment_reference": attachment_reference,
            "client_document_number": client_document_number,
            "sender_name": sender_name,
            "subject_label": subject_label,
            "attachment_file_name": attachment_file_name,
            "attachment_content_type": attachment_content_type,
            "received_at": received_at,
        }
        for name, value in text_fields.items():
            if not _is_str(value):
                return _error(400, f"{name} must be a string.", "invalid", name)
        if handoff_note is not None and not _is_str(handoff_note):
            return _error(400, "handoff_note must be a string.", "invalid", "handoff_note")
        if supersedes_correspondence_reference is not None and not _is_str(
            supersedes_correspondence_reference
        ):
            return _error(
                400,
                "supersedes_correspondence_reference must be a string.",
                "invalid",
                "supersedes_correspondence_reference",
            )
        if not _is_int(attachment_size_bytes) or attachment_size_bytes <= 0:
            return _error(
                400, "attachment_size_bytes must be an integer greater than zero.", "invalid",
                "attachment_size_bytes",
            )
        if attachment_content_type not in [row["content_type"] for row in CONTENT_TYPES]:
            return _error(
                400, "attachment_content_type is not one of the closed content types.", "invalid",
                "attachment_content_type",
            )
        engagement = self.config.engagements.get(engagement_code)
        if engagement is None:
            return _error(404, f"Engagement not found: {engagement_code}.", "notFound", "engagement_code")
        if engagement.status != "ACTIVE":
            return _error(
                409, f"Engagement {engagement_code} is CLOSED and accepts no new handoffs.", "failedPrecondition",
                "engagement_code",
            )
        moment = _parse_instant(received_at)
        if moment is None:
            return _error(
                400, "received_at must be an ISO 8601 instant with an offset.", "invalid", "received_at"
            )
        if moment > self._now():
            return _error(
                400, "received_at must not be later than the current instant.", "invalid", "received_at"
            )
        received_date = _denver_date(moment)

        for existing in self.config.correspondence.values():
            if (
                existing.engagement_code == engagement_code
                and existing.message_reference == message_reference
                and existing.attachment_reference == attachment_reference
            ):
                payload = self._correspondence_dict(existing)
                payload["created"] = False
                return payload

        predecessor = None
        if supersedes_correspondence_reference is not None:
            predecessor = self.config.correspondence.get(supersedes_correspondence_reference)
            if predecessor is None:
                return _error(
                    404,
                    f"Correspondence reference not found: {supersedes_correspondence_reference}.",
                    "notFound",
                    "supersedes_correspondence_reference",
                )
            if predecessor.engagement_code != engagement_code:
                return _error(
                    400, "The superseded handoff belongs to a different engagement.", "invalid",
                    "supersedes_correspondence_reference",
                )
            if self._superseded_by(predecessor.correspondence_reference) is not None:
                return _error(
                    409,
                    f"Handoff {predecessor.correspondence_reference} is already superseded.",
                    "failedPrecondition",
                    "supersedes_correspondence_reference",
                )
            prior_moment = _parse_instant(predecessor.received_at)
            if prior_moment is None or prior_moment >= moment:
                return _error(
                    400,
                    "received_at must be strictly later than the handoff it supersedes.",
                    "invalid",
                    "received_at",
                )

        reference = self._alloc("corr_seq", "corr_", list(self.config.correspondence.keys()))
        record = CorrespondenceReference(
            correspondence_reference=reference,
            engagement_code=engagement_code,
            message_reference=message_reference,
            attachment_reference=attachment_reference,
            subject_label=subject_label,
            sender_name=sender_name,
            client_document_number=client_document_number,
            received_at=received_at,
            received_date=received_date,
            attachment_file_name=attachment_file_name,
            attachment_content_type=attachment_content_type,
            attachment_size_bytes=attachment_size_bytes,
            handoff_note=handoff_note,
            supersedes_correspondence_reference=supersedes_correspondence_reference,
            recorded_at=self._now_iso(),
        )
        self.config.correspondence[reference] = record
        self._append_event(
            None,
            engagement_code,
            "CORRESPONDENCE_RECORDED",
            field_name="correspondence_reference",
            previous_value=None,
            new_value=reference,
            note=f"received_date {received_date}",
        )
        payload = self._correspondence_dict(record)
        payload["created"] = True
        return payload

    @tool
    def list_correspondence_references(
        self,
        engagement_code: str,
        client_document_number: Optional[str] = None,
        include_superseded: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List recorded correspondence handoffs for one engagement.

        Args:
            engagement_code: Engagement whose handoffs to list, e.g. MP-2026.
            client_document_number: Exact client document number filter, e.g. TAM-SC-014.
            include_superseded: Include handoffs already superseded by a later record;
                default true.
            limit: Maximum rows, 1-200; default 50.
            offset: Rows to skip; default 0.

        Returns:
            items ordered by received_at ascending, each with its message and attachment
            references and the superseded_by_correspondence_reference that shows a
            withdrawal or correction, plus total, limit and offset.
        """
        if not _is_str(engagement_code) or not engagement_code:
            return _error(400, "engagement_code is required.", "invalid", "engagement_code")
        bad = self._check_page(limit, offset)
        if bad:
            return bad
        if client_document_number is not None and not _is_str(client_document_number):
            return _error(
                400, "client_document_number must be a string.", "invalid", "client_document_number"
            )
        if not _is_bool(include_superseded):
            return _error(400, "include_superseded must be a boolean.", "invalid", "include_superseded")
        if engagement_code not in self.config.engagements:
            return _error(404, f"Engagement not found: {engagement_code}.", "notFound", "engagement_code")

        rows = []
        for record in self.config.correspondence.values():
            if record.engagement_code != engagement_code:
                continue
            if client_document_number is not None and record.client_document_number != client_document_number:
                continue
            payload = self._correspondence_dict(record)
            if not include_superseded and payload["superseded_by_correspondence_reference"] is not None:
                continue
            rows.append(payload)
        rows.sort(key=lambda row: (row["received_at"], row["correspondence_reference"]))
        total = len(rows)
        return {
            "items": rows[offset:offset + limit],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def search_documents(
        self,
        engagement_code: Optional[str] = None,
        folder_path: Optional[str] = None,
        path_prefix: bool = False,
        document_type_code: Optional[str] = None,
        client_document_number: Optional[str] = None,
        status: Optional[str] = None,
        checksum_value: Optional[str] = None,
        source_message_reference: Optional[str] = None,
        source_attachment_reference: Optional[str] = None,
        received_from: Optional[str] = None,
        received_to: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Search documents across engagements by folder, type, number, status or checksum.

        Args:
            engagement_code: Restrict to one engagement, e.g. MP-2026; must exist.
            folder_path: Folder path to match, e.g.
                Tamarack Utilities/MP-2026/Contracts/Scope changes.
            path_prefix: Treat folder_path as a prefix so subfolders match; default false.
            document_type_code: One of the closed document type codes.
            client_document_number: Exact client document number, e.g. TAM-SC-014.
            status: DRAFT, FILED, VOID or DISCARDED; omit for all statuses.
            checksum_value: 64 hex character SHA-256 matched against any version.
            source_message_reference: Match documents whose version cites this message.
            source_attachment_reference: Match documents whose version cites this attachment.
            received_from: Inclusive lower bound Denver calendar date for the current
                version's received_date, e.g. 2026-07-01.
            received_to: Inclusive upper bound Denver calendar date for the current
                version's received_date, e.g. 2026-07-31.
            limit: Maximum rows, 1-200; default 50.
            offset: Rows to skip; default 0.

        Returns:
            items ordered by document_reference ascending, each with folder_path, status and
            the current version's checksum, page count and received date, plus total before
            paging and the limit and offset applied.
        """
        bad = self._check_page(limit, offset)
        if bad:
            return bad
        if not _is_bool(path_prefix):
            return _error(400, "path_prefix must be a boolean.", "invalid", "path_prefix")
        for name, value in {
            "engagement_code": engagement_code,
            "folder_path": folder_path,
            "document_type_code": document_type_code,
            "client_document_number": client_document_number,
            "status": status,
            "checksum_value": checksum_value,
            "source_message_reference": source_message_reference,
            "source_attachment_reference": source_attachment_reference,
            "received_from": received_from,
            "received_to": received_to,
        }.items():
            if value is not None and not _is_str(value):
                return _error(400, f"{name} must be a string.", "invalid", name)
        if engagement_code is not None and engagement_code not in self.config.engagements:
            return _error(404, f"Engagement not found: {engagement_code}.", "notFound", "engagement_code")
        if document_type_code is not None and document_type_code not in DOCUMENT_TYPE_CODES:
            return _error(
                400, "document_type_code is not in the closed catalogue.", "invalid", "document_type_code"
            )
        if status is not None and status not in DOCUMENT_STATUSES:
            return _error(400, "status must be DRAFT, FILED, VOID or DISCARDED.", "invalid", "status")
        if checksum_value is not None and not _CHECKSUM_LOOSE_RE.match(checksum_value):
            return _error(
                400, "checksum_value must be 64 hexadecimal characters.", "invalid", "checksum_value"
            )
        bounds = {}
        for name, value in (("received_from", received_from), ("received_to", received_to)):
            if value is None:
                continue
            parsed = _parse_calendar_date(value)
            if parsed is None:
                return _error(400, f"{name} must be a YYYY-MM-DD calendar date.", "invalid", name)
            bounds[name] = parsed

        rows = []
        for document in self.config.documents.values():
            if engagement_code is not None and document.engagement_code != engagement_code:
                continue
            if folder_path is not None:
                if path_prefix:
                    if not document.folder_path.startswith(folder_path):
                        continue
                elif document.folder_path != folder_path:
                    continue
            if document_type_code is not None and document.document_type_code != document_type_code:
                continue
            if client_document_number is not None and document.client_document_number != client_document_number:
                continue
            if status is not None and document.status != status:
                continue
            versions = self._doc_versions(document.document_reference)
            if checksum_value is not None:
                needle = checksum_value.lower()
                if not any(v.checksum_value.lower() == needle for v in versions):
                    continue
            if source_message_reference is not None:
                if not any(v.source_message_reference == source_message_reference for v in versions):
                    continue
            if source_attachment_reference is not None:
                if not any(v.source_attachment_reference == source_attachment_reference for v in versions):
                    continue
            current = self._current_version(document)
            if bounds:
                if current is None:
                    continue
                current_date = _parse_calendar_date(current.received_date)
                if current_date is None:
                    continue
                if "received_from" in bounds and current_date < bounds["received_from"]:
                    continue
                if "received_to" in bounds and current_date > bounds["received_to"]:
                    continue
            rows.append(
                {
                    "document_reference": document.document_reference,
                    "engagement_code": document.engagement_code,
                    "folder_path": document.folder_path,
                    "title": document.title,
                    "document_type_code": document.document_type_code,
                    "client_document_number": document.client_document_number,
                    "status": document.status,
                    "current_version_number": document.current_version_number,
                    "checksum_value": current.checksum_value if current else None,
                    "page_count": current.page_count if current else None,
                    "received_date": current.received_date if current else None,
                    "filed_at": current.filed_at if current else None,
                }
            )
        rows.sort(key=lambda row: row["document_reference"])
        total = len(rows)
        return {
            "items": rows[offset:offset + limit],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    # ----------------------------------------------------------- write tools
    def _fact_error(self, file_name, content_type, size_bytes, page_count, checksum_value):
        if not _is_str(file_name) or not file_name.strip():
            return _error(400, "file_name is required.", "invalid", "file_name")
        if not _is_str(content_type) or content_type not in [r["content_type"] for r in CONTENT_TYPES]:
            return _error(400, "content_type is not one of the closed content types.", "invalid", "content_type")
        if not _is_int(size_bytes) or size_bytes <= 0:
            return _error(400, "size_bytes must be an integer greater than zero.", "invalid", "size_bytes")
        if not _is_int(page_count) or page_count < 1:
            return _error(400, "page_count must be an integer of at least 1.", "invalid", "page_count")
        if not _is_str(checksum_value) or not _CHECKSUM_RE.match(checksum_value):
            return _error(
                400,
                "checksum_value must be 64 lowercase hexadecimal characters.",
                "invalid",
                "checksum_value",
            )
        return None

    def _live_conflict(self, engagement_code, document_reference, checksum_value, client_document_number):
        """Return a conflicting FILED document, honouring the G2 duplicate rules.

        The checksum test covers every version of every other FILED non-void document
        in the engagement, so bytes that already exist under an earlier version cannot
        be filed a second time.
        """
        needle = checksum_value.lower() if checksum_value is not None else None
        for other in self.config.documents.values():
            if other.engagement_code != engagement_code or other.status != "FILED":
                continue
            if other.document_reference == document_reference:
                continue
            if needle is not None:
                for version in self._doc_versions(other.document_reference):
                    if version.checksum_value.lower() == needle:
                        return "checksum", other
            if (
                client_document_number is not None
                and other.client_document_number == client_document_number
            ):
                return "client_document_number", other
        return None, None

    @tool
    def register_document_draft(
        self,
        engagement_code: str,
        correspondence_reference: str,
        folder_id: str,
        title: str,
        document_type_code: str,
        client_document_number: str,
        document_date: str,
        file_name: str,
        content_type: str,
        size_bytes: int,
        page_count: int,
        checksum_value: str,
        received_date: str,
        effective_date: Optional[str] = None,
        filed_note: Optional[str] = None,
        supersedes_document_reference: Optional[str] = None,
    ) -> dict:
        """Register a DRAFT document for one recorded handoff, capturing version-1 file facts.

        Args:
            engagement_code: Engagement to file into, e.g. MP-2026; must be ACTIVE.
            correspondence_reference: Recorded handoff authorising this filing, e.g.
                corr_0003; it must not already be superseded by a later handoff.
            folder_id: Target folder in the same engagement and ACTIVE, e.g. fld_0003.
            title: Document title.
            document_type_code: One of the closed document type codes.
            client_document_number: Client reference, e.g. TAM-SC-014; must match the handoff.
            document_date: Denver calendar date printed on the document, e.g. 2026-07-17;
                not later than received_date.
            file_name: File name of the bytes, e.g. TAM-SC-014.pdf; must equal the handoff's
                attachment_file_name.
            content_type: Closed content type of the bytes; must equal the handoff's value.
            size_bytes: Byte size, greater than zero; must equal the handoff's size.
            page_count: Number of pages, at least 1.
            checksum_value: SHA-256 as 64 lowercase hexadecimal characters.
            received_date: Denver calendar date received; must equal the handoff's derived
                received_date.
            effective_date: Optional Denver calendar date the document takes effect, e.g.
                2026-07-20; may be in the future.
            filed_note: Optional note recorded on version 1.
            supersedes_document_reference: Optional FILED document in the same engagement
                that this one replaces.

        Returns:
            The DRAFT document with its document_reference, folder_path and version-1 summary
            whose filed_at is null; pass the reference to file_document or discard_draft.
        """
        for name, value in {
            "engagement_code": engagement_code,
            "correspondence_reference": correspondence_reference,
            "folder_id": folder_id,
            "title": title,
            "document_type_code": document_type_code,
            "client_document_number": client_document_number,
            "document_date": document_date,
            "received_date": received_date,
            "file_name": file_name,
            "content_type": content_type,
            "checksum_value": checksum_value,
        }.items():
            if not _is_str(value):
                return _error(400, f"{name} must be a string.", "invalid", name)
        for name, value in (
            ("effective_date", effective_date),
            ("filed_note", filed_note),
            ("supersedes_document_reference", supersedes_document_reference),
        ):
            if value is not None and not _is_str(value):
                return _error(400, f"{name} must be a string.", "invalid", name)
        bad = self._fact_error(file_name, content_type, size_bytes, page_count, checksum_value)
        if bad:
            return bad
        if document_type_code not in DOCUMENT_TYPE_CODES:
            return _error(
                400, "document_type_code is not in the closed catalogue.", "invalid", "document_type_code"
            )
        engagement = self.config.engagements.get(engagement_code)
        if engagement is None:
            return _error(404, f"Engagement not found: {engagement_code}.", "notFound", "engagement_code")
        if engagement.status != "ACTIVE":
            return _error(
                409, f"Engagement {engagement_code} is CLOSED and accepts no new drafts.",
                "failedPrecondition", "engagement_code",
            )
        handoff = self.config.correspondence.get(correspondence_reference)
        if handoff is None or handoff.engagement_code != engagement_code:
            return _error(
                404,
                f"Correspondence reference not found in {engagement_code}: {correspondence_reference}.",
                "notFound",
                "correspondence_reference",
            )
        successor = self._superseded_by(handoff.correspondence_reference)
        if successor is not None:
            return _error(
                409,
                f"Handoff {handoff.correspondence_reference} was superseded by {successor}; record a draft "
                "against the current handoff instead.",
                "failedPrecondition",
                "correspondence_reference",
            )
        folder = self.config.folders.get(folder_id)
        if folder is None:
            return _error(404, f"Folder not found: {folder_id}.", "notFound", "folder_id")
        if folder.engagement_code != engagement_code:
            return _error(
                400, f"Folder {folder_id} belongs to engagement {folder.engagement_code}.", "invalid",
                "folder_id",
            )
        if folder.status != "ACTIVE":
            return _error(409, f"Folder {folder_id} is ARCHIVED and accepts no filings.", "failedPrecondition", "folder_id")
        if client_document_number != handoff.client_document_number:
            return _error(
                400,
                "client_document_number must match the handoff value "
                f"{handoff.client_document_number}.",
                "invalid",
                "client_document_number",
            )
        if file_name != handoff.attachment_file_name:
            return _error(
                400, f"file_name must match the handoff attachment_file_name {handoff.attachment_file_name}.",
                "invalid", "file_name",
            )
        if content_type != handoff.attachment_content_type:
            return _error(
                400, "content_type must match the handoff attachment_content_type.", "invalid", "content_type"
            )
        if size_bytes != handoff.attachment_size_bytes:
            return _error(
                400, f"size_bytes must match the handoff attachment_size_bytes {handoff.attachment_size_bytes}.",
                "invalid", "size_bytes",
            )
        if received_date != handoff.received_date:
            return _error(
                400, f"received_date must equal the handoff received_date {handoff.received_date}.",
                "invalid", "received_date",
            )
        parsed_received = _parse_calendar_date(received_date)
        parsed_document = _parse_calendar_date(document_date)
        if parsed_document is None:
            return _error(400, "document_date must be a YYYY-MM-DD calendar date.", "invalid", "document_date")
        if parsed_received is None:
            return _error(400, "received_date must be a YYYY-MM-DD calendar date.", "invalid", "received_date")
        if parsed_document > parsed_received:
            return _error(
                400, "document_date must not be later than received_date.", "invalid", "document_date"
            )
        if parsed_received > _parse_calendar_date(self._today()):
            return _error(
                400, "received_date must not be later than today in America/Denver.", "invalid", "received_date"
            )
        if effective_date is not None:
            parsed_effective = _parse_calendar_date(effective_date)
            if parsed_effective is None:
                return _error(400, "effective_date must be a YYYY-MM-DD calendar date.", "invalid", "effective_date")
            if parsed_effective < parsed_document:
                return _error(
                    400, "effective_date must not precede document_date.", "invalid", "effective_date"
                )
        for other in self.config.documents.values():
            if other.engagement_code != engagement_code or other.status == "DISCARDED":
                continue
            if other.source_attachment_reference == handoff.attachment_reference:
                return _error(
                    409,
                    f"Attachment {handoff.attachment_reference} is already cited by document "
                    f"{other.document_reference}.",
                    "duplicate",
                    "correspondence_reference",
                )
        if supersedes_document_reference is not None:
            predecessor = self.config.documents.get(supersedes_document_reference)
            if predecessor is None or predecessor.engagement_code != engagement_code:
                return _error(
                    404,
                    f"Document not found in {engagement_code}: {supersedes_document_reference}.",
                    "notFound",
                    "supersedes_document_reference",
                )
            if predecessor.status != "FILED":
                return _error(
                    409,
                    f"Document {supersedes_document_reference} is {predecessor.status}; only a FILED document "
                    "can be superseded.",
                    "failedPrecondition",
                    "supersedes_document_reference",
                )

        reference = self._alloc("doc_seq", "doc_", list(self.config.documents.keys()))
        document = DocumentRecord(
            document_reference=reference,
            engagement_code=engagement_code,
            folder_id=folder.folder_id,
            folder_path=folder.folder_path,
            title=title,
            document_type_code=document_type_code,
            client_document_number=client_document_number,
            document_date=document_date,
            effective_date=effective_date,
            status="DRAFT",
            current_version_number=1,
            first_filed_at=None,
            supersedes_document_reference=supersedes_document_reference,
            source_message_reference=handoff.message_reference,
            source_attachment_reference=handoff.attachment_reference,
            created_at=self._now_iso(),
        )
        version = DocumentVersion(
            document_reference=reference,
            version_number=1,
            file_name=file_name,
            content_type=content_type,
            size_bytes=size_bytes,
            page_count=page_count,
            checksum_value=checksum_value,
            received_date=received_date,
            filed_at=None,
            filed_note=filed_note,
            source_message_reference=handoff.message_reference,
            source_attachment_reference=handoff.attachment_reference,
        )
        self.config.documents[reference] = document
        self.config.versions[f"{reference}|1"] = version
        self._append_event(
            reference,
            engagement_code,
            "DRAFT_REGISTERED",
            field_name=None,
            previous_value=None,
            new_value="DRAFT",
            note=correspondence_reference,
        )
        return self._document_dict(document)

    @tool
    def file_document(self, document_reference: str) -> dict:
        """Commit a registered draft to FILED so it appears in its folder listing.

        Args:
            document_reference: Draft to file, e.g. doc_0006; from
                register_document_draft or search_documents.

        Returns:
            The FILED document with first_filed_at, the stamped current version and its
            folder_path, ready to be cited downstream; the reference then resolves through
            get_document and get_folder.
        """
        if not _is_str(document_reference) or not document_reference:
            return _error(400, "document_reference is required.", "invalid", "document_reference")
        document = self.config.documents.get(document_reference)
        if document is None:
            return _error(404, f"Document not found: {document_reference}.", "notFound", "document_reference")
        if document.status != "DRAFT":
            return _error(
                409,
                f"Document {document_reference} is {document.status}; only a DRAFT can be filed.",
                "failedPrecondition",
                "document_reference",
            )
        folder = self.config.folders.get(document.folder_id)
        if folder is None or folder.status != "ACTIVE":
            return _error(
                409,
                f"Folder {document.folder_id} is not an active folder; move the draft before filing.",
                "failedPrecondition",
                "document_reference",
            )
        version = self._current_version(document)
        if version is None or version.filed_at is not None or not version.checksum_value:
            return _error(
                409,
                f"Document {document_reference} is missing its version-1 file facts.",
                "failedPrecondition",
                "document_reference",
            )
        handoff = self._handoff_for(
            document.engagement_code,
            document.source_message_reference,
            document.source_attachment_reference,
        )
        if handoff is None:
            return _error(
                409,
                f"The correspondence handoff authorising {document_reference} is no longer recorded.",
                "failedPrecondition",
                "document_reference",
            )
        successor = self._superseded_by(handoff.correspondence_reference)
        if successor is not None:
            return _error(
                409,
                f"The correspondence handoff {handoff.correspondence_reference} authorising this draft was "
                f"superseded by {successor}; discard the draft or register a new one.",
                "failedPrecondition",
                "document_reference",
            )
        if (
            handoff.attachment_file_name != version.file_name
            or handoff.attachment_content_type != version.content_type
            or handoff.attachment_size_bytes != version.size_bytes
            or handoff.received_date != version.received_date
        ):
            return _error(
                409,
                "Version 1 no longer matches the recorded handoff facts; register a new draft.",
                "failedPrecondition",
                "document_reference",
            )
        field, other = self._live_conflict(
            document.engagement_code, document.document_reference, version.checksum_value,
            document.client_document_number,
        )
        if field == "checksum":
            return _error(
                409,
                f"A filed document in {document.engagement_code} already has this SHA-256 checksum on one "
                f"of its versions: {other.document_reference}.",
                "duplicate",
                "document_reference",
            )
        if field == "client_document_number":
            return _error(
                409,
                f"A filed document in {document.engagement_code} already holds client document number "
                f"{document.client_document_number}: {other.document_reference}.",
                "duplicate",
                "document_reference",
            )

        stamp = self._now_iso()
        document.status = "FILED"
        document.first_filed_at = stamp
        version.filed_at = stamp
        self._append_event(
            document.document_reference,
            document.engagement_code,
            "DOCUMENT_FILED",
            field_name="status",
            previous_value="DRAFT",
            new_value="FILED",
            note=None,
        )
        return self._document_dict(document)

    @tool
    def add_document_version(
        self,
        document_reference: str,
        file_name: str,
        content_type: str,
        size_bytes: int,
        page_count: int,
        checksum_value: str,
        received_date: str,
        source_correspondence_reference: Optional[str] = None,
        filed_note: Optional[str] = None,
    ) -> dict:
        """Append a new numbered version to a FILED document, keeping earlier versions readable.

        Args:
            document_reference: Filed document to version, e.g. doc_0006.
            file_name: File name of the new bytes, e.g. TAM-SC-014_rescan.pdf.
            content_type: One of the closed content types.
            size_bytes: Byte size of the new file, greater than zero.
            page_count: Page count of the new file, at least 1.
            checksum_value: SHA-256 of the new bytes, 64 lowercase hex; must differ from
                every earlier version of this document and from every version of any other
                FILED document in the engagement.
            received_date: Denver calendar date the new bytes were received; not before
                version 1's received_date and not after today.
            source_correspondence_reference: Optional recorded handoff authorising this
                version; omit for the clerk's own rescan.
            filed_note: Optional note for the version, e.g. "clearer scan of page 2".

        Returns:
            The document reference, status and new current_version_number with every version
            in order, each carrying its checksum, page count, received date and supersession
            links.
        """
        for name, value in (
            ("document_reference", document_reference),
            ("file_name", file_name),
            ("content_type", content_type),
            ("checksum_value", checksum_value),
            ("received_date", received_date),
        ):
            if not _is_str(value):
                return _error(400, f"{name} must be a string.", "invalid", name)
        for name, value in (
            ("source_correspondence_reference", source_correspondence_reference),
            ("filed_note", filed_note),
        ):
            if value is not None and not _is_str(value):
                return _error(400, f"{name} must be a string.", "invalid", name)
        bad = self._fact_error(file_name, content_type, size_bytes, page_count, checksum_value)
        if bad:
            return bad
        document = self.config.documents.get(document_reference)
        if document is None:
            return _error(404, f"Document not found: {document_reference}.", "notFound", "document_reference")
        if document.status != "FILED":
            return _error(
                409,
                f"Document {document_reference} is {document.status}; only a FILED document gains versions.",
                "failedPrecondition",
                "document_reference",
            )
        engagement = self.config.engagements.get(document.engagement_code)
        if engagement is None or engagement.status != "ACTIVE":
            return _error(
                409, f"Engagement {document.engagement_code} is CLOSED and accepts no new versions.",
                "failedPrecondition", "document_reference",
            )
        versions = self._doc_versions(document_reference)
        for existing in versions:
            if existing.checksum_value == checksum_value:
                return _error(
                    409,
                    f"Version {existing.version_number} of {document_reference} already holds this SHA-256 "
                    "checksum; identical bytes are the same version.",
                    "duplicate",
                    "checksum_value",
                )
        field, other = self._live_conflict(
            document.engagement_code, document_reference, checksum_value, None
        )
        if field == "checksum":
            return _error(
                409,
                f"A filed document in {document.engagement_code} already has this SHA-256 checksum on one "
                f"of its versions: {other.document_reference}.",
                "duplicate",
                "checksum_value",
            )
        parsed_received = _parse_calendar_date(received_date)
        if parsed_received is None:
            return _error(400, "received_date must be a YYYY-MM-DD calendar date.", "invalid", "received_date")
        first = versions[0] if versions else None
        first_date = _parse_calendar_date(first.received_date) if first else None
        if first_date is not None and parsed_received < first_date:
            return _error(
                400,
                f"received_date must not precede version 1's received_date {first.received_date}.",
                "invalid",
                "received_date",
            )
        if parsed_received > _parse_calendar_date(self._today()):
            return _error(
                400, "received_date must not be later than today in America/Denver.", "invalid", "received_date"
            )
        document_date = _parse_calendar_date(document.document_date)
        if document_date is not None and parsed_received < document_date:
            return _error(
                400, f"received_date must not precede the document_date {document.document_date}.",
                "invalid", "received_date",
            )
        message_reference = None
        attachment_reference = None
        if source_correspondence_reference is not None:
            handoff = self.config.correspondence.get(source_correspondence_reference)
            if handoff is None or handoff.engagement_code != document.engagement_code:
                return _error(
                    404,
                    f"Correspondence reference not found in {document.engagement_code}: "
                    f"{source_correspondence_reference}.",
                    "notFound",
                    "source_correspondence_reference",
                )
            successor = self._superseded_by(handoff.correspondence_reference)
            if successor is not None:
                return _error(
                    409,
                    f"Handoff {handoff.correspondence_reference} was superseded by {successor}.",
                    "failedPrecondition",
                    "source_correspondence_reference",
                )
            if (
                handoff.attachment_file_name != file_name
                or handoff.attachment_content_type != content_type
                or handoff.attachment_size_bytes != size_bytes
                or handoff.received_date != received_date
            ):
                return _error(
                    400,
                    "The version's file name, content type, size and received date must match the recorded "
                    "handoff exactly.",
                    "invalid",
                    "source_correspondence_reference",
                )
            message_reference = handoff.message_reference
            attachment_reference = handoff.attachment_reference

        number = document.current_version_number + 1
        version = DocumentVersion(
            document_reference=document_reference,
            version_number=number,
            file_name=file_name,
            content_type=content_type,
            size_bytes=size_bytes,
            page_count=page_count,
            checksum_value=checksum_value,
            received_date=received_date,
            filed_at=self._now_iso(),
            filed_note=filed_note,
            source_message_reference=message_reference,
            source_attachment_reference=attachment_reference,
            replaces_version_number=document.current_version_number,
        )
        previous = self._version_of(document_reference, document.current_version_number)
        if previous is not None:
            previous.superseded_by_version_number = number
        self.config.versions[f"{document_reference}|{number}"] = version
        document.current_version_number = number
        self._append_event(
            document_reference,
            document.engagement_code,
            "VERSION_ADDED",
            field_name="current_version_number",
            previous_value=str(number - 1),
            new_value=str(number),
            note=filed_note,
        )
        return {
            "document_reference": document_reference,
            "status": document.status,
            "current_version_number": document.current_version_number,
            "versions": [self._version_dict(v) for v in self._doc_versions(document_reference)],
        }

    @tool
    def correct_document_version(
        self,
        document_reference: str,
        version_number: int,
        reason: str,
        page_count: Optional[int] = None,
        received_date: Optional[str] = None,
    ) -> dict:
        """Correct a version's page count or received date, with a mandatory reason.

        Args:
            document_reference: Document owning the version, e.g. doc_0006.
            version_number: Version to correct, at least 1.
            reason: Why the value is being corrected; stored on the event trail.
            page_count: Corrected page count, at least 1; omit to leave unchanged.
            received_date: Corrected Denver calendar date received, e.g. 2026-07-17; omit
                to leave unchanged.

        Returns:
            The corrected version with its immutable checksum, size and file name plus a
            corrections array of before and after values; the stored handoff is untouched.
        """
        if not _is_str(document_reference) or not document_reference:
            return _error(400, "document_reference is required.", "invalid", "document_reference")
        if not _is_str(reason) or not reason.strip():
            return _error(400, "reason is required.", "invalid", "reason")
        if not _is_int(version_number) or version_number < 1:
            return _error(400, "version_number must be an integer of at least 1.", "invalid", "version_number")
        if page_count is None and received_date is None:
            return _error(
                400, "Supply page_count or received_date to correct.", "invalid", "page_count"
            )
        document = self.config.documents.get(document_reference)
        if document is None:
            return _error(404, f"Document not found: {document_reference}.", "notFound", "document_reference")
        if document.status not in ("DRAFT", "FILED"):
            return _error(
                409,
                f"Document {document_reference} is {document.status}; its versions can no longer be corrected.",
                "failedPrecondition",
                "document_reference",
            )
        version = self._version_of(document_reference, version_number)
        if version is None:
            return _error(
                404, f"Version {version_number} not found on {document_reference}.", "notFound", "version_number"
            )
        new_page_count = version.page_count
        if page_count is not None:
            if not _is_int(page_count) or page_count < 1:
                return _error(400, "page_count must be an integer of at least 1.", "invalid", "page_count")
            new_page_count = page_count
        new_received_date = version.received_date
        if received_date is not None:
            if not _is_str(received_date):
                return _error(400, "received_date must be a string.", "invalid", "received_date")
            parsed = _parse_calendar_date(received_date)
            if parsed is None:
                return _error(400, "received_date must be a YYYY-MM-DD calendar date.", "invalid", "received_date")
            if parsed > _parse_calendar_date(self._today()):
                return _error(
                    400, "received_date must not be later than today in America/Denver.", "invalid", "received_date"
                )
            document_date = _parse_calendar_date(document.document_date)
            if document_date is not None and parsed < document_date:
                return _error(
                    400, f"received_date must not precede the document_date {document.document_date}.",
                    "invalid", "received_date",
                )
            first = self._version_of(document_reference, 1)
            first_date = _parse_calendar_date(first.received_date) if first else None
            if version_number > 1 and first_date is not None and parsed < first_date:
                return _error(
                    400,
                    f"received_date must not precede version 1's received_date {first.received_date}.",
                    "invalid",
                    "received_date",
                )
            new_received_date = received_date
        if new_page_count == version.page_count and new_received_date == version.received_date:
            return _error(
                400, "The supplied values match the stored version; nothing to correct.", "invalid", "page_count"
            )

        corrections = []
        stamp = self._now_iso()
        if new_page_count != version.page_count:
            previous = version.page_count
            version.page_count = new_page_count
            self._append_event(
                document_reference,
                document.engagement_code,
                "METADATA_CORRECTED",
                field_name="page_count",
                previous_value=str(previous),
                new_value=str(new_page_count),
                note=reason,
            )
            corrections.append(
                {
                    "field_name": "page_count",
                    "previous_value": str(previous),
                    "new_value": str(new_page_count),
                    "reason": reason,
                    "occurred_at": stamp,
                }
            )
        if new_received_date != version.received_date:
            previous = version.received_date
            version.received_date = new_received_date
            self._append_event(
                document_reference,
                document.engagement_code,
                "METADATA_CORRECTED",
                field_name="received_date",
                previous_value=previous,
                new_value=new_received_date,
                note=reason,
            )
            corrections.append(
                {
                    "field_name": "received_date",
                    "previous_value": previous,
                    "new_value": new_received_date,
                    "reason": reason,
                    "occurred_at": stamp,
                }
            )
        payload = self._version_dict(version)
        payload["document_reference"] = document_reference
        payload["corrections"] = corrections
        return payload

    @tool
    def correct_document_metadata(
        self,
        document_reference: str,
        reason: str,
        title: Optional[str] = None,
        document_type_code: Optional[str] = None,
        client_document_number: Optional[str] = None,
        document_date: Optional[str] = None,
        effective_date: Optional[str] = None,
        filed_note: Optional[str] = None,
    ) -> dict:
        """Correct a document's descriptive metadata, eventing each before and after value.

        Args:
            document_reference: Document to correct, e.g. doc_0006.
            reason: Why the metadata is being corrected; stored on the event trail.
            title: Corrected title; omit to leave unchanged.
            document_type_code: Corrected closed document type code; omit to leave unchanged.
            client_document_number: Corrected client reference, e.g. TAM-SC-014; unique among
                FILED documents in the engagement.
            document_date: Corrected Denver calendar date printed on the document; not later
                than the current version's received_date.
            effective_date: Corrected Denver effective date; may be in the future.
            filed_note: Corrected note on the current version; omit to leave unchanged.

        Returns:
            The updated document summary with its status and folder_path plus a corrections
            array of changed fields, their previous and new values, and the reason.
        """
        if not _is_str(document_reference) or not document_reference:
            return _error(400, "document_reference is required.", "invalid", "document_reference")
        if not _is_str(reason) or not reason.strip():
            return _error(400, "reason is required.", "invalid", "reason")
        supplied = {
            "title": title,
            "document_type_code": document_type_code,
            "client_document_number": client_document_number,
            "document_date": document_date,
            "effective_date": effective_date,
            "filed_note": filed_note,
        }
        if all(value is None for value in supplied.values()):
            return _error(400, "Supply at least one editable field to correct.", "invalid", "title")
        for name, value in supplied.items():
            if value is not None and not _is_str(value):
                return _error(400, f"{name} must be a string.", "invalid", name)
        document = self.config.documents.get(document_reference)
        if document is None:
            return _error(404, f"Document not found: {document_reference}.", "notFound", "document_reference")
        if document.status not in ("DRAFT", "FILED"):
            return _error(
                409,
                f"Document {document_reference} is {document.status}; its metadata can no longer be corrected.",
                "failedPrecondition",
                "document_reference",
            )
        if document_type_code is not None and document_type_code not in DOCUMENT_TYPE_CODES:
            return _error(
                400, "document_type_code is not in the closed catalogue.", "invalid", "document_type_code"
            )
        current = self._current_version(document)
        new_document_date = document.document_date
        if document_date is not None:
            parsed = _parse_calendar_date(document_date)
            if parsed is None:
                return _error(400, "document_date must be a YYYY-MM-DD calendar date.", "invalid", "document_date")
            if current is not None:
                received = _parse_calendar_date(current.received_date)
                if received is not None and parsed > received:
                    return _error(
                        400,
                        f"document_date must not be later than the current version's received_date "
                        f"{current.received_date}.",
                        "invalid",
                        "document_date",
                    )
            new_document_date = document_date
        if effective_date is not None:
            parsed_effective = _parse_calendar_date(effective_date)
            if parsed_effective is None:
                return _error(400, "effective_date must be a YYYY-MM-DD calendar date.", "invalid", "effective_date")
            base = _parse_calendar_date(new_document_date)
            if base is not None and parsed_effective < base:
                return _error(
                    400, "effective_date must not precede document_date.", "invalid", "effective_date"
                )
        if client_document_number is not None:
            for other in self.config.documents.values():
                if other.engagement_code != document.engagement_code or other.status != "FILED":
                    continue
                if other.document_reference == document_reference:
                    continue
                if other.client_document_number == client_document_number:
                    return _error(
                        409,
                        f"Filed document {other.document_reference} already holds client document number "
                        f"{client_document_number}.",
                        "duplicate",
                        "client_document_number",
                    )

        corrections = []
        stamp = self._now_iso()
        updates = [
            ("title", title),
            ("document_type_code", document_type_code),
            ("client_document_number", client_document_number),
            ("document_date", document_date),
            ("effective_date", effective_date),
        ]
        for field_name, value in updates:
            if value is None:
                continue
            previous = getattr(document, field_name)
            if previous == value:
                continue
            setattr(document, field_name, value)
            self._append_event(
                document_reference,
                document.engagement_code,
                "METADATA_CORRECTED",
                field_name=field_name,
                previous_value=previous,
                new_value=value,
                note=reason,
            )
            corrections.append(
                {
                    "field_name": field_name,
                    "previous_value": previous,
                    "new_value": value,
                    "reason": reason,
                    "occurred_at": stamp,
                }
            )
        if filed_note is not None and current is not None and current.filed_note != filed_note:
            previous = current.filed_note
            current.filed_note = filed_note
            self._append_event(
                document_reference,
                document.engagement_code,
                "METADATA_CORRECTED",
                field_name="filed_note",
                previous_value=previous,
                new_value=filed_note,
                note=reason,
            )
            corrections.append(
                {
                    "field_name": "filed_note",
                    "previous_value": previous,
                    "new_value": filed_note,
                    "reason": reason,
                    "occurred_at": stamp,
                }
            )
        if not corrections:
            return _error(400, "The supplied values match the stored document; nothing to correct.", "invalid", "title")
        payload = self._document_dict(document)
        payload["corrections"] = corrections
        return payload

    @tool
    def move_document(self, document_reference: str, folder_id: str, reason: str) -> dict:
        """Move a document to another folder inside its own engagement.

        Args:
            document_reference: Document to relocate, e.g. doc_0006; its engagement must be
                ACTIVE.
            folder_id: Destination folder in the same engagement and ACTIVE, e.g. fld_0003.
            reason: Why the document is being moved; stored on the event trail.

        Returns:
            The previous and new folder_id and folder_path with the unchanged
            current_version_number and the moved_at instant; the new folder_path is the
            value handed to the channel reply, task card and wiki block.
        """
        if not _is_str(document_reference) or not document_reference:
            return _error(400, "document_reference is required.", "invalid", "document_reference")
        if not _is_str(folder_id) or not folder_id:
            return _error(400, "folder_id is required.", "invalid", "folder_id")
        if not _is_str(reason) or not reason.strip():
            return _error(400, "reason is required.", "invalid", "reason")
        document = self.config.documents.get(document_reference)
        if document is None:
            return _error(404, f"Document not found: {document_reference}.", "notFound", "document_reference")
        if document.status not in ("DRAFT", "FILED"):
            return _error(
                409,
                f"Document {document_reference} is {document.status}; it can no longer be moved.",
                "failedPrecondition",
                "document_reference",
            )
        engagement = self.config.engagements.get(document.engagement_code)
        if engagement is None:
            return _error(
                409,
                f"Engagement {document.engagement_code} is not recorded; the document cannot be moved.",
                "failedPrecondition",
                "document_reference",
            )
        if engagement.status != "ACTIVE":
            return _error(
                409,
                f"Engagement {document.engagement_code} is {engagement.status} and accepts no moves.",
                "failedPrecondition",
                "document_reference",
            )
        folder = self.config.folders.get(folder_id)
        if folder is None:
            return _error(404, f"Folder not found: {folder_id}.", "notFound", "folder_id")
        if folder.engagement_code != document.engagement_code:
            return _error(
                400,
                f"Folder {folder_id} belongs to engagement {folder.engagement_code}; a document never moves "
                "across engagements.",
                "invalid",
                "folder_id",
            )
        if folder.status != "ACTIVE":
            return _error(409, f"Folder {folder_id} is ARCHIVED.", "failedPrecondition", "folder_id")
        if folder.folder_id == document.folder_id:
            return _error(
                400, f"Document {document_reference} is already in folder {folder_id}.", "invalid", "folder_id"
            )
        previous_folder_id = document.folder_id
        previous_path = document.folder_path
        new_path = self._path_of(folder)
        document.folder_id = folder.folder_id
        document.folder_path = new_path
        stamp = self._now_iso()
        self._append_event(
            document_reference,
            document.engagement_code,
            "DOCUMENT_MOVED",
            field_name="folder_path",
            previous_value=previous_path,
            new_value=new_path,
            note=reason,
        )
        return {
            "document_reference": document_reference,
            "status": document.status,
            "previous_folder_id": previous_folder_id,
            "previous_folder_path": previous_path,
            "folder_id": document.folder_id,
            "folder_path": document.folder_path,
            "current_version_number": document.current_version_number,
            "moved_at": stamp,
        }

    @tool
    def discard_draft(self, document_reference: str, reason: str) -> dict:
        """Abandon an unfiled draft so nothing enters a folder listing.

        Args:
            document_reference: Draft to abandon, e.g. doc_0006; from
                register_document_draft.
            reason: Why the draft is abandoned, e.g. "client withdrew TAM-SC-014 pending
                finance sign-off"; readable through get_document.

        Returns:
            The discarded document reference with its DISCARDED status, discarded_at,
            discard_reason and visible_in_listing false; its client document number and
            attachment are released for a later correct filing.
        """
        if not _is_str(document_reference) or not document_reference:
            return _error(400, "document_reference is required.", "invalid", "document_reference")
        if not _is_str(reason) or not reason.strip():
            return _error(400, "reason is required.", "invalid", "reason")
        document = self.config.documents.get(document_reference)
        if document is None:
            return _error(404, f"Document not found: {document_reference}.", "notFound", "document_reference")
        if document.status != "DRAFT":
            return _error(
                409,
                f"Document {document_reference} is {document.status}; only a DRAFT can be discarded.",
                "failedPrecondition",
                "document_reference",
            )
        stamp = self._now_iso()
        document.status = "DISCARDED"
        document.discarded_at = stamp
        document.discard_reason = reason
        self._append_event(
            document_reference,
            document.engagement_code,
            "DRAFT_DISCARDED",
            field_name="status",
            previous_value="DRAFT",
            new_value="DISCARDED",
            note=reason,
        )
        return {
            "document_reference": document_reference,
            "engagement_code": document.engagement_code,
            "status": document.status,
            "discarded_at": document.discarded_at,
            "discard_reason": document.discard_reason,
            "current_version_number": document.current_version_number,
            "visible_in_listing": False,
        }

    @tool
    def void_document(
        self,
        document_reference: str,
        void_reason_code: str,
        void_note: str,
        superseded_by_document_reference: Optional[str] = None,
    ) -> dict:
        """Retire a filed document, keeping its reference and every version readable.

        Args:
            document_reference: Filed document to retire, e.g. doc_0006.
            void_reason_code: One of FILED_IN_ERROR, WRONG_ENGAGEMENT, DUPLICATE_SCAN,
                SUPERSEDED_BY_SIGNED_VERSION, CLIENT_WITHDREW, ILLEGIBLE_SCAN.
            void_note: Explanation kept readable after the document leaves the listing.
            superseded_by_document_reference: Optional FILED, non-void replacement document
                in the same engagement.

        Returns:
            The VOID document with voided_at, its reason and note, the replacement link and
            versions_still_readable, plus visible_in_listing false; get_document still
            resolves the reference.
        """
        if not _is_str(document_reference) or not document_reference:
            return _error(400, "document_reference is required.", "invalid", "document_reference")
        if not _is_str(void_reason_code) or void_reason_code not in VOID_REASON_CODES:
            return _error(
                400, "void_reason_code is not in the closed catalogue.", "invalid", "void_reason_code"
            )
        if not _is_str(void_note) or not void_note.strip():
            return _error(400, "void_note is required.", "invalid", "void_note")
        if superseded_by_document_reference is not None and not _is_str(superseded_by_document_reference):
            return _error(
                400, "superseded_by_document_reference must be a string.", "invalid",
                "superseded_by_document_reference",
            )
        document = self.config.documents.get(document_reference)
        if document is None:
            return _error(404, f"Document not found: {document_reference}.", "notFound", "document_reference")
        if document.status != "FILED":
            return _error(
                409,
                f"Document {document_reference} is {document.status}; only a FILED document can be voided "
                "and void is terminal.",
                "failedPrecondition",
                "document_reference",
            )
        if superseded_by_document_reference is not None:
            replacement = self.config.documents.get(superseded_by_document_reference)
            if replacement is None or replacement.engagement_code != document.engagement_code:
                return _error(
                    404,
                    f"Document not found in {document.engagement_code}: "
                    f"{superseded_by_document_reference}.",
                    "notFound",
                    "superseded_by_document_reference",
                )
            if replacement.status != "FILED" or replacement.document_reference == document_reference:
                return _error(
                    409,
                    "The replacement must be a different FILED document in the same engagement.",
                    "failedPrecondition",
                    "superseded_by_document_reference",
                )
        stamp = self._now_iso()
        document.status = "VOID"
        document.voided_at = stamp
        document.void_reason_code = void_reason_code
        document.void_note = void_note
        document.superseded_by_document_reference = superseded_by_document_reference
        self._append_event(
            document_reference,
            document.engagement_code,
            "DOCUMENT_VOIDED",
            field_name="status",
            previous_value="FILED",
            new_value="VOID",
            note=f"{void_reason_code}: {void_note}",
        )
        return {
            "document_reference": document_reference,
            "engagement_code": document.engagement_code,
            "status": document.status,
            "folder_path": document.folder_path,
            "voided_at": document.voided_at,
            "void_reason_code": document.void_reason_code,
            "void_note": document.void_note,
            "superseded_by_document_reference": document.superseded_by_document_reference,
            "current_version_number": document.current_version_number,
            "versions_still_readable": len(self._doc_versions(document_reference)),
            "visible_in_listing": False,
        }

    @tool
    def verify_document_checksum(
        self,
        document_reference: str,
        checksum_value: str,
        version_number: Optional[int] = None,
    ) -> dict:
        """Compare a recomputed SHA-256 against the value stored on one version.

        Args:
            document_reference: Document whose version to verify, e.g. doc_0006.
            checksum_value: The recomputed SHA-256 as 64 hexadecimal characters; compared
                case-insensitively with the stored value.
            version_number: Version to verify, at least 1; defaults to the current version.

        Returns:
            The MATCH or MISMATCH result with the recorded and supplied checksums and, on a
            mismatch, guidance to re-file; the stored checksum is never rewritten.
        """
        if not _is_str(document_reference) or not document_reference:
            return _error(400, "document_reference is required.", "invalid", "document_reference")
        if not _is_str(checksum_value) or not _CHECKSUM_LOOSE_RE.match(checksum_value):
            return _error(
                400, "checksum_value must be 64 hexadecimal characters.", "invalid", "checksum_value"
            )
        if version_number is not None and (not _is_int(version_number) or version_number < 1):
            return _error(400, "version_number must be an integer of at least 1.", "invalid", "version_number")
        document = self.config.documents.get(document_reference)
        if document is None:
            return _error(404, f"Document not found: {document_reference}.", "notFound", "document_reference")
        target = version_number if version_number is not None else document.current_version_number
        version = self._version_of(document_reference, target)
        if version is None:
            return _error(
                404, f"Version {target} not found on {document_reference}.", "notFound", "version_number"
            )
        supplied = checksum_value.lower()
        matched = supplied == version.checksum_value.lower()
        stamp = self._now_iso()
        self._append_event(
            document_reference,
            document.engagement_code,
            "CHECKSUM_VERIFIED" if matched else "CHECKSUM_MISMATCH",
            field_name="checksum_value",
            previous_value=version.checksum_value,
            new_value=supplied,
            note=f"version {target}",
        )
        return {
            "document_reference": document_reference,
            "version_number": version.version_number,
            "result": "MATCH" if matched else "MISMATCH",
            "checksum_algorithm": version.checksum_algorithm,
            "recorded_checksum_value": version.checksum_value,
            "supplied_checksum_value": supplied,
            "verified_at": stamp,
            "guidance": None
            if matched
            else "Stored checksum was not changed. Re-file the correct bytes with add_document_version.",
        }

    @tool
    def get_document(self, document_reference: str, include_events: bool = True) -> dict:
        """Read one document in full, including voided and discarded records.

        Args:
            document_reference: Document to read, e.g. doc_0006; from get_folder,
                search_documents or an upstream citation.
            include_events: Include the document's event trail newest first; default true.

        Returns:
            The document with client_name, folder_path, status, supersession and void or
            discard metadata, the current_version summary and every version in order, plus
            its events; the reference stays resolvable after a void.
        """
        if not _is_str(document_reference) or not document_reference:
            return _error(400, "document_reference is required.", "invalid", "document_reference")
        if not _is_bool(include_events):
            return _error(400, "include_events must be a boolean.", "invalid", "include_events")
        document = self.config.documents.get(document_reference)
        if document is None:
            return _error(404, f"Document not found: {document_reference}.", "notFound", "document_reference")
        payload = self._document_dict(document)
        engagement = self.config.engagements.get(document.engagement_code)
        payload["client_name"] = engagement.client_name if engagement else None
        payload["versions"] = [self._version_dict(v) for v in self._doc_versions(document_reference)]
        events = []
        if include_events:
            rows = [
                e
                for e in self.config.events.values()
                if e.document_reference == document_reference
            ]
            rows.sort(key=lambda e: (e.occurred_at, e.event_id), reverse=True)
            events = [self._event_dict(e) for e in rows]
        payload["events"] = events
        return payload

    @tool
    def get_document_version(self, document_reference: str, version_number: int) -> dict:
        """Read one immutable version by document and version number.

        Args:
            document_reference: Document owning the version, e.g. doc_0006.
            version_number: Version to read, at least 1; from get_document versions.

        Returns:
            The version with its file name, content type, size, page count, checksum,
            received date, provenance references, supersession links and is_current_version
            flag; superseded versions are returned normally.
        """
        if not _is_str(document_reference) or not document_reference:
            return _error(400, "document_reference is required.", "invalid", "document_reference")
        if not _is_int(version_number) or version_number < 1:
            return _error(400, "version_number must be an integer of at least 1.", "invalid", "version_number")
        document = self.config.documents.get(document_reference)
        if document is None:
            return _error(404, f"Document not found: {document_reference}.", "notFound", "document_reference")
        version = self._version_of(document_reference, version_number)
        if version is None:
            return _error(
                404, f"Version {version_number} not found on {document_reference}.", "notFound", "version_number"
            )
        payload = self._version_dict(version)
        payload["document_reference"] = document_reference
        payload["engagement_code"] = document.engagement_code
        payload["folder_path"] = document.folder_path
        payload["is_current_version"] = version_number == document.current_version_number
        return payload

    @tool
    def list_document_events(
        self,
        document_reference: Optional[str] = None,
        engagement_code: Optional[str] = None,
        event_type: Optional[str] = None,
        occurred_from: Optional[str] = None,
        occurred_to: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the append-only audit trail by document, engagement or event type.

        Args:
            document_reference: Restrict to one document, e.g. doc_0006.
            engagement_code: Restrict to one engagement, e.g. MP-2026.
            event_type: One of DRAFT_REGISTERED, VERSION_ADDED, DOCUMENT_FILED,
                METADATA_CORRECTED, DOCUMENT_MOVED, CHECKSUM_VERIFIED, CHECKSUM_MISMATCH,
                DOCUMENT_VOIDED, DRAFT_DISCARDED, CORRESPONDENCE_RECORDED.
            occurred_from: Inclusive lower bound instant, e.g. 2026-07-20T00:00:00-06:00.
            occurred_to: Inclusive upper bound instant, e.g. 2026-07-20T23:59:59-06:00.
            limit: Maximum rows, 1-200; default 50.
            offset: Rows to skip; default 0.

        Returns:
            items ordered by occurred_at descending then event_id descending, each with the
            actor and before/after values, plus total before paging, limit and offset.
        """
        bad = self._check_page(limit, offset)
        if bad:
            return bad
        if document_reference is None and engagement_code is None:
            return _error(
                400, "Supply document_reference or engagement_code.", "invalid", "document_reference"
            )
        for name, value in (
            ("document_reference", document_reference),
            ("engagement_code", engagement_code),
            ("event_type", event_type),
            ("occurred_from", occurred_from),
            ("occurred_to", occurred_to),
        ):
            if value is not None and not _is_str(value):
                return _error(400, f"{name} must be a string.", "invalid", name)
        if document_reference is not None and document_reference not in self.config.documents:
            return _error(404, f"Document not found: {document_reference}.", "notFound", "document_reference")
        if engagement_code is not None and engagement_code not in self.config.engagements:
            return _error(404, f"Engagement not found: {engagement_code}.", "notFound", "engagement_code")
        if event_type is not None and event_type not in EVENT_TYPES:
            return _error(400, "event_type is not in the closed catalogue.", "invalid", "event_type")
        lower = None
        upper = None
        if occurred_from is not None:
            lower = _parse_instant(occurred_from)
            if lower is None:
                return _error(400, "occurred_from must be an ISO 8601 instant with offset.", "invalid", "occurred_from")
        if occurred_to is not None:
            upper = _parse_instant(occurred_to)
            if upper is None:
                return _error(400, "occurred_to must be an ISO 8601 instant with offset.", "invalid", "occurred_to")
        rows = []
        for event in self.config.events.values():
            if document_reference is not None and event.document_reference != document_reference:
                continue
            if engagement_code is not None and event.engagement_code != engagement_code:
                continue
            if event_type is not None and event.event_type != event_type:
                continue
            moment = _parse_instant(event.occurred_at)
            if lower is not None and (moment is None or moment < lower):
                continue
            if upper is not None and (moment is None or moment > upper):
                continue
            rows.append(self._event_dict(event))
        rows.sort(key=lambda row: (row["occurred_at"], row["event_id"]), reverse=True)
        total = len(rows)
        return {
            "items": rows[offset:offset + limit],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    # TOOL_METHODS_ANCHOR


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate the domain invariants a Seed or Advance edit could break."""
    engagements = after.get("engagements") or {}
    folders = after.get("folders") or {}
    documents = after.get("documents") or {}
    versions = after.get("versions") or {}
    correspondence = after.get("correspondence") or {}

    for code, folder in folders.items():
        if folder.get("engagement_code") not in engagements:
            raise ValueError(
                f"folder {code}: engagement_code {folder.get('engagement_code')} does not exist; "
                f"use one of {sorted(engagements)}"
            )
        parent = folder.get("parent_folder_id")
        if parent is not None:
            if parent not in folders:
                raise ValueError(
                    f"folder {code}: parent_folder_id {parent} does not exist; use a seeded folder id"
                )
            if folders[parent].get("engagement_code") != folder.get("engagement_code"):
                raise ValueError(
                    f"folder {code}: parent_folder_id {parent} belongs to engagement "
                    f"{folders[parent].get('engagement_code')}, not {folder.get('engagement_code')}"
                )

    for code, record in correspondence.items():
        if record.get("engagement_code") not in engagements:
            raise ValueError(
                f"correspondence {code}: engagement_code {record.get('engagement_code')} does not exist"
            )
        predecessor = record.get("supersedes_correspondence_reference")
        if predecessor is not None:
            if predecessor not in correspondence:
                raise ValueError(
                    f"correspondence {code}: supersedes_correspondence_reference {predecessor} does not exist"
                )
            if correspondence[predecessor].get("engagement_code") != record.get("engagement_code"):
                raise ValueError(
                    f"correspondence {code}: superseded handoff {predecessor} belongs to another engagement"
                )

    for code, document in documents.items():
        if document.get("engagement_code") not in engagements:
            raise ValueError(
                f"document {code}: engagement_code {document.get('engagement_code')} does not exist"
            )
        folder = folders.get(document.get("folder_id"))
        if folder is None:
            raise ValueError(
                f"document {code}: folder_id {document.get('folder_id')} does not exist; use a seeded folder id"
            )
        if folder.get("engagement_code") != document.get("engagement_code"):
            raise ValueError(
                f"document {code}: folder_id {document.get('folder_id')} belongs to engagement "
                f"{folder.get('engagement_code')}, not {document.get('engagement_code')}"
            )
        if document.get("folder_path") != folder.get("folder_path"):
            raise ValueError(
                f"document {code}: folder_path {document.get('folder_path')!r} must equal its folder's "
                f"{folder.get('folder_path')!r}"
            )
        current = document.get("current_version_number")
        if not isinstance(current, int) or isinstance(current, bool) or current < 1:
            raise ValueError(f"document {code}: current_version_number must be an integer of at least 1")
        for number in range(1, current + 1):
            key = f"{code}|{number}"
            version = versions.get(key)
            if version is None:
                raise ValueError(
                    f"document {code}: missing version {number}; every version 1..{current} must exist"
                )
            if version.get("document_reference") != code:
                raise ValueError(
                    f"versions[{key}]: document_reference {version.get('document_reference')} "
                    f"must be {code}"
                )
            if version.get("version_number") != number:
                raise ValueError(
                    f"versions[{key}]: version_number {version.get('version_number')} must be {number}"
                )
        predecessor = document.get("supersedes_document_reference")
        if predecessor is not None:
            if predecessor not in documents:
                raise ValueError(
                    f"document {code}: supersedes_document_reference {predecessor} does not exist"
                )
            if documents[predecessor].get("engagement_code") != document.get("engagement_code"):
                raise ValueError(
                    f"document {code}: superseded document {predecessor} belongs to another engagement"
                )
        replacement = document.get("superseded_by_document_reference")
        if replacement is not None and replacement not in documents:
            raise ValueError(
                f"document {code}: superseded_by_document_reference {replacement} does not exist"
            )

    for key, version in versions.items():
        owner = version.get("document_reference")
        if owner not in documents:
            raise ValueError(
                f"versions[{key}]: document_reference {owner} does not exist; author versions only for "
                f"a document in the same edit"
            )

    previous_events = before.get("events") or {}
    for event_id, event in previous_events.items():
        current = (after.get("events") or {}).get(event_id)
        if current is None:
            raise ValueError(f"event {event_id}: the audit trail is append-only; it cannot be removed")
        for field in ("event_type", "occurred_at", "engagement_code", "document_reference"):
            if current.get(field) != event.get(field):
                raise ValueError(
                    f"event {event_id}: {field} is immutable; was {event.get(field)!r}, would be "
                    f"{current.get(field)!r}"
                )


DATABASE_SCHEMA = [
    ClientEngagement,
    ClientFolder,
    CorrespondenceReference,
    DocumentVersion,
    DocumentRecord,
    DocumentEvent,
    MainModel,
]

TOOL_CLASS = FileRoom

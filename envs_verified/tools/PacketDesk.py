"""PacketDesk: the Clearwater Community Legal Clinic coordinator's packet builder."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

try:  # pragma: no cover - depends on the host's tz database
    from zoneinfo import ZoneInfo

    _EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _EASTERN = None


def _nth_sunday(year: int, month: int, nth: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (nth - 1))


def _manual_eastern(dt: datetime) -> timezone:
    utc = dt.astimezone(timezone.utc)
    start = datetime.combine(_nth_sunday(utc.year, 3, 2), time(7, 0), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(utc.year, 11, 1), time(6, 0), tzinfo=timezone.utc)
    if start <= utc < end:
        return timezone(timedelta(hours=-4))
    return timezone(timedelta(hours=-5))


def _to_local(dt: datetime) -> datetime:
    if _EASTERN is not None:
        return dt.astimezone(_EASTERN)
    return dt.astimezone(_manual_eastern(dt))


def _parse_instant(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("current_time must carry an offset")
    return dt


def _parse_calendar_date(value: object) -> Optional[date]:
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _valid_slot_time(value: object) -> bool:
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        return False
    try:
        hh = int(value[:2])
        mm = int(value[3:])
    except ValueError:
        return False
    if f"{hh:02d}:{mm:02d}" != value:
        return False
    return (hh, mm) >= (13, 0) and (hh, mm) <= (16, 30)


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


SECTION_KINDS: List[Dict[str, Union[str, bool]]] = [
    {"code": "issue_summary", "requires_citation": False},
    {"code": "governing_law", "requires_citation": True},
    {"code": "controlling_authority", "requires_citation": True},
    {"code": "deadline_rule", "requires_citation": True},
    {"code": "next_steps", "requires_citation": False},
]
CITATION_REQUIRED_KINDS = ("governing_law", "controlling_authority", "deadline_rule")
PACKET_VERSION_STATUSES = ["current", "superseded", "withdrawn"]
WITHDRAWAL_REASON_CODES = [
    "wrong_matter_reference",
    "content_error",
    "issued_in_error",
    "basis_no_longer_supported",
    "appointment_cancelled",
    "duplicate_version",
]
HEADER_CORRECTION_REASON_CODES = [
    "caption_typo",
    "court_name_correction",
    "case_number_typo",
    "appointment_label_correction",
    "matter_caption_updated",
]
COURT_SUGGESTIONS = [
    "Pinellas County Court, Civil Division, Clearwater",
    "Sixth Judicial Circuit, Pinellas County (Circuit Civil)",
    "Middle District of Florida, Tampa Division",
]
ID_FORMATS = {
    "packet_reference": "PKT-YYYY-NNNN",
    "snapshot_id": "SNAP-YYYY-NNNN",
    "draft_id": "DRF-YYYY-NNNN",
}

SectionKind = Literal[
    "issue_summary", "governing_law", "controlling_authority", "deadline_rule", "next_steps"
]
VersionStatus = Literal["current", "superseded", "withdrawn"]
DraftStatus = Literal["open", "issued", "discarded"]
WithdrawalReasonCode = Literal[
    "wrong_matter_reference",
    "content_error",
    "issued_in_error",
    "basis_no_longer_supported",
    "appointment_cancelled",
    "duplicate_version",
]
HeaderCorrectionReasonCode = Literal[
    "caption_typo",
    "court_name_correction",
    "case_number_typo",
    "appointment_label_correction",
    "matter_caption_updated",
]
VerificationRowInput = Dict[str, Optional[Union[str, int]]]

REQUIRED_ROW_FIELDS = (
    "verification_reference",
    "matter_reference",
    "source_identifier",
    "source_version_number",
    "anchor_path",
    "proposition",
    "verified_as_of_date",
    "outcome",
)
OPTIONAL_ROW_FIELDS = ("limitation_statement", "exclusion_reason_code", "exclusion_reason_text")


class FieldChange(BaseModel):
    """One header field's before/after values."""

    from_value: Optional[str] = Field(default=None, description="Value before the correction.")
    to_value: Optional[str] = Field(default=None, description="Value after the correction.")


class PacketHeaderCorrection(BaseModel):
    """Append-only repair of a version's non-substantive header fields."""

    revision_number: int = Field(..., ge=1, description="1-based sequence of corrections on this version.")
    changed_fields: Dict[str, FieldChange] = Field(
        default_factory=dict, description="Corrected header field name mapped to its from/to values."
    )
    reason_code: HeaderCorrectionReasonCode = Field(..., description="Closed header correction reason code.")
    correction_note: Optional[str] = Field(default=None, description="Optional free-text note.")
    recorded_business_date: str = Field(..., description="Clinic business date of the correction.")
    recorded_at: str = Field(..., description="Instant of the correction.")


class PacketHeader(BaseModel):
    """The frozen display header of an issued packet version."""

    matter_caption: Optional[str] = Field(default=None, description="Free-text display caption.")
    court_name: Optional[str] = Field(default=None, description="Free-text court name.")
    case_number: Optional[str] = Field(default=None, description="Court case number as held by MatterDesk.")
    appointment_date: Optional[str] = Field(default=None, description="Appointment local date, YYYY-MM-DD.")
    appointment_time: Optional[str] = Field(default=None, description="Appointment local time, HH:MM.")


class PacketSection(BaseModel):
    """An ordered piece of a draft or of a frozen issued version."""

    section_order: int = Field(..., ge=1, description="Position in the packet, contiguous from 1.")
    section_kind: SectionKind = Field(..., description="Closed section kind code.")
    heading: str = Field(..., description="Section heading shown in the packet.")
    body: str = Field(..., description="Section text.")
    verification_references: List[str] = Field(
        default_factory=list, description="Verification references supporting the section."
    )


class DeadlineBasis(BaseModel):
    """The rule section and anchor a deadline computation rests on."""

    source_identifier: str = Field(..., description="Rule source identifier.")
    source_version_number: int = Field(..., ge=1, description="Source version of that rule section.")
    anchor_path: str = Field(..., description="Anchor of the counting-method section.")
    verification_reference: str = Field(..., description="Cited verification matching source, version and anchor.")
    basis_note: Optional[str] = Field(default=None, description="Optional coordinator note about the basis.")


class SourceIndexEntry(BaseModel):
    """One derived index row per distinct source version cited by a version."""

    source_identifier: str = Field(..., description="Source identifier taken from the cited verifications.")
    source_version_number: int = Field(..., ge=1, description="Source version taken from the cited verifications.")
    anchor_paths: List[str] = Field(default_factory=list, description="Distinct anchors cited, in citation order.")
    propositions: List[str] = Field(default_factory=list, description="Peer proposition texts, in citation order.")
    verification_references: List[str] = Field(
        default_factory=list, description="Verification references contributing to this entry."
    )
    verified_as_of_date: str = Field(..., description="Date through which this source version was verified.")
    standing_observed: str = Field(..., description="Peer outcome code mirrored at issue.")


class MirroredVerification(BaseModel):
    """One peer verification row inside a mirrored summary snapshot."""

    verification_reference: str = Field(..., description="AuthorityDesk verification reference.")
    matter_reference: str = Field(..., description="Matter the peer recorded the verification for.")
    source_identifier: str = Field(..., description="Peer source identifier.")
    source_version_number: int = Field(..., ge=1, description="Peer source version.")
    anchor_path: str = Field(..., description="Peer anchor path, e.g. 83.60/2.")
    proposition: str = Field(..., description="Peer proposition text.")
    verified_as_of_date: str = Field(..., description="Peer verified-as-of date.")
    outcome: str = Field(..., description="Peer outcome code, mirrored verbatim.")
    limitation_statement: Optional[str] = Field(default=None, description="Peer limitation statement.")
    citable: bool = Field(..., description="True only for rows the peer reported as citable.")
    exclusion_reason_code: Optional[str] = Field(default=None, description="Peer exclusion reason code.")
    exclusion_reason_text: Optional[str] = Field(default=None, description="Peer exclusion reason text.")


class VerificationSummarySnapshot(BaseModel):
    """Local mirror of one AuthorityDesk get_matter_verification_summary read."""

    snapshot_id: str = Field(..., description="Local identifier of the mirrored read.")
    matter_reference: str = Field(..., description="Matter the peer summary was read for.")
    as_of_date: str = Field(..., description="as_of_date the peer summary was read at.")
    verified_through_date: Optional[str] = Field(
        default=None, description="Peer conservative verified-through date, or null."
    )
    recorded_business_date: str = Field(..., description="Clinic business date the snapshot was mirrored.")
    recorded_at: str = Field(..., description="Instant the snapshot was mirrored.")
    is_latest: bool = Field(default=True, description="True for the most recently recorded snapshot of the matter.")
    verifications: List[MirroredVerification] = Field(
        default_factory=list, description="Peer verification rows stored verbatim."
    )


class PacketFile(BaseModel):
    """The coordinator's per-matter working folder."""

    packet_reference: str = Field(..., description="Stable per-matter identifier, format PKT-YYYY-NNNN.")
    matter_reference: str = Field(..., description="Clinic matter reference exactly as MatterDesk holds it.")
    matter_caption: Optional[str] = Field(default=None, description="Optional free-text display caption.")
    court_name: Optional[str] = Field(default=None, description="Free-text court name.")
    case_number: Optional[str] = Field(default=None, description="Free-text court case number.")
    appointment_date: Optional[str] = Field(default=None, description="Optional appointment local date.")
    appointment_time: Optional[str] = Field(default=None, description="Optional appointment local time.")
    opened_business_date: str = Field(..., description="Clinic business date the file was opened.")
    opened_at: str = Field(..., description="Instant the file was opened.")
    current_version_number: Optional[int] = Field(
        default=None, description="Version number of the single current issued version, or null."
    )
    open_draft_id: Optional[str] = Field(default=None, description="Identifier of the one open draft, or null.")


class PacketDraft(BaseModel):
    """The single unsent authoring state per packet file."""

    draft_id: str = Field(..., description="Local draft identifier, format DRF-YYYY-NNNN.")
    packet_reference: str = Field(..., description="The packet file the draft belongs to.")
    matter_reference: str = Field(..., description="Matter copied from the file at creation.")
    intended_version_number: int = Field(..., ge=1, description="Highest issued version number plus one.")
    based_on_version_number: Optional[int] = Field(default=None, description="Version copied for a re-issue, or null.")
    cover_statement: Optional[str] = Field(default=None, description="Statement of what the packet does not decide.")
    sections: List[PacketSection] = Field(default_factory=list, description="Ordered sections.")
    deadline_basis: Optional[DeadlineBasis] = Field(default=None, description="Rule basis for the deadline computation.")
    created_business_date: str = Field(..., description="Clinic business date the draft was opened.")
    updated_at: str = Field(..., description="Instant of the last edit to the draft.")
    status: DraftStatus = Field(default="open", description="open, issued or discarded.")
    discard_reason: Optional[str] = Field(default=None, description="Reason the draft was discarded, or null.")
    discarded_business_date: Optional[str] = Field(default=None, description="Clinic business date of discard, or null.")


class PacketVersion(BaseModel):
    """The issued, immutable snapshot peers consume."""

    packet_reference: str = Field(..., description="The file's stable reference.")
    version_number: int = Field(..., ge=1, description="Numbered from 1 per matter, never reused.")
    matter_reference: str = Field(..., description="Matter copied from the file at issue; immutable.")
    header: PacketHeader = Field(..., description="Frozen display header.")
    currency_date: str = Field(..., description="Issue clinic business date in America/New_York.")
    issued_at: str = Field(..., description="Instant of issue.")
    cover_statement: str = Field(..., description="Frozen statement of what the packet does and does not decide.")
    sections: List[PacketSection] = Field(default_factory=list, description="Frozen ordered sections.")
    source_index: List[SourceIndexEntry] = Field(default_factory=list, description="Derived source index.")
    cited_verification_references: List[str] = Field(
        default_factory=list, description="Every verification reference cited by the frozen sections."
    )
    currency_snapshot_as_of_date: str = Field(..., description="as_of_date of the snapshot the citations were checked against.")
    verified_through_date: Optional[str] = Field(default=None, description="verified_through_date copied from that snapshot.")
    deadline_basis: DeadlineBasis = Field(..., description="Frozen deadline basis.")
    status: VersionStatus = Field(default="current", description="current, superseded or withdrawn.")
    supersedes_version_number: Optional[int] = Field(default=None, description="Version this issue replaced, or null.")
    superseded_by_version_number: Optional[int] = Field(default=None, description="Version that replaced this one, or null.")
    withdrawal_reason_code: Optional[WithdrawalReasonCode] = Field(default=None, description="Reason code when withdrawn.")
    withdrawal_note: Optional[str] = Field(default=None, description="Coordinator note when withdrawn.")
    withdrawn_business_date: Optional[str] = Field(default=None, description="Clinic business date of withdrawal.")
    header_revision_number: int = Field(default=0, ge=0, description="Number of header corrections appended.")
    header_corrections: List[PacketHeaderCorrection] = Field(
        default_factory=list, description="Append-only header corrections in revision order."
    )


class PacketEvent(BaseModel):
    """Internal append-only trail explaining why a record reached its state."""

    event_id: str = Field(..., description="Local event identifier.")
    subject_type: Literal["file", "snapshot", "draft", "version"] = Field(..., description="Kind of subject.")
    subject_reference: str = Field(..., description="Identifier of the subject record.")
    event_type: str = Field(..., description="What happened.")
    business_date: str = Field(..., description="Clinic business date of the event.")
    occurred_at: str = Field(..., description="Instant of the event.")
    details: Dict[str, str] = Field(default_factory=dict, description="Compact event payload.")


class PacketDeskState(BaseModel):
    """The complete PacketDesk state."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Clinic clock instant, ISO 8601 with offset.")
    packet_seq: int = Field(default=0, ge=0, description="Last packet reference sequence issued.")
    snapshot_seq: int = Field(default=0, ge=0, description="Last snapshot sequence issued.")
    draft_seq: int = Field(default=0, ge=0, description="Last draft sequence issued.")
    event_seq: int = Field(default=0, ge=0, description="Last event sequence issued.")
    packet_files: Dict[str, PacketFile] = Field(default_factory=dict, description="Packet files keyed by packet_reference.")
    packet_versions: Dict[str, PacketVersion] = Field(
        default_factory=dict, description="Issued versions keyed by packet_reference#version_number."
    )
    snapshots: Dict[str, VerificationSummarySnapshot] = Field(
        default_factory=dict, description="Mirrored verification summaries keyed by snapshot_id."
    )
    drafts: Dict[str, PacketDraft] = Field(default_factory=dict, description="Packet drafts keyed by draft_id.")
    packet_events: Dict[str, PacketEvent] = Field(
        default_factory=dict, description="Append-only internal trail keyed by event_id."
    )


AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/current_time",
        "/packet_seq",
        "/snapshot_seq",
        "/draft_seq",
        "/event_seq",
        "/packet_files/*/packet_reference",
        "/packet_files/*/matter_reference",
        "/packet_files/*/opened_at",
        "/packet_files/*/opened_business_date",
        "/packet_versions",
        "/snapshots",
        "/drafts",
        "/packet_events",
    ],
    "collections": {
        "/packet_files": {
            "key": "packet_reference",
            "counter": "/packet_seq",
            "counter_offset": 0,
            "counter_pattern": r"^PKT-\d{4}-(\d{4})$",
        },
    },
}


DATABASE_SCHEMA = [
    FieldChange,
    PacketHeaderCorrection,
    PacketHeader,
    PacketSection,
    DeadlineBasis,
    SourceIndexEntry,
    MirroredVerification,
    VerificationSummarySnapshot,
    PacketFile,
    PacketDraft,
    PacketVersion,
    PacketEvent,
    PacketDeskState,
]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for a Seed or Advance authoring edit."""
    for ref, row in (before.get("packet_files") or {}).items():
        new = (after.get("packet_files") or {}).get(ref)
        if new is None:
            raise ValueError(f"packet_files[{ref}] cannot be removed by {mode}")
        for field in ("packet_reference", "matter_reference", "opened_at"):
            if row.get(field) != new.get(field):
                raise ValueError(
                    f"packet_files[{ref}].{field} is immutable; keep {row.get(field)!r}"
                )
    for key, row in (before.get("packet_versions") or {}).items():
        new = (after.get("packet_versions") or {}).get(key)
        if new is None:
            raise ValueError(f"packet_versions[{key}] cannot be removed by {mode}")
        for field in (
            "packet_reference",
            "version_number",
            "matter_reference",
            "currency_date",
            "cover_statement",
            "sections",
            "source_index",
            "deadline_basis",
            "cited_verification_references",
            "currency_snapshot_as_of_date",
        ):
            if row.get(field) != new.get(field):
                raise ValueError(
                    f"packet_versions[{key}].{field} is frozen at issue; issue a new numbered version instead"
                )
    for key, row in (before.get("snapshots") or {}).items():
        new = (after.get("snapshots") or {}).get(key)
        if new is None:
            raise ValueError(f"snapshots[{key}] cannot be removed by {mode}")
        left = {k: v for k, v in row.items() if k != "is_latest"}
        right = {k: v for k, v in new.items() if k != "is_latest"}
        if left != right:
            raise ValueError(f"snapshots[{key}] is immutable except for is_latest")
    for ref, row in (after.get("packet_versions") or {}).items():
        if row.get("packet_reference") not in (after.get("packet_files") or {}):
            raise ValueError(
                f"packet_versions[{ref}] names unknown packet_reference {row.get('packet_reference')!r}"
            )


class PacketDesk:
    """Clearwater Community Legal Clinic packet builder."""

    def __init__(self, config: dict):
        self.config = PacketDeskState(**config)

    # ------------------------------------------------------------------
    # clock and identifier helpers
    # ------------------------------------------------------------------
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _local(self) -> datetime:
        return _to_local(self._now())

    def _business_date(self) -> str:
        return self._local().date().isoformat()

    def _local_time(self) -> str:
        return self._local().strftime("%H:%M")

    def _is_business_day(self) -> bool:
        return self._local().weekday() < 5

    def _non_business_day(self) -> dict:
        return _error(
            "non_business_day",
            f"The clinic is closed on {self._business_date()}; work is recorded on Monday-Friday business days",
            "current_time",
        )

    def _mint(self, kind: str) -> str:
        year = self._business_date()[:4]
        if kind == "PKT":
            while True:
                self.config.packet_seq += 1
                candidate = f"PKT-{year}-{self.config.packet_seq:04d}"
                if candidate not in self.config.packet_files:
                    return candidate
        if kind == "SNAP":
            while True:
                self.config.snapshot_seq += 1
                candidate = f"SNAP-{year}-{self.config.snapshot_seq:04d}"
                if candidate not in self.config.snapshots:
                    return candidate
        if kind == "DRF":
            while True:
                self.config.draft_seq += 1
                candidate = f"DRF-{year}-{self.config.draft_seq:04d}"
                if candidate not in self.config.drafts and all(
                    f.open_draft_id != candidate for f in self.config.packet_files.values()
                ):
                    return candidate
        while True:
            self.config.event_seq += 1
            candidate = f"EVT-{year}-{self.config.event_seq:04d}"
            if candidate not in self.config.packet_events:
                return candidate

    def _event(self, subject_type: str, subject_reference: str, event_type: str, details: dict) -> None:
        event_id = self._mint("EVT")
        self.config.packet_events[event_id] = PacketEvent(
            event_id=event_id,
            subject_type=subject_type,
            subject_reference=subject_reference,
            event_type=event_type,
            business_date=self._business_date(),
            occurred_at=self.config.current_time,
            details={str(k): str(v) for k, v in details.items()},
        )

    # ------------------------------------------------------------------
    # lookups
    # ------------------------------------------------------------------
    def _file_for_matter(self, matter_reference: str) -> Optional[PacketFile]:
        for candidate in self.config.packet_files.values():
            if candidate.matter_reference == matter_reference:
                return candidate
        return None

    def _versions_of(self, packet_reference: str) -> List[PacketVersion]:
        rows = [v for v in self.config.packet_versions.values() if v.packet_reference == packet_reference]
        rows.sort(key=lambda v: v.version_number)
        return rows

    def _version(self, packet_reference: str, version_number: int) -> Optional[PacketVersion]:
        return self.config.packet_versions.get(f"{packet_reference}#{version_number}")

    def _current_version(self, packet_file: PacketFile) -> Optional[PacketVersion]:
        if packet_file.current_version_number is None:
            return None
        return self._version(packet_file.packet_reference, packet_file.current_version_number)

    def _latest_snapshot(self, matter_reference: str) -> Optional[VerificationSummarySnapshot]:
        latest: Optional[VerificationSummarySnapshot] = None
        for snapshot in self.config.snapshots.values():
            if snapshot.matter_reference != matter_reference:
                continue
            if latest is None or snapshot.as_of_date > latest.as_of_date:
                latest = snapshot
        return latest

    def _snapshot_by_as_of(self, matter_reference: str, as_of_date: str) -> Optional[VerificationSummarySnapshot]:
        for snapshot in self.config.snapshots.values():
            if snapshot.matter_reference == matter_reference and snapshot.as_of_date == as_of_date:
                return snapshot
        return None

    def _row(
        self, snapshot: Optional[VerificationSummarySnapshot], verification_reference: str
    ) -> Optional[MirroredVerification]:
        if snapshot is None:
            return None
        for row in snapshot.verifications:
            if row.verification_reference == verification_reference:
                return row
        return None

    def _open_draft(self, draft_id: str) -> Optional[PacketDraft]:
        if not isinstance(draft_id, str):
            return None
        draft = self.config.drafts.get(draft_id)
        if draft is None or draft.status != "open":
            return None
        return draft

    def _validate_appointment_label(self, appointment_date: object, appointment_time: object) -> Optional[dict]:
        if appointment_date is not None:
            parsed = _parse_calendar_date(appointment_date)
            if parsed is None:
                return _error(
                    "invalid_appointment_slot",
                    "appointment_date must be a calendar date in YYYY-MM-DD form",
                    "appointment_date",
                )
            if parsed.weekday() not in (1, 3):
                return _error(
                    "invalid_appointment_slot",
                    "appointment_date must fall on a Tuesday or Thursday clinic appointment day",
                    "appointment_date",
                )
            if parsed < self._local().date():
                return _error(
                    "appointment_label_in_past",
                    "appointment_date may not precede the current clinic business date",
                    "appointment_date",
                )
        if appointment_time is not None and not _valid_slot_time(appointment_time):
            return _error(
                "invalid_appointment_slot",
                "appointment_time must be an HH:MM local time between 13:00 and 16:30",
                "appointment_time",
            )
        return None

    def _citation_error(
        self,
        matter_reference: str,
        refs: List[str],
        snapshot: Optional[VerificationSummarySnapshot],
        field: str,
    ) -> Optional[dict]:
        if not refs:
            return None
        missing: List[str] = []
        other: List[str] = []
        for ref in refs:
            row = self._row(snapshot, ref)
            if row is not None and row.citable:
                continue
            elsewhere = False
            for candidate_snapshot in self.config.snapshots.values():
                for candidate in candidate_snapshot.verifications:
                    if (
                        candidate.verification_reference == ref
                        and candidate.matter_reference != matter_reference
                    ):
                        elsewhere = True
                        break
                if elsewhere:
                    break
            if elsewhere:
                other.append(ref)
            else:
                missing.append(ref)
        if other:
            return _error(
                "citation_other_matter",
                "These verifications belong to another matter; notes are per matter: " + ", ".join(other),
                field,
            )
        if missing:
            return _error(
                "citation_not_citable",
                "These verifications are not citable in the latest snapshot for this matter: " + ", ".join(missing),
                field,
            )
        return None

    def _ordered_refs(self, sections: List[PacketSection]) -> List[str]:
        ordered: List[str] = []
        for section in sections:
            for ref in section.verification_references:
                if ref not in ordered:
                    ordered.append(ref)
        return ordered

    def _file_view(self, packet_file: PacketFile) -> dict:
        return {
            "packet_reference": packet_file.packet_reference,
            "matter_reference": packet_file.matter_reference,
            "matter_caption": packet_file.matter_caption,
            "court_name": packet_file.court_name,
            "case_number": packet_file.case_number,
            "appointment_date": packet_file.appointment_date,
            "appointment_time": packet_file.appointment_time,
            "opened_business_date": packet_file.opened_business_date,
            "opened_at": packet_file.opened_at,
            "current_version_number": packet_file.current_version_number,
            "open_draft_id": packet_file.open_draft_id,
        }

    def _draft_view(self, draft: PacketDraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "packet_reference": draft.packet_reference,
            "matter_reference": draft.matter_reference,
            "intended_version_number": draft.intended_version_number,
            "based_on_version_number": draft.based_on_version_number,
            "cover_statement": draft.cover_statement,
            "sections": [s.model_dump() for s in draft.sections],
            "deadline_basis": draft.deadline_basis.model_dump() if draft.deadline_basis else None,
            "created_business_date": draft.created_business_date,
            "updated_at": draft.updated_at,
            "status": draft.status,
        }

    def _section_views(self, sections: List[PacketSection]) -> List[dict]:
        return [s.model_dump() for s in sections]

    # ------------------------------------------------------------------
    # Tool: get_reference_data
    # ------------------------------------------------------------------
    @tool
    def get_reference_data(self) -> dict:
        """Returns the clinic's closed catalogs, clinic clock and local identifier formats.

        Args:
            None.

        Returns:
            A dict with `clock` (business date and local time derived from current_time, time zone, UTC
            offset, hours, appointment slots, docketing cut-off), `section_kinds` with their citation
            requirement, version statuses, withdrawal and header-correction reason codes, court
            suggestions and id formats.
        """
        local = self._local()
        offset = local.utcoffset() or timedelta(0)
        sign = "+" if offset >= timedelta(0) else "-"
        total = abs(int(offset.total_seconds()))
        utc_offset = f"{sign}{total // 3600:02d}:{(total % 3600) // 60:02d}"
        return {
            "clock": {
                "business_date": local.date().isoformat(),
                "local_time": local.strftime("%H:%M"),
                "time_zone": "America/New_York",
                "utc_offset": utc_offset,
                "business_hours": "09:00-17:00 Mon-Fri",
                "appointment_slots": "Tue, Thu 13:00-16:30",
                "docketing_cutoff_local": "16:00",
            },
            "section_kinds": [dict(kind) for kind in SECTION_KINDS],
            "packet_version_statuses": list(PACKET_VERSION_STATUSES),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "header_correction_reason_codes": list(HEADER_CORRECTION_REASON_CODES),
            "court_suggestions": list(COURT_SUGGESTIONS),
            "id_formats": dict(ID_FORMATS),
        }

    # ------------------------------------------------------------------
    # Tool: open_packet_file
    # ------------------------------------------------------------------
    @tool
    def open_packet_file(
        self,
        matter_reference: str,
        matter_caption: Optional[str] = None,
        court_name: Optional[str] = None,
        case_number: Optional[str] = None,
        appointment_date: Optional[str] = None,
        appointment_time: Optional[str] = None,
    ) -> dict:
        """Opens the coordinator's packet file for one clinic matter and mints its packet_reference.

        Args:
            matter_reference: Clinic matter reference exactly as MatterDesk holds it; trimmed and
                stored verbatim, immutable afterwards. Re-opening the same reference returns the
                existing file with `already_open` true and mints nothing.
            matter_caption: Optional free-text display caption for the packet header.
            court_name: Optional free-text court name; reference-data suggestions are not enforced.
            case_number: Optional free-text court case number as held by MatterDesk; not validated.
            appointment_date: Optional appointment local date (YYYY-MM-DD); must be a Tuesday or
                Thursday on or after the current clinic business date.
            appointment_time: Optional appointment local time (HH:MM, 24h); must fall in 13:00-16:30.

        Returns:
            A dict with `already_open` and `packet_file` (packet_reference, matter_reference, header,
            opened_business_date, opened_at, current_version_number, open_draft_id). Carry
            packet_reference plus a version number to MatterDesk and DocketDesk.
        """
        if not isinstance(matter_reference, str):
            return _error("invalid_matter_reference", "matter_reference must be a string", "matter_reference")
        matter = matter_reference.strip()
        if not matter:
            return _error("invalid_matter_reference", "matter_reference must not be blank", "matter_reference")
        for name, value in (
            ("matter_caption", matter_caption),
            ("court_name", court_name),
            ("case_number", case_number),
            ("appointment_date", appointment_date),
            ("appointment_time", appointment_time),
        ):
            if value is not None and not isinstance(value, str):
                return _error("invalid_argument_type", f"{name} must be a string or null", name)

        existing = self._file_for_matter(matter)
        if existing is not None:
            return {"already_open": True, "packet_file": self._file_view(existing)}

        if not self._is_business_day():
            return self._non_business_day()
        appointment_error = self._validate_appointment_label(appointment_date, appointment_time)
        if appointment_error is not None:
            return appointment_error

        packet_reference = self._mint("PKT")
        packet_file = PacketFile(
            packet_reference=packet_reference,
            matter_reference=matter,
            matter_caption=matter_caption,
            court_name=court_name,
            case_number=case_number,
            appointment_date=appointment_date,
            appointment_time=appointment_time,
            opened_business_date=self._business_date(),
            opened_at=self.config.current_time,
        )
        self.config.packet_files[packet_reference] = packet_file
        self._event("file", packet_reference, "file_opened", {"matter_reference": matter})
        return {"already_open": False, "packet_file": self._file_view(packet_file)}

    # ------------------------------------------------------------------
    # Tool: get_packet_file
    # ------------------------------------------------------------------
    @tool
    def get_packet_file(self, matter_reference: str) -> dict:
        """Reads the packet file for a matter: current version, open draft, latest snapshot and history.

        Args:
            matter_reference: Clinic matter reference the file was opened for.

        Returns:
            A dict with the file header, `packet_reference`, `current_version_number` and its
            `currency_date` (null when none is current), an `open_draft` summary or null, the
            `latest_snapshot` as_of/verified-through dates or null, and `versions` history rows
            ordered by version number with status and supersession/withdrawal links.
        """
        if not isinstance(matter_reference, str):
            return _error("invalid_matter_reference", "matter_reference must be a string", "matter_reference")
        packet_file = self._file_for_matter(matter_reference.strip())
        if packet_file is None:
            return _error(
                "packet_file_not_found",
                "No packet file exists for that matter_reference; open one with open_packet_file",
                "matter_reference",
            )

        current = self._current_version(packet_file)
        draft = self.config.drafts.get(packet_file.open_draft_id) if packet_file.open_draft_id else None
        open_draft = None
        if draft is not None and draft.status == "open":
            open_draft = {
                "draft_id": draft.draft_id,
                "intended_version_number": draft.intended_version_number,
                "based_on_version_number": draft.based_on_version_number,
                "section_count": len(draft.sections),
                "has_cover_statement": bool(draft.cover_statement and draft.cover_statement.strip()),
                "has_deadline_basis": draft.deadline_basis is not None,
            }
        latest = self._latest_snapshot(packet_file.matter_reference)
        versions = [
            {
                "version_number": version.version_number,
                "status": version.status,
                "currency_date": version.currency_date,
                "superseded_by_version_number": version.superseded_by_version_number,
                "withdrawal_reason_code": version.withdrawal_reason_code,
                "header_revision_number": version.header_revision_number,
            }
            for version in self._versions_of(packet_file.packet_reference)
        ]
        return {
            "packet_reference": packet_file.packet_reference,
            "matter_reference": packet_file.matter_reference,
            "matter_caption": packet_file.matter_caption,
            "court_name": packet_file.court_name,
            "case_number": packet_file.case_number,
            "appointment_date": packet_file.appointment_date,
            "appointment_time": packet_file.appointment_time,
            "current_version_number": packet_file.current_version_number,
            "currency_date": current.currency_date if current is not None else None,
            "current_version": (
                {
                    "version_number": current.version_number,
                    "currency_date": current.currency_date,
                    "verified_through_date": current.verified_through_date,
                    "source_index": [entry.model_dump() for entry in current.source_index],
                }
                if current is not None
                else None
            ),
            "open_draft": open_draft,
            "latest_snapshot": (
                {"as_of_date": latest.as_of_date, "verified_through_date": latest.verified_through_date}
                if latest is not None
                else None
            ),
            "versions": versions,
        }


    # ------------------------------------------------------------------
    # row validation helper
    # ------------------------------------------------------------------
    def _validate_row(
        self,
        row: object,
        matter_reference: str,
        index: int,
        list_name: str,
        citable: bool,
    ) -> Union[MirroredVerification, Dict[str, str]]:
        prefix = f"{list_name}[{index}]"
        if not isinstance(row, dict):
            return _error(
                "invalid_verification_row",
                f"{prefix} must be an object of verification fields",
                prefix,
            )
        values: Dict[str, object] = {}
        for field in REQUIRED_ROW_FIELDS:
            if field not in row or row[field] is None:
                return _error(
                    "invalid_verification_row",
                    f"{prefix}.{field} is required and may not be null",
                    f"{prefix}.{field}",
                )
            value = row[field]
            if field == "source_version_number":
                if isinstance(value, bool) or not isinstance(value, int):
                    return _error(
                        "invalid_verification_row",
                        f"{prefix}.source_version_number must be an integer JSON number",
                        f"{prefix}.source_version_number",
                    )
                if value < 1:
                    return _error(
                        "invalid_verification_row",
                        f"{prefix}.source_version_number must be 1 or greater",
                        f"{prefix}.source_version_number",
                    )
            else:
                if not isinstance(value, str):
                    return _error(
                        "invalid_verification_row",
                        f"{prefix}.{field} must be a string",
                        f"{prefix}.{field}",
                    )
                if not value.strip():
                    return _error(
                        "invalid_verification_row",
                        f"{prefix}.{field} must not be blank",
                        f"{prefix}.{field}",
                    )
            values[field] = value
        for field in OPTIONAL_ROW_FIELDS:
            value = row.get(field)
            if value is not None and not isinstance(value, str):
                return _error(
                    "invalid_verification_row",
                    f"{prefix}.{field} must be a string or null",
                    f"{prefix}.{field}",
                )
            values[field] = value
        if values["matter_reference"] != matter_reference:
            return _error(
                "verification_matter_mismatch",
                "A verification row belongs to a different matter_reference; notes are per matter",
                f"{prefix}.matter_reference",
            )
        return MirroredVerification(
            verification_reference=str(values["verification_reference"]),
            matter_reference=str(values["matter_reference"]),
            source_identifier=str(values["source_identifier"]),
            source_version_number=int(values["source_version_number"]),
            anchor_path=str(values["anchor_path"]),
            proposition=str(values["proposition"]),
            verified_as_of_date=str(values["verified_as_of_date"]),
            outcome=str(values["outcome"]),
            limitation_statement=values["limitation_statement"],  # type: ignore[arg-type]
            citable=citable,
            exclusion_reason_code=values["exclusion_reason_code"],  # type: ignore[arg-type]
            exclusion_reason_text=values["exclusion_reason_text"],  # type: ignore[arg-type]
        )

    # ------------------------------------------------------------------
    # Tool: record_matter_verification_summary
    # ------------------------------------------------------------------
    @tool
    def record_matter_verification_summary(
        self,
        matter_reference: str,
        as_of_date: str,
        verified_through_date: Optional[str],
        citable_verifications: List[VerificationRowInput],
        excluded_verifications: List[VerificationRowInput],
    ) -> dict:
        """Mirrors one AuthorityDesk verification summary for a matter and becomes the latest snapshot.

        Args:
            matter_reference: Matter the peer summary was read for; must match the packet file.
            as_of_date: The as_of_date supplied to the peer read (YYYY-MM-DD), not later than the
                clinic business date and strictly later than the matter's latest stored snapshot.
            verified_through_date: The peer's conservative verified-through date (YYYY-MM-DD), or null;
                may not precede as_of_date.
            citable_verifications: Peer citable rows. Each item requires verification_reference,
                matter_reference, source_identifier, source_version_number (integer), anchor_path,
                proposition, verified_as_of_date, outcome; limitation_statement, exclusion_reason_code
                and exclusion_reason_text are optional and stored verbatim.
            excluded_verifications: Peer excluded rows in the same shape, stored non-citable with the
                peer's exclusion reason.

        Returns:
            The stored snapshot: snapshot_id, matter_reference, as_of_date, verified_through_date,
            recorded dates, is_latest and the `citable` and `excluded` rows as mirrored.
        """
        if not isinstance(matter_reference, str):
            return _error("invalid_matter_reference", "matter_reference must be a string", "matter_reference")
        packet_file = self._file_for_matter(matter_reference.strip())
        if packet_file is None:
            return _error(
                "packet_file_not_found",
                "No packet file exists for that matter_reference; open one with open_packet_file",
                "matter_reference",
            )
        matter = packet_file.matter_reference
        parsed_as_of = _parse_calendar_date(as_of_date)
        if parsed_as_of is None:
            return _error("invalid_as_of_date", "as_of_date must be a calendar date in YYYY-MM-DD form", "as_of_date")
        parsed_through: Optional[date] = None
        if verified_through_date is not None:
            if not isinstance(verified_through_date, str):
                return _error(
                    "invalid_verified_through_date",
                    "verified_through_date must be a YYYY-MM-DD calendar date or null",
                    "verified_through_date",
                )
            parsed_through = _parse_calendar_date(verified_through_date)
            if parsed_through is None:
                return _error(
                    "invalid_verified_through_date",
                    "verified_through_date must be a YYYY-MM-DD calendar date or null",
                    "verified_through_date",
                )
        if not isinstance(citable_verifications, list):
            return _error(
                "invalid_verification_row",
                "citable_verifications must be an array of verification rows",
                "citable_verifications",
            )
        if not isinstance(excluded_verifications, list):
            return _error(
                "invalid_verification_row",
                "excluded_verifications must be an array of verification rows",
                "excluded_verifications",
            )
        if not self._is_business_day():
            return self._non_business_day()
        if parsed_as_of > self._local().date():
            return _error(
                "future_as_of_date",
                "as_of_date may not be later than the current clinic business date",
                "as_of_date",
            )
        if parsed_through is not None and parsed_through < parsed_as_of:
            return _error(
                "invalid_verified_through_date",
                "verified_through_date may not precede as_of_date",
                "verified_through_date",
            )
        if self._snapshot_by_as_of(matter, as_of_date) is not None:
            return _error(
                "duplicate_summary_as_of",
                "A snapshot already exists for this matter at that as_of_date; record a later read instead",
                "as_of_date",
            )
        latest = self._latest_snapshot(matter)
        if latest is not None and as_of_date <= latest.as_of_date:
            return _error(
                "snapshot_out_of_order",
                f"as_of_date must be later than the latest stored snapshot ({latest.as_of_date})",
                "as_of_date",
            )

        rows: List[MirroredVerification] = []
        seen: Dict[str, str] = {}
        for list_name, payload, citable in (
            ("citable_verifications", citable_verifications, True),
            ("excluded_verifications", excluded_verifications, False),
        ):
            for index, raw in enumerate(payload):
                built = self._validate_row(raw, matter, index, list_name, citable)
                if isinstance(built, dict):
                    return built
                if built.verification_reference in seen:
                    return _error(
                        "duplicate_verification_reference",
                        "The same verification_reference appears more than once in this summary",
                        f"{list_name}[{index}].verification_reference",
                    )
                seen[built.verification_reference] = list_name
                rows.append(built)

        snapshot_id = self._mint("SNAP")
        for candidate in self.config.snapshots.values():
            if candidate.matter_reference == matter:
                candidate.is_latest = False
        snapshot = VerificationSummarySnapshot(
            snapshot_id=snapshot_id,
            matter_reference=matter,
            as_of_date=as_of_date,
            verified_through_date=verified_through_date,
            recorded_business_date=self._business_date(),
            recorded_at=self.config.current_time,
            is_latest=True,
            verifications=rows,
        )
        self.config.snapshots[snapshot_id] = snapshot
        self._event(
            "snapshot",
            snapshot_id,
            "snapshot_recorded",
            {
                "matter_reference": matter,
                "as_of_date": as_of_date,
                "citable": str(len(citable_verifications)),
                "excluded": str(len(excluded_verifications)),
            },
        )
        return {
            "snapshot_id": snapshot.snapshot_id,
            "matter_reference": snapshot.matter_reference,
            "as_of_date": snapshot.as_of_date,
            "verified_through_date": snapshot.verified_through_date,
            "recorded_business_date": snapshot.recorded_business_date,
            "recorded_at": snapshot.recorded_at,
            "is_latest": snapshot.is_latest,
            "citable": [self._row_view(r) for r in rows if r.citable],
            "excluded": [self._row_view(r) for r in rows if not r.citable],
        }

    def _row_view(self, row: MirroredVerification) -> dict:
        return {
            "verification_reference": row.verification_reference,
            "matter_reference": row.matter_reference,
            "source_identifier": row.source_identifier,
            "source_version_number": row.source_version_number,
            "anchor_path": row.anchor_path,
            "proposition": row.proposition,
            "verified_as_of_date": row.verified_as_of_date,
            "outcome": row.outcome,
            "limitation_statement": row.limitation_statement,
            "citable": row.citable,
            "exclusion_reason_code": row.exclusion_reason_code,
            "exclusion_reason_text": row.exclusion_reason_text,
        }

    # ------------------------------------------------------------------
    # Tool: list_citable_verifications
    # ------------------------------------------------------------------
    @tool
    def list_citable_verifications(self, matter_reference: str, as_of_date: Optional[str] = None) -> dict:
        """Lists the citation pick-list for a matter from the latest or a named mirrored snapshot.

        Args:
            matter_reference: The matter whose mirrored verification summary is read.
            as_of_date: Optional snapshot as_of_date (YYYY-MM-DD) to read instead of the latest one.

        Returns:
            A dict with the snapshot identity and dates, `citable_verifications` and
            `excluded_verifications` rows (each with source identifier, version, anchor, proposition,
            verified-as-of date, outcome and peer exclusion reason) plus `cited_by_current_version`
            and `cited_by_open_draft` flags.
        """
        if not isinstance(matter_reference, str):
            return _error("invalid_matter_reference", "matter_reference must be a string", "matter_reference")
        packet_file = self._file_for_matter(matter_reference.strip())
        if packet_file is None:
            return _error(
                "packet_file_not_found",
                "No packet file exists for that matter_reference; open one with open_packet_file",
                "matter_reference",
            )
        matter = packet_file.matter_reference
        if as_of_date is not None:
            if _parse_calendar_date(as_of_date) is None:
                return _error("invalid_as_of_date", "as_of_date must be a YYYY-MM-DD calendar date", "as_of_date")
            snapshot = self._snapshot_by_as_of(matter, as_of_date)
            if snapshot is None:
                return _error(
                    "snapshot_not_found",
                    "No snapshot exists for this matter at that as_of_date",
                    "as_of_date",
                )
        else:
            snapshot = self._latest_snapshot(matter)
            if snapshot is None:
                return _error(
                    "no_snapshot_recorded",
                    "No verification summary snapshot exists for this matter; mirror one first",
                    "matter_reference",
                )
        current = self._current_version(packet_file)
        current_refs = current.cited_verification_references if current is not None else []
        draft = self.config.drafts.get(packet_file.open_draft_id) if packet_file.open_draft_id else None
        draft_refs: List[str] = []
        if draft is not None and draft.status == "open":
            draft_refs = self._ordered_refs(draft.sections)
        citable_rows: List[dict] = []
        excluded_rows: List[dict] = []
        for row in snapshot.verifications:
            view = {
                "verification_reference": row.verification_reference,
                "source_identifier": row.source_identifier,
                "source_version_number": row.source_version_number,
                "anchor_path": row.anchor_path,
                "proposition": row.proposition,
                "verified_as_of_date": row.verified_as_of_date,
                "outcome": row.outcome,
                "limitation_statement": row.limitation_statement,
                "cited_by_current_version": row.verification_reference in current_refs,
                "cited_by_open_draft": row.verification_reference in draft_refs,
            }
            if row.citable:
                citable_rows.append(view)
            else:
                view["exclusion_reason_code"] = row.exclusion_reason_code
                view["exclusion_reason_text"] = row.exclusion_reason_text
                excluded_rows.append(view)
        return {
            "matter_reference": matter,
            "snapshot_id": snapshot.snapshot_id,
            "as_of_date": snapshot.as_of_date,
            "verified_through_date": snapshot.verified_through_date,
            "citable_verifications": citable_rows,
            "excluded_verifications": excluded_rows,
        }

    # ------------------------------------------------------------------
    # Tool: start_packet_draft
    # ------------------------------------------------------------------
    @tool
    def start_packet_draft(self, matter_reference: str, based_on_version_number: Optional[int] = None) -> dict:
        """Opens the single draft that will become the matter's next numbered packet version.

        Args:
            matter_reference: Matter whose packet file the draft is opened for.
            based_on_version_number: Optional issued version number (1 or greater) to prefill the
                draft from; omit for a blank draft.

        Returns:
            The draft: draft_id, packet_reference, matter_reference, intended_version_number,
            based_on_version_number, cover statement, sections, deadline basis, created_business_date,
            status, and `stale_citations` naming any copied reference the latest snapshot no longer
            reports citable.
        """
        if not isinstance(matter_reference, str):
            return _error("invalid_matter_reference", "matter_reference must be a string", "matter_reference")
        packet_file = self._file_for_matter(matter_reference.strip())
        if packet_file is None:
            return _error(
                "packet_file_not_found",
                "No packet file exists for that matter_reference; open one with open_packet_file",
                "matter_reference",
            )
        if based_on_version_number is not None and (
            isinstance(based_on_version_number, bool) or not isinstance(based_on_version_number, int)
        ):
            return _error(
                "invalid_version_number",
                "based_on_version_number must be an integer JSON number or null",
                "based_on_version_number",
            )
        existing_id = packet_file.open_draft_id
        if existing_id is not None:
            existing = self.config.drafts.get(existing_id)
            if existing is not None and existing.status == "open":
                return _error(
                    "draft_already_open",
                    f"An open draft already exists for this matter: {existing.draft_id}; issue or discard it first",
                    "matter_reference",
                )
        if not self._is_business_day():
            return self._non_business_day()

        versions = self._versions_of(packet_file.packet_reference)
        next_number = (versions[-1].version_number + 1) if versions else 1
        base: Optional[PacketVersion] = None
        if based_on_version_number is not None:
            base = self._version(packet_file.packet_reference, based_on_version_number)
            if base is None:
                return _error(
                    "version_not_found",
                    "No issued version exists at that number for this packet reference",
                    "based_on_version_number",
                )
            if base.status == "withdrawn":
                return _error(
                    "based_on_version_withdrawn",
                    "A draft cannot be prefilled from a withdrawn version",
                    "based_on_version_number",
                )

        draft_id = self._mint("DRF")
        sections: List[PacketSection] = []
        deadline_basis: Optional[DeadlineBasis] = None
        cover: Optional[str] = None
        if base is not None:
            cover = base.cover_statement
            sections = [PacketSection(**s.model_dump()) for s in base.sections]
            deadline_basis = DeadlineBasis(**base.deadline_basis.model_dump())
        draft = PacketDraft(
            draft_id=draft_id,
            packet_reference=packet_file.packet_reference,
            matter_reference=packet_file.matter_reference,
            intended_version_number=next_number,
            based_on_version_number=based_on_version_number,
            cover_statement=cover,
            sections=sections,
            deadline_basis=deadline_basis,
            created_business_date=self._business_date(),
            updated_at=self.config.current_time,
            status="open",
        )
        self.config.drafts[draft_id] = draft
        packet_file.open_draft_id = draft_id
        self._event(
            "draft",
            draft_id,
            "draft_started",
            {
                "packet_reference": packet_file.packet_reference,
                "intended_version_number": next_number,
                "based_on_version_number": based_on_version_number,
            },
        )
        latest = self._latest_snapshot(packet_file.matter_reference)
        stale: List[dict] = []
        for ref in self._ordered_refs(draft.sections):
            row = self._row(latest, ref)
            if row is not None and row.citable:
                continue
            entry = {
                "verification_reference": ref,
                "source_identifier": row.source_identifier if row is not None else None,
                "source_version_number": row.source_version_number if row is not None else None,
                "anchor_path": row.anchor_path if row is not None else None,
                "exclusion_reason_code": row.exclusion_reason_code if row is not None else None,
                "exclusion_reason_text": row.exclusion_reason_text if row is not None else None,
            }
            stale.append(entry)
        view = self._draft_view(draft)
        view["stale_citations"] = stale
        return view

    # ------------------------------------------------------------------
    # drafting helpers
    # ------------------------------------------------------------------
    def _resequence(self, sections: List[PacketSection]) -> List[PacketSection]:
        for position, section in enumerate(sections, start=1):
            section.section_order = position
        return sections

    def _check_section_payload(
        self,
        draft: PacketDraft,
        section_kind: object,
        heading: object,
        body: object,
        refs: object,
        field: str = "verification_references",
    ) -> Union[Dict[str, str], Tuple[str, str, str, List[str]]]:
        if not isinstance(section_kind, str) or section_kind not in [
            "issue_summary",
            "governing_law",
            "controlling_authority",
            "deadline_rule",
            "next_steps",
        ]:
            return _error(
                "invalid_section_kind",
                "section_kind must be one of issue_summary, governing_law, controlling_authority, deadline_rule, next_steps",
                "section_kind",
            )
        if not isinstance(heading, str) or not heading.strip():
            return _error("section_text_missing", "heading must not be blank", "heading")
        if not isinstance(body, str) or not body.strip():
            return _error("section_text_missing", "body must not be blank", "body")
        if not isinstance(refs, list):
            return _error(
                "citation_not_citable",
                "verification_references must be an array of verification reference strings",
                field,
            )
        cleaned: List[str] = []
        for item in refs:
            if not isinstance(item, str) or not item.strip():
                return _error(
                    "citation_not_citable",
                    "Every verification_references item must be a non-blank string",
                    field,
                )
            if item not in cleaned:
                cleaned.append(item)
        if section_kind in CITATION_REQUIRED_KINDS and not cleaned:
            return _error(
                "citation_required",
                f"A {section_kind} section requires at least one verification reference",
                field,
            )
        snapshot = self._latest_snapshot(draft.matter_reference)
        if cleaned and snapshot is None:
            return _error(
                "no_snapshot_recorded",
                "No verification summary snapshot exists for this matter; mirror one before citing",
                field,
            )
        citation_error = self._citation_error(draft.matter_reference, cleaned, snapshot, field)
        if citation_error is not None:
            return citation_error
        return (section_kind, heading, body, cleaned)

    def _basis_still_cited(self, draft: PacketDraft) -> bool:
        if draft.deadline_basis is None:
            return True
        return draft.deadline_basis.verification_reference in self._ordered_refs(draft.sections)

    # ------------------------------------------------------------------
    # Tool: update_packet_cover
    # ------------------------------------------------------------------
    @tool
    def update_packet_cover(self, draft_id: str, cover_statement: str) -> dict:
        """Sets the open draft's cover statement of what the packet does and does not decide.

        Args:
            draft_id: Open draft identifier returned by start_packet_draft or get_packet_file.
            cover_statement: Non-blank statement of the packet's scope and limits, such as that it is
                legal information rather than legal advice.

        Returns:
            The draft summary with cover_statement, section_count, has_deadline_basis, status and
            updated_at. Issued versions are never touched.
        """
        draft = self._open_draft(draft_id)
        if draft is None:
            return _error("draft_not_open", "No open draft exists for that draft_id", "draft_id")
        if not isinstance(cover_statement, str) or not cover_statement.strip():
            return _error("cover_missing", "cover_statement must not be blank", "cover_statement")
        draft.cover_statement = cover_statement
        draft.updated_at = self.config.current_time
        self._event("draft", draft.draft_id, "cover_updated", {"packet_reference": draft.packet_reference})
        return {
            "draft_id": draft.draft_id,
            "packet_reference": draft.packet_reference,
            "matter_reference": draft.matter_reference,
            "intended_version_number": draft.intended_version_number,
            "cover_statement": draft.cover_statement,
            "section_count": len(draft.sections),
            "has_deadline_basis": draft.deadline_basis is not None,
            "status": draft.status,
            "updated_at": draft.updated_at,
        }

    # ------------------------------------------------------------------
    # Tool: add_packet_section
    # ------------------------------------------------------------------
    @tool
    def add_packet_section(
        self,
        draft_id: str,
        section_kind: SectionKind,
        heading: str,
        body: str,
        verification_references: List[str],
        insert_after: Optional[int] = None,
    ) -> dict:
        """Adds an ordered section to the open draft, binding its text to citable verifications.

        Args:
            draft_id: Open draft identifier.
            section_kind: One of issue_summary, governing_law, controlling_authority,
                deadline_rule, next_steps. governing_law, controlling_authority and deadline_rule
                require at least one citation.
            heading: Non-blank section heading.
            body: Non-blank section text.
            verification_references: Verification references taken from list_citable_verifications;
                an empty array is allowed only for issue_summary and next_steps.
            insert_after: Optional existing section_order to insert after; omit to append at the end.

        Returns:
            A dict with draft_id, intended_version_number, updated_at and the full resequenced
            `sections` list (section_order contiguous from 1).
        """
        draft = self._open_draft(draft_id)
        if draft is None:
            return _error("draft_not_open", "No open draft exists for that draft_id", "draft_id")
        if insert_after is not None and (
            isinstance(insert_after, bool) or not isinstance(insert_after, int)
        ):
            return _error(
                "invalid_insert_after",
                "insert_after must be an integer section_order JSON number or null",
                "insert_after",
            )
        checked = self._check_section_payload(
            draft, section_kind, heading, body, verification_references
        )
        if isinstance(checked, dict):
            return checked
        kind, heading_value, body_value, refs = checked
        count = len(draft.sections)
        if insert_after is not None and not (1 <= insert_after <= count):
            return _error(
                "invalid_insert_after",
                f"insert_after must be an existing section_order between 1 and {count}",
                "insert_after",
            )
        new_section = PacketSection(
            section_order=1,
            section_kind=kind,
            heading=heading_value,
            body=body_value,
            verification_references=refs,
        )
        sections = list(draft.sections)
        position = count if insert_after is None else insert_after
        sections.insert(position, new_section)
        draft.sections = self._resequence(sections)
        draft.updated_at = self.config.current_time
        self._event(
            "draft",
            draft.draft_id,
            "section_added",
            {"section_kind": kind, "section_count": len(draft.sections)},
        )
        return {
            "draft_id": draft.draft_id,
            "intended_version_number": draft.intended_version_number,
            "sections": self._section_views(draft.sections),
            "updated_at": draft.updated_at,
        }

    # ------------------------------------------------------------------
    # Tool: update_packet_section
    # ------------------------------------------------------------------
    @tool
    def update_packet_section(
        self,
        draft_id: str,
        section_order: int,
        section_kind: Optional[SectionKind] = None,
        heading: Optional[str] = None,
        body: Optional[str] = None,
        verification_references: Optional[List[str]] = None,
        new_section_order: Optional[int] = None,
    ) -> dict:
        """Fixes wording, re-cites or moves a section inside an unissued draft.

        Args:
            draft_id: Open draft identifier.
            section_order: Position of the section to change.
            section_kind: Optional replacement kind: issue_summary, governing_law,
                controlling_authority, deadline_rule or next_steps.
            heading: Optional replacement heading; blank is refused.
            body: Optional replacement body; blank is refused.
            verification_references: Optional full replacement citation list; every item must be
                citable in the matter's latest mirrored snapshot.
            new_section_order: Optional new position in 1..section_count to move the section to.

        Returns:
            A dict with draft_id, intended_version_number, updated_at, the resequenced `sections`
            list, and `deadline_basis_cleared` when the edit removed the draft's only citation of its
            deadline basis.
        """
        draft = self._open_draft(draft_id)
        if draft is None:
            return _error("draft_not_open", "No open draft exists for that draft_id", "draft_id")
        if isinstance(section_order, bool) or not isinstance(section_order, int):
            return _error("section_not_found", "section_order must be an integer JSON number", "section_order")
        if new_section_order is not None and (
            isinstance(new_section_order, bool) or not isinstance(new_section_order, int)
        ):
            return _error(
                "invalid_new_section_order",
                "new_section_order must be an integer section_order JSON number or null",
                "new_section_order",
            )
        target = None
        for section in draft.sections:
            if section.section_order == section_order:
                target = section
                break
        if target is None:
            return _error(
                "section_not_found",
                "No section exists at that section_order in this draft",
                "section_order",
            )
        if new_section_order is not None and not (1 <= new_section_order <= len(draft.sections)):
            return _error(
                "invalid_new_section_order",
                f"new_section_order must be between 1 and {len(draft.sections)}",
                "new_section_order",
            )
        kind = target.section_kind if section_kind is None else section_kind
        heading_value = target.heading if heading is None else heading
        body_value = target.body if body is None else body
        refs_value = (
            list(target.verification_references)
            if verification_references is None
            else verification_references
        )
        checked = self._check_section_payload(draft, kind, heading_value, body_value, refs_value)
        if isinstance(checked, dict):
            return checked
        kind, heading_value, body_value, refs = checked
        target.section_kind = kind
        target.heading = heading_value
        target.body = body_value
        target.verification_references = refs
        if new_section_order is not None and new_section_order != section_order:
            sections = [s for s in draft.sections if s.section_order != section_order]
            sections.insert(new_section_order - 1, target)
            draft.sections = self._resequence(sections)
        cleared = False
        if not self._basis_still_cited(draft):
            draft.deadline_basis = None
            cleared = True
        draft.updated_at = self.config.current_time
        self._event(
            "draft",
            draft.draft_id,
            "section_updated",
            {"section_kind": kind, "deadline_basis_cleared": cleared},
        )
        return {
            "draft_id": draft.draft_id,
            "intended_version_number": draft.intended_version_number,
            "sections": self._section_views(draft.sections),
            "deadline_basis_cleared": cleared,
            "updated_at": draft.updated_at,
        }

    # ------------------------------------------------------------------
    # Tool: remove_packet_section
    # ------------------------------------------------------------------
    @tool
    def remove_packet_section(self, draft_id: str, section_order: int) -> dict:
        """Removes a section from an unissued draft and resequences the rest.

        Args:
            draft_id: Open draft identifier.
            section_order: Position of the section to remove.

        Returns:
            A dict with draft_id, removed_section_order, `deadline_basis_cleared` (true when the
            removed section was the only citation of the draft's deadline basis), updated_at and the
            resequenced `sections` list.
        """
        draft = self._open_draft(draft_id)
        if draft is None:
            return _error("draft_not_open", "No open draft exists for that draft_id", "draft_id")
        if isinstance(section_order, bool) or not isinstance(section_order, int):
            return _error("section_not_found", "section_order must be an integer JSON number", "section_order")
        target = None
        for section in draft.sections:
            if section.section_order == section_order:
                target = section
                break
        if target is None:
            return _error(
                "section_not_found",
                "No section exists at that section_order in this draft",
                "section_order",
            )
        remaining = [s for s in draft.sections if s.section_order != section_order]
        draft.sections = self._resequence(remaining)
        cleared = False
        if not self._basis_still_cited(draft):
            draft.deadline_basis = None
            cleared = True
        draft.updated_at = self.config.current_time
        self._event(
            "draft",
            draft.draft_id,
            "section_removed",
            {"removed_section_order": section_order, "deadline_basis_cleared": cleared},
        )
        return {
            "draft_id": draft.draft_id,
            "removed_section_order": section_order,
            "deadline_basis_cleared": cleared,
            "sections": self._section_views(draft.sections),
            "updated_at": draft.updated_at,
        }

    # ------------------------------------------------------------------
    # Tool: set_deadline_basis
    # ------------------------------------------------------------------
    @tool
    def set_deadline_basis(
        self,
        draft_id: str,
        source_identifier: str,
        source_version_number: int,
        anchor_path: str,
        basis_note: Optional[str] = None,
    ) -> dict:
        """Records the rule section and anchor DocketDesk will compute the filing deadline from.

        Args:
            draft_id: Open draft identifier.
            source_identifier: Rule source identifier as shown in list_citable_verifications.
            source_version_number: Source version of that rule section (integer, 1 or greater).
            anchor_path: Anchor of the counting-method section, exactly as carried by the cited
                verification.
            basis_note: Optional coordinator note about the basis.

        Returns:
            A dict with draft_id, the stored `deadline_basis` (verification_reference derived from the
            cited verification), `cited_by_section_orders` and updated_at. No date is computed.
        """
        draft = self._open_draft(draft_id)
        if draft is None:
            return _error("draft_not_open", "No open draft exists for that draft_id", "draft_id")
        for name, value in (
            ("source_identifier", source_identifier),
            ("anchor_path", anchor_path),
        ):
            if not isinstance(value, str) or not value.strip():
                return _error("basis_not_cited", f"{name} must be a non-blank string", name)
        if isinstance(source_version_number, bool) or not isinstance(source_version_number, int):
            return _error(
                "basis_not_cited",
                "source_version_number must be an integer JSON number",
                "source_version_number",
            )
        if basis_note is not None and not isinstance(basis_note, str):
            return _error("basis_not_cited", "basis_note must be a string or null", "basis_note")
        snapshot = self._latest_snapshot(draft.matter_reference)
        matched: Optional[MirroredVerification] = None
        orders: List[int] = []
        for ref in self._ordered_refs(draft.sections):
            row = self._row(snapshot, ref)
            if row is None:
                continue
            if (
                row.source_identifier == source_identifier
                and row.source_version_number == source_version_number
                and row.anchor_path == anchor_path
            ):
                matched = row
                break
        if matched is None:
            return _error(
                "basis_not_cited",
                "No verification cited in this draft matches that source, version and anchor",
                "anchor_path",
            )
        for section in draft.sections:
            if matched.verification_reference in section.verification_references:
                orders.append(section.section_order)
        draft.deadline_basis = DeadlineBasis(
            source_identifier=source_identifier,
            source_version_number=source_version_number,
            anchor_path=anchor_path,
            verification_reference=matched.verification_reference,
            basis_note=basis_note,
        )
        draft.updated_at = self.config.current_time
        self._event(
            "draft",
            draft.draft_id,
            "deadline_basis_set",
            {
                "source_identifier": source_identifier,
                "source_version_number": source_version_number,
                "anchor_path": anchor_path,
            },
        )
        return {
            "draft_id": draft.draft_id,
            "deadline_basis": draft.deadline_basis.model_dump(),
            "cited_by_section_orders": orders,
            "updated_at": draft.updated_at,
        }

    # ------------------------------------------------------------------
    # Tool: discard_packet_draft
    # ------------------------------------------------------------------
    @tool
    def discard_packet_draft(self, draft_id: str, reason: str) -> dict:
        """Abandons an unissued draft without consuming a version number or minting anything citable.

        Args:
            draft_id: Open draft identifier.
            reason: Non-blank reason the draft is abandoned.

        Returns:
            A dict with draft_id, packet_reference, matter_reference, status `discarded`, the reason,
            discarded_business_date and version_number_consumed (null). Issued versions are untouched.
        """
        draft = self._open_draft(draft_id)
        if draft is None:
            return _error("draft_not_open", "No open draft exists for that draft_id", "draft_id")
        if not isinstance(reason, str) or not reason.strip():
            return _error("reason_missing", "reason must not be blank", "reason")
        draft.status = "discarded"
        draft.discard_reason = reason
        draft.discarded_business_date = self._business_date()
        draft.updated_at = self.config.current_time
        packet_file = self.config.packet_files.get(draft.packet_reference)
        if packet_file is not None and packet_file.open_draft_id == draft.draft_id:
            packet_file.open_draft_id = None
        self._event(
            "draft",
            draft.draft_id,
            "draft_discarded",
            {"reason": reason, "intended_version_number": draft.intended_version_number},
        )
        return {
            "draft_id": draft.draft_id,
            "packet_reference": draft.packet_reference,
            "matter_reference": draft.matter_reference,
            "status": draft.status,
            "reason": draft.discard_reason,
            "discarded_business_date": draft.discarded_business_date,
            "version_number_consumed": None,
        }

    # ------------------------------------------------------------------
    # Tool: issue_packet_version
    # ------------------------------------------------------------------
    def _derive_source_index(
        self, snapshot: VerificationSummarySnapshot, refs: List[str]
    ) -> List[SourceIndexEntry]:
        index: List[SourceIndexEntry] = []
        for ref in refs:
            row = self._row(snapshot, ref)
            if row is None:
                continue
            existing = None
            for entry in index:
                if (
                    entry.source_identifier == row.source_identifier
                    and entry.source_version_number == row.source_version_number
                ):
                    existing = entry
                    break
            if existing is None:
                index.append(
                    SourceIndexEntry(
                        source_identifier=row.source_identifier,
                        source_version_number=row.source_version_number,
                        anchor_paths=[row.anchor_path],
                        propositions=[row.proposition],
                        verification_references=[row.verification_reference],
                        verified_as_of_date=row.verified_as_of_date,
                        standing_observed=row.outcome,
                    )
                )
                continue
            if row.anchor_path not in existing.anchor_paths:
                existing.anchor_paths.append(row.anchor_path)
            existing.propositions.append(row.proposition)
            if row.verification_reference not in existing.verification_references:
                existing.verification_references.append(row.verification_reference)
        return index

    @tool
    def issue_packet_version(
        self, matter_reference: str, draft_id: str, currency_as_of_date: Optional[str] = None
    ) -> dict:
        """Issues the numbered, immutable packet version MatterDesk attaches and DocketDesk cites.

        Args:
            matter_reference: Matter whose draft is issued; must match the draft's matter.
            draft_id: Open draft identifier to freeze into the version.
            currency_as_of_date: Optional snapshot as_of_date (YYYY-MM-DD) to confirm citations
                against; defaults to the matter's latest mirrored snapshot.

        Returns:
            The issued version: packet_reference, version_number, matter_reference, status,
            currency_date, issued_at, currency_snapshot_as_of_date, verified_through_date,
            supersedes_version_number, cited_verification_references, source_index, deadline_basis
            and the advisory `docketing_cutoff_passed`.
        """
        if not isinstance(matter_reference, str):
            return _error("invalid_matter_reference", "matter_reference must be a string", "matter_reference")
        packet_file = self._file_for_matter(matter_reference.strip())
        if packet_file is None:
            return _error(
                "packet_file_not_found",
                "No packet file exists for that matter_reference; open one with open_packet_file",
                "matter_reference",
            )
        if not isinstance(draft_id, str):
            return _error("no_open_draft", "draft_id must be a string", "draft_id")
        draft = self.config.drafts.get(draft_id)
        if draft is None or draft.status != "open":
            return _error(
                "no_open_draft",
                "No open draft exists for that draft_id",
                "draft_id",
            )
        if draft.packet_reference != packet_file.packet_reference:
            return _error(
                "draft_matter_mismatch",
                "That draft belongs to a different packet file than the named matter_reference",
                "draft_id",
            )
        if draft.matter_reference != packet_file.matter_reference:
            return _error(
                "draft_matter_mismatch",
                "The draft's matter_reference does not match the named matter",
                "matter_reference",
            )
        if not self._is_business_day():
            return self._non_business_day()
        if not draft.sections:
            return _error("no_sections", "The draft has no sections; add at least one before issuing", "draft_id")
        if draft.cover_statement is None or not draft.cover_statement.strip():
            return _error(
                "cover_missing",
                "The draft needs a non-blank cover statement before it can be issued",
                "draft_id",
            )
        if draft.deadline_basis is None:
            return _error(
                "deadline_basis_missing",
                "Set the deadline basis before issuing; DocketDesk reads it",
                "draft_id",
            )
        basis = draft.deadline_basis
        rule_cited = False
        for section in draft.sections:
            if section.section_kind == "deadline_rule" and basis.verification_reference in section.verification_references:
                rule_cited = True
                break
        if not rule_cited:
            return _error(
                "deadline_rule_section_missing",
                "A deadline_rule section must cite the verification named by the deadline basis",
                "draft_id",
            )
        if currency_as_of_date is not None:
            if not isinstance(currency_as_of_date, str) or _parse_calendar_date(currency_as_of_date) is None:
                return _error(
                    "currency_snapshot_unknown",
                    "currency_as_of_date must be a YYYY-MM-DD calendar date of an existing snapshot",
                    "currency_as_of_date",
                )
            snapshot = self._snapshot_by_as_of(packet_file.matter_reference, currency_as_of_date)
        else:
            snapshot = self._latest_snapshot(packet_file.matter_reference)
        if snapshot is None:
            return _error(
                "currency_snapshot_unknown",
                "No verification summary snapshot backs this issue; mirror one first",
                "currency_as_of_date",
            )
        cited = self._ordered_refs(draft.sections)
        citation_error = self._citation_error(packet_file.matter_reference, cited, snapshot, "draft_id")
        if citation_error is not None:
            return citation_error
        business_date = self._business_date()
        if snapshot.verified_through_date is not None and snapshot.verified_through_date < business_date:
            return _error(
                "currency_horizon_passed",
                "The named snapshot's verified_through_date precedes the issue business date; mirror a fresh summary",
                "currency_as_of_date",
            )

        versions = self._versions_of(packet_file.packet_reference)
        version_number = (versions[-1].version_number + 1) if versions else 1
        if version_number != draft.intended_version_number:
            draft.intended_version_number = version_number
        previous = self._current_version(packet_file)
        supersedes = versions[-1].version_number if versions else None
        version = PacketVersion(
            packet_reference=packet_file.packet_reference,
            version_number=version_number,
            matter_reference=packet_file.matter_reference,
            header=PacketHeader(
                matter_caption=packet_file.matter_caption,
                court_name=packet_file.court_name,
                case_number=packet_file.case_number,
                appointment_date=packet_file.appointment_date,
                appointment_time=packet_file.appointment_time,
            ),
            currency_date=business_date,
            issued_at=self.config.current_time,
            cover_statement=draft.cover_statement,
            sections=[PacketSection(**s.model_dump()) for s in draft.sections],
            source_index=self._derive_source_index(snapshot, cited),
            cited_verification_references=cited,
            currency_snapshot_as_of_date=snapshot.as_of_date,
            verified_through_date=snapshot.verified_through_date,
            deadline_basis=DeadlineBasis(**basis.model_dump()),
            status="current",
            supersedes_version_number=supersedes,
            superseded_by_version_number=None,
            header_revision_number=0,
            header_corrections=[],
        )
        if previous is not None:
            previous.status = "superseded"
            previous.superseded_by_version_number = version_number
        self.config.packet_versions[f"{version.packet_reference}#{version_number}"] = version
        packet_file.current_version_number = version_number
        packet_file.open_draft_id = None
        draft.status = "issued"
        draft.updated_at = self.config.current_time
        self._event(
            "version",
            f"{version.packet_reference}#{version_number}",
            "version_issued",
            {
                "matter_reference": version.matter_reference,
                "version_number": version_number,
                "currency_date": business_date,
                "supersedes_version_number": version.supersedes_version_number,
            },
        )
        return {
            "packet_reference": version.packet_reference,
            "version_number": version.version_number,
            "matter_reference": version.matter_reference,
            "status": version.status,
            "currency_date": version.currency_date,
            "issued_at": version.issued_at,
            "currency_snapshot_as_of_date": version.currency_snapshot_as_of_date,
            "verified_through_date": version.verified_through_date,
            "supersedes_version_number": version.supersedes_version_number,
            "docketing_cutoff_passed": self._local_time() > "16:00",
            "cited_verification_references": list(version.cited_verification_references),
            "source_index": [entry.model_dump() for entry in version.source_index],
            "deadline_basis": version.deadline_basis.model_dump(),
        }

    # ------------------------------------------------------------------
    # Tool: get_packet_version
    # ------------------------------------------------------------------
    def _citation_standing(
        self,
        version: PacketVersion,
        snapshot: Optional[VerificationSummarySnapshot],
    ) -> List[dict]:
        rows: List[dict] = []
        for ref in version.cited_verification_references:
            row = self._row(snapshot, ref)
            if row is None:
                rows.append(
                    {
                        "verification_reference": ref,
                        "source_identifier": None,
                        "source_version_number": None,
                        "anchor_path": None,
                        "citable": False,
                        "lapsed": True,
                        "outcome": None,
                        "exclusion_reason_code": "not_in_latest_snapshot",
                        "exclusion_reason_text": "The latest mirrored summary no longer lists this verification",
                    }
                )
                continue
            rows.append(
                {
                    "verification_reference": row.verification_reference,
                    "source_identifier": row.source_identifier,
                    "source_version_number": row.source_version_number,
                    "anchor_path": row.anchor_path,
                    "citable": row.citable,
                    "lapsed": not row.citable,
                    "outcome": row.outcome,
                    "exclusion_reason_code": row.exclusion_reason_code,
                    "exclusion_reason_text": row.exclusion_reason_text,
                }
            )
        return rows

    @tool
    def get_packet_version(self, packet_reference: str, version_number: int) -> dict:
        """Full readback of an issued version, including per-citation standing in the latest summary.

        Args:
            packet_reference: Stable packet reference from get_packet_file or open_packet_file.
            version_number: Issued version number for that packet reference, numbered from 1.

        Returns:
            A dict with header, cover_statement, ordered `sections`, `source_index`, `cited_verifications`
            with citable/lapsed standing now, currency_date, verified_through_date, deadline_basis,
            status, supersession and withdrawal links, and `header_corrections` in revision order.
        """
        if not isinstance(packet_reference, str):
            return _error("version_not_found", "packet_reference must be a string", "packet_reference")
        if isinstance(version_number, bool) or not isinstance(version_number, int):
            return _error("version_not_found", "version_number must be an integer JSON number", "version_number")
        version = self._version(packet_reference, version_number)
        if version is None:
            return _error(
                "version_not_found",
                "No issued version exists at that number for this packet reference",
                "version_number",
            )
        snapshot = self._latest_snapshot(version.matter_reference)
        corrections: List[dict] = []
        for correction in version.header_corrections:
            corrections.append(
                {
                    "revision_number": correction.revision_number,
                    "changed_fields": {
                        name: {"from": change.from_value, "to": change.to_value}
                        for name, change in correction.changed_fields.items()
                    },
                    "reason_code": correction.reason_code,
                    "correction_note": correction.correction_note,
                    "recorded_business_date": correction.recorded_business_date,
                    "recorded_at": correction.recorded_at,
                }
            )
        return {
            "packet_reference": version.packet_reference,
            "version_number": version.version_number,
            "matter_reference": version.matter_reference,
            "header": version.header.model_dump(),
            "status": version.status,
            "currency_date": version.currency_date,
            "issued_at": version.issued_at,
            "currency_snapshot_as_of_date": version.currency_snapshot_as_of_date,
            "verified_through_date": version.verified_through_date,
            "cover_statement": version.cover_statement,
            "sections": self._section_views(version.sections),
            "source_index": [entry.model_dump() for entry in version.source_index],
            "cited_verifications": self._citation_standing(version, snapshot),
            "deadline_basis": version.deadline_basis.model_dump(),
            "supersedes_version_number": version.supersedes_version_number,
            "superseded_by_version_number": version.superseded_by_version_number,
            "withdrawal_reason_code": version.withdrawal_reason_code,
            "withdrawal_note": version.withdrawal_note,
            "withdrawn_business_date": version.withdrawn_business_date,
            "header_revision_number": version.header_revision_number,
            "header_corrections": corrections,
        }

    # ------------------------------------------------------------------
    # Tool: check_packet_currency
    # ------------------------------------------------------------------
    @tool
    def check_packet_currency(self, packet_reference: str, version_number: Optional[int] = None) -> dict:
        """Reports whether an open draft or an issued version still rests only on citable verifications.

        Args:
            packet_reference: Packet reference whose draft or version is checked.
            version_number: Optional issued version number; omit to evaluate the file's open draft.

        Returns:
            A dict with the evaluated subject (kind, version_number, status), the citations checked with
            `citable_now`, `lapsed_citations` carrying the peer exclusion reason, `still_current`,
            `latest_snapshot_as_of_date` and `superseding_version_number`.
        """
        if not isinstance(packet_reference, str):
            return _error("version_not_found", "packet_reference must be a string", "packet_reference")
        packet_file = self.config.packet_files.get(packet_reference)
        if packet_file is None:
            return _error(
                "packet_file_not_found",
                "No packet file exists for that packet_reference",
                "packet_reference",
            )
        if version_number is not None and (
            isinstance(version_number, bool) or not isinstance(version_number, int)
        ):
            return _error("version_not_found", "version_number must be an integer JSON number", "version_number")
        snapshot = self._latest_snapshot(packet_file.matter_reference)
        if version_number is None:
            draft = self.config.drafts.get(packet_file.open_draft_id) if packet_file.open_draft_id else None
            if draft is None or draft.status != "open":
                return _error(
                    "no_open_draft",
                    "No open draft exists and no version_number was supplied",
                    "version_number",
                )
            refs = self._ordered_refs(draft.sections)
            evaluated = {
                "kind": "draft",
                "draft_id": draft.draft_id,
                "intended_version_number": draft.intended_version_number,
                "status": draft.status,
            }
            superseding: Optional[int] = None
        else:
            version = self._version(packet_reference, version_number)
            if version is None:
                return _error(
                    "version_not_found",
                    "No issued version exists at that number for this packet reference",
                    "version_number",
                )
            refs = list(version.cited_verification_references)
            evaluated = {"kind": "version", "version_number": version.version_number, "status": version.status}
            superseding = version.superseded_by_version_number
        citations: List[dict] = []
        lapsed: List[dict] = []
        for ref in refs:
            row = self._row(snapshot, ref)
            citable_now = row is not None and row.citable
            citations.append(
                {
                    "verification_reference": ref,
                    "source_identifier": row.source_identifier if row is not None else None,
                    "source_version_number": row.source_version_number if row is not None else None,
                    "anchor_path": row.anchor_path if row is not None else None,
                    "citable_now": citable_now,
                }
            )
            if not citable_now:
                lapsed.append(
                    {
                        "verification_reference": ref,
                        "source_identifier": row.source_identifier if row is not None else None,
                        "source_version_number": row.source_version_number if row is not None else None,
                        "anchor_path": row.anchor_path if row is not None else None,
                        "exclusion_reason_code": (
                            row.exclusion_reason_code if row is not None else "not_in_latest_snapshot"
                        ),
                        "exclusion_reason_text": (
                            row.exclusion_reason_text
                            if row is not None
                            else "The latest mirrored summary no longer lists this verification"
                        ),
                    }
                )
        return {
            "packet_reference": packet_reference,
            "evaluated": evaluated,
            "latest_snapshot_as_of_date": snapshot.as_of_date if snapshot is not None else None,
            "still_current": not lapsed,
            "citations": citations,
            "lapsed_citations": lapsed,
            "superseding_version_number": superseding,
        }

    # ------------------------------------------------------------------
    # Tool: get_deadline_basis
    # ------------------------------------------------------------------
    @tool
    def get_deadline_basis(self, packet_reference: str, version_number: int) -> dict:
        """The DocketDesk read: the rule source, version, anchor and verification a deadline rests on.

        Args:
            packet_reference: Packet reference of the version the deadline rests on.
            version_number: Version number of that packet.

        Returns:
            A dict with matter_reference, `deadline_basis`, currency_date, verified_through_date,
            version status, `is_current_version`, `basis_standing_now` (citable, lapsed, outcome and
            peer exclusion reason) and latest_snapshot_as_of_date. No date is computed.
        """
        if not isinstance(packet_reference, str):
            return _error("version_not_found", "packet_reference must be a string", "packet_reference")
        if isinstance(version_number, bool) or not isinstance(version_number, int):
            return _error("version_not_found", "version_number must be an integer JSON number", "version_number")
        version = self._version(packet_reference, version_number)
        if version is None:
            return _error(
                "version_not_found",
                "No issued version exists at that number for this packet reference",
                "version_number",
            )
        packet_file = self.config.packet_files.get(packet_reference)
        snapshot = self._latest_snapshot(version.matter_reference)
        basis_ref = version.deadline_basis.verification_reference
        row = self._row(snapshot, basis_ref)
        if row is None:
            standing = {
                "citable": False,
                "lapsed": True,
                "outcome": None,
                "exclusion_reason_code": "not_in_latest_snapshot",
                "exclusion_reason_text": "The latest mirrored summary no longer lists this verification",
            }
        else:
            standing = {
                "citable": row.citable,
                "lapsed": not row.citable,
                "outcome": row.outcome,
                "exclusion_reason_code": row.exclusion_reason_code,
                "exclusion_reason_text": row.exclusion_reason_text,
            }
        return {
            "packet_reference": version.packet_reference,
            "version_number": version.version_number,
            "matter_reference": version.matter_reference,
            "status": version.status,
            "is_current_version": (
                packet_file is not None and packet_file.current_version_number == version.version_number
            ),
            "currency_date": version.currency_date,
            "verified_through_date": version.verified_through_date,
            "deadline_basis": version.deadline_basis.model_dump(),
            "basis_standing_now": standing,
            "latest_snapshot_as_of_date": snapshot.as_of_date if snapshot is not None else None,
        }

    # ------------------------------------------------------------------
    # Tool: correct_packet_header
    # ------------------------------------------------------------------
    @tool
    def correct_packet_header(
        self,
        packet_reference: str,
        version_number: int,
        reason_code: HeaderCorrectionReasonCode,
        matter_caption: Optional[str] = None,
        court_name: Optional[str] = None,
        case_number: Optional[str] = None,
        appointment_date: Optional[str] = None,
        appointment_time: Optional[str] = None,
        correction_note: Optional[str] = None,
    ) -> dict:
        """Repairs a typo in an issued version's header by appending a numbered header revision.

        Args:
            packet_reference: Packet reference of the version being corrected.
            version_number: Version number being corrected.
            reason_code: One of caption_typo, court_name_correction, case_number_typo,
                appointment_label_correction, matter_caption_updated.
            matter_caption: Optional replacement display caption.
            court_name: Optional replacement court name.
            case_number: Optional replacement case number.
            appointment_date: Optional replacement appointment date (YYYY-MM-DD), a Tuesday or
                Thursday on or after the current business date.
            appointment_time: Optional replacement appointment time (HH:MM), 13:00-16:30.
            correction_note: Optional free-text note explaining the repair.

        Returns:
            A dict with packet_reference, version_number, header_revision_number, the resulting
            `header` and the appended `correction` with each changed field's from/to values.
        """
        if not isinstance(packet_reference, str):
            return _error("version_not_found", "packet_reference must be a string", "packet_reference")
        if isinstance(version_number, bool) or not isinstance(version_number, int):
            return _error("version_not_found", "version_number must be an integer JSON number", "version_number")
        version = self._version(packet_reference, version_number)
        if version is None:
            return _error(
                "version_not_found",
                "No issued version exists at that number for this packet reference",
                "version_number",
            )
        if version.status == "withdrawn":
            return _error(
                "version_already_withdrawn",
                "A withdrawn version cannot be corrected",
                "version_number",
            )
        if not isinstance(reason_code, str) or reason_code not in HEADER_CORRECTION_REASON_CODES:
            return _error(
                "invalid_reason_code",
                "reason_code must be one of " + ", ".join(HEADER_CORRECTION_REASON_CODES),
                "reason_code",
            )
        for name, value in (
            ("matter_caption", matter_caption),
            ("court_name", court_name),
            ("case_number", case_number),
            ("appointment_date", appointment_date),
            ("appointment_time", appointment_time),
            ("correction_note", correction_note),
        ):
            if value is not None and not isinstance(value, str):
                return _error("invalid_argument_type", f"{name} must be a string or null", name)
        supplied = [
            (name, value)
            for name, value in (
                ("matter_caption", matter_caption),
                ("court_name", court_name),
                ("case_number", case_number),
                ("appointment_date", appointment_date),
                ("appointment_time", appointment_time),
            )
            if value is not None
        ]
        if not supplied:
            return _error(
                "no_fields_supplied",
                "Supply at least one header field to correct: matter_caption, court_name, case_number, appointment_date or appointment_time",
                "matter_caption",
            )
        if appointment_date is not None or appointment_time is not None:
            next_date = appointment_date if appointment_date is not None else version.header.appointment_date
            next_time = appointment_time if appointment_time is not None else version.header.appointment_time
            appointment_error = self._validate_appointment_label(next_date, next_time)
            if appointment_error is not None:
                return appointment_error
        changed: Dict[str, FieldChange] = {}
        for name, value in supplied:
            before = getattr(version.header, name)
            if before == value:
                continue
            changed[name] = FieldChange(from_value=before, to_value=value)
        if not changed:
            return _error(
                "no_fields_supplied",
                "The supplied values already match the stored header; nothing to correct",
                "matter_caption",
            )
        revision_number = len(version.header_corrections) + 1
        correction = PacketHeaderCorrection(
            revision_number=revision_number,
            changed_fields=changed,
            reason_code=reason_code,
            correction_note=correction_note,
            recorded_business_date=self._business_date(),
            recorded_at=self.config.current_time,
        )
        for name, change in changed.items():
            setattr(version.header, name, change.to_value)
        version.header_corrections.append(correction)
        version.header_revision_number = revision_number
        self._event(
            "version",
            f"{packet_reference}#{version_number}",
            "header_corrected",
            {"reason_code": reason_code, "revision_number": revision_number, "fields": ", ".join(sorted(changed))},
        )
        return {
            "packet_reference": version.packet_reference,
            "version_number": version.version_number,
            "header_revision_number": version.header_revision_number,
            "header": version.header.model_dump(),
            "correction": {
                "revision_number": correction.revision_number,
                "changed_fields": {
                    name: {"from": change.from_value, "to": change.to_value}
                    for name, change in correction.changed_fields.items()
                },
                "reason_code": correction.reason_code,
                "correction_note": correction.correction_note,
                "recorded_business_date": correction.recorded_business_date,
                "recorded_at": correction.recorded_at,
            },
        }

    # ------------------------------------------------------------------
    # Tool: withdraw_packet_version
    # ------------------------------------------------------------------
    @tool
    def withdraw_packet_version(
        self,
        packet_reference: str,
        version_number: int,
        reason_code: WithdrawalReasonCode,
        withdrawal_note: str,
    ) -> dict:
        """Terminally withdraws an issued version while keeping it fully readable for peers.

        Args:
            packet_reference: Packet reference of the version being withdrawn.
            version_number: Version number being withdrawn.
            reason_code: One of wrong_matter_reference, content_error, issued_in_error,
                basis_no_longer_supported, appointment_cancelled, duplicate_version.
            withdrawal_note: Non-blank note explaining the withdrawal, shown to peers.

        Returns:
            A dict with packet_reference, version_number, matter_reference, status `withdrawn`, the
            reason code, note and business date, supersession links and
            `file_current_version_number` (null when this was the current version).
        """
        if not isinstance(packet_reference, str):
            return _error("version_not_found", "packet_reference must be a string", "packet_reference")
        if isinstance(version_number, bool) or not isinstance(version_number, int):
            return _error("version_not_found", "version_number must be an integer JSON number", "version_number")
        version = self._version(packet_reference, version_number)
        if version is None:
            return _error(
                "version_not_found",
                "No issued version exists at that number for this packet reference",
                "version_number",
            )
        if version.status == "withdrawn":
            return _error("already_withdrawn", "This version is already withdrawn", "version_number")
        if not isinstance(reason_code, str) or reason_code not in WITHDRAWAL_REASON_CODES:
            return _error(
                "invalid_reason_code",
                "reason_code must be one of " + ", ".join(WITHDRAWAL_REASON_CODES),
                "reason_code",
            )
        if not isinstance(withdrawal_note, str) or not withdrawal_note.strip():
            return _error("withdrawal_note_missing", "withdrawal_note must not be blank", "withdrawal_note")
        version.status = "withdrawn"
        version.withdrawal_reason_code = reason_code
        version.withdrawal_note = withdrawal_note
        version.withdrawn_business_date = self._business_date()
        packet_file = self.config.packet_files.get(packet_reference)
        if packet_file is not None and packet_file.current_version_number == version_number:
            packet_file.current_version_number = None
        self._event(
            "version",
            f"{packet_reference}#{version_number}",
            "version_withdrawn",
            {"reason_code": reason_code, "note": withdrawal_note},
        )
        return {
            "packet_reference": version.packet_reference,
            "version_number": version.version_number,
            "matter_reference": version.matter_reference,
            "status": version.status,
            "withdrawal_reason_code": version.withdrawal_reason_code,
            "withdrawal_note": version.withdrawal_note,
            "withdrawn_business_date": version.withdrawn_business_date,
            "supersedes_version_number": version.supersedes_version_number,
            "superseded_by_version_number": version.superseded_by_version_number,
            "file_current_version_number": packet_file.current_version_number if packet_file else None,
        }


TOOL_CLASS = PacketDesk

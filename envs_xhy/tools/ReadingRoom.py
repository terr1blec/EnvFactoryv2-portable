"""ReadingRoom: the signed-in reader's own portal at Marston Library, Calder University."""

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


CHECKSUM_RE = re.compile(r"^[0-9a-fA-F]{64}$")

REQUESTED_OUTPUT_TYPES = ["exact_identifiers", "corrected_citation", "source_section"]
REQUEST_STATUSES = [
    "filed_awaiting_library",
    "version_issued",
    "already_current",
    "awaiting_replacement_version",
]
VERSION_STATUSES = ["current", "superseded", "voided"]
CITATION_STATUSES = ["current", "uncitable_pending_reverification", "withdrawn"]
LOCATOR_TYPES = ["pdf_page", "encyclopedia_section_anchor", "latex_source_line_range"]
OPENING_RESULT_CODES = [
    "resolved",
    "refused_version_voided",
    "refused_entry_uncitable",
    "refused_locator_withdrawn",
    "refused_passage_unavailable",
]
IDENTIFIER_SCHEME_DESKS = {
    "doi": "ScholarIndex",
    "isbn": "TitleIndex",
    "study_registration": "StudyRegistry",
}
CONTENT_KIND_BY_LOCATOR = {
    "pdf_page": "pdf_page",
    "encyclopedia_section_anchor": "encyclopedia_section",
    "latex_source_line_range": "latex_source_file",
}
STANDING_LABELS = {
    "clear": "No correction on record",
    "correction_notice": "Correction notice",
    "expression_of_concern": "Expression of concern",
    "retracted": "Retracted",
    "removed": "Removed",
    "superseded": "Superseded",
    "reinstated": "Reinstated",
    "untracked": "Correction standing not tracked",
}
NOTICE_CHANNELS = ["email", "sms"]
ACCOUNT_STATUSES = ["active", "suspended"]
VOID_REASON_CODES = ["issued_in_error", "wrong_reader", "wrong_entry_set"]

TIME_ZONE = "America/Chicago"
OPEN_HOURS = "09:00-17:00"
SAME_DAY_CUTOFF = "16:00"
WORKING_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
CATALOGUE_CURRENCY_AS_OF = "2026-07-17"


class _Refusal(Exception):
    """A controlled refusal carrying the portal's error envelope fields."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant that must carry an explicit timezone offset."""
    if not isinstance(value, str):
        raise ValueError("must be an ISO-8601 string with a timezone offset")
    text = value.strip()
    if not text:
        raise ValueError("must not be blank")
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError("is not a valid ISO-8601 instant")
    if parsed.tzinfo is None:
        raise ValueError("must carry an explicit timezone offset")
    return parsed


def _parse_calendar_date(value: str) -> date:
    """Parse a zero-padded YYYY-MM-DD calendar date."""
    if not isinstance(value, str):
        raise ValueError("must be a YYYY-MM-DD string")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError("must be a valid YYYY-MM-DD date")
    if parsed.isoformat() != value:
        raise ValueError("must be a zero-padded YYYY-MM-DD date")
    return parsed


def _nth_sunday(year: int, month: int, nth: int) -> date:
    first = date(year, month, 1)
    shift = (6 - first.weekday()) % 7
    return first + timedelta(days=shift + 7 * (nth - 1))


def _chicago_offset_hours(instant: datetime) -> int:
    utc = instant.astimezone(timezone.utc)
    start = datetime.combine(_nth_sunday(utc.year, 3, 2), time(8, 0), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(utc.year, 11, 1), time(7, 0), tzinfo=timezone.utc)
    if start <= utc < end:
        return -5
    return -6


def _chicago(instant: datetime) -> datetime:
    utc = instant.astimezone(timezone.utc)
    return utc.astimezone(timezone(timedelta(hours=_chicago_offset_hours(utc))))


def _next_business_day(day: date) -> date:
    candidate = day + timedelta(days=1)
    while candidate.weekday() >= 5:
        candidate = candidate + timedelta(days=1)
    return candidate


def _target_view(locator_type: str, target: "LocatorTarget") -> dict:
    if locator_type == "pdf_page":
        return {"page": target.page, "destination_label": target.destination_label}
    if locator_type == "encyclopedia_section_anchor":
        return {"anchor_id": target.anchor_id}
    return {
        "file_path": target.file_path,
        "start_line": target.start_line,
        "end_line": target.end_line,
    }


class ReaderAccount(BaseModel):
    reader_account_ref: str = Field(default="RDR-0001", description="Stable local reader reference.")
    display_name: str = Field(default="Nell Okonkwo", description="Name sent as reader_display_name.")
    university_email: str = Field(default="n.okonkwo@calder.edu", description="Calder University e-mail.")
    programme: str = Field(
        default="Doctoral candidate, Department of History, Calder University",
        description="Programme and department note.",
    )
    account_status: Literal["active", "suspended"] = Field(
        default="active", description="Only an active account may file or read."
    )
    notice_channel: Literal["email", "sms"] = Field(default="email", description="Channel for version notices.")
    notice_destination: str = Field(default="n.okonkwo@calder.edu", description="Address or number for notices.")
    created_at: str = Field(default="2026-06-01T14:20:00+00:00", description="UTC instant the account was created.")
    last_signed_in_at: str = Field(
        default="2026-07-20T15:00:00+00:00", description="UTC instant of the current sign-in."
    )


class RequestDraft(BaseModel):
    draft_id: str = Field(description="Local draft reference.")
    reader_account_ref: str = Field(description="Owner of the draft.")
    claim_as_stated: str = Field(description="The claim the reader wants evidenced.")
    citation_as_held: str = Field(description="The citation exactly as held, one verbatim block.")
    requested_output_type: Literal["exact_identifiers", "corrected_citation", "source_section"] = Field(
        description="What the reader needs back."
    )
    created_at: str = Field(description="UTC instant the draft was first saved.")
    updated_at: str = Field(description="UTC instant of the most recent replacement.")


class EvidenceRequest(BaseModel):
    request_ref: str = Field(description="Request reference minted at filing; the shared case key.")
    reader_account_ref: str = Field(description="Owning account.")
    reader_display_name: str = Field(description="Display name snapshot at filing.")
    filed_at: str = Field(description="UTC instant of filing.")
    claim_as_stated: str = Field(description="The claim exactly as filed.")
    citation_as_held: str = Field(description="The citation exactly as filed, one verbatim block.")
    requested_output_type: Literal["exact_identifiers", "corrected_citation", "source_section"] = Field(
        description="The output the reader asked for."
    )
    same_day_commitment: bool = Field(description="True when filed 09:00-16:00 America/Chicago on a weekday.")
    expected_work_date: str = Field(description="America/Chicago local date the library is expected to work it.")
    latest_version_number: Optional[int] = Field(default=None, description="Highest recorded version number.")
    status: Literal[
        "filed_awaiting_library",
        "version_issued",
        "already_current",
        "awaiting_replacement_version",
    ] = Field(default="filed_awaiting_library", description="Reader-facing status projection.")
    library_case_reference: Optional[str] = Field(default=None, description="Opaque library-side case reference.")


class EntryIdentifier(BaseModel):
    scheme: Literal["doi", "isbn", "study_registration"] = Field(description="Identifier scheme.")
    value: str = Field(description="Identifier value shown verbatim.")
    owning_desk: Literal["ScholarIndex", "TitleIndex", "StudyRegistry"] = Field(
        description="Desk that owns this fact."
    )


class LocatorTarget(BaseModel):
    page: Optional[int] = Field(default=None, description="PDF page number.")
    destination_label: Optional[str] = Field(default=None, description="Named PDF destination label.")
    anchor_id: Optional[str] = Field(default=None, description="Encyclopedia section anchor id.")
    file_path: Optional[str] = Field(default=None, description="LaTeX source file path.")
    start_line: Optional[int] = Field(default=None, description="First line of the source range.")
    end_line: Optional[int] = Field(default=None, description="Last line of the source range.")


class Locator(BaseModel):
    locator_ref: str = Field(description="Locator reference, unique within the version.")
    locator_type: Literal["pdf_page", "encyclopedia_section_anchor", "latex_source_line_range"] = Field(
        description="Kind of target."
    )
    target: LocatorTarget = Field(description="Target in that kind's own vocabulary.")
    target_label: str = Field(description="Reader-facing target label.")
    held_object_title: str = Field(description="Title of the object the locator points into.")
    file_version_number: str = Field(description="Repository's own version label for the file.")
    checksum: str = Field(description="SHA-256 hex digest of the file version, shown verbatim.")
    effective_status: Literal["resolves", "withdrawn"] = Field(default="resolves", description="As reported.")


class CorrectionStanding(BaseModel):
    standing_code: Literal[
        "clear",
        "correction_notice",
        "expression_of_concern",
        "retracted",
        "removed",
        "superseded",
        "reinstated",
        "untracked",
    ] = Field(description="Correction standing as reported by the corrections librarian.")
    standing_label: str = Field(description="Plain label printed beside the citation.")
    controlling_notice_ref: Optional[str] = Field(default=None, description="Controlling notice reference.")
    notice_type: Optional[str] = Field(default=None, description="Notice type reported by ErrataDesk.")
    effective_date: Optional[str] = Field(default=None, description="Notice effective date, YYYY-MM-DD.")
    statement: str = Field(default="", description="Plain statement shown beside the citation.")


class Disagreement(BaseModel):
    field_code: str = Field(description="Field the readings disagree on.")
    reading_a: str = Field(description="First reading, kept as given.")
    reading_b: str = Field(description="Second reading, kept as given.")


class PublishedPassage(BaseModel):
    locator_ref: str = Field(description="The locator this passage belongs to.")
    content_kind: Literal["pdf_page", "encyclopedia_section", "latex_source_file"] = Field(
        description="Kind of passage content."
    )
    target: LocatorTarget = Field(description="Same target as the locator.")
    content: str = Field(description="Page text, section text or source lines in range.")
    checksum: str = Field(description="SHA-256 hex of the file version the excerpt was taken from.")
    availability: Literal["resolves", "unavailable"] = Field(default="resolves", description="Availability.")


class BibliographyEntry(BaseModel):
    sequence: int = Field(description="Position of the entry within the version, from 1.")
    entry_label: str = Field(description="Reader-facing entry label.")
    corrected_citation: str = Field(description="The citation as corrected, one text block.")
    identifiers: List[EntryIdentifier] = Field(default_factory=list, description="Identifiers with owning desks.")
    locator: Optional[Locator] = Field(default=None, description="Locator bound to one file version.")
    correction_standing: CorrectionStanding = Field(description="Correction standing printed beside the citation.")
    disagreements: List[Disagreement] = Field(default_factory=list, description="Both readings of each disagreement.")
    unverifiable_note: Optional[str] = Field(default=None, description="Plain note of anything unverified.")
    citation_status: Literal["current", "uncitable_pending_reverification", "withdrawn"] = Field(
        default="current", description="Citation status as reported by the library."
    )
    passage: Optional[PublishedPassage] = Field(default=None, description="Content behind the locator.")


class BibliographyVersion(BaseModel):
    version_id: str = Field(description="Composite identity of the version.")
    request_ref: str = Field(description="The request this version was issued against.")
    version_number: int = Field(description="1-based, per request, never reused.")
    issued_at: str = Field(description="UTC instant the library issued the version.")
    verification_as_of: str = Field(description="UTC instant the verification stands at.")
    watch_currency_as_of: str = Field(description="UTC instant the corrections watch was last checked.")
    catalogue_currency_as_of: str = Field(description="Date the catalogue holdings were current through.")
    supersedes_version_number: Optional[int] = Field(default=None, description="The predecessor version.")
    status: Literal["current", "superseded", "voided"] = Field(default="current", description="Version status.")
    superseded_by_version_number: Optional[int] = Field(default=None, description="Successor version.")
    request_outcome: Literal["issued", "already_current"] = Field(default="issued", description="Outcome.")
    void_reason_code: Optional[Literal["issued_in_error", "wrong_reader", "wrong_entry_set"]] = Field(
        default=None, description="Reason the version was voided."
    )
    void_note: Optional[str] = Field(default=None, description="Stated reason for the void.")
    notice_destination_at_issue: str = Field(description="Notice destination in force at publication.")
    published_to_reader_at: str = Field(description="UTC instant the version became readable here.")
    entries: List[BibliographyEntry] = Field(default_factory=list, description="Ordered entries.")


class WithdrawnFileVersion(BaseModel):
    withdrawal_id: str = Field(description="Local reference for the withdrawal record.")
    request_ref: str = Field(description="The request whose versions are affected.")
    checksum: str = Field(description="SHA-256 hex of the withdrawn file version.")
    file_version_number: str = Field(description="Repository version label of the withdrawn file.")
    recorded_at: str = Field(description="UTC instant the portal learned of the withdrawal.")
    recorded_from_version_number: int = Field(description="Version whose entry reported the withdrawal.")


class PassageOpening(BaseModel):
    opening_ref: str = Field(description="Local opening reference.")
    request_ref: str = Field(description="The request the version belongs to.")
    version_number: int = Field(description="The version opened.")
    locator_ref: str = Field(description="The locator that was requested.")
    opened_at: str = Field(description="UTC instant of the attempt.")
    result_code: Literal[
        "resolved",
        "refused_version_voided",
        "refused_entry_uncitable",
        "refused_locator_withdrawn",
        "refused_passage_unavailable",
    ] = Field(description="Outcome of the attempt.")
    detail: str = Field(description="One sentence the reader sees explaining the outcome.")


class ReaderEvent(BaseModel):
    event_ref: str = Field(description="Local event reference.")
    event_type: Literal[
        "draft_saved",
        "draft_discarded",
        "request_filed",
        "version_published",
        "version_superseded",
        "version_voided",
        "passage_opened",
        "passage_refused",
        "notice_destination_changed",
    ] = Field(description="What happened.")
    request_ref: Optional[str] = Field(default=None, description="The request the event concerns.")
    version_number: Optional[int] = Field(default=None, description="The version concerned, when any.")
    occurred_at: str = Field(description="UTC instant of the event.")
    summary: str = Field(description="One plain sentence describing what happened.")


class ReadingRoomState(BaseModel):
    reader: ReaderAccount = Field(default_factory=ReaderAccount, description="The signed-in reader.")
    drafts: Dict[str, RequestDraft] = Field(default_factory=dict, description="Unsent drafts keyed by draft_id.")
    requests: Dict[str, EvidenceRequest] = Field(default_factory=dict, description="Filed requests keyed by request_ref.")
    versions: Dict[str, BibliographyVersion] = Field(
        default_factory=dict, description="Issued versions keyed by version_id."
    )
    withdrawn_file_versions: Dict[str, WithdrawnFileVersion] = Field(
        default_factory=dict, description="Withdrawn file versions keyed by withdrawal_id."
    )
    passage_openings: Dict[str, PassageOpening] = Field(
        default_factory=dict, description="Locator openings keyed by opening_ref."
    )
    reader_events: Dict[str, ReaderEvent] = Field(default_factory=dict, description="Portal trail keyed by event_ref.")
    request_seq: int = Field(default=0, description="Last request reference sequence issued.")
    draft_seq: int = Field(default=0, description="Last draft reference sequence issued.")
    opening_seq: int = Field(default=0, description="Last opening reference sequence issued.")
    event_seq: int = Field(default=0, description="Last event reference sequence issued.")
    withdrawal_seq: int = Field(default=0, description="Last withdrawal reference sequence issued.")
    current_time: str = Field(default="2026-07-20T15:00:00+00:00", description="Portal clock, UTC.")


AUTHORING_POLICY = {
    "seed": [
        "/reader/display_name",
        "/reader/university_email",
        "/reader/programme",
        "/reader/account_status",
        "/reader/notice_channel",
        "/reader/notice_destination",
    ],
    "advance": [],
    "protected": [
        "/reader/reader_account_ref",
        "/reader/created_at",
        "/reader/last_signed_in_at",
        "/current_time",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the portal state."""
    reader = after.get("reader") or {}
    channel = reader.get("notice_channel")
    if channel not in NOTICE_CHANNELS:
        raise ValueError(
            f"reader.notice_channel must be one of {', '.join(NOTICE_CHANNELS)}; got {channel!r}."
        )
    destination = reader.get("notice_destination")
    if not isinstance(destination, str) or not destination.strip():
        raise ValueError("reader.notice_destination must be a non-blank address or number.")
    status = reader.get("account_status")
    if status not in ACCOUNT_STATUSES:
        raise ValueError(
            f"reader.account_status must be one of {', '.join(ACCOUNT_STATUSES)}; got {status!r}."
        )
    if mode == "seed":
        for key in (
            "drafts",
            "requests",
            "versions",
            "withdrawn_file_versions",
            "passage_openings",
            "reader_events",
        ):
            if before.get(key) != after.get(key):
                raise ValueError(
                    f"{key} holds records created by the reader or by the library's publishing tool; "
                    "Seed may not add, replace or remove them."
                )
    for ref, request in (after.get("requests") or {}).items():
        if request.get("request_ref") != ref:
            raise ValueError(
                f"requests[{ref!r}].request_ref must equal its key; got {request.get('request_ref')!r}."
            )
        if request.get("reader_account_ref") != reader.get("reader_account_ref"):
            raise ValueError(
                f"requests[{ref!r}].reader_account_ref must be {reader.get('reader_account_ref')!r}; "
                f"got {request.get('reader_account_ref')!r}."
            )
        if request.get("requested_output_type") not in REQUESTED_OUTPUT_TYPES:
            raise ValueError(
                f"requests[{ref!r}].requested_output_type must be one of "
                f"{', '.join(REQUESTED_OUTPUT_TYPES)}; got {request.get('requested_output_type')!r}."
            )


class ReadingRoom:
    """The signed-in reader's own portal at Marston Library."""

    def __init__(self, config: dict):
        self.config = ReadingRoomState(**config)

    # ---------------------------------------------------------------- helpers

    def _now(self) -> str:
        return self.config.current_time

    def _now_instant(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _reader(self) -> ReaderAccount:
        return self.config.reader

    def _active(self) -> None:
        if self._reader().account_status != "active":
            raise _Refusal("account_inactive", "This reader account is not active.", None)

    def _local_now(self) -> datetime:
        return _chicago(self._now_instant())

    def _draft_for_reader(self) -> Optional[RequestDraft]:
        for draft in self.config.drafts.values():
            if draft.reader_account_ref == self._reader().reader_account_ref:
                return draft
        return None

    def _own_request(self, request_ref: str) -> EvidenceRequest:
        if not isinstance(request_ref, str):
            raise _Refusal("request_not_found", "No request with that reference belongs to this reader.", "request_ref")
        request = self.config.requests.get(request_ref)
        if request is None or request.reader_account_ref != self._reader().reader_account_ref:
            raise _Refusal(
                "request_not_found",
                "No request with that reference belongs to this reader.",
                "request_ref",
            )
        return request

    def _versions_for(self, request_ref: str) -> List[BibliographyVersion]:
        rows = [v for v in self.config.versions.values() if v.request_ref == request_ref]
        rows.sort(key=lambda v: v.version_number)
        return rows

    def _current_version(self, request_ref: str) -> Optional[BibliographyVersion]:
        for version in self._versions_for(request_ref):
            if version.status == "current":
                return version
        return None

    def _request_status(self, request: EvidenceRequest) -> str:
        versions = self._versions_for(request.request_ref)
        if not versions:
            return "filed_awaiting_library"
        latest = versions[-1]
        if latest.status == "current":
            return "already_current" if latest.request_outcome == "already_current" else "version_issued"
        return "awaiting_replacement_version"

    def _withdrawn_checksums(self, request_ref: str) -> List[str]:
        return [
            row.checksum
            for row in self.config.withdrawn_file_versions.values()
            if row.request_ref == request_ref
        ]

    def _effective_entry(self, entry: BibliographyEntry, withdrawn: List[str]):
        locator_status = None
        if entry.locator is not None:
            stored_withdrawn = entry.locator.effective_status == "withdrawn"
            locator_status = "withdrawn" if (stored_withdrawn or entry.locator.checksum in withdrawn) else "resolves"
        if entry.citation_status == "withdrawn":
            citation_status = "withdrawn"
        elif entry.citation_status == "current" and locator_status == "withdrawn":
            citation_status = "uncitable_pending_reverification"
        else:
            citation_status = entry.citation_status
        return citation_status, locator_status

    def _entry_view(self, entry: BibliographyEntry, withdrawn: List[str], version_voided: bool) -> dict:
        citation_status, locator_status = self._effective_entry(entry, withdrawn)
        locator_view = None
        if entry.locator is not None:
            loc = entry.locator
            locator_view = {
                "locator_ref": loc.locator_ref,
                "locator_type": loc.locator_type,
                "target": _target_view(loc.locator_type, loc.target),
                "target_label": loc.target_label,
                "held_object_title": loc.held_object_title,
                "file_version_number": loc.file_version_number,
                "checksum": loc.checksum,
                "effective_status": locator_status,
            }
        standing = entry.correction_standing
        return {
            "sequence": entry.sequence,
            "entry_label": entry.entry_label,
            "corrected_citation": entry.corrected_citation,
            "identifiers": [
                {"scheme": item.scheme, "value": item.value, "owning_desk": item.owning_desk}
                for item in entry.identifiers
            ],
            "locator": locator_view,
            "correction_standing": {
                "standing_code": standing.standing_code,
                "standing_label": standing.standing_label,
                "controlling_notice_ref": standing.controlling_notice_ref,
                "notice_type": standing.notice_type,
                "effective_date": standing.effective_date,
                "statement": standing.statement,
            },
            "disagreements": [
                {"field_code": item.field_code, "reading_a": item.reading_a, "reading_b": item.reading_b}
                for item in entry.disagreements
            ],
            "unverifiable_note": entry.unverifiable_note,
            "citation_status": citation_status,
            "citable": (not version_voided) and citation_status == "current",
        }

    def _request_summary(self, request: EvidenceRequest) -> dict:
        current = self._current_version(request.request_ref)
        return {
            "request_ref": request.request_ref,
            "filed_at": request.filed_at,
            "requested_output_type": request.requested_output_type,
            "status": self._request_status(request),
            "latest_version_number": request.latest_version_number,
            "current_version_number": current.version_number if current is not None else None,
            "version_count": len(self._versions_for(request.request_ref)),
        }

    def _append_event(
        self,
        event_type: str,
        summary: str,
        request_ref: Optional[str] = None,
        version_number: Optional[int] = None,
    ) -> None:
        seq = self.config.event_seq
        while True:
            seq += 1
            ref = f"EVT-{seq:04d}"
            if ref not in self.config.reader_events:
                break
        self.config.event_seq = seq
        self.config.reader_events[ref] = ReaderEvent(
            event_ref=ref,
            event_type=event_type,
            request_ref=request_ref,
            version_number=version_number,
            occurred_at=self._now(),
            summary=summary,
        )

    def _mint(self, counter_attr: str, prefix: str, taken) -> str:
        value = getattr(self.config, counter_attr)
        while True:
            value += 1
            ref = f"{prefix}-{value:04d}"
            if ref not in taken:
                break
        setattr(self.config, counter_attr, value)
        return ref

    def _mint_request_ref(self, filed_instant: datetime) -> str:
        year = _chicago(filed_instant).year
        value = self.config.request_seq
        while True:
            value += 1
            ref = f"RR-{year}-{value:04d}"
            if ref not in self.config.requests:
                break
        self.config.request_seq = value
        return ref

    def _draft_view(self, draft: RequestDraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "claim_as_stated": draft.claim_as_stated,
            "citation_as_held": draft.citation_as_held,
            "requested_output_type": draft.requested_output_type,
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
        }

    def _handoff_request(self, request: EvidenceRequest) -> dict:
        return {
            "request_ref": request.request_ref,
            "reader_account_ref": request.reader_account_ref,
            "reader_display_name": request.reader_display_name,
            "filed_at": request.filed_at,
            "claim_as_stated": request.claim_as_stated,
            "citation_as_held": request.citation_as_held,
            "requested_output_type": request.requested_output_type,
            "same_day_commitment": request.same_day_commitment,
            "expected_work_date": request.expected_work_date,
            "status": self._request_status(request),
            "latest_version_number": request.latest_version_number,
        }

    # ------------------------------------------------------------------ tools

    @tool
    def get_reader_profile(self) -> dict:
        """Return the signed-in reader whose account scopes every other call.

        Returns:
            The reader identity (reference, display name, university e-mail, programme,
            account status, notice channel and destination, created and last sign-in
            instants) with her filed request count and whether an unsent draft exists.
            Refuses with error.code account_inactive when the account is not active.
        """
        try:
            self._active()
        except _Refusal as refusal:
            return refusal.envelope()
        reader = self._reader()
        requests = [
            r
            for r in self.config.requests.values()
            if r.reader_account_ref == reader.reader_account_ref
        ]
        return {
            "reader": {
                "reader_account_ref": reader.reader_account_ref,
                "display_name": reader.display_name,
                "university_email": reader.university_email,
                "programme": reader.programme,
                "account_status": reader.account_status,
                "notice_channel": reader.notice_channel,
                "notice_destination": reader.notice_destination,
                "created_at": reader.created_at,
                "last_signed_in_at": reader.last_signed_in_at,
            },
            "request_count": len(requests),
            "has_open_draft": self._draft_for_reader() is not None,
        }

    @tool
    def get_reference_data(self) -> dict:
        """Return the portal's closed catalogs and the desk clock.

        Returns:
            The accepted requested_output_type values, request status projections, version
            statuses, entry citation statuses, locator types, opening result codes, the
            identifier scheme to owning desk map, and the America/Chicago clock block with
            open hours, working days, same-day cutoff and catalogue currency date.
        """
        try:
            self._active()
        except _Refusal as refusal:
            return refusal.envelope()
        local = self._local_now()
        return {
            "requested_output_types": list(REQUESTED_OUTPUT_TYPES),
            "request_statuses": list(REQUEST_STATUSES),
            "version_statuses": list(VERSION_STATUSES),
            "citation_statuses": list(CITATION_STATUSES),
            "locator_types": list(LOCATOR_TYPES),
            "opening_result_codes": list(OPENING_RESULT_CODES),
            "identifier_schemes": [
                {"scheme": scheme, "owning_desk": desk}
                for scheme, desk in IDENTIFIER_SCHEME_DESKS.items()
            ],
            "clock": {
                "time_zone": TIME_ZONE,
                "local_datetime": local.isoformat(),
                "open_hours": OPEN_HOURS,
                "working_days": list(WORKING_DAYS),
                "same_day_cutoff": SAME_DAY_CUTOFF,
                "catalogue_currency_as_of": CATALOGUE_CURRENCY_AS_OF,
            },
        }

    @tool
    def get_request_draft(self) -> dict:
        """Return the reader's single unsent draft, invisible to the library.

        Returns:
            draft with draft_id, claim_as_stated, citation_as_held, requested_output_type,
            created_at and updated_at, or draft null when nothing is saved. A draft has
            consumed no request_ref and has never reached RequestDesk.
        """
        try:
            self._active()
        except _Refusal as refusal:
            return refusal.envelope()
        draft = self._draft_for_reader()
        return {"draft": self._draft_view(draft) if draft is not None else None}

    @tool
    def save_request_draft(
        self,
        claim_as_stated: str,
        citation_as_held: str,
        requested_output_type: Literal["exact_identifiers", "corrected_citation", "source_section"],
    ) -> dict:
        """Create or replace the reader's single unsent draft.

        The draft is the only place a mistake can still be fixed: it mints no request_ref
        and never reaches the library.

        Args:
            claim_as_stated: The claim to be evidenced, in the reader's own words; must be
                non-blank and is frozen verbatim at filing.
            citation_as_held: The citation exactly as held, as one verbatim block including
                author list, year and any page footnote such as "p. 214"; must be non-blank
                and is not parsed into fields.
            requested_output_type: What is needed back: exact_identifiers,
                corrected_citation or source_section.

        Returns:
            draft (draft_id, claim_as_stated, citation_as_held, requested_output_type,
            created_at, updated_at) and created true for a new draft, false for a replacement.
        """
        try:
            self._active()
            if not isinstance(claim_as_stated, str) or not claim_as_stated.strip():
                raise _Refusal("invalid_claim", "claim_as_stated must not be blank.", "claim_as_stated")
            if not isinstance(citation_as_held, str) or not citation_as_held.strip():
                raise _Refusal(
                    "invalid_citation", "citation_as_held must not be blank.", "citation_as_held"
                )
            if requested_output_type not in REQUESTED_OUTPUT_TYPES:
                raise _Refusal(
                    "invalid_requested_output_type",
                    "requested_output_type must be exact_identifiers, corrected_citation or source_section.",
                    "requested_output_type",
                )
            existing = self._draft_for_reader()
            now = self._now()
            created = existing is None
            if existing is None:
                draft_id = self._mint("draft_seq", "DFT", self.config.drafts)
                draft = RequestDraft(
                    draft_id=draft_id,
                    reader_account_ref=self._reader().reader_account_ref,
                    claim_as_stated=claim_as_stated,
                    citation_as_held=citation_as_held,
                    requested_output_type=requested_output_type,
                    created_at=now,
                    updated_at=now,
                )
                self.config.drafts[draft_id] = draft
            else:
                draft = existing.model_copy(
                    update={
                        "claim_as_stated": claim_as_stated,
                        "citation_as_held": citation_as_held,
                        "requested_output_type": requested_output_type,
                        "updated_at": now,
                    }
                )
                self.config.drafts[draft.draft_id] = draft
            self._append_event(
                "draft_saved",
                f"Draft {draft.draft_id} saved for output type {draft.requested_output_type}.",
            )
            return {"draft": self._draft_view(draft), "created": created}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def discard_request_draft(self) -> dict:
        """Abandon the reader's unsent draft so nothing wrong reaches the library.

        Returns:
            discarded_draft_id and draft null. No request_ref is minted or released.
            Refuses with error.code draft_not_found when there is no saved draft.
        """
        try:
            self._active()
            draft = self._draft_for_reader()
            if draft is None:
                raise _Refusal("draft_not_found", "There is no saved draft to discard.", None)
            del self.config.drafts[draft.draft_id]
            self._append_event(
                "draft_discarded", f"Draft {draft.draft_id} was discarded before filing."
            )
            return {"discarded_draft_id": draft.draft_id, "draft": None}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def submit_evidence_request(self) -> dict:
        """File the saved draft as an evidence request and mint its request_ref.

        The claim, the citation as held and the requested output are copied verbatim and
        frozen; nothing can be filed that was not reviewed in the draft, and the draft is
        cleared. The request_ref returned is the case key the reference librarian records
        in RequestDesk.

        Returns:
            request with request_ref, reader_account_ref, reader_display_name, filed_at,
            claim_as_stated, citation_as_held, requested_output_type, same_day_commitment,
            expected_work_date, status and latest_version_number. Refuses with error.code
            draft_not_found when there is no saved draft.
        """
        try:
            self._active()
            draft = self._draft_for_reader()
            if draft is None:
                raise _Refusal("draft_not_found", "There is no saved draft to file.", None)
            if not draft.claim_as_stated.strip() or not draft.citation_as_held.strip():
                raise _Refusal(
                    "draft_incomplete",
                    "The saved draft has a blank claim or citation; save it again before filing.",
                    None,
                )
            if draft.requested_output_type not in REQUESTED_OUTPUT_TYPES:
                raise _Refusal(
                    "invalid_requested_output_type",
                    "requested_output_type must be exact_identifiers, corrected_citation or source_section.",
                    "requested_output_type",
                )
            filed_instant = self._now_instant()
            filed_local = _chicago(filed_instant)
            clock = filed_local.time()
            weekday = filed_local.weekday() < 5
            same_day = weekday and clock >= time(9, 0) and clock < time(16, 0)
            if same_day:
                expected = filed_local.date()
            else:
                expected = _next_business_day(filed_local.date())
            request_ref = self._mint_request_ref(filed_instant)
            request = EvidenceRequest(
                request_ref=request_ref,
                reader_account_ref=self._reader().reader_account_ref,
                reader_display_name=self._reader().display_name,
                filed_at=self._now(),
                claim_as_stated=draft.claim_as_stated,
                citation_as_held=draft.citation_as_held,
                requested_output_type=draft.requested_output_type,
                same_day_commitment=same_day,
                expected_work_date=expected.isoformat(),
                latest_version_number=None,
                status="filed_awaiting_library",
                library_case_reference=None,
            )
            self.config.requests[request_ref] = request
            del self.config.drafts[draft.draft_id]
            self._append_event(
                "request_filed",
                f"Evidence request {request_ref} filed; expected work date {expected.isoformat()}.",
                request_ref=request_ref,
            )
            return {"request": self._handoff_request(request)}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_my_requests(
        self,
        status: Optional[
            Literal[
                "filed_awaiting_library",
                "version_issued",
                "already_current",
                "awaiting_replacement_version",
            ]
        ] = None,
        filed_from: Optional[str] = None,
        filed_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List the reader's own filed requests, newest filed first.

        Args:
            status: Optional filter on the status projection: filed_awaiting_library,
                version_issued, already_current or awaiting_replacement_version.
            filed_from: Optional inclusive lower bound on the America/Chicago calendar date
                of filing, format YYYY-MM-DD.
            filed_to: Optional inclusive upper bound on the America/Chicago calendar date of
                filing, format YYYY-MM-DD.
            page: 1-based page of results; defaults to 1.
            page_size: Rows per page, 1-50; defaults to 20.

        Returns:
            requests (request_ref, filed_at, requested_output_type, status,
            latest_version_number, current_version_number, version_count) with page,
            page_size and total. Another reader's request never appears.
        """
        try:
            self._active()
            if status is not None and status not in REQUEST_STATUSES:
                raise _Refusal(
                    "invalid_status",
                    "status must be one of " + ", ".join(REQUEST_STATUSES) + ".",
                    "status",
                )
            lower: Optional[date] = None
            upper: Optional[date] = None
            if filed_from is not None:
                try:
                    lower = _parse_calendar_date(filed_from)
                except ValueError as exc:
                    raise _Refusal("invalid_filed_from", f"filed_from {exc}.", "filed_from")
            if filed_to is not None:
                try:
                    upper = _parse_calendar_date(filed_to)
                except ValueError as exc:
                    raise _Refusal("invalid_filed_to", f"filed_to {exc}.", "filed_to")
            if isinstance(page, bool) or not isinstance(page, int) or page < 1:
                raise _Refusal("invalid_page", "page must be an integer of at least 1.", "page")
            if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 50:
                raise _Refusal("invalid_page_size", "page_size must be an integer from 1 to 50.", "page_size")
            reader_ref = self._reader().reader_account_ref
            rows = [
                r
                for r in self.config.requests.values()
                if r.reader_account_ref == reader_ref
            ]
            filtered = []
            for request in rows:
                filed_day = _chicago(_parse_instant(request.filed_at)).date()
                if lower is not None and filed_day < lower:
                    continue
                if upper is not None and filed_day > upper:
                    continue
                summary = self._request_summary(request)
                if status is not None and summary["status"] != status:
                    continue
                filtered.append((request.filed_at, request.request_ref, summary))
            filtered.sort(key=lambda item: item[1])
            filtered.sort(key=lambda item: item[0], reverse=True)
            total = len(filtered)
            start = (page - 1) * page_size
            window = filtered[start : start + page_size]
            return {
                "requests": [row[2] for row in window],
                "page": page,
                "page_size": page_size,
                "total": total,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_my_request(self, request_ref: str, include_events: bool = False) -> dict:
        """Return one of the reader's own requests with its version list.

        Args:
            request_ref: The request reference returned by submit_evidence_request or found
                in list_my_requests.
            include_events: When true, also return the reader-visible event trail for this
                request, newest first; defaults to false.

        Returns:
            request (claim, citation as held, requested output type, filed_at, status,
            same-day expectation and current version number), versions newest first with
            status, successor pointer, request_outcome and dates, and events when asked.
            Another reader's or an unknown reference refuses with request_not_found.
        """
        try:
            self._active()
            request = self._own_request(request_ref)
            current = self._current_version(request.request_ref)
            versions = []
            for version in reversed(self._versions_for(request.request_ref)):
                versions.append(
                    {
                        "version_number": version.version_number,
                        "status": version.status,
                        "request_outcome": version.request_outcome,
                        "issued_at": version.issued_at,
                        "verification_as_of": version.verification_as_of,
                        "superseded_by_version_number": version.superseded_by_version_number,
                    }
                )
            body = {
                "request": {
                    "request_ref": request.request_ref,
                    "reader_display_name": request.reader_display_name,
                    "filed_at": request.filed_at,
                    "claim_as_stated": request.claim_as_stated,
                    "citation_as_held": request.citation_as_held,
                    "requested_output_type": request.requested_output_type,
                    "same_day_commitment": request.same_day_commitment,
                    "expected_work_date": request.expected_work_date,
                    "status": self._request_status(request),
                    "latest_version_number": request.latest_version_number,
                    "current_version_number": current.version_number if current is not None else None,
                },
                "versions": versions,
            }
            if include_events:
                events = [
                    event
                    for event in self.config.reader_events.values()
                    if event.request_ref == request.request_ref
                ]
                events.sort(key=lambda e: e.event_ref, reverse=True)
                body["events"] = [
                    {
                        "event_ref": event.event_ref,
                        "event_type": event.event_type,
                        "version_number": event.version_number,
                        "occurred_at": event.occurred_at,
                        "summary": event.summary,
                    }
                    for event in events
                ]
            return body
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_bibliography_versions(self, request_ref: str) -> dict:
        """List the numbered bibliography versions issued to one of the reader's requests.

        Args:
            request_ref: The request whose versions to list, from submit_evidence_request or
                list_my_requests.

        Returns:
            request_ref, current_version_number (null when none is current) and versions
            newest first, each with version_number, status, request_outcome, issued_at,
            verification_as_of, catalogue_currency_as_of, supersedes_version_number and
            superseded_by_version_number. Unknown or another reader's reference refuses with
            request_not_found.
        """
        try:
            self._active()
            request = self._own_request(request_ref)
            current = self._current_version(request.request_ref)
            rows = []
            for version in reversed(self._versions_for(request.request_ref)):
                rows.append(
                    {
                        "version_number": version.version_number,
                        "status": version.status,
                        "request_outcome": version.request_outcome,
                        "issued_at": version.issued_at,
                        "verification_as_of": version.verification_as_of,
                        "catalogue_currency_as_of": version.catalogue_currency_as_of,
                        "supersedes_version_number": version.supersedes_version_number,
                        "superseded_by_version_number": version.superseded_by_version_number,
                    }
                )
            return {
                "request_ref": request.request_ref,
                "current_version_number": current.version_number if current is not None else None,
                "versions": rows,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_bibliography_version(self, request_ref: str, version_number: int) -> dict:
        """Return one issued version exactly as the reader may see it.

        Args:
            request_ref: The request the version was issued against.
            version_number: The 1-based version number from list_bibliography_versions.

        Returns:
            version with status, successor, request_outcome, issuance and verification
            instants, currency dates and entries in sequence order: corrected citation,
            identifiers with owning desks, locator with target, file version and checksum,
            correction standing with effective date, both readings of any disagreement,
            unverifiable note, citation_status and citable. Locator and citation statuses
            reflect any withdrawn file version; superseded and voided versions stay readable.
            Unknown or another reader's request or version refuses with request_not_found.
        """
        try:
            self._active()
            request = self._own_request(request_ref)
            if isinstance(version_number, bool) or not isinstance(version_number, int):
                raise _Refusal(
                    "request_not_found",
                    "No version with that number exists for this reader's request.",
                    "version_number",
                )
            version = self.config.versions.get(f"{request.request_ref}#{version_number}")
            if version is None:
                raise _Refusal(
                    "request_not_found",
                    "No version with that number exists for this reader's request.",
                    "version_number",
                )
            withdrawn = self._withdrawn_checksums(request.request_ref)
            voided = version.status == "voided"
            return {
                "version": {
                    "request_ref": version.request_ref,
                    "version_number": version.version_number,
                    "status": version.status,
                    "superseded_by_version_number": version.superseded_by_version_number,
                    "request_outcome": version.request_outcome,
                    "issued_at": version.issued_at,
                    "verification_as_of": version.verification_as_of,
                    "watch_currency_as_of": version.watch_currency_as_of,
                    "catalogue_currency_as_of": version.catalogue_currency_as_of,
                    "supersedes_version_number": version.supersedes_version_number,
                    "void_reason_code": version.void_reason_code,
                    "void_note": version.void_note,
                    "entries": [
                        self._entry_view(entry, withdrawn, voided) for entry in version.entries
                    ],
                }
            }
        except _Refusal as refusal:
            return refusal.envelope()

    def _refuse_entry(self, code: str, message: str) -> None:
        raise _Refusal(code, message, "entries")

    def _build_identifier(self, raw) -> EntryIdentifier:
        if not isinstance(raw, dict):
            self._refuse_entry(
                "invalid_identifier",
                "Each identifier must be an object with scheme, value and owning_desk.",
            )
        scheme = raw.get("scheme")
        if not isinstance(scheme, str) or scheme not in IDENTIFIER_SCHEME_DESKS:
            self._refuse_entry(
                "invalid_identifier_scheme",
                "identifier.scheme must be doi, isbn or study_registration.",
            )
        value = raw.get("value")
        if not isinstance(value, str) or not value.strip():
            self._refuse_entry(
                "invalid_identifier", f"An identifier with scheme {scheme} needs a non-blank value."
            )
        expected = IDENTIFIER_SCHEME_DESKS[scheme]
        desk = raw.get("owning_desk")
        if desk is None:
            desk = expected
        if desk != expected:
            self._refuse_entry(
                "invalid_owning_desk",
                f"owning_desk for scheme {scheme} is {expected}; got {desk!r}.",
            )
        return EntryIdentifier(scheme=scheme, value=value, owning_desk=desk)

    def _build_locator(self, raw) -> Optional[Locator]:
        if raw is None:
            return None
        if not isinstance(raw, dict):
            self._refuse_entry("invalid_locator", "entry.locator must be an object or null.")
        locator_type = raw.get("locator_type")
        if not isinstance(locator_type, str) or locator_type not in LOCATOR_TYPES:
            self._refuse_entry(
                "invalid_locator_type",
                "locator.locator_type must be pdf_page, encyclopedia_section_anchor or latex_source_line_range.",
            )
        locator_ref = raw.get("locator_ref")
        if not isinstance(locator_ref, str) or not locator_ref.strip():
            self._refuse_entry("invalid_locator", "locator.locator_ref must be a non-blank string.")
        target_raw = raw.get("target")
        if not isinstance(target_raw, dict):
            self._refuse_entry(
                "invalid_locator_target",
                "locator.target must be an object in the locator kind's own vocabulary.",
            )
        if locator_type == "pdf_page":
            page = target_raw.get("page")
            if isinstance(page, bool) or not isinstance(page, int) or page < 1:
                self._refuse_entry(
                    "invalid_locator_target", "A pdf_page locator needs target.page as a positive integer."
                )
            destination = target_raw.get("destination_label")
            if destination is not None and not isinstance(destination, str):
                self._refuse_entry(
                    "invalid_locator_target", "target.destination_label must be a string or null."
                )
            target = LocatorTarget(page=page, destination_label=destination)
            default_label = f"PDF page {page}"
        elif locator_type == "encyclopedia_section_anchor":
            anchor = target_raw.get("anchor_id")
            if not isinstance(anchor, str) or not anchor.strip():
                self._refuse_entry(
                    "invalid_locator_target",
                    "An encyclopedia_section_anchor locator needs target.anchor_id as a non-blank string.",
                )
            target = LocatorTarget(anchor_id=anchor)
            default_label = f"Encyclopedia section {anchor}"
        else:
            file_path = target_raw.get("file_path")
            start_line = target_raw.get("start_line")
            end_line = target_raw.get("end_line")
            if not isinstance(file_path, str) or not file_path.strip():
                self._refuse_entry(
                    "invalid_locator_target",
                    "A latex_source_line_range locator needs target.file_path as a non-blank string.",
                )
            if (
                isinstance(start_line, bool)
                or not isinstance(start_line, int)
                or isinstance(end_line, bool)
                or not isinstance(end_line, int)
                or start_line < 1
                or end_line < start_line
            ):
                self._refuse_entry(
                    "invalid_locator_target",
                    "A latex_source_line_range locator needs integer start_line and end_line with 1 <= start_line <= end_line.",
                )
            target = LocatorTarget(file_path=file_path, start_line=start_line, end_line=end_line)
            default_label = f"LaTeX {file_path} lines {start_line}-{end_line}"
        checksum = raw.get("checksum")
        if not isinstance(checksum, str) or not CHECKSUM_RE.match(checksum):
            self._refuse_entry(
                "invalid_checksum",
                "locator.checksum must be a 64-character SHA-256 hex digest, shown verbatim.",
            )
        file_version_number = raw.get("file_version_number")
        if not isinstance(file_version_number, str) or not file_version_number.strip():
            self._refuse_entry(
                "invalid_file_version", "locator.file_version_number must be a non-blank string."
            )
        held_object_title = raw.get("held_object_title")
        if not isinstance(held_object_title, str) or not held_object_title.strip():
            self._refuse_entry(
                "invalid_held_object_title", "locator.held_object_title must be a non-blank string."
            )
        effective_status = raw.get("effective_status")
        if effective_status is None:
            effective_status = "resolves"
        if not isinstance(effective_status, str) or effective_status not in ("resolves", "withdrawn"):
            self._refuse_entry(
                "invalid_effective_status", "locator.effective_status must be resolves or withdrawn."
            )
        target_label = raw.get("target_label")
        if target_label is None:
            target_label = default_label
        if not isinstance(target_label, str) or not target_label.strip():
            self._refuse_entry("invalid_target_label", "locator.target_label must be a non-blank string.")
        return Locator(
            locator_ref=locator_ref,
            locator_type=locator_type,
            target=target,
            target_label=target_label,
            held_object_title=held_object_title,
            file_version_number=file_version_number,
            checksum=checksum,
            effective_status=effective_status,
        )

    def _build_standing(self, raw) -> CorrectionStanding:
        if not isinstance(raw, dict):
            self._refuse_entry(
                "invalid_correction_standing",
                "entry.correction_standing must be an object with standing_code and statement.",
            )
        code = raw.get("standing_code")
        if not isinstance(code, str) or code not in STANDING_LABELS:
            self._refuse_entry(
                "invalid_standing_code",
                "correction_standing.standing_code must be one of "
                + ", ".join(STANDING_LABELS)
                + ".",
            )
        label = raw.get("standing_label")
        if label is None:
            label = STANDING_LABELS[code]
        if not isinstance(label, str) or not label.strip():
            self._refuse_entry(
                "invalid_correction_standing", "correction_standing.standing_label must be a non-blank string."
            )
        notice_ref = raw.get("controlling_notice_ref")
        if notice_ref is not None and (not isinstance(notice_ref, str) or not notice_ref.strip()):
            self._refuse_entry(
                "invalid_correction_standing",
                "correction_standing.controlling_notice_ref must be a non-blank string or null.",
            )
        notice_type = raw.get("notice_type")
        if notice_type is not None and not isinstance(notice_type, str):
            self._refuse_entry(
                "invalid_correction_standing", "correction_standing.notice_type must be a string or null."
            )
        effective_date = raw.get("effective_date")
        if effective_date is not None:
            try:
                _parse_calendar_date(effective_date)
            except ValueError as exc:
                self._refuse_entry(
                    "invalid_effective_date",
                    f"correction_standing.effective_date {exc}.",
                )
        statement = raw.get("statement")
        if statement is None:
            statement = ""
        if not isinstance(statement, str):
            self._refuse_entry(
                "invalid_correction_standing", "correction_standing.statement must be a string."
            )
        return CorrectionStanding(
            standing_code=code,
            standing_label=label,
            controlling_notice_ref=notice_ref,
            notice_type=notice_type,
            effective_date=effective_date,
            statement=statement,
        )

    def _build_passage(self, raw, locator: Optional[Locator]) -> Optional[PublishedPassage]:
        if raw is None:
            return None
        if locator is None:
            self._refuse_entry("invalid_passage", "A passage can only be supplied for an entry with a locator.")
        if not isinstance(raw, dict):
            self._refuse_entry("invalid_passage", "entry.passage must be an object or null.")
        expected_kind = CONTENT_KIND_BY_LOCATOR[locator.locator_type]
        content_kind = raw.get("content_kind")
        if content_kind is None:
            content_kind = expected_kind
        if content_kind != expected_kind:
            self._refuse_entry(
                "invalid_passage_content_kind",
                f"A {locator.locator_type} locator takes content_kind {expected_kind}; got {content_kind!r}.",
            )
        content = raw.get("content")
        if not isinstance(content, str):
            self._refuse_entry("invalid_passage", "passage.content must be the passage text as a string.")
        availability = raw.get("availability")
        if availability is None:
            availability = "resolves"
        if not isinstance(availability, str) or availability not in ("resolves", "unavailable"):
            self._refuse_entry(
                "invalid_passage", "passage.availability must be resolves or unavailable."
            )
        return PublishedPassage(
            locator_ref=locator.locator_ref,
            content_kind=content_kind,
            target=locator.target,
            content=content,
            checksum=locator.checksum,
            availability=availability,
        )

    def _build_entry(self, position: int, raw) -> BibliographyEntry:
        if not isinstance(raw, dict):
            self._refuse_entry("invalid_entry", "Each entry must be an object.")
        citation = raw.get("corrected_citation")
        if not isinstance(citation, str) or not citation.strip():
            self._refuse_entry(
                "invalid_corrected_citation",
                f"entries[{position - 1}].corrected_citation must be a non-blank string.",
            )
        sequence = raw.get("sequence")
        if sequence is None:
            sequence = position
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
            self._refuse_entry(
                "invalid_sequence", f"entries[{position - 1}].sequence must be a positive integer."
            )
        label = raw.get("entry_label")
        if label is None:
            label = f"Entry {sequence}"
        if not isinstance(label, str) or not label.strip():
            self._refuse_entry(
                "invalid_entry_label", f"entries[{position - 1}].entry_label must be a non-blank string."
            )
        identifiers_raw = raw.get("identifiers")
        if identifiers_raw is None:
            identifiers_raw = []
        if not isinstance(identifiers_raw, list):
            self._refuse_entry("invalid_identifier", "entry.identifiers must be a list of identifier objects.")
        identifiers = [self._build_identifier(item) for item in identifiers_raw]
        locator = self._build_locator(raw.get("locator"))
        standing = self._build_standing(raw.get("correction_standing"))
        disagreements_raw = raw.get("disagreements")
        if disagreements_raw is None:
            disagreements_raw = []
        if not isinstance(disagreements_raw, list):
            self._refuse_entry("invalid_disagreement", "entry.disagreements must be a list of objects.")
        disagreements = []
        for item in disagreements_raw:
            if not isinstance(item, dict):
                self._refuse_entry("invalid_disagreement", "Each disagreement must be an object.")
            field_code = item.get("field_code")
            reading_a = item.get("reading_a")
            reading_b = item.get("reading_b")
            if not isinstance(field_code, str) or not field_code.strip():
                self._refuse_entry("invalid_disagreement", "disagreement.field_code must be a non-blank string.")
            if not isinstance(reading_a, str) or not isinstance(reading_b, str):
                self._refuse_entry(
                    "invalid_disagreement",
                    "disagreement.reading_a and reading_b must both be given as strings.",
                )
            disagreements.append(
                Disagreement(field_code=field_code, reading_a=reading_a, reading_b=reading_b)
            )
        note = raw.get("unverifiable_note")
        if note is not None and not isinstance(note, str):
            self._refuse_entry("invalid_unverifiable_note", "entry.unverifiable_note must be a string or null.")
        citation_status = raw.get("citation_status")
        if citation_status is None:
            citation_status = "current"
        if not isinstance(citation_status, str) or citation_status not in CITATION_STATUSES:
            self._refuse_entry(
                "invalid_citation_status",
                "entry.citation_status must be current, uncitable_pending_reverification or withdrawn.",
            )
        passage = self._build_passage(raw.get("passage"), locator)
        return BibliographyEntry(
            sequence=sequence,
            entry_label=label,
            corrected_citation=citation,
            identifiers=identifiers,
            locator=locator,
            correction_standing=standing,
            disagreements=disagreements,
            unverifiable_note=note,
            citation_status=citation_status,
            passage=passage,
        )

    def _require_instant(self, value, field_name: str) -> str:
        try:
            _parse_instant(value)
        except ValueError as exc:
            raise _Refusal(
                "invalid_instant", f"{field_name} {exc}, for example 2026-07-20T19:30:00+00:00.", field_name
            )
        return value

    @tool
    def record_bibliography_version(
        self,
        request_ref: str,
        version_number: int,
        issued_at: str,
        verification_as_of: str,
        watch_currency_as_of: str,
        catalogue_currency_as_of: str,
        request_outcome: Literal["issued", "already_current"],
        entries: List[
            Dict[
                str,
                Union[
                    str,
                    int,
                    float,
                    bool,
                    None,
                    Dict[str, Union[str, int, float, bool, None]],
                    List[Dict[str, Union[str, int, float, bool, None]]],
                ],
            ]
        ],
        supersedes_version_number: Optional[int] = None,
    ) -> dict:
        """Publish one numbered bibliography version to one of the reader's requests.

        This is the library's only route into the portal: it appends an immutable version,
        supersedes the named predecessor and snapshots the current notice destination.

        Args:
            request_ref: The reader's filed request reference; the case key shared with
                RequestDesk.
            version_number: 1 for the first version, otherwise the request's latest number
                plus 1; numbers are never reused.
            issued_at: UTC instant the library issued the version, not later than the
                portal clock, as an ISO-8601 string with offset.
            verification_as_of: UTC instant the library's verification stands at, as an
                ISO-8601 string with offset.
            watch_currency_as_of: UTC instant the corrections watch was last checked, as an
                ISO-8601 string with offset.
            catalogue_currency_as_of: Date the catalogue holdings were current through,
                format YYYY-MM-DD.
            request_outcome: issued, or already_current when the reader's held citation
                turned out to be the corrected one; already_current needs a controlling
                notice reference on at least one entry.
            entries: Ordered entry objects, each with corrected_citation, identifiers
                (scheme, value, owning_desk), locator (locator_ref, locator_type, target,
                target_label, held_object_title, file_version_number, checksum,
                effective_status), correction_standing (standing_code, standing_label,
                controlling_notice_ref, notice_type, effective_date, statement),
                disagreements (field_code, reading_a, reading_b), unverifiable_note,
                citation_status and passage (content_kind, content, availability).
            supersedes_version_number: The predecessor version being replaced; null only
                when version_number is 1 or when the request has no current version (for
                example after its latest version was voided), otherwise the current
                version number.

        Returns:
            version (identity, status current, entry_count, publication instant and notice
            destination), request_status and current_version_number. Refusals store nothing.
        """
        try:
            self._active()
            request = self._own_request(request_ref)
            if isinstance(version_number, bool) or not isinstance(version_number, int):
                raise _Refusal(
                    "version_number_not_next",
                    "version_number must be the request's next unused number.",
                    "version_number",
                )
            expected_next = (request.latest_version_number or 0) + 1
            if version_number != expected_next:
                raise _Refusal(
                    "version_number_not_next",
                    "version_number must be the request's next unused number.",
                    "version_number",
                )
            current = self._current_version(request.request_ref)
            if version_number == 1:
                if supersedes_version_number is not None:
                    raise _Refusal(
                        "invalid_supersedes_version_number",
                        "supersedes_version_number must be null for version 1.",
                        "supersedes_version_number",
                    )
            elif current is not None:
                if (
                    isinstance(supersedes_version_number, bool)
                    or not isinstance(supersedes_version_number, int)
                    or supersedes_version_number != current.version_number
                ):
                    raise _Refusal(
                        "invalid_supersedes_version_number",
                        "supersedes_version_number must equal the request's current version.",
                        "supersedes_version_number",
                    )
            else:
                latest_number = request.latest_version_number
                if supersedes_version_number is not None and (
                    isinstance(supersedes_version_number, bool)
                    or not isinstance(supersedes_version_number, int)
                    or supersedes_version_number != latest_number
                ):
                    raise _Refusal(
                        "invalid_supersedes_version_number",
                        "With no current version, supersedes_version_number must be null or the "
                        "request's latest version number.",
                        "supersedes_version_number",
                    )
            if request_outcome not in ("issued", "already_current"):
                raise _Refusal(
                    "invalid_request_outcome",
                    "request_outcome must be issued or already_current.",
                    "request_outcome",
                )
            issued_at = self._require_instant(issued_at, "issued_at")
            verification_as_of = self._require_instant(verification_as_of, "verification_as_of")
            watch_currency_as_of = self._require_instant(watch_currency_as_of, "watch_currency_as_of")
            try:
                _parse_calendar_date(catalogue_currency_as_of)
            except ValueError as exc:
                raise _Refusal(
                    "invalid_catalogue_currency_as_of",
                    f"catalogue_currency_as_of {exc}.",
                    "catalogue_currency_as_of",
                )
            if not isinstance(entries, list) or not entries:
                raise _Refusal("no_entries", "A bibliography version must carry at least one entry.", "entries")
            built = [self._build_entry(index, raw) for index, raw in enumerate(entries, start=1)]
            sequences = [entry.sequence for entry in built]
            if len(set(sequences)) != len(sequences):
                raise _Refusal(
                    "invalid_sequence", "Entry sequence numbers must be distinct within a version.", "entries"
                )
            built.sort(key=lambda entry: entry.sequence)
            locator_refs = [e.locator.locator_ref for e in built if e.locator is not None]
            if len(set(locator_refs)) != len(locator_refs):
                raise _Refusal(
                    "duplicate_locator_ref", "Each locator_ref must be unique within a version.", "entries"
                )
            if request_outcome == "already_current" and not any(
                entry.correction_standing.controlling_notice_ref for entry in built
            ):
                raise _Refusal(
                    "already_current_without_notice",
                    "An already_current version must cite the controlling notice on at least one entry.",
                    "entries",
                )
            if _parse_instant(issued_at) > self._now_instant():
                raise _Refusal(
                    "issued_at_in_future",
                    "issued_at may not be later than the portal clock.",
                    "issued_at",
                )
            now = self._now()
            version_id = f"{request.request_ref}#{version_number}"
            version = BibliographyVersion(
                version_id=version_id,
                request_ref=request.request_ref,
                version_number=version_number,
                issued_at=issued_at,
                verification_as_of=verification_as_of,
                watch_currency_as_of=watch_currency_as_of,
                catalogue_currency_as_of=catalogue_currency_as_of,
                supersedes_version_number=supersedes_version_number,
                status="current",
                superseded_by_version_number=None,
                request_outcome=request_outcome,
                void_reason_code=None,
                void_note=None,
                notice_destination_at_issue=self._reader().notice_destination,
                published_to_reader_at=now,
                entries=built,
            )
            withdrawals: List[WithdrawnFileVersion] = []
            existing_checksums = set(self._withdrawn_checksums(request.request_ref))
            for entry in built:
                if entry.locator is None or entry.locator.effective_status != "withdrawn":
                    continue
                if entry.locator.checksum in existing_checksums:
                    continue
                existing_checksums.add(entry.locator.checksum)
                withdrawal_id = self._mint(
                    "withdrawal_seq", "WDR", self.config.withdrawn_file_versions
                )
                withdrawals.append(
                    WithdrawnFileVersion(
                        withdrawal_id=withdrawal_id,
                        request_ref=request.request_ref,
                        checksum=entry.locator.checksum,
                        file_version_number=entry.locator.file_version_number,
                        recorded_at=now,
                        recorded_from_version_number=version_number,
                    )
                )
            self.config.versions[version_id] = version
            for row in withdrawals:
                self.config.withdrawn_file_versions[row.withdrawal_id] = row
            superseded_predecessor = False
            if supersedes_version_number is not None:
                predecessor_id = f"{request.request_ref}#{supersedes_version_number}"
                predecessor = self.config.versions[predecessor_id]
                if predecessor.status == "current":
                    self.config.versions[predecessor_id] = predecessor.model_copy(
                        update={"status": "superseded", "superseded_by_version_number": version_number}
                    )
                    superseded_predecessor = True
            self.config.requests[request.request_ref] = request.model_copy(
                update={
                    "latest_version_number": version_number,
                    "status": "already_current" if request_outcome == "already_current" else "version_issued",
                }
            )
            self._append_event(
                "version_published",
                f"Bibliography version {version_number} was published to request {request.request_ref}.",
                request_ref=request.request_ref,
                version_number=version_number,
            )
            if superseded_predecessor:
                self._append_event(
                    "version_superseded",
                    f"Bibliography version {supersedes_version_number} was superseded by version {version_number}.",
                    request_ref=request.request_ref,
                    version_number=supersedes_version_number,
                )
            return {
                "version": {
                    "request_ref": version.request_ref,
                    "version_number": version.version_number,
                    "status": version.status,
                    "request_outcome": version.request_outcome,
                    "issued_at": version.issued_at,
                    "verification_as_of": version.verification_as_of,
                    "catalogue_currency_as_of": version.catalogue_currency_as_of,
                    "supersedes_version_number": version.supersedes_version_number,
                    "superseded_by_version_number": version.superseded_by_version_number,
                    "entry_count": len(version.entries),
                    "published_to_reader_at": version.published_to_reader_at,
                    "notice_destination_at_issue": version.notice_destination_at_issue,
                },
                "request_status": self._request_status(self.config.requests[request.request_ref]),
                "current_version_number": version_number,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def void_bibliography_version(
        self,
        request_ref: str,
        version_number: int,
        void_reason_code: Literal["issued_in_error", "wrong_reader", "wrong_entry_set"],
        void_note: str,
    ) -> dict:
        """Record the library's decision to void an already-issued version.

        The version's content stays readable, but its entries stop being citable and its
        passages refuse to open.

        Args:
            request_ref: The request the version belongs to.
            version_number: The version being voided.
            void_reason_code: issued_in_error, wrong_reader or wrong_entry_set.
            void_note: The corrections librarian's stated reason, shown beside the version;
                must be non-blank.

        Returns:
            version (status voided, reason, note, successor, entries_citable false),
            request_status and current_version_number. A voided current version is replaced by
            recording the next contiguous version. Refuses with version_has_successor or
            version_already_voided; a refusal stores nothing.
        """
        try:
            self._active()
            request = self._own_request(request_ref)
            if void_reason_code not in VOID_REASON_CODES:
                raise _Refusal(
                    "invalid_void_reason_code",
                    "void_reason_code must be issued_in_error, wrong_reader or wrong_entry_set.",
                    "void_reason_code",
                )
            if not isinstance(void_note, str) or not void_note.strip():
                raise _Refusal("invalid_void_note", "void_note must not be blank.", "void_note")
            if isinstance(version_number, bool) or not isinstance(version_number, int):
                raise _Refusal(
                    "request_not_found",
                    "No version with that number exists for this reader's request.",
                    "version_number",
                )
            version_id = f"{request.request_ref}#{version_number}"
            version = self.config.versions.get(version_id)
            if version is None:
                raise _Refusal(
                    "request_not_found",
                    "No version with that number exists for this reader's request.",
                    "version_number",
                )
            if version.status == "voided":
                raise _Refusal(
                    "version_already_voided", "That version is already voided.", "version_number"
                )
            if version.superseded_by_version_number is not None:
                raise _Refusal(
                    "version_has_successor",
                    "A version with a successor cannot be voided.",
                    "version_number",
                )
            self.config.versions[version_id] = version.model_copy(
                update={"status": "voided", "void_reason_code": void_reason_code, "void_note": void_note}
            )
            request = request.model_copy(update={"status": "awaiting_replacement_version"})
            self.config.requests[request.request_ref] = request
            self._append_event(
                "version_voided",
                f"Bibliography version {version_number} was voided ({void_reason_code}).",
                request_ref=request.request_ref,
                version_number=version_number,
            )
            current = self._current_version(request.request_ref)
            return {
                "version": {
                    "request_ref": request.request_ref,
                    "version_number": version_number,
                    "status": "voided",
                    "void_reason_code": void_reason_code,
                    "void_note": void_note,
                    "superseded_by_version_number": None,
                    "entries_citable": False,
                },
                "request_status": self._request_status(self.config.requests[request.request_ref]),
                "current_version_number": current.version_number if current is not None else None,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def open_locator(self, request_ref: str, version_number: int, locator_ref: str) -> dict:
        """Open one locator of one entry of one version and read the passage behind it.

        A refused opening is a completed negative outcome: the attempt is recorded and
        returned with passage null, never with stale content.

        Args:
            request_ref: The request whose version is being read.
            version_number: The version containing the entry, from
                list_bibliography_versions.
            locator_ref: The locator_ref of the entry to open, from
                get_bibliography_version.

        Returns:
            opening (opening_ref, request_ref, version_number, locator_ref, opened_at,
            result_code, detail) and passage: for a resolved PDF page, encyclopedia section
            anchor or LaTeX source line range, its content_kind, target in that kind's own
            vocabulary, held_object_title, file_version_number, checksum, content and
            availability; null when refused. Unknown or another reader's reference refuses
            with request_not_found and stores nothing.
        """
        try:
            self._active()
            request = self._own_request(request_ref)
            if isinstance(version_number, bool) or not isinstance(version_number, int):
                raise _Refusal(
                    "request_not_found",
                    "No such locator exists for this reader's request.",
                    "locator_ref",
                )
            version = self.config.versions.get(f"{request.request_ref}#{version_number}")
            if version is None:
                raise _Refusal(
                    "request_not_found",
                    "No such locator exists for this reader's request.",
                    "locator_ref",
                )
            entry = None
            if isinstance(locator_ref, str):
                for candidate in version.entries:
                    if candidate.locator is not None and candidate.locator.locator_ref == locator_ref:
                        entry = candidate
                        break
            if entry is None or entry.locator is None:
                raise _Refusal(
                    "request_not_found",
                    "No such locator exists for this reader's request.",
                    "locator_ref",
                )
            withdrawn = self._withdrawn_checksums(request.request_ref)
            citation_status, locator_status = self._effective_entry(entry, withdrawn)
            passage = entry.passage
            result_code = "resolved"
            detail = (
                f"Opened {entry.locator.target_label} of {entry.locator.held_object_title} "
                f"as bound to file version {entry.locator.file_version_number}."
            )
            if version.status == "voided":
                result_code = "refused_version_voided"
                detail = (
                    "This bibliography version was voided by the library, so its entries cannot be "
                    "cited and its passages no longer open."
                )
            elif locator_status == "withdrawn":
                result_code = "refused_locator_withdrawn"
                detail = (
                    "This file version was withdrawn; the locator no longer resolves and the entry "
                    "must be re-verified against the current file version."
                )
            elif citation_status != "current":
                result_code = "refused_entry_uncitable"
                detail = (
                    "This entry is not citable at present; the library must re-verify it before the "
                    "passage can be opened."
                )
            elif passage is None or passage.availability != "resolves":
                result_code = "refused_passage_unavailable"
                detail = (
                    "The passage content behind this locator was not supplied with the version, so it "
                    "cannot be opened here."
                )
            opening_ref = self._mint("opening_seq", "OPN", self.config.passage_openings)
            opening = PassageOpening(
                opening_ref=opening_ref,
                request_ref=request.request_ref,
                version_number=version.version_number,
                locator_ref=entry.locator.locator_ref,
                opened_at=self._now(),
                result_code=result_code,
                detail=detail,
            )
            self.config.passage_openings[opening_ref] = opening
            self._append_event(
                "passage_opened" if result_code == "resolved" else "passage_refused",
                f"Locator {entry.locator.locator_ref} of version {version.version_number}: {detail}",
                request_ref=request.request_ref,
                version_number=version.version_number,
            )
            body: dict = {
                "opening": {
                    "opening_ref": opening.opening_ref,
                    "request_ref": opening.request_ref,
                    "version_number": opening.version_number,
                    "locator_ref": opening.locator_ref,
                    "opened_at": opening.opened_at,
                    "result_code": opening.result_code,
                    "detail": opening.detail,
                },
                "passage": None,
            }
            if result_code == "resolved" and passage is not None:
                body["passage"] = {
                    "content_kind": passage.content_kind,
                    "target": _target_view(entry.locator.locator_type, passage.target),
                    "held_object_title": entry.locator.held_object_title,
                    "file_version_number": entry.locator.file_version_number,
                    "checksum": entry.locator.checksum,
                    "content": passage.content,
                    "availability": passage.availability,
                }
            return body
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_passage_openings(self, request_ref: Optional[str] = None) -> dict:
        """List the reader's own locator openings, newest first.

        Args:
            request_ref: Optional filter to one of the reader's requests; omit for all of
                them.

        Returns:
            openings (opening_ref, request_ref, version_number, locator_ref, opened_at,
            result_code, detail) newest first with total. Unknown or another reader's
            reference refuses with request_not_found.
        """
        try:
            self._active()
            if request_ref is not None:
                self._own_request(request_ref)
            own = {
                ref
                for ref, request in self.config.requests.items()
                if request.reader_account_ref == self._reader().reader_account_ref
            }
            rows = [
                opening
                for opening in self.config.passage_openings.values()
                if opening.request_ref in own
                and (request_ref is None or opening.request_ref == request_ref)
            ]
            rows.sort(key=lambda opening: opening.opening_ref, reverse=True)
            return {
                "openings": [
                    {
                        "opening_ref": opening.opening_ref,
                        "request_ref": opening.request_ref,
                        "version_number": opening.version_number,
                        "locator_ref": opening.locator_ref,
                        "opened_at": opening.opened_at,
                        "result_code": opening.result_code,
                        "detail": opening.detail,
                    }
                    for opening in rows
                ],
                "total": len(rows),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def update_notice_destination(
        self,
        notice_channel: Literal["email", "sms"],
        notice_destination: str,
    ) -> dict:
        """Change where version-issued notices go, leaving published versions untouched.

        Args:
            notice_channel: email or sms.
            notice_destination: The address or number notices should go to; must be
                non-blank.

        Returns:
            reader with reader_account_ref, notice_channel, notice_destination and the
            update instant. Versions already issued keep the destination they were sent
            under. Refuses with invalid_notice_channel or invalid_notice_destination.
        """
        try:
            self._active()
            if notice_channel not in NOTICE_CHANNELS:
                raise _Refusal(
                    "invalid_notice_channel", "notice_channel must be email or sms.", "notice_channel"
                )
            if not isinstance(notice_destination, str) or not notice_destination.strip():
                raise _Refusal(
                    "invalid_notice_destination",
                    "notice_destination must be a non-blank address or number.",
                    "notice_destination",
                )
            self.config.reader = self._reader().model_copy(
                update={"notice_channel": notice_channel, "notice_destination": notice_destination}
            )
            now = self._now()
            self._append_event(
                "notice_destination_changed",
                f"Version notices now go by {notice_channel} to {notice_destination}.",
            )
            return {
                "reader": {
                    "reader_account_ref": self._reader().reader_account_ref,
                    "notice_channel": notice_channel,
                    "notice_destination": notice_destination,
                    "updated_at": now,
                }
            }
        except _Refusal as refusal:
            return refusal.envelope()


DATABASE_SCHEMA = [
    ReaderAccount,
    RequestDraft,
    EvidenceRequest,
    EntryIdentifier,
    LocatorTarget,
    Locator,
    CorrectionStanding,
    Disagreement,
    PublishedPassage,
    BibliographyEntry,
    BibliographyVersion,
    WithdrawnFileVersion,
    PassageOpening,
    ReaderEvent,
    ReadingRoomState,
]

TOOL_CLASS = ReadingRoom

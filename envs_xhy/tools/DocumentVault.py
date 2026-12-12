"""DocumentVault - the document clerk's evidence registry for VisaOffice (Bristol).

DocumentVault adopts the requirement checklist TripCase issues for one application
reference, registers and files uploaded records against named requirement lines,
records the clerk's acceptance or rejection per line, and serves the per-line
evidence-status read consumed by TripCase and SubmissionDesk. It never decides
readiness and never holds rule text, consulate references, advisories or fees.
"""

import re
from datetime import date, datetime
from typing import Annotated, Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

ACTOR = "document_clerk"
CHECKSUM_ALGORITHM = "SHA-256"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
OFFICE_TZ = ZoneInfo("Europe/London")

DocumentTypeCode = Literal[
    "PASSPORT",
    "TRAVEL_MEDICAL_INSURANCE",
    "BANK_STATEMENT",
    "ACCOMMODATION_PROOF",
    "FLIGHT_RESERVATION",
    "EMPLOYMENT_LETTER",
    "PHOTOGRAPH",
    "BIOMETRIC_RECEIPT",
    "OTHER",
]
ReviewReasonCode = Literal[
    "ILLEGIBLE",
    "NAME_MISMATCH",
    "EXPIRED",
    "WRONG_DOCUMENT_TYPE",
    "PERIOD_NOT_COVERED",
    "AMOUNT_BELOW_THRESHOLD",
    "COPY_INCOMPLETE",
    "INFORMATION_INCONSISTENT",
]
VoidReasonCode = Literal[
    "FILED_IN_ERROR",
    "DUPLICATE_SCAN",
    "WRONG_APPLICATION",
    "WRONG_TRAVELER",
    "ILLEGIBLE_SCAN",
    "REPLACED_BY_CORRECTED_DOCUMENT",
    "SUPERSEDED_BY_RENEWED_DOCUMENT",
]
ContentType = Literal["application/pdf", "image/jpeg", "image/png", "image/tiff"]
EvidenceStatus = Literal["draft", "filed", "rejected", "superseded", "voided"]
FileStatus = Literal["current", "superseded", "voided"]
LineStatus = Literal["satisfied", "pending_review", "rejected", "expired", "missing"]
ReviewOutcome = Literal["pending", "accepted", "rejected"]
CoverageState = Literal["active", "withdrawn_by_correction"]
ChecklistState = Literal["current", "superseded"]
EventType = Literal[
    "checklist_adopted",
    "checklist_superseded",
    "evidence_registered",
    "draft_updated",
    "draft_discarded",
    "evidence_filed",
    "coverage_reviewed",
    "evidence_corrected",
    "file_replaced",
    "evidence_superseded",
    "evidence_voided",
]

DOCUMENT_TYPE_CODES = [
    "PASSPORT",
    "TRAVEL_MEDICAL_INSURANCE",
    "BANK_STATEMENT",
    "ACCOMMODATION_PROOF",
    "FLIGHT_RESERVATION",
    "EMPLOYMENT_LETTER",
    "PHOTOGRAPH",
    "BIOMETRIC_RECEIPT",
    "OTHER",
]
REVIEW_REASON_CODES = [
    "ILLEGIBLE",
    "NAME_MISMATCH",
    "EXPIRED",
    "WRONG_DOCUMENT_TYPE",
    "PERIOD_NOT_COVERED",
    "AMOUNT_BELOW_THRESHOLD",
    "COPY_INCOMPLETE",
    "INFORMATION_INCONSISTENT",
]
VOID_REASON_CODES = [
    "FILED_IN_ERROR",
    "DUPLICATE_SCAN",
    "WRONG_APPLICATION",
    "WRONG_TRAVELER",
    "ILLEGIBLE_SCAN",
    "REPLACED_BY_CORRECTED_DOCUMENT",
    "SUPERSEDED_BY_RENEWED_DOCUMENT",
]
CONTENT_TYPES = ["application/pdf", "image/jpeg", "image/png", "image/tiff"]
EVIDENCE_STATUSES = ["draft", "filed", "rejected", "superseded", "voided"]
REQUIREMENT_LINE_STATUSES = [
    "satisfied",
    "pending_review",
    "rejected",
    "expired",
    "missing",
]
FILE_STATUSES = ["current", "superseded", "voided"]
EVENT_TYPES = [
    "checklist_adopted",
    "checklist_superseded",
    "evidence_registered",
    "draft_updated",
    "draft_discarded",
    "evidence_filed",
    "coverage_reviewed",
    "evidence_corrected",
    "file_replaced",
    "evidence_superseded",
    "evidence_voided",
]


class _Refusal(Exception):
    """Controlled refusal carrying the public error envelope."""

    def __init__(self, code: str, message: str, **details):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    def envelope(self) -> dict:
        err = {"code": self.code, "message": self.message}
        if self.details:
            err["details"] = self.details
        return {"success": False, "error": err}


def _require_text(value, field):
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", field + " must be a string.")
    if not value.strip():
        raise _Refusal("invalid_argument", field + " must not be blank.")
    return value


def _optional_text(value, field):
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", field + " must be a string or null.")
    return value


def _require_int(value, field, minimum=0):
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_argument", field + " must be an integer.")
    if value < minimum:
        raise _Refusal(
            "invalid_argument", field + " must be at least " + str(minimum) + "."
        )
    return value


def _require_bool(value, field):
    if not isinstance(value, bool):
        raise _Refusal("invalid_argument", field + " must be a boolean.")
    return value


def _parse_instant(value, field):
    if not isinstance(value, str):
        raise _Refusal("invalid_datetime", field + " must be an ISO-8601 date-time string.")
    text = value.strip()
    if not text:
        raise _Refusal("invalid_datetime", field + " must be an ISO-8601 date-time string.")
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        raise _Refusal(
            "invalid_datetime",
            field + " must be an ISO-8601 date-time such as 2026-07-20T15:00:00+01:00; got "
            + repr(value) + ".",
        )
    if parsed.tzinfo is None:
        # A date-time without an offset is read as the office's Europe/London wall clock.
        parsed = parsed.replace(tzinfo=OFFICE_TZ)
    return parsed


def _parse_date_strict(value, field):
    if not isinstance(value, str):
        raise _Refusal("invalid_date", field + " must be a YYYY-MM-DD date string.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _Refusal(
            "invalid_date", field + " must be a YYYY-MM-DD date such as 2026-07-25; got " + repr(value) + "."
        )
    if parsed.isoformat() != value:
        raise _Refusal("invalid_date", field + " must be a zero-padded YYYY-MM-DD date.")
    return parsed


def _s(value):
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return str(value)


class RequirementChecklistLine(BaseModel):
    """One ordered requirement line inside one adopted checklist version."""

    line_key: str = Field(description="Stable key of this line within its checklist version.")
    application_reference: str = Field(description="Carried TripCase application reference.")
    checklist_version: int = Field(ge=1, description="DocumentVault adoption number.")
    rule_version: str = Field(description="Exact EntryRules rule version pinned by TripCase.")
    line_no: int = Field(ge=0, description="Ordered position carried from TripCase.")
    requirement_code: str = Field(description="EntryRules requirement code, carried verbatim.")
    label: str = Field(description="Requirement label as carried.")
    category: str = Field(description="Requirement category as carried.")
    obligation: str = Field(description="Obligation as carried, e.g. mandatory or recommended.")
    accepted_evidence_hint: Optional[str] = Field(
        default=None, description="Informational evidence hint carried with the line."
    )
    coverage_required_through: Optional[str] = Field(
        default=None, description="Date through which evidence must stay valid, carried with the line."
    )


class RequirementChecklist(BaseModel):
    """DocumentVault's adopted mirror of the checklist TripCase issued for one case."""

    checklist_key: str = Field(description="Key of this adopted checklist version.")
    application_reference: str = Field(description="Carried TripCase application reference.")
    checklist_version: int = Field(ge=1, description="DocumentVault adoption number, monotonic per case.")
    traveler_display_name: str = Field(description="Traveler display name as carried.")
    destination_country: str = Field(description="Destination country as carried.")
    nationality: str = Field(description="Traveler nationality as carried.")
    passport_type: str = Field(description="Passport type as carried.")
    travel_purpose: str = Field(description="Travel purpose as carried.")
    rule_set_code: str = Field(description="EntryRules rule set code as carried.")
    rule_version: str = Field(description="Exact EntryRules rule version pinned by TripCase.")
    intended_departure_date: str = Field(description="Intended departure date, Europe/London local.")
    intended_return_date: str = Field(description="Intended return date, Europe/London local.")
    checklist_issued_at: str = Field(description="Instant TripCase issued the checklist.")
    recorded_at: str = Field(description="Instant DocumentVault adopted the checklist.")
    state: ChecklistState = Field(default="current", description="Current or superseded.")
    supersedes_checklist_version: Optional[int] = Field(
        default=None, description="Earlier adoption number this version supersedes."
    )
    line_count: int = Field(default=0, ge=0, description="Number of requirement lines carried.")
    recheck_reason: Optional[str] = Field(
        default=None, description="Reason stated when a re-check changes the rule version."
    )


class EvidenceFile(BaseModel):
    """Immutable scan identity and version for one uploaded record."""

    file_id: str = Field(description="File version identifier.")
    evidence_reference: str = Field(description="Evidence record this file version belongs to.")
    application_reference: str = Field(description="Carried application reference.")
    file_name: str = Field(description="Uploaded file name.")
    content_type: ContentType = Field(description="Accepted media type of the upload.")
    size_bytes: int = Field(ge=0, description="Uploaded size in bytes.")
    page_count: int = Field(ge=0, description="Page count of the scan.")
    checksum_algorithm: Literal["SHA-256"] = Field(
        default=CHECKSUM_ALGORITHM, description="Fixed digest algorithm."
    )
    checksum_value: str = Field(description="64 lowercase hex characters, SHA-256 over the file bytes.")
    status: FileStatus = Field(default="current", description="Current, superseded or voided.")
    supersedes_file_id: Optional[str] = Field(default=None, description="Earlier file version replaced.")
    replacement_reason_code: Optional[str] = Field(
        default=None, description="Reason code recorded for the replacement."
    )
    uploaded_at: str = Field(description="Instant the file version was recorded.")


class EvidenceCoverageLine(BaseModel):
    """The join between one evidence record and one named requirement line."""

    coverage_key: str = Field(description="Key of this coverage line.")
    evidence_reference: str = Field(description="Evidence record offering the document.")
    application_reference: str = Field(description="Carried application reference.")
    rule_version: str = Field(description="Rule version of the named requirement line.")
    line_no: int = Field(ge=0, description="Line number of the named requirement line.")
    requirement_code: str = Field(description="Requirement code of the named line.")
    review_outcome: ReviewOutcome = Field(default="pending", description="Clerk judgement on this line.")
    review_reason_code: Optional[str] = Field(default=None, description="Reason code when rejected.")
    review_note: Optional[str] = Field(default=None, description="Clerk note for the judgement.")
    reviewed_at: Optional[str] = Field(default=None, description="Instant of the latest judgement.")
    state: CoverageState = Field(default="active", description="Active or withdrawn by correction.")
    added_at: str = Field(description="Instant the coverage line was created.")


class EvidenceRecord(BaseModel):
    """The clerk's record of one uploaded document for one application reference."""

    evidence_reference: str = Field(description="Citable local evidence reference.")
    application_reference: str = Field(description="Carried TripCase application reference.")
    document_type_code: DocumentTypeCode = Field(description="Local document type catalogue entry.")
    document_label: str = Field(description="Document label as printed on the upload.")
    holder_name: str = Field(description="Holder name as printed on the document.")
    document_number: Optional[str] = Field(default=None, description="Document number as printed.")
    issuing_authority: Optional[str] = Field(default=None, description="Issuing authority as printed.")
    received_at: str = Field(description="Instant the office received the upload.")
    document_expiry_date: Optional[str] = Field(default=None, description="Expiry date as printed.")
    current_file_id: Optional[str] = Field(default=None, description="Current file version identifier.")
    status: EvidenceStatus = Field(default="draft", description="Lifecycle status of the record.")
    supersedes_evidence_reference: Optional[str] = Field(
        default=None, description="Earlier evidence this record supersedes."
    )
    superseded_by_evidence_reference: Optional[str] = Field(
        default=None, description="Replacement evidence that superseded this record."
    )
    duplicate_of_evidence_reference: Optional[str] = Field(
        default=None, description="Acknowledged duplicate of this evidence reference."
    )
    void_reason_code: Optional[str] = Field(default=None, description="Reason code recorded on void.")
    void_note: Optional[str] = Field(default=None, description="Free-text note recorded on void.")
    voided_at: Optional[str] = Field(default=None, description="Instant the record was voided.")
    notes: Optional[str] = Field(default=None, description="Clerk notes for the record.")
    created_at: str = Field(description="Instant the record was registered.")
    updated_at: str = Field(description="Instant of the latest change to the record.")
    filed_at: Optional[str] = Field(default=None, description="Instant the record was filed.")


class EvidenceEvent(BaseModel):
    """Append-only audit entry for the evidence registry."""

    event_id: str = Field(description="Event identifier, ascending.")
    application_reference: Optional[str] = Field(default=None, description="Carried application reference.")
    evidence_reference: Optional[str] = Field(default=None, description="Evidence record concerned.")
    event_type: EventType = Field(description="Kind of audit event.")
    occurred_at: str = Field(description="Instant the event occurred.")
    actor: str = Field(default=ACTOR, description="Office actor that recorded the event.")
    field_name: Optional[str] = Field(default=None, description="Field or link the event concerns.")
    previous_value: Optional[str] = Field(default=None, description="Value before the change.")
    new_value: Optional[str] = Field(default=None, description="Value after the change.")
    reason_code: Optional[str] = Field(default=None, description="Reason code recorded with the event.")
    note: Optional[str] = Field(default=None, description="Free-text note carried with the event.")


class DocumentVaultState(BaseModel):
    """Complete DocumentVault state."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00", description="Environment clock instant."
    )
    office_time_zone: str = Field(default="Europe/London", description="Office local time zone.")
    office_hours_start: str = Field(default="09:00", description="Local opening time.")
    office_hours_end: str = Field(default="17:30", description="Local closing time.")
    evidence_seq: int = Field(default=0, ge=0, description="Last issued evidence reference number.")
    file_seq: int = Field(default=0, ge=0, description="Last issued file version number.")
    event_seq: int = Field(default=0, ge=0, description="Last issued event number.")
    checklists: Dict[str, RequirementChecklist] = Field(
        default_factory=dict, description="Adopted checklist versions keyed by case and version."
    )
    checklist_lines: Dict[str, RequirementChecklistLine] = Field(
        default_factory=dict, description="Requirement lines of every adopted version."
    )
    evidence_records: Dict[str, EvidenceRecord] = Field(
        default_factory=dict, description="Evidence records keyed by evidence reference."
    )
    coverage_lines: Dict[str, EvidenceCoverageLine] = Field(
        default_factory=dict, description="Coverage lines keyed by evidence and requirement line."
    )
    evidence_files: Dict[str, EvidenceFile] = Field(
        default_factory=dict, description="File versions keyed by file identifier."
    )
    events: Dict[str, EvidenceEvent] = Field(
        default_factory=dict, description="Append-only audit events keyed by event identifier."
    )


AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/current_time",
        "/office_time_zone",
        "/evidence_seq",
        "/file_seq",
        "/event_seq",
    ],
    "collections": {
        "/checklists": {"key": "checklist_key"},
        "/checklist_lines": {"key": "line_key"},
        "/evidence_records": {
            "key": "evidence_reference",
            "counter": "/evidence_seq",
            "counter_prefix": "EV-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/coverage_lines": {"key": "coverage_key"},
        "/evidence_files": {
            "key": "file_id",
            "counter": "/file_seq",
            "counter_prefix": "FILE-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "EVT-",
            "counter_base": 10,
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Guard the domain invariants the host cannot check for Seed/Advance edits."""
    prior = DocumentVaultState(**before) if before else DocumentVaultState()
    current = DocumentVaultState(**after) if after else DocumentVaultState()

    for event_id, event in prior.events.items():
        if event_id not in current.events:
            raise ValueError(
                "events are append-only: event " + event_id + " cannot be removed"
            )
        if current.events[event_id].model_dump() != event.model_dump():
            raise ValueError(
                "event " + event_id + " is immutable; record a new event instead of editing it"
            )

    for attr in ("evidence_seq", "file_seq", "event_seq"):
        if getattr(current, attr) < getattr(prior, attr):
            raise ValueError(
                attr + " is runtime-owned and cannot decrease from "
                + str(getattr(prior, attr)) + " to " + str(getattr(current, attr))
            )

    for key, checklist in prior.checklists.items():
        if key not in current.checklists:
            raise ValueError(
                "checklist " + key + " cannot be removed; earlier versions stay readable"
            )
        now = current.checklists[key]
        for field in (
            "application_reference",
            "checklist_version",
            "rule_version",
            "rule_set_code",
            "intended_departure_date",
            "intended_return_date",
            "checklist_issued_at",
        ):
            if getattr(checklist, field) != getattr(now, field):
                raise ValueError(
                    "checklist " + key + " field " + field + " is immutable; it carried "
                    + repr(getattr(checklist, field)) + " and may only keep that value"
                )
        if checklist.state == "superseded" and now.state != "superseded":
            raise ValueError(
                "checklist " + key + " is a superseded version and cannot become current again"
            )

    for key, line in prior.checklist_lines.items():
        if key not in current.checklist_lines:
            raise ValueError(
                "checklist line " + key + " cannot be removed; adopt a new version instead"
            )
        now = current.checklist_lines[key]
        for field in (
            "application_reference",
            "checklist_version",
            "rule_version",
            "line_no",
            "requirement_code",
        ):
            if getattr(line, field) != getattr(now, field):
                raise ValueError(
                    "checklist line " + key + " field " + field + " is immutable; it carried "
                    + repr(getattr(line, field))
                )

    for ref, record in prior.evidence_records.items():
        if ref not in current.evidence_records:
            raise ValueError(
                "evidence record " + ref
                + " cannot be removed; void or supersede it so it stays resolvable"
            )
        if current.evidence_records[ref].evidence_reference != ref:
            raise ValueError(
                "evidence record " + ref + " must keep evidence_reference " + ref
            )

    for key, coverage in current.coverage_lines.items():
        if coverage.evidence_reference not in current.evidence_records:
            raise ValueError(
                "coverage line " + key + " references unknown evidence "
                + coverage.evidence_reference
            )

    for file_id, evidence_file in current.evidence_files.items():
        if evidence_file.file_id != file_id:
            raise ValueError(
                "file " + file_id + " must keep file_id " + file_id
            )
        if evidence_file.evidence_reference not in current.evidence_records:
            raise ValueError(
                "file " + file_id + " references unknown evidence "
                + evidence_file.evidence_reference
            )
        if not SHA256_RE.match(evidence_file.checksum_value):
            raise ValueError(
                "file " + file_id + " checksum_value must be 64 lowercase hex characters, got "
                + repr(evidence_file.checksum_value)
            )


class DocumentVault:
    """DocumentVault environment: the document clerk's evidence registry."""

    def __init__(self, config: dict):
        self.config = DocumentVaultState(**config)

    # --- internal helpers -------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _tz(self) -> ZoneInfo:
        return ZoneInfo(self.config.office_time_zone)

    def _local_date_of(self, instant_text: str) -> date:
        return _parse_instant(instant_text, "instant").astimezone(self._tz()).date()

    def _now_dt(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _alloc_seq(self, attr: str, prefix: str, taken) -> str:
        number = getattr(self.config, attr)
        while True:
            number += 1
            candidate = prefix + str(number).zfill(4)
            if candidate not in taken:
                break
        setattr(self.config, attr, number)
        return candidate

    def _next_evidence_reference(self) -> str:
        return self._alloc_seq(
            "evidence_seq", "EV-", set(self.config.evidence_records.keys())
        )

    def _next_file_id(self) -> str:
        return self._alloc_seq(
            "file_seq", "FILE-", set(self.config.evidence_files.keys())
        )

    def _log_event(
        self,
        event_type: str,
        application_reference: Optional[str] = None,
        evidence_reference: Optional[str] = None,
        field_name: Optional[str] = None,
        previous_value=None,
        new_value=None,
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
    ) -> str:
        event_id = self._alloc_seq(
            "event_seq", "EVT-", set(self.config.events.keys())
        )
        self.config.events[event_id] = EvidenceEvent(
            event_id=event_id,
            application_reference=application_reference,
            evidence_reference=evidence_reference,
            event_type=event_type,
            occurred_at=self._now(),
            actor=ACTOR,
            field_name=field_name,
            previous_value=_s(previous_value),
            new_value=_s(new_value),
            reason_code=reason_code,
            note=note,
        )
        return event_id

    def _current_checklist(self, application_reference: str) -> Optional[RequirementChecklist]:
        found = None
        for checklist in self.config.checklists.values():
            if (
                checklist.application_reference == application_reference
                and checklist.state == "current"
            ):
                if found is None or checklist.checklist_version > found.checklist_version:
                    found = checklist
        return found

    def _get_checklist(
        self, application_reference: str, version: Optional[int]
    ) -> RequirementChecklist:
        if version is None:
            checklist = self._current_checklist(application_reference)
            if checklist is None:
                raise _Refusal(
                    "checklist_not_found",
                    "No requirement checklist has been adopted for application reference "
                    + repr(application_reference)
                    + "; record the checklist TripCase issued first.",
                )
            return checklist
        version = _require_int(version, "checklist_version", minimum=1)
        key = application_reference + "|v" + str(version)
        checklist = self.config.checklists.get(key)
        if checklist is None:
            raise _Refusal(
                "checklist_not_found",
                "No checklist version " + str(version) + " has been adopted for application reference "
                + repr(application_reference) + ".",
            )
        return checklist

    def _lines_for(self, application_reference: str, version: int) -> List[RequirementChecklistLine]:
        lines = [
            line
            for line in self.config.checklist_lines.values()
            if line.application_reference == application_reference
            and line.checklist_version == version
        ]
        lines.sort(key=lambda line: line.line_no)
        return lines

    def _coverage_for(self, evidence_reference: str) -> List[EvidenceCoverageLine]:
        lines = [
            coverage
            for coverage in self.config.coverage_lines.values()
            if coverage.evidence_reference == evidence_reference
        ]
        lines.sort(key=lambda coverage: (coverage.rule_version, coverage.line_no))
        return lines

    def _active_coverage_for(self, evidence_reference: str) -> List[EvidenceCoverageLine]:
        return [
            coverage
            for coverage in self._coverage_for(evidence_reference)
            if coverage.state == "active"
        ]

    def _files_for(self, evidence_reference: str) -> List[EvidenceFile]:
        files = [
            evidence_file
            for evidence_file in self.config.evidence_files.values()
            if evidence_file.evidence_reference == evidence_reference
        ]
        files.sort(key=lambda evidence_file: evidence_file.file_id)
        return files

    def _parse_triples(
        self,
        raw,
        checklist: RequirementChecklist,
        field_name: str,
    ) -> List[Dict[str, object]]:
        if not isinstance(raw, list):
            raise _Refusal(
                "invalid_argument",
                field_name + " must be a list of objects with rule_version, line_no and requirement_code.",
            )
        if not raw:
            raise _Refusal(
                "invalid_coverage",
                field_name + " must name at least one requirement line of the current checklist version.",
            )
        valid = {
            (line.rule_version, line.line_no, line.requirement_code)
            for line in self._lines_for(
                checklist.application_reference, checklist.checklist_version
            )
        }
        seen = []
        triples: List[Dict[str, object]] = []
        for position, item in enumerate(raw):
            label = field_name + "[" + str(position) + "]"
            if not isinstance(item, dict):
                raise _Refusal(
                    "invalid_argument",
                    label + " must be an object with rule_version, line_no and requirement_code.",
                )
            rule_version = item.get("rule_version")
            line_no = item.get("line_no")
            requirement_code = item.get("requirement_code")
            if not isinstance(rule_version, str) or not rule_version.strip():
                raise _Refusal(
                    "invalid_argument", label + ".rule_version must be a non-blank string."
                )
            if isinstance(line_no, bool) or not isinstance(line_no, int):
                raise _Refusal("invalid_argument", label + ".line_no must be an integer.")
            if not isinstance(requirement_code, str) or not requirement_code.strip():
                raise _Refusal(
                    "invalid_argument", label + ".requirement_code must be a non-blank string."
                )
            triple = (rule_version, line_no, requirement_code)
            if triple in seen:
                raise _Refusal(
                    "duplicate_requirement_line",
                    label + " repeats requirement line "
                    + requirement_code + " line_no " + str(line_no) + ".",
                )
            seen.append(triple)
            if triple not in valid:
                raise _Refusal(
                    "requirement_line_not_in_checklist",
                    label + " names requirement line rule_version " + repr(rule_version)
                    + ", line_no " + str(line_no) + ", requirement_code " + repr(requirement_code)
                    + ", which is not present in current checklist version "
                    + str(checklist.checklist_version) + " for application reference "
                    + repr(checklist.application_reference)
                    + "; use the rule_version, line_no and requirement_code of the current version.",
                )
            triples.append(
                {
                    "rule_version": rule_version,
                    "line_no": line_no,
                    "requirement_code": requirement_code,
                }
            )
        return triples

    def _digest_holder(self, application_reference: str, checksum_value: str) -> Optional[str]:
        for evidence_file in self.config.evidence_files.values():
            if evidence_file.status == "voided":
                continue
            if evidence_file.checksum_value != checksum_value:
                continue
            record = self.config.evidence_records.get(evidence_file.evidence_reference)
            if record is None or record.application_reference != application_reference:
                continue
            return record.evidence_reference
        return None

    def _validate_file_inputs(
        self,
        file_name,
        content_type,
        size_bytes,
        page_count,
        checksum_value,
    ) -> None:
        _require_text(file_name, "file_name")
        if content_type not in CONTENT_TYPES:
            raise _Refusal(
                "invalid_content_type",
                "content_type must be one of " + ", ".join(CONTENT_TYPES) + ".",
            )
        _require_int(size_bytes, "size_bytes", minimum=0)
        _require_int(page_count, "page_count", minimum=0)
        if not isinstance(checksum_value, str) or not SHA256_RE.match(checksum_value):
            raise _Refusal(
                "invalid_checksum",
                "checksum_value must be exactly 64 lowercase hexadecimal characters "
                "(SHA-256 over the uploaded file bytes).",
            )

    def _validate_record_fields(
        self,
        application_reference,
        document_type_code,
        document_label,
        holder_name,
        received_at,
        document_expiry_date,
        document_number,
        issuing_authority,
    ) -> None:
        _require_text(application_reference, "application_reference")
        if document_type_code not in DOCUMENT_TYPE_CODES:
            raise _Refusal(
                "invalid_document_type",
                "document_type_code must be one of " + ", ".join(DOCUMENT_TYPE_CODES) + ".",
            )
        _require_text(document_label, "document_label")
        _require_text(holder_name, "holder_name")
        _optional_text(document_number, "document_number")
        _optional_text(issuing_authority, "issuing_authority")
        received = _parse_instant(received_at, "received_at")
        if received > self._now_dt():
            raise _Refusal(
                "received_at_in_future",
                "received_at " + received_at + " is later than the office clock "
                + self._now() + "; the office cannot receive a document before it arrives.",
            )
        if document_expiry_date is not None:
            expiry = _parse_date_strict(document_expiry_date, "document_expiry_date")
            received_local_date = received.astimezone(self._tz()).date()
            if expiry < received_local_date:
                raise _Refusal(
                    "document_already_expired",
                    "document_expiry_date " + document_expiry_date
                    + " is already past at receipt on local date "
                    + received_local_date.isoformat() + ".",
                )

    def _refresh_record_status(self, record: EvidenceRecord) -> None:
        if record.status in ("draft", "superseded", "voided"):
            return
        active = self._active_coverage_for(record.evidence_reference)
        if active and all(coverage.review_outcome == "rejected" for coverage in active):
            record.status = "rejected"
        else:
            record.status = "filed"

    # --- serializers ------------------------------------------------------

    def _line_dict(self, line: RequirementChecklistLine) -> dict:
        return {
            "rule_version": line.rule_version,
            "line_no": line.line_no,
            "requirement_code": line.requirement_code,
            "label": line.label,
            "category": line.category,
            "obligation": line.obligation,
            "accepted_evidence_hint": line.accepted_evidence_hint,
            "coverage_required_through": line.coverage_required_through,
        }

    def _checklist_dict(self, checklist: RequirementChecklist, include_lines: bool = False) -> dict:
        out = {
            "application_reference": checklist.application_reference,
            "checklist_version": checklist.checklist_version,
            "traveler_display_name": checklist.traveler_display_name,
            "destination_country": checklist.destination_country,
            "nationality": checklist.nationality,
            "passport_type": checklist.passport_type,
            "travel_purpose": checklist.travel_purpose,
            "rule_set_code": checklist.rule_set_code,
            "rule_version": checklist.rule_version,
            "intended_departure_date": checklist.intended_departure_date,
            "intended_return_date": checklist.intended_return_date,
            "checklist_issued_at": checklist.checklist_issued_at,
            "recorded_at": checklist.recorded_at,
            "state": checklist.state,
            "supersedes_checklist_version": checklist.supersedes_checklist_version,
            "line_count": checklist.line_count,
            "recheck_reason": checklist.recheck_reason,
        }
        if include_lines:
            out["lines"] = [
                self._line_dict(line)
                for line in self._lines_for(
                    checklist.application_reference, checklist.checklist_version
                )
            ]
        return out

    def _file_dict(self, evidence_file: EvidenceFile) -> dict:
        return {
            "file_id": evidence_file.file_id,
            "file_name": evidence_file.file_name,
            "content_type": evidence_file.content_type,
            "size_bytes": evidence_file.size_bytes,
            "page_count": evidence_file.page_count,
            "checksum_algorithm": evidence_file.checksum_algorithm,
            "checksum_value": evidence_file.checksum_value,
            "status": evidence_file.status,
            "supersedes_file_id": evidence_file.supersedes_file_id,
            "replacement_reason_code": evidence_file.replacement_reason_code,
            "uploaded_at": evidence_file.uploaded_at,
        }

    def _coverage_dict(self, coverage: EvidenceCoverageLine) -> dict:
        return {
            "evidence_reference": coverage.evidence_reference,
            "rule_version": coverage.rule_version,
            "line_no": coverage.line_no,
            "requirement_code": coverage.requirement_code,
            "review_outcome": coverage.review_outcome,
            "review_reason_code": coverage.review_reason_code,
            "review_note": coverage.review_note,
            "reviewed_at": coverage.reviewed_at,
            "state": coverage.state,
            "added_at": coverage.added_at,
        }

    def _evidence_dict(self, record: EvidenceRecord, include_detail: bool = False) -> dict:
        out = {
            "evidence_reference": record.evidence_reference,
            "application_reference": record.application_reference,
            "document_type_code": record.document_type_code,
            "document_label": record.document_label,
            "holder_name": record.holder_name,
            "document_number": record.document_number,
            "issuing_authority": record.issuing_authority,
            "received_at": record.received_at,
            "document_expiry_date": record.document_expiry_date,
            "current_file_id": record.current_file_id,
            "status": record.status,
            "supersedes_evidence_reference": record.supersedes_evidence_reference,
            "superseded_by_evidence_reference": record.superseded_by_evidence_reference,
            "duplicate_of_evidence_reference": record.duplicate_of_evidence_reference,
            "void_reason_code": record.void_reason_code,
            "void_note": record.void_note,
            "voided_at": record.voided_at,
            "notes": record.notes,
            "created_at": record.created_at,
            "updated_at": record.updated_at,
            "filed_at": record.filed_at,
        }
        if include_detail:
            out["coverage_lines"] = [
                self._coverage_dict(coverage)
                for coverage in self._coverage_for(record.evidence_reference)
            ]
            out["files"] = [
                self._file_dict(evidence_file)
                for evidence_file in self._files_for(record.evidence_reference)
            ]
        return out

    def _event_dict(self, event: EvidenceEvent) -> dict:
        return {
            "event_id": event.event_id,
            "application_reference": event.application_reference,
            "evidence_reference": event.evidence_reference,
            "event_type": event.event_type,
            "occurred_at": event.occurred_at,
            "actor": event.actor,
            "field_name": event.field_name,
            "previous_value": event.previous_value,
            "new_value": event.new_value,
            "reason_code": event.reason_code,
            "note": event.note,
        }

    # --- checklist intake -------------------------------------------------

    @tool
    def record_requirement_checklist(
        self,
        application_reference: str,
        traveler_display_name: str,
        destination_country: str,
        nationality: str,
        passport_type: str,
        travel_purpose: str,
        rule_set_code: str,
        rule_version: str,
        intended_departure_date: str,
        intended_return_date: str,
        checklist_issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        lines: List[Dict[str, Union[str, int, None]]],
        recheck_reason: Optional[str] = None,
    ) -> dict:
        """Adopt the requirement checklist TripCase issued for one application reference.

        The first adoption becomes checklist version 1; a later adoption supersedes the
        previous version, which stays readable and unedited. Requirement lines are carried
        verbatim from TripCase and are never authored or re-ordered here.

        Args:
            application_reference: Opaque TripCase application reference, carried verbatim.
            traveler_display_name: Traveler display name as carried on the checklist.
            destination_country: Destination country as carried.
            nationality: Traveler nationality as carried.
            passport_type: Passport type as carried.
            travel_purpose: Travel purpose as carried.
            rule_set_code: EntryRules rule set code as carried.
            rule_version: Exact EntryRules rule version TripCase pinned.
            intended_departure_date: Intended departure date, YYYY-MM-DD.
            intended_return_date: Intended return date, YYYY-MM-DD, on or after departure.
            checklist_issued_at: ISO-8601 date-time TripCase issued the checklist.
            lines: Ordered requirement lines, each with line_no, requirement_code, label,
                and optional category, obligation, accepted_evidence_hint and
                coverage_required_through (YYYY-MM-DD).
            recheck_reason: Required when the pinned rule_version differs from the version
                already adopted for this application reference.

        Returns:
            The adopted checklist version with its ordered lines, the version number and
            the superseded version number; each line carries the rule_version, line_no and
            requirement_code to quote when registering evidence.
        """
        try:
            for value, name in (
                (application_reference, "application_reference"),
                (traveler_display_name, "traveler_display_name"),
                (destination_country, "destination_country"),
                (nationality, "nationality"),
                (passport_type, "passport_type"),
                (travel_purpose, "travel_purpose"),
                (rule_set_code, "rule_set_code"),
                (rule_version, "rule_version"),
            ):
                _require_text(value, name)
            departure = _parse_date_strict(intended_departure_date, "intended_departure_date")
            returned = _parse_date_strict(intended_return_date, "intended_return_date")
            if departure > returned:
                raise _Refusal(
                    "invalid_travel_window",
                    "intended_departure_date " + intended_departure_date
                    + " is after intended_return_date " + intended_return_date + ".",
                )
            issued = _parse_instant(checklist_issued_at, "checklist_issued_at")
            if not isinstance(lines, list) or not lines:
                raise _Refusal(
                    "invalid_checklist_lines",
                    "lines must be a non-empty list of requirement lines carried from TripCase.",
                )
            prior = self._current_checklist(application_reference)
            if prior is not None and prior.rule_version != rule_version:
                if not isinstance(recheck_reason, str) or not recheck_reason.strip():
                    raise _Refusal(
                        "recheck_reason_required",
                        "rule_version " + repr(rule_version)
                        + " differs from the previously adopted rule_version "
                        + repr(prior.rule_version) + " for application reference "
                        + repr(application_reference)
                        + "; pass recheck_reason to state why EntryRules was re-checked.",
                    )
            parsed_lines: List[Dict[str, Union[str, int, None]]] = []
            seen = []
            for position, item in enumerate(lines):
                label = "lines[" + str(position) + "]"
                if not isinstance(item, dict):
                    raise _Refusal(
                        "invalid_checklist_lines", label + " must be an object."
                    )
                line_no = item.get("line_no")
                if isinstance(line_no, bool) or not isinstance(line_no, int) or line_no < 0:
                    raise _Refusal(
                        "invalid_checklist_lines", label + ".line_no must be a non-negative integer."
                    )
                requirement_code = item.get("requirement_code")
                _require_text(requirement_code, label + ".requirement_code")
                line_rule_version = item.get("rule_version", rule_version)
                _require_text(line_rule_version, label + ".rule_version")
                if line_rule_version != rule_version:
                    raise _Refusal(
                        "inconsistent_rule_version",
                        label + ".rule_version " + repr(line_rule_version)
                        + " differs from the checklist rule_version " + repr(rule_version)
                        + "; every carried line belongs to the pinned version.",
                    )
                _require_text(item.get("label"), label + ".label")
                category = item.get("category", "")
                obligation = item.get("obligation", "")
                hint = item.get("accepted_evidence_hint")
                if category is None:
                    category = ""
                if obligation is None:
                    obligation = ""
                _require_text(category, label + ".category") if category else None
                _require_text(obligation, label + ".obligation") if obligation else None
                if hint is not None:
                    _optional_text(hint, label + ".accepted_evidence_hint")
                coverage_through = item.get("coverage_required_through")
                if coverage_through is not None:
                    _parse_date_strict(coverage_through, label + ".coverage_required_through")
                identity = (rule_version, line_no, requirement_code)
                if identity in seen:
                    raise _Refusal(
                        "duplicate_requirement_line",
                        label + " repeats requirement line " + requirement_code
                        + " line_no " + str(line_no) + " of rule_version "
                        + repr(rule_version) + ".",
                    )
                seen.append(identity)
                parsed_lines.append(
                    {
                        "line_no": line_no,
                        "requirement_code": requirement_code,
                        "label": item.get("label"),
                        "category": category,
                        "obligation": obligation,
                        "accepted_evidence_hint": hint,
                        "coverage_required_through": coverage_through,
                    }
                )

            version = 1 if prior is None else prior.checklist_version + 1
            recorded_at = self._now()
            if prior is not None:
                prior.state = "superseded"
                self._log_event(
                    "checklist_superseded",
                    application_reference=application_reference,
                    field_name="checklist_version",
                    previous_value=prior.checklist_version,
                    new_value=version,
                    reason_code=None,
                    note="superseded by checklist version " + str(version),
                )
            checklist = RequirementChecklist(
                checklist_key=application_reference + "|v" + str(version),
                application_reference=application_reference,
                checklist_version=version,
                traveler_display_name=traveler_display_name,
                destination_country=destination_country,
                nationality=nationality,
                passport_type=passport_type,
                travel_purpose=travel_purpose,
                rule_set_code=rule_set_code,
                rule_version=rule_version,
                intended_departure_date=intended_departure_date,
                intended_return_date=intended_return_date,
                checklist_issued_at=checklist_issued_at,
                recorded_at=recorded_at,
                state="current",
                supersedes_checklist_version=None if prior is None else prior.checklist_version,
                line_count=len(parsed_lines),
                recheck_reason=recheck_reason,
            )
            for item in parsed_lines:
                line_key = (
                    application_reference + "|v" + str(version) + "|"
                    + str(item["line_no"]) + "|" + str(item["requirement_code"])
                )
                self.config.checklist_lines[line_key] = RequirementChecklistLine(
                    line_key=line_key,
                    application_reference=application_reference,
                    checklist_version=version,
                    rule_version=rule_version,
                    line_no=int(item["line_no"]),
                    requirement_code=str(item["requirement_code"]),
                    label=str(item["label"]),
                    category=str(item["category"]),
                    obligation=str(item["obligation"]),
                    accepted_evidence_hint=item["accepted_evidence_hint"],
                    coverage_required_through=item["coverage_required_through"],
                )
            self.config.checklists[checklist.checklist_key] = checklist
            self._log_event(
                "checklist_adopted",
                application_reference=application_reference,
                field_name="checklist_version",
                previous_value=None if prior is None else prior.checklist_version,
                new_value=version,
                note="rule_version " + rule_version + " with "
                + str(len(parsed_lines)) + " requirement lines",
            )
            return {
                "success": True,
                "checklist": self._checklist_dict(checklist, include_lines=True),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_requirement_checklist(
        self,
        application_reference: str,
        checklist_version: Optional[int] = None,
    ) -> dict:
        """Read one adopted checklist version, by default the current version for the case.

        Args:
            application_reference: Opaque TripCase application reference carried verbatim.
            checklist_version: Adoption number to read; omit for the current version.

        Returns:
            The checklist with its ordered requirement lines and state; each line carries
            rule_version, line_no, requirement_code, obligation and coverage_required_through.
            Use those triples when registering or reviewing evidence.
        """
        try:
            _require_text(application_reference, "application_reference")
            checklist = self._get_checklist(application_reference, checklist_version)
            return {
                "success": True,
                "checklist": self._checklist_dict(checklist, include_lines=True),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_requirement_checklists(
        self,
        application_reference: Optional[str] = None,
        state: Optional[Literal["current", "superseded"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List adopted checklist versions, newest first, optionally filtered.

        Args:
            application_reference: Restrict to one carried TripCase application reference.
            state: Restrict to current or superseded versions.
            limit: Maximum rows to return, 1 to 200; defaults to 50.
            offset: Rows to skip before returning, for paging; defaults to 0.

        Returns:
            Checklist summaries without lines, plus total, limit and offset; read a row with
            get_requirement_checklist and its checklist_version to obtain the requirement lines.
        """
        try:
            if application_reference is not None:
                _require_text(application_reference, "application_reference")
            if state is not None and state not in ("current", "superseded"):
                raise _Refusal("invalid_argument", "state must be current or superseded.")
            _require_int(limit, "limit", minimum=1)
            if limit > 200:
                raise _Refusal("invalid_argument", "limit must be at most 200.")
            _require_int(offset, "offset", minimum=0)
            rows = [
                checklist
                for checklist in self.config.checklists.values()
                if (application_reference is None or checklist.application_reference == application_reference)
                and (state is None or checklist.state == state)
            ]
            rows.sort(key=lambda checklist: (checklist.application_reference, -checklist.checklist_version))
            page = rows[offset: offset + limit]
            return {
                "success": True,
                "checklists": [self._checklist_dict(checklist) for checklist in page],
                "total": len(rows),
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    # --- evidence intake --------------------------------------------------

    def _register_coverage(
        self,
        record: EvidenceRecord,
        triples: List[Dict[str, object]],
        at: str,
    ) -> None:
        for triple in triples:
            coverage_key = (
                record.evidence_reference + "|" + str(triple["rule_version"]) + "|"
                + str(triple["line_no"]) + "|" + str(triple["requirement_code"])
            )
            existing = self.config.coverage_lines.get(coverage_key)
            if existing is not None:
                existing.review_outcome = "pending"
                existing.review_reason_code = None
                existing.review_note = None
                existing.reviewed_at = None
                existing.state = "active"
                existing.application_reference = record.application_reference
                continue
            self.config.coverage_lines[coverage_key] = EvidenceCoverageLine(
                coverage_key=coverage_key,
                evidence_reference=record.evidence_reference,
                application_reference=record.application_reference,
                rule_version=str(triple["rule_version"]),
                line_no=int(triple["line_no"]),
                requirement_code=str(triple["requirement_code"]),
                review_outcome="pending",
                state="active",
                added_at=at,
            )

    def _make_file(
        self,
        evidence_reference: str,
        application_reference: str,
        file_name: str,
        content_type: str,
        size_bytes: int,
        page_count: int,
        checksum_value: str,
        supersedes_file_id: Optional[str],
        replacement_reason_code: Optional[str],
    ) -> EvidenceFile:
        file_id = self._next_file_id()
        evidence_file = EvidenceFile(
            file_id=file_id,
            evidence_reference=evidence_reference,
            application_reference=application_reference,
            file_name=file_name,
            content_type=content_type,
            size_bytes=size_bytes,
            page_count=page_count,
            checksum_value=checksum_value,
            status="current",
            supersedes_file_id=supersedes_file_id,
            replacement_reason_code=replacement_reason_code,
            uploaded_at=self._now(),
        )
        self.config.evidence_files[file_id] = evidence_file
        return evidence_file

    def _require_draft(self, evidence_reference: str) -> EvidenceRecord:
        record = self._require_record(evidence_reference)
        if record.status != "draft":
            raise _Refusal(
                "not_a_draft",
                "Evidence " + evidence_reference + " is " + record.status
                + ", not draft; only a staged draft can be changed or abandoned.",
            )
        return record

    def _require_record(self, evidence_reference: str) -> EvidenceRecord:
        _require_text(evidence_reference, "evidence_reference")
        record = self.config.evidence_records.get(evidence_reference)
        if record is None:
            raise _Refusal(
                "evidence_not_found",
                "No evidence record " + repr(evidence_reference)
                + " is held; use an evidence_reference returned by register_evidence.",
            )
        return record

    def _check_duplicate_digest(
        self, application_reference: str, checksum_value: str, acknowledged
    ) -> Optional[str]:
        holder = self._digest_holder(application_reference, checksum_value)
        if holder is None:
            return None
        if not acknowledged:
            raise _Refusal(
                "duplicate_checksum",
                "SHA-256 " + checksum_value + " is already on file for application reference "
                + repr(application_reference) + " as evidence " + holder
                + "; pass acknowledge_duplicate true only for a deliberate duplicate.",
            )
        return holder

    @tool
    def register_evidence(
        self,
        application_reference: str,
        document_type_code: DocumentTypeCode,
        document_label: str,
        holder_name: str,
        received_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        file_name: str,
        content_type: ContentType,
        size_bytes: int,
        page_count: int,
        checksum_value: str,
        requirement_lines: List[Dict[str, Union[str, int]]],
        document_number: Optional[str] = None,
        issuing_authority: Optional[str] = None,
        document_expiry_date: Optional[str] = None,
        notes: Optional[str] = None,
        acknowledge_duplicate: bool = False,
    ) -> dict:
        """Register one uploaded record against the current checklist as a staged draft.

        The record is a draft and does not count as evidence until it is filed. Every
        offered requirement line must belong to the current adopted checklist version.

        Args:
            application_reference: Carried TripCase application reference with an adopted checklist.
            document_type_code: Local document type catalogue entry for the upload.
            document_label: Document label as printed on the upload.
            holder_name: Holder name as printed on the document.
            received_at: ISO-8601 date-time the office received the upload; not later than the clock.
            file_name: Uploaded file name.
            content_type: application/pdf, image/jpeg, image/png or image/tiff.
            size_bytes: Uploaded size in bytes.
            page_count: Page count of the scan.
            checksum_value: SHA-256 of the uploaded bytes, 64 lowercase hex characters.
            requirement_lines: Lines offered against, each with rule_version, line_no and
                requirement_code copied from the current checklist.
            document_number: Document number as printed, or null.
            issuing_authority: Issuing authority as printed, or null.
            document_expiry_date: Expiry date as printed, YYYY-MM-DD, or null when none.
            notes: Clerk notes, or null.
            acknowledge_duplicate: Set true to accept a digest already on file for this case
                as a deliberate duplicate; defaults to false.

        Returns:
            The draft evidence record with its evidence_reference, status, file version and
            pending coverage lines; file or discard it next.
        """
        try:
            self._validate_record_fields(
                application_reference,
                document_type_code,
                document_label,
                holder_name,
                received_at,
                document_expiry_date,
                document_number,
                issuing_authority,
            )
            _require_bool(acknowledge_duplicate, "acknowledge_duplicate")
            if notes is not None:
                _optional_text(notes, "notes")
            self._validate_file_inputs(
                file_name, content_type, size_bytes, page_count, checksum_value
            )
            checklist = self._get_checklist(application_reference, None)
            triples = self._parse_triples(
                requirement_lines, checklist, "requirement_lines"
            )
            duplicate_of = self._check_duplicate_digest(
                application_reference, checksum_value, acknowledge_duplicate
            )
            now = self._now()
            evidence_reference = self._next_evidence_reference()
            record = EvidenceRecord(
                evidence_reference=evidence_reference,
                application_reference=application_reference,
                document_type_code=document_type_code,
                document_label=document_label,
                holder_name=holder_name,
                document_number=document_number,
                issuing_authority=issuing_authority,
                received_at=received_at,
                document_expiry_date=document_expiry_date,
                status="draft",
                duplicate_of_evidence_reference=duplicate_of,
                notes=notes,
                created_at=now,
                updated_at=now,
            )
            self._register_coverage(record, triples, now)
            evidence_file = self._make_file(
                evidence_reference,
                application_reference,
                file_name,
                content_type,
                size_bytes,
                page_count,
                checksum_value,
                None,
                None,
            )
            record.current_file_id = evidence_file.file_id
            self.config.evidence_records[evidence_reference] = record
            self._log_event(
                "evidence_registered",
                application_reference=application_reference,
                evidence_reference=evidence_reference,
                field_name="status",
                previous_value=None,
                new_value="draft",
                note="file " + evidence_file.file_id + " with "
                + str(len(triples)) + " offered requirement lines",
            )
            return {
                "success": True,
                "evidence": self._evidence_dict(record, include_detail=True),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def update_evidence_draft(
        self,
        evidence_reference: str,
        document_type_code: Optional[DocumentTypeCode] = None,
        document_label: Optional[str] = None,
        holder_name: Optional[str] = None,
        received_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        document_number: Optional[str] = None,
        issuing_authority: Optional[str] = None,
        document_expiry_date: Optional[str] = None,
        notes: Optional[str] = None,
        requirement_lines: Optional[List[Dict[str, Union[str, int]]]] = None,
    ) -> dict:
        """Correct a staged draft before it is filed; only draft records can change.

        Omitted arguments keep their staged values. Offered requirement lines replace the
        draft's line set and must belong to the current checklist version.

        Args:
            evidence_reference: Draft evidence reference returned by register_evidence.
            document_type_code: Replacement local document type, or omit to keep.
            document_label: Replacement printed label, or omit to keep.
            holder_name: Replacement holder name as printed, or omit to keep.
            received_at: Replacement ISO-8601 receipt instant, not later than the clock.
            document_number: Replacement document number, or omit to keep.
            issuing_authority: Replacement issuing authority, or omit to keep.
            document_expiry_date: Replacement expiry date YYYY-MM-DD, or omit to keep.
            notes: Replacement clerk notes, or omit to keep.
            requirement_lines: Replacement offered lines, each with rule_version, line_no and
                requirement_code from the current checklist; omit to keep the staged set.

        Returns:
            The updated draft with its evidence_reference, status, current file version and
            coverage lines, each carrying its review outcome.
        """
        try:
            record = self._require_draft(evidence_reference)
            checklist = self._get_checklist(record.application_reference, None)
            new_type = record.document_type_code if document_type_code is None else document_type_code
            new_label = record.document_label if document_label is None else document_label
            new_holder = record.holder_name if holder_name is None else holder_name
            new_received = record.received_at if received_at is None else received_at
            new_number = record.document_number if document_number is None else document_number
            new_authority = (
                record.issuing_authority if issuing_authority is None else issuing_authority
            )
            new_notes = record.notes if notes is None else notes
            new_expiry = (
                record.document_expiry_date if document_expiry_date is None else document_expiry_date
            )
            self._validate_record_fields(
                record.application_reference,
                new_type,
                new_label,
                new_holder,
                new_received,
                new_expiry,
                new_number,
                new_authority,
            )
            triples = None
            if requirement_lines is not None:
                triples = self._parse_triples(
                    requirement_lines, checklist, "requirement_lines"
                )
            now = self._now()
            changes = []
            for field, old, new in (
                ("document_type_code", record.document_type_code, new_type),
                ("document_label", record.document_label, new_label),
                ("holder_name", record.holder_name, new_holder),
                ("received_at", record.received_at, new_received),
                ("document_expiry_date", record.document_expiry_date, new_expiry),
                ("document_number", record.document_number, new_number),
                ("issuing_authority", record.issuing_authority, new_authority),
                ("notes", record.notes, new_notes),
            ):
                if old != new:
                    changes.append((field, old, new))
            if not changes and triples is None:
                raise _Refusal(
                    "no_change",
                    "No staged field changed for draft " + evidence_reference
                    + "; pass at least one replacement value or requirement_lines.",
                )
            for field, old, new in changes:
                setattr(record, field, new)
            record.updated_at = now
            if triples is not None:
                kept = []
                for coverage in self._active_coverage_for(evidence_reference):
                    identity = (coverage.rule_version, coverage.line_no, coverage.requirement_code)
                    if any(
                        identity
                        == (str(t["rule_version"]), int(t["line_no"]), str(t["requirement_code"]))
                        for t in triples
                    ):
                        kept.append(identity)
                for coverage in self._coverage_for(evidence_reference):
                    identity = (coverage.rule_version, coverage.line_no, coverage.requirement_code)
                    if identity not in kept:
                        del self.config.coverage_lines[coverage.coverage_key]
                self._register_coverage(record, triples, now)
                self._log_event(
                    "draft_updated",
                    application_reference=record.application_reference,
                    evidence_reference=evidence_reference,
                    field_name="requirement_lines",
                    previous_value=None,
                    new_value=str(len(triples)) + " lines",
                    note="staged coverage lines replaced",
                )
            for field, old, new in changes:
                self._log_event(
                    "draft_updated",
                    application_reference=record.application_reference,
                    evidence_reference=evidence_reference,
                    field_name=field,
                    previous_value=old,
                    new_value=new,
                )
            return {
                "success": True,
                "evidence": self._evidence_dict(record, include_detail=True),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def discard_evidence_draft(
        self,
        evidence_reference: str,
        reason_code: VoidReasonCode,
        note: Optional[str] = None,
    ) -> dict:
        """Abandon a staged draft so it never becomes evidence; only drafts can be discarded.

        The reference is retired as voided and stays resolvable, its coverage lines are
        withdrawn, and it never appears as contributing evidence in the status read.

        Args:
            evidence_reference: Draft evidence reference returned by register_evidence.
            reason_code: Void reason code, for example ILLEGIBLE_SCAN or FILED_IN_ERROR.
            note: Optional free-text note explaining the discard.

        Returns:
            The retired record with status voided, void_reason_code and voided_at; read it
            later with get_evidence using the same evidence_reference.
        """
        try:
            record = self._require_draft(evidence_reference)
            if reason_code not in VOID_REASON_CODES:
                raise _Refusal(
                    "invalid_reason_code",
                    "reason_code must be one of " + ", ".join(VOID_REASON_CODES) + ".",
                )
            if note is not None:
                _optional_text(note, "note")
            now = self._now()
            record.status = "voided"
            record.void_reason_code = reason_code
            record.void_note = note
            record.voided_at = now
            record.updated_at = now
            for coverage in self._coverage_for(evidence_reference):
                coverage.state = "withdrawn_by_correction"
            for evidence_file in self._files_for(evidence_reference):
                if evidence_file.status == "current":
                    evidence_file.status = "voided"
            self._log_event(
                "draft_discarded",
                application_reference=record.application_reference,
                evidence_reference=evidence_reference,
                field_name="status",
                previous_value="draft",
                new_value="voided",
                reason_code=reason_code,
                note=note,
            )
            return {
                "success": True,
                "evidence": self._evidence_dict(record, include_detail=True),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def file_evidence(self, evidence_reference: str) -> dict:
        """File a staged draft so it becomes readable evidence and its lines await review.

        Filing is receipt, not acceptance: the per-line status read moves the covered lines
        from missing to pending_review until the clerk records a judgement.

        Args:
            evidence_reference: Draft evidence reference returned by register_evidence.

        Returns:
            The filed record with status filed and filed_at, plus its coverage lines still
            pending; record the judgement next with record_evidence_review.
        """
        try:
            record = self._require_draft(evidence_reference)
            active = self._active_coverage_for(evidence_reference)
            if not active:
                raise _Refusal(
                    "no_coverage_lines",
                    "Evidence " + evidence_reference
                    + " offers no requirement lines; add them with update_evidence_draft before filing.",
                )
            current_file = self.config.evidence_files.get(record.current_file_id or "")
            if current_file is None or current_file.status != "current":
                raise _Refusal(
                    "no_current_file",
                    "Evidence " + evidence_reference
                    + " has no current file version; replace the scan before filing.",
                )
            now = self._now()
            record.status = "filed"
            record.filed_at = now
            record.updated_at = now
            self._log_event(
                "evidence_filed",
                application_reference=record.application_reference,
                evidence_reference=evidence_reference,
                field_name="status",
                previous_value="draft",
                new_value="filed",
                note="file " + current_file.file_id + " committed",
            )
            return {
                "success": True,
                "evidence": self._evidence_dict(record, include_detail=True),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    # --- review and correction --------------------------------------------

    def _coverage_target(
        self, record: EvidenceRecord, rule_version: str, line_no: int, requirement_code: str
    ) -> EvidenceCoverageLine:
        _require_text(rule_version, "rule_version")
        _require_int(line_no, "line_no", minimum=0)
        _require_text(requirement_code, "requirement_code")
        for coverage in self._coverage_for(record.evidence_reference):
            if (
                coverage.rule_version == rule_version
                and coverage.line_no == line_no
                and coverage.requirement_code == requirement_code
                and coverage.state == "active"
            ):
                return coverage
        raise _Refusal(
            "requirement_line_not_covered",
            "Evidence " + record.evidence_reference
            + " does not cover requirement line rule_version " + repr(rule_version)
            + ", line_no " + str(line_no) + ", requirement_code " + repr(requirement_code)
            + "; read the record with get_evidence to see its active coverage lines.",
        )

    def _current_file_of(self, record: EvidenceRecord) -> EvidenceFile:
        evidence_file = self.config.evidence_files.get(record.current_file_id or "")
        if evidence_file is None or evidence_file.status != "current":
            raise _Refusal(
                "no_current_file",
                "Evidence " + record.evidence_reference
                + " has no current file version; attach a current scan with replace_evidence_file first.",
            )
        return evidence_file

    @tool
    def record_evidence_review(
        self,
        evidence_reference: str,
        rule_version: str,
        line_no: int,
        requirement_code: str,
        outcome: Literal["accepted", "rejected"],
        reason_code: Optional[ReviewReasonCode] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record the clerk's judgement on one named requirement line of a filed record.

        This is the only way a requirement line becomes satisfied or rejected. A rejection
        needs a reason code; the record must be filed and its file version current.

        Args:
            evidence_reference: Filed evidence reference returned by file_evidence.
            rule_version: Rule version of the requirement line being judged.
            line_no: Line number of the requirement line being judged.
            requirement_code: Requirement code of the requirement line being judged.
            outcome: accepted or rejected.
            reason_code: Rejection reason code; required when outcome is rejected.
            note: Optional free-text note explaining the judgement.

        Returns:
            The reviewed record with its coverage lines and review outcomes, plus the line
            just judged; re-read get_evidence_status to see the derived per-line statuses.
        """
        try:
            record = self._require_record(evidence_reference)
            if record.status not in ("filed", "rejected"):
                raise _Refusal(
                    "not_reviewable",
                    "Evidence " + evidence_reference + " is " + record.status
                    + "; only filed evidence can be reviewed line by line.",
                )
            if outcome not in ("accepted", "rejected"):
                raise _Refusal("invalid_argument", "outcome must be accepted or rejected.")
            if outcome == "rejected":
                if reason_code is None or reason_code not in REVIEW_REASON_CODES:
                    raise _Refusal(
                        "reason_code_required",
                        "A rejection needs reason_code, one of "
                        + ", ".join(REVIEW_REASON_CODES) + ".",
                    )
            elif reason_code is not None and reason_code not in REVIEW_REASON_CODES:
                raise _Refusal(
                    "invalid_reason_code",
                    "reason_code must be one of " + ", ".join(REVIEW_REASON_CODES) + ".",
                )
            if note is not None:
                _optional_text(note, "note")
            coverage = self._coverage_target(
                record, rule_version, line_no, requirement_code
            )
            self._current_file_of(record)
            now = self._now()
            previous = coverage.review_outcome
            coverage.review_outcome = outcome
            coverage.review_reason_code = reason_code
            coverage.review_note = note
            coverage.reviewed_at = now
            record.updated_at = now
            self._refresh_record_status(record)
            self._log_event(
                "coverage_reviewed",
                application_reference=record.application_reference,
                evidence_reference=evidence_reference,
                field_name="requirement " + rule_version + " line " + str(line_no)
                + " " + requirement_code,
                previous_value=previous,
                new_value=outcome,
                reason_code=reason_code,
                note=note,
            )
            return {
                "success": True,
                "evidence": self._evidence_dict(record, include_detail=True),
                "reviewed_line": self._coverage_dict(coverage),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def correct_evidence(
        self,
        evidence_reference: str,
        reason: str,
        document_type_code: Optional[DocumentTypeCode] = None,
        document_label: Optional[str] = None,
        holder_name: Optional[str] = None,
        document_number: Optional[str] = None,
        issuing_authority: Optional[str] = None,
        received_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        document_expiry_date: Optional[str] = None,
        notes: Optional[str] = None,
        application_reference: Optional[str] = None,
        requirement_lines: Optional[List[Dict[str, Union[str, int]]]] = None,
    ) -> dict:
        """Correct a filed record's recorded values or its covered requirement lines.

        The repair is audited: prior values stay on the evidence event trail. Re-keying a
        record onto a different application reference or different requirement lines resets
        the affected coverage to pending, so nothing becomes satisfied without a fresh review.

        Args:
            evidence_reference: Filed evidence reference to repair.
            reason: Mandatory explanation of the correction.
            document_type_code: Replacement local document type, or omit to keep.
            document_label: Replacement printed label, or omit to keep.
            holder_name: Replacement holder name as printed, or omit to keep.
            document_number: Replacement document number, or omit to keep.
            issuing_authority: Replacement issuing authority, or omit to keep.
            received_at: Replacement ISO-8601 receipt instant, not later than the clock.
            document_expiry_date: Replacement expiry date YYYY-MM-DD, or omit to keep.
            notes: Replacement clerk notes, or omit to keep.
            application_reference: Replacement carried reference when the record was misfiled;
                supply requirement_lines of that case's current checklist in the same call.
            requirement_lines: Replacement covered lines, each with rule_version, line_no and
                requirement_code from the current checklist of the record's case.

        Returns:
            The corrected record with its coverage lines; coverage moved to new lines or a new
            case reads pending until record_evidence_review records a fresh judgement.
        """
        try:
            record = self._require_record(evidence_reference)
            if record.status in ("draft", "voided"):
                raise _Refusal(
                    "not_correctable",
                    "Evidence " + evidence_reference + " is " + record.status
                    + "; " + ("use update_evidence_draft for a draft." if record.status == "draft"
                              else "a voided record stays retired."),
                )
            _require_text(reason, "reason")
            target_reference = (
                record.application_reference
                if application_reference is None
                else _require_text(application_reference, "application_reference")
            )
            checklist = self._get_checklist(target_reference, None)
            moved_case = target_reference != record.application_reference
            new_type = record.document_type_code if document_type_code is None else document_type_code
            new_label = record.document_label if document_label is None else document_label
            new_holder = record.holder_name if holder_name is None else holder_name
            new_number = record.document_number if document_number is None else document_number
            new_authority = record.issuing_authority if issuing_authority is None else issuing_authority
            new_received = record.received_at if received_at is None else received_at
            new_expiry = record.document_expiry_date if document_expiry_date is None else document_expiry_date
            self._validate_record_fields(
                target_reference,
                new_type,
                new_label,
                new_holder,
                new_received,
                new_expiry,
                new_number,
                new_authority,
            )
            if moved_case and requirement_lines is None:
                raise _Refusal(
                    "requirement_lines_required",
                    "Re-keying evidence " + evidence_reference + " onto application reference "
                    + repr(target_reference)
                    + " requires requirement_lines naming lines of that case's current checklist.",
                )
            triples = None
            if requirement_lines is not None:
                triples = self._parse_triples(
                    requirement_lines, checklist, "requirement_lines"
                )
            elif moved_case:
                triples = []
            now = self._now()
            changes = []
            for field, old, new in (
                ("application_reference", record.application_reference, target_reference),
                ("document_type_code", record.document_type_code, new_type),
                ("document_label", record.document_label, new_label),
                ("holder_name", record.holder_name, new_holder),
                ("document_number", record.document_number, new_number),
                ("issuing_authority", record.issuing_authority, new_authority),
                ("received_at", record.received_at, new_received),
                ("document_expiry_date", record.document_expiry_date, new_expiry),
                ("notes", record.notes, notes),
            ):
                if old != new:
                    changes.append((field, old, new))
            if not changes and triples is None:
                raise _Refusal(
                    "no_change",
                    "No recorded field changed for evidence " + evidence_reference
                    + "; pass at least one replacement value or requirement_lines.",
                )
            for field, old, new in changes:
                setattr(record, field, new)
            record.updated_at = now
            if moved_case:
                for evidence_file in self._files_for(evidence_reference):
                    evidence_file.application_reference = target_reference
            if triples is not None:
                keep = []
                for triple in triples:
                    keep.append(
                        (str(triple["rule_version"]), int(triple["line_no"]),
                         str(triple["requirement_code"]))
                    )
                for coverage in self._coverage_for(evidence_reference):
                    identity = (coverage.rule_version, coverage.line_no, coverage.requirement_code)
                    if identity in keep:
                        continue
                    coverage.state = "withdrawn_by_correction"
                    coverage.review_outcome = "pending"
                    coverage.reviewed_at = now
                for coverage in self._active_coverage_for(evidence_reference):
                    coverage.review_outcome = "pending"
                    coverage.review_reason_code = None
                    coverage.review_note = None
                    coverage.reviewed_at = None
                    coverage.application_reference = target_reference
                self._register_coverage(record, triples, now)
                for coverage in self._active_coverage_for(evidence_reference):
                    coverage.application_reference = target_reference
                    coverage.review_outcome = "pending"
                    coverage.review_reason_code = None
                    coverage.review_note = None
                    coverage.reviewed_at = None
                self._log_event(
                    "evidence_corrected",
                    application_reference=target_reference,
                    evidence_reference=evidence_reference,
                    field_name="requirement_lines",
                    previous_value=None,
                    new_value=str(len(triples)) + " lines",
                    reason_code=None,
                    note=reason,
                )
            for field, old, new in changes:
                self._log_event(
                    "evidence_corrected",
                    application_reference=target_reference,
                    evidence_reference=evidence_reference,
                    field_name=field,
                    previous_value=old,
                    new_value=new,
                    note=reason,
                )
            self._refresh_record_status(record)
            return {
                "success": True,
                "evidence": self._evidence_dict(record, include_detail=True),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def replace_evidence_file(
        self,
        evidence_reference: str,
        file_name: str,
        content_type: ContentType,
        size_bytes: int,
        page_count: int,
        checksum_value: str,
        replacement_reason: str,
        acknowledge_duplicate: bool = False,
    ) -> dict:
        """Attach a clearer or corrected scan as a new file version of the same record.

        The earlier version is superseded and stays readable with its digest; the record,
        its evidence reference and its coverage lines are unchanged.

        Args:
            evidence_reference: Evidence reference whose scan is being replaced.
            file_name: Replacement file name.
            content_type: application/pdf, image/jpeg, image/png or image/tiff.
            size_bytes: Replacement size in bytes.
            page_count: Replacement page count.
            checksum_value: SHA-256 of the replacement bytes, 64 lowercase hex characters.
            replacement_reason: Mandatory explanation of the replacement.
            acknowledge_duplicate: Set true to accept a digest already on file for this case;
                defaults to false.

        Returns:
            The record with its new current_file_id plus every file version, showing the
            superseded earlier digest; verify a digest with verify_evidence_checksum.
        """
        try:
            record = self._require_record(evidence_reference)
            if record.status in ("voided", "superseded"):
                raise _Refusal(
                    "not_replaceable",
                    "Evidence " + evidence_reference + " is " + record.status
                    + " and stays retired; register a fresh record instead.",
                )
            _require_text(replacement_reason, "replacement_reason")
            _require_bool(acknowledge_duplicate, "acknowledge_duplicate")
            self._validate_file_inputs(
                file_name, content_type, size_bytes, page_count, checksum_value
            )
            previous = self._current_file_of(record)
            self._check_duplicate_digest(
                record.application_reference, checksum_value, acknowledge_duplicate
            )
            now = self._now()
            previous.status = "superseded"
            evidence_file = self._make_file(
                evidence_reference,
                record.application_reference,
                file_name,
                content_type,
                size_bytes,
                page_count,
                checksum_value,
                previous.file_id,
                None,
            )
            record.current_file_id = evidence_file.file_id
            record.updated_at = now
            self._log_event(
                "file_replaced",
                application_reference=record.application_reference,
                evidence_reference=evidence_reference,
                field_name="current_file_id",
                previous_value=previous.file_id,
                new_value=evidence_file.file_id,
                note=replacement_reason,
            )
            return {
                "success": True,
                "evidence": self._evidence_dict(record, include_detail=True),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def verify_evidence_checksum(
        self,
        evidence_reference: str,
        checksum_value: str,
        file_id: Optional[str] = None,
    ) -> dict:
        """Compare a presented SHA-256 against a stored file version's recorded digest.

        A mismatch is reported only; the stored digest is never overwritten.

        Args:
            evidence_reference: Evidence reference whose file version is being checked.
            checksum_value: Presented SHA-256, 64 lowercase hex characters.
            file_id: File version to compare; omit for the record's current file version.

        Returns:
            match true or false with the stored checksum_value, the file status and the
            algorithm; a mismatch leaves the record unchanged.
        """
        try:
            record = self._require_record(evidence_reference)
            if not isinstance(checksum_value, str) or not SHA256_RE.match(checksum_value):
                raise _Refusal(
                    "invalid_checksum",
                    "checksum_value must be exactly 64 lowercase hexadecimal characters.",
                )
            if file_id is None:
                target = record.current_file_id
            else:
                _require_text(file_id, "file_id")
                target = file_id
            evidence_file = self.config.evidence_files.get(target or "")
            if evidence_file is None or evidence_file.evidence_reference != evidence_reference:
                raise _Refusal(
                    "file_not_found",
                    "No file version " + repr(target) + " is held for evidence "
                    + evidence_reference + "; read the record with get_evidence for its file versions.",
                )
            return {
                "success": True,
                "evidence_reference": evidence_reference,
                "file_id": evidence_file.file_id,
                "checksum_algorithm": evidence_file.checksum_algorithm,
                "stored_checksum_value": evidence_file.checksum_value,
                "presented_checksum_value": checksum_value,
                "file_status": evidence_file.status,
                "match": evidence_file.checksum_value == checksum_value,
                "uploaded_at": evidence_file.uploaded_at,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    # --- supersede, void and status ---------------------------------------

    def _effective_coverage_through(
        self, checklist: RequirementChecklist, line: RequirementChecklistLine
    ) -> str:
        if line.coverage_required_through:
            return line.coverage_required_through
        return checklist.intended_return_date

    def _derive_line_status(
        self, checklist: RequirementChecklist, line: RequirementChecklistLine
    ) -> dict:
        through = self._effective_coverage_through(checklist, line)
        candidates = []
        for coverage in self.config.coverage_lines.values():
            if coverage.state != "active":
                continue
            if coverage.application_reference != checklist.application_reference:
                continue
            if (
                coverage.rule_version != line.rule_version
                or coverage.line_no != line.line_no
                or coverage.requirement_code != line.requirement_code
            ):
                continue
            record = self.config.evidence_records.get(coverage.evidence_reference)
            if record is None or record.status not in ("filed", "rejected"):
                continue
            if record.application_reference != checklist.application_reference:
                continue
            evidence_file = self.config.evidence_files.get(record.current_file_id or "")
            if evidence_file is None or evidence_file.status != "current":
                continue
            candidates.append((coverage, record, evidence_file))
        candidates.sort(key=lambda item: item[1].evidence_reference)

        def still_valid(record: EvidenceRecord) -> bool:
            if record.document_expiry_date is None:
                return True
            return record.document_expiry_date >= through

        accepted = [item for item in candidates if item[0].review_outcome == "accepted"]
        accepted_valid = [item for item in accepted if still_valid(item[1])]
        pending = [item for item in candidates if item[0].review_outcome == "pending"]
        if accepted_valid:
            status = "satisfied"
        elif accepted:
            status = "expired"
        elif pending:
            status = "pending_review"
        elif candidates:
            status = "rejected"
        else:
            status = "missing"

        contributing = []
        for coverage, record, evidence_file in candidates:
            contributing.append(
                {
                    "evidence_reference": record.evidence_reference,
                    "evidence_status": record.status,
                    "document_type_code": record.document_type_code,
                    "document_expiry_date": record.document_expiry_date,
                    "review_outcome": coverage.review_outcome,
                    "review_reason_code": coverage.review_reason_code,
                    "reviewed_at": coverage.reviewed_at,
                    "current_file_id": evidence_file.file_id,
                    "checksum_algorithm": evidence_file.checksum_algorithm,
                    "checksum_value": evidence_file.checksum_value,
                    "file_status": evidence_file.status,
                }
            )
        return {
            "rule_version": line.rule_version,
            "line_no": line.line_no,
            "requirement_code": line.requirement_code,
            "label": line.label,
            "category": line.category,
            "obligation": line.obligation,
            "accepted_evidence_hint": line.accepted_evidence_hint,
            "coverage_required_through": line.coverage_required_through,
            "effective_coverage_required_through": through,
            "coverage_basis": (
                "coverage_required_through" if line.coverage_required_through
                else "intended_return_date"
            ),
            "status": status,
            "contributing_evidence": contributing,
        }

    @tool
    def supersede_evidence(
        self,
        evidence_reference: str,
        superseded_by_evidence_reference: str,
        reason_code: Optional[VoidReasonCode] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Retire a record in favour of its replacement so it stops counting as evidence.

        The retired record stays readable with its file digests, but its coverage lines are
        withdrawn, so any requirement line it alone satisfied reverts to missing.

        Args:
            evidence_reference: Evidence reference being retired.
            superseded_by_evidence_reference: Replacement evidence reference on the same case.
            reason_code: Optional reason code, for example SUPERSEDED_BY_RENEWED_DOCUMENT.
            note: Optional free-text note explaining the supersession.

        Returns:
            Both the retired record with status superseded and superseded_by_evidence_reference,
            and the replacement record with its supersedes_evidence_reference link.
        """
        try:
            record = self._require_record(evidence_reference)
            if record.status == "draft":
                raise _Refusal(
                    "not_supersedable",
                    "Evidence " + evidence_reference
                    + " is still a draft and never counted as evidence; abandon it with "
                    "discard_evidence_draft instead.",
                )
            if record.status in ("superseded", "voided"):
                raise _Refusal(
                    "already_terminal",
                    "Evidence " + evidence_reference + " is already " + record.status
                    + " and cannot be superseded again.",
                )
            replacement = self._require_record(superseded_by_evidence_reference)
            if replacement.evidence_reference == record.evidence_reference:
                raise _Refusal(
                    "invalid_replacement",
                    "An evidence record cannot supersede itself.",
                )
            if replacement.status in ("voided", "superseded"):
                raise _Refusal(
                    "invalid_replacement",
                    "Replacement evidence " + replacement.evidence_reference + " is "
                    + replacement.status + "; name a live evidence record on the same case.",
                )
            if replacement.application_reference != record.application_reference:
                raise _Refusal(
                    "case_mismatch",
                    "Replacement evidence " + replacement.evidence_reference
                    + " belongs to application reference "
                    + repr(replacement.application_reference) + ", not "
                    + repr(record.application_reference) + ".",
                )
            if reason_code is not None and reason_code not in VOID_REASON_CODES:
                raise _Refusal(
                    "invalid_reason_code",
                    "reason_code must be one of " + ", ".join(VOID_REASON_CODES) + ".",
                )
            if note is not None:
                _optional_text(note, "note")
            now = self._now()
            record.status = "superseded"
            record.superseded_by_evidence_reference = replacement.evidence_reference
            record.updated_at = now
            if replacement.supersedes_evidence_reference is None:
                replacement.supersedes_evidence_reference = record.evidence_reference
            for coverage in self._active_coverage_for(evidence_reference):
                coverage.state = "withdrawn_by_correction"
            for evidence_file in self._files_for(evidence_reference):
                if evidence_file.status == "current":
                    evidence_file.status = "superseded"
            self._log_event(
                "evidence_superseded",
                application_reference=record.application_reference,
                evidence_reference=evidence_reference,
                field_name="superseded_by_evidence_reference",
                previous_value=None,
                new_value=replacement.evidence_reference,
                reason_code=reason_code,
                note=note,
            )
            return {
                "success": True,
                "evidence": self._evidence_dict(record, include_detail=True),
                "replacement": self._evidence_dict(replacement, include_detail=True),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def void_evidence(
        self,
        evidence_reference: str,
        reason_code: VoidReasonCode,
        note: Optional[str] = None,
        replacement_evidence_reference: Optional[str] = None,
    ) -> dict:
        """Void a record that must never count as evidence, keeping it readable.

        Its coverage lines are withdrawn, so any requirement line it alone satisfied reverts
        to missing on the next status read.

        Args:
            evidence_reference: Evidence reference to void.
            reason_code: Void reason code, for example WRONG_APPLICATION or ILLEGIBLE_SCAN.
            note: Optional free-text note explaining the void.
            replacement_evidence_reference: Optional pointer to a corrected replacement record.

        Returns:
            The voided record with void_reason_code, void_note and voided_at plus its withdrawn
            coverage lines; its files remain resolvable by file_id.
        """
        try:
            record = self._require_record(evidence_reference)
            if record.status in ("superseded", "voided"):
                raise _Refusal(
                    "already_terminal",
                    "Evidence " + evidence_reference + " is already " + record.status
                    + " and cannot be voided again.",
                )
            if reason_code not in VOID_REASON_CODES:
                raise _Refusal(
                    "invalid_reason_code",
                    "reason_code must be one of " + ", ".join(VOID_REASON_CODES) + ".",
                )
            if note is not None:
                _optional_text(note, "note")
            replacement = None
            if replacement_evidence_reference is not None:
                replacement = self._require_record(replacement_evidence_reference)
                if replacement.evidence_reference == record.evidence_reference:
                    raise _Refusal(
                        "invalid_replacement",
                        "An evidence record cannot name itself as its replacement.",
                    )
                if replacement.status in ("voided", "superseded"):
                    raise _Refusal(
                        "invalid_replacement",
                        "Replacement evidence " + replacement.evidence_reference + " is "
                        + replacement.status + ".",
                    )
            now = self._now()
            previous_status = record.status
            record.status = "voided"
            record.void_reason_code = reason_code
            record.void_note = note
            record.voided_at = now
            record.updated_at = now
            if replacement is not None:
                record.superseded_by_evidence_reference = replacement.evidence_reference
                if replacement.supersedes_evidence_reference is None:
                    replacement.supersedes_evidence_reference = record.evidence_reference
            for coverage in self._active_coverage_for(evidence_reference):
                coverage.state = "withdrawn_by_correction"
            for evidence_file in self._files_for(evidence_reference):
                if evidence_file.status == "current":
                    evidence_file.status = "voided"
            self._log_event(
                "evidence_voided",
                application_reference=record.application_reference,
                evidence_reference=evidence_reference,
                field_name="status",
                previous_value=previous_status,
                new_value="voided",
                reason_code=reason_code,
                note=note,
            )
            return {
                "success": True,
                "evidence": self._evidence_dict(record, include_detail=True),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_evidence_status(
        self,
        application_reference: str,
        checklist_version: Optional[int] = None,
    ) -> dict:
        """Read the derived per-line evidence status for a case's current checklist version.

        This is the handoff read for TripCase and SubmissionDesk. Each line of the current
        checklist is re-derived at read time from filed evidence, reviews, file versions and
        expiry against the line's coverage-required date. No readiness verdict is returned.

        Args:
            application_reference: Carried TripCase application reference.
            checklist_version: Optional current adoption number; a superseded version cannot
                be read here, use get_requirement_checklist for earlier versions.

        Returns:
            The checklist summary, one entry per requirement line with its status, contributing
            evidence references and current file digests, plus satisfied, outstanding and
            rejected counts and the Europe/London as_of date.
        """
        try:
            checklist = self._get_checklist(application_reference, None)
            if checklist_version is not None:
                requested = self._get_checklist(application_reference, checklist_version)
                if requested.checklist_version != checklist.checklist_version:
                    raise _Refusal(
                        "checklist_version_not_current",
                        "Checklist version " + str(requested.checklist_version)
                        + " is superseded; the current version for application reference "
                        + repr(application_reference) + " is "
                        + str(checklist.checklist_version)
                        + ". Read earlier versions with get_requirement_checklist.",
                    )
            lines = [
                self._derive_line_status(checklist, line)
                for line in self._lines_for(
                    application_reference, checklist.checklist_version
                )
            ]
            counts = {
                "satisfied": 0,
                "pending_review": 0,
                "rejected": 0,
                "expired": 0,
                "missing": 0,
            }
            for line in lines:
                counts[line["status"]] += 1
            outstanding = len(lines) - counts["satisfied"]
            return {
                "success": True,
                "application_reference": checklist.application_reference,
                "checklist_version": checklist.checklist_version,
                "rule_set_code": checklist.rule_set_code,
                "rule_version": checklist.rule_version,
                "intended_departure_date": checklist.intended_departure_date,
                "intended_return_date": checklist.intended_return_date,
                "line_count": len(lines),
                "lines": lines,
                "status_counts": counts,
                "satisfied_count": counts["satisfied"],
                "outstanding_count": outstanding,
                "rejected_count": counts["rejected"],
                "missing_count": counts["missing"],
                "as_of": self._local_date_of(self._now()).isoformat(),
                "as_of_instant": self._now(),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_evidence(self, evidence_reference: str) -> dict:
        """Read one evidence record with its coverage lines and every file version.

        Args:
            evidence_reference: Evidence reference returned by register_evidence.

        Returns:
            The record with its printed values, lifecycle status, void or supersession links,
            each coverage line's review outcome and each file version with its SHA-256 digest
            and status, including superseded or voided versions.
        """
        try:
            record = self._require_record(evidence_reference)
            return {
                "success": True,
                "evidence": self._evidence_dict(record, include_detail=True),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_evidence(
        self,
        application_reference: Optional[str] = None,
        status: Optional[EvidenceStatus] = None,
        document_type_code: Optional[DocumentTypeCode] = None,
        holder_name: Optional[str] = None,
        rule_version: Optional[str] = None,
        line_no: Optional[int] = None,
        requirement_code: Optional[str] = None,
        received_from: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        received_to: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List evidence records filtered by case, status, type, holder, line or receipt window.

        Args:
            application_reference: Restrict to one carried TripCase application reference.
            status: Restrict to one lifecycle status such as draft, filed, rejected,
                superseded or voided.
            document_type_code: Restrict to one local document type catalogue entry.
            holder_name: Restrict to an exact holder name as printed.
            rule_version: With line_no and requirement_code, restrict to records covering that line.
            line_no: Line number of the requirement line to match.
            requirement_code: Requirement code of the requirement line to match.
            received_from: Earliest receipt instant, ISO-8601 with offset, inclusive.
            received_to: Latest receipt instant, ISO-8601 with offset, inclusive.
            limit: Maximum rows to return, 1 to 200; defaults to 50.
            offset: Rows to skip before returning, for paging; defaults to 0.

        Returns:
            Evidence summaries with evidence_reference, case, type, holder, status and receipt
            instant, plus total, limit and offset; read a row in full with get_evidence.
        """
        try:
            for value, name in (
                (application_reference, "application_reference"),
                (holder_name, "holder_name"),
                (rule_version, "rule_version"),
                (requirement_code, "requirement_code"),
            ):
                if value is not None:
                    _require_text(value, name)
            if status is not None and status not in EVIDENCE_STATUSES:
                raise _Refusal(
                    "invalid_argument", "status must be one of " + ", ".join(EVIDENCE_STATUSES) + "."
                )
            if document_type_code is not None and document_type_code not in DOCUMENT_TYPE_CODES:
                raise _Refusal(
                    "invalid_document_type",
                    "document_type_code must be one of " + ", ".join(DOCUMENT_TYPE_CODES) + ".",
                )
            if line_no is not None:
                _require_int(line_no, "line_no", minimum=0)
            window = []
            for value, name in ((received_from, "received_from"), (received_to, "received_to")):
                window.append(None if value is None else _parse_instant(value, name))
            if window[0] is not None and window[1] is not None and window[0] > window[1]:
                raise _Refusal(
                    "invalid_window",
                    "received_from must not be later than received_to.",
                )
            _require_int(limit, "limit", minimum=1)
            if limit > 200:
                raise _Refusal("invalid_argument", "limit must be at most 200.")
            _require_int(offset, "offset", minimum=0)
            line_filter = None
            if rule_version is not None or line_no is not None or requirement_code is not None:
                if rule_version is None or line_no is None or requirement_code is None:
                    raise _Refusal(
                        "invalid_argument",
                        "rule_version, line_no and requirement_code must be supplied together "
                        "to filter by requirement line.",
                    )
                line_filter = (rule_version, line_no, requirement_code)
            rows = []
            for record in self.config.evidence_records.values():
                if application_reference is not None and record.application_reference != application_reference:
                    continue
                if status is not None and record.status != status:
                    continue
                if document_type_code is not None and record.document_type_code != document_type_code:
                    continue
                if holder_name is not None and record.holder_name != holder_name:
                    continue
                if window[0] is not None and _parse_instant(record.received_at, "received_at") < window[0]:
                    continue
                if window[1] is not None and _parse_instant(record.received_at, "received_at") > window[1]:
                    continue
                if line_filter is not None:
                    if not any(
                        coverage.state == "active"
                        and (
                            coverage.rule_version,
                            coverage.line_no,
                            coverage.requirement_code,
                        )
                        == line_filter
                        for coverage in self._coverage_for(record.evidence_reference)
                    ):
                        continue
                rows.append(record)
            rows.sort(key=lambda record: record.evidence_reference)
            page = rows[offset: offset + limit]
            summaries = []
            for record in page:
                summary = self._evidence_dict(record)
                summary.pop("files", None)
                summary["coverage_line_count"] = len(self._active_coverage_for(record.evidence_reference))
                summaries.append(summary)
            return {
                "success": True,
                "evidence": summaries,
                "total": len(rows),
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_evidence_events(
        self,
        application_reference: Optional[str] = None,
        evidence_reference: Optional[str] = None,
        event_type: Optional[EventType] = None,
        occurred_from: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        occurred_to: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict:
        """Read the append-only audit trail of the evidence registry, oldest first.

        Args:
            application_reference: Restrict to one carried TripCase application reference.
            evidence_reference: Restrict to one evidence reference.
            event_type: Restrict to one event type such as evidence_corrected or file_replaced.
            occurred_from: Earliest event instant, ISO-8601 with offset, inclusive.
            occurred_to: Latest event instant, ISO-8601 with offset, inclusive.
            limit: Maximum events to return, 1 to 500; defaults to 100.
            offset: Events to skip before returning, for paging; defaults to 0.

        Returns:
            Audit events with event_id, event_type, occurred_at, field_name, previous_value,
            new_value and reason_code, plus total, limit and offset.
        """
        try:
            for value, name in (
                (application_reference, "application_reference"),
                (evidence_reference, "evidence_reference"),
            ):
                if value is not None:
                    _require_text(value, name)
            if event_type is not None and event_type not in EVENT_TYPES:
                raise _Refusal(
                    "invalid_argument", "event_type must be one of " + ", ".join(EVENT_TYPES) + "."
                )
            window = []
            for value, name in ((occurred_from, "occurred_from"), (occurred_to, "occurred_to")):
                window.append(None if value is None else _parse_instant(value, name))
            if window[0] is not None and window[1] is not None and window[0] > window[1]:
                raise _Refusal(
                    "invalid_window", "occurred_from must not be later than occurred_to."
                )
            _require_int(limit, "limit", minimum=1)
            if limit > 500:
                raise _Refusal("invalid_argument", "limit must be at most 500.")
            _require_int(offset, "offset", minimum=0)
            rows = []
            for event in self.config.events.values():
                if application_reference is not None and event.application_reference != application_reference:
                    continue
                if evidence_reference is not None and event.evidence_reference != evidence_reference:
                    continue
                if event_type is not None and event.event_type != event_type:
                    continue
                occurred = _parse_instant(event.occurred_at, "occurred_at")
                if window[0] is not None and occurred < window[0]:
                    continue
                if window[1] is not None and occurred > window[1]:
                    continue
                rows.append(event)
            rows.sort(key=lambda event: int(event.event_id.split("-")[-1]))
            page = rows[offset: offset + limit]
            return {
                "success": True,
                "events": [self._event_dict(event) for event in page],
                "total": len(rows),
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_reference_data(self) -> dict:
        """Read the local intake catalogues, formats and the office clock.

        Returns:
            The document type, review reason and void reason codes, evidence and requirement
            line status vocabularies, accepted content types, the SHA-256 checksum format, page
            limits and the clock as UTC instant with the Europe/London local rendering.
        """
        try:
            local = self._now_dt().astimezone(self._tz())
            return {
                "success": True,
                "current_time": self._now(),
                "local_date": local.date().isoformat(),
                "local_time": local.strftime("%H:%M"),
                "local_date_time": local.isoformat(),
                "office_time_zone": self.config.office_time_zone,
                "office_hours": self.config.office_hours_start + "-" + self.config.office_hours_end,
                "document_type_codes": DOCUMENT_TYPE_CODES,
                "review_reason_codes": REVIEW_REASON_CODES,
                "void_reason_codes": VOID_REASON_CODES,
                "evidence_statuses": EVIDENCE_STATUSES,
                "requirement_line_statuses": REQUIREMENT_LINE_STATUSES,
                "file_statuses": FILE_STATUSES,
                "content_types": CONTENT_TYPES,
                "checksum_algorithm": CHECKSUM_ALGORITHM,
                "checksum_format": "64 lowercase hexadecimal characters over the uploaded file bytes",
                "requirement_line_identity": ["rule_version", "line_no", "requirement_code"],
                "date_format": "YYYY-MM-DD",
                "date_time_format": "ISO-8601 with a UTC offset, for example 2026-07-20T15:00:00+01:00",
                "list_limits": {
                    "list_evidence": 200,
                    "list_evidence_events": 500,
                    "list_requirement_checklists": 200,
                },
            }
        except _Refusal as refusal:
            return refusal.envelope()



DATABASE_SCHEMA = [
    RequirementChecklistLine,
    RequirementChecklist,
    EvidenceFile,
    EvidenceCoverageLine,
    EvidenceRecord,
    EvidenceEvent,
    DocumentVaultState,
]

TOOL_CLASS = DocumentVault

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

PAGE_SIZE = 120
DESCRIPTOR_CAP = 2
OFFSET_LIST_CAP = 20
STATUS_ORDER: Dict[str, int] = {"draft": 0, "current": 1, "superseded": 2}
JsonScalar = Union[str, int, float, bool, None]
JsonValue = Union[JsonScalar, List["JsonValue"], Dict[str, "JsonValue"]]
JsonObject = Dict[str, JsonValue]


def _rev_num(value: str) -> int:
    match = re.fullmatch(r"r(\d+)", value or "")
    return int(match.group(1)) if match else -1


def _id_num(value: str) -> int:
    match = re.search(r"(\d+)$", value or "")
    return int(match.group(1)) if match else 0


def _page_of(line: int, page_size: int = PAGE_SIZE) -> int:
    return (line - 1) // page_size + 1


def _date_out(value: Optional[date]) -> Optional[str]:
    return value.isoformat() if isinstance(value, date) else (str(value) if value else None)


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> JsonObject:
        body: JsonObject = {"code": self.code, "message": self.message}
        if self.field is not None:
            body["field"] = self.field
        return {"error": body}


class ResearchRequest(BaseModel):
    request_id: str
    requester_name: str
    owner_office: str
    received_date: date
    due_date: date
    evaluation_date: date
    request_type: Literal["CITATION"]


class EditionObservation(BaseModel):
    observation_id: str
    corpus_id: str
    document_id: str
    edition_id: str
    revision_id: str
    edition_status: Literal["current", "superseded", "draft"]
    effective_from: date
    effective_to: Optional[date] = None
    line_count: int = Field(ge=1)
    page_count: int = Field(ge=1)
    page_size: int = Field(ge=1)
    observed_at: str
    corrects_observation_id: Optional[str] = Field(
        default=None,
        description=(
            "Earlier observation of the same edition and revision whose carried edition_status "
            "was wrong; the corrected row is appended beside it. Null for ordinary observations."
        ),
    )


class PinEntry(BaseModel):
    edition_id: str
    revision_id: str
    reason: str
    pinned_at: str


class SavedQuery(BaseModel):
    query_id: str
    request_id: str
    corpus_id: str
    document_id: str
    edition_id: str
    revision_id: str
    topic_code: Literal["RELOC-EMERG", "RELOC-TEMP", "RELOC-APPEAL"]
    query_text: str
    evaluation_date: date
    created_at: str
    pin_history: List[PinEntry] = Field(default_factory=list)


class MatchDescriptor(BaseModel):
    corpus_id: str
    edition_id: str
    revision_id: str
    document_id: str
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    page_number: int = Field(ge=1)
    page_start: int = Field(ge=1)
    page_end: int = Field(ge=1)
    scope: Literal["pinned", "comparison"]


class SearchPageRecord(BaseModel):
    page_id: str
    page_seq: int = Field(ge=1)
    query_id: str
    offset: int = Field(ge=0)
    next_offset: Optional[int] = None
    truncated: bool
    recorded_at: str
    record_status: Literal["active", "superseded"]
    descriptors: List[MatchDescriptor] = Field(default_factory=list)


class CoverageAudit(BaseModel):
    audit_id: str
    query_id: str
    edition_id: str
    revision_id: str
    observation_id: str
    pin_epoch: int = Field(ge=1)
    page_seq_through: int = Field(ge=0)
    coverage_status: Literal["complete", "partial", "gap"]
    reasons: List[str] = Field(default_factory=list)
    pages_traversed: int = Field(ge=0)
    pinned_match_count: int = Field(ge=0)
    comparison_match_count: int = Field(ge=0)
    next_offset: Optional[int] = None
    evaluation_date: date
    audited_at: str


class DiscoveryNote(BaseModel):
    note_id: str
    request_id: str
    query_id: str
    audit_id: str
    corpus_id: str
    edition_id: str
    revision_id: str
    document_id: str
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    page_start: int = Field(ge=1)
    page_end: int = Field(ge=1)
    topic_code: Literal["RELOC-EMERG", "RELOC-TEMP", "RELOC-APPEAL"]
    coverage_status: Literal["complete"] = "complete"
    comparison_note: str
    created_at: str


def _opening_requests() -> Dict[str, ResearchRequest]:
    return {
        "RQ-2026-0142": ResearchRequest(
            request_id="RQ-2026-0142",
            requester_name="Dana Ruiz",
            owner_office="Housing Stability Office",
            received_date=date(2026, 7, 20),
            due_date=date(2026, 7, 24),
            evaluation_date=date(2026, 7, 20),
            request_type="CITATION",
        )
    }


def _opening_observations() -> Dict[str, EditionObservation]:
    return {
        "EO-0001": EditionObservation(
            observation_id="EO-0001",
            corpus_id="TRH",
            document_id="TRH-HANDBOOK",
            edition_id="TRH-2026.1",
            revision_id="r7",
            edition_status="current",
            effective_from=date(2026, 2, 1),
            effective_to=None,
            line_count=1380,
            page_count=12,
            page_size=PAGE_SIZE,
            observed_at="2026-07-20T14:00:00Z",
        ),
        "EO-0002": EditionObservation(
            observation_id="EO-0002",
            corpus_id="TRH",
            document_id="TRH-HANDBOOK",
            edition_id="TRH-2024.2",
            revision_id="r4",
            edition_status="superseded",
            effective_from=date(2024, 7, 1),
            effective_to=date(2026, 1, 31),
            line_count=1260,
            page_count=11,
            page_size=PAGE_SIZE,
            observed_at="2026-07-20T14:00:00Z",
        ),
    }


class CorpusSearchState(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    requests: Dict[str, ResearchRequest] = Field(default_factory=_opening_requests)
    edition_observations: Dict[str, EditionObservation] = Field(default_factory=_opening_observations)
    queries: Dict[str, SavedQuery] = Field(default_factory=dict)
    search_pages: Dict[str, SearchPageRecord] = Field(default_factory=dict)
    coverage_audits: Dict[str, CoverageAudit] = Field(default_factory=dict)
    discovery_notes: Dict[str, DiscoveryNote] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    ResearchRequest,
    EditionObservation,
    PinEntry,
    SavedQuery,
    MatchDescriptor,
    SearchPageRecord,
    CoverageAudit,
    DiscoveryNote,
    CorpusSearchState,
]

AUTHORING_POLICY = {
    "seed": [
        "/requests",
        "/edition_observations",
        "/queries",
        "/search_pages",
        "/coverage_audits",
        "/discovery_notes",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/requests/*/request_id",
        "/requests/*/received_date",
        "/requests/*/evaluation_date",
        "/queries/*/query_id",
        "/edition_observations/*/observation_id",
        "/search_pages/*/page_id",
        "/coverage_audits/*/audit_id",
        "/discovery_notes/*/note_id",
    ],
    "collections": {
        "/requests": {"key": "request_id"},
        "/edition_observations": {"key": "observation_id"},
        "/queries": {"key": "query_id"},
        "/search_pages": {"key": "page_id"},
        "/coverage_audits": {"key": "audit_id"},
        "/discovery_notes": {"key": "note_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain links and immutable history for authored fixture edits."""
    del mode
    requests = after.get("requests") or {}
    observations = after.get("edition_observations") or {}
    queries = after.get("queries") or {}
    pages = after.get("search_pages") or {}
    audits = after.get("coverage_audits") or {}
    notes = after.get("discovery_notes") or {}

    for request_id, old_row in (before.get("requests") or {}).items():
        new_row = requests.get(request_id)
        if new_row is None:
            raise ValueError(f"request {request_id} may not be removed")
        for field in (
            "request_id",
            "requester_name",
            "owner_office",
            "received_date",
            "due_date",
            "evaluation_date",
            "request_type",
        ):
            if str(new_row.get(field)) != str(old_row.get(field)):
                raise ValueError(
                    f"request {request_id} field {field} is immutable; "
                    f"keep {old_row.get(field)!r}"
                )

    by_edition: Dict[str, List[Tuple[str, Dict[str, JsonValue]]]] = {}
    for observation_id, row in observations.items():
        by_edition.setdefault(str(row.get("edition_id")), []).append((observation_id, row))
    for edition_id, rows in by_edition.items():
        rows.sort(key=lambda item: _id_num(item[0]))
        highest_revision = -1
        highest_status = -1
        for observation_id, row in rows:
            revision = _rev_num(str(row.get("revision_id")))
            status = STATUS_ORDER.get(str(row.get("edition_status")), -1)
            correction = row.get("corrects_observation_id")
            if revision < highest_revision:
                raise ValueError(
                    f"observation {observation_id} for edition {edition_id} field revision_id "
                    f"regresses below the already observed revision; use r>={highest_revision}"
                )
            if correction:
                target = observations.get(str(correction))
                if target is None or str(target.get("edition_id")) != edition_id:
                    raise ValueError(
                        f"observation {observation_id} field corrects_observation_id must name an "
                        f"existing observation of edition {edition_id}"
                    )
                highest_status = status
            else:
                if status < highest_status:
                    raise ValueError(
                        f"observation {observation_id} for edition {edition_id} field edition_status "
                        "moves backward; use draft -> current -> superseded order only, or set "
                        "corrects_observation_id to correct the mis-carried row"
                    )
                highest_status = max(highest_status, status)
            highest_revision = max(highest_revision, revision)

    observation_pairs = {
        (str(row.get("edition_id")), str(row.get("revision_id"))) for row in observations.values()
    }
    for query_id, row in queries.items():
        if row.get("request_id") not in requests:
            raise ValueError(
                f"query {query_id} field request_id references missing request {row.get('request_id')!r}"
            )
        history = row.get("pin_history") or []
        if not history:
            raise ValueError(f"query {query_id} field pin_history must contain its initial pin")
        for entry in history:
            pair = (str(entry.get("edition_id")), str(entry.get("revision_id")))
            if pair not in observation_pairs:
                raise ValueError(
                    f"query {query_id} field pin_history references unobserved edition/revision {pair}"
                )
    for page_id, row in pages.items():
        if row.get("query_id") not in queries:
            raise ValueError(
                f"search page {page_id} field query_id references missing query {row.get('query_id')!r}"
            )
    for audit_id, row in audits.items():
        if row.get("query_id") not in queries:
            raise ValueError(
                f"audit {audit_id} field query_id references missing query {row.get('query_id')!r}"
            )
        if row.get("observation_id") not in observations:
            raise ValueError(
                f"audit {audit_id} field observation_id references missing observation "
                f"{row.get('observation_id')!r}"
            )
    for note_id, row in notes.items():
        if row.get("query_id") not in queries:
            raise ValueError(
                f"discovery note {note_id} field query_id references missing query {row.get('query_id')!r}"
            )
        if row.get("audit_id") not in audits:
            raise ValueError(
                f"discovery note {note_id} field audit_id references missing audit {row.get('audit_id')!r}"
            )


class CorpusSearch:
    """Research librarian workspace for request RQ-2026-0142."""

    def __init__(self, config: dict):
        self.config = CorpusSearchState(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> str:
        try:
            moment = datetime.fromisoformat(self.config.current_time)
        except (TypeError, ValueError):
            moment = datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _parse_date(self, value: object, field: str) -> date:
        if not isinstance(value, str):
            raise _Refusal("invalid_date", f"{field} must be an ISO 8601 date string", field)
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            raise _Refusal("invalid_date", f"{field} must be a valid ISO 8601 date", field)
        if parsed.isoformat() != value:
            raise _Refusal("invalid_date", f"{field} must use YYYY-MM-DD form exactly", field)
        return parsed

    def _request_out(self, request: ResearchRequest) -> JsonObject:
        return {
            "request_id": request.request_id,
            "requester_name": request.requester_name,
            "owner_office": request.owner_office,
            "received_date": request.received_date.isoformat(),
            "due_date": request.due_date.isoformat(),
            "evaluation_date": request.evaluation_date.isoformat(),
            "request_type": request.request_type,
        }

    def _observation_out(self, observation: EditionObservation) -> JsonObject:
        return {
            "observation_id": observation.observation_id,
            "corpus_id": observation.corpus_id,
            "document_id": observation.document_id,
            "edition_id": observation.edition_id,
            "revision_id": observation.revision_id,
            "edition_status": observation.edition_status,
            "effective_from": observation.effective_from.isoformat(),
            "effective_to": _date_out(observation.effective_to),
            "line_count": observation.line_count,
            "page_count": observation.page_count,
            "page_size": observation.page_size,
            "observed_at": observation.observed_at,
            "corrects_observation_id": observation.corrects_observation_id,
        }

    def _query_out(self, query: SavedQuery) -> JsonObject:
        return {
            "query_id": query.query_id,
            "request_id": query.request_id,
            "corpus_id": query.corpus_id,
            "document_id": query.document_id,
            "edition_id": query.edition_id,
            "revision_id": query.revision_id,
            "topic_code": query.topic_code,
            "query_text": query.query_text,
            "evaluation_date": query.evaluation_date.isoformat(),
            "created_at": query.created_at,
            "pin_history": [
                {
                    "edition_id": entry.edition_id,
                    "revision_id": entry.revision_id,
                    "reason": entry.reason,
                    "pinned_at": entry.pinned_at,
                }
                for entry in query.pin_history
            ],
        }

    def _descriptor_out(self, descriptor: MatchDescriptor) -> JsonObject:
        return {
            "corpus_id": descriptor.corpus_id,
            "edition_id": descriptor.edition_id,
            "revision_id": descriptor.revision_id,
            "document_id": descriptor.document_id,
            "line_start": descriptor.line_start,
            "line_end": descriptor.line_end,
            "page_number": descriptor.page_number,
            "page_start": descriptor.page_start,
            "page_end": descriptor.page_end,
            "scope": descriptor.scope,
        }

    def _page_out(self, page: SearchPageRecord) -> JsonObject:
        return {
            "page_seq": page.page_seq,
            "query_id": page.query_id,
            "offset": page.offset,
            "next_offset": page.next_offset,
            "truncated": page.truncated,
            "recorded_at": page.recorded_at,
            "record_status": page.record_status,
            "descriptors": [self._descriptor_out(item) for item in page.descriptors],
        }

    def _audit_out(self, audit: CoverageAudit) -> JsonObject:
        return {
            "audit_id": audit.audit_id,
            "query_id": audit.query_id,
            "edition_id": audit.edition_id,
            "revision_id": audit.revision_id,
            "observation_id": audit.observation_id,
            "pin_epoch": audit.pin_epoch,
            "page_seq_through": audit.page_seq_through,
            "coverage_status": audit.coverage_status,
            "reasons": list(audit.reasons),
            "pages_traversed": audit.pages_traversed,
            "pinned_match_count": audit.pinned_match_count,
            "comparison_match_count": audit.comparison_match_count,
            "next_offset": audit.next_offset,
            "evaluation_date": audit.evaluation_date.isoformat(),
            "audited_at": audit.audited_at,
        }

    def _note_out(self, note: DiscoveryNote) -> JsonObject:
        return {
            "note_id": note.note_id,
            "request_id": note.request_id,
            "query_id": note.query_id,
            "audit_id": note.audit_id,
            "corpus_id": note.corpus_id,
            "edition_id": note.edition_id,
            "revision_id": note.revision_id,
            "document_id": note.document_id,
            "line_start": note.line_start,
            "line_end": note.line_end,
            "page_start": note.page_start,
            "page_end": note.page_end,
            "topic_code": note.topic_code,
            "coverage_status": note.coverage_status,
            "comparison_note": note.comparison_note,
            "created_at": note.created_at,
        }

    def _find_observation(
        self, corpus_id: str, document_id: str, edition_id: str, revision_id: str
    ) -> Optional[EditionObservation]:
        matches = [
            observation
            for observation in self.config.edition_observations.values()
            if observation.corpus_id == corpus_id
            and observation.document_id == document_id
            and observation.edition_id == edition_id
            and observation.revision_id == revision_id
        ]
        if not matches:
            return None
        return max(matches, key=lambda item: _id_num(item.observation_id))

    def _latest_observation_for_edition(self, edition_id: str) -> Optional[EditionObservation]:
        matches = [
            observation
            for observation in self.config.edition_observations.values()
            if observation.edition_id == edition_id
        ]
        if not matches:
            return None
        return max(
            matches,
            key=lambda item: (_rev_num(item.revision_id), _id_num(item.observation_id)),
        )

    def _pages_for(self, query_id: str) -> List[SearchPageRecord]:
        return sorted(
            (page for page in self.config.search_pages.values() if page.query_id == query_id),
            key=lambda page: page.page_seq,
        )

    def _active_pages(self, query_id: str) -> List[SearchPageRecord]:
        return sorted(
            (
                page
                for page in self.config.search_pages.values()
                if page.query_id == query_id and page.record_status == "active"
            ),
            key=lambda page: (page.offset, page.page_seq),
        )

    def _highest_page_seq(self, query_id: str) -> int:
        return max((page.page_seq for page in self._pages_for(query_id)), default=0)

    def _audits_for(self, query_id: str) -> List[CoverageAudit]:
        return sorted(
            (audit for audit in self.config.coverage_audits.values() if audit.query_id == query_id),
            key=lambda audit: _id_num(audit.audit_id),
        )

    def _latest_audit(self, query_id: str) -> Optional[CoverageAudit]:
        audits = self._audits_for(query_id)
        return audits[-1] if audits else None

    def _traversal(self, query_id: str) -> JsonObject:
        active = self._active_pages(query_id)
        offsets = [page.offset for page in active]
        pinned = sum(
            1
            for page in active
            for descriptor in page.descriptors
            if descriptor.scope == "pinned"
        )
        comparison = sum(
            1
            for page in active
            for descriptor in page.descriptors
            if descriptor.scope == "comparison"
        )
        if not active:
            state = "not_started"
            last_offset = None
            next_offset = None
            truncated = None
        else:
            last = active[-1]
            last_offset = last.offset
            if last.truncated:
                state = "continuing"
                next_offset = last.next_offset
                truncated = True
            else:
                state = "terminated"
                next_offset = None
                truncated = False
        return {
            "state": state,
            "active_pages": len(active),
            "active_offsets": offsets[:OFFSET_LIST_CAP],
            "offsets_truncated": len(offsets) > OFFSET_LIST_CAP,
            "last_offset": last_offset,
            "next_offset": next_offset,
            "truncated": truncated,
            "pinned_match_count": pinned,
            "comparison_match_count": comparison,
        }

    def _next_observation_id(self) -> str:
        used = set(self.config.edition_observations)
        number = 1
        while f"EO-{number:04d}" in used:
            number += 1
        return f"EO-{number:04d}"

    def _next_audit_id(self, query_id: str) -> str:
        suffix = query_id[2:] if query_id.startswith("Q-") else query_id
        used = set(self.config.coverage_audits)
        number = 1
        while f"CA-{suffix}-{number}" in used:
            number += 1
        return f"CA-{suffix}-{number}"

    def _next_page_seq(self, query_id: str) -> int:
        return self._highest_page_seq(query_id) + 1

    def _validate_archive_payload(
        self,
        query: SavedQuery,
        payload: JsonValue,
        corrects_observation_id: Optional[str] = None,
    ) -> JsonObject:
        field = "archive_current"
        if not isinstance(payload, dict):
            raise _Refusal(
                "invalid_archive_observation",
                "archive_current must be an object of edition metadata",
                field,
            )
        required = {
            "corpus_id",
            "document_id",
            "edition_id",
            "revision_id",
            "edition_status",
            "effective_from",
            "effective_to",
            "line_count",
            "page_count",
            "page_size",
        }
        missing = sorted(required - set(payload))
        if missing:
            raise _Refusal(
                "invalid_archive_observation",
                f"archive_current is missing required field {missing[0]}",
                f"archive_current.{missing[0]}",
            )
        extra = sorted(set(payload) - required)
        if extra:
            raise _Refusal(
                "invalid_archive_observation",
                f"archive_current carries unsupported field {extra[0]}; no archive text is accepted",
                f"archive_current.{extra[0]}",
            )
        for key in ("corpus_id", "document_id", "edition_id", "revision_id"):
            value = payload[key]
            if not isinstance(value, str) or not value.strip():
                raise _Refusal(
                    "invalid_archive_observation",
                    f"archive_current.{key} must be a non-empty string",
                    f"archive_current.{key}",
                )
        revision = str(payload["revision_id"])
        if not re.fullmatch(r"r\d+", revision):
            raise _Refusal(
                "invalid_archive_observation",
                "archive_current.revision_id must use r<integer> form",
                "archive_current.revision_id",
            )
        status = payload["edition_status"]
        if status not in STATUS_ORDER:
            raise _Refusal(
                "invalid_archive_observation",
                "archive_current.edition_status must be current, superseded or draft",
                "archive_current.edition_status",
            )
        for key in ("line_count", "page_count", "page_size"):
            value = payload[key]
            if type(value) is not int:
                raise _Refusal(
                    "invalid_archive_observation",
                    f"archive_current.{key} must be an integer",
                    f"archive_current.{key}",
                )
        effective_from = self._parse_date(
            payload["effective_from"], "archive_current.effective_from"
        )
        raw_to = payload["effective_to"]
        effective_to = (
            None
            if raw_to is None
            else self._parse_date(raw_to, "archive_current.effective_to")
        )
        line_count = int(payload["line_count"])
        page_count = int(payload["page_count"])
        page_size = int(payload["page_size"])
        if line_count < 1:
            raise _Refusal(
                "invalid_archive_observation",
                "archive_current.line_count must be at least 1",
                "archive_current.line_count",
            )
        if page_size != PAGE_SIZE:
            raise _Refusal(
                "page_size_mismatch",
                f"archive_current.page_size must be {PAGE_SIZE}; recorded page numbers cannot be re-based",
                "archive_current.page_size",
            )
        expected_pages = (line_count + page_size - 1) // page_size
        if page_count != expected_pages:
            raise _Refusal(
                "invalid_archive_observation",
                f"archive_current.page_count must be {expected_pages} for {line_count} lines at {page_size} lines per page",
                "archive_current.page_count",
            )
        if effective_to is not None and effective_to < effective_from:
            raise _Refusal(
                "invalid_effective_dates",
                "archive_current.effective_to must not be earlier than effective_from",
                "archive_current.effective_to",
            )
        if str(payload["corpus_id"]) != query.corpus_id or str(payload["document_id"]) != query.document_id:
            raise _Refusal(
                "observation_contradicts_traversal",
                "archive_current corpus_id and document_id must match the saved query corpus and document",
                "archive_current.corpus_id",
            )
        payload_edition = str(payload["edition_id"])
        corrected: Optional[EditionObservation] = None
        if corrects_observation_id is not None:
            if not isinstance(corrects_observation_id, str):
                raise _Refusal(
                    "invalid_correction_target",
                    "corrects_observation_id must be a string observation identifier",
                    "corrects_observation_id",
                )
            corrected = self.config.edition_observations.get(corrects_observation_id)
            if corrected is None:
                raise _Refusal(
                    "invalid_correction_target",
                    f"no edition observation exists with observation_id {corrects_observation_id}",
                    "corrects_observation_id",
                )
            if corrected.edition_id != payload_edition or corrected.revision_id != revision:
                raise _Refusal(
                    "invalid_correction_target",
                    f"observation {corrects_observation_id} records "
                    f"{corrected.edition_id}/{corrected.revision_id}; a correction must name an "
                    f"observation of the same edition {payload_edition}/{revision}",
                    "corrects_observation_id",
                )
            newest = self._latest_observation_for_edition(payload_edition)
            if newest is not None and newest.observation_id != corrects_observation_id:
                raise _Refusal(
                    "invalid_correction_target",
                    f"only the latest observation for {payload_edition} may be corrected; the "
                    f"latest is {newest.observation_id}, not {corrects_observation_id}",
                    "corrects_observation_id",
                )
        baseline = [
            observation
            for observation in self.config.edition_observations.values()
            if observation.edition_id == payload_edition
            and observation.observation_id != corrects_observation_id
        ]
        if baseline:
            latest = max(
                baseline,
                key=lambda item: (_rev_num(item.revision_id), _id_num(item.observation_id)),
            )
            if _rev_num(revision) < _rev_num(latest.revision_id):
                raise _Refusal(
                    "stale_observation",
                    f"revision {revision} is lower than the already observed revision "
                    f"{latest.revision_id} for {payload_edition}",
                    "archive_current.revision_id",
                )
            if corrected is None and STATUS_ORDER[str(status)] < STATUS_ORDER[latest.edition_status]:
                raise _Refusal(
                    "stale_observation",
                    f"edition_status {status} moves backward from the already observed status "
                    f"{latest.edition_status} for {payload_edition}; if observation "
                    f"{latest.observation_id} carried the wrong status, resend this payload with "
                    f"corrects_observation_id={latest.observation_id}",
                    "archive_current.edition_status",
                )
        if payload_edition == query.edition_id and revision == query.revision_id:
            for page in self._active_pages(query.query_id):
                for descriptor in page.descriptors:
                    if descriptor.scope != "pinned":
                        continue
                    if (
                        descriptor.line_end > line_count
                        or descriptor.page_number > page_count
                        or descriptor.page_end > page_count
                    ):
                        raise _Refusal(
                            "observation_contradicts_traversal",
                            f"recorded pinned match {descriptor.line_start}-{descriptor.line_end} "
                            f"(page {descriptor.page_number}) does not fit the carried line_count "
                            f"{line_count} and page_count {page_count}",
                            "archive_current.line_count",
                        )
        return {
            "corpus_id": str(payload["corpus_id"]),
            "document_id": str(payload["document_id"]),
            "edition_id": str(payload["edition_id"]),
            "revision_id": revision,
            "edition_status": str(status),
            "effective_from": effective_from,
            "effective_to": effective_to,
            "line_count": line_count,
            "page_count": page_count,
            "page_size": page_size,
        }

    def _compute_coverage(
        self,
        query: SavedQuery,
        evidence: JsonObject,
        active: List[SearchPageRecord],
    ) -> JsonObject:
        scope_reasons: List[str] = []
        if str(evidence["edition_id"]) != query.edition_id:
            scope_reasons.append("edition_moved")
        elif str(evidence["revision_id"]) != query.revision_id:
            scope_reasons.append("revision_moved")
        if str(evidence["edition_status"]) != "current":
            scope_reasons.append("edition_not_current")
        effective_from = evidence["effective_from"]
        effective_to = evidence["effective_to"]
        if query.evaluation_date < effective_from or (
            effective_to is not None and query.evaluation_date > effective_to
        ):
            scope_reasons.append("edition_outside_effective_window")
        if not active:
            traversal_reason = "no_pages_recorded"
            traversal_open = True
            open_offset: Optional[int] = 0
        else:
            last = active[-1]
            if last.truncated:
                traversal_reason = "traversal_open"
                traversal_open = True
                open_offset = last.next_offset
            else:
                traversal_reason = "traversal_terminated"
                traversal_open = False
                open_offset = None
        reasons = scope_reasons + [traversal_reason]
        if scope_reasons:
            coverage_status = "gap"
        elif traversal_open:
            coverage_status = "partial"
        else:
            coverage_status = "complete"
        pinned = sum(
            1
            for page in active
            for descriptor in page.descriptors
            if descriptor.scope == "pinned"
        )
        comparison = sum(
            1
            for page in active
            for descriptor in page.descriptors
            if descriptor.scope == "comparison"
        )
        return {
            "coverage_status": coverage_status,
            "reasons": reasons,
            "pages_traversed": len(active),
            "pinned_match_count": pinned,
            "comparison_match_count": comparison,
            "next_offset": open_offset,
            "evaluation_date": query.evaluation_date.isoformat(),
        }

    def _note_currency(self, note: DiscoveryNote) -> Tuple[bool, Optional[str]]:
        query = self.config.queries.get(note.query_id)
        if query is None:
            return False, "saved_query_missing"
        if query.edition_id != note.edition_id or query.revision_id != note.revision_id:
            return False, "saved_query_repinned"
        observation = self._latest_observation_for_edition(note.edition_id)
        if observation is None:
            return False, "edition_no_longer_observed"
        if observation.revision_id != note.revision_id:
            return False, f"edition_revision_moved_to_{observation.revision_id}"
        if observation.edition_status != "current":
            return False, "edition_no_longer_current"
        if query.evaluation_date < observation.effective_from or (
            observation.effective_to is not None
            and query.evaluation_date > observation.effective_to
        ):
            return False, "evaluation_date_outside_effective_window"
        if (
            note.line_end > observation.line_count
            or note.page_end > observation.page_count
        ):
            return False, "bounds_outside_current_edition"
        audit = self._latest_audit(note.query_id)
        if audit is None or audit.coverage_status != "complete":
            return False, "coverage_not_complete"
        if audit.edition_id != note.edition_id or audit.revision_id != note.revision_id:
            return False, "audit_edition_mismatch"
        if audit.pin_epoch != len(query.pin_history):
            return False, "audit_pin_epoch_stale"
        if audit.page_seq_through != self._highest_page_seq(note.query_id):
            return False, "audit_page_sequence_stale"
        contained = any(
            descriptor.scope == "pinned"
            and descriptor.line_start <= note.line_start
            and note.line_end <= descriptor.line_end
            for page in self._active_pages(note.query_id)
            for descriptor in page.descriptors
        )
        if not contained:
            return False, "bounds_no_longer_in_active_pinned_match"
        return True, None

    @tool
    def create_saved_query(
        self,
        query_id: str,
        request_id: str,
        corpus_id: str,
        document_id: str,
        edition_id: str,
        revision_id: str,
        topic_code: Literal["RELOC-EMERG", "RELOC-TEMP", "RELOC-APPEAL"],
        query_text: str,
        evaluation_date: str,
    ) -> JsonObject:
        """Pin one archive search phrase to request RQ-2026-0142.

        Creates the saved query that later recorded archive pages, coverage audits and
        discovery notes belong to. The evaluation date must equal the request's own
        evaluation date, and the edition/revision pair must already be observed.

        Args:
            query_id: Unique saved-query identifier, for example Q-2026-0142-A.
            request_id: Existing request identifier, RQ-2026-0142.
            corpus_id: Archive corpus key, TRH.
            document_id: Document key, TRH-HANDBOOK.
            edition_id: Edition to pin, for example TRH-2026.1.
            revision_id: Revision to pin, for example r7.
            topic_code: One of RELOC-EMERG, RELOC-TEMP, RELOC-APPEAL.
            query_text: Search phrase carried to the archive, stored exactly as supplied.
            evaluation_date: ISO 8601 date YYYY-MM-DD; must equal the request evaluation date.

        Returns:
            The request, the stored query with pin history, an empty not_started traversal
            and latest_audit null; query_id is the join key for later calls.
        """
        try:
            for field, value in (
                ("query_id", query_id),
                ("request_id", request_id),
                ("corpus_id", corpus_id),
                ("document_id", document_id),
                ("edition_id", edition_id),
                ("revision_id", revision_id),
                ("query_text", query_text),
            ):
                if not isinstance(value, str):
                    raise _Refusal("invalid_argument", f"{field} must be a string", field)
            for field, value in (
                ("query_id", query_id),
                ("request_id", request_id),
                ("corpus_id", corpus_id),
                ("document_id", document_id),
                ("edition_id", edition_id),
                ("revision_id", revision_id),
            ):
                if not value.strip():
                    raise _Refusal("invalid_argument", f"{field} must not be empty", field)
            if topic_code not in ("RELOC-EMERG", "RELOC-TEMP", "RELOC-APPEAL"):
                raise _Refusal(
                    "invalid_topic_code",
                    "topic_code must be RELOC-EMERG, RELOC-TEMP or RELOC-APPEAL",
                    "topic_code",
                )
            if not query_text.strip():
                raise _Refusal(
                    "empty_query_text", "query_text must contain a non-whitespace character", "query_text"
                )
            parsed_evaluation = self._parse_date(evaluation_date, "evaluation_date")
            request = self.config.requests.get(request_id)
            if request is None:
                raise _Refusal(
                    "unknown_request", f"no research request exists with request_id {request_id}", "request_id"
                )
            if query_id in self.config.queries:
                raise _Refusal(
                    "duplicate_query_id",
                    f"saved query {query_id} already exists and is never overwritten",
                    "query_id",
                )
            if parsed_evaluation != request.evaluation_date:
                raise _Refusal(
                    "evaluation_date_mismatch",
                    f"evaluation_date must equal the request evaluation date {request.evaluation_date.isoformat()}",
                    "evaluation_date",
                )
            observation = self._find_observation(corpus_id, document_id, edition_id, revision_id)
            if observation is None:
                raise _Refusal(
                    "unknown_edition_revision",
                    f"no observed edition/revision matches {corpus_id}/{document_id}/{edition_id}/{revision_id}",
                    "edition_id",
                )
            now = self._now()
            query = SavedQuery(
                query_id=query_id,
                request_id=request_id,
                corpus_id=corpus_id,
                document_id=document_id,
                edition_id=edition_id,
                revision_id=revision_id,
                topic_code=topic_code,
                query_text=query_text,
                evaluation_date=parsed_evaluation,
                created_at=now,
                pin_history=[
                    PinEntry(
                        edition_id=edition_id,
                        revision_id=revision_id,
                        reason="initial_selection",
                        pinned_at=now,
                    )
                ],
            )
            self.config.queries[query_id] = query
            return {
                "request": self._request_out(request),
                "query": self._query_out(query),
                "traversal": self._traversal(query_id),
                "latest_audit": None,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def repin_saved_query(
        self,
        query_id: str,
        edition_id: str,
        revision_id: str,
        reason: str,
    ) -> JsonObject:
        """Correct the edition or revision pinned by a saved query.

        Appends a pin-history entry and retires every active recorded archive page, so
        the traversal must be re-walked and re-audited under the new pin. Use this after
        a mistaken edition selection or after the archive reports a new revision.

        Args:
            query_id: Saved query to re-pin, for example Q-2026-0142-A.
            edition_id: Replacement edition, which must be observed for the query corpus/document.
            revision_id: Replacement revision in that observation, for example r7.
            reason: Non-empty explanation stored verbatim in pin history.

        Returns:
            The updated query with full pin history, the count of newly superseded pages,
            and a reset not_started traversal. Callers must record pages and audit again.
        """
        try:
            for field, value in (
                ("query_id", query_id),
                ("edition_id", edition_id),
                ("revision_id", revision_id),
                ("reason", reason),
            ):
                if not isinstance(value, str):
                    raise _Refusal("invalid_argument", f"{field} must be a string", field)
            query = self.config.queries.get(query_id)
            if query is None:
                raise _Refusal(
                    "query_not_found", f"no saved query exists with query_id {query_id}", "query_id"
                )
            if not edition_id.strip() or not revision_id.strip():
                raise _Refusal(
                    "unknown_edition_revision", "edition_id and revision_id must not be empty", "edition_id"
                )
            if not reason.strip():
                raise _Refusal("empty_reason", "reason must contain a non-whitespace character", "reason")
            if query.edition_id == edition_id and query.revision_id == revision_id:
                raise _Refusal(
                    "pin_unchanged", "edition_id and revision_id already form the current pin", "edition_id"
                )
            candidates = [
                observation
                for observation in self.config.edition_observations.values()
                if observation.edition_id == edition_id and observation.revision_id == revision_id
            ]
            if not candidates:
                raise _Refusal(
                    "unknown_edition_revision",
                    f"no observed edition/revision matches {edition_id}/{revision_id}",
                    "edition_id",
                )
            if not any(
                observation.corpus_id == query.corpus_id
                and observation.document_id == query.document_id
                for observation in candidates
            ):
                raise _Refusal(
                    "corpus_document_mismatch",
                    f"edition/revision {edition_id}/{revision_id} is observed only for another corpus or document; "
                    f"the saved query is pinned to {query.corpus_id}/{query.document_id}",
                    "edition_id",
                )
            now = self._now()
            superseded = 0
            for page in self.config.search_pages.values():
                if page.query_id == query_id and page.record_status == "active":
                    page.record_status = "superseded"
                    superseded += 1
            query.edition_id = edition_id
            query.revision_id = revision_id
            query.pin_history.append(
                PinEntry(
                    edition_id=edition_id,
                    revision_id=revision_id,
                    reason=reason,
                    pinned_at=now,
                )
            )
            return {
                "query": self._query_out(query),
                "superseded_page_count": superseded,
                "traversal": self._traversal(query_id),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def record_search_page(
        self,
        query_id: str,
        offset: int,
        descriptors: List[Dict[str, Union[str, int]]],
        next_offset: Optional[int],
        truncated: bool,
        supersedes_offset: Optional[int] = None,
    ) -> JsonObject:
        """Record one bounded archive search-result page carried from CorpusPages.

        Stores match coordinates and continuation state only, never archive text. Record
        offset 0 first, then follow next_offset until the carried page reports
        truncated=false. An empty descriptor list with truncated=false is a valid
        short or zero-hit result, not an error.

        Args:
            query_id: Saved query receiving the page, for example Q-2026-0142-A.
            offset: 0-based continuation offset from the archive; the first page is 0.
            descriptors: Zero to two objects with corpus_id, edition_id, revision_id,
                document_id strings and line_start, line_end, page_number integers;
                line bounds are 1-based inclusive and page_number contains line_start.
            next_offset: Continuation offset when truncated is true, otherwise null.
            truncated: True only when the archive reported more results beyond this page.
            supersedes_offset: Optional active offset being corrected; must equal offset
                and retires that page and every later active page before recording.

        Returns:
            The stored page with derived page and scope fields plus the active traversal
            summary; next_offset or truncated tells whether to fetch another page.
        """
        try:
            if not isinstance(query_id, str):
                raise _Refusal("invalid_argument", "query_id must be a string", "query_id")
            query = self.config.queries.get(query_id)
            if query is None:
                raise _Refusal(
                    "query_not_found", f"no saved query exists with query_id {query_id}", "query_id"
                )
            if type(offset) is not int or offset < 0:
                raise _Refusal(
                    "invalid_argument", "offset must be a non-negative integer", "offset"
                )
            if type(truncated) is not bool:
                raise _Refusal("invalid_argument", "truncated must be a boolean", "truncated")
            if next_offset is not None and type(next_offset) is not int:
                raise _Refusal(
                    "invalid_argument", "next_offset must be an integer or null", "next_offset"
                )
            if supersedes_offset is not None and type(supersedes_offset) is not int:
                raise _Refusal(
                    "invalid_argument",
                    "supersedes_offset must be an integer or null",
                    "supersedes_offset",
                )
            if not isinstance(descriptors, list):
                raise _Refusal(
                    "invalid_argument", "descriptors must be a list of match descriptors", "descriptors"
                )
            if len(descriptors) > DESCRIPTOR_CAP:
                raise _Refusal(
                    "too_many_descriptors",
                    f"a search page carries at most {DESCRIPTOR_CAP} match descriptors",
                    "descriptors",
                )
            if not truncated:
                if next_offset is not None:
                    raise _Refusal(
                        "truncation_flag_inconsistent",
                        "truncated=false requires next_offset=null",
                        "next_offset",
                    )
            else:
                if next_offset is None or next_offset <= offset:
                    raise _Refusal(
                        "truncation_flag_inconsistent",
                        "truncated=true requires an integer next_offset greater than offset",
                        "next_offset",
                    )

            allowed_keys = {
                "corpus_id",
                "edition_id",
                "revision_id",
                "document_id",
                "line_start",
                "line_end",
                "page_number",
            }
            built: List[MatchDescriptor] = []
            for index, raw in enumerate(descriptors):
                if not isinstance(raw, dict):
                    raise _Refusal(
                        "descriptor_metadata_mismatch",
                        f"descriptors[{index}] must be an object of match metadata",
                        "descriptors",
                    )
                extra = sorted(set(raw) - allowed_keys)
                if extra:
                    raise _Refusal(
                        "descriptor_metadata_mismatch",
                        f"descriptors[{index}] carries unsupported field {extra[0]}; archive text is never accepted",
                        "descriptors",
                    )
                missing = sorted(allowed_keys - set(raw))
                if missing:
                    raise _Refusal(
                        "descriptor_metadata_mismatch",
                        f"descriptors[{index}] is missing required field {missing[0]}",
                        "descriptors",
                    )
                for key in ("corpus_id", "edition_id", "revision_id", "document_id"):
                    value = raw[key]
                    if not isinstance(value, str) or not value.strip():
                        raise _Refusal(
                            "descriptor_metadata_mismatch",
                            f"descriptors[{index}].{key} must be a non-empty string",
                            "descriptors",
                        )
                for key in ("line_start", "line_end", "page_number"):
                    if type(raw[key]) is not int:
                        raise _Refusal(
                            "descriptor_metadata_mismatch",
                            f"descriptors[{index}].{key} must be an integer",
                            "descriptors",
                        )
                corpus_value = str(raw["corpus_id"])
                document_value = str(raw["document_id"])
                edition_value = str(raw["edition_id"])
                revision_value = str(raw["revision_id"])
                line_start = int(raw["line_start"])
                line_end = int(raw["line_end"])
                page_number = int(raw["page_number"])
                observation = self._find_observation(
                    corpus_value, document_value, edition_value, revision_value
                )
                if observation is None:
                    raise _Refusal(
                        "unknown_edition_revision",
                        f"descriptor {edition_value}/{revision_value} has no matching edition observation",
                        "descriptors",
                    )
                if line_start < 1 or line_end < line_start:
                    raise _Refusal(
                        "bad_line_bounds",
                        f"descriptors[{index}] requires 1 <= line_start <= line_end",
                        "descriptors",
                    )
                if line_end > observation.line_count:
                    raise _Refusal(
                        "bounds_exceed_edition",
                        f"descriptors[{index}].line_end {line_end} exceeds observed line_count {observation.line_count}",
                        "descriptors",
                    )
                expected_page = _page_of(line_start, observation.page_size)
                if page_number != expected_page:
                    raise _Refusal(
                        "bad_page_number",
                        f"descriptors[{index}].page_number must be {expected_page} for line {line_start} at {observation.page_size} lines per page",
                        "descriptors",
                    )
                if page_number < 1 or page_number > observation.page_count:
                    raise _Refusal(
                        "bad_page_number",
                        f"descriptors[{index}].page_number {page_number} is outside 1..{observation.page_count}",
                        "descriptors",
                    )
                scope = (
                    "pinned"
                    if edition_value == query.edition_id
                    and revision_value == query.revision_id
                    and corpus_value == query.corpus_id
                    and document_value == query.document_id
                    else "comparison"
                )
                built.append(
                    MatchDescriptor(
                        corpus_id=corpus_value,
                        edition_id=edition_value,
                        revision_id=revision_value,
                        document_id=document_value,
                        line_start=line_start,
                        line_end=line_end,
                        page_number=page_number,
                        page_start=page_number,
                        page_end=_page_of(line_end, observation.page_size),
                        scope=scope,
                    )
                )

            active = self._active_pages(query_id)
            retire: List[SearchPageRecord] = []
            if supersedes_offset is not None:
                if supersedes_offset != offset:
                    raise _Refusal(
                        "supersedes_offset_mismatch",
                        "supersedes_offset must equal offset",
                        "supersedes_offset",
                    )
                if not any(page.offset == supersedes_offset for page in active):
                    raise _Refusal(
                        "supersedes_offset_not_found",
                        f"no active page is recorded at offset {supersedes_offset}",
                        "supersedes_offset",
                    )
                retire = [page for page in active if page.offset >= offset]
                remaining = [page for page in active if page.offset < offset]
            else:
                if any(page.offset == offset for page in active):
                    raise _Refusal(
                        "offset_already_recorded",
                        f"an active page is already recorded at offset {offset}; use supersedes_offset to correct it",
                        "offset",
                    )
                remaining = active
            if not remaining:
                if offset != 0:
                    raise _Refusal(
                        "offset_out_of_sequence",
                        "traversal must begin at offset 0",
                        "offset",
                    )
            else:
                last = remaining[-1]
                if last.next_offset is None or last.next_offset != offset:
                    raise _Refusal(
                        "offset_out_of_sequence",
                        f"offset {offset} does not continue from the active page at offset {last.offset} "
                        f"whose next_offset is {last.next_offset}",
                        "offset",
                    )

            page_seq = self._next_page_seq(query_id)
            page = SearchPageRecord(
                page_id=f"{query_id}#{page_seq:04d}",
                page_seq=page_seq,
                query_id=query_id,
                offset=offset,
                next_offset=next_offset,
                truncated=truncated,
                recorded_at=self._now(),
                record_status="active",
                descriptors=built,
            )
            for prior in retire:
                prior.record_status = "superseded"
            self.config.search_pages[page.page_id] = page
            return {"page": self._page_out(page), "traversal": self._traversal(query_id)}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def run_coverage_audit(
        self,
        query_id: str,
        archive_current: Dict[str, Union[str, int, None]],
        corrects_observation_id: Optional[str] = None,
    ) -> JsonObject:
        """Audit recorded traversal against freshly carried archive edition metadata.

        Appends the carried edition observation and an immutable coverage verdict. A
        complete verdict requires an unbroken active offset chain ending in
        truncated=false for the current pinned revision; a terminated empty page is
        complete with zero matches. A payload naming another edition of the pinned corpus
        and document is accepted and recorded as a gap with reason edition_moved so the
        successor can be re-pinned, and a mis-carried status is replaced by naming the
        observation it corrects.

        Args:
            query_id: Saved query to audit, for example Q-2026-0142-A.
            archive_current: Metadata just read from CorpusPages with keys corpus_id,
                document_id, edition_id, revision_id, edition_status, effective_from,
                effective_to, line_count, page_count and page_size; edition_id may name a
                successor edition for the same corpus and document. No text is accepted.
            corrects_observation_id: Optional earlier observation_id of the same edition
                and revision whose carried edition_status was wrong; it must be the
                edition's latest observation and the corrected row is appended beside it.

        Returns:
            The appended audit with coverage_status, reasons and recovery next_offset, plus
            the appended observation_id backing that verdict; gap requires a fresh re-pin,
            traversal and audit.
        """
        try:
            if not isinstance(query_id, str):
                raise _Refusal("invalid_argument", "query_id must be a string", "query_id")
            query = self.config.queries.get(query_id)
            if query is None:
                raise _Refusal(
                    "query_not_found", f"no saved query exists with query_id {query_id}", "query_id"
                )
            evidence = self._validate_archive_payload(
                query, archive_current, corrects_observation_id
            )
            active = self._active_pages(query_id)
            verdict = self._compute_coverage(query, evidence, active)
            now = self._now()
            observation_id = self._next_observation_id()
            observation = EditionObservation(
                observation_id=observation_id,
                corpus_id=str(evidence["corpus_id"]),
                document_id=str(evidence["document_id"]),
                edition_id=str(evidence["edition_id"]),
                revision_id=str(evidence["revision_id"]),
                edition_status=str(evidence["edition_status"]),
                effective_from=evidence["effective_from"],
                effective_to=evidence["effective_to"],
                line_count=int(evidence["line_count"]),
                page_count=int(evidence["page_count"]),
                page_size=int(evidence["page_size"]),
                observed_at=now,
                corrects_observation_id=corrects_observation_id,
            )
            audit_id = self._next_audit_id(query_id)
            audit = CoverageAudit(
                audit_id=audit_id,
                query_id=query_id,
                edition_id=query.edition_id,
                revision_id=query.revision_id,
                observation_id=observation_id,
                pin_epoch=len(query.pin_history),
                page_seq_through=self._highest_page_seq(query_id),
                coverage_status=str(verdict["coverage_status"]),
                reasons=[str(reason) for reason in verdict["reasons"]],
                pages_traversed=int(verdict["pages_traversed"]),
                pinned_match_count=int(verdict["pinned_match_count"]),
                comparison_match_count=int(verdict["comparison_match_count"]),
                next_offset=verdict["next_offset"],
                evaluation_date=query.evaluation_date,
                audited_at=now,
            )
            self.config.edition_observations[observation_id] = observation
            self.config.coverage_audits[audit_id] = audit
            return {
                "audit": self._audit_out(audit),
                "observation": self._observation_out(observation),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def check_coverage(
        self,
        query_id: str,
        archive_current: Dict[str, Union[str, int, None]],
        corrects_observation_id: Optional[str] = None,
    ) -> JsonObject:
        """Recompute coverage read-only from stored pages and carried archive metadata.

        Writes nothing: no observation and no audit. Use after run_coverage_audit to
        independently confirm the verdict, and use consistent to see whether the latest
        stored audit still matches the current traversal, pin epoch and payload. A
        successor edition for the same corpus and document is accepted and recomputes as
        gap with reason edition_moved.

        Args:
            query_id: Saved query to check, for example Q-2026-0142-A.
            archive_current: Fresh archive metadata with the same keys and JSON types as
                run_coverage_audit; it is used for this read only and is not stored.
            corrects_observation_id: Optional earlier observation_id of the same edition
                and revision whose carried edition_status was wrong; honored for this read
                only, nothing is stored.

        Returns:
            Recomputed coverage_status, reasons, counts and recovery next_offset, plus
            latest_audit_id, latest_audit_coverage_status and consistent as a boolean.
        """
        try:
            if not isinstance(query_id, str):
                raise _Refusal("invalid_argument", "query_id must be a string", "query_id")
            query = self.config.queries.get(query_id)
            if query is None:
                raise _Refusal(
                    "query_not_found", f"no saved query exists with query_id {query_id}", "query_id"
                )
            evidence = self._validate_archive_payload(
                query, archive_current, corrects_observation_id
            )
            active = self._active_pages(query_id)
            verdict = self._compute_coverage(query, evidence, active)
            latest = self._latest_audit(query_id)
            consistent = False
            if latest is not None:
                consistent = (
                    latest.pin_epoch == len(query.pin_history)
                    and latest.page_seq_through == self._highest_page_seq(query_id)
                    and latest.edition_id == query.edition_id
                    and latest.revision_id == query.revision_id
                    and latest.coverage_status == verdict["coverage_status"]
                    and list(latest.reasons) == list(verdict["reasons"])
                    and latest.pinned_match_count == verdict["pinned_match_count"]
                    and latest.comparison_match_count == verdict["comparison_match_count"]
                    and latest.next_offset == verdict["next_offset"]
                )
            return {
                "query_id": query_id,
                "coverage_status": verdict["coverage_status"],
                "reasons": verdict["reasons"],
                "pages_traversed": verdict["pages_traversed"],
                "pinned_match_count": verdict["pinned_match_count"],
                "comparison_match_count": verdict["comparison_match_count"],
                "next_offset": verdict["next_offset"],
                "evaluation_date": verdict["evaluation_date"],
                "latest_audit_id": latest.audit_id if latest else None,
                "latest_audit_coverage_status": latest.coverage_status if latest else None,
                "consistent": consistent,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_query_case(self, query_id: str) -> JsonObject:
        """Read a saved query with its bounded retained evidence.

        Returns the request, the query with pin history, derived traversal state, the
        first 20 recorded search pages in page_seq order, the first 20 edition
        observations in observation_id order across all editions (so a retained audit's
        backing row stays readable after a re-pin), the latest audit with up to 19 earlier
        audits newest-first,
        and up to 20 discovery-note summaries newest-first with usability flags. Each
        list reports an explicit truncation flag. No archive text is returned.

        Args:
            query_id: Saved query whose case evidence is read, for example Q-2026-0142-A.

        Returns:
            The request, query, traversal, bounded search_pages and edition_observations,
            latest_audit, previous_audits, and discovery_notes with their truncation flags.
        """
        try:
            if not isinstance(query_id, str):
                raise _Refusal("invalid_argument", "query_id must be a string", "query_id")
            query = self.config.queries.get(query_id)
            if query is None:
                raise _Refusal(
                    "query_not_found", f"no saved query exists with query_id {query_id}", "query_id"
                )
            request = self.config.requests.get(query.request_id)
            pages = self._pages_for(query_id)
            observations = sorted(
                self.config.edition_observations.values(),
                key=lambda observation: _id_num(observation.observation_id),
            )
            audits = self._audits_for(query_id)
            latest = audits[-1] if audits else None
            previous = list(reversed(audits[:-1]))[:19]
            notes = list(
                reversed(
                    [
                        note
                        for note in self.config.discovery_notes.values()
                        if note.query_id == query_id
                    ]
                )
            )
            note_summaries = []
            for note in notes[:20]:
                usable, stale_reason = self._note_currency(note)
                summary = self._note_out(note)
                summary["usable"] = usable
                summary["stale_reason"] = stale_reason
                note_summaries.append(summary)
            return {
                "request": self._request_out(request) if request else None,
                "query": self._query_out(query),
                "traversal": self._traversal(query_id),
                "search_pages": [self._page_out(page) for page in pages[:20]],
                "search_pages_truncated": len(pages) > 20,
                "edition_observations": [
                    self._observation_out(observation) for observation in observations[:20]
                ],
                "observations_truncated": len(observations) > 20,
                "latest_audit": self._audit_out(latest) if latest else None,
                "previous_audits": [self._audit_out(audit) for audit in previous],
                "previous_audits_truncated": len(audits) - 1 > 19,
                "discovery_notes": note_summaries,
                "notes_truncated": len(notes) > 20,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def create_discovery_note(
        self,
        note_id: str,
        query_id: str,
        line_start: int,
        line_end: int,
        comparison_note: str,
    ) -> JsonObject:
        """Write immutable routing evidence from a complete coverage audit.

        Requires the latest audit to be complete for the query's current pin and still
        match the current traversal, the highest observed revision to remain the pin, the
        evaluation date to lie inside the effective window, and the requested lines to be
        contained in an active pinned match descriptor. Stores no archive text or digest.

        Args:
            note_id: Unique note identifier, for example DN-2026-0142-A.
            query_id: Saved query whose latest complete audit supports the note.
            line_start: 1-based inclusive first line inside a pinned match descriptor, for example 1195.
            line_end: 1-based inclusive last line, at least line_start, in that same descriptor, for example 1201.
            comparison_note: Non-empty routing summary naming other editions by topic and
                coordinates, for example the superseded RELOC-TEMP lookalike.

        Returns:
            The stored note with derived page_start and page_end and coverage complete;
            note_id is the key for read_discovery_payload. It is not a verification receipt.
        """
        try:
            if not isinstance(note_id, str) or not note_id.strip():
                raise _Refusal(
                    "invalid_argument", "note_id must be a non-empty string", "note_id"
                )
            if not isinstance(query_id, str):
                raise _Refusal("invalid_argument", "query_id must be a string", "query_id")
            if type(line_start) is not int or type(line_end) is not int:
                raise _Refusal(
                    "bad_line_bounds", "line_start and line_end must be integers", "line_start"
                )
            if line_start < 1 or line_end < line_start:
                raise _Refusal(
                    "bad_line_bounds", "line_start and line_end require 1 <= line_start <= line_end", "line_start"
                )
            if not isinstance(comparison_note, str):
                raise _Refusal(
                    "invalid_argument", "comparison_note must be a string", "comparison_note"
                )
            if not comparison_note.strip():
                raise _Refusal(
                    "empty_comparison_note",
                    "comparison_note must contain a non-whitespace character",
                    "comparison_note",
                )
            if note_id in self.config.discovery_notes:
                raise _Refusal(
                    "duplicate_note_id",
                    f"discovery note {note_id} already exists and is never edited",
                    "note_id",
                )
            query = self.config.queries.get(query_id)
            if query is None:
                raise _Refusal(
                    "query_not_found", f"no saved query exists with query_id {query_id}", "query_id"
                )
            audit = self._latest_audit(query_id)
            if audit is None or audit.coverage_status != "complete":
                raise _Refusal(
                    "coverage_not_complete",
                    "the latest coverage audit for this query is not complete",
                    "query_id",
                )
            if (
                audit.edition_id != query.edition_id
                or audit.revision_id != query.revision_id
                or audit.pin_epoch != len(query.pin_history)
                or audit.page_seq_through != self._highest_page_seq(query_id)
            ):
                raise _Refusal(
                    "latest_audit_stale",
                    "the latest complete audit predates a re-pin or a recorded page; run a fresh audit",
                    "query_id",
                )
            observation = self._latest_observation_for_edition(query.edition_id)
            if (
                observation is None
                or observation.revision_id != query.revision_id
                or observation.edition_status != "current"
            ):
                raise _Refusal(
                    "latest_audit_stale",
                    "the highest observed revision or status no longer matches the saved query pin; re-pin and re-audit",
                    "edition_id",
                )
            if query.evaluation_date < observation.effective_from or (
                observation.effective_to is not None
                and query.evaluation_date > observation.effective_to
            ):
                raise _Refusal(
                    "evaluation_date_outside_effective_window",
                    f"evaluation date {query.evaluation_date.isoformat()} is outside the effective window "
                    f"{observation.effective_from.isoformat()}..{_date_out(observation.effective_to) or 'open'}",
                    "query_id",
                )
            page_start = _page_of(line_start, observation.page_size)
            page_end = _page_of(line_end, observation.page_size)
            if line_end > observation.line_count or page_end > observation.page_count:
                raise _Refusal(
                    "bounds_outside_recorded_match",
                    f"lines {line_start}-{line_end} do not fit the observed edition line_count "
                    f"{observation.line_count} and page_count {observation.page_count}",
                    "line_end",
                )
            contained = any(
                descriptor.scope == "pinned"
                and descriptor.line_start <= line_start
                and line_end <= descriptor.line_end
                for page in self._active_pages(query_id)
                for descriptor in page.descriptors
            )
            if not contained:
                raise _Refusal(
                    "bounds_outside_recorded_match",
                    "line_start and line_end are not contained in an active pinned match descriptor",
                    "line_start",
                )
            note = DiscoveryNote(
                note_id=note_id,
                request_id=query.request_id,
                query_id=query_id,
                audit_id=audit.audit_id,
                corpus_id=query.corpus_id,
                edition_id=query.edition_id,
                revision_id=query.revision_id,
                document_id=query.document_id,
                line_start=line_start,
                line_end=line_end,
                page_start=page_start,
                page_end=page_end,
                topic_code=query.topic_code,
                coverage_status="complete",
                comparison_note=comparison_note,
                created_at=self._now(),
            )
            self.config.discovery_notes[note_id] = note
            return self._note_out(note)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def read_discovery_payload(self, note_id: str) -> JsonObject:
        """Read the portable discovery payload for a current discovery note.

        Read-only. Refuses with discovery_note_superseded when the note's query has been
        re-pinned, the highest observed revision or status no longer supports it, the
        evaluation date is outside its effective window, the latest audit generation no
        longer matches, or the active pinned match no longer contains the note lines.

        Args:
            note_id: Discovery note to read, for example DN-2026-0142-A; discover note ids
                through get_query_case.

        Returns:
            A wrapper with note_id, request_id, query_id, audit_id, status current and
            created_at, plus payload containing exactly the thirteen routing fields. The
            payload carries no text, digest or receipt; obtain a fresh archive receipt next.
        """
        try:
            if not isinstance(note_id, str):
                raise _Refusal("invalid_argument", "note_id must be a string", "note_id")
            note = self.config.discovery_notes.get(note_id)
            if note is None:
                raise _Refusal(
                    "note_not_found", f"no discovery note exists with note_id {note_id}", "note_id"
                )
            usable, stale_reason = self._note_currency(note)
            if not usable:
                raise _Refusal(
                    "discovery_note_superseded",
                    f"discovery note {note_id} is no longer usable: {stale_reason}; run a fresh audit and write a new note",
                    "note_id",
                )
            query = self.config.queries[note.query_id]
            return {
                "note_id": note.note_id,
                "request_id": note.request_id,
                "query_id": note.query_id,
                "audit_id": note.audit_id,
                "status": "current",
                "created_at": note.created_at,
                "payload": {
                    "corpus_id": note.corpus_id,
                    "edition_id": note.edition_id,
                    "revision_id": note.revision_id,
                    "document_id": note.document_id,
                    "line_start": note.line_start,
                    "line_end": note.line_end,
                    "page_start": note.page_start,
                    "page_end": note.page_end,
                    "topic_code": note.topic_code,
                    "evaluation_date": query.evaluation_date.isoformat(),
                    "coverage_status": note.coverage_status,
                    "request_id": note.request_id,
                    "query_id": note.query_id,
                },
            }
        except _Refusal as refusal:
            return refusal.envelope()


TOOL_CLASS = CorpusSearch


"""SelectionDesk: Working Water curator's selection-and-approval console.

Mirrors object, library, citation-check and loan references read from the peer
consoles, gates them per item, mints numbered selection versions and releases the
single approval the exhibition editor may cite.
"""

from __future__ import annotations

import functools
import math
import re
from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

CURATOR = "Curator of Working Water"
FIRST_APPROVAL_CUTOFF = "2026-09-19T05:00:00+00:00"

VERSION_STATUSES = ["approved", "released", "superseded", "withdrawn"]
DRAFT_STATUSES = ["open", "approved", "discarded"]
GALLERY_SECTIONS = ["RG-ENTRY", "RG-NORTH", "RG-CENTRAL", "RG-SOUTH", "RG-VITRINE"]
SELECTION_ROLES = ["core_object", "supporting_context", "comparative", "documentary"]
SUPERSESSION_REASONS = [
    "attribution_revised",
    "citation_rechecked",
    "loan_terms_revised",
    "loan_withdrawn",
    "object_retired",
    "library_reference_corrected",
    "selection_scope_change",
    "order_correction",
]
WITHDRAWAL_REASONS = [
    "curator_error",
    "object_unavailable",
    "scope_change",
    "evidence_unresolved",
    "duplicate_version",
    "released_in_error",
]
CITATION_FINDINGS = ["supports", "challenges", "inconclusive"]
CITATION_STATUSES = ["recorded", "withdrawn", "replaced"]
CITATION_STATUS_REASONS = [
    "source_reissued",
    "check_superseded",
    "archivist_correction",
    "curator_request",
]
LOAN_STANDINGS = ["pending", "approved", "refused", "withdrawn"]
OBJECT_STATUSES = ["current", "retired"]
ATTRIBUTION_STATUSES = ["current", "superseded", "voided"]
ANCHOR_TYPES = ["page", "image"]
RIGHTS_STATEMENTS = [
    "In Copyright",
    "No Copyright \u2013 United States",
    "Copyright Undetermined",
    "Rights Statements Undetermined",
]
ITEM_BLOCKER_CODES = [
    "object_reference_missing",
    "attribution_not_current",
    "attribution_voided",
    "object_retired",
    "citation_check_missing",
    "citation_check_not_citable",
    "citation_check_replaced",
    "citation_challenges_attribution",
    "citation_inconclusive",
    "library_reference_missing",
    "library_reference_mismatch",
    "loan_reference_missing",
    "loan_reference_object_mismatch",
    "loan_standing_not_approved",
    "loan_terms_missing",
    "loan_terms_superseded",
    "loan_period_not_covering_exhibition",
]
CASE_BLOCKER_CODES = [
    "empty_selection",
    "approval_after_freeze",
    "supersedes_version_not_supersedable",
]
EVENT_TYPES = [
    "draft_created",
    "draft_updated",
    "draft_discarded",
    "item_added",
    "item_updated",
    "item_removed",
    "evidence_recorded",
    "version_approved",
    "version_withdrawn",
    "release_issued",
    "release_withdrawn",
    "evidence_stale_detected",
]


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None, extra: Optional[dict] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.extra = extra or {}

    def envelope(self) -> dict:
        body: Dict[str, object] = {"code": self.code, "message": self.message}
        if self.field:
            body["field"] = self.field
        body.update(self.extra)
        return {"error": body}


def _guarded(func):
    """Turn a domain refusal into the public error envelope instead of raising."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except _Refusal as exc:
            return exc.envelope()

    return wrapper


def _parse_instant(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("invalid_datetime", f"{field} must be an ISO 8601 date-time string", field)
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("invalid_datetime", f"{field} {value!r} is not an ISO 8601 date-time", field)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _parse_date(value: str, field: str):
    if not isinstance(value, str):
        raise _Refusal("invalid_date", f"{field} must be a YYYY-MM-DD date string", field)
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise _Refusal("invalid_date", f"{field} {value!r} is not a calendar date", field)
    if parsed.isoformat() != value:
        raise _Refusal("invalid_date", f"{field} must be a zero-padded YYYY-MM-DD date", field)
    return parsed


def _local_iso(utc_dt: datetime, tz_name: str) -> str:
    try:
        from zoneinfo import ZoneInfo

        return utc_dt.astimezone(ZoneInfo(tz_name)).isoformat()
    except Exception:
        return utc_dt.astimezone(timezone(timedelta(hours=-5))).isoformat()


def _as_str(value, field: str, required: bool = False, no_surrounding_space: bool = False) -> Optional[str]:
    if value is None:
        if required:
            raise _Refusal("missing_field", f"{field} is required", field)
        return None
    if not isinstance(value, str):
        raise _Refusal("invalid_type", f"{field} must be a string", field)
    if required and not value.strip():
        raise _Refusal("missing_field", f"{field} must be a non-empty string", field)
    if no_surrounding_space and value != value.strip():
        raise _Refusal("invalid_value", f"{field} must not have surrounding whitespace", field)
    return value


def _as_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_type", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_value", f"{field} must be >= {minimum}", field)
    return value


def _as_number(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_type", f"{field} must be a number", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("invalid_value", f"{field} must be finite", field)
    return number


def _as_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("invalid_type", f"{field} must be a boolean", field)
    return value


def _as_choice(value, field: str, allowed: List[str], required: bool = False) -> Optional[str]:
    if value is None:
        if required:
            raise _Refusal("missing_field", f"{field} is required", field)
        return None
    if not isinstance(value, str):
        raise _Refusal("invalid_type", f"{field} must be a string", field)
    if value not in allowed:
        raise _Refusal("invalid_value", f"{field} {value!r} is not one of {allowed}", field)
    return value


_DATE_SHAPED = re.compile(r"^\d{4}-\d{1,2}-\d{1,2}(?:[T ].*)?$")


def _display_date(value, field: str) -> Optional[str]:
    """Accept a free-text display date but refuse an impossible calendar date."""
    text = _as_str(value, field)
    if text is None:
        return None
    probe = text.strip()
    if _DATE_SHAPED.match(probe):
        head = probe.replace("T", " ").split(" ")[0]
        _parse_date(head, field)
    return text


class ExhibitionCase(BaseModel):
    exhibition_reference: str = "EXH-WW-2026"
    title: str = "Working Water: Port Agnes Harbor Trades"
    gallery_name: str = "River Gallery"
    opens_on: str = "2026-10-03"
    closes_on: str = "2027-01-10"
    guide_freeze_on: str = "2026-09-18"
    timezone: str = "America/Chicago"
    selection_reference: str = "SEL-WW-2026"
    next_draft_number: int = 1
    next_version_number: int = 1
    next_release_number: int = 1


class ObjectReference(BaseModel):
    read_id: str
    object_number: str
    attribution_version: int = Field(ge=1)
    read_number: int = Field(ge=1)
    sequence: int = 0
    read_at: str
    recorded_at: str
    object_name: str
    title: Optional[str] = None
    production: Optional[str] = None
    materials_and_technique: Optional[str] = None
    dimensions: Optional[str] = None
    date_display: Optional[str] = None
    maker: Optional[str] = None
    attribution_qualifier: Optional[str] = None
    place_name: Optional[str] = None
    culture_or_period: Optional[str] = None
    credit_line: Optional[str] = None
    rights_statement_uri: Optional[str] = None
    ownership_basis: Optional[str] = None
    loan_reference: Optional[str] = None
    department_code: Optional[str] = None
    object_status: Literal["current", "retired"]
    attribution_status: Literal["current", "superseded", "voided"]


class LibraryReference(BaseModel):
    read_id: str
    work_id: str
    person_id: str
    edition_id: Optional[str] = None
    read_number: int = Field(ge=1)
    sequence: int = 0
    read_at: str
    recorded_at: str
    preferred_title: str
    authorized_form: str
    publication_date: str
    publisher: Optional[str] = None
    edition_statement: Optional[str] = None


class CitationCheckReference(BaseModel):
    read_id: str
    citation_check_reference: str
    read_number: int = Field(ge=1)
    sequence: int = 0
    read_at: str
    recorded_at: str
    object_number: str
    attribution_version: int = Field(ge=1)
    claim_element: Optional[str] = None
    claim_summary: Optional[str] = None
    finding: Literal["supports", "challenges", "inconclusive"]
    citable: bool
    status: Literal["recorded", "withdrawn", "replaced"]
    status_reason_code: Optional[
        Literal["source_reissued", "check_superseded", "archivist_correction", "curator_request"]
    ] = None
    source_reference: str
    revision_id: str
    anchor_type: Literal["page", "image"]
    page_anchor: Optional[str] = None
    image_anchor: Optional[str] = None
    checked_wording: str
    checked_at: str
    replaces_check_reference: Optional[str] = None
    replaced_by_check_reference: Optional[str] = None
    library_work_id: Optional[str] = None
    library_author_id: Optional[str] = None
    library_edition_id: Optional[str] = None


class LoanReference(BaseModel):
    read_id: str
    loan_reference: str
    read_number: int = Field(ge=1)
    sequence: int = 0
    read_at: str
    recorded_at: str
    object_number: str
    attribution_version_cited: int = Field(ge=1)
    standing: Literal["pending", "approved", "refused", "withdrawn"]
    approved_terms_version: Optional[int] = None
    current_terms_version: Optional[int] = None
    loan_period_start: Optional[str] = None
    loan_period_end: Optional[str] = None
    valuation_usd: Optional[float] = None
    insurance_basis_code: Optional[str] = None
    credit_line_required: bool = False
    display_location_code: Optional[str] = None


class SelectionItem(BaseModel):
    item_id: str
    object_number: str
    attribution_version: int = Field(ge=1)
    object_read_number: Optional[int] = None
    display_order: int
    gallery_section_code: Literal["RG-ENTRY", "RG-NORTH", "RG-CENTRAL", "RG-SOUTH", "RG-VITRINE"]
    selection_role_code: Literal["core_object", "supporting_context", "comparative", "documentary"]
    label_note: Optional[str] = None
    citation_check_reference: Optional[str] = None
    library_work_id: str
    library_author_id: str
    library_edition_id: Optional[str] = None
    loan_reference: Optional[str] = None


class SelectionDraft(BaseModel):
    draft_reference: str
    exhibition_reference: str
    title: str
    rationale: Optional[str] = None
    supersedes_version: Optional[int] = None
    supersession_reason_code: Optional[
        Literal[
            "attribution_revised",
            "citation_rechecked",
            "loan_terms_revised",
            "loan_withdrawn",
            "object_retired",
            "library_reference_corrected",
            "selection_scope_change",
            "order_correction",
        ]
    ] = None
    status: Literal["open", "approved", "discarded"]
    created_at: str
    updated_at: str
    discarded_at: Optional[str] = None
    items: List[SelectionItem] = Field(default_factory=list)


class BlockedReason(BaseModel):
    code: str
    detail: str


class EligibilityResult(BaseModel):
    eligible: bool
    blocker_codes: List[str] = Field(default_factory=list)
    blocked_reasons: List[BlockedReason] = Field(default_factory=list)


class FrozenObjectFacts(BaseModel):
    object_name: str
    title: Optional[str] = None
    production: Optional[str] = None
    materials_and_technique: Optional[str] = None
    dimensions: Optional[str] = None
    date_display: Optional[str] = None
    maker: Optional[str] = None
    attribution_qualifier: Optional[str] = None
    place_name: Optional[str] = None
    culture_or_period: Optional[str] = None
    credit_line: Optional[str] = None
    rights_statement_uri: Optional[str] = None
    ownership_basis: Optional[str] = None
    department_code: Optional[str] = None


class FrozenCitationFacts(BaseModel):
    citation_check_reference: str
    finding: str
    citable: bool
    status: str
    source_reference: str
    revision_id: str
    anchor_type: str
    page_anchor: Optional[str] = None
    image_anchor: Optional[str] = None
    checked_wording: str
    checked_at: str
    read_at: str


class FrozenLibraryFacts(BaseModel):
    work_id: str
    person_id: str
    edition_id: Optional[str] = None
    preferred_title: str
    authorized_form: str
    publication_date: str
    publisher: Optional[str] = None
    edition_statement: Optional[str] = None
    read_at: str


class FrozenLoanFacts(BaseModel):
    loan_reference: str
    standing: str
    approved_terms_version: Optional[int] = None
    loan_period_start: Optional[str] = None
    loan_period_end: Optional[str] = None
    valuation_usd: Optional[float] = None
    insurance_basis_code: Optional[str] = None
    credit_line_required: bool = False
    display_location_code: Optional[str] = None
    read_at: str


class FrozenItem(BaseModel):
    item_id: str
    object_number: str
    attribution_version: int = Field(ge=1)
    display_order: int
    gallery_section_code: str
    selection_role_code: str
    label_note: Optional[str] = None
    object: FrozenObjectFacts
    object_read_at: str
    citation_check: FrozenCitationFacts
    library: FrozenLibraryFacts
    loan: Optional[FrozenLoanFacts] = None
    eligibility: EligibilityResult


class StaleCause(BaseModel):
    item_id: str
    object_number: str
    code: str
    detail: str


class Release(BaseModel):
    release_reference: str
    released_at: str
    released_to: str = "ExhibitionDesk"
    release_status: Literal["active", "superseded", "withdrawn"] = "active"
    release_withdrawn_at: Optional[str] = None
    release_withdrawal_reason_code: Optional[
        Literal[
            "curator_error",
            "object_unavailable",
            "scope_change",
            "evidence_unresolved",
            "duplicate_version",
            "released_in_error",
        ]
    ] = None


class SelectionVersion(BaseModel):
    selection_reference: str
    version_number: int = Field(ge=1)
    status: Literal["approved", "released", "superseded", "withdrawn"]
    exhibition_reference: str
    source_draft_reference: str
    title: str
    rationale: Optional[str] = None
    approved_at: str
    approved_by: str = CURATOR
    supersedes_version: Optional[int] = None
    supersession_reason_code: Optional[str] = None
    superseded_by_version: Optional[int] = None
    withdrawal_reason_code: Optional[str] = None
    withdrawn_at: Optional[str] = None
    evidence_stale: bool = False
    stale_causes: List[StaleCause] = Field(default_factory=list)
    items: List[FrozenItem] = Field(default_factory=list)
    item_count: int = 0
    release: Optional[Release] = None


class SelectionEvent(BaseModel):
    event_id: str
    occurred_at: str
    event_type: Literal[
        "draft_created",
        "draft_updated",
        "draft_discarded",
        "item_added",
        "item_updated",
        "item_removed",
        "evidence_recorded",
        "version_approved",
        "version_withdrawn",
        "release_issued",
        "release_withdrawn",
        "evidence_stale_detected",
    ]
    draft_reference: Optional[str] = None
    version_number: Optional[int] = None
    object_number: Optional[str] = None
    detail: str


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    case: ExhibitionCase = Field(default_factory=ExhibitionCase)
    object_references: Dict[str, ObjectReference] = Field(default_factory=dict)
    library_references: Dict[str, LibraryReference] = Field(default_factory=dict)
    citation_checks: Dict[str, CitationCheckReference] = Field(default_factory=dict)
    loan_references: Dict[str, LoanReference] = Field(default_factory=dict)
    drafts: Dict[str, SelectionDraft] = Field(default_factory=dict)
    versions: Dict[str, SelectionVersion] = Field(default_factory=dict)
    events: Dict[str, SelectionEvent] = Field(default_factory=dict)
    object_read_seq: int = 0
    library_read_seq: int = 0
    citation_read_seq: int = 0
    loan_read_seq: int = 0
    item_seq: int = 0
    event_seq: int = 0


AUTHORING_POLICY = {
    "seed": [
        "/object_references",
        "/library_references",
        "/citation_checks",
        "/loan_references",
        "/drafts",
        "/events",
    ],
    "advance": [
        "/object_references",
        "/library_references",
        "/citation_checks",
        "/loan_references",
    ],
    "protected": [
        "/case/exhibition_reference",
        "/case/selection_reference",
        "/case/title",
        "/case/opens_on",
        "/case/closes_on",
        "/case/guide_freeze_on",
        "/case/timezone",
        "/versions",
        "/events/*/event_id",
        "/events/*/occurred_at",
    ],
    "collections": {
        "/object_references": {
            "key": "read_id",
            "counter": "/object_read_seq",
            "counter_prefix": "OBJR-",
            "counter_offset": 1,
        },
        "/library_references": {
            "key": "read_id",
            "counter": "/library_read_seq",
            "counter_prefix": "LIBR-",
            "counter_offset": 1,
        },
        "/citation_checks": {
            "key": "read_id",
            "counter": "/citation_read_seq",
            "counter_prefix": "CITR-",
            "counter_offset": 1,
        },
        "/loan_references": {
            "key": "read_id",
            "counter": "/loan_read_seq",
            "counter_prefix": "LONR-",
            "counter_offset": 1,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of SelectionDesk state."""
    before_events = before.get("events") or {}
    after_events = after.get("events") or {}
    for event_id, row in before_events.items():
        if after_events.get(event_id) != row:
            raise ValueError(
                f"event {event_id}: the audit trail is append-only; existing events cannot be edited or deleted"
            )
    if mode != "seed":
        for event_id in after_events:
            if event_id not in before_events:
                raise ValueError(f"event {event_id}: events are appended only by SelectionDesk tools, not by {mode}")

    for section, label, key_field in (
        ("versions", "selection version", "version_number"),
        ("drafts", "draft", "draft_reference"),
    ):
        old = before.get(section) or {}
        new = after.get(section) or {}
        for key, row in old.items():
            if new.get(key) != row:
                raise ValueError(
                    f"{label} {key}: records written by SelectionDesk tools cannot be changed by {mode}; "
                    "issue a new version through the tools instead"
                )
        if mode != "seed":
            for key in new:
                if key not in old:
                    raise ValueError(f"{label} {key}: created only by SelectionDesk tools, not by {mode}")
        for key, row in new.items():
            if str(row.get(key_field)) != key:
                raise ValueError(f"{label} {key}: collection key must equal its {key_field} field")

    mirrors = (
        ("object_references", "object read", ("object_number", "attribution_version")),
        ("library_references", "library read", ("work_id", "person_id", "edition_id")),
        ("citation_checks", "citation check read", ("citation_check_reference",)),
        ("loan_references", "loan read", ("loan_reference",)),
    )
    for section, label, key_fields in mirrors:
        old = before.get(section) or {}
        new = after.get(section) or {}
        for read_id, row in old.items():
            if new.get(read_id) != row:
                raise ValueError(
                    f"{label} {read_id}: recorded peer reads are immutable; record a new read of the same key instead"
                )
        grouped: Dict[tuple, List[int]] = {}
        for read_id, row in new.items():
            if row.get("read_id") != read_id:
                raise ValueError(f"{label} {read_id}: read_id must equal the collection key")
            grouped.setdefault(tuple(row.get(field) for field in key_fields), []).append(row.get("read_number"))
        for key, numbers in grouped.items():
            expected = list(range(1, len(numbers) + 1))
            if sorted(numbers) != expected:
                raise ValueError(
                    f"{label} {key}: read_number must run 1..{len(numbers)} without gaps or duplicates, got {numbers}"
                )


class SelectionDesk:
    """Curator's selection-and-approval console for the Working Water exhibition."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------- helpers
    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _stamp(self, value, field: str) -> str:
        if value is None:
            return self._now()
        parsed = _parse_instant(value, field)
        if parsed > self._now_dt():
            raise _Refusal(
                "instant_in_future",
                f"{field} {value!r} is later than the desk clock {self._now()}",
                field,
            )
        return parsed.astimezone(timezone.utc).isoformat()

    def _alloc(self, prefix: str, attr: str, taken, width: int = 4) -> str:
        holder = self.config
        if not hasattr(holder, attr) and hasattr(self.config.case, attr):
            holder = self.config.case
        number = getattr(holder, attr)
        if number < 1:
            number = 1
        while f"{prefix}-{number:0{width}d}" in taken:
            number += 1
        setattr(holder, attr, number + 1)
        return f"{prefix}-{number:0{width}d}"

    def _next_item_id(self) -> str:
        taken = {i.item_id for d in self.config.drafts.values() for i in d.items}
        for version in self.config.versions.values():
            taken.update(item.item_id for item in version.items)
        return self._alloc("ITM", "item_seq", taken)

    def _append_event(
        self,
        event_type: str,
        detail: str,
        draft_reference: Optional[str] = None,
        version_number: Optional[int] = None,
        object_number: Optional[str] = None,
    ) -> SelectionEvent:
        event_id = self._alloc("EVT", "event_seq", set(self.config.events.keys()), width=5)
        event = SelectionEvent(
            event_id=event_id,
            occurred_at=self._now(),
            event_type=event_type,
            draft_reference=draft_reference,
            version_number=version_number,
            object_number=object_number,
            detail=detail,
        )
        self.config.events[event_id] = event
        return event

    # ------------------------------------------------------- mirror lookups
    def _object_reads(self, object_number: str) -> List[ObjectReference]:
        rows = [r for r in self.config.object_references.values() if r.object_number == object_number]
        return sorted(rows, key=lambda r: (r.sequence, r.recorded_at, r.read_id))

    def _current_object_read(self, object_number: str, attribution_version: int) -> Optional[ObjectReference]:
        rows = [
            r
            for r in self.config.object_references.values()
            if r.object_number == object_number and r.attribution_version == attribution_version
        ]
        if not rows:
            return None
        return max(rows, key=lambda r: r.read_number)

    def _latest_object_read(self, object_number: str) -> Optional[ObjectReference]:
        rows = self._object_reads(object_number)
        return rows[-1] if rows else None

    def _derived_current_attribution(self, object_number: str) -> Optional[int]:
        version = None
        for row in self._object_reads(object_number):
            if row.attribution_status == "current":
                version = row.attribution_version
        return version

    def _current_library(self, work_id, person_id, edition_id) -> Optional[LibraryReference]:
        rows = [
            r
            for r in self.config.library_references.values()
            if r.work_id == work_id and r.person_id == person_id and r.edition_id == edition_id
        ]
        if not rows:
            return None
        return max(rows, key=lambda r: r.read_number)

    def _current_citation(self, reference: str) -> Optional[CitationCheckReference]:
        rows = [r for r in self.config.citation_checks.values() if r.citation_check_reference == reference]
        if not rows:
            return None
        return max(rows, key=lambda r: r.read_number)

    def _current_loan(self, reference: str) -> Optional[LoanReference]:
        rows = [r for r in self.config.loan_references.values() if r.loan_reference == reference]
        if not rows:
            return None
        return max(rows, key=lambda r: r.read_number)

    # ----------------------------------------------------------- the gate
    def _evaluate_item(
        self,
        object_number: str,
        attribution_version: int,
        citation_check_reference: Optional[str],
        library_work_id: Optional[str],
        library_author_id: Optional[str],
        library_edition_id: Optional[str],
        loan_reference: Optional[str],
    ):
        reasons: List[tuple] = []
        pair_read = self._current_object_read(object_number, attribution_version)
        latest = self._latest_object_read(object_number)
        derived_current = self._derived_current_attribution(object_number)
        evidence = {
            "object_read_number": pair_read.read_number if pair_read else None,
            "object_read_at": pair_read.read_at if pair_read else None,
            "derived_current_attribution_version": derived_current,
            "citation_check_read_number": None,
            "citation_finding": None,
            "citation_citable": None,
            "loan_standing": None,
        }
        if pair_read is None:
            reasons.append(
                (
                    "object_reference_missing",
                    f"no object read recorded for {object_number} attribution version {attribution_version}",
                )
            )
        else:
            if pair_read.attribution_status == "voided":
                reasons.append(
                    (
                        "attribution_voided",
                        f"object {object_number} attribution version {attribution_version} read "
                        f"{pair_read.read_number} reports voided",
                    )
                )
            elif pair_read.attribution_status != "current":
                reasons.append(
                    (
                        "attribution_not_current",
                        f"object {object_number} attribution version {attribution_version} read "
                        f"{pair_read.read_number} reports {pair_read.attribution_status}",
                    )
                )
            if derived_current is not None and derived_current != attribution_version:
                reasons.append(
                    (
                        "attribution_not_current",
                        f"object {object_number} current attribution version is {derived_current}; "
                        f"item cites {attribution_version}",
                    )
                )
        if latest is not None and latest.object_status == "retired":
            reasons.append(
                ("object_retired", f"object {object_number} read {latest.read_number} reports retired")
            )

        check = self._current_citation(citation_check_reference) if citation_check_reference else None
        if check is None:
            reasons.append(
                ("citation_check_missing", f"citation check {citation_check_reference} has not been recorded")
            )
        elif check.object_number != object_number or check.attribution_version != attribution_version:
            reasons.append(
                (
                    "citation_check_missing",
                    f"citation check {check.citation_check_reference} was recorded for object "
                    f"{check.object_number} attribution version {check.attribution_version}, not "
                    f"{object_number} version {attribution_version}",
                )
            )
        else:
            evidence["citation_check_read_number"] = check.read_number
            evidence["citation_finding"] = check.finding
            evidence["citation_citable"] = check.citable
            if check.status == "replaced" or check.replaced_by_check_reference:
                reasons.append(
                    (
                        "citation_check_replaced",
                        f"citation check {check.citation_check_reference} was replaced by "
                        f"{check.replaced_by_check_reference or 'a later check'}",
                    )
                )
            elif check.status != "recorded":
                reasons.append(
                    (
                        "citation_check_not_citable",
                        f"citation check {check.citation_check_reference} status is {check.status}",
                    )
                )
            if not check.citable:
                reasons.append(
                    (
                        "citation_check_not_citable",
                        f"citation check {check.citation_check_reference} is not citable",
                    )
                )
            if check.finding == "challenges":
                reasons.append(
                    (
                        "citation_challenges_attribution",
                        f"citation check {check.citation_check_reference} challenges the attribution",
                    )
                )
            elif check.finding == "inconclusive":
                reasons.append(
                    ("citation_inconclusive", f"citation check {check.citation_check_reference} is inconclusive")
                )
            if check.library_work_id and check.library_work_id != library_work_id:
                reasons.append(
                    (
                        "library_reference_mismatch",
                        f"citation check {check.citation_check_reference} cites work {check.library_work_id}; "
                        f"item cites {library_work_id}",
                    )
                )
            if check.library_author_id and check.library_author_id != library_author_id:
                reasons.append(
                    (
                        "library_reference_mismatch",
                        f"citation check {check.citation_check_reference} cites author "
                        f"{check.library_author_id}; item cites {library_author_id}",
                    )
                )
            if check.library_edition_id and check.library_edition_id != library_edition_id:
                reasons.append(
                    (
                        "library_reference_mismatch",
                        f"citation check {check.citation_check_reference} cites edition "
                        f"{check.library_edition_id}; item cites {library_edition_id}",
                    )
                )

        if not library_work_id or not library_author_id:
            reasons.append(("library_reference_missing", "item cites no library work and author"))
        elif self._current_library(library_work_id, library_author_id, library_edition_id) is None:
            reasons.append(
                (
                    "library_reference_missing",
                    f"library reference {library_work_id}/{library_author_id}/{library_edition_id} "
                    "has not been recorded",
                )
            )

        if latest is not None and latest.loan_reference:
            if not loan_reference:
                reasons.append(
                    (
                        "loan_reference_missing",
                        f"object {object_number} is encumbered by loan {latest.loan_reference}; "
                        "item cites no loan reference",
                    )
                )
            else:
                loan = self._current_loan(loan_reference)
                if loan is None:
                    reasons.append(("loan_reference_missing", f"loan {loan_reference} has not been recorded"))
                elif loan.object_number != object_number:
                    reasons.append(
                        (
                            "loan_reference_object_mismatch",
                            f"loan {loan.loan_reference} covers object {loan.object_number}, not {object_number}",
                        )
                    )
                else:
                    evidence["loan_standing"] = loan.standing
                    if loan.standing != "approved":
                        reasons.append(
                            (
                                "loan_standing_not_approved",
                                f"loan {loan.loan_reference} read {loan.read_number} has standing {loan.standing}",
                            )
                        )
                    if loan.approved_terms_version is None:
                        reasons.append(
                            ("loan_terms_missing", f"loan {loan.loan_reference} has no approved terms version")
                        )
                    elif (
                        loan.current_terms_version is not None
                        and loan.current_terms_version != loan.approved_terms_version
                    ):
                        reasons.append(
                            (
                                "loan_terms_superseded",
                                f"loan {loan.loan_reference} current terms version "
                                f"{loan.current_terms_version} differs from approved {loan.approved_terms_version}",
                            )
                        )
                    if not loan.loan_period_start or not loan.loan_period_end:
                        reasons.append(("loan_terms_missing", f"loan {loan.loan_reference} has no loan period"))
                    elif (
                        loan.loan_period_start > self.config.case.opens_on
                        or loan.loan_period_end < self.config.case.closes_on
                    ):
                        reasons.append(
                            (
                                "loan_period_not_covering_exhibition",
                                f"loan {loan.loan_reference} covers {loan.loan_period_start} to "
                                f"{loan.loan_period_end}; exhibition runs {self.config.case.opens_on} to "
                                f"{self.config.case.closes_on}",
                            )
                        )

        seen = set()
        blockers: List[tuple] = []
        for code, detail in reasons:
            if code in seen:
                continue
            seen.add(code)
            blockers.append((code, detail))
        return blockers, evidence

    def _gate_payload(self, blockers) -> EligibilityResult:
        return EligibilityResult(
            eligible=not blockers,
            blocker_codes=[code for code, _ in blockers],
            blocked_reasons=[BlockedReason(code=code, detail=detail) for code, detail in blockers],
        )

    def _item_blockers(self, item):
        return self._evaluate_item(
            item.object_number,
            item.attribution_version,
            item.citation_check_reference,
            item.library_work_id,
            item.library_author_id,
            item.library_edition_id,
            item.loan_reference,
        )

    def _case_blockers(self, draft: SelectionDraft) -> List[tuple]:
        blockers: List[tuple] = []
        if not draft.items:
            blockers.append(("empty_selection", "the draft cites no objects"))
        if draft.supersedes_version is None and self._now_dt() > _parse_instant(
            FIRST_APPROVAL_CUTOFF, "first_approval_cutoff"
        ):
            blockers.append(
                (
                    "approval_after_freeze",
                    f"a first approval is refused after the guide freeze cutoff {FIRST_APPROVAL_CUTOFF}",
                )
            )
        if draft.supersedes_version is not None:
            target = self.config.versions.get(str(draft.supersedes_version))
            if target is None:
                blockers.append(
                    (
                        "supersedes_version_not_supersedable",
                        f"version {draft.supersedes_version} does not exist",
                    )
                )
            elif target.superseded_by_version is not None or target.status == "superseded":
                blockers.append(
                    (
                        "supersedes_version_not_supersedable",
                        f"version {target.version_number} is already superseded by version "
                        f"{target.superseded_by_version} and cannot be superseded again",
                    )
                )
        return blockers

    # -------------------------------------------------------- staleness
    def _stale_causes(self, version: SelectionVersion) -> List[StaleCause]:
        causes: List[StaleCause] = []
        for item in version.items:
            blockers, _ = self._evaluate_item(
                item.object_number,
                item.attribution_version,
                item.citation_check.citation_check_reference,
                item.library.work_id,
                item.library.person_id,
                item.library.edition_id,
                item.loan.loan_reference if item.loan else None,
            )
            for code, detail in blockers:
                causes.append(
                    StaleCause(
                        item_id=item.item_id,
                        object_number=item.object_number,
                        code=code,
                        detail=detail,
                    )
                )
        return causes

    def _refresh_staleness(self) -> List[int]:
        affected: List[int] = []
        for key in sorted(self.config.versions, key=lambda k: int(k)):
            version = self.config.versions[key]
            if version.status not in ("approved", "released") or version.evidence_stale:
                continue
            causes = self._stale_causes(version)
            if not causes:
                continue
            version.evidence_stale = True
            version.stale_causes = causes
            affected.append(version.version_number)
            self._append_event(
                "evidence_stale_detected",
                "; ".join(f"{c.object_number} {c.code}: {c.detail}" for c in causes),
                version_number=version.version_number,
                object_number=causes[0].object_number,
            )
        return affected

    # ------------------------------------------------------ serializers
    @staticmethod
    def _object_ref_out(row: ObjectReference) -> dict:
        return {
            "object_number": row.object_number,
            "attribution_version": row.attribution_version,
            "read_number": row.read_number,
            "read_at": row.read_at,
            "recorded_at": row.recorded_at,
            "object_name": row.object_name,
            "title": row.title,
            "production": row.production,
            "materials_and_technique": row.materials_and_technique,
            "dimensions": row.dimensions,
            "date_display": row.date_display,
            "maker": row.maker,
            "attribution_qualifier": row.attribution_qualifier,
            "place_name": row.place_name,
            "culture_or_period": row.culture_or_period,
            "credit_line": row.credit_line,
            "rights_statement_uri": row.rights_statement_uri,
            "ownership_basis": row.ownership_basis,
            "loan_reference": row.loan_reference,
            "department_code": row.department_code,
            "object_status": row.object_status,
            "attribution_status": row.attribution_status,
        }

    @staticmethod
    def _library_ref_out(row: LibraryReference) -> dict:
        return {
            "work_id": row.work_id,
            "person_id": row.person_id,
            "edition_id": row.edition_id,
            "read_number": row.read_number,
            "read_at": row.read_at,
            "recorded_at": row.recorded_at,
            "preferred_title": row.preferred_title,
            "authorized_form": row.authorized_form,
            "publication_date": row.publication_date,
            "publisher": row.publisher,
            "edition_statement": row.edition_statement,
        }

    @staticmethod
    def _citation_ref_out(row: CitationCheckReference) -> dict:
        return {
            "citation_check_reference": row.citation_check_reference,
            "read_number": row.read_number,
            "read_at": row.read_at,
            "recorded_at": row.recorded_at,
            "object_number": row.object_number,
            "attribution_version": row.attribution_version,
            "claim_element": row.claim_element,
            "claim_summary": row.claim_summary,
            "finding": row.finding,
            "citable": row.citable,
            "status": row.status,
            "status_reason_code": row.status_reason_code,
            "source_reference": row.source_reference,
            "revision_id": row.revision_id,
            "anchor_type": row.anchor_type,
            "page_anchor": row.page_anchor,
            "image_anchor": row.image_anchor,
            "checked_wording": row.checked_wording,
            "checked_at": row.checked_at,
            "replaces_check_reference": row.replaces_check_reference,
            "replaced_by_check_reference": row.replaced_by_check_reference,
            "library_work_id": row.library_work_id,
            "library_author_id": row.library_author_id,
            "library_edition_id": row.library_edition_id,
        }

    @staticmethod
    def _loan_ref_out(row: LoanReference) -> dict:
        return {
            "loan_reference": row.loan_reference,
            "read_number": row.read_number,
            "read_at": row.read_at,
            "recorded_at": row.recorded_at,
            "object_number": row.object_number,
            "attribution_version_cited": row.attribution_version_cited,
            "standing": row.standing,
            "approved_terms_version": row.approved_terms_version,
            "current_terms_version": row.current_terms_version,
            "loan_period_start": row.loan_period_start,
            "loan_period_end": row.loan_period_end,
            "valuation_usd": row.valuation_usd,
            "insurance_basis_code": row.insurance_basis_code,
            "credit_line_required": row.credit_line_required,
            "display_location_code": row.display_location_code,
        }

    @staticmethod
    def _item_out(item: SelectionItem) -> dict:
        return {
            "item_id": item.item_id,
            "object_number": item.object_number,
            "attribution_version": item.attribution_version,
            "object_read_number": item.object_read_number,
            "display_order": item.display_order,
            "gallery_section_code": item.gallery_section_code,
            "selection_role_code": item.selection_role_code,
            "label_note": item.label_note,
            "citation_check_reference": item.citation_check_reference,
            "library_work_id": item.library_work_id,
            "library_author_id": item.library_author_id,
            "library_edition_id": item.library_edition_id,
            "loan_reference": item.loan_reference,
        }

    def _draft_out(self, draft: SelectionDraft, include_items: bool = True) -> dict:
        body = {
            "draft_reference": draft.draft_reference,
            "exhibition_reference": draft.exhibition_reference,
            "title": draft.title,
            "rationale": draft.rationale,
            "supersedes_version": draft.supersedes_version,
            "supersession_reason_code": draft.supersession_reason_code,
            "status": draft.status,
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
            "item_count": len(draft.items),
        }
        if draft.discarded_at:
            body["discarded_at"] = draft.discarded_at
        if include_items:
            body["items"] = [self._item_out(item) for item in draft.items]
        return body

    def _release_out(self, release: Optional[Release]) -> Optional[dict]:
        if release is None:
            return None
        return {
            "release_reference": release.release_reference,
            "released_at": release.released_at,
            "released_to": release.released_to,
            "release_status": release.release_status,
            "release_withdrawn_at": release.release_withdrawn_at,
            "release_withdrawal_reason_code": release.release_withdrawal_reason_code,
        }

    def _frozen_item_out(self, item: FrozenItem) -> dict:
        return {
            "item_id": item.item_id,
            "object_number": item.object_number,
            "attribution_version": item.attribution_version,
            "display_order": item.display_order,
            "gallery_section_code": item.gallery_section_code,
            "selection_role_code": item.selection_role_code,
            "label_note": item.label_note,
            "object": item.object.model_dump(),
            "object_read_at": item.object_read_at,
            "citation_check": item.citation_check.model_dump(),
            "library": item.library.model_dump(),
            "loan": item.loan.model_dump() if item.loan else None,
            "eligibility": item.eligibility.model_dump(),
        }

    def _version_out(self, version: SelectionVersion, include_items: bool = True) -> dict:
        body = {
            "selection_reference": version.selection_reference,
            "version_number": version.version_number,
            "status": version.status,
            "exhibition_reference": version.exhibition_reference,
            "source_draft_reference": version.source_draft_reference,
            "title": version.title,
            "rationale": version.rationale,
            "approved_at": version.approved_at,
            "approved_by": version.approved_by,
            "supersedes_version": version.supersedes_version,
            "supersession_reason_code": version.supersession_reason_code,
            "superseded_by_version": version.superseded_by_version,
            "withdrawal_reason_code": version.withdrawal_reason_code,
            "withdrawn_at": version.withdrawn_at,
            "evidence_stale": version.evidence_stale,
            "stale_causes": [cause.model_dump() for cause in version.stale_causes],
            "item_count": version.item_count,
            "release": self._release_out(version.release),
        }
        if include_items:
            body["items"] = [self._frozen_item_out(item) for item in version.items]
        return body

    def _version_summary_out(self, version: SelectionVersion) -> dict:
        body = self._version_out(version, include_items=False)
        body["items"] = [
            {
                "item_id": item.item_id,
                "object_number": item.object_number,
                "attribution_version": item.attribution_version,
                "maker": item.object.maker,
                "eligible": item.eligibility.eligible,
            }
            for item in version.items
        ]
        return body

    def _draft(self, draft_reference) -> SelectionDraft:
        reference = _as_str(draft_reference, "draft_reference", required=True)
        draft = self.config.drafts.get(reference)
        if draft is None:
            raise _Refusal("draft_not_found", f"draft {reference} does not exist", "draft_reference")
        return draft

    def _open_draft(self, draft_reference) -> SelectionDraft:
        draft = self._draft(draft_reference)
        if draft.status != "open":
            raise _Refusal(
                "draft_not_open",
                f"draft {draft.draft_reference} is {draft.status} and can no longer be edited",
                "draft_reference",
            )
        return draft

    def _version(self, version_number) -> SelectionVersion:
        number = _as_int(version_number, "version_number", minimum=1)
        version = self.config.versions.get(str(number))
        if version is None:
            raise _Refusal(
                "version_not_found",
                f"{self.config.case.selection_reference} has no version {number}",
                "version_number",
            )
        return version

    # ---- public tools ----

    @tool
    @_guarded
    def get_reference_data(self) -> dict:
        """Read the Working Water case context, the desk clock and every closed vocabulary.

        Returns the exhibition and selection references, gallery, opening and closing dates,
        the guide freeze with its first-approval cutoff, museum hours, the desk clock in UTC
        and America/Chicago, the next draft/version/release counters, and the closed sets for
        version status, blocker codes, selection roles, gallery sections, supersession and
        withdrawal reasons and the mirrored peer vocabularies.
        """
        now = self._now_dt()
        case = self.config.case
        return {
            "desk_clock": {
                "current_time": now.astimezone(timezone.utc).isoformat(),
                "local_time": _local_iso(now, case.timezone),
                "timezone": case.timezone,
            },
            "exhibition": {
                "exhibition_reference": case.exhibition_reference,
                "selection_reference": case.selection_reference,
                "title": case.title,
                "gallery_name": case.gallery_name,
                "opens_on": case.opens_on,
                "closes_on": case.closes_on,
                "guide_freeze_on": case.guide_freeze_on,
                "first_approval_cutoff": FIRST_APPROVAL_CUTOFF,
                "museum_hours": "Tue-Sun 10:00-17:00 America/Chicago",
            },
            "vocabularies": {
                "version_status": list(VERSION_STATUSES),
                "draft_status": list(DRAFT_STATUSES),
                "eligibility_blocker_code": {
                    "item": list(ITEM_BLOCKER_CODES),
                    "case": list(CASE_BLOCKER_CODES),
                },
                "selection_role_code": list(SELECTION_ROLES),
                "gallery_section_code": list(GALLERY_SECTIONS),
                "supersession_reason_code": list(SUPERSESSION_REASONS),
                "withdrawal_reason_code": list(WITHDRAWAL_REASONS),
                "citation_finding": list(CITATION_FINDINGS),
                "citation_status": list(CITATION_STATUSES),
                "citation_status_reason_code": list(CITATION_STATUS_REASONS),
                "citation_anchor_type": list(ANCHOR_TYPES),
                "loan_standing": list(LOAN_STANDINGS),
                "object_status": list(OBJECT_STATUSES),
                "attribution_status": list(ATTRIBUTION_STATUSES),
                "rights_statement": list(RIGHTS_STATEMENTS),
                "event_type": list(EVENT_TYPES),
            },
            "counters": {
                "next_draft_number": case.next_draft_number,
                "next_version_number": case.next_version_number,
                "next_release_number": case.next_release_number,
            },
        }

    @tool
    @_guarded
    def record_object_reference(
        self,
        object_number: str,
        attribution_version: int,
        object_name: str,
        object_status: Literal["current", "retired"],
        attribution_status: Literal["current", "superseded", "voided"],
        maker: Optional[str] = None,
        attribution_qualifier: Optional[str] = None,
        title: Optional[str] = None,
        production: Optional[str] = None,
        materials_and_technique: Optional[str] = None,
        dimensions: Optional[str] = None,
        date_display: Optional[str] = None,
        place_name: Optional[str] = None,
        culture_or_period: Optional[str] = None,
        credit_line: Optional[str] = None,
        rights_statement_uri: Optional[str] = None,
        ownership_basis: Optional[str] = None,
        loan_reference: Optional[str] = None,
        department_code: Optional[str] = None,
        read_at: Optional[DateTimeStr] = None,
    ) -> dict:
        """Record the curator's read of one CollectionIndex object at one attribution version.

        Each call stores a new read of the object_number + attribution_version pair; the highest
        read_number is the pair's current read, and the latest read of any version also fixes the
        object's status. Recording a read that supersedes or voids a cited attribution flags every
        approved or released version citing it as evidence-stale.

        Args:
            object_number: CollectionIndex object identifier, e.g. 2004.12.1.
            attribution_version: Attribution version read, >= 1.
            object_name: Object name from the collection record.
            object_status: current or retired as CollectionIndex reports it.
            attribution_status: current, superseded or voided for this attribution version.
            maker: Current attribution maker; omit when the peer record names none.
            attribution_qualifier: Qualifier such as attributed to; omit when none.
            title: Object title; omit when none.
            production: Production statement; omit when absent.
            materials_and_technique: Materials and technique; omit when absent.
            dimensions: Dimensions statement; omit when absent.
            date_display: Display date string such as c. 1890; a YYYY-MM-DD value must be a real
                calendar date; omit when absent.
            place_name: Place of production or use; omit when absent.
            culture_or_period: Culture or period statement; omit when absent.
            credit_line: Credit line for the label; omit when absent.
            rights_statement_uri: In Copyright, No Copyright \u2013 United States, Copyright Undetermined
                or Rights Statements Undetermined; omit when absent.
            ownership_basis: Ownership basis exactly as the peer reported it.
            loan_reference: LoanDesk reference carried on the object record when encumbered; omit
                for museum-owned objects. When present the item needs a matching approved loan read.
            department_code: CollectionIndex department code.
            read_at: ISO 8601 instant the fact was read; defaults to the desk clock and is refused
                when later than it.

        Returns:
            The stored object_reference read, the derived_object view (current attribution version,
            object status, loan reference) and the affected_versions flagged evidence-stale.
        """
        number = _as_str(object_number, "object_number", required=True, no_surrounding_space=True)
        version = _as_int(attribution_version, "attribution_version", minimum=1)
        name = _as_str(object_name, "object_name", required=True)
        status = _as_choice(object_status, "object_status", OBJECT_STATUSES, required=True)
        attr_status = _as_choice(attribution_status, "attribution_status", ATTRIBUTION_STATUSES, required=True)
        rights = _as_choice(rights_statement_uri, "rights_statement_uri", RIGHTS_STATEMENTS)
        loan_ref = _as_str(loan_reference, "loan_reference")
        if loan_ref is not None and not loan_ref.strip():
            loan_ref = None
        stamp = self._stamp(read_at, "read_at")
        display_date = _display_date(date_display, "date_display")
        title_text = _as_str(title, "title")
        production_text = _as_str(production, "production")
        materials_text = _as_str(materials_and_technique, "materials_and_technique")
        dimensions_text = _as_str(dimensions, "dimensions")
        maker_text = _as_str(maker, "maker")
        qualifier_text = _as_str(attribution_qualifier, "attribution_qualifier")
        place_text = _as_str(place_name, "place_name")
        culture_text = _as_str(culture_or_period, "culture_or_period")
        credit_text = _as_str(credit_line, "credit_line")
        ownership_text = _as_str(ownership_basis, "ownership_basis")
        department_text = _as_str(department_code, "department_code")
        previous = [
            r
            for r in self.config.object_references.values()
            if r.object_number == number and r.attribution_version == version
        ]
        read_number = max((r.read_number for r in previous), default=0) + 1
        read_id = self._alloc("OBJR", "object_read_seq", set(self.config.object_references.keys()))
        row = ObjectReference(
            read_id=read_id,
            object_number=number,
            attribution_version=version,
            read_number=read_number,
            sequence=self.config.object_read_seq,
            read_at=stamp,
            recorded_at=self._now(),
            object_name=name,
            title=title_text,
            production=production_text,
            materials_and_technique=materials_text,
            dimensions=dimensions_text,
            date_display=display_date,
            maker=maker_text,
            attribution_qualifier=qualifier_text,
            place_name=place_text,
            culture_or_period=culture_text,
            credit_line=credit_text,
            rights_statement_uri=rights,
            ownership_basis=ownership_text,
            loan_reference=loan_ref,
            department_code=department_text,
            object_status=status,
            attribution_status=attr_status,
        )
        self.config.object_references[read_id] = row
        self._append_event(
            "evidence_recorded",
            f"object {number} attribution version {version} read {read_number} recorded: "
            f"attribution {attr_status}, object {status}",
            object_number=number,
        )
        affected = self._refresh_staleness()
        latest = self._latest_object_read(number)
        return {
            "object_reference": self._object_ref_out(row),
            "derived_object": {
                "object_number": number,
                "current_attribution_version": self._derived_current_attribution(number),
                "object_status": latest.object_status if latest else None,
                "loan_reference": latest.loan_reference if latest else None,
            },
            "affected_versions": affected,
        }

    @tool
    @_guarded
    def record_library_reference(
        self,
        work_id: str,
        person_id: str,
        preferred_title: str,
        authorized_form: str,
        publication_date: str,
        edition_id: Optional[str] = None,
        publisher: Optional[str] = None,
        edition_statement: Optional[str] = None,
        read_at: Optional[DateTimeStr] = None,
    ) -> dict:
        """Record the curator's read of one LibraryCatalog work, author authority and printing.

        Each call stores a new read of the work_id + person_id + edition_id key; the highest
        read_number is current. Library reads never flag a version evidence-stale; a changed
        printing reaches the editor only through a new selection version.

        Args:
            work_id: LibraryCatalog stable work identifier, e.g. W-000412.
            person_id: LibraryCatalog author or maker authority identifier, e.g. P-00231.
            preferred_title: Preferred title of the work.
            authorized_form: Authorized form of the author or maker name.
            publication_date: Publication date as reported, YYYY or YYYY-MM-DD.
            edition_id: Edition identifier distinguishing the printing checked; omit for a
                work-level reference.
            publisher: Publisher statement; omit when absent.
            edition_statement: Edition statement such as Second edition, revised; omit when absent.
            read_at: ISO 8601 instant the record was read; defaults to the desk clock and is
                refused when later than it.

        Returns:
            The stored library_reference read with its read_number and read/recorded instants.
        """
        work = _as_str(work_id, "work_id", required=True, no_surrounding_space=True)
        person = _as_str(person_id, "person_id", required=True, no_surrounding_space=True)
        edition = _as_str(edition_id, "edition_id")
        if edition is not None and not edition.strip():
            edition = None
        title = _as_str(preferred_title, "preferred_title", required=True)
        authorized = _as_str(authorized_form, "authorized_form", required=True)
        pub = _as_str(publication_date, "publication_date", required=True)
        if len(pub) == 4 and pub.isdigit():
            pass
        else:
            _parse_date(pub, "publication_date")
        stamp = self._stamp(read_at, "read_at")
        publisher_text = _as_str(publisher, "publisher")
        edition_statement_text = _as_str(edition_statement, "edition_statement")
        previous = [
            r
            for r in self.config.library_references.values()
            if r.work_id == work and r.person_id == person and r.edition_id == edition
        ]
        read_number = max((r.read_number for r in previous), default=0) + 1
        read_id = self._alloc("LIBR", "library_read_seq", set(self.config.library_references.keys()))
        row = LibraryReference(
            read_id=read_id,
            work_id=work,
            person_id=person,
            edition_id=edition,
            read_number=read_number,
            sequence=self.config.library_read_seq,
            read_at=stamp,
            recorded_at=self._now(),
            preferred_title=title,
            authorized_form=authorized,
            publication_date=pub,
            publisher=publisher_text,
            edition_statement=edition_statement_text,
        )
        self.config.library_references[read_id] = row
        self._append_event(
            "evidence_recorded",
            f"library work {work} author {person} edition {edition} read {read_number} recorded",
        )
        return {"library_reference": self._library_ref_out(row)}

    @tool
    @_guarded
    def record_citation_check(
        self,
        citation_check_reference: str,
        object_number: str,
        attribution_version: int,
        finding: Literal["supports", "challenges", "inconclusive"],
        citable: bool,
        status: Literal["recorded", "withdrawn", "replaced"],
        source_reference: str,
        revision_id: str,
        anchor_type: Literal["page", "image"],
        checked_wording: str,
        checked_at: DateTimeStr,
        claim_element: Optional[str] = None,
        claim_summary: Optional[str] = None,
        status_reason_code: Optional[
            Literal["source_reissued", "check_superseded", "archivist_correction", "curator_request"]
        ] = None,
        page_anchor: Optional[str] = None,
        image_anchor: Optional[str] = None,
        replaces_check_reference: Optional[str] = None,
        replaced_by_check_reference: Optional[str] = None,
        library_work_id: Optional[str] = None,
        library_author_id: Optional[str] = None,
        library_edition_id: Optional[str] = None,
        read_at: Optional[DateTimeStr] = None,
    ) -> dict:
        """Record the curator's read of one SourceArchive citation check for an object attribution.

        The check is the evidence the eligibility gate tests: only a citable, recorded check with
        finding supports for the same object_number + attribution_version lets an item pass. A
        withdrawn, replaced or non-citable check is still recorded because it is a real peer fact.
        A new read that changes a cited check flags citing approved or released versions stale.

        Args:
            citation_check_reference: SourceArchive check reference, e.g. CHK-2026-0041.
            object_number: Object the check was made against.
            attribution_version: Attribution version the check tested, >= 1.
            finding: supports, challenges or inconclusive.
            citable: Whether the archivist permits citing the check in exhibition documentation.
            status: recorded, withdrawn or replaced; only recorded passes the gate.
            source_reference: SourceArchive document reference, e.g. SRC-LH-118.
            revision_id: Revision of that document the check used.
            anchor_type: page or image.
            checked_wording: The passage read, copied verbatim from the source.
            checked_at: ISO 8601 instant the archivist made the check; not later than read_at.
            claim_element: Element tested, e.g. maker, date, place, materials.
            claim_summary: The claim as tested, in the archivist's wording.
            status_reason_code: source_reissued, check_superseded, archivist_correction or
                curator_request; only when status is not recorded.
            page_anchor: Page anchor such as p. 42; required when anchor_type is page.
            image_anchor: Image or plate anchor; required when anchor_type is image.
            replaces_check_reference: Earlier check this one re-checks; omit when none.
            replaced_by_check_reference: Later check that replaced this one; required when status
                is replaced and refused when status is recorded.
            library_work_id: Work identifier the check cites; when present the item must match it.
            library_author_id: Author identifier the check cites; when present the item must match it.
            library_edition_id: Printing the check used; when present the item must match it.
            read_at: ISO 8601 instant the check was read; defaults to the desk clock and is refused
                when later than it.

        Returns:
            The stored citation_check_reference read and the affected_versions flagged evidence-stale.
        """
        reference = _as_str(
            citation_check_reference, "citation_check_reference", required=True, no_surrounding_space=True
        )
        number = _as_str(object_number, "object_number", required=True, no_surrounding_space=True)
        version = _as_int(attribution_version, "attribution_version", minimum=1)
        verdict = _as_choice(finding, "finding", CITATION_FINDINGS, required=True)
        cite = _as_bool(citable, "citable")
        state = _as_choice(status, "status", CITATION_STATUSES, required=True)
        source = _as_str(source_reference, "source_reference", required=True)
        revision = _as_str(revision_id, "revision_id", required=True)
        anchor = _as_choice(anchor_type, "anchor_type", ANCHOR_TYPES, required=True)
        wording = _as_str(checked_wording, "checked_wording", required=True)
        reason = _as_choice(status_reason_code, "status_reason_code", CITATION_STATUS_REASONS)
        page = _as_str(page_anchor, "page_anchor")
        image = _as_str(image_anchor, "image_anchor")
        replaced_by = _as_str(replaced_by_check_reference, "replaced_by_check_reference")
        replaces = _as_str(replaces_check_reference, "replaces_check_reference")
        stamp = self._stamp(read_at, "read_at")
        checked = _parse_instant(checked_at, "checked_at").astimezone(timezone.utc).isoformat()
        if _parse_instant(checked, "checked_at") > _parse_instant(stamp, "read_at"):
            raise _Refusal(
                "checked_at_after_read_at",
                f"checked_at {checked_at!r} is later than read_at {stamp}",
                "checked_at",
            )
        if anchor == "page" and not (page and page.strip()):
            raise _Refusal(
                "anchor_required", "page_anchor is required when anchor_type is page", "page_anchor"
            )
        if anchor == "image" and not (image and image.strip()):
            raise _Refusal(
                "anchor_required", "image_anchor is required when anchor_type is image", "image_anchor"
            )
        if state == "replaced" and not (replaced_by and replaced_by.strip()):
            raise _Refusal(
                "replaced_by_required",
                "replaced_by_check_reference is required when status is replaced",
                "replaced_by_check_reference",
            )
        if state == "recorded" and replaced_by is not None:
            raise _Refusal(
                "replaced_by_not_allowed",
                "replaced_by_check_reference must be omitted when status is recorded",
                "replaced_by_check_reference",
            )
        if state == "recorded" and reason is not None:
            raise _Refusal(
                "status_reason_not_allowed",
                "status_reason_code applies only when status is withdrawn or replaced",
                "status_reason_code",
            )
        claim_element_text = _as_str(claim_element, "claim_element")
        claim_summary_text = _as_str(claim_summary, "claim_summary")
        library_work_text = _as_str(library_work_id, "library_work_id")
        library_author_text = _as_str(library_author_id, "library_author_id")
        library_edition_text = _as_str(library_edition_id, "library_edition_id")
        previous = [
            r for r in self.config.citation_checks.values() if r.citation_check_reference == reference
        ]
        read_number = max((r.read_number for r in previous), default=0) + 1
        read_id = self._alloc("CITR", "citation_read_seq", set(self.config.citation_checks.keys()))
        row = CitationCheckReference(
            read_id=read_id,
            citation_check_reference=reference,
            read_number=read_number,
            sequence=self.config.citation_read_seq,
            read_at=stamp,
            recorded_at=self._now(),
            object_number=number,
            attribution_version=version,
            claim_element=claim_element_text,
            claim_summary=claim_summary_text,
            finding=verdict,
            citable=cite,
            status=state,
            status_reason_code=reason,
            source_reference=source,
            revision_id=revision,
            anchor_type=anchor,
            page_anchor=page if anchor == "page" else None,
            image_anchor=image if anchor == "image" else None,
            checked_wording=wording,
            checked_at=checked,
            replaces_check_reference=replaces,
            replaced_by_check_reference=replaced_by,
            library_work_id=library_work_text,
            library_author_id=library_author_text,
            library_edition_id=library_edition_text,
        )
        self.config.citation_checks[read_id] = row
        self._append_event(
            "evidence_recorded",
            f"citation check {reference} read {read_number} recorded for object {number} "
            f"attribution version {version}: {verdict}, citable {str(cite).lower()}, status {state}",
            object_number=number,
        )
        affected = self._refresh_staleness()
        return {"citation_check_reference": self._citation_ref_out(row), "affected_versions": affected}

    @tool
    @_guarded
    def record_loan_reference(
        self,
        loan_reference: str,
        object_number: str,
        standing: Literal["pending", "approved", "refused", "withdrawn"],
        attribution_version_cited: int,
        approved_terms_version: Optional[int] = None,
        current_terms_version: Optional[int] = None,
        loan_period_start: Optional[str] = None,
        loan_period_end: Optional[str] = None,
        valuation_usd: Optional[float] = None,
        insurance_basis_code: Optional[str] = None,
        credit_line_required: Optional[bool] = None,
        display_location_code: Optional[str] = None,
        read_at: Optional[DateTimeStr] = None,
    ) -> dict:
        """Record the curator's read of one LoanDesk loan standing and approved terms.

        Each call stores a new read of the loan_reference; the highest read_number is current.
        An approved standing needs an approved terms version, a loan period covering 2026-10-03
        to 2027-01-10, a valuation, an insurance basis and a display location. A new read that
        drops the standing or changes the terms version flags citing versions evidence-stale.

        Args:
            loan_reference: LoanDesk loan reference, e.g. LOAN-2026-0007.
            object_number: Borrowed object identifier the loan covers.
            standing: pending, approved, refused or withdrawn as LoanDesk reports it.
            attribution_version_cited: Attribution version the loan was agreed against, >= 1.
            approved_terms_version: Terms version the registrar approved; required when approved.
            current_terms_version: Terms version now in force; defaults to approved_terms_version.
            loan_period_start: Loan start date YYYY-MM-DD; required when approved.
            loan_period_end: Loan end date YYYY-MM-DD; required when approved.
            valuation_usd: Loan valuation in USD, >= 0; required when approved.
            insurance_basis_code: Insurance basis as LoanDesk reports it; required when approved.
            credit_line_required: Whether the lender requires a credit line; defaults to false.
            display_location_code: Approved display location code; required when approved.
            read_at: ISO 8601 instant the standing was read; defaults to the desk clock and is
                refused when later than it.

        Returns:
            The stored loan_reference read and the affected_versions flagged evidence-stale.
        """
        reference = _as_str(loan_reference, "loan_reference", required=True, no_surrounding_space=True)
        number = _as_str(object_number, "object_number", required=True, no_surrounding_space=True)
        state = _as_choice(standing, "standing", LOAN_STANDINGS, required=True)
        cited = _as_int(attribution_version_cited, "attribution_version_cited", minimum=1)
        approved = _as_int(approved_terms_version, "approved_terms_version", minimum=1) \
            if approved_terms_version is not None else None
        current = _as_int(current_terms_version, "current_terms_version", minimum=1) \
            if current_terms_version is not None else None
        start = _as_str(loan_period_start, "loan_period_start")
        end = _as_str(loan_period_end, "loan_period_end")
        if start is not None:
            _parse_date(start, "loan_period_start")
        if end is not None:
            _parse_date(end, "loan_period_end")
        if start is not None and end is not None and start > end:
            raise _Refusal(
                "invalid_loan_period",
                f"loan_period_start {start} is later than loan_period_end {end}",
                "loan_period_start",
            )
        valuation = _as_number(valuation_usd, "valuation_usd") if valuation_usd is not None else None
        if valuation is not None and valuation < 0:
            raise _Refusal("invalid_value", "valuation_usd must be >= 0", "valuation_usd")
        insurance = _as_str(insurance_basis_code, "insurance_basis_code")
        location = _as_str(display_location_code, "display_location_code")
        credit_line = _as_bool(credit_line_required, "credit_line_required") if credit_line_required is not None else False
        if state == "approved":
            missing = [
                name
                for name, value in (
                    ("approved_terms_version", approved),
                    ("loan_period_start", start),
                    ("loan_period_end", end),
                    ("valuation_usd", valuation),
                    ("insurance_basis_code", insurance),
                    ("display_location_code", location),
                )
                if value is None
            ]
            if missing:
                raise _Refusal(
                    "loan_terms_required",
                    "an approved standing requires " + ", ".join(missing),
                    missing[0],
                )
            if current is None:
                current = approved
        stamp = self._stamp(read_at, "read_at")
        previous = [r for r in self.config.loan_references.values() if r.loan_reference == reference]
        read_number = max((r.read_number for r in previous), default=0) + 1
        read_id = self._alloc("LONR", "loan_read_seq", set(self.config.loan_references.keys()))
        row = LoanReference(
            read_id=read_id,
            loan_reference=reference,
            read_number=read_number,
            sequence=self.config.loan_read_seq,
            read_at=stamp,
            recorded_at=self._now(),
            object_number=number,
            attribution_version_cited=cited,
            standing=state,
            approved_terms_version=approved,
            current_terms_version=current,
            loan_period_start=start,
            loan_period_end=end,
            valuation_usd=valuation,
            insurance_basis_code=insurance,
            credit_line_required=credit_line,
            display_location_code=location,
        )
        self.config.loan_references[read_id] = row
        self._append_event(
            "evidence_recorded",
            f"loan {reference} read {read_number} recorded for object {number}: standing {state}, "
            f"approved terms {approved}, current terms {current}",
            object_number=number,
        )
        affected = self._refresh_staleness()
        return {"loan_reference": self._loan_ref_out(row), "affected_versions": affected}

    @tool
    @_guarded
    def list_evidence_references(
        self,
        reference_kind: Optional[Literal["object", "library", "citation_check", "loan"]] = None,
        object_number: Optional[str] = None,
        reference_id: Optional[str] = None,
        include_history: bool = False,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List the peer reads already recorded, with the current read of each key flagged.

        Covers the four mirror kinds. Library reads carry no object number and are excluded when
        object_number is supplied. Defaults return only each key's highest read_number.

        Args:
            reference_kind: object, library, citation_check or loan; omit for all four.
            object_number: Restrict to reads tied to this object number.
            reference_id: Exact key to match: object_number, work_id, citation_check_reference or
                loan_reference depending on reference_kind.
            include_history: Include earlier superseded reads; default false.
            limit: Page size, default 20, maximum 100.
            offset: Number of entries to skip, default 0.

        Returns:
            entries newest first, each with reference_kind, reference_id, read_number, is_current,
            the read instants and the stored peer facts, plus total, limit and offset.
        """
        kind = _as_choice(reference_kind, "reference_kind", ["object", "library", "citation_check", "loan"])
        obj = _as_str(object_number, "object_number")
        ref = _as_str(reference_id, "reference_id")
        history = _as_bool(include_history, "include_history")
        page = _as_int(limit, "limit", minimum=1)
        page = min(page, 100)
        skip = _as_int(offset, "offset", minimum=0)

        entries: List[dict] = []
        if kind in (None, "object"):
            rows = sorted(
                self.config.object_references.values(), key=lambda r: (r.sequence, r.read_id), reverse=True
            )
            for row in rows:
                if obj is not None and row.object_number != obj:
                    continue
                if ref is not None and row.object_number != ref:
                    continue
                body = {"reference_kind": "object", "reference_id": row.object_number}
                body.update(self._object_ref_out(row))
                body["is_current"] = row.read_number == (
                    self._current_object_read(row.object_number, row.attribution_version).read_number
                )
                body["derived_current_attribution_version"] = self._derived_current_attribution(row.object_number)
                latest = self._latest_object_read(row.object_number)
                body["derived_object_status"] = latest.object_status if latest else None
                entries.append(body)
        if kind in (None, "library") and obj is None:
            for row in sorted(
                self.config.library_references.values(), key=lambda r: (r.sequence, r.read_id), reverse=True
            ):
                if ref is not None and row.work_id != ref:
                    continue
                body = {"reference_kind": "library", "reference_id": row.work_id}
                body.update(self._library_ref_out(row))
                current = self._current_library(row.work_id, row.person_id, row.edition_id)
                body["is_current"] = current is not None and current.read_id == row.read_id
                entries.append(body)
        if kind in (None, "citation_check"):
            for row in sorted(
                self.config.citation_checks.values(), key=lambda r: (r.sequence, r.read_id), reverse=True
            ):
                if obj is not None and row.object_number != obj:
                    continue
                if ref is not None and row.citation_check_reference != ref:
                    continue
                body = {"reference_kind": "citation_check", "reference_id": row.citation_check_reference}
                body.update(self._citation_ref_out(row))
                current = self._current_citation(row.citation_check_reference)
                body["is_current"] = current is not None and current.read_id == row.read_id
                entries.append(body)
        if kind in (None, "loan"):
            for row in sorted(
                self.config.loan_references.values(), key=lambda r: (r.sequence, r.read_id), reverse=True
            ):
                if obj is not None and row.object_number != obj:
                    continue
                if ref is not None and row.loan_reference != ref:
                    continue
                body = {"reference_kind": "loan", "reference_id": row.loan_reference}
                body.update(self._loan_ref_out(row))
                current = self._current_loan(row.loan_reference)
                body["is_current"] = current is not None and current.read_id == row.read_id
                entries.append(body)
        if not history:
            entries = [entry for entry in entries if entry.get("is_current")]
        total = len(entries)
        return {
            "entries": entries[skip : skip + page],
            "total": total,
            "limit": page,
            "offset": skip,
        }

    @tool
    @_guarded
    def start_selection_draft(
        self,
        title: str,
        rationale: Optional[str] = None,
        supersedes_version: Optional[int] = None,
        supersession_reason_code: Optional[
            Literal[
                "attribution_revised",
                "citation_rechecked",
                "loan_terms_revised",
                "loan_withdrawn",
                "object_retired",
                "library_reference_corrected",
                "selection_scope_change",
                "order_correction",
            ]
        ] = None,
    ) -> dict:
        """Open the curator's next unsent selection draft, optionally as a superseding draft.

        Without supersedes_version the draft starts empty. With it, every frozen item of that
        version is copied as an editable draft item so a traceable revision starts from the cited
        evidence; the version must exist and must not already be superseded.

        Args:
            title: Title of this selection draft.
            rationale: Curatorial rationale; omit when none.
            supersedes_version: Version number this draft would replace; omit for a first selection.
            supersession_reason_code: Required when supersedes_version is set; one of
                attribution_revised, citation_rechecked, loan_terms_revised, loan_withdrawn,
                object_retired, library_reference_corrected, selection_scope_change or
                order_correction.

        Returns:
            The new draft header with its draft_reference and its items (empty for a first draft).
        """
        name = _as_str(title, "title", required=True)
        text = _as_str(rationale, "rationale")
        reason = _as_choice(supersession_reason_code, "supersession_reason_code", SUPERSESSION_REASONS)
        target = None
        if supersedes_version is not None:
            target = self._version(supersedes_version)
            if target.superseded_by_version is not None or target.status == "superseded":
                raise _Refusal(
                    "supersedes_version_not_supersedable",
                    f"version {target.version_number} is already superseded by version "
                    f"{target.superseded_by_version} and cannot be superseded again",
                    "supersedes_version",
                )
            if reason is None:
                raise _Refusal(
                    "supersession_reason_required",
                    "supersession_reason_code is required when supersedes_version is set",
                    "supersession_reason_code",
                )
        elif reason is not None:
            raise _Refusal(
                "supersession_reason_not_allowed",
                "supersession_reason_code requires a supersedes_version",
                "supersession_reason_code",
            )
        reference = self._alloc("SELD", "next_draft_number", set(self.config.drafts.keys()))
        draft = SelectionDraft(
            draft_reference=reference,
            exhibition_reference=self.config.case.exhibition_reference,
            title=name,
            rationale=text,
            supersedes_version=target.version_number if target else None,
            supersession_reason_code=reason,
            status="open",
            created_at=self._now(),
            updated_at=self._now(),
            items=[],
        )
        if target is not None:
            for frozen in sorted(target.items, key=lambda i: i.display_order):
                draft.items.append(
                    SelectionItem(
                        item_id=self._next_item_id(),
                        object_number=frozen.object_number,
                        attribution_version=frozen.attribution_version,
                        object_read_number=(
                            self._current_object_read(frozen.object_number, frozen.attribution_version).read_number
                            if self._current_object_read(frozen.object_number, frozen.attribution_version)
                            else None
                        ),
                        display_order=frozen.display_order,
                        gallery_section_code=frozen.gallery_section_code,
                        selection_role_code=frozen.selection_role_code,
                        label_note=frozen.label_note,
                        citation_check_reference=frozen.citation_check.citation_check_reference,
                        library_work_id=frozen.library.work_id,
                        library_author_id=frozen.library.person_id,
                        library_edition_id=frozen.library.edition_id,
                        loan_reference=frozen.loan.loan_reference if frozen.loan else None,
                    )
                )
        self.config.drafts[reference] = draft
        self._append_event(
            "draft_created",
            f"draft {reference} opened"
            + (f" superseding version {target.version_number} ({reason})" if target else "")
            + f" with {len(draft.items)} copied items",
            draft_reference=reference,
            version_number=target.version_number if target else None,
        )
        return {"draft": self._draft_out(draft)}

    @tool
    @_guarded
    def update_selection_draft(
        self,
        draft_reference: str,
        title: Optional[str] = None,
        rationale: Optional[str] = None,
        supersedes_version: Optional[int] = None,
        supersession_reason_code: Optional[
            Literal[
                "attribution_revised",
                "citation_rechecked",
                "loan_terms_revised",
                "loan_withdrawn",
                "object_retired",
                "library_reference_corrected",
                "selection_scope_change",
                "order_correction",
            ]
        ] = None,
    ) -> dict:
        """Correct an open draft's title, rationale or supersedes link before approval.

        Only an open draft can be edited; supplied fields replace stored values and omitted
        fields keep theirs. Setting supersedes_version requires a supersession reason and a
        version that is not already superseded; passing 0 clears the link and its reason.

        Args:
            draft_reference: Open draft, e.g. SELD-0001.
            title: Replacement title; omit to keep the current title.
            rationale: Replacement rationale; omit to keep the current rationale.
            supersedes_version: Version this draft should replace; pass 0 to clear the link, omit
                to keep it unchanged.
            supersession_reason_code: Required when supersedes_version names a version.

        Returns:
            The updated draft header with its current supersedes link and item_count.
        """
        draft = self._open_draft(draft_reference)
        reason = _as_choice(supersession_reason_code, "supersession_reason_code", SUPERSESSION_REASONS)
        new_title = _as_str(title, "title", required=True) if title is not None else draft.title
        new_rationale = _as_str(rationale, "rationale") if rationale is not None else draft.rationale
        new_supersedes = draft.supersedes_version
        new_reason = draft.supersession_reason_code
        if supersedes_version is not None:
            number = _as_int(supersedes_version, "supersedes_version", minimum=0)
            if number == 0:
                new_supersedes = None
                new_reason = None
                if reason is not None:
                    raise _Refusal(
                        "supersession_reason_not_allowed",
                        "supersession_reason_code cannot accompany a cleared supersedes link",
                        "supersession_reason_code",
                    )
            else:
                target = self._version(number)
                if target.superseded_by_version is not None or target.status == "superseded":
                    raise _Refusal(
                        "supersedes_version_not_supersedable",
                        f"version {target.version_number} is already superseded by version "
                        f"{target.superseded_by_version} and cannot be superseded again",
                        "supersedes_version",
                    )
                new_supersedes = target.version_number
                if reason is None:
                    raise _Refusal(
                        "supersession_reason_required",
                        "supersession_reason_code is required when supersedes_version is set",
                        "supersession_reason_code",
                    )
                new_reason = reason
        elif reason is not None and new_supersedes is None:
            raise _Refusal(
                "supersession_reason_not_allowed",
                "supersession_reason_code requires a supersedes_version",
                "supersession_reason_code",
            )
        elif reason is not None:
            new_reason = reason
        draft.title = new_title
        draft.rationale = new_rationale
        draft.supersedes_version = new_supersedes
        draft.supersession_reason_code = new_reason
        draft.updated_at = self._now()
        self._append_event(
            "draft_updated",
            f"draft {draft.draft_reference} header updated: title {new_title!r}, "
            f"supersedes_version {new_supersedes}",
            draft_reference=draft.draft_reference,
            version_number=new_supersedes,
        )
        return {"draft": self._draft_out(draft, include_items=False)}

    @tool
    @_guarded
    def discard_selection_draft(self, draft_reference: str) -> dict:
        """Clear an unsent selection draft so nothing unsent can reach the exhibition editor.

        The draft and its items stay readable through list_selection_drafts and its history in
        the event trail, and its number is never reused. An approved draft is refused because an
        approved version must be withdrawn or superseded instead.

        Args:
            draft_reference: Open draft to discard, e.g. SELD-0003.

        Returns:
            The discarded draft_reference, its status and discarded_at instant, and item_count.
        """
        draft = self._open_draft(draft_reference)
        draft.status = "discarded"
        draft.discarded_at = self._now()
        draft.updated_at = self._now()
        self._append_event(
            "draft_discarded",
            f"draft {draft.draft_reference} discarded with {len(draft.items)} items",
            draft_reference=draft.draft_reference,
        )
        return {
            "draft_reference": draft.draft_reference,
            "status": draft.status,
            "discarded_at": draft.discarded_at,
            "item_count": len(draft.items),
        }

    @tool
    @_guarded
    def add_selection_item(
        self,
        draft_reference: str,
        object_number: str,
        attribution_version: int,
        display_order: int,
        gallery_section_code: Literal["RG-ENTRY", "RG-NORTH", "RG-CENTRAL", "RG-SOUTH", "RG-VITRINE"],
        selection_role_code: Literal["core_object", "supporting_context", "comparative", "documentary"],
        citation_check_reference: str,
        library_work_id: str,
        library_author_id: str,
        library_edition_id: Optional[str] = None,
        loan_reference: Optional[str] = None,
        label_note: Optional[str] = None,
    ) -> dict:
        """Put one object into an open draft with the evidence set the gate will test.

        Refuses a duplicate object number, a display order already used in the draft, a section
        or role code outside the closed sets, an unrecorded citation check, a check recorded
        against a different object or attribution version, and an unrecorded loan reference or
        one recorded for another object. Missing object or library reads are accepted here and
        reported by check_selection_readiness.

        Args:
            draft_reference: Open draft receiving the item, e.g. SELD-0001.
            object_number: CollectionIndex object identifier, unique within the draft.
            attribution_version: Attribution version cited, >= 1.
            display_order: Position within the selection, unique in the draft.
            gallery_section_code: RG-ENTRY, RG-NORTH, RG-CENTRAL, RG-SOUTH or RG-VITRINE.
            selection_role_code: core_object, supporting_context, comparative or documentary.
            citation_check_reference: SourceArchive check cited for this object and version.
            library_work_id: LibraryCatalog work identifier for the label source line.
            library_author_id: LibraryCatalog author authority identifier.
            library_edition_id: Printing cited; omit when the check names no edition.
            loan_reference: LoanDesk reference for an encumbered object; omit when museum-owned.
            label_note: Curatorial note for the editor, not published wording; omit when none.

        Returns:
            The stored item with its item_id, object_read_number and cited references.
        """
        draft = self._open_draft(draft_reference)
        number = _as_str(object_number, "object_number", required=True, no_surrounding_space=True)
        version = _as_int(attribution_version, "attribution_version", minimum=1)
        order = _as_int(display_order, "display_order")
        section = _as_choice(gallery_section_code, "gallery_section_code", GALLERY_SECTIONS, required=True)
        role = _as_choice(selection_role_code, "selection_role_code", SELECTION_ROLES, required=True)
        check_ref = _as_str(citation_check_reference, "citation_check_reference", required=True)
        work = _as_str(library_work_id, "library_work_id", required=True)
        author = _as_str(library_author_id, "library_author_id", required=True)
        edition = _as_str(library_edition_id, "library_edition_id")
        if edition is not None and not edition.strip():
            edition = None
        loan_ref = _as_str(loan_reference, "loan_reference")
        if loan_ref is not None and not loan_ref.strip():
            loan_ref = None
        note = _as_str(label_note, "label_note")
        self._assert_item_shape(draft, number, order, check_ref, version, loan_ref, ignore_item_id=None)
        current = self._current_object_read(number, version)
        item = SelectionItem(
            item_id=self._next_item_id(),
            object_number=number,
            attribution_version=version,
            object_read_number=current.read_number if current else None,
            display_order=order,
            gallery_section_code=section,
            selection_role_code=role,
            label_note=note,
            citation_check_reference=check_ref,
            library_work_id=work,
            library_author_id=author,
            library_edition_id=edition,
            loan_reference=loan_ref,
        )
        draft.items.append(item)
        draft.updated_at = self._now()
        self._append_event(
            "item_added",
            f"draft {draft.draft_reference} item {item.item_id} added: object {number} "
            f"attribution version {version}, check {check_ref}",
            draft_reference=draft.draft_reference,
            object_number=number,
        )
        return {"item": self._item_out(item)}

    def _assert_item_shape(
        self,
        draft: SelectionDraft,
        object_number: str,
        display_order: int,
        citation_check_reference: Optional[str],
        attribution_version: int,
        loan_reference: Optional[str],
        ignore_item_id: Optional[str],
    ) -> None:
        for other in draft.items:
            if other.item_id == ignore_item_id:
                continue
            if other.object_number == object_number:
                raise _Refusal(
                    "duplicate_object",
                    f"object {object_number} is already item {other.item_id} in draft {draft.draft_reference}",
                    "object_number",
                )
            if other.display_order == display_order:
                raise _Refusal(
                    "display_order_conflict",
                    f"display_order {display_order} is already used by item {other.item_id} "
                    f"in draft {draft.draft_reference}",
                    "display_order",
                )
        check = self._current_citation(citation_check_reference) if citation_check_reference else None
        if citation_check_reference is not None and check is None:
            raise _Refusal(
                "citation_check_not_recorded",
                f"citation check {citation_check_reference} has not been recorded; record it with "
                "record_citation_check before citing it",
                "citation_check_reference",
            )
        if check is not None and (
            check.object_number != object_number or check.attribution_version != attribution_version
        ):
            raise _Refusal(
                "citation_check_object_mismatch",
                f"citation check {citation_check_reference} was recorded for object "
                f"{check.object_number} attribution version {check.attribution_version}, not "
                f"{object_number} version {attribution_version}",
                "citation_check_reference",
            )
        if loan_reference:
            loan = self._current_loan(loan_reference)
            if loan is None:
                raise _Refusal(
                    "loan_reference_not_recorded",
                    f"loan {loan_reference} has not been recorded; record it with record_loan_reference",
                    "loan_reference",
                )
            if loan.object_number != object_number:
                raise _Refusal(
                    "loan_reference_object_mismatch",
                    f"loan {loan_reference} covers object {loan.object_number}, not {object_number}",
                    "loan_reference",
                )

    @tool
    @_guarded
    def update_selection_item(
        self,
        draft_reference: str,
        item_id: str,
        object_number: Optional[str] = None,
        attribution_version: Optional[int] = None,
        display_order: Optional[int] = None,
        gallery_section_code: Optional[
            Literal["RG-ENTRY", "RG-NORTH", "RG-CENTRAL", "RG-SOUTH", "RG-VITRINE"]
        ] = None,
        selection_role_code: Optional[
            Literal["core_object", "supporting_context", "comparative", "documentary"]
        ] = None,
        citation_check_reference: Optional[str] = None,
        library_work_id: Optional[str] = None,
        library_author_id: Optional[str] = None,
        library_edition_id: Optional[str] = None,
        loan_reference: Optional[str] = None,
        label_note: Optional[str] = None,
    ) -> dict:
        """Correct a draft item's placement, note or cited evidence before approval.

        Supplied fields replace stored values; omitted fields keep theirs. Changing the object
        number or attribution version clears the previously cited citation check unless a new
        check is supplied in the same call. Pass an empty string for loan_reference or
        label_note to clear it. Duplicate objects and duplicate display orders are refused.

        Args:
            draft_reference: Open draft holding the item.
            item_id: Item to correct, e.g. ITM-0001.
            object_number: Replacement object identifier; omit to keep the current one.
            attribution_version: Replacement attribution version, >= 1; omit to keep it.
            display_order: Replacement position, unique in the draft; omit to keep it.
            gallery_section_code: Replacement section code from the closed set.
            selection_role_code: Replacement role code from the closed set.
            citation_check_reference: Replacement check, which must be recorded for the item's
                resulting object and attribution version.
            library_work_id: Replacement work identifier; omit to keep the current one.
            library_author_id: Replacement author identifier; omit to keep the current one.
            library_edition_id: Replacement edition identifier; omit to keep the current one.
            loan_reference: Replacement loan reference; pass an empty string to clear it.
            label_note: Replacement curatorial note; pass an empty string to clear it.

        Returns:
            The updated item with its item_id, resulting object, order, codes and references.
        """
        draft = self._open_draft(draft_reference)
        target_id = _as_str(item_id, "item_id", required=True)
        item = next((row for row in draft.items if row.item_id == target_id), None)
        if item is None:
            raise _Refusal(
                "item_not_found", f"item {target_id} is not in draft {draft.draft_reference}", "item_id"
            )
        pair_changed = False
        new_object = item.object_number
        if object_number is not None:
            new_object = _as_str(object_number, "object_number", required=True, no_surrounding_space=True)
            pair_changed = pair_changed or new_object != item.object_number
        new_version = item.attribution_version
        if attribution_version is not None:
            new_version = _as_int(attribution_version, "attribution_version", minimum=1)
            pair_changed = pair_changed or new_version != item.attribution_version
        new_order = item.display_order
        if display_order is not None:
            new_order = _as_int(display_order, "display_order")
        new_section = item.gallery_section_code
        if gallery_section_code is not None:
            new_section = _as_choice(
                gallery_section_code, "gallery_section_code", GALLERY_SECTIONS, required=True
            )
        new_role = item.selection_role_code
        if selection_role_code is not None:
            new_role = _as_choice(
                selection_role_code, "selection_role_code", SELECTION_ROLES, required=True
            )
        new_work = item.library_work_id
        if library_work_id is not None:
            new_work = _as_str(library_work_id, "library_work_id", required=True)
        new_author = item.library_author_id
        if library_author_id is not None:
            new_author = _as_str(library_author_id, "library_author_id", required=True)
        new_edition = item.library_edition_id
        if library_edition_id is not None:
            new_edition = _as_str(library_edition_id, "library_edition_id")
            if not new_edition.strip():
                new_edition = None
        new_loan = item.loan_reference
        if loan_reference is not None:
            new_loan = _as_str(loan_reference, "loan_reference")
            if not new_loan.strip():
                new_loan = None
        new_note = item.label_note
        if label_note is not None:
            new_note = _as_str(label_note, "label_note")
            if new_note == "":
                new_note = None
        if citation_check_reference is not None:
            new_check = _as_str(citation_check_reference, "citation_check_reference", required=True)
        elif pair_changed:
            new_check = None
        else:
            new_check = item.citation_check_reference
        self._assert_item_shape(
            draft, new_object, new_order, new_check, new_version, new_loan, ignore_item_id=item.item_id
        )
        current = self._current_object_read(new_object, new_version)
        item.object_number = new_object
        item.attribution_version = new_version
        item.object_read_number = current.read_number if current else None
        item.display_order = new_order
        item.gallery_section_code = new_section
        item.selection_role_code = new_role
        item.label_note = new_note
        item.citation_check_reference = new_check
        item.library_work_id = new_work
        item.library_author_id = new_author
        item.library_edition_id = new_edition
        item.loan_reference = new_loan
        draft.updated_at = self._now()
        self._append_event(
            "item_updated",
            f"draft {draft.draft_reference} item {item.item_id} updated: object {new_object} "
            f"attribution version {new_version}, order {new_order}, check {new_check}",
            draft_reference=draft.draft_reference,
            object_number=new_object,
        )
        return {"item": self._item_out(item)}

    @tool
    @_guarded
    def remove_selection_item(self, draft_reference: str, item_id: str) -> dict:
        """Drop an object from an open draft so it leaves the selection before approval.

        The item is deleted from the draft, its item_id is never reused, and an event is
        appended. An unknown item or an item in an approved draft is refused.

        Args:
            draft_reference: Open draft holding the item.
            item_id: Item to remove, e.g. ITM-0004.

        Returns:
            The draft_reference, removed_item_id, object_number and remaining_item_count.
        """
        draft = self._open_draft(draft_reference)
        target_id = _as_str(item_id, "item_id", required=True)
        item = next((row for row in draft.items if row.item_id == target_id), None)
        if item is None:
            raise _Refusal(
                "item_not_found", f"item {target_id} is not in draft {draft.draft_reference}", "item_id"
            )
        object_number = item.object_number
        draft.items = [row for row in draft.items if row.item_id != target_id]
        draft.updated_at = self._now()
        self._append_event(
            "item_removed",
            f"draft {draft.draft_reference} item {target_id} removed: object {object_number}",
            draft_reference=draft.draft_reference,
            object_number=object_number,
        )
        return {
            "draft_reference": draft.draft_reference,
            "removed_item_id": target_id,
            "object_number": object_number,
            "remaining_item_count": len(draft.items),
        }

    @tool
    @_guarded
    def check_selection_readiness(self, draft_reference: str) -> dict:
        """Dry-run the eligibility gate over an open draft without changing any state.

        For each item it resolves the current object, citation-check and loan reads and reports a
        boolean verdict with coded blockers naming the peer reference that failed, plus the
        case-level blockers (empty selection, a first approval after the guide freeze, a
        supersedes target that is already superseded).

        Args:
            draft_reference: Open draft to test, e.g. SELD-0002.

        Returns:
            The draft_reference, supersedes_version, ready_for_approval, case_blocker_codes,
            per-item eligible flags with blocker_codes and evidence, and the eligible/blocked counts.
        """
        draft = self._open_draft(draft_reference)
        case_blockers = self._case_blockers(draft)
        items = []
        eligible_count = 0
        for item in sorted(draft.items, key=lambda row: (row.display_order, row.item_id)):
            blockers, evidence = self._item_blockers(item)
            if not blockers:
                eligible_count += 1
            items.append(
                {
                    "item_id": item.item_id,
                    "object_number": item.object_number,
                    "attribution_version": item.attribution_version,
                    "eligible": not blockers,
                    "blocker_codes": [code for code, _ in blockers],
                    "blocked_reasons": [
                        {"code": code, "detail": detail} for code, detail in blockers
                    ],
                    "evidence": evidence,
                }
            )
        return {
            "draft_reference": draft.draft_reference,
            "supersedes_version": draft.supersedes_version,
            "evaluated_at": self._now(),
            "ready_for_approval": not case_blockers and eligible_count == len(draft.items),
            "case_blocker_codes": [code for code, _ in case_blockers],
            "case_blocked_reasons": [{"code": code, "detail": detail} for code, detail in case_blockers],
            "items": items,
            "eligible_item_count": eligible_count,
            "blocked_item_count": len(draft.items) - eligible_count,
        }

    def _refusal_blockers(self, case_blockers, item_rows) -> list:
        rows = [
            {"item_id": None, "object_number": None, "code": code, "peer_reference": None, "detail": detail}
            for code, detail in case_blockers
        ]
        for item, blockers in item_rows:
            for code, detail in blockers:
                rows.append(
                    {
                        "item_id": item.item_id,
                        "object_number": item.object_number,
                        "code": code,
                        "peer_reference": self._peer_reference_for(item, code),
                        "detail": detail,
                    }
                )
        return rows

    @staticmethod
    def _peer_reference_for(item: SelectionItem, code: str) -> Optional[str]:
        if code.startswith("citation"):
            return item.citation_check_reference
        if code.startswith("loan"):
            return item.loan_reference
        if code.startswith("library"):
            return item.library_work_id
        return item.object_number

    def _freeze_items(self, draft: SelectionDraft) -> List[FrozenItem]:
        frozen: List[FrozenItem] = []
        for item in sorted(draft.items, key=lambda row: (row.display_order, row.item_id)):
            blockers, _ = self._item_blockers(item)
            if blockers:
                raise _Refusal(
                    "item_blocked",
                    f"item {item.item_id} (object {item.object_number}) is blocked: {blockers[0][1]}",
                    "draft_reference",
                )
            obj = self._current_object_read(item.object_number, item.attribution_version)
            check = self._current_citation(item.citation_check_reference)
            library = self._current_library(
                item.library_work_id, item.library_author_id, item.library_edition_id
            )
            loan = self._current_loan(item.loan_reference) if item.loan_reference else None
            frozen.append(
                FrozenItem(
                    item_id=item.item_id,
                    object_number=item.object_number,
                    attribution_version=item.attribution_version,
                    display_order=item.display_order,
                    gallery_section_code=item.gallery_section_code,
                    selection_role_code=item.selection_role_code,
                    label_note=item.label_note,
                    object=FrozenObjectFacts(
                        object_name=obj.object_name,
                        title=obj.title,
                        production=obj.production,
                        materials_and_technique=obj.materials_and_technique,
                        dimensions=obj.dimensions,
                        date_display=obj.date_display,
                        maker=obj.maker,
                        attribution_qualifier=obj.attribution_qualifier,
                        place_name=obj.place_name,
                        culture_or_period=obj.culture_or_period,
                        credit_line=obj.credit_line,
                        rights_statement_uri=obj.rights_statement_uri,
                        ownership_basis=obj.ownership_basis,
                        department_code=obj.department_code,
                    ),
                    object_read_at=obj.read_at,
                    citation_check=FrozenCitationFacts(
                        citation_check_reference=check.citation_check_reference,
                        finding=check.finding,
                        citable=check.citable,
                        status=check.status,
                        source_reference=check.source_reference,
                        revision_id=check.revision_id,
                        anchor_type=check.anchor_type,
                        page_anchor=check.page_anchor,
                        image_anchor=check.image_anchor,
                        checked_wording=check.checked_wording,
                        checked_at=check.checked_at,
                        read_at=check.read_at,
                    ),
                    library=FrozenLibraryFacts(
                        work_id=library.work_id,
                        person_id=library.person_id,
                        edition_id=library.edition_id,
                        preferred_title=library.preferred_title,
                        authorized_form=library.authorized_form,
                        publication_date=library.publication_date,
                        publisher=library.publisher,
                        edition_statement=library.edition_statement,
                        read_at=library.read_at,
                    ),
                    loan=(
                        FrozenLoanFacts(
                            loan_reference=loan.loan_reference,
                            standing=loan.standing,
                            approved_terms_version=loan.approved_terms_version,
                            loan_period_start=loan.loan_period_start,
                            loan_period_end=loan.loan_period_end,
                            valuation_usd=loan.valuation_usd,
                            insurance_basis_code=loan.insurance_basis_code,
                            credit_line_required=loan.credit_line_required,
                            display_location_code=loan.display_location_code,
                            read_at=loan.read_at,
                        )
                        if loan
                        else None
                    ),
                    eligibility=self._gate_payload([]),
                )
            )
        return frozen

    @tool
    @_guarded
    def approve_selection_version(self, draft_reference: str) -> dict:
        """Run the eligibility gate and mint the next numbered selection version.

        Refuses with the same coded blockers as check_selection_readiness when any item is
        ineligible or a case-level blocker applies, naming the item and the peer reference that
        failed; nothing is stored on refusal. On success it allocates the next version number,
        freezes each item's object, citation-check, library and loan facts with their read
        instants, marks the draft approved and marks the superseded version superseded.

        Args:
            draft_reference: Open, gated draft to approve, e.g. SELD-0001.

        Returns:
            The created version header with version_number, status, approval stamps, frozen items,
            evidence_stale flag, item_count and a null release block.
        """
        draft = self._open_draft(draft_reference)
        case_blockers = self._case_blockers(draft)
        item_rows = []
        for item in sorted(draft.items, key=lambda row: (row.display_order, row.item_id)):
            blockers, _ = self._item_blockers(item)
            if blockers:
                item_rows.append((item, blockers))
        if case_blockers or item_rows:
            details = [detail for _, detail in case_blockers] + [
                detail for _, blockers in item_rows for _, detail in blockers
            ]
            raise _Refusal(
                "item_blocked",
                "; ".join(details) if details else "the draft cannot be approved",
                "draft_reference",
                {"blockers": self._refusal_blockers(case_blockers, item_rows)},
            )
        frozen = self._freeze_items(draft)
        target = None
        if draft.supersedes_version is not None:
            target = self.config.versions.get(str(draft.supersedes_version))
        number = self.config.case.next_version_number
        while str(number) in self.config.versions:
            number += 1
        self.config.case.next_version_number = number + 1
        version = SelectionVersion(
            selection_reference=self.config.case.selection_reference,
            version_number=number,
            status="approved",
            exhibition_reference=self.config.case.exhibition_reference,
            source_draft_reference=draft.draft_reference,
            title=draft.title,
            rationale=draft.rationale,
            approved_at=self._now(),
            approved_by=CURATOR,
            supersedes_version=draft.supersedes_version,
            supersession_reason_code=draft.supersession_reason_code,
            items=frozen,
            item_count=len(frozen),
        )
        self.config.versions[str(number)] = version
        draft.status = "approved"
        draft.updated_at = self._now()
        self._append_event(
            "version_approved",
            f"selection version {number} approved from draft {draft.draft_reference} "
            f"with {len(frozen)} items"
            + (
                f"; supersedes version {target.version_number} ({draft.supersession_reason_code})"
                if target is not None
                else ""
            ),
            draft_reference=draft.draft_reference,
            version_number=number,
        )
        if target is not None:
            if target.status in ("approved", "released"):
                target.status = "superseded"
                if target.release is not None:
                    target.release.release_status = "superseded"
            target.superseded_by_version = number
        return self._version_out(version)

    @tool
    @_guarded
    def release_selection_version(self, version_number: int) -> dict:
        """Release an approved version to the exhibition editor, minting its release reference.

        Re-runs the eligibility gate against current stored evidence. If any frozen citation is
        no longer current the version is flagged evidence-stale with coded causes and the release
        is refused. Only an approved version that is not superseded, withdrawn or already
        released can be released.

        Args:
            version_number: Approved version to release, e.g. 1.

        Returns:
            The version header with status released, its evidence_stale flag and the active
            release block carrying release_reference and released_at.
        """
        version = self._version(version_number)
        if version.status == "superseded":
            raise _Refusal(
                "version_not_releasable",
                f"version {version.version_number} is superseded by version "
                f"{version.superseded_by_version} and cannot be released",
                "version_number",
            )
        if version.status == "withdrawn":
            raise _Refusal(
                "version_not_releasable",
                f"version {version.version_number} is withdrawn and cannot be released",
                "version_number",
            )
        if version.release is not None:
            raise _Refusal(
                "version_already_released",
                f"version {version.version_number} already has release "
                f"{version.release.release_reference} with status {version.release.release_status}",
                "version_number",
            )
        if version.evidence_stale:
            raise _Refusal(
                "version_evidence_stale",
                f"version {version.version_number} is flagged evidence-stale and must be superseded "
                "before it can be released",
                "version_number",
                {"stale_causes": [cause.model_dump() for cause in version.stale_causes]},
            )
        causes = self._stale_causes(version)
        if causes:
            raise _Refusal(
                "version_evidence_stale",
                f"version {version.version_number} cites evidence that is no longer current: "
                + "; ".join(c.detail for c in causes),
                "version_number",
                {"stale_causes": [cause.model_dump() for cause in causes]},
            )
        reference = self._alloc(
            "SELREL",
            "next_release_number",
            {
                version.release.release_reference
                for version in self.config.versions.values()
                if version.release is not None
            },
            width=4,
        )
        version.release = Release(
            release_reference=reference,
            released_at=self._now(),
            released_to="ExhibitionDesk",
            release_status="active",
        )
        version.status = "released"
        self._append_event(
            "release_issued",
            f"version {version.version_number} released to ExhibitionDesk as {reference}",
            version_number=version.version_number,
        )
        return self._version_out(version, include_items=False)

    @tool
    @_guarded
    def withdraw_selection_version(
        self,
        version_number: int,
        withdrawal_reason_code: Literal[
            "curator_error",
            "object_unavailable",
            "scope_change",
            "evidence_unresolved",
            "duplicate_version",
            "released_in_error",
        ],
        note: Optional[str] = None,
    ) -> dict:
        """Terminally withdraw an approved or released version with a coded reason.

        The frozen items, approval stamps and event trail stay readable, and an existing release
        is marked withdrawn with the same reason so the editor must stop citing it. A superseded
        version is already terminal and a withdrawn version cannot be withdrawn twice.

        Args:
            version_number: Version to withdraw, e.g. 2.
            withdrawal_reason_code: curator_error, object_unavailable, scope_change,
                evidence_unresolved, duplicate_version or released_in_error.
            note: Short note stored on the version_withdrawn event; omit when none.

        Returns:
            The withdrawn version header with withdrawal_reason_code, withdrawn_at, the
            supersession chain and its release block.
        """
        version = self._version(version_number)
        reason = _as_choice(withdrawal_reason_code, "withdrawal_reason_code", WITHDRAWAL_REASONS, required=True)
        text = _as_str(note, "note")
        if version.status == "superseded":
            raise _Refusal(
                "version_not_withdrawable",
                f"version {version.version_number} is superseded by version "
                f"{version.superseded_by_version} and is already terminal",
                "version_number",
            )
        if version.status == "withdrawn":
            raise _Refusal(
                "version_already_withdrawn",
                f"version {version.version_number} was already withdrawn at {version.withdrawn_at}",
                "version_number",
            )
        version.status = "withdrawn"
        version.withdrawal_reason_code = reason
        version.withdrawn_at = self._now()
        if version.release is not None and version.release.release_status == "active":
            version.release.release_status = "withdrawn"
            version.release.release_withdrawn_at = self._now()
            version.release.release_withdrawal_reason_code = reason
        self._append_event(
            "version_withdrawn",
            f"version {version.version_number} withdrawn ({reason})" + (f": {text}" if text else ""),
            version_number=version.version_number,
        )
        return self._version_out(version, include_items=False)

    @tool
    @_guarded
    def withdraw_selection_release(
        self,
        version_number: int,
        release_withdrawal_reason_code: Literal[
            "curator_error",
            "object_unavailable",
            "scope_change",
            "evidence_unresolved",
            "duplicate_version",
            "released_in_error",
        ],
        note: Optional[str] = None,
    ) -> dict:
        """Retract an active release so the exhibition editor stops citing that version.

        The approved version, its frozen items and its audit trail are untouched; only the
        release block becomes withdrawn. An approved but unreleased version is refused because
        the version itself should be withdrawn instead.

        Args:
            version_number: Released version whose release should be retracted, e.g. 1.
            release_withdrawal_reason_code: curator_error, object_unavailable, scope_change,
                evidence_unresolved, duplicate_version or released_in_error.
            note: Short note stored on the release_withdrawn event; omit when none.

        Returns:
            The version header with its unchanged status and the now-withdrawn release block.
        """
        version = self._version(version_number)
        reason = _as_choice(
            release_withdrawal_reason_code, "release_withdrawal_reason_code", WITHDRAWAL_REASONS, required=True
        )
        text = _as_str(note, "note")
        if version.release is None or version.release.release_status != "active":
            raise _Refusal(
                "release_not_active",
                f"version {version.version_number} has no active release to withdraw",
                "version_number",
            )
        version.release.release_status = "withdrawn"
        version.release.release_withdrawn_at = self._now()
        version.release.release_withdrawal_reason_code = reason
        self._append_event(
            "release_withdrawn",
            f"release {version.release.release_reference} of version {version.version_number} "
            f"withdrawn ({reason})" + (f": {text}" if text else ""),
            version_number=version.version_number,
        )
        return self._version_out(version, include_items=False)

    @tool
    @_guarded
    def get_selection_version(self, selection_reference: str, version_number: int) -> dict:
        """Read one numbered selection version in full: frozen items, stamps and release block.

        The frozen eligibility verdict is the approval-time result and is never recomputed; later
        peer changes appear only through the evidence_stale flag and its coded causes.

        Args:
            selection_reference: Case-level selection reference, SEL-WW-2026.
            version_number: Version to read, e.g. 1.

        Returns:
            The version with status, approval stamps, supersession and withdrawal chain, the
            evidence-stale flag with causes, frozen items and the release block or null.
        """
        reference = _as_str(selection_reference, "selection_reference", required=True)
        if reference != self.config.case.selection_reference:
            raise _Refusal(
                "selection_reference_unknown",
                f"selection reference {reference} is not {self.config.case.selection_reference}",
                "selection_reference",
            )
        version = self._version(version_number)
        return self._version_out(version)

    @tool
    @_guarded
    def list_selection_versions(
        self,
        status: Optional[Literal["approved", "released", "superseded", "withdrawn"]] = None,
        evidence_stale_only: bool = False,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List the case's numbered versions newest first, with a summary of their items.

        Shows which version is current, which was superseded by which, and why an earlier
        version is no longer citable.

        Args:
            status: approved, released, superseded or withdrawn; omit to list every status.
            evidence_stale_only: Return only versions flagged evidence-stale; default false.
            limit: Page size, default 20, maximum 100.
            offset: Number of versions to skip, default 0.

        Returns:
            versions newest first with status, approval and supersession fields, item summaries
            and the release block, plus total, limit and offset.
        """
        wanted = _as_choice(status, "status", VERSION_STATUSES)
        stale_only = _as_bool(evidence_stale_only, "evidence_stale_only")
        page = min(_as_int(limit, "limit", minimum=1), 100)
        skip = _as_int(offset, "offset", minimum=0)
        rows = sorted(self.config.versions.values(), key=lambda v: v.version_number, reverse=True)
        if wanted is not None:
            rows = [row for row in rows if row.status == wanted]
        if stale_only:
            rows = [row for row in rows if row.evidence_stale]
        total = len(rows)
        return {
            "versions": [self._version_summary_out(row) for row in rows[skip : skip + page]],
            "total": total,
            "limit": page,
            "offset": skip,
        }

    @tool
    @_guarded
    def list_selection_drafts(
        self,
        status: Optional[Literal["open", "approved", "discarded"]] = None,
        supersedes_version: Optional[int] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List drafts newest first so the curator can resume one and see staged revisions.

        Returns the draft header, its status, supersedes link, timestamps, item_count and a
        per-item summary.

        Args:
            status: open, approved or discarded; omit to list every status.
            supersedes_version: Return only drafts staged as a supersession of this version.
            limit: Page size, default 20, maximum 100.
            offset: Number of drafts to skip, default 0.

        Returns:
            drafts newest first with their item summaries, plus total, limit and offset.
        """
        wanted = _as_choice(status, "status", DRAFT_STATUSES)
        target = _as_int(supersedes_version, "supersedes_version", minimum=1) \
            if supersedes_version is not None else None
        page = min(_as_int(limit, "limit", minimum=1), 100)
        skip = _as_int(offset, "offset", minimum=0)
        rows = sorted(self.config.drafts.values(), key=lambda d: d.draft_reference, reverse=True)
        if wanted is not None:
            rows = [row for row in rows if row.status == wanted]
        if target is not None:
            rows = [row for row in rows if row.supersedes_version == target]
        total = len(rows)
        drafts = []
        for draft in rows[skip : skip + page]:
            body = self._draft_out(draft, include_items=False)
            body["items"] = [
                {
                    "item_id": item.item_id,
                    "object_number": item.object_number,
                    "attribution_version": item.attribution_version,
                    "display_order": item.display_order,
                }
                for item in sorted(draft.items, key=lambda row: (row.display_order, row.item_id))
            ]
            drafts.append(body)
        return {"drafts": drafts, "total": total, "limit": page, "offset": skip}

    @tool
    @_guarded
    def list_selection_events(
        self,
        version_number: Optional[int] = None,
        draft_reference: Optional[str] = None,
        event_type: Optional[
            Literal[
                "draft_created",
                "draft_updated",
                "draft_discarded",
                "item_added",
                "item_updated",
                "item_removed",
                "evidence_recorded",
                "version_approved",
                "version_withdrawn",
                "release_issued",
                "release_withdrawn",
                "evidence_stale_detected",
            ]
        ] = None,
        oldest_first: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read the ordered audit trail for the case, a draft or one version.

        Events are append-only and never edited, so the trail shows when evidence was recorded,
        when a version went stale and why a version was superseded or withdrawn.

        Args:
            version_number: Return only events about this version.
            draft_reference: Return only events about this draft, e.g. SELD-0002.
            event_type: Restrict to one event type from the closed set.
            oldest_first: Return in append order instead of newest first; default false.
            limit: Page size, default 50, maximum 200.
            offset: Number of events to skip, default 0.

        Returns:
            events in append order or reversed, each with event_id, occurred_at, event_type and
            its draft, version and object context, plus total, limit and offset.
        """
        number = _as_int(version_number, "version_number", minimum=1) if version_number is not None else None
        draft_ref = _as_str(draft_reference, "draft_reference")
        wanted = _as_choice(event_type, "event_type", EVENT_TYPES)
        oldest = _as_bool(oldest_first, "oldest_first")
        page = min(_as_int(limit, "limit", minimum=1), 200)
        skip = _as_int(offset, "offset", minimum=0)
        rows = sorted(self.config.events.values(), key=lambda e: e.event_id)
        if number is not None:
            rows = [row for row in rows if row.version_number == number]
        if draft_ref is not None:
            rows = [row for row in rows if row.draft_reference == draft_ref]
        if wanted is not None:
            rows = [row for row in rows if row.event_type == wanted]
        if not oldest:
            rows = list(reversed(rows))
        total = len(rows)
        return {
            "events": [row.model_dump() for row in rows[skip : skip + page]],
            "total": total,
            "limit": page,
            "offset": skip,
        }


TOOL_CLASS = SelectionDesk

DATABASE_SCHEMA = [
    ExhibitionCase,
    ObjectReference,
    LibraryReference,
    CitationCheckReference,
    LoanReference,
    SelectionItem,
    SelectionDraft,
    BlockedReason,
    EligibilityResult,
    FrozenObjectFacts,
    FrozenCitationFacts,
    FrozenLibraryFacts,
    FrozenLoanFacts,
    FrozenItem,
    StaleCause,
    Release,
    SelectionVersion,
    SelectionEvent,
    MainModel,
]
